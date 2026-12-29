"""大计划分批生成报告。试跑与专项分工不改变原始判定。"""
import json
from unittest.mock import patch

import change_scope
import capture_pool
import qa_evidence as qa
from test_flow import C1, RID, FlowCase, flow
from test_evidence_media import mp4


class BatchTest(FlowCase):
    def setUp(self):
        super().setUp()
        self.write(qa.PLAN, "冻结计划")
        self.write("sample.log", "ok")
        self.cases = [dict(id=f"TC-{i:02d}", priority="P1", requires=["log"], tags=[], title="QA",
                           clauses=["4.1.1"]) for i in range(1, 26)]
        plan = dict(cases=self.cases, sha256=qa.digest(self.req / qa.PLAN))
        self.flow.save_state(RID, dict(requirement_id=RID, status="running", stage="verification", history=[],
                                       build_commit=C1, revision=0, evidence=dict(plan=plan, runs={}),
                                       delivery_version=6, mode="auto", flags={}))
        self.resources = self.req / "flow/capture.json"

    def record(self, case, status="passed"):
        return self.flow.record_evidence(RID, case, build=C1, environment="PC", summary="测试结果",
                                         status=status, log=self.req / "sample.log")

    def test_batch_preview_and_final_full_audit(self):
        with patch.object(qa, "manifest", wraps=qa.manifest) as manifest:
            self.assertTrue(self.record("TC-01", "failed")["report_pending"])
            self.assertEqual(self.record("TC-01")["case_status"], "unstable")
            self.assertEqual(self.flow.evidence_report(RID)[0]["status"], "unstable")
            self.assertTrue(self.record("TC-02")["report_pending"])
            self.assertIn("待汇总", (self.req / qa.ROOT / "index.html").read_text(encoding="utf-8"))
            for case in self.cases[2:]:
                last = self.record(case["id"])
            self.assertFalse(last["report_pending"])
            self.assertLessEqual(manifest.call_count, 3)
        data = qa.manifest(self.req, self.state())
        self.assertEqual(data, flow.load_json(self.req / qa.ROOT / "manifest.json"))
        self.assertEqual(data["cases"][0]["status"], "unstable")
        (self.req / qa.ROOT / data["runs"][0]["files"][0]["path"]).write_bytes(b"changed")
        with self.assertRaisesRegex(flow.FlowError, "原始证据"):
            self.flow.evidence_report(RID)

    def schedule(self):
        state = self.state()
        tasks = {key: {"scope": ["TC-01", "TC-02", "TC-03"]} for key in ("device", "ui")}
        action = {"action": "run-stage", "quality": {"tasks": tasks}}
        change_scope.dispatch(state, action, None, self.req)
        change_scope.recovery(self.req, state, action)
        return action["delivery"]["capture"], tasks

    def test_one_owner_and_independent_pilots(self):
        config = {"cases": {key: {"setup": "empty"} for key in ("TC-01", "TC-02")}}
        config["cases"]["TC-03"] = {"setup": "upgrade"}
        config["cases"]["TC-04"] = {"scripts": ["broken.py"]}
        flow.write_json(self.resources, config)
        capture, tasks = self.schedule()
        self.assertIn("TC-01", capture["pilots"])
        self.assertIn("TC-03", capture["ready"])
        self.assertNotIn("TC-02", capture["ready"])
        self.assertIn("TC-04", capture["issues"])
        self.assertNotIn("TC-04", capture["ready"])
        self.assertEqual(tasks["device"]["pending_capture"], ["TC-01", "TC-03"])
        self.assertEqual(tasks["ui"]["pending_capture"], [])
        self.assertEqual(tasks["ui"]["shared_capture"]["TC-01"], "device")
        self.record("TC-01", "unverified")
        capture, _ = self.schedule()
        self.assertNotIn("TC-02", capture["ready"])
        self.assertNotIn("TC-01", capture["ready"])
        self.record("TC-01")
        capture, _ = self.schedule()
        self.assertIn("TC-02", capture["ready"])
        self.assertNotIn("TC-02", capture["pilots"])
        config["cases"]["TC-01"]["setup"] = "authorized"
        flow.write_json(self.resources, config)
        self.assertIn("TC-02", self.schedule()[0]["pilots"])

    def test_changed_script_invalidates_pilot(self):
        item = {"scripts": ["probe.py"], "lane": "local"}
        (self.root / "probe.py").write_bytes(b"x = 1")
        flow.write_json(self.resources, {"cases": dict.fromkeys(["TC-01", "TC-02", "TC-03"], item)})
        self.record("TC-01")
        self.assertIn("TC-03", self.schedule()[0]["ready"])
        (self.root / "probe.py").write_bytes(b"x = 2")
        self.assertNotIn("TC-03", self.schedule()[0]["ready"])

    def test_common_environment_gap_blocks_only_affected_group(self):
        flow.write_json(self.resources, {"cases": {"TC-04": {"setup": "upgrade"}}})
        for reason in ("environment", "script", "fixture", "restore"):
            result = None if reason == "restore" else dict(
                status="unverified", recovery={"kind": reason, "action": "先核对共用条件"})
            action = {"quality": {"live": {"paused_cases": ["TC-01"]}},
                      "delivery": {"test_batches": {"risk": ["TC-02", "TC-03", "TC-04"]}}}
            capture_pool.schedule(self.req, self.state(), action, {"TC-01": result})
            report = action["delivery"]["capture"]
            self.assertEqual(report["pilots"], ["TC-04"])
            self.assertEqual(report["waiting"]["TC-01"], ["TC-02", "TC-03"])
            blocked = report["blocked"]["TC-01"]
            self.assertEqual(blocked["causes"]["TC-01"]["kind"], reason)
            self.assertTrue(blocked["resume_when"])

    def test_invalid_media_blocks_imported_pass_without_losing_failures(self):
        (self.root / "clip.mp4").write_bytes(mp4(count=2, frames=2))
        item = {"fixtures": [{"id": "video", "path": "clip.mp4", "min_ms": 1000}]}
        flow.write_json(self.resources, {"cases": {"TC-01": item}})
        self.assertIn("TC-01", self.schedule()[0]["issues"])
        self.assertEqual(self.record("TC-01")["case_status"], "unverified")
        self.assertEqual(self.record("TC-01", "failed")["case_status"], "failed")

    def test_bad_private_clip_does_not_block_the_other_24_cases(self):
        (self.root / "clip.mp4").write_bytes(mp4(count=2, frames=2))
        item = {"fixtures": [{"id": "video", "path": "clip.mp4", "min_ms": 1000}]}
        flow.write_json(self.resources, {"cases": {"TC-01": item}})
        self.assertEqual(self.schedule()[0]["ready"], ["TC-02"])
        self.assertEqual(self.record("TC-01")["case_status"], "unverified")
        capture, tasks = self.schedule()
        self.assertEqual(capture["pilots"], ["TC-02"])
        self.assertNotIn("TC-01", capture["blocked"])
        self.assertEqual(tasks["device"]["pending_capture"], ["TC-02"])
        self.record("TC-02")
        self.assertEqual(len(self.schedule()[0]["ready"]), 23)

    def test_ui_plans_are_independent_and_only_their_own_pilots_prove_them(self):
        plan = {"package": "org.test", "steps": [{"back": True}]}
        (self.root / "read.py").write_bytes(b"pass")
        for name in ("a.json", "b.json"):
            flow.write_json(self.root / name, plan)
        config = {"cases": {"TC-01": {"ui_plan": "a.json"}, "TC-02": {"ui_plan": "b.json"},
                            "TC-03": {"ui_plan": "./a.json"}}}
        for item in config["cases"].values():
            item["scripts"] = ["read.py"]
        flow.write_json(self.resources, config)
        self.assertEqual(self.schedule()[0]["pilots"], ["TC-01", "TC-02", "TC-04"])
        self.record("TC-01")
        capture, _ = self.schedule()
        self.assertIn("TC-03", capture["ready"])
        self.assertNotIn("TC-03", capture["pilots"])
        self.assertIn("TC-02", capture["pilots"])
        flow.write_json(self.root / "a.json", {**plan, "steps": [{"invalid": True}]})
        self.assertEqual(self.record("TC-01")["case_status"], "unverified")
        capture, _ = self.schedule()
        self.assertIn("TC-03", capture["issues"])
        self.assertIn("TC-02", capture["pilots"])

    def test_script_failure_cannot_block_users_of_a_different_script_in_the_same_plan(self):
        (self.root / "read.py").write_bytes(b"pass")
        (self.root / "broken.py").write_bytes(b"if [")
        flow.write_json(self.resources, {"cases": {
            "TC-01": {"scripts": ["read.py", "broken.py"]},
            "TC-02": {"scripts": ["read.py"]}, "TC-03": {"scripts": ["broken.py"]}}})
        self.assertEqual(self.record("TC-01")["case_status"], "unverified")
        capture, _ = self.schedule()
        self.assertIn("TC-03", capture["issues"])
        self.assertIn("TC-02", capture["pilots"])

    def test_private_dependency_cannot_hide_a_shared_hazard_or_damaged_record(self):
        (self.root / "private.py").write_bytes(b"pass")
        (self.root / "a.txt").write_bytes(b"a")
        (self.root / "b.txt").write_bytes(b"b")
        flow.write_json(self.resources, {"cases": {
            "TC-01": {"fixtures": [{"id": "one", "path": "a.txt"}], "scripts": ["private.py"]},
            "TC-02": {"fixtures": [{"id": "two", "path": "b.txt"}]},
            "TC-04": {"lane": "isolated"}}})
        for reason in ("environment", "script", "fixture", "restore"):
            result = None if reason == "restore" else dict(
                status="unverified", recovery={"kind": reason}, source="command", device="phone",
                wait_for="manual", files=[])
            action = {"quality": {}, "delivery": {"test_batches": {"risk": ["TC-02", "TC-03", "TC-04"]}}}
            capture_pool.schedule(self.req, self.state(), action, {"TC-01": result})
            capture = action["delivery"]["capture"]
            self.assertEqual(capture["ready"], ["TC-04"], reason)
            self.assertEqual(capture["blocked"]["TC-01"]["cases"], ["TC-02", "TC-03"])

    def test_unstable_pilot_does_not_release_batch(self):
        self.record("TC-01", "failed")
        self.assertEqual(self.record("TC-01")["case_status"], "unstable")
        capture, _ = self.schedule()
        self.assertNotIn("TC-03", capture["ready"])
        self.assertNotIn("TC-01", capture["ready"])

    def test_bad_configuration_is_visible_without_publishing_work(self):
        self.resources.write_text(json.dumps({"emulator_limit": 10}), encoding="utf-8")
        capture, tasks = self.schedule()
        self.assertFalse(capture["ready"])
        self.assertFalse(tasks["device"]["pending_capture"])
        self.assertIn("capture.json", capture["issues"])
