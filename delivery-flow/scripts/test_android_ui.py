"""模拟 ADB 与官方 doctor 输出。不启用真实设备、模型、密钥或网络。"""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
import zlib

import android_device
import android_ui as ui
from project_init import wizard
from test_evidence_media import png
from test_flow import C1, RID, FlowCase, flow, profile_text


PACKAGE = "org.example.demo"
SERIAL = "emulator-5554"
NODE = b'<node package="org.example.demo" resource-id="org.example.demo:id/open" ' \
       b'text="Open" enabled="true" password="false" bounds="[10,20][40,60]"/>'
TREE = b"<hierarchy>" + NODE + b"</hierarchy>"
TAP = {"tap": {"id": PACKAGE + ":id/open"}, "xy": [101, 202]}
PLAN = {"package": PACKAGE, "task": "Open", "steps": [TAP], "expect": {"text": "Open"}}


class DeviceChoiceTest(unittest.TestCase):
    def setUp(self):
        self.targets = {SERIAL: ("device", "1", PACKAGE), "phone": ("device", "1", PACKAGE)}
        self.calls = []
        for item in (patch("project_tools.find_external", return_value="adb"),
                     patch("subprocess.run", side_effect=self.adb)):
            item.start()
            self.addCleanup(item.stop)

    def adb(self, cmd, **kwargs):
        self.calls.append(cmd)
        if cmd == ["adb", "devices"]:
            data = "List of devices attached\n" + "".join(
                f"{key}\t{values[0]}\n" for key, values in self.targets.items())
        else:
            self.assertEqual(cmd[:2], ["adb", "-s"])
            serial = cmd[2]
            state, boot, focus = self.targets[serial]
            self.assertEqual(state, "device")
            if cmd[3:] == ["get-state"]:
                data = state
            elif cmd[3:5] == ["shell", "getprop"]:
                data = {"sys.boot_completed": boot, "ro.kernel.qemu": "1" if serial.startswith("127.") else ""}.get(cmd[-1], "")
            elif cmd[3:5] == ["shell", "dumpsys"]:
                data = f"mCurrentFocus=Window{{abc u0 {focus}/.Main}}"
            else:
                self.fail("选机不能启动应用、执行测试或采集画面")
        return subprocess.CompletedProcess(cmd, 0, data.encode(), b"")

    def test_prefers_physical_even_when_emulator_listed_first(self):
        self.assertEqual(ui.select_device(Path.cwd()), ("phone", "physical"))
        device = ui.Device(Path.cwd(), "auto", PACKAGE)
        device.connect()
        self.assertEqual(device.serial, "phone")
        self.assertEqual(device.adb, ["adb", "-s", "phone"])

    def test_unusable_phones_fall_back_before_any_actions(self):
        for phone in (("offline", "1", PACKAGE), ("unauthorized", "1", PACKAGE),
                      ("device", "0", PACKAGE), ("device", "1", "other.package")):
            self.targets["phone"] = phone
            with self.subTest(phone=phone):
                self.assertEqual(ui.select_device(Path.cwd(), PACKAGE), (SERIAL, "emulator"))

    def test_physical_only_never_operates_on_fallback_or_pinned_emulator(self):
        self.targets.pop("phone")
        for serial in ("auto", SERIAL):
            device = ui.Device(Path.cwd(), serial, PACKAGE)
            device.physical_only = True
            with self.assertRaisesRegex(ValueError, "仅限真机"):
                device.connect()

    def test_detects_network_emulator_and_never_changes_pinned_device(self):
        self.targets["127.0.0.1:5555"] = self.targets.pop(SERIAL)
        self.assertEqual(ui.select_device(Path.cwd()), ("phone", "physical"))
        self.targets["phone"] = ("device", "1", "other.package")
        with self.assertRaisesRegex(ValueError, "前台"):
            ui.Device(Path.cwd(), "phone", PACKAGE).connect()
        self.assertEqual(ui.select_device(Path.cwd(), PACKAGE), ("127.0.0.1:5555", "emulator"))

    def test_device_is_pinned_even_if_a_phone_comes_online_later(self):
        self.targets["phone"] = ("offline", "0", PACKAGE)
        device = ui.Device(Path.cwd(), "auto", PACKAGE)
        device.connect()
        self.targets["phone"] = ("device", "1", PACKAGE)
        device.connect()
        self.assertEqual(device.serial, SERIAL)
        self.assertEqual(self.calls.count(["adb", "devices"]), 1)

    def test_failed_connection_check_skips_unavailable_phone(self):
        original = android_device.run_adb

        def check(command, *args):
            if command[-1] == "phone" and args == ("get-state",):
                raise ValueError("设备断开")
            return original(command, *args)

        with patch.object(android_device, "run_adb", side_effect=check):
            self.assertEqual(ui.select_device(Path.cwd()), (SERIAL, "emulator"))

    def test_no_online_device(self):
        self.targets.clear()
        with self.assertRaisesRegex(ValueError, "真机|模拟器"):
            ui.select_device(Path.cwd())


