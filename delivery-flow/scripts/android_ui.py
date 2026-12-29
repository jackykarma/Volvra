"""在指定的隔离 Android 设备上选一次执行方式。测试开始后绝不换工具重放。"""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import time

import capture_pool
import project_tools
from android_device import Device, select_device, validate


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
        if args.select and (args.inspect or args.android != "auto"):
            parser.error("--select 只用于自动选机，不能同时指定设备或检查控件")
        config = capture_pool.load(args.resources) if args.resources else {}
        if args.select:
            req = args.resources.parent.parent if args.resources else None
            with capture_pool.select(args.root.resolve(), req, config, package=args.package) as (serial, kind):
                print(json.dumps({"serial": serial, "kind": kind}))
            return 0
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
