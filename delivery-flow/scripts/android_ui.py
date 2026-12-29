"""在指定的隔离 Android 设备上选一次执行方式。测试开始后绝不换工具重放。"""
import argparse
from contextlib import contextmanager
from contextvars import ContextVar
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys
import time
from uuid import uuid4
from xml.etree import ElementTree

import project_tools


ATTR = {"id": "resource-id", "text": "text", "desc": "content-desc"}
NAMES = {"uiautomator": "UI Automator", "artemis": "Artemis", "adb": "ADB", "manual": "待人工验证"}
REASONS = {
    "artemis_not_requested": "本次未启用 Artemis",
    "model_unavailable": "模型凭据不可用",
    "model_unknown": "无法确认模型配置",
    "diagnostic_unavailable": "无法核实 Artemis 诊断或授权",
    "degraded": "Artemis 诊断降级",
    "blocked": "Artemis 诊断未通过",
    "hierarchy_unavailable": "控件树不可用",
    "device_unavailable": "设备或前台应用未就绪",
    "artemis_execution_failed": "Artemis 执行失败",
}


def selector(value):
    return (isinstance(value, dict) and len(value) == 1 and value.keys() <= ATTR.keys()
            and all(isinstance(s, str) and s.strip() for s in value.values()))


def coordinates(values, size):
    return (isinstance(values, list) and len(values) == size
            and all(type(n) is int and 0 <= n <= 32767 for n in values))


def validate(data):
    if not isinstance(data, dict) or data.keys() - {"package", "task", "steps", "expect"}:
        raise ValueError("UI 计划仅允许 package、task、steps、expect，不接受命令或凭据")
    if "task" in data and (not isinstance(data["task"], str) or not data["task"].strip()):
        raise ValueError("Artemis 任务描述不能为空")
    if "expect" in data and not selector(data["expect"]):
        raise ValueError("expect 应指定唯一的 id、text 或 desc")
    steps = data.get("steps", [])
    if not isinstance(steps, list) or len(steps) > 100:
        raise ValueError("steps 应为最多 100 步的列表")
    for step in steps:
        if isinstance(step, dict):
            if (step.keys() in ({"tap"}, {"tap", "xy"}) and selector(step["tap"])
                    and ("xy" not in step or coordinates(step["xy"], 2))):
                continue
            if step.keys() == {"swipe"} and coordinates(step["swipe"], 4):
                continue
            if step.keys() == {"back"} and step["back"] is True:
                continue
        raise ValueError("无效 UI 步骤，请使用 tap（可附 xy）、swipe 或 back")
    if not steps and not data.get("task") and "expect" not in data:
        raise ValueError("UI 计划至少需要操作或控件断言")
    return data


SERIAL = re.compile(r"[a-zA-Z0-9_:.+-]+")
_probe_deadline = ContextVar("probe_deadline", default=None)


@contextmanager
def probe_budget(seconds):
    """一次调度的只读补测探测共用时限，不改变正式取证的超时设置。"""
    token = _probe_deadline.set(time.monotonic() + seconds)
    try:
        yield
    finally:
        _probe_deadline.reset(token)


def _adb(command, *args):
    if not command:
        raise ValueError("未找到可信的 ADB")
    timeout = 20
    if (deadline := _probe_deadline.get()) is not None:
        timeout = min(timeout, deadline - time.monotonic())
        if timeout <= 0:
            raise ValueError("本轮设备检查已超时")
    try:
        result = subprocess.run([*command, *args], capture_output=True, stdin=subprocess.DEVNULL, timeout=timeout)
    except (OSError, subprocess.TimeoutExpired):
        raise ValueError("ADB 不可用或超时") from None
    if result.returncode:
        raise ValueError("指定设备上的 ADB 操作未完成")
    return result.stdout


def _kind(adb, serial):
    if re.fullmatch(r"emulator-[0-9]+", serial):
        return "emulator"
    for prop in ("ro.kernel.qemu", "ro.boot.qemu"):
        if _adb(adb, "shell", "getprop", prop).strip() == b"1":
            return "emulator"
    return "physical"


