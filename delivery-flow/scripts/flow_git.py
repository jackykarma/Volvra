"""需求分支、工作区检查与交付物的 Git 读写接口。"""
import subprocess
from pathlib import Path

from case_store import MANAGED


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

    def head_commit(self):
        head = self._run("rev-parse", "--verify", "HEAD^{commit}")
        return head.stdout.strip() if not head.returncode else None

    def descends_from(self, base, commit):
        return self._run("merge-base", "--is-ancestor", base, commit).returncode == 0

    def changed_files(self, base, commit):
        """精确到提交。重命名保留两端，无法取得完整路径时禁止增量继承。"""
        if not self.descends_from(base, commit):
            return None
        diff = self._run("diff", "--no-renames", "--name-only", "-z", base, commit, "--")
        if diff.returncode or "\ufffd" in diff.stdout:
            return None
        return [p for p in diff.stdout.split("\0") if p and p not in MANAGED]

    def current_branch(self):
        ref = self._run("symbolic-ref", "--quiet", "HEAD")
        if ref.returncode == 1:
            return None
        if ref.returncode or not ref.stdout.startswith("refs/heads/"):
            raise FlowError("无法确定当前分支，请运行 git status 核对仓库状态")
        return ref.stdout.strip().removeprefix("refs/heads/")

    def tracked_inputs(self, commit):
        """按提交一次取得普通文件清单，排除未跟踪文件、链接和子模块。"""
        tree = self._run("ls-tree", "-rz", commit)
        if tree.returncode or "\ufffd" in tree.stdout:
            return set()
        return {item.partition("\t")[2] for item in tree.stdout.split("\0") if item.startswith("100")}

    def clean_head(self, branch=None, *, tracked_only=False, validate_branch=None):
        """只豁免需求材料及用例库固定的声明式清单。实现、脚本和测试数据仍须提交。"""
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
        untracked = "no" if tracked_only else "all"
        status = subprocess.run(["git", "status", "--porcelain", "-z", "--no-renames",
                                 f"--untracked-files={untracked}", "--", ".", ":(exclude)workspace"],
                                cwd=self.root, capture_output=True)
        allowed = {p.encode() for p in MANAGED}
        dirty = any(item[3:] not in allowed or b"U" in item[:2] or item[:2] in (b"AA", b"DD")
                    for item in status.stdout.split(b"\0") if item)
        if head.returncode or len(commits) != len(refs) or status.returncode or dirty:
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

    def small_text_files(self, commit, paths, limit):
        """只读取指定提交中的小型普通文件，忽略链接、子模块和非 UTF-8 文件。"""
        tree = self._run("ls-tree", "-rlz", commit, "--", *paths)
        if tree.returncode:
            raise FlowError("无法核对基准提交中的项目名称，请检查基准分支")
        for item in tree.stdout.split("\0"):
            if not item.startswith("100"):
                continue
            meta, filename = item.split("\t", 1)
            _, _, oid, size = meta.split()
            if int(size) <= limit:
                data = self.read_blob(oid)
                if data is None:
                    continue
                try:
                    yield filename, data.decode("utf-8-sig")
                except UnicodeError:
                    continue

    def create_workspace(self, name, base, worktree, *, validate_base=None):
        """按显式选择准备新需求。已存在的分支、工作树和需求材料由原会话继续。"""
        root = self.root.resolve()
        top = self._run("rev-parse", "--show-toplevel")
        if top.returncode or Path(top.stdout.strip()).resolve() != root or not self.current_branch():
            raise FlowError("请从目标仓库根目录的本地分支准备工作区")
        ref = "HEAD" if base == "HEAD" else f"refs/heads/{base}"
        if base != "HEAD" and self._run("check-ref-format", ref).returncode:
            raise FlowError("基准分支只接受本地分支名或 HEAD")
        head = self._run("rev-parse", "--verify", "--quiet", f"{ref}^{{commit}}")
        if head.returncode:
            raise FlowError(f"找不到本地基准分支 {base} 的提交")
        commit = head.stdout.strip()
        if validate_base:
            validate_base(commit)
        if not self._run("show-ref", "--verify", "--quiet", f"refs/heads/{name}").returncode:
            raise FlowError(f"{name} 已存在，请核对 git worktree list 后从原目录继续")
        if worktree:
            target = root.with_name(root.name + "-" + name.split("/")[-1])
            if target.exists() or target.is_symlink():
                raise FlowError(f"目标路径已存在：{target}")
            result = self._run("worktree", "add", "-b", name, str(target), commit)
        else:
            target = root
            try:
                self.clean_head(tracked_only=True)
            except ValueError as exc:
                raise FlowError(str(exc)) from exc
            result = self._run("switch", "--no-guess", "--no-overwrite-ignore", "-c", name, commit)
        if result.returncode or GitOps(target).current_branch() != name:
            raise FlowError(f"无法创建需求工作区，请核对 git status 和 git worktree list。{result.stderr.strip()}")
        return {"root": str(target), "branch": name, "base": base, "commit": commit, "worktree": worktree}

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
