"""用临时项目和模拟设备检查并发、恢复与预检，绝不连接真实设备。"""
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from threading import Barrier
from unittest.mock import patch, Mock

import android_device
import capture_pool as pool
import qa_evidence as qa
from test_evidence_media import mp4
from test_flow import C1, C2, FlowCase, RID, flow


class CapturePoolTest(FlowCase):
    def setUp(self):
        super().setUp()
        self.locks = ExitStack()
        self.locks.enter_context(patch("device_leases.REGISTRY", self.root / "registry.json"))
        self.locks.enter_context(patch("device_leases.tempfile.gettempdir", return_value=str(self.root)))
        self.write(qa.PLAN, "".join(
            f"### TC-0{i} 记录\n- 追溯：4.1.1\n- 取证：data\n" for i in range(1, 4)))
        path = self.req / qa.PLAN
        plan = dict(cases=qa.read_cases(path), sha256=qa.digest(path))
        self.flow.save_state(RID, dict(requirement_id=RID, status="running", stage="verification", history=[],
                                       build_commit=C1, revision=0, evidence=dict(plan=plan, runs={}),
                                       delivery_version=6))
        self.resources = self.req / "flow/capture.json"
        self.config = {"cases": {"TC-01": {"lane": "A"}, "TC-02": {"lane": "B"}, "TC-03": {"lane": "A"}}}
        flow.write_json(self.resources, self.config)

    def tearDown(self):
        self.locks.close()
        super().tearDown()

    def execute(self, case="TC-01", **options):
        return self.flow.record_evidence(RID, case, environment="本地", summary="独立回读", build=C1,
                                         command=["checks"], **options)

    def test_commands_really_overlap_and_commit_an_independent_latest_state(self):
        barrier = Barrier(2, timeout=5)

        def capture(folder, command, **kwargs):
            barrier.wait()
            (folder / "execution.log").write_bytes(b"executed")
            (folder / "readback.json").write_bytes(b'{"expected":42,"actual":42}')
            return 0

        with patch.object(qa, "capture", capture), patch.object(pool, "budget", return_value={"workers": 2, "host_workers": 4}):
            with ThreadPoolExecutor(max_workers=2) as executor:
                rows = list(executor.map(self.execute, ("TC-01", "TC-02")))
        self.assertEqual([row["case_status"] for row in rows], ["passed", "passed"])
        self.assertEqual(len(self.state()["evidence"]["runs"]), 2)
        self.assertEqual(qa.manifest(self.req, self.state()), flow.load_json(self.req / qa.ROOT / "manifest.json"))

    def test_during_capture_no_recovery_no_duplicate_and_no_shared_lane(self):
        def capture(folder, command, **kwargs):
            for other in ("TC-01", "TC-03"):
                with self.assertRaisesRegex(flow.FlowError, "稍后重试"):
                    self.execute(other)
            with self.assertRaisesRegex(flow.FlowError, "稍后重试"):
                self.flow.evidence_report(RID, recover=True)
            with pool.lock(self.req / "flow/.writer.lock"):
                self.flow.save_state(RID, dict(self.state(), progress="keep"))
            (folder / "execution.log").write_bytes(b"fail")
            return 1

        with patch.object(qa, "capture", capture), patch.object(pool, "budget", return_value={"workers": 2, "host_workers": 4}):
            self.assertEqual(self.execute()["status"], "failed")
        self.assertEqual(self.state()["progress"], "keep")
        self.assertFalse(qa.interrupted(self.req / qa.ROOT, self.state()["evidence"]["runs"]))

    def test_stale_result_never_overwrites_new_build(self):
        def change(folder, command, **kwargs):
            self.flow.save_state(RID, dict(self.state(), build_commit=C2))
            return 1
        with patch.object(qa, "capture", change), self.assertRaisesRegex(flow.FlowError, "拒绝沿用"):
            self.execute()
        self.assertEqual(self.state()["build_commit"], C2)
        self.assertFalse(self.state()["evidence"]["runs"])

    def test_low_commit_stops_new_capture_without_an_attempt(self):
        action = {"quality": {"tasks": {"api": {"scope": ["TC-01"]}}},
                  "delivery": {"test_batches": {"risk": ["TC-01"]}}}
        with patch.object(pool, "_memory_mib", return_value=(2561, 3)), patch.object(qa, "capture") as execute:
            pool.schedule(self.req, self.state(), action, {})
            report = action["delivery"]["capture"]
            self.assertEqual((report["workers"], report["ready"]), (0, []))
            self.assertIn("3 MiB", report["issues"]["host"])
            with self.assertRaisesRegex(flow.FlowError, "内存"):
                self.execute()
            execute.assert_not_called()
        self.assertFalse(qa.interrupted(self.req / qa.ROOT, self.state()["evidence"]["runs"]))
        self.assertEqual(self.state()["evidence"]["runs"], {})

    def test_host_limit_drops_even_if_a_high_slot_is_active(self):
        active = ExitStack()
        with active:
            with pool.host_worker(pool.capacity()):
                active.enter_context(pool.host_worker(pool.capacity()))
            with patch.object(pool, "_memory_mib", return_value=(None, None)):
                self.assertEqual(pool.budget(self.root, {})["workers"], 1)
                with self.assertRaisesRegex(pool.Busy, "当前上限"), pool.workers(self.root, self.req, {}, "TC-01", {}):
                    self.fail("名额减少后仍要计入高编号任务")
        with pool.host_worker({"host_workers": 1}):
            pass

    def test_existing_windows_slots_do_not_require_writable_host_directory(self):
        import sys
        if sys.platform != "win32":
            self.skipTest("Windows byte-range locks")
        directory = self.root / "locks"
        directory.mkdir(exist_ok=True)
        for name in ("admission.lock", "host-0.lock"):
            (directory / name).touch()
        with patch.object(type(directory), "mkdir", side_effect=PermissionError):
            with pool.host_worker({"host_workers": 1}):
                with self.assertRaises(pool.Busy), pool.host_worker({"host_workers": 1}):
                    self.fail("不能分配已占用的同一名额")
            with pool.host_worker({"host_workers": 1}):
                pass

    def test_machine_limits_and_device_scope(self):
        with patch.object(pool.os, "cpu_count", return_value=8), patch.object(pool, "_memory_mib", return_value=(3200, None)), \
                patch.object(pool.shutil, "disk_usage", return_value=Mock(free=6400 << 20)):
            self.assertEqual(pool.budget(self.root, {})["workers"], 2)
            self.assertEqual(pool.budget(self.root, {"workers": 1})["workers"], 1)
        with patch("project_tools.find_external", return_value="fake"), patch.object(android_device, "run_adb") as adb:
            flow.write_json(self.resources, {"devices": "none"})
            result = self.execute(package="org.test")
            self.assertEqual(result["status"], "unverified")
            self.assertEqual(result["recovery"]["kind"], "environment")
            adb.assert_not_called()

    def test_physical_priority_busy_device_fallback_and_exclusive_lease(self):
        def fake(adb, *args):
            if args == ("devices",):
                return b"phone-1 device\nemulator-5554 device\n"
            if args == ("get-state",):
                return b"device"
            if args[-1] == "sys.boot_completed":
                return b"1"
            if "dumpsys" in args:
                return b" mCurrentFocus=orgWindow{abc org.test/Main}"
            return b"0"
        with patch.object(android_device, "run_adb", fake), patch("project_tools.find_external", return_value="fake"), \
                patch("device_leases.tempfile.gettempdir", return_value=str(self.root)), \
                patch.object(pool, "budget", return_value={"workers": 3, "host_workers": 4}):
            a, b, c = ({"device": android_device.Device(self.root, "auto", "org.test")} for _ in range(3))
            with pool.workers(self.root, self.req, {}, "TC-01", a):
                self.assertEqual(a["android"], "phone-1")
                with pool.workers(self.root, self.req, {}, "TC-02", b):
                    self.assertEqual(b["android"], "emulator-5554")
                    with self.assertRaises(pool.Busy), pool.workers(self.root, self.req, {}, "TC-03", c):
                        self.fail("重复获得设备")
            with pool.workers(self.root, self.req, {"devices": "emulator"}, "TC-03", c):
                self.assertEqual(c["android"], "emulator-5554")

    def test_bad_fixtures_and_commands_do_not_run(self):
        (self.root / "clip.mp4").write_bytes(mp4(count=2, frames=2))
        (self.root / "broken.py").write_bytes(b"if [")
        item = {"id": "clip", "path": "clip.mp4"}
        with patch.object(qa, "capture") as execute:
            for config in ({"fixtures": [dict(item, min_ms=300)]},
                           {"fixtures": [item, item]}, {"scripts": ["broken.py"]}):
                flow.write_json(self.resources, {"cases": {"TC-01": config}})
                self.assertIn("TC-01", pool.inspect(self.root, pool.load(self.resources),
                                                    [{"id": "TC-01"}])["issues"])
                row = self.execute()
                self.assertEqual(row["status"], "unverified")
                self.assertIn(row["recovery"]["kind"], ("script", "fixture", "evidence"))
            execute.assert_not_called()
        self.assertEqual(len(self.state()["evidence"]["runs"]), 3)

    def test_direct_syntax_error_before_execution_is_a_script_gap(self):
        with patch.object(qa, "capture") as execute:
            result = self.flow.record_evidence(RID, "TC-01", build=C1, environment="PC",
                                               summary="本地回读", command=["python", "-c", "if ["])
            self.assertEqual(result["status"], "unverified")
            self.assertEqual(result["recovery"]["kind"], "script")
            execute.assert_not_called()

    def test_no_device_fallback_outside_prior_authorization(self):
        state = self.state()
        state["intake"] = [{"key": "emulator", "decision": "仅限模拟器"}]
        self.flow.save_state(RID, state)
        with patch("project_tools.find_external", return_value="fake"), patch.object(android_device, "run_adb") as adb:
            with self.assertRaisesRegex(flow.FlowError, "已有设备约定"):
                self.execute(package="org.test")
            adb.assert_not_called()
            flow.write_json(self.resources, {"devices": "emulator"})
            adb.return_value = b"phone-1 device\n"
            row = self.execute(package="org.test")
            self.assertEqual(row["status"], "unverified")
            self.assertEqual(adb.call_count, 1)

    def test_failure_during_publish_is_recoverable_after_case_lease_ends(self):
        with patch.object(self.flow, "save_state", side_effect=OSError("disk full")):
            with self.assertRaisesRegex(flow.FlowError, "disk full"):
                self.flow.record_evidence(RID, "TC-01", build=C1, environment="PC", summary="失败",
                                          status="failed", **self.sample_evidence(failed=True))
        self.assertEqual(self.flow.evidence_report(RID, recover=True)[0]["status"], "failed")

    def test_single_frame_import_cannot_pass_a_motion_case(self):
        state = self.state()
        state["evidence"]["plan"]["cases"][0]["requires"].append("recording")
        self.flow.save_state(RID, state)
        video = self.req / "video.mp4"
        video.write_bytes(mp4())
        row = self.flow.record_evidence(RID, "TC-01", build=C1, environment="PC", summary="检查转场",
                                        status="passed", recording=[video], **self.sample_evidence())
        self.assertEqual(row["status"], "unverified")
        self.assertIn("仅有 1 帧", row["summary"])
        self.assertEqual(row["recovery"]["kind"], "evidence")