def _foreground(adb, package):
    windows = _adb(adb, "shell", "dumpsys", "window", "windows").decode("utf-8", "replace")
    focus = next((s for s in windows.splitlines() if "mCurrentFocus=" in s), "")
    if not re.search(r"\s" + re.escape(package) + "/", focus):
        raise ValueError("目标应用不在前台，停止操作和取证")


def select_device(root, package=None, *, serials=None, kind="auto", exclude=()):
    """测试开始前只读选机。安装前可只检查系统，采集时还须匹配前台应用。"""
    if kind not in ("auto", "physical", "emulator"):
        raise ValueError("不在允许的设备范围内")
    path = project_tools.find_external(root, "adb")
    if not path:
        raise ValueError("未找到可信的 ADB")
    rows = _adb([path], "devices").decode("utf-8", "replace").splitlines()
    online = {parts[0] for row in rows if len(parts := row.split()) >= 2 and parts[1] == "device"
              and SERIAL.fullmatch(parts[0]) and parts[0] not in exclude
              and (serials is None or parts[0] in serials)}
    fallback = None
    for serial in sorted(online, key=lambda s: (s.startswith("emulator-"), s)):
        if kind == "emulator" and not serial.startswith("emulator-") and not serials:
            continue  # 未指定白名单时不向可能是真机的设备发命令
        adb = [path, "-s", serial]
        try:
            if (_adb(adb, "get-state").strip() != b"device"
                    or _adb(adb, "shell", "getprop", "sys.boot_completed").strip() != b"1"):
                continue
            actual = _kind(adb, serial)
            if kind not in ("auto", actual):
                continue
            if package:
                _foreground(adb, package)
        except ValueError:
            continue
        if actual == "physical":
            return serial, actual
        if fallback is None:
            fallback = serial, actual
    if fallback:
        return fallback
    message = "没有可用的测试真机或模拟器"
    raise ValueError(message + ("，请核对测试应用是否在前台" if package else ""))


