"""多轮局部修复只沿用仍有实测原件且每轮都符合条件的用例。"""
from copy import deepcopy
import json

import change_scope as scope
import motion_checks
import page_fidelity
import qa_evidence as qa
import test_page_samples as samples
from test_change_scope import Diff
from test_evidence_media import mp4
from test_flow import C1, C2, FlowCase, RID


C3 = "a" * 40
LOCAL = "stars/icon.py"


class ReuseRoundsTest(FlowCase):
    def setUp(self):
        super().setUp()
        self.write(qa.PLAN, "用例计划")
        self.write("sample.log", "ok")
        self.s = self.flow.initial_state(RID, True)
        self.s.update(stage="verification", status="running", build_commit=C1, motion_version=1)
        self.s["flags"].update(page_ids={"P01": "4.1.1"}, motion_ids=["M01"], has_ui=True)
        self.cases = [dict(id=key, title="核对", tags=[], requires=["log"], clauses=["4.1.1"], priority="P1")
                      for key in ("TC-01", "TC-02", "TC-03")]
        self.cases[1].update(page_id="P01", motion_ids=["M01"])
        self.s["evidence"]["plan"] = dict(cases=self.cases, sha256=qa.digest(self.req / qa.PLAN))
        scope.plan(self.s, {"impact_map": {"smoke": ["TC-01"], "modules": {
            "stars": {"paths": ["stars/"], "cases": ["TC-01"]},
            "editor": {"paths": ["edit/"], "cases": ["TC-02"], "pages": ["P01"], "motion": ["M01"]},
            "sync": {"paths": ["sync/"], "cases": ["TC-03"]},
        }}})

    def record(self, case, status="passed"):
        qa.collect(self.req, self.s, case, build=self.s["build_commit"], environment="本机",
                   summary="核对记录", status=status, log=self.req / "sample.log")

    def finish_round(self):
        self.record("TC-01", "failed")
        scope.remember(self.s, qa.manifest(self.req, self.s))

    def advance_build(self, build, *paths):
        scope.prepare_author(self.s, Diff(*paths), build)
        self.s["build_commit"] = build

    def dispatch(self):
        action = {}
        scope.dispatch(self.s, action, self.git, self.req)
        return action["delivery"]

    def second_build(self):
        self.record("TC-02")
        self.record("TC-03")
        self.finish_round()
        self.advance_build(C2, LOCAL)

    def test_third_build_keeps_original_proof_and_latest_actual_from_different_builds(self):
        self.second_build()
        self.assertEqual(self.dispatch()["inherit"], {"TC-02": C1, "TC-03": C1})
        self.record("TC-03")
        self.finish_round()
        self.advance_build(C3, LOCAL)
        self.assertEqual(self.dispatch()["inherit"], {"TC-02": C1, "TC-03": C2})
        self.assertEqual([k for batch in self.dispatch()["test_batches"].values() for k in batch], ["TC-01"])
        data = qa.manifest(self.req, self.s)
        for case, source in zip(data["cases"][1:], (C1, C2)):
            self.assertEqual((case["attempts"], case["inherited_from"]), (0, source))
            self.assertEqual(case["latest"], qa.run_path(self.s["revision"], source, case["id"], 1) + "/result.json")
        self.assertIn(C1[:12], qa.table(data))
        self.assertIn(C2[:12], qa.table(data))
        (self.req / qa.ROOT / data["runs"][0]["files"][0]["path"]).write_text("篡改", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "原始证据"):
            qa.manifest(self.req, self.s)

    def check_replaced_pass(self, *attempts):
        self.second_build()
        for result in attempts:
            self.record("TC-02", result)
        self.finish_round()
        self.advance_build(C3, LOCAL)
        self.assertEqual(self.dispatch()["inherit"], {"TC-03": C1})

    def test_failure_replaces_pass(self):
        self.check_replaced_pass("failed")

    def test_unstable_replaces_pass(self):
        self.check_replaced_pass("failed", "passed")

    def test_unverified_replaces_pass(self):
        self.check_replaced_pass("unverified")

    def test_intervening_engineering_change_without_qa_cannot_be_erased_by_revert(self):
        self.record("TC-02")
        self.record("TC-03")
        self.finish_round()
        self.advance_build(C2, "edit/view.py")
        self.advance_build(C3, LOCAL)
        self.assertEqual(self.dispatch()["inherit"], {"TC-03": C1})

    def test_policy_and_capture_signature_checked_again_against_original(self):
        self.second_build()
        self.finish_round()
        self.advance_build(C3, LOCAL)
        self.assertEqual(self.dispatch()["inherit"], {"TC-02": C1, "TC-03": C1})
        self.s["test_policies"] = [{"scope": "editor", "rule": "defer", "cases": ["TC-02"], "defects": []}]
        self.assertEqual(self.dispatch()["inherit"], {"TC-03": C1})
        self.write("flow/capture.json", json.dumps({"cases": {"TC-03": {"recording_ms": 500}}}))
        self.assertEqual(self.dispatch()["inherit"], {})
        self.assertEqual(qa.manifest(self.req, self.s)["cases"][-1]["status"], "unverified")

    def test_preview_rechecks_inherited_capture_inputs(self):
        self.second_build()
        self.write("flow/capture.json", json.dumps({"cases": {"TC-02": {"recording_ms": 500}}}))
        result = qa.collect(self.req, self.s, "TC-01", build=C2, environment="本机",
                            summary="核对记录", status="passed", log=self.req / "sample.log")
        _, data = qa.preview(self.req, self.s, result)
        self.assertEqual(data, qa.manifest(self.req, self.s))
        self.assertEqual(data["cases"][1]["status"], "unverified")

    def test_original_page_and_motion_survive_local_changes_but_not_a_global_change(self):
        self.second_build()
        self.s["page_bank"] = {"verification": {"P01": {"build": C1, "row": {"case": "TC-02"}}}}
        self.s["motion_bank"] = {"ux-review": {"M01": {"build": C1}}}
        self.finish_round()
        snapshot = deepcopy(self.s)
        self.advance_build(C3, LOCAL)
        self.assertEqual(page_fidelity._prior(self.s, "verification", self.req), self.s["page_bank"]["verification"])
        self.assertIn("P01", self.s["page_bank"]["verification"])
        self.assertEqual(motion_checks._prior(self.s, "ux-review")["M01"]["build"], C1)
        self.s = snapshot
        self.advance_build(C3, "stars/theme/colors.py")
        self.assertEqual(self.dispatch()["inherit"], {})
        self.assertEqual(page_fidelity._prior(self.s, "verification", self.req), {})
        self.assertEqual(motion_checks._prior(self.s, "ux-review"), {})

    def test_page_record_must_match_latest_actual_build_even_when_verification_failed(self):
        self.second_build()
        self.s["page_bank"] = {"verification": {"P01": {"build": C1, "row": {"case": "TC-02"}}}}
        self.record("TC-02")
        self.finish_round()
        self.advance_build(C3, LOCAL)
        self.assertEqual(self.dispatch()["inherit"]["TC-02"], C2)
        self.assertEqual(page_fidelity._prior(self.s, "verification", self.req), {})

    def test_page_record_must_match_the_latest_run_on_the_same_build(self):
        self.record("TC-02")
        self.record("TC-02")
        self.finish_round()
        old = qa.run_path(self.s["revision"], C1, "TC-02", 1)
        row = {"case": "TC-02", "screen": f"quality/evidence/{old}/screenshot-1.png"}
        self.s["page_bank"] = {"verification": {"P01": {"build": C1, "row": row}}}
        self.advance_build(C2, LOCAL)
        self.assertEqual(page_fidelity._prior(self.s, "verification", self.req), {})
        row["after_screen"] = row["screen"]
        row["screen"] = row["screen"].replace("run-001", "run-002")
        self.assertEqual(page_fidelity._prior(self.s, "verification", self.req), {})
        row["after_screen"] = row["screen"].replace("screenshot-1", "screenshot-2")
        self.assertIn("P01", page_fidelity._prior(self.s, "verification", self.req))

    def test_manifest_rejects_stale_proof_when_the_same_case_was_measured_again(self):
        self.record("TC-02")
        self.second_build()
        path = qa.run_path(self.s["revision"], C1, "TC-02", 1)
        self.s["reuse"]["proofs"]["TC-02"] = f"{path}/result.json"
        with self.assertRaisesRegex(ValueError, "继承证据"):
            qa.manifest(self.req, self.s)

    def test_missing_source_record_blocks_third_build(self):
        self.second_build()
        self.finish_round()
        self.advance_build(C3, LOCAL)
        path = self.req / qa.ROOT / self.s["reuse"]["proofs"]["TC-02"]
        path.unlink()
        with self.assertRaisesRegex(ValueError, "执行记录缺失"):
            qa.manifest(self.req, self.s)

    def test_third_build_rechecks_both_original_screens_and_motion_recording(self):
        self.s["flags"].update(visual_source="h5", page_refs=[])
        self.s["baselines"] = {"ux": {"hashes": {}}}
        self.write(page_fidelity.INTENT, json.dumps(samples.INTENT))
        self.write(page_fidelity.CONTRACT, json.dumps({"P01": samples.SPEC}))
        self.cases[1].update(tags=["ui", "motion"], requires=["log", "screenshot", "recording"])
        clip = self.req / "motion.mp4"
        clip.write_bytes(mp4(count=2, frames=2))
        result = qa.collect(self.req, self.s, "TC-02", build=C1, environment="测试环境", summary="动效通过",
                            status="passed", log=self.req / "sample.log", screenshot=samples.qa_screens(self.req),
                            recording=[clip])
        self.record("TC-01")
        self.record("TC-03")
        data = qa.manifest(self.req, self.s)
        qa.export(self.req, data)
        rows = samples.checks(self.req, "verification", C1, {"fidelity": {"dimensions": page_fidelity.DIMENSIONS}})
        screen, after = [f"{qa.ROOT}/{f['path']}" for f in result["files"] if f["kind"] == "screenshot"]
        rows["P01"].update(case="TC-02", screen=screen, after_screen=after)
        page_fidelity.validate(self.req, self.s, {"verdict": "pass", "page_checks": rows}, data)
        scope.remember(self.s, data)
        self.advance_build(C2, LOCAL)
        self.finish_round()
        self.advance_build(C3, LOCAL)
        self.record("TC-01")
        data = qa.manifest(self.req, self.s)
        page_fidelity.validate(self.req, self.s, {"verdict": "pass", "page_checks": {}}, data)
        review = self.s["page_reviews"]["verification"]
        self.assertEqual(review["inherited"], {"P01": C1})
        self.assertEqual(set(review["screens"]), {screen, after})
        self.assertIn("M01", qa.table(data))
        recording = next(f["path"] for f in result["files"] if f["kind"] == "recording")
        (self.req / qa.ROOT / recording).unlink()
        with self.assertRaisesRegex(ValueError, "原始证据缺失"):
            qa.manifest(self.req, self.s)

    def test_capture_inputs_are_checked_by_content_even_when_paths_do_not_change(self):
        fixture = self.root / "fixture.txt"
        fixture.write_bytes(b"one")
        resources = {"cases": {"TC-02": {"fixtures": [{"id": "item", "path": fixture.name}]}}}
        self.write("flow/capture.json", json.dumps(resources))
        qa.collect(self.req, self.s, "TC-02", build=C1, environment="本机", summary="通过", status="passed",
                   log=self.req / "sample.log", resources=resources)
        self.record("TC-03")
        self.finish_round()
        self.advance_build(C2, LOCAL)
        self.finish_round()
        self.advance_build(C3, LOCAL)
        self.assertEqual(self.dispatch()["inherit"], {"TC-02": C1, "TC-03": C1})
        fixture.write_bytes(b"two")
        self.assertEqual(self.dispatch()["inherit"], {"TC-03": C1})
        self.assertEqual(qa.manifest(self.req, self.s)["cases"][1]["status"], "unverified")
        fixture.unlink()
        self.assertEqual(self.dispatch()["inherit"], {"TC-03": C1})

    def test_legacy_single_source_and_revision_plan_guards(self):
        self.second_build()
        self.s["reuse"].pop("sources", None)
        self.s["qa_anchor"].pop("sources", None)
        self.assertEqual(qa.manifest(self.req, self.s)["cases"][1]["inherited_from"], C1)
        self.s["revision"] += 1
        self.assertEqual(self.dispatch()["inherit"], {})
        self.s["revision"] -= 1
        self.s["evidence"]["plan"]["sha256"] = "new-plan"
        self.assertEqual(self.dispatch()["inherit"], {})

    def test_original_commit_must_remain_verifiable_even_after_another_qa_round(self):
        self.second_build()
        self.record("TC-03")
        self.finish_round()
        self.git.changed_files = lambda base, head: [LOCAL] if base == C2 else None
        scope.prepare_author(self.s, self.git, C3)
        self.s["build_commit"] = C3
        self.assertEqual(self.dispatch()["inherit"], {"TC-03": C2})
