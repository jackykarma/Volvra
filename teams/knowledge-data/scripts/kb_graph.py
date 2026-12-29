"""按项目和本机授权复用代码图谱。关系只用于补充检索，任何失败都回退到源码。"""

import hashlib
import json
import os
import re
import shutil
import subprocess
from pathlib import Path, PureWindowsPath

from kb_git import QA_ASSETS


class _Unavailable(Exception):
    """可以直接写入项目清单的降级原因，不包含本机路径或命令输出。"""


def register(sub):
    graph = sub.add_parser("graph", help="管理本机可选的代码图谱")
    actions = graph.add_subparsers(dest="graph_action", required=True)
    enable = actions.add_parser("enable", help="批准此项目使用本机指定版本，尝试首次建图")
    enable.add_argument("--tool", required=True, type=Path, help="仓库外 code-review-graph 的绝对路径")
    enable.add_argument("--version", required=True, help="负责人批准的工具版本")
    actions.add_parser("disable", help="撤销授权，保留本机缓存")
    actions.add_parser("status", help="查看本机授权和上次建图提交，不运行图谱工具")
    check = actions.add_parser("ensure", help="按当前提交建图或更新，并查询调用方与影响范围")
    check.add_argument("--commit", help="要求当前 HEAD 对应的提交号")
    check.add_argument("--seed", action="append", default=[], help="相对文件路径或符号，可重复")


def dispatch(kb, args):
    return _manage(kb.root, args.graph_action, getattr(args, "seed", ()), getattr(args, "commit", None), args)


def ensure(root, *, seeds=(), commit=None):
    return _manage(root, "ensure", seeds, commit)


def _result(status, **fields):
    return {"ok": status != "fallback", "status": status, "related": [], **fields}


def _external(path, root):
    resolved = path.resolve()
    if resolved.is_relative_to(root):
        raise _Unavailable("图谱工具和缓存必须在仓库外")
    return resolved


