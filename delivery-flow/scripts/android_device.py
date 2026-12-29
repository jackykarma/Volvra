"""Android 设备发现、ADB 调用、界面计划校验与执行。设备租约由调用方持有。"""
from contextlib import contextmanager
from contextvars import ContextVar
import re
import subprocess
import time
from uuid import uuid4
from xml.etree import ElementTree

import project_tools


ATTR = {"id": "resource-id", "text": "text", "desc": "content-desc"}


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


def run_adb(command, *args):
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
        if run_adb(adb, "shell", "getprop", prop).strip() == b"1":
            return "emulator"
    return "physical"


def _foreground(adb, package):
    windows = run_adb(adb, "shell", "dumpsys", "window", "windows").decode("utf-8", "replace")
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
    rows = run_adb([path], "devices").decode("utf-8", "replace").splitlines()
    online = {parts[0] for row in rows if len(parts := row.split()) >= 2 and parts[1] == "device"
              and SERIAL.fullmatch(parts[0]) and parts[0] not in exclude
              and (serials is None or parts[0] in serials)}
    fallback = None
    for serial in sorted(online, key=lambda s: (s.startswith("emulator-"), s)):
        if kind == "emulator" and not serial.startswith("emulator-") and not serials:
            continue  # 未指定白名单时不向可能是真机的设备发命令
        adb = [path, "-s", serial]
        try:
            if (run_adb(adb, "get-state").strip() != b"device"
                    or run_adb(adb, "shell", "getprop", "sys.boot_completed").strip() != b"1"):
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
        return run_adb(self.adb, *args)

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
