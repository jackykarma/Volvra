"""跨进程锁、设备租约与专用模拟器的登记核对。"""
from contextlib import contextmanager
from datetime import datetime
import hashlib
import json
from pathlib import Path
import sys
import tempfile
import time

import android_device
import project_tools


REGISTRY = Path.home() / ".volvra" / "emulators.json"


class Busy(ValueError):
    """任务未开始，可安全等待，不自动重放已经执行的命令。"""


@contextmanager
def lock(path, *, wait=0, host_slot=False):
    # Windows 的独占字节锁不要求写入内容。受限进程仍须与其他工作树竞争同一宿主名额。
    if host_slot and sys.platform == "win32" and path.is_file():
        handle = path.open("rb")
    else:
        path.parent.mkdir(parents=True, exist_ok=True)
        handle = path.open("a+b")
    deadline = time.monotonic() + wait
    with handle as file:
        while True:
            try:
                if sys.platform == "win32":
                    import msvcrt
                    file.seek(0)
                    msvcrt.locking(file.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(file, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except OSError as exc:
                if time.monotonic() >= deadline:
                    raise Busy("资源在用，请稍后重试。已产生原件时先用 evidence-report --recover 核对") from exc
                time.sleep(0.05)
        yield


@contextmanager
def device_lock(serial):
    key = hashlib.sha256(serial.encode()).hexdigest()
    # 与旧版临时锁互斥。另用用户目录防止工作树指定不同的 TMP。
    with lock(Path(tempfile.gettempdir()) / "volvra-device-locks" / key), \
            lock(REGISTRY.parent / "locks" / key):
        yield


def now():
    return datetime.now().astimezone().isoformat(timespec="seconds")


def read_registry():
    return json.loads(REGISTRY.read_text(encoding="utf-8")) if REGISTRY.exists() else {}


def write_registry(rows):
    pending = REGISTRY.with_suffix(".tmp")
    pending.write_text(json.dumps(rows, ensure_ascii=False, indent=2), encoding="utf-8")
    pending.replace(REGISTRY)


def console(root, serial, name=None):
    adb = project_tools.find_external(root, "adb")
    if not adb:
        raise ValueError("找不到可信的 ADB")
    command = [adb, "-s", serial]
    lines = android_device.run_adb(command, "emu", "avd", "name").decode("utf-8").strip().splitlines()
    if len(lines) != 2 or lines[1] != "OK" or not lines[0] or name and lines[0] != name:
        raise ValueError("模拟器名称与登记不符，请核对端口及 AVD")
    return command, lines[0]


def check_emulator(root, req, serial, *, touch=False):
    """选机时只读。取得设备租约后重查，拒绝旁路、串用或覆盖故障现场。"""
    if not REGISTRY.is_file():
        return
    with lock(REGISTRY.with_suffix(".lock"), wait=5):
        rows = read_registry()
        owner = str(req.resolve()) if req else None
        own = [s for s, r in rows.items() if r.get("owner") == owner and owner]
        row = rows.get(serial, {})
        if ((own and serial not in own) or row.get("owner") and row["owner"] != owner
                or row.get("hold")):
            raise Busy("模拟器已分配或保留现场")
        if row.get("owner"):
            console(root, serial, row["avd"])
            if touch:
                row["last_used"] = now()
                write_registry(rows)
        elif any(r.get("owner") for r in rows.values()):
            _, name = console(root, serial)
            if any(r.get("owner") and r["avd"] == name for r in rows.values()):
                raise Busy("已有登记的 AVD 改用了其他端口，请先核对归属")
