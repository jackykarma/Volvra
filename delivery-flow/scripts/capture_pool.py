"""按已授权的设备和隔离样本分配取证任务。租约随进程退出自动释放。"""
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import sys
import tempfile
import time
from contextlib import ExitStack, contextmanager

import android_ui
from evidence_media import check_media


class Busy(ValueError):
    """任务未开始，可安全等待，不自动重放已经执行的命令。"""


@contextmanager
def lock(path, *, wait=0):
    path.parent.mkdir(parents=True, exist_ok=True)
    deadline = time.monotonic() + wait
    with path.open("a+b") as file:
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


def case_lock(req, case):
    if not re.fullmatch(r"TC-\d+", case):
        raise ValueError("取证须指定有效用例")
    return lock(req / "flow" / "leases" / f"{case}.lock")


def _memory_mib():
    try:
        if sys.platform == "win32":
            import ctypes
            data = (ctypes.c_ulonglong * 8)()
            data[0] = ctypes.sizeof(data)
            if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(data)):
                return data[2] >> 20
        elif Path("/proc/meminfo").is_file():
            for line in Path("/proc/meminfo").read_text().splitlines():
                if line.startswith("MemAvailable:"):
                    return int(line.split()[1]) >> 10
        else:
            return os.sysconf("SC_AVPHYS_PAGES") * os.sysconf("SC_PAGE_SIZE") >> 20
    except (AttributeError, OSError, ValueError):
        pass
    return None