class Device:
    def __init__(self, root, serial, package):
        if not SERIAL.fullmatch(serial or "") or not isinstance(package, str) or not re.fullmatch(
                r"[a-zA-Z0-9_]+(?:\.[a-zA-Z0-9_]+)+", package):
            raise ValueError("Android 设备参数或前台应用包名无效")
        self.root = root
        self.kind = None
        self.required_kind = None
        self.physical_only = False
        self.path = project_tools.find_external(root, "adb")
        self.adb = [self.path, "-s", serial] if self.path and serial != "auto" else None
        self.package = package
        self.serial = serial

    def call(self, *args):
        return _adb(self.adb, *args)

    def guard(self):
        _foreground(self.adb, self.package)

    def connect(self):
        if self.serial == "auto":
            if not self.path:
                raise ValueError("未找到可信的 ADB")
            self.serial, self.kind = select_device(self.root, self.package)
            self.adb = [self.path, "-s", self.serial]
        if self.call("get-state").strip() != b"device":
            raise ValueError("指定设备未就绪或未授权")
        self.guard()
        if not self.kind:
            self.kind = _kind(self.adb, self.serial)
        if self.required_kind and self.kind != self.required_kind:
            raise ValueError("设备类型已改变，停止本次执行")
        if self.physical_only and self.kind != "physical":
            raise ValueError("本项仅限真机，已停止操作，保留未验证")

    def tree(self):
        """使用设备自带的 UI Automator。层级只在内存中解析，不导入证据。"""
        self.guard()
        folder = "/data/local/tmp/volvra-ui-" + uuid4().hex
        file = folder + "/window.xml"
        self.call("shell", "mkdir", "-m", "700", folder)
        try:
            try:
                self.call("shell", "uiautomator", "dump", file)
                xml = self.call("exec-out", "cat", file)
            except ValueError:
                xml = b""
        finally:
            self.call("shell", "rm", "-f", file)
            self.call("shell", "rmdir", folder)
        self.guard()
        try:
            if not xml or len(xml) > 8_000_000 or b"<!" in xml:
                return None
            root = ElementTree.fromstring(xml)
        except ElementTree.ParseError:
            return None
        if root.tag != "hierarchy":
            return None
        nodes = [n.attrib for n in root.iter("node") if n.get("package") == self.package
                 and n.get("password") != "true" and n.get("visible-to-user") != "false"]
        if not nodes:
            raise ValueError("控件树没有可核实的目标应用节点，禁止按坐标猜测")
        return nodes

    def matches(self, query):
        key, value = next(iter(query.items()))
        for attempt in range(3):
            if attempt:
                time.sleep(0.4)
            nodes = self.tree()
            if nodes is None:
                raise ValueError("控件树不可用，停止本次操作")
            hits = [n for n in nodes if n.get(ATTR[key]) == value]
            if len(hits) > 1:
                raise ValueError("控件定位不唯一，需核对选择器")
            if hits:
                return hits
        return []

    def step(self, step, backend, deadline):
        if "tap" in step:
            if backend == "uiautomator":
                hits = self.matches(step["tap"])
                if not hits or hits[0].get("enabled") != "true":
                    raise ValueError("目标控件未找到或不可用，禁止猜坐标")
                bounds = re.fullmatch(r"\[(\d+),(\d+)\]\[(\d+),(\d+)\]", hits[0].get("bounds", ""))
                if not bounds:
                    raise ValueError("控件位置不可用")
                x, y, right, bottom = map(int, bounds.groups())
                if right <= x or bottom <= y:
                    raise ValueError("控件没有可点击区域")
                xy = [(x + right) // 2, (y + bottom) // 2]
            else:
                xy = step["xy"]
            args = ["tap", *map(str, xy)]
        elif "swipe" in step:
            args = ["swipe", *map(str, step["swipe"])]
        else:
            args = ["keyevent", "KEYCODE_BACK"]
        self.guard()
        if time.monotonic() >= deadline:
            raise ValueError("UI 操作超时，不再发送动作")
        self.call("shell", "input", *args)
        self.guard()


def diagnose(root, path, version):
    args = argparse.Namespace(root=root, tool="artemis", action="verify", path=path, version=version,
                              confirm=True)
    try:
        report = project_tools.execute(args)
    except (OSError, ValueError, subprocess.SubprocessError):
        return "diagnostic_unavailable"
    if report["model"] != "configured":
        return "model_unavailable" if report["model"] == "unavailable" else "model_unknown"
    return report["status"]


class Session:
    def __init__(self, root, serial, plan, *, artemis=None, version=None, allow_model=False, required=False):
        self.root = root.resolve()
        raw = plan.read_bytes()
        self.data = validate(json.loads(raw.decode("utf-8-sig")))
        self.device = Device(self.root, serial, self.data.get("package"))
        self.artemis = artemis
        self.version = version
        self.allow_model = allow_model
        self.required = required
        self.report = {"backend": "manual", "reasons": [], "completed_steps": 0,
                       "plan_sha256": hashlib.sha256(raw).hexdigest()}

    def summary(self):
        return "，".join([NAMES[self.report["backend"]], *(REASONS[r] for r in self.report["reasons"])])

    def prepare(self, has_readback):
        """只有这里允许切换工具。计划和诊断从不授予模型访问权限。"""
        reasons = self.report["reasons"]
        if "expect" not in self.data and not has_readback:
            raise ValueError("需提供 expect 或独立的 --exec 回读命令")
        try:
            self.device.connect()
        except ValueError:
            reasons.append("device_unavailable")
            raise
        if not self.artemis or not self.allow_model or not self.data.get("task"):
            reasons.append("artemis_not_requested")
        else:
            result = diagnose(self.root, self.artemis, self.version)
            if result == "ready":
                if "expect" in self.data and self.device.tree() is None:
                    raise ValueError("控件断言依赖 UI Automator，未执行 Artemis 任务")
                self.report["backend"] = "artemis"
                return
            reasons.append(result)
        if self.required:
            raise ValueError("项目要求 Artemis，本次无法使用，不能降级代替")
        steps = self.data.get("steps", [])
        if self.data.get("task") and not steps:
            raise ValueError("缺少等价的本地操作步骤，需人工验证")
        if self.device.tree() is not None:
            self.report["backend"] = "uiautomator"
            return
        reasons.append("hierarchy_unavailable")
        if "expect" in self.data or not steps or any("tap" in s and "xy" not in s for s in steps):
            raise ValueError("ADB 不能完整执行原步骤或断言，需人工验证")
        self.report["backend"] = "adb"

    def perform(self, timeout):
        backend = self.report["backend"]
        deadline = time.monotonic() + timeout
        if backend == "artemis":
            path = project_tools.outside(self.root, self.artemis)
            cwd = path.parents[2] if path.parent.parent.name == ".venv" else path.parent
            self.device.guard()
            try:
                project_tools.run([path, "run", "--standalone", "--device-serial", self.device.serial,
                                   "--", self.data["task"]], cwd, timeout)
            except subprocess.TimeoutExpired:
                raise ValueError("Artemis 执行超时，须核实设备现状，不重放") from None
            except ValueError:
                self.report["reasons"].append("artemis_execution_failed")
                return 1
            self.device.guard()
        elif backend in ("uiautomator", "adb"):
            for step in self.data.get("steps", []):
                if time.monotonic() >= deadline:
                    raise ValueError("UI 操作超时，不再发送动作")
                self.device.step(step, backend, deadline)
                self.report["completed_steps"] += 1
        else:
            raise ValueError("自动执行不可用，需人工验证")
        if "expect" in self.data:
            found = bool(self.device.matches(self.data["expect"]))
            self.report["ui_assertion"] = "passed" if found else "failed"
            if not found:
                return 1
        if time.monotonic() >= deadline:
            raise ValueError("UI 操作超时，需核实设备状态")
        return 0


def main():
    parser = argparse.ArgumentParser(description="检查指定隔离设备的 Android UI 能力，不执行测试步骤")
    parser.add_argument("--root", type=Path, default=Path.cwd())
    parser.add_argument("--android", default="auto", help="指定序列号，默认真机优先，其次模拟器")
    parser.add_argument("--package", help="测试应用包名")
    parser.add_argument("--resources", type=Path, help="自动选机时使用的 flow/capture.json")
    parser.add_argument("--select", action="store_true", help="仅选择启动完成的设备，不读取应用控件")
    parser.add_argument("--confirm-device", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--inspect", action="store_true", help="只返回目标应用的非密码控件 ID 和位置")
    args = parser.parse_args()
    try:
        if args.select:
            if args.inspect or args.android != "auto":
                parser.error("--select 只用于自动选机，不能同时指定设备或检查控件")
            config = {}
            if args.resources:
                from capture_pool import load
                config = load(args.resources)
            from capture_pool import select
            req = args.resources.parent.parent if args.resources else None
            with select(args.root.resolve(), req, config, package=args.package) as (serial, kind):
                print(json.dumps({"serial": serial, "kind": kind}))
            return 0
        import capture_pool
        config = capture_pool.load(args.resources) if args.resources else {}
        device = Device(args.root.resolve(), args.android, args.package)
        with capture_pool.probe(args.root.resolve(), args.resources, config, device):
            device.connect()
            nodes = device.tree()
        result = {"adb": True, "uiautomator": nodes is not None, "device_kind": device.kind}
        if args.inspect:
            result["nodes"] = [{"id": n["resource-id"], "bounds": n.get("bounds")}
                               for n in nodes or [] if n.get("resource-id") and n.get("enabled") == "true"]
        print(json.dumps(result, ensure_ascii=False))
        return 0
    except (OSError, ValueError) as exc:
        print(json.dumps({"error": str(exc) if isinstance(exc, ValueError) else "设备检查失败"}, ensure_ascii=False))
        return 1


if __name__ == "__main__":
    sys.exit(main())
