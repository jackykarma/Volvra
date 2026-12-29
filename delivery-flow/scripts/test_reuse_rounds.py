"""多轮局部修复只沿用仍有实测原件且每轮都符合条件的用例。"""
from copy import deepcopy
import json

import change_scope as scope
import defect_tracking
import flow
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

    def replan(self, *, review=True, mapping=None):
        self.s["completed"] = ["test-planning", "test-case-review"]
        for case in self.cases:
            self.record(case["id"], "failed" if case["id"] == "TC-03" else "passed")
        scope.remember(self.s, qa.manifest(self.req, self.s))
        self.s["quality"]["exceptions"] = {"TC-03": {"kind": "environment"}}
        defect_tracking.after_failure(self.s)
        scope.plan(self.s, {"impact_map": mapping or self.s["impact_map"]})
        notes = {"TC-03": "错用独立样本，已恢复并复核"}
        defect_tracking.check_replan(self.s, dict(verdict="pass", case_corrections=notes))
        receipt = dict(verdict="pass", isolation="isolated", case_checks=notes)
        if review:
            receipt["case_retest"] = dict(affected=["TC-03"], basis="仅 TC-03 使用该独立样本")
        defect_tracking.check_replan(self.s, receipt, review=True)
        self.assertTrue(defect_tracking.approve_replan(self.s))
        self.s["stage"] = "verification"

    def test_independent_replan_reuses_only_unaffected_pass_and_revalidates_inputs(self):
        self.replan()
        delivery = self.dispatch()
        self.assertEqual(delivery["inherit"], {"TC-02": C1})
        self.assertEqual(delivery["test_batches"]["smoke"], ["TC-01"])
        self.assertEqual(delivery["test_batches"]["regression"], ["TC-03"])
        data = qa.manifest(self.req, self.s)
        self.assertEqual(data["cases"][1]["status"], "passed")
        self.assertTrue(data["runs"][1]["retained"])
        self.write("flow/capture.json", '{"devices":"none"}')
        self.assertEqual(self.dispatch()["inherit"], {})
        self.assertEqual(qa.manifest(self.req, self.s)["cases"][1]["status"], "unverified")

    def test_replan_shared_motion_never_reused(self):
        self.cases[2].update(motion_ids=["M01"])
        self.replan()
        self.assertFalse(self.dispatch()["inherit"])

    def test_changed_setup_invalidates_associated_page_and_bad_config_does_not_block_dispatch(self):
        self.cases.append(dict(self.cases[1], id="TC-04"))
        self.s["impact_map"]["modules"]["editor"]["cases"].append("TC-04")
        self.replan()
        self.assertEqual(set(self.dispatch()["inherit"]), {"TC-02", "TC-04"})
        self.write("flow/capture.json", '{"cases":{"TC-02":{"recording_ms":3000}}}')
        self.assertFalse(self.dispatch()["inherit"])
        self.write("flow/capture.json", "{")
        self.assertFalse(self.dispatch()["inherit"])

    def test_recovered_result_is_not_an_archivable_attachment(self):
        name = qa.run_path(0, C1, "TC-01", 1) + "/result.json"
        self.write(qa.ROOT + "/" + name, '{"status":"failed"}')
        qa.recover(self.req, self.s)
        self.replan()
        self.record("TC-01")
        (self.req / qa.ROOT / name).unlink()
        review = dict(revision=0, build=C1, executor="auditor", isolation="isolated", files=[name],
                      reason="试图将旧执行摘要登记为附件")
        with self.assertRaisesRegex(ValueError, "已作废"):
            qa.archive_loss(self.req, self.s, review, "now")

    def test_replan_p0_requires_new_evidence(self):
        self.cases[1]["priority"] = "P0"
        self.replan()
        self.assertFalse(self.dispatch()["inherit"])

    def test_replan_no_independent_scope_means_full_retest(self):
        self.replan(review=False)
        self.assertFalse(self.dispatch()["inherit"])

    def test_replan_changed_dependency_map_means_full_retest(self):
        mapping = deepcopy(self.s["impact_map"])
        mapping["modules"]["editor"]["depends_on"] = ["sync"]
        self.replan(mapping=mapping)
        self.assertFalse(self.dispatch()["inherit"])

    def test_superseded_loss_requires_independent_fresh_pass_and_original_digest(self):
        self.replan()
        old = qa.manifest(self.req, self.s)["runs"][0]["files"][0]
        path = self.req / qa.ROOT / old["path"]
        original = path.read_bytes()
        path.unlink()
        review = dict(revision=0, build=C1, executor="auditor", isolation="isolated", files=[old["path"]],
                      reason="归档盘损坏，已核实独立重测与附件")
        with self.assertRaisesRegex(ValueError, "重新实测"):
            qa.archive_loss(self.req, self.s, review, "now")
        self.record("TC-01")
        self.record("TC-03")
        self.flow.save_state(RID, self.s)
        for invalid in (None, dict(review, isolation="degraded"), dict(review, build=C2), dict(review, executor="无"),
                        dict(review, reason=""), dict(review, files=[old["path"].replace(".log", ".json")])):
            with self.assertRaises(flow.FlowError):
                self.flow.evidence_report(RID, archive_loss=invalid)
        self.flow.evidence_report(RID, archive_loss=review)
        data = qa.manifest(self.req, self.state())
        self.assertEqual(data["archive_gaps"], ["TC-01"])
        self.assertIn("旧计划附件缺失", qa.table(data))
        path.write_bytes(b"damaged")
        with self.assertRaisesRegex(ValueError, "原始证据"):
            qa.manifest(self.req, self.state())
        path.write_bytes(original)
        self.assertNotIn("archive_gaps", qa.manifest(self.req, self.state()))
        fresh = self.req / qa.ROOT / data["runs"][-1]["files"][0]["path"]
        fresh.unlink()
        with self.assertRaisesRegex(ValueError, "已作废"):
            qa.archive_loss(self.req, self.state(), dict(review, files=[fresh.relative_to(self.req / qa.ROOT).as_posix()]), "now")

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

    def test_retest_reasons_reflect_current_proofs_and_pending_cases(self):
        self.second_build()
        self.write("flow/capture.json", json.dumps({"cases": {"TC-03": {"recording_ms": 500}}}))
        summary = self.dispatch()["verification_scope"]
        self.assertEqual(summary["full_reasons"], [])
        self.assertEqual(set(summary["case_reasons"]), {"TC-01", "TC-03"})
        self.assertIn("证据失效", summary["case_reasons"]["TC-03"])
        self.record("TC-01")
        self.assertEqual(set(self.dispatch()["verification_scope"]["case_reasons"]), {"TC-03"})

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
        samples.baseline(self.req, self.s)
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
