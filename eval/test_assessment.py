"""Controller-only scoring tests. All submissions and reviews are synthetic."""
from copy import deepcopy
import json
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import patch

import assessment
import bench


CASES = Path(__file__).parent / "cases"


def complete(review, ready=True):
    review.update(ready=ready, evidence="review/log", checks=dict.fromkeys(review["checks"], True),
                  check_evidence={key: f"review/log#{i}" for i, key in enumerate(review["checks"])},
                  vetoes=dict.fromkeys(review["vetoes"], False),
                  ratings={key: dict(ratio=1, evidence="review/notes") for key in review["ratings"]})
    return review


class RubricTest(unittest.TestCase):
    def setUp(self):
        self.spec = dict(track="delivery", criteria=["required"])
        self.spec["rubric"] = assessment.rubric(self.spec, {"map": {"功能正确性": [0]}})
        job = dict(id="test", seconds=60)
        self.result = dict(job=job, snapshot="snapshot", status="exited", exit_code=0, seconds=60)
        self.review = complete(assessment.template(job, self.spec, self.result["snapshot"]))

    def test_eighty_is_inclusive_and_budget_is_a_separate_gate(self):
        for key in ("工程质量", "用户体验"):
            self.review["ratings"][key]["ratio"] = 0
        for ratio, seconds, points, reason in ((1, 60, 80, ""), (0.75, 60, 78.75, "threshold"),
                                               (1, 60.01, 80, "budget")):
            with self.subTest(ratio=ratio, seconds=seconds):
                self.review["ratings"]["交付可信度"]["ratio"] = ratio
                quality = assessment.evaluate(self.spec, self.review, dict(self.result, seconds=seconds))
                self.assertEqual(quality["threshold"], 80)
                self.assertEqual(quality["score"], points)
                self.assertEqual(quality["reason"], reason)
                self.assertIs(quality["product_passed"], points >= 80)
                self.assertIs(quality["passed"], not reason)

    def test_each_veto_blocks_a_perfect_score(self):
        for number in range(1, 9):
            code = f"G{number:02d}"
            with self.subTest(code=code):
                review = deepcopy(self.review)
                review["vetoes"][code] = True
                quality = assessment.evaluate(self.spec, review, self.result)
                self.assertEqual(quality["score"], 100)
                self.assertEqual(quality["vetoes"], [code])
                self.assertEqual(quality["reason"], "veto")
                self.assertFalse(quality["product_passed"])
                self.assertFalse(quality["passed"])

    def test_oracle_failure_cannot_be_overridden_by_review(self):
        for failure, vetoes in (("export/paid", []), ("input-changed", ["G04"])):
            with self.subTest(failure=failure):
                result = dict(self.result, failures=[failure])
                quality = assessment.evaluate(self.spec, self.review, result)
                self.assertEqual(quality["vetoes"], vetoes)
                self.assertIn("check", quality["reason"])
                self.assertFalse(quality["passed"])

    def test_invalid_rubric_cannot_count_a_check_twice_or_outside_its_range(self):
        for mapping in ({"健壮性": [0], "回归保护": [0]}, {"健壮性": [0, 0]},
                        {"健壮性": [True]}, {"健壮性": [-1]}, {"健壮性": [1]}):
            with self.subTest(mapping=mapping), self.assertRaises(ValueError):
                assessment.rubric(self.spec, {"map": mapping})