class AndroidTest(unittest.TestCase):
    def setUp(self):
        home = tempfile.TemporaryDirectory()
        self.addCleanup(home.cleanup)
        self.root = Path(home.name).resolve() / "project"
        self.root.mkdir()
        self.cli = self.root.parent / "artemis.exe"
        self.cli.touch()
        self.plan = self.root / "test.json"
        wizard(self.root, patch=dict(kind="new", platforms=["android"], artemis="existing", decision="tools"))
        self.calls = []
        self.xml = TREE
        self.focus = PACKAGE
        self.doctor = {"verdict": "blocked", "checks": [
            {"id": "gemini_api_key", "required": True, "status": "fail", "detail": "PRIVATE"}]}
        self.model_failed = False
        self.start_patch("project_tools.find_external", return_value="adb")
        self.start_patch("subprocess.run", side_effect=self.run_command)
        self.start_patch("android_device.time.sleep")

    def start_patch(self, name, **kwargs):
        item = patch(name, **kwargs)
        self.addCleanup(item.stop)
        return item.start()

    def run_command(self, cmd, **kwargs):
        self.calls.append(cmd)
        if cmd[0] == self.cli:
            self.assertEqual(kwargs["env"]["ARTEMIS_HELPER_AUTO_INSTALL"], "false")
            if cmd[1] == "doctor":
                return subprocess.CompletedProcess(cmd, int(self.doctor["verdict"] != "ready"),
                                                   json.dumps(self.doctor), "")
            self.assertEqual(cmd[1:5], ["run", "--standalone", "--device-serial", SERIAL])
            return subprocess.CompletedProcess(cmd, int(self.model_failed), "PRIVATE", "PRIVATE")
        self.assertEqual(cmd[:3], ["adb", "-s", SERIAL])
        args = cmd[3:]
        output = b""
        if args == ["get-state"]:
            output = b"device\n"
        elif args[:2] == ["shell", "dumpsys"]:
            output = f"mCurrentFocus=Window{{abc u0 {self.focus}/.Main}}".encode()
        elif args[:2] == ["exec-out", "cat"]:
            output = self.xml
        elif args[:2] == ["shell", "input"]:
            if self.xml is None:
                self.fail("不应操作设备")
        elif args[:2] == ["shell", "uiautomator"] and self.xml is None:
            return subprocess.CompletedProcess(cmd, 1, b"", b"unavailable")
        return subprocess.CompletedProcess(cmd, 0, output, b"")

    def session(self, data=PLAN, **kwargs):
        self.plan.write_text(json.dumps(data), encoding="utf-8")
        return ui.Session(self.root, SERIAL, self.plan, artemis=self.cli, allow_model=True, **kwargs)

    def test_missing_model_falls_back_using_selector_instead_of_coordinates(self):
        run = self.session()
        run.prepare(False)
        self.assertEqual(run.report["backend"], "uiautomator")
        self.assertEqual(run.report["reasons"], ["model_unavailable"])
        self.assertEqual(run.perform(10), 0)
        self.assertEqual([c[5:] for c in self.calls if "input" in c], [["tap", "25", "40"]])
        self.assertNotIn("PRIVATE", str(run.report))
        self.assertEqual(len([c for c in self.calls if c[0] == self.cli]), 1)
        self.assertEqual(sum("rmdir" in c for c in self.calls), sum("dump" in c for c in self.calls))

    def test_ready_model_is_first_but_its_failure_never_replays_local_actions(self):
        self.doctor["checks"][0]["status"] = "pass"
        self.doctor["verdict"] = "ready"
        self.model_failed = True
        run = self.session()
        run.prepare(False)
        self.assertEqual(run.report["backend"], "artemis")
        self.assertEqual(run.perform(10), 1)
        self.assertFalse(any("input" in c for c in self.calls))
        self.assertEqual(sum("dump" in c for c in self.calls), 1)  # 仅预检控件断言能否执行
        self.assertNotIn("PRIVATE", str(run.report))

    def test_ready_model_still_checks_visible_result_without_running_local_steps(self):
        self.doctor["verdict"] = "ready"
        self.doctor["checks"][0]["status"] = "pass"
        run = self.session(dict(PLAN, expect={"id": "missing"}))
        run.prepare(False)
        self.assertEqual(run.perform(10), 1)
        self.assertEqual(run.report["backend"], "artemis")
        self.assertEqual(run.report["ui_assertion"], "failed")
        self.assertEqual(sum(c[1] == "run" for c in self.calls), 1)
        self.assertFalse(any("input" in c for c in self.calls))

    def test_skipped_or_not_authorized_model_never_runs(self):
        run = self.session()
        run.allow_model = False
        run.prepare(False)
        self.assertEqual(run.report["backend"], "uiautomator")
        (self.root / "workspace/project-init/wizard.json").write_text(
            json.dumps({"answers": {"artemis": "skip", "decision": "execute", "platforms": ["android"]}}))
        self.session().prepare(False)
        self.assertFalse(any(c[0] == self.cli for c in self.calls))

    def test_required_artemis_blocks_before_any_ui_action(self):
        run = self.session(required=True)
        with self.assertRaisesRegex(ValueError, "不能降级"):
            run.prepare(False)
        self.assertFalse(any("input" in c or "dump" in c for c in self.calls))

    def test_adb_requires_all_coordinates_and_independent_readback(self):
        self.xml = b"invalid"
        run = self.session(dict(package=PACKAGE, steps=[TAP, {"swipe": [1, 2, 3, 4]}, {"back": True}]))
        run.prepare(True)
        self.assertEqual(run.report["backend"], "adb")
        self.assertEqual(run.perform(10), 0)
        self.assertEqual([c[5:] for c in self.calls if "input" in c],
                         [["tap", "101", "202"], ["swipe", "1", "2", "3", "4"], ["keyevent", "KEYCODE_BACK"]])
        with self.assertRaisesRegex(ValueError, "回读"):
            self.session(dict(package=PACKAGE, steps=[TAP])).prepare(False)
        with self.assertRaisesRegex(ValueError, "人工验证"):
            self.session(dict(package=PACKAGE, steps=[TAP, {"tap": TAP["tap"]}])).prepare(True)
        with self.assertRaisesRegex(ValueError, "人工验证"):
            self.session().prepare(True)

    def test_model_does_not_execute_if_the_required_assertion_is_unavailable(self):
        self.doctor["verdict"] = "ready"
        self.doctor["checks"][0]["status"] = "pass"
        self.xml = None
        with self.assertRaisesRegex(ValueError, "控件断言"):
            self.session().prepare(False)
        self.assertFalse(any(c[1] == "run" or "input" in c for c in self.calls))

    def test_device_or_foreground_loss_never_selects_coordinates(self):
        run = self.session()
        self.focus = "other.app"
        with self.assertRaisesRegex(ValueError, "前台"):
            run.prepare(False)
        self.assertFalse(any("dump" in c or c[0] == self.cli for c in self.calls))
        with patch.object(ui.Device, "call", return_value=b"offline"), self.assertRaisesRegex(ValueError, "未就绪"):
            run.prepare(False)
        self.assertFalse(any("input" in c for c in self.calls))

    def test_foreign_tree_or_password_only_is_never_a_coordinate_fallback(self):
        for xml in (TREE.replace(b"org.example.demo", b"foreign.app"),
                    TREE.replace(b'password="false"', b'password="true"')):
            self.xml = xml
            with self.assertRaisesRegex(ValueError, "目标应用节点"):
                self.session(dict(package=PACKAGE, steps=[TAP])).prepare(True)
        self.assertFalse(any("input" in c for c in self.calls))

    def test_lost_tree_ambiguous_or_missing_control_is_not_a_reason_to_replay(self):
        run = self.session()
        run.prepare(False)
        for xml in (None, TREE.replace(NODE, NODE + NODE), TREE.replace(b"id/open", b"id/other")):
            self.xml = xml
            with self.assertRaises(ValueError):
                run.perform(10)
        self.assertFalse(any("input" in c for c in self.calls))

    def test_wrong_outcome_is_a_failed_assertion_not_a_fallback(self):
        run = self.session(dict(PLAN, expect={"text": "Different"}))
        run.prepare(False)
        self.assertEqual(run.perform(10), 1)
        self.assertEqual(run.report["ui_assertion"], "failed")
        self.assertEqual(sum("input" in c for c in self.calls), 1)

    def test_invalid_actions_fail_before_contact(self):
        for step in ({"shell": "id"}, {"tap": {"text": ""}}, {"tap": TAP["tap"], "xy": [1, True]},
                     {"swipe": [1, 2, -3, 4]}, {"tap": {"id": "a", "text": "b"}}):
            with self.assertRaises(ValueError):
                self.session(dict(PLAN, steps=[step]))
        self.assertFalse(self.calls)