def budget(root, config):
    cpus = os.cpu_count() or 1
    memory = _memory_mib()
    disk = shutil.disk_usage(root).free >> 20
    # 已运行的测试环境，不负责新建或清理模拟器。未知内存时仅派发一项。
    workers = min(config.get("workers", 4), max(cpus // 2, 1),
                  max(1, (memory or 0) // 1024), max(1, disk // 3072))
    return {"cpu": cpus, "available_mib": memory, "disk_mib": disk, "workers": workers}


def load(path):
    config = json.loads(path.read_text(encoding="utf-8-sig"))
    if (not isinstance(config, dict) or config.keys() - {"devices", "serials", "workers", "cases"}
            or config.get("devices", "auto") not in ("auto", "physical", "emulator", "none")):
        raise ValueError("取证配置须限定 devices、serials、workers 和 cases")
    if "serials" in config:
        ids = config["serials"]
        if not isinstance(ids, list) or not ids or not all(
                isinstance(v, str) and android_ui.SERIAL.fullmatch(v) and v != "auto" for v in ids):
            raise ValueError("serials 须为有效的设备白名单")
    if "workers" in config and (type(config["workers"]) is not int or not 1 <= config["workers"] <= 32):
        raise ValueError("workers 需为 1 到 32 的整数")
    cases = config.get("cases", {})
    if not isinstance(cases, dict):
        raise ValueError("cases 应为按用例编号登记的对象")
    for key, item in cases.items():
        if (not re.fullmatch(r"TC-\d+", key) or not isinstance(item, dict)
                or item.keys() - {"lane", "fixtures", "scripts", "ui_plan", "recording_ms"}
                or not isinstance(item.get("lane", ""), str)
                or any(not isinstance(item.get(k, []), list) for k in ("fixtures", "scripts"))
                or type(item.get("recording_ms", 0)) is not int or item.get("recording_ms", 0) < 0):
            raise ValueError(f"{key} 取证配置无效")
    return config


def _file(root, name):
    if not isinstance(name, str) or not name:
        raise ValueError("请填写项目内的样本或脚本路径")
    path = (root / name).resolve()
    if not path.is_relative_to(root.resolve()) or not path.is_file() or not path.stat().st_size:
        raise ValueError("样本或脚本为空、缺失或超出项目目录")
    return path


def _compile(source, name):
    try:
        compile(source, name, "exec")
    except (SyntaxError, ValueError) as exc:
        raise ValueError("测试脚本语法错误，修正后再执行") from exc


def preflight(root, item, command=None):
    """检查用例实际依赖，不运行脚本，不把文件名当作样本标识。"""
    ids = set()
    for fixture in item.get("fixtures", []):
        if not isinstance(fixture, dict) or fixture.keys() - {"id", "path", "min_ms"}:
            raise ValueError("测试素材须声明 id、path，可指定 min_ms")
        key = fixture.get("id")
        if not isinstance(key, str) or not key.strip() or key.strip() in ids:
            raise ValueError("测试素材标识缺失或重复")
        ids.add(key.strip())
        path = _file(root, fixture.get("path"))
        duration = fixture.get("min_ms", 0)
        if type(duration) is not int or duration < 0:
            raise ValueError("min_ms 须为非负整数")
        if duration or path.suffix.lower() in (".mp4", ".webm", ".png", ".jpg", ".jpeg"):
            try:
                check_media(path, min_ms=duration)
            except ValueError as exc:
                raise ValueError(f"测试素材不符合要求，{exc}") from exc
    for name in item.get("scripts", []):
        path = _file(root, name)
        if path.suffix.lower() == ".py":
            _compile(path.read_bytes(), path.name)
    if command and len(command) > 1 and re.fullmatch(
            r"python(?:\d+(?:\.\d+)?)?(?:\.exe)?", Path(command[0]).name, re.I):
        if command[1] == "-c" and len(command) > 2:
            _compile(command[2], "<command>")
        elif str(command[1]).endswith(".py"):
            path = (root / command[1]).resolve()
            if not path.is_file():
                raise ValueError("测试脚本缺失")
            _compile(path.read_bytes(), path.name)
    if "ui_plan" in item:
        path = _file(root, item["ui_plan"])
        plan = android_ui.validate(json.loads(path.read_text(encoding="utf-8-sig")))
        if not isinstance(plan.get("package"), str) or not re.fullmatch(
                r"[a-zA-Z0-9_]+(?:\.[a-zA-Z0-9_]+)+", plan["package"]):
            raise ValueError("UI 计划的测试应用包名无效")


def inspect(root, config, cases):
    planned = {c["id"] for c in cases}
    errors = {}
    for key, item in config.get("cases", {}).items():
        try:
            if key not in planned:
                raise ValueError("未包含在当前测试计划内")
            preflight(root, item)
        except (OSError, ValueError) as exc:
            errors[key] = str(exc)
    return {**budget(root, config), "devices": config.get("devices", "auto"),
            "unchecked": sorted(planned - config.get("cases", {}).keys()), "issues": errors}


def _reserve_device(stack, root, device, config):
    kind = config.get("devices", "auto")
    serials = config.get("serials")
    if kind == "none" or device.physical_only and kind == "emulator":
        raise ValueError("本次设备范围不允许执行该用例")
    if device.physical_only:
        kind = "physical"
    specific = device.serial != "auto"
    if specific:
        if serials and device.serial not in serials:
            raise ValueError("指定设备不在白名单内")
        serials = [device.serial]
    occupied = set()
    while True:
        try:
            serial, selected = android_ui.select_device(root, device.package, serials=serials,
                                                        kind=kind, exclude=occupied)
        except ValueError as exc:
            if occupied:
                raise Busy("匹配的测试设备在用，请等待交接后再派发") from exc
            raise
        # 不在锁文件名中泄露序列号。同一台宿主机的不同工作树也要互斥。
        key = hashlib.sha256(serial.encode()).hexdigest()
        try:
            stack.enter_context(lock(Path(tempfile.gettempdir()) / "volvra-device-locks" / key))
            break
        except Busy:
            occupied.add(serial)
    device.serial = serial
    device.adb = [device.path, "-s", serial]
    device.required_kind = selected


@contextmanager
def workers(root, req, config, case, options):
    """同一设备、同一个数据环境串行。没有明确隔离的本地命令共用一个环境。"""
    locks = req / "flow" / "leases"
    item = config.get("cases", {}).get(case, {})
    with ExitStack() as stack:
        for n in range(budget(root, config)["workers"]):
            try:
                stack.enter_context(lock(locks / f"worker-{n}.lock"))
                break
            except Busy:
                continue
        else:
            raise Busy("取证并发已达当前资源上限，请等待空闲名额")
        device = options.get("device")
        if device:
            _reserve_device(stack, root, device, config)
            options["android"] = device.serial
        elif options.get("android"):
            raise ValueError("自动调度须用 --package 或 --ui-plan 限定应用")
        lane = item.get("lane", "").strip() or (None if device else "local")
        if lane:
            key = hashlib.sha256(lane.encode()).hexdigest()
            stack.enter_context(lock(locks / f"lane-{key}.lock"))
        yield


def classify(errors, status, code, restriction):
    """提供下一步操作，测试断言和回读不一致始终保留失败。"""
    if status == "passed":
        return None
    if status == "failed":
        return {"kind": "assertion" if not code else "execution",
                "action": "保留失败，核对断言、退出码和样本。确认产品缺陷后立即登记，禁止重跑覆盖。"}
    if restriction:
        return {"kind": "policy", "action": "保留延期或真机限制，待用户解除或环境具备后再测。"}
    message = " ".join(errors)
    for pattern, kind, action in (
            ("脚本|控件|选择器|UI 计划|无法执行", "script", "修正脚本或选择器，核实操作是否已生效。"),
            ("样本|素材", "fixture", "核对素材标识、格式和时长，重新准备隔离样本。"),
            ("设备|ADB|超时|前台|模拟器", "environment", "核实设备及环境，只重排尚未开始的操作。")):
        if re.search(pattern, message, re.I):
            return {"kind": kind, "action": action}
    return {"kind": "evidence", "action": "按本次日志补齐原件。不能确认已完成的操作不得自动重放。"}

def signature(root, config, case, cache=None):
    """绑定影响断言的环境和素材。并发数不改变用例语义。"""
    item = config.get("cases", {}).get(case, {})
    inputs = {"devices": config.get("devices", "auto"), "serials": config.get("serials"),
              "case": item, "files": {}}
    cache = {} if cache is None else cache
    names = list(item.get("scripts", []))
    if "ui_plan" in item:
        names.append(item["ui_plan"])
    for fixture in item.get("fixtures", []):
        if not isinstance(fixture, dict):
            raise ValueError("素材配置不完整")
        names.append(fixture.get("path"))
    for name in names:
        path = _file(root, name)
        if path not in cache:
            with path.open("rb") as stream:
                h = hashlib.sha256()
                for block in iter(lambda: stream.read(1024 * 1024), b""):
                    h.update(block)
                cache[path] = h.hexdigest()
        inputs["files"][name] = cache[path]
    return hashlib.sha256(json.dumps(inputs, sort_keys=True).encode()).hexdigest()