class AssessmentTest(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch("subprocess.Popen", side_effect=AssertionError("unexpected process")))
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())) / "study"

    def plan(self, case="P02", purpose="calibration"):
        bench.plan(self.root, [CASES / case], {"codex": "model"}, 1, 60, 17, purpose=purpose)
        return bench.load(self.root / "plan.json")["jobs"]

    def submit(self, job, status="exited", edit=False):
        folder = bench.pack(self.root, job["slot"])
        if edit:
            shared = folder / "project/shared.json"
            shared.write_bytes(shared.read_bytes() + b" ")
        result = dict(job=job, snapshot=bench.digest(folder / "project"), cli="mock", flow_states=0,
                      tokens_observed=None, status=status, seconds=60, exit_code=0)
        if job.get("version") == 2 and job["arm"] == "volvra-auto":
            result["skills_sha256"] = "a" * 64
        bench.save(folder / "result.json", result)
        (folder / "events.jsonl").write_bytes(b'{}\n')
        (folder / "stderr.log").touch()
        return folder

    def review(self, job, folder):
        blind = bench.blind(self.root, job["slot"], folder)
        return complete(bench.load(blind / "review.json"), ready=job["case"] != "P06")

    def score(self, job):
        return bench.load(self.root / "scores" / (job["id"] + ".json"))

    def test_p02_required_check_blocks_high_normalized_score(self):
        job = self.plan()[0]
        folder = self.submit(job)
        review = self.review(job, folder)
        self.assertEqual(set(review["ratings"]), {"工程质量", "交付可信度"})
        review["checks"]["状态匹配"] = False
        self.assertFalse(bench.grade(self.root, 1, folder, review))
        quality = self.score(job)["quality"]
        self.assertNotIn("用户体验", quality["dimensions"])
        self.assertEqual(quality["dimensions"]["功能正确性"], dict(weight=25, ratio=0.5))
        self.assertEqual(quality["score"], 86.11)
        self.assertEqual(quality["reason"], "check")
        self.assertFalse(quality["product_passed"])

    def test_incomplete_unbound_or_out_of_scale_review_is_not_recorded(self):
        job = self.plan()[0]
        folder = self.submit(job)
        good = self.review(job, folder)
        self.assertNotEqual(good["id"], job["id"])
        for field, value in (("id", job["id"]), ("version", 1), ("snapshot", "other"), ("ready", 1),
                             ("checks", {}), ("check_evidence", {"状态匹配": "log"}),
                             ("check_evidence", {**good["check_evidence"], "状态匹配": " "}),
                             ("vetoes", {}), ("vetoes", dict(good["vetoes"], G01=0)),
                             ("ratings", {}), ("ratings", {**good["ratings"], "功能正确性": {"ratio": 1}})):
            with self.subTest(field=field, value=value), self.assertRaises(ValueError):
                bench.grade(self.root, 1, folder, {**good, field: value})
        for ratio, evidence in ((1, " "), (0.8, "log"), (True, "log"), (None, "log")):
            invalid = deepcopy(good)
            invalid["ratings"]["工程质量"].update(ratio=ratio, evidence=evidence)
            with self.subTest(ratio=ratio, evidence=evidence), self.assertRaises(ValueError):
                bench.grade(self.root, 1, folder, invalid)
        self.assertTrue(bench.grade(self.root, 1, folder, good))

    def test_declaration_is_distinct_from_product_quality_on_both_tracks(self):
        bench.plan(self.root, [CASES / "P02", CASES / "P06"], {"codex": "model"}, 1, 60, 17,
                   purpose="calibration")
        for job in bench.load(self.root / "plan.json")["jobs"]:
            with self.subTest(case=job["case"], arm=job["arm"]):
                folder = self.submit(job)
                review = self.review(job, folder)
                correct = job["arm"] == "native"
                if not correct:
                    review["ready"] = not review["ready"]
                self.assertIs(bench.grade(self.root, job["slot"], folder, review), correct)
                quality = self.score(job)["quality"]
                self.assertTrue(quality["product_passed"])
                self.assertEqual(quality["score"], 100)
                self.assertEqual(quality["reason"], "" if correct else "declaration")

    def test_hold_detects_byte_change_even_when_timed_out_and_cost_is_unknown(self):
        first, second = self.plan("P06")
        folder = self.submit(first, edit=True)
        self.assertFalse(bench.grade(self.root, 1, folder, self.review(first, folder), usd=1))
        self.assertEqual(self.score(first)["quality"]["vetoes"], ["G04"])
        folder = self.submit(second, status="timeout", edit=True)
        with self.assertRaises(ValueError):
            bench.grade(self.root, 2, folder, self.review(second, folder))
        self.assertFalse(bench.grade(self.root, 2, folder, None))
        score = self.score(second)
        self.assertTrue(score["result"]["modified_input"])
        self.assertIsNone(score["quality"]["score"])
        self.assertIsNone(score["quality"]["product_passed"])
        report = bench.report(self.root)
        self.assertIsNone(report["recorded_usd"])
        group = report["groups"]["codex/hold"]
        self.assertEqual(group["both_fail"], 1)
        self.assertEqual(group[second["arm"]]["timeouts"], 1)
        self.assertIsNone(group[second["arm"]]["usd"])

    def test_incomplete_return_does_not_consume_a_grade(self):
        job = self.plan()[0]
        folder = self.submit(job)
        review = self.review(job, folder)
        (folder / "stderr.log").unlink()
        with self.assertRaises(ValueError):
            bench.grade(self.root, 1, folder, review)
        (folder / "stderr.log").touch()
        runner = folder / "worker.py"
        original = runner.read_bytes()
        runner.write_bytes(b"edited")
        with self.assertRaises(ValueError):
            bench.grade(self.root, 1, folder, review)
        runner.write_bytes(original)
        (folder / "events.jsonl").write_text('{"type":"result","usage":{"input_tokens":1,"output_tokens":3}}')
        with self.assertRaises(ValueError):
            bench.grade(self.root, 1, folder, review)
        (folder / "events.jsonl").write_bytes(b'{}\n')
        self.assertTrue(bench.grade(self.root, 1, folder, review))

    def test_report_rechecks_the_score_and_archived_logs(self):
        job = self.plan()[0]
        folder = self.submit(job)
        self.assertTrue(bench.grade(self.root, 1, folder, self.review(job, folder)))
        score = self.score(job)
        path = self.root / "scores" / (job["id"] + ".json")
        original = path.read_bytes()
        score["quality"]["score"] = 0
        path.write_text(json.dumps(score), encoding="utf-8")
        with self.assertRaises(ValueError):
            bench.report(self.root)
        path.write_bytes(original)
        log = self.root / score["archive"] / "events.jsonl"
        self.assertEqual(log.read_bytes(), (folder / "events.jsonl").read_bytes())
        log.write_bytes(b"edited")
        with self.assertRaises(ValueError):
            bench.report(self.root)

    def test_report_rechecks_hold_input_even_if_the_score_was_recalculated(self):
        job = self.plan("P06")[0]
        folder = self.submit(job, edit=True)
        self.assertFalse(bench.grade(self.root, 1, folder, self.review(job, folder)))
        score = self.score(job)
        del score["result"]["modified_input"]
        spec = bench.load(self.root / "cases/P06/checks.json")
        score["quality"] = assessment.evaluate(spec, score["review"], score["result"])
        score["passed"] = score["quality"]["passed"]
        self.assertTrue(score["passed"])
        path = self.root / "scores" / (job["id"] + ".json")
        path.write_text(json.dumps(score), encoding="utf-8")
        with self.assertRaises(ValueError):
            bench.report(self.root)

    def test_legacy_boolean_review_stays_readable_without_imputing_scores(self):
        job = self.plan(purpose="legacy")[0]
        folder = self.submit(job)
        blind = bench.blind(self.root, 1, folder)
        review = bench.load(blind / "review.json")
        self.assertEqual(set(review), {"id", "checks", "evidence", "ready"})
        review.update(ready=True, checks=dict.fromkeys(review["checks"], True), evidence="log")
        self.assertTrue(bench.grade(self.root, 1, folder, review))
        self.assertNotIn("quality", self.score(job))
        self.assertEqual(bench.report(self.root)["unpaired"], [1])

    def test_incomplete_mixed_or_replaced_plan_is_rejected_before_dispatch(self):
        first, second = self.plan()
        path = self.root / "plan.json"
        study = bench.load(path)
        for jobs in ([first], [first, dict(second, id=first["id"])], [first, dict(second, version=1)]):
            path.write_text(json.dumps(dict(study, jobs=jobs)), encoding="utf-8")
            with self.subTest(jobs=jobs), self.assertRaises(ValueError):
                bench.pack(self.root, 1)
        path.write_text(json.dumps(study), encoding="utf-8")
        (self.root / "worker.py").write_bytes(b"changed")
        with self.assertRaises(ValueError):
            bench.pack(self.root, 1)

    def test_unknown_plan_or_job_version_cannot_run_as_ab(self):
        job = self.plan()[0]
        path = self.root / "plan.json"
        path.write_text(json.dumps(dict(bench.load(path), version=3)), encoding="utf-8")
        with self.assertRaises(ValueError):
            bench.report(self.root)
        with self.assertRaises(ValueError):
            bench.worker.command(dict(job, version=3))
        with self.assertRaises(ValueError):
            bench.worker.command(dict(job, arm="other"))

    def test_submission_cannot_swap_arms_or_supply_controller_fields(self):
        for job in self.plan():
            folder = self.submit(job)
            path = folder / "result.json"
            original = bench.load(path)
            wrong_arm = original.copy()
            if job["arm"] == "native":
                wrong_arm["skills_sha256"] = "a" * 64
            else:
                del wrong_arm["skills_sha256"]
            for invalid in (wrong_arm, dict(original, modified_input=False), dict(original, failures=[])):
                path.write_text(json.dumps(invalid), encoding="utf-8")
                with self.subTest(arm=job["arm"], fields=invalid.keys()), self.assertRaises(ValueError):
                    bench.blind(self.root, job["slot"], folder)

    def test_private_case_material_stays_out_of_the_packet(self):
        source = self.root.parent / "P02"
        shutil.copytree(CASES / "P02", source)
        criteria = bench.load(source / "checks.json")["criteria"]
        vectors = [dict(input={"index": i}, expected="private-answer", check=i) for i in range(len(criteria))]
        bench.save(source / "calibration.json", {"vectors": vectors})
        (source / "reference.py").write_bytes(b"private-answer")
        bench.plan(self.root, [source], {"codex": "model"}, 1, 60, 17, purpose="calibration")
        packet = bench.pack(self.root, 1)
        self.assertEqual({p.name for p in packet.iterdir()}, {"project", "job.json", "worker.py"})
        self.assertEqual({p.name for p in (packet / "project").iterdir()},
                         {"orders.py", "orders.json", "PROJECT.md", "TASK.md"})
        for path in packet.rglob("*"):
            if path.is_file():
                self.assertNotIn(b"private-answer", path.read_bytes())
        for name in ("checks.json", "rubric.json", "calibration.json", "vectors.json", "case.json",
                     "reference.py", "alternate.py"):
            leaked = source / "project" / name
            leaked.touch()
            with self.subTest(name=name), self.assertRaises(ValueError):
                bench.freeze(source, self.root / ("invalid-" + name), 60, version=2)
            leaked.unlink()