def _lock(file):
    """对同一仓库的授权和图谱读写互斥。关闭文件或进程退出时自动释放。"""
    try:
        if os.name == "nt":
            import msvcrt
            file.seek(0)
            msvcrt.locking(file.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(file, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except (ImportError, OSError) as exc:
        raise _Unavailable("图谱锁不可用或其他进程正在使用图谱") from exc


def _manage(root, action, seeds, commit, args=None):
    try:
        root = Path(root).resolve()
        key = hashlib.sha256(os.fsencode(os.path.normcase(root))).hexdigest()
        home = _external(Path.home() / ".volvra" / "graphs" / key, root)
        approval = home / "approval.json"
        if action != "enable" and not approval.exists():
            return _result("disabled")
        home.mkdir(mode=0o700, parents=True, exist_ok=True)
        with (home / "index.lock").open("a+b") as lock:
            _lock(lock)
            if action == "disable":
                approval.unlink(missing_ok=True)
                return _result("disabled")
            if action == "enable":
                graph = _Graph(root, home, args.tool, args.version)
                graph.record(None)
                return graph.resolve(seeds, commit, None)
            if approval.is_symlink() or not approval.is_file() or approval.stat().st_nlink != 1:
                raise _Unavailable("授权文件必须是独立的普通文件")
            grant = json.loads(approval.read_text(encoding="utf-8"))
            if grant["root"] != str(root) or not re.fullmatch("[0-9a-f]{64}", grant["sha256"]):
                raise _Unavailable("图谱授权无效，请重新批准")
            if action == "status":
                return _result("enabled", version=grant["version"], commit=grant["commit"])
            graph = _Graph(root, home, Path(grant["tool"]), grant["version"], grant["sha256"])
            return graph.resolve(seeds, commit, grant["commit"])
    except _Unavailable as exc:
        return _result("fallback", reason=str(exc))
    except subprocess.TimeoutExpired:
        return _result("fallback", reason="图谱或 Git 操作超时")
    except subprocess.CalledProcessError:
        return _result("fallback", reason="图谱或 Git 命令失败，请检查工具及代码提交")
    except OSError:
        return _result("fallback", reason="无法访问图谱工具或本机缓存")
    except (KeyError, TypeError, ValueError, RuntimeError):
        return _result("fallback", reason="图谱授权或命令结果格式无效")


class _Graph:
    def __init__(self, root, home, tool, version, approved_hash=None):
        if not tool.is_absolute() or root in tool.parents or str(tool).startswith(("\\\\", "//")):
            raise _Unavailable("请指定仓库外的绝对路径")
        self.tool = _external(tool, root)
        if self.tool.name.lower() not in {"code-review-graph", "code-review-graph.exe"} or not self.tool.is_file():
            raise _Unavailable("请指定 code-review-graph 可执行文件")
        if not re.fullmatch(r"\d[\w.+-]{0,63}", version):
            raise _Unavailable("图谱版本号无效")
        digest = hashlib.sha256(self.tool.read_bytes()).hexdigest()
        if approved_hash != digest and approved_hash is not None:
            raise _Unavailable("工具文件已更换，需重新批准")
        self.grant = dict(root=str(root), tool=str(self.tool), version=version, sha256=digest)
        self.root = root
        self.home = home
        self.data = _external(home / f"{version}-{digest[:16]}", root)
        self.approval = home / "approval.json"
        self.env = _environment(root, self.data)
        git = shutil.which("git", path=self.env["PATH"])
        if not git:
            raise _Unavailable("Git 不可用")
        self.git_exe = str(_external(Path(git), root))
        if Path(self.git("rev-parse", "--show-toplevel")).resolve() != root:
            raise _Unavailable("请指定 Git 仓库根目录")
        if self.run("--version").strip() != f"code-review-graph {version}":
            raise _Unavailable("图谱工具与批准的版本不符")

    def run(self, command, *args):
        cmd = [str(self.tool), command, *args]
        if command != "--version":
            cmd.extend(["--repo", str(self.root)])
        if command in ("build", "update", "status"):
            cmd.extend(["--data-dir", str(self.data)])
        # 旧版工具可能忽略 CRG_HOME，连同其默认注册表目录一起隔离。
        env = dict(self.env, HOME=str(self.data), USERPROFILE=str(self.data))
        return _run(cmd, self.home, env, 300 if command in ("build", "update") else 30)

    def record(self, commit):
        tmp = self.home / "approval.tmp"
        tmp.unlink(missing_ok=True)
        with tmp.open("x", encoding="utf-8") as out:
            json.dump({**self.grant, "commit": commit}, out)
        tmp.replace(self.approval)

    def git(self, *args):
        return _run([self.git_exe, "-C", str(self.root), *args], self.home, self.env, 20).rstrip()

    def revision(self, commit):
        head = self.git("rev-parse", "--verify", "HEAD")
        if commit is not None and (not re.fullmatch(r"[0-9a-f]{7,64}", commit)
                                   or self.git("rev-parse", "--verify", commit + "^{commit}") != head):
            raise _Unavailable("工作区与要求的代码提交不符")
        # 保留 porcelain 的两位状态码。重命名两端分别核对，精确匹配资产路径，避免忽略同名目录内的代码。
        status = self.git("status", "--porcelain", "-z", "--no-renames", "--untracked-files=all",
                          "--ignore-submodules=none", "--", ".", ":(exclude).volvra/knowledge/*.md",
                          ":(exclude).volvra/knowledge/index.json", ":(exclude)workspace/*.md",
                          ":(exclude)workspace/*.json")
        if any(line and line[3:] not in QA_ASSETS for line in status.split("\0")):
            raise _Unavailable("工作区有未提交的改动")
        return head

    def matches(self, commit):
        info = json.loads(self.run("status", "--json"))
        return (info["built_at_commit"] == commit and info["build_incomplete"] is False
                and info["files"] > 0)

    def plan(self, head, prev):
        if not (self.data / "graph.db").is_file():
            return ("rebuild" if any(self.home.glob("*/graph.db")) else "build"), None
        if not prev or not re.fullmatch(r"[0-9a-f]{40,64}", prev) or not self.matches(prev):
            return "rebuild", None
        if prev == head:
            return "reuse", prev
        try:
            self.git("merge-base", "--is-ancestor", prev, head)
        except subprocess.CalledProcessError:
            return "rebuild", None
        return "update", prev

    def resolve(self, seeds, commit, previous):
        head = self.revision(commit)
        self.data.mkdir(mode=0o700, exist_ok=True)
        action, prev = self.plan(head, previous)
        if action != "reuse":
            # 写库前撤销旧提交标记。即使进程中断，下一次也不会使用写了一半的库。
            if previous:
                self.record(None)
            output = self.run("update", "--base", prev) if prev else self.run("build")
            if re.search(r"(?m)^Errors: [1-9]", output) or not self.matches(head):
                raise _Unavailable("图谱构建不完整或提交不符")
        related = self.query(seeds)
        self.revision(head)
        if action != "reuse":
            self.record(head)
        return _result("ready", version=self.grant["version"], commit=head, action=action, related=related)

    def query(self, seeds):
        files, symbols = [], []
        for seed in dict.fromkeys(seeds):
            if not isinstance(seed, str) or not seed or seed.startswith("-") or len(seed) > 512:
                continue
            if PureWindowsPath(seed).anchor or ".." in PureWindowsPath(seed).parts:
                continue
            file = _source(self.root, seed)
            if file and len(files) < 64:
                files.append(file)
            elif _symbol(seed) and len(symbols) < 8:
                symbols.append(seed)
        related = {}
        if files:
            result = json.loads(self.run("impact", "--files", *files, "--depth", "1", "--max-results", "128"))
            if result["status"] != "ok":
                raise _Unavailable("图谱影响查询失败")
            for path in result["impacted_files"]:
                file = _source(self.root, path)
                if file:
                    related[file] = None
            _append_nodes(related, self.root, result["impacted_nodes"])
        for symbol in symbols:
            result = json.loads(self.run("query", "callers_of", symbol))
            if result["status"] in {"not_found", "ambiguous"}:
                continue
            if result["status"] != "ok":
                raise _Unavailable("图谱调用方查询失败")
            _append_nodes(related, self.root, result["results"])
        return list(related)


def _run(cmd, cwd, env, timeout):
    return subprocess.run(cmd, cwd=cwd, env=env, timeout=timeout, check=True, capture_output=True,
                          stdin=subprocess.DEVNULL, encoding="utf-8", errors="replace").stdout


def _environment(root, data):
    env = {k: v for k, v in os.environ.items() if not k.startswith(("PYTHON", "GIT_", "CRG_"))}
    paths = [Path(p) for p in os.get_exec_path() if Path(p).is_absolute()]
    env["PATH"] = os.pathsep.join(str(p) for p in paths if not p.resolve().is_relative_to(root))
    # query 和 impact 只接受环境变量和工具注册表，二者均指向本版本的缓存。
    env.update(CRG_HOME=str(data), CRG_DATA_DIR=str(data), CRG_DISABLE_ENRICHMENT="1",
               PYTHONSAFEPATH="1", PYTHONUTF8="1", NoDefaultCurrentDirectoryInExePath="1",
               GIT_CONFIG_COUNT="2", GIT_CONFIG_KEY_0="core.fsmonitor", GIT_CONFIG_VALUE_0="",
               GIT_CONFIG_KEY_1="core.hooksPath", GIT_CONFIG_VALUE_1=str(data / "no-hooks"),
               GIT_OPTIONAL_LOCKS="0", GIT_TERMINAL_PROMPT="0", GIT_NO_LAZY_FETCH="1")
    return env


def _source(root, value):
    # 工具节点可能携带本机绝对路径。先做纯路径检查再访问文件系统。
    path = root / value
    if not path.is_relative_to(root):
        return None
    rel = path.relative_to(root).as_posix()
    if (":" in rel or ".." in path.parts or rel.casefold().startswith(("-", ".git/", ".volvra/", "workspace/"))):
        return None
    if path.resolve() == path and path.is_file():
        return rel


def _symbol(value):
    return re.fullmatch(r"[\w$][\w$.:-]{0,254}", value)


def _append_nodes(related, root, nodes):
    for node in nodes:
        file = _source(root, node["file_path"])
        if file:
            related[file] = None
            if _symbol(node["name"]):
                related[node["name"]] = None
