"""从项目仓库读取知识版本、来源引用和提交差异。"""
import io
import os
import re
import subprocess
from pathlib import Path

KB_DIR = ".volvra/knowledge"
COMMIT_PATTERN = re.compile(r"[0-9a-f]{7,40}")
# 与交付流程约定的固定数据文件。不能按目录或扩展名排除其他代码和测试资源。
QA_ASSETS = frozenset(f".volvra/testing/{name}" for name in (
    "index.json", "cases/active.json", "deprecated/cases.json", "history/versions.json",
    "suites/index.json", "modules/index.json", "scripts/index.json", "fixtures/index.json"))


def is_qa_asset(path):
    return os.path.normcase(os.path.normpath(path)).replace("\\", "/") in QA_ASSETS


class KbError(ValueError):
    """知识库命令无法执行时抛出，main 会把它转成失败输出。"""


class GitOps:
    """通过 git 命令读取指定提交中的文件和改动。"""

    def __init__(self, root):
        self.root = Path(root)

    def _run(self, *args):
        return subprocess.run(
            ["git", *args], cwd=self.root, capture_output=True, text=True, encoding="utf-8", errors="replace",
            env={**os.environ, "GIT_NO_LAZY_FETCH": "1", "GIT_TERMINAL_PROMPT": "0"}
        )

    def commit_exists(self, rev):
        return self._run("cat-file", "-e", f"{rev}^{{commit}}").returncode == 0

    def path_exists(self, rev, path):
        return self._run("cat-file", "-e", f"{rev}:{path}").returncode == 0

    def show(self, rev, path):
        result = self._run("show", f"{rev}:{path}")
        if result.returncode != 0:
            raise KbError(f"读取 {rev}:{path} 失败：{result.stderr.strip()}")
        return result.stdout

    def knowledge_snapshot(self, rev):
        """只批量读取依据层和来源表，既不加载 raw 材料，也不以当前索引替代固定提交。"""
        if not COMMIT_PATTERN.fullmatch(rev):
            raise KbError("知识版本无效")
        listing = self._run("ls-tree", "-rz", rev, "--", f"{KB_DIR}/profile.md",
                            f"{KB_DIR}/sources.md", f"{KB_DIR}/entries")
        if listing.returncode:
            raise KbError(f"无法列出固定知识版本 {rev}")
        objects = {}
        for line in listing.stdout.split("\0"):
            info, _, path = line.partition("\t")
            if not path.endswith(".md"):
                continue
            mode, kind, oid = info.split()
            if kind != "blob" or not mode.startswith("100"):
                raise KbError("知识依据必须为普通文件")
            objects[path] = oid
        data = subprocess.run(["git", "cat-file", "--batch"], cwd=self.root, capture_output=True,
                              env={**os.environ, "GIT_NO_LAZY_FETCH": "1", "GIT_TERMINAL_PROMPT": "0"},
                              input="".join(f"{oid}\n" for oid in objects.values()).encode("ascii"))
        if data.returncode:
            raise KbError(f"无法批量读取固定知识版本 {rev}")
        stream = io.BytesIO(data.stdout)
        snapshot = {}
        for path, oid in objects.items():
            header = stream.readline().decode("ascii").split()
            if len(header) != 3 or header[:2] != [oid, "blob"]:
                raise KbError(f"缺少知识对象：{path}")
            text = stream.read(int(header[2])).decode("utf-8-sig")
            if stream.read(1) != b"\n":
                raise KbError(f"知识对象不完整：{path}")
            snapshot[path] = text.replace("\r\n", "\n")
        return snapshot

    def head(self):
        result = self._run("rev-parse", "--verify", "HEAD")
        return result.stdout.strip() if result.returncode == 0 else None

    def resolve_commit(self, value):
        if not COMMIT_PATTERN.fullmatch(value):
            raise KbError("代码版本需为提交号")
        result = self._run("rev-parse", "--verify", f"{value}^{{commit}}")
        if result.returncode:
            raise KbError(f"代码提交不存在：{value}")
        return result.stdout.strip()

    def changed_files(self, since, through="HEAD"):
        result = self._run("diff", "--no-renames", "--name-only", "-z", since, through)
        if result.returncode:
            raise KbError("无法读取版本差异")
        return set(result.stdout.rstrip("\0").split("\0")) - {""}

    def changed_since(self, rev, path):
        """rev 之后到 HEAD 之间 path 有改动时返回 True，无法比较时返回 None。"""
        result = self._run("diff", "--name-only", "-z", rev, "HEAD", "--", path)
        if result.returncode != 0:
            return None
        return bool(result.stdout.strip("\0"))
