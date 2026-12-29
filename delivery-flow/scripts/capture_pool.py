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
from types import SimpleNamespace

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


@contextmanager
def device_lock(serial):
    import emulator_pool
    key = hashlib.sha256(serial.encode()).hexdigest()
    # 与旧版临时锁互斥。另用用户目录防止工作树指定不同的 TMP。
    with lock(Path(tempfile.gettempdir()) / "volvra-device-locks" / key), \
            lock(emulator_pool.REGISTRY.parent / "locks" / key):
        yield


def _memory_mib():
    """返回可用物理内存和 Windows 可提交余量，未知值与耗尽的 0 分开。"""
    try:
        if sys.platform == "win32":
            import ctypes
            # MEMORYSTATUSEX 首两个 DWORD 共占 8 字节，后续为七个 DWORDLONG。
            data = (ctypes.c_ulonglong * 8)()
            data[0] = ctypes.sizeof(data)
            if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(data)):
                return data[2] >> 20, data[4] >> 20
        elif Path("/proc/meminfo").is_file():
            for line in Path("/proc/meminfo").read_text().splitlines():
                if line.startswith("MemAvailable:"):
                    return int(line.split()[1]) >> 10, None
        else:
            pages, size = os.sysconf("SC_AVPHYS_PAGES"), os.sysconf("SC_PAGE_SIZE")
            if pages >= 0 and size > 0:
                return pages * size >> 20, None
    except (AttributeError, IndexError, OSError, ValueError):
        pass
    return None, None


RESERVE_MIB = 1024


