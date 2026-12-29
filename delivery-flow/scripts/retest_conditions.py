"""根据未执行记录与当前授权检查补测条件。只读选机和预检，不执行用例。"""
import capture_pool
import flow_policy

CHOICES = ("physical", "emulator", "device", "resources", "manual")
DEVICES = ("physical", "emulator", "device")


def _target(state, case, requested=None):
    """取性能要求、限真机策略和等待条件的交集。普通功能不主动探测设备。"""
    target = case.get("performance", {}).get("environment")
    physical = any(p["rule"] == "physical-only" and case["id"] in p["cases"]
                   for p in flow_policy.effective(state))
    if physical:
        if target in ("emulator", "host"):
            raise ValueError("性能目标环境与限真机要求冲突")
        target = "physical"
    if requested in DEVICES:
        if target == "host" or (target and requested not in (target, "device")):
            raise ValueError("等待设备与性能目标或限真机要求冲突")
        return target or requested
    if target == "host":
        return None
    return target or ("device" if "device" in case.get("tags", []) else None)


def _resources(root, state, case, item):
    import case_resources
    asset = state.get("case_assets", {}).get(case["id"], {})
    if case.get("performance") and not asset.get("scripts"):
        return "缺少已登记的性能测量脚本"
    try:
        capture_pool.preflight(root, item)
        if any(row["status"] != "valid" for group in case_resources.scan(root, asset).values()
               for row in group.values()):
            return "用例资产中的样本或脚本缺失或无效"
    except (OSError, ValueError, TypeError, RuntimeError):
        return "取证配置中的样本、脚本或 UI 计划未通过预检"
    return ""


def _declared(state, case, item):
    asset = state.get("case_assets", {}).get(case["id"], {})
    return any(item.get(k) or asset.get(k) for k in ("scripts", "fixtures")) or bool(item.get("ui_plan"))


def registration(req, state, case, config, requested=None):
    """用于未执行的导入记录。仅预检已声明的资源，不靠备注中的关键词猜测。"""
    if requested is not None and requested not in CHOICES:
        raise ValueError("无效的补测等待条件")
    if requested in ("manual", "resources"):
        return requested
    try:
        target = _target(state, case, requested)
    except ValueError:
        if requested:
            raise
        return "manual"
    if target:
        return target
    item = config.get("cases", {}).get(case["id"], {})
    if _declared(state, case, item) and _resources(req.parents[1], state, case, item):
        return "resources"
    return "manual"


def preflight_failure(req, state, case, item, device):
    if not _declared(state, case, item) or not _resources(req.parents[1], state, case, item):
        return "manual"
    if device:
        return _target(state, case, "device")
    return "resources"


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


def condition(state, case, run):
    """旧命令缺少操作起点，保守处理。仅无附件的未执行导入可按旧计划推断。"""
    if not unstarted(run):
        return "manual"
    if "wait_for" in run:
        return run["wait_for"] if run["wait_for"] in CHOICES else "manual"
    if run["source"] == "import":
        try:
            return _target(state, case) or "manual"
        except ValueError:
            pass
    return "manual"


def check(req, state, case, condition, config, cache, *, package=None, confirmed=False):
    """返回受阻原因，空串表示可派发。缓存只在一次调度内复用，不保留设备号。"""
    if flow_policy.restriction(state, case["id"]) == "defer":
        return "用户已延期，待解除后再测"
    if condition not in CHOICES or condition == "manual" and not confirmed:
        return "请核实现场和所缺条件，避免重复执行"
    item = config.get("cases", {}).get(case["id"], {})
    if condition == "resources" and not _declared(state, case, item):
        return "尚未登记可预检的脚本、样本或 UI 计划"
    if issue := _resources(req.parents[1], state, case, item):
        return issue
    try:
        target = _target(state, case, condition)
    except ValueError as exc:
        return str(exc)
    if not target and (package or item.get("ui_plan")) and not case.get("performance"):
        target = "device"
    if not target:
        return ""
    if "devices" not in config and any(i["key"] in ("emulator", "performance-device")
                                       for i in state.get("intake", [])):
        return "请先按已有设备约定配置 flow/capture.json"
    allowed = config.get("devices", "auto")
    if allowed == "none" or (target != "device" and allowed not in ("auto", target)):
        return "所需设备不在当前允许范围内"
    kind = allowed if target == "device" else target
    key = (kind, tuple(config.get("serials", [])), config.get("emulator_limit", 1), package)
    if key not in cache:
        try:
            with capture_pool.select(req.parents[1], req, {**config, "devices": kind},
                                     package=package, touch=False) as (_, actual):
                cache[key] = "" if kind in ("auto", actual) else "设备类型与补测条件不符"
        except capture_pool.Busy:
            cache[key] = "匹配的测试设备正在使用"
        except (ValueError, OSError):
            cache[key] = "没有可用的" + {"physical": "测试真机", "emulator": "测试模拟器", "auto": "测试设备"}[kind]
            if package:
                cache[key] += "，请同时核对测试应用是否在前台"
    return cache[key]
