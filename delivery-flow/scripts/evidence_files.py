"""工作目录、取证原件的路径、摘要和执行记录。"""
import hashlib
import json
import os
import re
import secrets
import shutil
import stat
import tempfile
from contextlib import contextmanager
from pathlib import Path

from evidence_media import check_media

EXTENSIONS = {"screenshot": {".png", ".jpg", ".jpeg"}, "recording": {".mp4", ".webm"},
              "readback": {".json"}, "log": {".log", ".txt"}}
PLAN = "quality/test-cases.md"
ROOT = "quality/evidence"
ACCEPTANCE = "quality/acceptance-test.md"
RELEASE = "quality/volvra-release-gate.md"
DEVICES = ("physical", "emulator", "device")


def restricted_windows():
    if os.name != "nt":
        return False
    import ctypes
    # GetCurrentProcessToken() 是 Windows 的当前进程令牌伪句柄。
    return bool(ctypes.windll.advapi32.IsTokenRestricted(ctypes.c_void_p(-4)))


def _remove_readonly(func, name, error):
    # Windows 上独立检出的 Git 对象可能只读。只清理副本里的普通单链接文件。
    path = Path(name)
    if (func is os.unlink and isinstance(error[1], PermissionError) and not path.is_symlink()
            and path.is_file() and path.stat().st_nlink == 1):
        path.chmod(stat.S_IWRITE)
        path.unlink()
    else:
        raise error[1]


@contextmanager
def temporary_directory(parent=None, *, fallback=None):
    """通常保留标准库的私有目录。受限令牌无法设置私有 ACL 时仅继承指定项目目录的权限。"""
    if not restricted_windows():
        with tempfile.TemporaryDirectory(dir=parent, prefix="volvra-") as folder:
            yield Path(folder)
        return

    # Windows 的 mkdtemp 会把权限不足当作重名并不断重试。先对独占随机路径试一次。
    path = Path(parent if parent is not None else fallback).resolve(strict=True) / ("volvra-" + secrets.token_hex(12))
    try:
        path.mkdir(mode=0o700)
    except PermissionError:
        path.mkdir()
    try:
        yield path
    finally:
        shutil.rmtree(path, onerror=_remove_readonly)


def digest(path):
    h = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def local(root, rel):
    """拒绝目录穿越、符号链接和 Windows 目录联接。"""
    path = root.absolute()
    for part in rel.split("/"):
        if not re.fullmatch(r"[a-zA-Z0-9_.-]+", part) or part in (".", ".."):
            raise ValueError(f"非法证据路径 {rel}")
        path /= part
        if path.is_symlink() or path.resolve() != path:
            raise ValueError(f"证据路径含链接 {rel}")
    return path


def check_plan(req, state):
    plan_data = state["evidence"].get("plan")
    if not plan_data or digest(local(req, PLAN)) != plan_data["sha256"]:
        raise ValueError("测试用例与规划阶段不一致，请恢复原文件或修订后重新规划")
    return plan_data["cases"]


def run_path(revision, build, case, run):
    return f"r{revision}/build-{build}/{case}/run-{run:03d}"


def next_number(index, revision, build, case):
    number = 1
    while True:
        rel = run_path(revision, build, case, number)
        if not any(f"{rel}/{name}" in index for name in ("result.json", "interrupted.json")):
            return number
        number += 1


def interrupted(root, index):
    folders = {name.rsplit("/", 1)[0] for name in index}
    return sorted(p.relative_to(root).as_posix() for p in root.glob("r*/build-*/TC-*/run-*")
                  if p.relative_to(root).as_posix() not in folders)


def superseded(evidence, index):
    return index < evidence.get("replan_after", 0)


def current_runs(state):
    evidence = state.get("evidence", {})
    prefix = f"r{state['revision']}/build-{state['build_commit']}/"
    for index, (rel, checksum) in enumerate(evidence.get("runs", {}).items()):
        if rel.startswith(prefix) and not superseded(evidence, index):
            key = rel[len(prefix):].partition("/")[0]
            yield key, rel, checksum


def verdict(statuses):
    latest = statuses[-1] if statuses else "unverified"
    if "failed" in statuses:
        return "unstable" if latest == "passed" else "failed"
    return latest


def unstarted(run):
    """只有无附件的导入、明确在操作前停止的命令，才可考虑再次派发。"""
    ui = run.get("android_ui")
    if ui is not None and (not isinstance(ui, dict) or ui.get("backend") != "manual"
                           or ui.get("completed_steps") != 0):
        return False
    if (run.get("status") != "unverified" or run.get("source") not in ("import", "command")
            or run.get("exit_code") is not None or run.get("script_run") or run.get("device") or run.get("device_kind")
            or not isinstance(run.get("files"), list)
            or any(not isinstance(f, dict) or f.get("kind") != "result" for f in run["files"])):
        return False
    return run["source"] == "import" or run.get("wait_for") in (*DEVICES, "resources")


def check_file(path, kind):
    size = path.stat().st_size
    suffix = path.suffix.lower()
    if not size or suffix not in EXTENSIONS[kind]:
        raise ValueError(f"{path.name} 为空或扩展名不符")
    if kind == "readback":
        data = json.loads(path.read_text(encoding="utf-8-sig"))
        if (not isinstance(data, dict) or not {"expected", "actual"} <= data.keys()
                or data["expected"] is None and data["actual"] is None):
            raise ValueError(f"{path.name} 回读需要 expected 和 actual")
        # 不让 false 和 0 在比较中相等。
        return (json.dumps(data["expected"], sort_keys=True, allow_nan=False)
                == json.dumps(data["actual"], sort_keys=True, allow_nan=False))
    if kind == "log":
        with path.open("rb") as log:
            if not any(block.strip() for block in iter(lambda: log.read(65536), b"")):
                raise ValueError(f"{path.name} 没有执行记录")
    else:
        check_media(path)
    return True