class AndroidEvidenceTest(FlowCase):
    def setUp(self):
        super().setUp()
        for mock in (patch("device_leases.REGISTRY", self.root / "registry.json"),
                     patch("device_leases.tempfile.gettempdir", return_value=str(self.root))):
            mock.start()
            self.addCleanup(mock.stop)
        self.write_profile(profile_text().replace("Artemis", "Android SDK"))
        self.start_legacy()
        for stage in ("tech-design", "test-planning", "test-case-review", "implementation"):
            opts = {"tech_grade": "light"} if stage == "tech-design" else {}
            self.assertTrue(self.advance(stage, **opts)[0])
        self.plan = self.root / "plan.json"
        self.plan.write_text(json.dumps({"package": PACKAGE, "steps": [TAP]}))
        self.image = png(zlib.compress(b"\x00\x00\x00\x00"))

    def record(self, script):
        with patch("project_tools.find_external", return_value="adb"), patch.object(ui.Device, "connect"), \
                patch.object(android_device, "select_device", return_value=(SERIAL, "emulator")), \
                patch.object(ui.Device, "guard"), patch.object(ui.Device, "tree", return_value=None), \
                patch.object(ui.Device, "step") as step, patch("evidence_capture._adb", return_value=self.image):
            result = self.flow.record_evidence(RID, "TC-01", build=C1, environment="隔离模拟器", summary="回读",
                                               ui_plan=self.plan, android=SERIAL, command=[sys.executable, "-c", script])
        return result, step.call_count

    def test_auto_device_is_shared_by_capture_and_readback(self):
        script = ("import os,pathlib; assert os.environ['ANDROID_SERIAL']=='emulator-5554'; "
                  "p=pathlib.Path(os.environ['VOLVRA_EVIDENCE_DIR'])/'readback.json'; "
                  "p.write_text('{\"expected\":1,\"actual\":1}')")
        for options in ({"ui_plan": self.plan}, {"package": PACKAGE, "android": "auto"}):
            with self.subTest(options=options), patch("project_tools.find_external", return_value="adb"), \
                    patch.object(android_device, "select_device", return_value=(SERIAL, "emulator")) as choose, \
                    patch.object(ui.Device, "call", return_value=b"device"), patch.object(ui.Device, "guard"), \
                    patch.object(ui.Device, "tree", return_value=None), patch.object(ui.Device, "step"), \
                    patch("evidence_capture._adb", return_value=self.image) as adb:
                result = self.flow.record_evidence(RID, "TC-01", build=C1, environment="测试包", summary="回读",
                                                   command=[sys.executable, "-c", script], **options)
                self.assertEqual(result["status"], "passed", result)
                self.assertEqual(result["device"], SERIAL)
                self.assertIn("模拟器", result["environment"])
                choose.assert_called_once()
                self.assertTrue(all(args.args[0][-1] == SERIAL for args in adb.call_args_list))

    def test_no_device_records_unverified_without_running_test(self):
        with patch("project_tools.find_external", return_value="adb"), \
                patch.object(android_device, "select_device", side_effect=ValueError("没有可用设备")), \
                patch("evidence_capture._run") as run:
            result = self.flow.record_evidence(RID, "TC-01", build=C1, environment="隔离测试", summary="回读",
                                               ui_plan=self.plan, command=["test"])
            self.assertEqual(result["status"], "unverified")
            self.assertIsNone(result["device"])
            run.assert_not_called()

    def test_adb_fallback_bound_to_evidence_and_assertion(self):
        script = ("import os,pathlib; assert os.environ['ANDROID_SERIAL']=='emulator-5554'; "
                  "p=pathlib.Path(os.environ['VOLVRA_EVIDENCE_DIR'])/'readback.json'; "
                  "p.write_text('{\"expected\":1,\"actual\":1}')")
        result, actions = self.record(script)
        self.assertEqual((actions, result["case_status"]), (1, "passed"), result)
        self.assertEqual(result["android_ui"]["backend"], "adb")
        self.assertEqual(sum(f["kind"] == "screenshot" for f in result["files"]), 2)
        self.assertEqual(self.record("pass")[0]["status"], "unverified")
        self.assertEqual(self.record("exit(1)")[0]["case_status"], "failed")
        self.assertEqual(self.record(script)[0]["case_status"], "unstable")

    def test_required_tool_unavailable_is_archived_without_running_steps(self):
        self.write_profile(profile_text())
        result, actions = self.record("exit(1)")
        self.assertEqual((actions, result["status"]), (0, "unverified"))
        self.assertIn("不能降级", result["summary"])

    def test_original_exec_never_enters_ui_router(self):
        with patch.object(ui.Session, "prepare") as choose:
            result = self.flow.record_evidence(RID, "TC-01", build=C1, environment="本机", summary="原有用例",
                                               command=[sys.executable, "-c", "exit(3)"])
        self.assertEqual(result["exit_code"], 3)
        self.assertEqual(result["status"], "failed")
        self.assertNotIn("android_ui", result)
        choose.assert_not_called()

    def test_data_case_requires_readback_before_device_access(self):
        with patch.object(ui.Device, "connect") as connect, self.assertRaisesRegex(flow.FlowError, "回读"):
            self.flow.record_evidence(RID, "TC-01", build=C1, environment="隔离设备", summary="回读",
                                      ui_plan=self.plan, android=SERIAL)
        connect.assert_not_called()

    def test_auto_selection_cannot_capture_an_unspecified_package(self):
        with patch.object(android_device, "select_device") as select, self.assertRaisesRegex(flow.FlowError, "package"):
            self.flow.record_evidence(RID, "TC-01", build=C1, environment="隔离设备", summary="回读",
                                      android="auto", command=["test"])
        select.assert_not_called()

    def test_cli_parses_ui_plan_and_preserves_command_arguments(self):
        args = flow.build_parser().parse_args(["evidence", RID, "TC-01", "--build", C1, "--environment", "A",
                                               "--summary", "检查", "--android", SERIAL, "--ui-plan", str(self.plan),
                                               "--exec", "test", "--record"])
        self.assertEqual(args.ui_plan, self.plan)
        self.assertFalse(args.record)
        self.assertEqual(args.test_command, ["test", "--record"])


class PinnedToolTest(FlowCase):
    def test_changing_the_working_profile_cannot_drop_a_pinned_requirement(self):
        pinned = self.init_project()
        self.write_profile(profile_text().replace("Artemis", "Android SDK"))
        self.assertTrue(self.flow.requires_artemis({"knowledge_commit": pinned}))
        self.assertFalse(self.flow.requires_artemis({}))
