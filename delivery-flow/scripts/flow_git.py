"""需求分支、工作区检查与交付物的 Git 读写接口。"""
import subprocess
from pathlib import Path


class FlowError(Exception):
    """流程命令无法执行时抛出，main 会把它转成失败输出。"""


class GitOps:
    """通过 git 命令检查提交和创建需求分支。"""

    def __init__(self, root):
        self.root = Path(root)

    def _run(self, *args):
        return subprocess.run(["git", *args], cwd=self.root, capture_output=True, encoding="utf-8", errors="replace")

    def commit_exists(self, sha):
        return self._run("cat-file", "-e", f"{sha}^{{commit}}").returncode == 0

    def current_branch(self):
        ref = self._run("symbolic-ref", "--quiet", "HEAD")
        if ref.returncode == 1:
            return None
        if ref.returncode or not ref.stdout.startswith("refs/heads/"):
            raise FlowError("无法确定当前分支，请运行 git status 核对仓库状态")
        return ref.stdout.strip().removeprefix("refs/heads/")

    def clean_head(self, branch=None, *, tracked_only=False, validate_branch=None):
        """工作流只会在 workspace 下写入材料。其他代码、配置和测试必须已提交。"""
        refs = ["HEAD^{commit}"]
        if branch:
            refs.append(f"refs/heads/{branch}^{{commit}}")
        # 在同一次解析中核对提交类型、分支指针和当前分支。解析失败时仍优先报告分支错误。
        symbolic = ("--symbolic-full-name", "HEAD") if validate_branch else ()
        head = self._run("rev-parse", *refs, *symbolic)
        commits = head.stdout.splitlines()
        if validate_branch:
            if head.returncode or len(commits) != len(refs) + 1:
                validate_branch(self.current_branch())
            else:
                ref = commits.pop()
                validate_branch(ref.removeprefix("refs/heads/") if ref.startswith("refs/heads/") else None)
        untracked = "no" if tracked_only else "normal"
        status = subprocess.run(["git", "status", "--porcelain", "-z", f"--untracked-files={untracked}",
                                 "--", ".", ":(exclude)workspace"], cwd=self.root, capture_output=True)
        if head.returncode or len(commits) != len(refs) or status.returncode or status.stdout:
            raise ValueError("无法确定当前提交或工作区在 workspace/ 外有未提交改动")
        if branch and commits[0] != commits[1]:
            raise ValueError(f"HEAD 与 {branch} 指向不同，请运行 git status 核对提交")
        return commits[0]

    def document_blobs(self, req):
        """只索引当前提交中该需求的普通文件。读取二进制输出，保留中文路径和换行。"""
        directory = req.relative_to(self.root).as_posix() + "/"
        tree = subprocess.run(["git", "ls-tree", "-rz", "HEAD", "--", directory],
                              cwd=self.root, capture_output=True)
        if tree.returncode:
            return {}
        blobs = {}
        for item in tree.stdout.split(b"\0"):
            if item.startswith(b"100"):
                meta, name = item.split(b"\t", 1)
                rel = name.decode("utf-8", errors="surrogateescape").removeprefix(directory)
                blobs[rel] = meta.split()[-1].decode("ascii")
        return blobs

    def read_blob(self, oid):
        result = subprocess.run(["git", "cat-file", "blob", oid], cwd=self.root, capture_output=True)
        return result.stdout if result.returncode == 0 else None

    def last_commit(self, path):
        """返回最近一次改动 path 的提交号，没有提交过时返回 None。"""
        result = self._run("log", "-1", "--format=%H", "--", path)
        sha = result.stdout.strip()
        return sha if result.returncode == 0 and sha else None

    def ensure_branch(self, name):
        current = self.current_branch()
        if current == name:
            return
        if not current:
            raise FlowError(f"HEAD 游离，未切换到 {name}。请先保存当前提交，再用 git switch 切回基准分支，重试 start")
        try:
            head = self.clean_head(tracked_only=True)
        except ValueError as exc:
            raise FlowError(f"{exc}。请用 git status 核对，保存改动后重试 start") from exc
        target = self._run("rev-parse", "--verify", "--quiet", f"refs/heads/{name}")
        if not target.returncode and target.stdout.strip() != head:
            raise FlowError(f"{name} 与当前 HEAD 不同，请先用 git log --oneline --left-right HEAD...{name} "
                            f"核对差异，确认后自行 git switch {name}，重试 start")
        # 只切到同一提交。新建失败时不覆盖已有引用，也不允许 Git 猜测远端分支。
        args = ("-c", name, head) if target.returncode else (name,)
        result = self._run("switch", "--no-guess", "--no-overwrite-ignore", *args)
        if result.returncode or self.current_branch() != name:
            raise FlowError(f"无法切换到 {name}，请用 git status 和 git worktree list 核对后重试 start。"
                            f"{result.stderr.strip()}")