def capacity():
    available, commit = _memory_mib()
    free = min((m for m in (available, commit) if m is not None), default=None)
    # 物理内存尚有余量时，Windows 也可能已无法为 JVM 或模拟器提交内存。
    slots = 1 if free is None else min(32, max(0, (free - RESERVE_MIB) // 1024))
    out = {"available_mib": available, "commit_available_mib": commit,
           "headroom_mib": free, "host_workers": slots}
    if not slots:
        out["resource_issue"] = f"宿主可用内存余量 {free} MiB，低于 2048 MiB。暂停新任务，待资源恢复后重试"
    return out


@contextmanager
def host_worker(limits):
    """同一用户的工程与取证共用名额。只锁定分配过程，进程退出时名额自动释放。"""
    import emulator_pool
    slots = limits["host_workers"]
    if not slots:
        raise Busy(limits["resource_issue"])
    folder = emulator_pool.REGISTRY.parent / "locks"
    with ExitStack() as worker:
        with lock(folder / "admission.lock", wait=5):
            # 余量缩小时仍需计入原来占用高编号的任务。
            active = 0
            for path in folder.glob("host-*.lock"):
                try:
                    with lock(path):
                        pass
                except Busy:
                    active += 1
            if active >= slots:
                raise Busy(f"本机已有 {active} 项工程或取证任务，当前上限 {slots}，请等待空闲名额后重试")
            for n in range(slots):
                try:
                    worker.enter_context(lock(folder / f"host-{n}.lock"))
                    break
                except Busy:
                    continue
            else:
                raise Busy("宿主任务名额已满，请稍后重试")
        yield


def budget(root, config):
    cpus = os.cpu_count() or 1
    limits = capacity()
    disk = shutil.disk_usage(root).free >> 20
    workers = min(config.get("workers", 4), max(cpus // 2, 1),
                  limits["host_workers"], max(1, disk // 3072))
    return {**limits, "cpu": cpus, "disk_mib": disk, "workers": workers}


def load(path):
    config = json.loads(path.read_text(encoding="utf-8-sig"))
    if (not isinstance(config, dict) or config.keys() - {
            "devices", "serials", "workers", "cases", "emulator_limit", "parallel_reason"}
            or config.get("devices", "auto") not in ("auto", "physical", "emulator", "none")):
        raise ValueError("取证配置中的设备范围或字段无效")
    if "serials" in config:
        ids = config["serials"]
        if not isinstance(ids, list) or not ids or not all(
                isinstance(v, str) and android_ui.SERIAL.fullmatch(v) and v != "auto" for v in ids):
            raise ValueError("serials 须为有效的设备白名单")
    limit = config.get("emulator_limit", 1)
    reason = config.get("parallel_reason", "")
    if type(limit) is not int or limit not in (1, 2) or not isinstance(reason, str):
        raise ValueError("emulator_limit 只能为 1 或 2，parallel_reason 须为文本")
    if limit == 2 and (not reason.strip() or config.get("devices") in ("physical", "none")
                       or len({s for s in config.get("serials", []) if re.fullmatch("emulator-[0-9]+", s)}) != 2):
        raise ValueError("并行使用两台模拟器须明确列出两台设备并填写隔离理由 parallel_reason")
    if "workers" in config and (type(config["workers"]) is not int or not 1 <= config["workers"] <= 32):
        raise ValueError("workers 需为 1 到 32 的整数")
    cases = config.get("cases", {})
    if not isinstance(cases, dict):
        raise ValueError("cases 应为按用例编号登记的对象")
    for key, item in cases.items():
        if (not re.fullmatch(r"TC-\d+", key) or not isinstance(item, dict)
                or item.keys() - {"lane", "setup", "fixtures", "scripts", "ui_plan", "recording_ms"}
                or not isinstance(item.get("lane", ""), str)
                or not isinstance(item.get("setup", ""), str)
                or any(not isinstance(item.get(k, []), list) for k in ("fixtures", "scripts"))
                or type(item.get("recording_ms", 0)) is not int or item.get("recording_ms", 0) < 0):
            raise ValueError(f"{key} 取证配置无效")
    return config


def _file(root, name, label="样本或脚本"):
    if not isinstance(name, str) or not name:
        raise ValueError(f"请填写项目内的{label}路径")
    path = (root / name).resolve()
    if not path.is_relative_to(root.resolve()) or not path.is_file() or not path.stat().st_size:
        raise ValueError(f"{label}为空、缺失或超出项目目录")
    return path


def _compile(source, name):
    try:
        compile(source, name, "exec")
    except (SyntaxError, ValueError) as exc:
        raise ValueError("测试脚本语法错误，修正后再执行") from exc


def preflight(root, item, command=None, *, checked=None):
    """检查用例实际依赖，不运行脚本，不把文件名当作样本标识。"""
    ids = set()
    checked = set() if checked is None else checked
    for fixture in item.get("fixtures", []):
        if not isinstance(fixture, dict) or fixture.keys() - {"id", "path", "min_ms"}:
            raise ValueError("测试素材须声明 id、path，可指定 min_ms")
        key = fixture.get("id")
        if not isinstance(key, str) or not key.strip() or key.strip() in ids:
            raise ValueError("测试素材标识缺失或重复")
        ids.add(key.strip())
        path = _file(root, fixture.get("path"), "测试素材")
        duration = fixture.get("min_ms", 0)
        if type(duration) is not int or duration < 0:
            raise ValueError("测试素材 min_ms 须为非负整数")
        if duration or path.suffix.lower() in (".mp4", ".webm", ".png", ".jpg", ".jpeg"):
            try:
                if (path, duration) not in checked:
                    check_media(path, min_ms=duration)
                    checked.add((path, duration))
            except ValueError as exc:
                raise ValueError(f"测试素材不符合要求，{exc}") from exc
    for name in item.get("scripts", []):
        path = _file(root, name, "测试脚本")
        if path.suffix.lower() == ".py" and path not in checked:
            _compile(path.read_bytes(), path.name)
            checked.add(path)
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
        path = _file(root, item["ui_plan"], "UI 计划")
        try:
            plan = android_ui.validate(json.loads(path.read_text(encoding="utf-8-sig")))
        except ValueError as exc:
            raise ValueError(f"UI 计划无效，{exc}") from exc
        if not isinstance(plan.get("package"), str) or not re.fullmatch(
                r"[a-zA-Z0-9_]+(?:\.[a-zA-Z0-9_]+)+", plan["package"]):
            raise ValueError("UI 计划的测试应用包名无效")


def inspect(root, config, cases):
    planned = {c["id"] for c in cases}
    errors, checked = {}, set()
    for key, item in config.get("cases", {}).items():
        try:
            if key not in planned:
                raise ValueError("未包含在当前测试计划内")
            preflight(root, item, checked=checked)
        except (OSError, ValueError) as exc:
            errors[key] = str(exc)
    return {**budget(root, config), "devices": config.get("devices", "auto"),
            "emulator_limit": config.get("emulator_limit", 1),
            "unchecked": sorted(planned - config.get("cases", {}).keys()), "issues": errors}


def _dependencies(root, item):
    """按实际文件分组，素材的标识和时长要求也影响试跑能否复用。"""
    fixtures = tuple((f["id"], (root / f["path"]).resolve(), f.get("min_ms", 0))
                     for f in item.get("fixtures", []))
    scripts = tuple((root / path).resolve() for path in item.get("scripts", []))
    ui = (root / item["ui_plan"]).resolve() if "ui_plan" in item else None
    return fixtures, scripts, ui


def _blocker(result, paused):
    if result is None:
        return {"kind": "restore", "action": "先恢复原始记录并核对现场，禁止自动重放。"}
    if result["status"] == "unverified":
        recovery = result.get("recovery") or {}
        if recovery.get("kind") in ("environment", "script", "fixture"):
            return recovery
        if not paused and result.get("source") != "interrupted":
            return {"kind": "unverified", "action": "核对共用环境和缺失原件，确认可执行后补齐试跑证据。"}


def _isolated(result, cause, item):
    """只有导入预检或明确尚未发出操作的故障可按依赖隔离。"""
    import retest_conditions
    kind = cause["kind"]
    declared = (kind == "fixture" and item.get("fixtures")
                or kind == "script" and (item.get("scripts") or item.get("ui_plan")))
    return declared and (result.get("source") == "import" or retest_conditions.unstarted(result))


def schedule(req, state, action, results):
    """同环境先派一条实际用例。共用同一次取证，保留各专项独立核对范围。"""
    import flow_policy
    import qa_evidence
    delivery = action["delivery"]
    tasks = action["quality"].get("tasks", {})
    scopes = {}
    for name in ("device", "ui", "api"):
        task = tasks.get(name)
        if task and isinstance(task.get("scope"), list) and not task.get("skip_reason"):
            scopes[name] = set(task["scope"])
            task.update(pending_capture=[], shared_capture={})
    todo = [key for batch in delivery["test_batches"].values() for key in batch]
    out = {"ready": [], "pilots": [], "waiting": {}, "issues": {}, "owners": {}, "blocked": {}}
    delivery["capture"] = out
    if not todo:
        return
    try:
        path = qa_evidence.local(req, "flow/capture.json")
        config = load(path) if path.exists() else {}
    except (ValueError, OSError) as exc:
        out["issues"]["capture.json"] = str(exc)
        return
    root = req.parents[1]
    out.update(budget(root, config), emulator_limit=config.get("emulator_limit", 1))
    if not out["workers"]:
        out["issues"]["host"] = out["resource_issue"]
        return
    cases = {c["id"]: c for c in state["evidence"]["plan"]["cases"]}
    items = config.get("cases", {})
    paused = set(action["quality"].get("live", {}).get("paused_cases", []))
    conditions = action.get("retests", {}).get("conditions", {})
    groups, proven, blocked, cache, checked = {}, set(), {}, {}, set()
    for key in [*results, *todo]:
        if key not in cases or key in paused and key not in results:
            continue
        rule = flow_policy.restriction(state, key)
        if rule == "defer" or rule == "physical-only" and config.get("devices") in ("emulator", "none"):
            if key not in results:
                out["issues"][key] = "仅登记未验证，遵守延期或真机限制"
            continue
        item = items.get(key, {})
        try:
            if key not in results:
                preflight(root, item, checked=checked)
            # 同一台设备上的功能试跑不能证明性能测量可用。已开始的操作仍保留原分组。
            environment = cases[key].get("performance", {}).get("environment")
            waiting_for = conditions.get(key)
            target = ("performance", environment) if environment else (
                waiting_for if waiting_for in ("physical", "emulator", "device") else None)
            shared = (rule, target, item.get("setup", ""), item.get("lane", "").strip())
            if key in results and (cause := _blocker(results[key], key in paused)):
                # 部分共用的依赖逐条预检。独立试跑不受另一组的专用脚本或素材影响。
                scope = _dependencies(root, item) if _isolated(results[key], cause, item) else None
                blocked.setdefault((shared, scope), {})[key] = cause
                continue
            group = (shared, _dependencies(root, item), tuple(sorted(cases[key]["requires"])),
                     item.get("recording_ms", 0))
            if key not in results:
                groups.setdefault(group, []).append(key)
            elif (key not in paused and results[key]["status"] == "passed"
                  and results[key].get("capture_signature") == signature(root, config, key, cache)):
                proven.add(group)
        except (ValueError, OSError, TypeError, KeyError, RuntimeError) as exc:
            out["issues"][key] = str(exc)
    ready = set()
    for group, members in groups.items():
        shared, dependencies, *_ = group
        blockers = {**blocked.get((shared, None), {}), **blocked.get((shared, dependencies), {})}
        if blockers:
            pilot = next(iter(blockers))
            waiting = out["waiting"].setdefault(pilot, [])
            waiting.extend(members)
            report = out["blocked"].setdefault(pilot, {
                "cases": waiting, "causes": {},
                "resume_when": "核对同组阻塞原因和已执行操作，解除共因并核实试跑原件后再派发。"})
            report["causes"].update(blockers)
        elif group in proven:
            ready.update(members)
        else:
            pilot, *others = members
            ready.add(pilot)
            out["pilots"].append(pilot)
            if others:
                out["waiting"][pilot] = others
    for key in todo:
        if key not in ready:
            continue
        out["ready"].append(key)
        agents = [name for name in scopes if key in scopes[name]]
        out["owners"][key] = agents[0] if agents else "qa"
        if agents:
            tasks[agents[0]]["pending_capture"].append(key)
            for other in agents[1:]:
                tasks[other]["shared_capture"][key] = agents[0]


def _reserve_device(stack, root, req, device, config, *, touch=True):
    import emulator_pool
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
        if serial in occupied:
            raise Busy("匹配的测试设备在用")
        try:
            with ExitStack() as candidate:
                candidate.enter_context(device_lock(serial))
                if selected == "emulator":
                    for n in range(config.get("emulator_limit", 1)):
                        try:
                            candidate.enter_context(device_lock(f"emulator-slot/{n}"))
                            break
                        except Busy:
                            continue
                    else:
                        raise Busy("模拟器名额在用")
                    emulator_pool.check(root, req, serial, touch=touch)
                stack.enter_context(candidate.pop_all())
            break
        except Busy:
            occupied.add(serial)
    device.serial = serial
    device.adb = [device.path, "-s", serial]
    device.required_kind = selected


@contextmanager
def select(root, req, config, *, package=None, serial="auto", touch=False):
    target = SimpleNamespace(serial=serial, package=package, physical_only=False, path=None)
    with ExitStack() as stack:
        _reserve_device(stack, root, req, target, config, touch=touch)
        yield target.serial, target.required_kind


@contextmanager
def probe(root, resources, config, device):
    """未提供配置的只读试采同样不能占用已登记、保留或正在测试的设备。"""
    if resources:
        with workers(root, resources.parent.parent, config, "", {"device": device}):
            yield
    else:
        with host_worker(capacity()), ExitStack() as stack:
            _reserve_device(stack, root, None, device, config)
            yield


@contextmanager
def workers(root, req, config, case, options):
    """同一设备、同一个数据环境串行。没有明确隔离的本地命令共用一个环境。"""
    locks = req / "flow" / "leases"
    item = config.get("cases", {}).get(case, {})
    limits = budget(root, config)
    with host_worker(limits), ExitStack() as stack:
        for n in range(limits["workers"]):
            try:
                stack.enter_context(lock(locks / f"worker-{n}.lock"))
                break
            except Busy:
                continue
        else:
            raise Busy("取证并发已达当前资源上限，请等待空闲名额")
        device = options.get("device")
        if device:
            _reserve_device(stack, root, req, device, config)
            options["android"] = device.serial
        elif options.get("android"):
            raise ValueError("自动调度须用 --package 或 --ui-plan 限定应用")
        lane = item.get("lane", "").strip()
        if lane:
            stack.enter_context(device_lock("lane/" + lane))
        if lane == "local" or not lane and not device:
            stack.enter_context(lock(locks / ("lane-" + hashlib.sha256(b"local").hexdigest() + ".lock")))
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
