"""Run one black-box check in a fresh local Codex sandbox, without a model."""
from contextlib import contextmanager
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile

import worker


@contextmanager
def workspace():
    """Give only the current Windows user a normal, inheritable work ACL."""
    with tempfile.TemporaryDirectory(prefix="volvra-") as tmp:
        work = Path(tmp).resolve() / "work"
        work.mkdir()
        if os.name == "nt":
            # Python's private temp ACL can deny the same user's restricted token.
            account = subprocess.check_output(["whoami", "/user", "/fo", "csv", "/nh"], timeout=10)
            sid = re.search(rb'"(S-[0-9-]+)"\s*$', account)
            if not sid:
                raise ValueError("无法识别临时工作区的当前用户")
            subprocess.run(["icacls", str(work), "/grant", f"*{sid[1].decode()}:(OI)(CI)(M)"],
                           check=True, capture_output=True, timeout=10)
        yield work


def _invoke(work, argv, data):
    codex = shutil.which("codex")
    node = shutil.which("node")
    runtime = {"python": sys.executable, "node": node}.get(argv[0])
    if not codex or not runtime:
        raise ValueError(f"验收需要本机 Codex CLI 和 {argv[0]}")
    # Keep both the CLI configuration and launch directory outside the submission.
    home = work.parent / "home"
    home.mkdir()
    # The local Windows backend supports a write boundary, not private reads.
    policy = ('[permissions.trial]\nnetwork.enabled = false\n'
              '[permissions.trial.filesystem]\n":root" = "read"\n'
              f'{json.dumps(str(work), ensure_ascii=False)} = "write"\n')
    (home / "config.toml").write_text(policy, encoding="utf-8")
    env = {k: os.environ[k] for k in ("SYSTEMROOT", "COMSPEC", "PATHEXT", "WINDIR") if k in os.environ}
    paths = [str(Path(p).parent) for p in (sys.executable, node, codex) if p]
    if os.name == "nt":
        paths += [os.path.join(env["SYSTEMROOT"], "System32"), env["SYSTEMROOT"]]
    else:
        paths.append(os.defpath)
    env.update(HOME=str(home), USERPROFILE=str(home), CODEX_HOME=str(home),
               TEMP=str(work), TMP=str(work), TMPDIR=str(work), PATH=os.pathsep.join(paths))
    cmd = [codex, "sandbox", "-P", "trial", "-C", str(work), "--", runtime, *argv[1:]]
    code, status = worker.invoke(cmd, work.parent, 20, data, env=env, cwd=home)
    if status == "interrupted":
        raise KeyboardInterrupt
    if status == "timeout":
        return 124, b""
    with (work.parent / "stderr.log").open("rb") as err:
        message = err.read(2048).decode("utf-8", "replace")
        if code and ("sandbox failed:" in message or "Usage: codex sandbox" in message):
            raise ValueError(f"验收沙箱启动失败，{message.strip()}")
    with (work.parent / "events.jsonl").open("rb") as out:
        output = out.read(1024 * 1024 + 1)
        if len(output) > 1024 * 1024:
            return 1, b""
        return code, output


def run(project, argv, stdin, files):
    if (not argv or argv[0] not in ("python", "node")
            or any(not re.fullmatch(r"[A-Za-z0-9_.-]+", arg) for arg in argv)
            or any(not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.-]*", name) for name in files)):
        raise ValueError("验收只允许内置运行命令和项目内的输入文件")
    if project.is_symlink() or getattr(project, "is_junction", lambda: False)():
        raise ValueError("验收项目不能是链接")
    worker.digest(project)  # Reject links before copying any part of a submission.
    with workspace() as work:
        shutil.copytree(project, work, dirs_exist_ok=True, ignore=shutil.ignore_patterns(".codex", ".git"))
        for name, content in files.items():
            (work / name).write_bytes(content)
        code, out = _invoke(work, argv, stdin)
        after = {}
        for name in files:
            path = work / name
            after[name] = None
            if (path.is_file() and not path.is_symlink() and path.stat().st_nlink == 1
                    and path.stat().st_size <= 1024 * 1024):
                after[name] = path.read_bytes()
        return code, out, after


def preflight(*, node=False):
    """Exercise the real sandbox and fail before any paid work if unavailable."""
    with tempfile.TemporaryDirectory() as tmp:
        project = Path(tmp)
        (project / "check.py").write_text(
            "import sqlite3, sys\nfrom pathlib import Path\n"
            "try: Path('../outside').touch()\n"
            "except PermissionError: pass\n"
            "else: raise SystemExit(1)\n"
            "Path('input').write_bytes(sys.stdin.buffer.read())\n"
            "sys.stdout.buffer.write(Path('input').read_bytes())\n", encoding="utf-8")
        (project / "check.js").write_text("process.stdin.pipe(process.stdout);", encoding="utf-8")
        try:
            if run(project, ["python", "-B", "check.py"], b"ok", {"input": b"xy"}) != (0, b"ok", {"input": b"ok"}):
                raise ValueError("Python 验收沙箱未通过读写边界或输入输出检查")
            if node and run(project, ["node", "check.js"], b"ok", {}) != (0, b"ok", {}):
                raise ValueError("Node.js 验收沙箱未通过输入输出检查")
        except (OSError, subprocess.SubprocessError) as exc:
            raise ValueError(f"无法启动验收沙箱，{exc}") from exc
