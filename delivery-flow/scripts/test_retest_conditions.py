"""用临时资产、模拟设备和原始执行记录核对补测条件，不连接真实设备。"""
from contextlib import nullcontext
from unittest.mock import patch

import android_device
import capture_pool
import qa_evidence as qa
import retest_conditions as conditions
from test_flow import C1, RID, FlowCase, flow


class RetestConditionsTest(FlowCase):
    def setUp(self):
        super().setUp()
        self.write(qa.PLAN, "### TC-01 读取索引\n- 追溯：4.1.1\n- 取证：data\n")
        path = self.req / qa.PLAN
        self.case = qa.read_cases(path)[0]
        plan = dict(cases=[self.case], sha256=qa.digest(path))
        self.data = dict(requirement_id=RID, stage="verification", status="running", mode="auto",
                         build_commit=C1, revision=0, delivery_version=6, history=[],
                         evidence=dict(plan=plan, runs={}))
        self.flow.save_state(RID, self.data)
        self.config = self.req / "flow/capture.json"
        self.real_select = capture_pool.select
        patcher = patch("capture_pool.select", return_value=nullcontext(("test-phone", "physical")))
        self.select = patcher.start()
        self.addCleanup(patcher.stop)

    def record(self, **options):
        return self.flow.record_evidence(RID, "TC-01", build=C1, environment="隔离环境",
                                         summary="缺少授权设备", **options)

    def check(self, condition, config=None, cache=None):
        return conditions.check(self.req, self.data, self.case, condition, config or {},
                                {} if cache is None else cache)

    def policy(self, rule):
        self.data["test_policies"] = [dict(rule=rule, scope="索引", cases=["TC-01"], defects=[])]
        self.flow.save_state(RID, self.data)

    def test_explicit_wait_only_for_unstarted_import(self):
        for options in (dict(command=["check"]), dict(status="passed"), dict(status="failed"),
                        dict(status="unverified", log=self.req / "missing.log"),
                        dict(status="unverified", readback=self.req / "missing.json"),
                        dict(status="unverified", screenshot=["missing.png"]),
                        dict(status="unverified", recording=["missing.mp4"])):
            with self.subTest(options=options), self.assertRaisesRegex(flow.FlowError, "wait-for"):
                self.record(wait_for="device", **options)
        self.assertFalse(self.state()["evidence"]["runs"])
        self.assertEqual(self.record(status="unverified", wait_for="physical")["wait_for"], "physical")
        self.select.assert_not_called()

    def test_conflicting_conditions_rejected_and_device_target_narrowed(self):
        self.policy("physical-only")
        with self.assertRaisesRegex(flow.FlowError, "冲突"):
            self.record(status="unverified", wait_for="emulator")
        self.assertEqual(self.record(status="unverified")["wait_for"], "physical")
        self.assertEqual(self.record(status="unverified", wait_for="device")["wait_for"], "physical")
        self.assertEqual(self.record(status="unverified", wait_for="manual")["wait_for"], "manual")
        self.data.pop("test_policies")
        for target, request in (("host", "device"), ("physical", "emulator"), ("emulator", "physical")):
            with self.subTest(target=target), self.assertRaisesRegex(ValueError, "冲突"):
                case = dict(self.case, performance={"environment": target})
                conditions.registration(self.req, self.data, case, {}, request)

    def test_infer_only_eligible_imports_including_legacy(self):
        self.assertEqual(self.record(status="unverified")["wait_for"], "manual")
        case = dict(self.case, tags=["device"])
        old = dict(status="unverified", source="import", files=[])
        self.assertEqual(conditions.condition(self.data, case, old), "device")
        self.assertEqual(conditions.condition(self.data, self.case, old), "manual")
        self.assertEqual(conditions.registration(self.req, self.data, case, {}), "device")
        for change in (dict(source="command"), dict(status="failed"), dict(status="passed"),
                       dict(source="interrupted", wait_for="physical"),
                       dict(files=[dict(kind="log")], wait_for="device"), dict(device="phone"),
                       dict(script_run={"script": "test.py"}), dict(exit_code=0)):
            with self.subTest(change=change):
                self.assertEqual(conditions.condition(self.data, case, {**old, **change}), "manual")
        self.assertTrue(self.check("manual"))
        self.select.assert_not_called()

    def test_no_device_probes_for_deferred_restricted_or_unconfigured_scope(self):
        self.assertTrue(self.check("physical", {"devices": "emulator"}))
        self.assertTrue(self.check("device", {"devices": "none"}))
        self.data["intake"] = [{"key": "performance-device"}]
        self.assertTrue(self.check("device"))
        self.policy("physical-only")
        self.assertTrue(self.check("device", {"devices": "emulator"}))
        self.policy("defer")
        self.assertTrue(self.check("device", {"devices": "auto"}))
        self.select.assert_not_called()

    def test_manual_confirmation_keeps_the_known_app_and_device_restrictions(self):
        def check(config):
            return conditions.check(self.req, self.data, self.case, "manual", config, {},
                                    package="org.test", confirmed=True)
        self.assertTrue(check({"devices": "none"}))
        self.select.assert_not_called()
        self.assertEqual(check({"devices": "physical"}), "")
        self.assertEqual(self.select.call_args.kwargs["package"], "org.test")
        self.assertEqual(self.select.call_args.args[2]["devices"], "physical")

    def test_actual_ui_action_prevents_automatic_replay_even_if_wait_for_is_present(self):
        row = dict(status="unverified", source="command", files=[], wait_for="device")
        self.assertTrue(conditions.unstarted(dict(row, android_ui={"backend": "manual", "completed_steps": 0})))
        for changed in (dict(android_ui={"completed_steps": 1}), dict(android_ui={"backend": "artemis"}),
                        dict(device_kind="physical")):
            with self.subTest(changed=changed):
                self.assertEqual(conditions.condition(self.data, self.case, {**row, **changed}), "manual")

    def test_cache_is_scoped_to_device_range_and_dispatch(self):
        cache = {}
        config = {"serials": ["phone"], "devices": "auto"}
        self.select.side_effect = [ValueError("真机未连接"), capture_pool.Busy(),
                                   nullcontext(("phone", "physical"))]
        for _ in range(2):
            self.assertIn("真机", self.check("physical", config, cache))
        self.assertEqual(self.select.call_count, 1)
        self.assertEqual(self.select.call_args.args[2], {"serials": ["phone"], "devices": "physical"})
        self.assertFalse(self.select.call_args.kwargs["touch"])
        self.assertIn("使用", self.check("physical", {"serials": ["other"]}, cache))
        self.assertEqual(self.check("physical", config), "")
        self.assertEqual(self.select.call_count, 3)
        self.assertEqual(config["devices"], "auto")

    def test_probe_timeout_is_shared_and_does_not_change_capture_timeout(self):
        with patch("android_device.time.monotonic", side_effect=[10, 11, 16]), \
                patch("android_device.subprocess.run") as run:
            run.return_value.returncode = 0
            with android_device.probe_budget(5):
                android_device.run_adb(["adb"], "devices")
                self.assertEqual(run.call_args.kwargs["timeout"], 4)
                with self.assertRaisesRegex(ValueError, "超时"):
                    android_device.run_adb(["adb"], "get-state")
                self.assertEqual(run.call_count, 1)
            android_device.run_adb(["adb"], "devices")
            self.assertEqual(run.call_args.kwargs["timeout"], 20)

    def test_resources_need_a_known_dependency_and_preflight(self):
        self.assertTrue(self.check("resources"))
        config = {"cases": {"TC-01": {"scripts": ["check.py"]}}}
        flow.write_json(self.config, config)
        self.assertEqual(self.record(status="unverified")["wait_for"], "resources")
        self.assertTrue(self.check("resources", config))
        with patch.object(qa, "capture") as capture:
            self.assertEqual(self.record(command=["check"])["wait_for"], "resources")
            (self.root / "check.py").write_bytes(b"if [")
            self.assertTrue(self.check("resources", config))
            (self.root / "check.py").write_bytes(b"raise RuntimeError('never run')")
            self.assertEqual(self.check("resources", config), "")
            self.assertEqual(self.record(command=["python", "-c", "if ["])["wait_for"], "manual")
            capture.assert_not_called()
        self.select.assert_not_called()

    def test_device_recovery_checks_only_authorized_booted_idle_phone(self):
        online = []
        config = {"serials": ["test-phone"]}

        def adb(cmd, *args):
            if args == ("devices",):
                return b"other-phone device\nemulator-5554 device\n" + b"".join(online)
            self.assertEqual(cmd, ["adb", "-s", "test-phone"])
            if args == ("get-state",):
                return b"device"
            self.assertEqual(args[:2], ("shell", "getprop"))
            return b"1" if args[-1] == "sys.boot_completed" else b"0"

        with patch("project_tools.find_external", return_value="adb"), patch("android_device.run_adb", adb), \
                patch.object(capture_pool, "select", self.real_select), \
                patch("device_leases.tempfile.gettempdir", return_value=str(self.root)):
            self.assertTrue(self.check("physical", config))
            online.append(b"test-phone device\n")
            with capture_pool.device_lock("test-phone"):
                self.assertIn("使用", self.check("physical", config))
            self.assertEqual(self.check("physical", config), "")

    def test_performance_requires_assets_and_matching_environment(self):
        self.case["performance"] = {"environment": "physical"}
        self.assertEqual(conditions.registration(self.req, self.data, self.case, {}), "physical")
        self.assertIn("脚本", self.check("physical"))
        self.data["case_assets"] = {"TC-01": {"scripts": ["measure.py"], "fixtures": ["sample.txt"]}}
        (self.root / "measure.py").write_bytes(b"pass")
        self.assertTrue(self.check("physical"))
        self.select.assert_not_called()
        (self.root / "sample.txt").write_bytes(b"sample")
        self.assertEqual(self.check("resources"), "")
        self.assertEqual(self.select.call_args.args[2]["devices"], "physical")

    def test_only_pre_start_device_failure_can_trigger_retest(self):
        with patch("project_tools.find_external", return_value="adb"), \
                patch("android_device.select_device", side_effect=ValueError("没有可用设备")) as choose, \
                patch("qa_evidence.capture", side_effect=ValueError("设备断开")) as capture, \
                patch("device_leases.tempfile.gettempdir", return_value=str(self.root)):
            options = {"command": ["check"], "package": "org.test"}
            self.assertEqual(self.record(**options)["wait_for"], "device")
            self.assertEqual(self.record(android="fixed", **options)["wait_for"], "manual")
            capture.assert_not_called()
            choose.side_effect = None
            choose.return_value = ("test-phone", "physical")
            row = self.record(**options)
            self.assertEqual(row["wait_for"], "manual")
            self.assertEqual(conditions.condition(self.data, self.case, row), "manual")
            capture.assert_called_once()
