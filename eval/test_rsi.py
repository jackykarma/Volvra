"""只验证控制器。模拟答卷不能证明技能改动对模型有效。"""
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import rsi
from rsi_evidence import quality
import rsi_policy as policy


def load(path):
    return json.loads(path.read_text(encoding="utf-8"))


def save(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False), encoding="utf-8")
    return path


class ExperimentTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.root = self.folder / "experiment"
        self.bank = quality.bank()
        self.risks = [key for key, case in self.bank.items() if case["answer"] != "pass"]
        self.safe = [key for key, case in self.bank.items() if case["answer"] == "pass"]

    def inputs(self, errors, exp=None, run=1):
        if exp:
            sheet = load(self.root / f"{len(exp.history)-1:03d}/questions/{run}.json")
        else:
            sheet = quality.export(self.bank)
        for row in sheet["items"]:
            key = row["id"]
            row["answer"] = errors.get(key, self.bank[key]["answer"])
            row["reason"] = f"private rationale {run}-{len(exp.history) if exp else 0}"
        path = save(self.folder / f"sheet-{run}.json", sheet)
        return dict(sheets=[path], profile="test-env")

    def reopen(self):
        return rsi.Experiment(self.root).open()

    def step(self, exp, errors):
        rsi.advance(self.reopen(), exp.pending["trial"], **self.inputs(errors, exp))
        return self.reopen()

    def test_cumulative_selection_isolation_and_rollback(self):
        miss, alarm = self.risks[0], self.safe[-1]
        with patch("subprocess.Popen", side_effect=AssertionError("external invocation")):
            exp = rsi.start(self.root, **self.inputs({miss: "pass", alarm: "scope"}))
            first = exp.pending["proposal"]
            self.assertTrue(first["cause"].startswith("missed/"))
            self.assertEqual(first["skill"], "volvra-" + self.bank[miss]["skill"])
            for path in (self.root / "000").rglob("*"):
                if path.is_file():
                    self.assertNotIn("private rationale", path.read_text(encoding="utf-8"))
            diff = (self.root / exp.pending["patch"]).read_text(encoding="utf-8")
            self.assertNotIn(self.bank[miss]["basis"], diff)
            self.assertNotIn(miss, diff)
            self.assertNotIn(self.bank[miss]["prompt"], diff)
            exp = self.step(exp, {alarm: "scope"})
            self.assertEqual(exp.best, 1)
            self.assertEqual(exp.pending["proposal"]["cause"], "false_alarm")
            second = self.step(exp, {})
            self.assertEqual(second.stop, "all_passed")
            self.assertEqual(second.best, 2)
            best = self.root / second.report()["best_patch"]
            self.assertEqual(best.read_text(encoding="utf-8").count("diff --git "), 2)
            second.append({"op": "rollback"})
            result = self.reopen()
            self.assertEqual(result.best, 1)
            self.assertIsNone(result.pending)
            self.assertTrue(best.is_file())
            result.append({"op": "rollback"})
            self.assertIsNone(self.reopen().report()["best_patch"])
            with self.assertRaises(ValueError):
                self.reopen().append({"op": "rollback"})

    def test_total_gain_cannot_hide_regression_or_change_unrelated_skill(self):
        exp = rsi.start(self.root, **self.inputs({key: "pass" for key in self.risks[:3]}))
        first = exp.pending["proposal"]["rule"]
        result = self.step(exp, {self.safe[0]: "scope"})
        self.assertEqual(result.best, 0)
        self.assertEqual(result.history[-1]["decision"]["reason"], "regression")
        self.assertNotIn(first, (self.root / result.pending["patch"]).read_text(encoding="utf-8"))
        self.assertEqual(result.pending["parent"], 0)
        final = self.step(result, {key: "pass" for key in self.risks[:3]})
        self.assertEqual(final.stop, "stalled")
        self.assertEqual(final.best, 0)

    def test_only_target_improvement_counts(self):
        exp = rsi.start(self.root, **self.inputs({self.risks[0]: "pass", self.safe[-1]: "lifecycle"}))
        result = self.step(exp, {self.risks[0]: "pass"})
        self.assertEqual(result.history[-1]["decision"]["reason"], "no_target_gain")
        self.assertEqual(result.best, 0)

    def test_wrong_reason_budget_and_exhaustion(self):
        key = self.risks[0]
        errors = {key: "lifecycle" if self.bank[key]["answer"] != "lifecycle" else "decision"}
        exp = rsi.start(self.root, patience=3, **self.inputs(errors))
        self.assertTrue(exp.pending["proposal"]["cause"].startswith("wrong_reason/"))
        exp = self.step(self.step(exp, errors), errors)
        self.assertEqual(exp.stop, "exhausted")
        self.assertIsNone(exp.pending)
        self.assertEqual(exp.best, 0)

    def test_no_failure_no_trial_and_no_overwrite(self):
        inputs = self.inputs({})
        exp = rsi.start(self.root, **inputs)
        self.assertEqual(exp.stop, "all_passed")
        self.assertIsNone(exp.pending)
        with self.assertRaises(FileExistsError):
            rsi.start(self.root, **inputs)
        with self.assertRaises(ValueError):
            rsi.start(self.folder / "second", limit=21, **inputs)
        with self.assertRaises(ValueError):
            rsi.start(self.folder / "empty")

    def test_incomplete_mixed_or_replayed_evidence_does_not_advance(self):
        inputs = self.inputs({self.risks[0]: "pass"})
        exp = rsi.start(self.root, **inputs)
        trial = exp.pending["trial"]
        with self.assertRaises(ValueError):
            rsi.advance(exp, trial, **inputs)
        with self.assertRaises(ValueError):
            rsi.advance(exp, "old", **self.inputs({}, exp))
        with self.assertRaises(ValueError):
            rsi.advance(exp, trial, **dict(self.inputs({}, exp), profile="other"))
        inputs = self.inputs({}, exp)
        path = inputs["sheets"][0]
        data = load(path)
        data["items"].pop()
        save(path, data)
        with self.assertRaises(ValueError):
            rsi.advance(self.reopen(), trial, **inputs)
        self.assertEqual(list(self.root.iterdir()), [self.root / "000"])
        self.assertEqual(self.reopen().pending["trial"], trial)

    def test_paired_runs_cannot_be_omitted_or_swapped(self):
        errors = {self.risks[0]: "pass"}
        inputs = self.inputs(errors)
        with self.assertRaises(ValueError):
            rsi.start(self.root, **dict(inputs, sheets=inputs["sheets"] * 2))
        inputs["sheets"] += self.inputs(errors, run=2)["sheets"]
        exp = rsi.start(self.root, **inputs)
        trial = exp.pending["trial"]
        with self.assertRaises(ValueError):
            rsi.advance(self.reopen(), trial, **self.inputs({}, exp))
        self.inputs({}, exp, run=2)
        with self.assertRaises(ValueError):
            rsi.advance(self.reopen(), trial, **dict(inputs, sheets=inputs["sheets"][::-1]))
        rsi.advance(self.reopen(), trial, **inputs)
        self.assertEqual(self.reopen().stop, "all_passed")

    def test_fix_in_only_one_of_two_stable_runs_is_not_kept(self):
        errors = {self.risks[0]: "pass"}
        inputs = self.inputs(errors)
        inputs["sheets"] += self.inputs(errors, run=2)["sheets"]
        exp = rsi.start(self.root, **inputs)
        self.inputs({}, exp)
        self.inputs(errors, exp, run=2)
        rsi.advance(exp, exp.pending["trial"], **inputs)
        self.assertEqual(exp.best, 0)
        self.assertEqual(list(exp.history[-1]["decision"]["new_failures"].values()), [["unstable"]])

    def test_changed_candidate_or_source_fails_closed(self):
        exp = rsi.start(self.root, **self.inputs({self.risks[0]: "pass"}))
        src = rsi.source()
        with patch("rsi.source", return_value=(*src[:3], "different")), self.assertRaises(ValueError):
            self.reopen()
        path = self.root / exp.pending["patch"]
        path.write_bytes(b"unreviewed change")
        with self.assertRaises(ValueError):
            self.reopen()

    def test_reticketing_reordering_and_metadata_cannot_recycle_answers(self):
        errors = {self.risks[0]: "pass"}
        inputs = self.inputs(errors)
        original = load(inputs["sheets"][0])
        exp = rsi.start(self.root, **inputs)
        original["rsi_ticket"] = load(self.root / "000/questions/1.json")["rsi_ticket"]
        original["timestamp"] = "changed"
        original["items"].reverse()
        save(inputs["sheets"][0], original)
        with self.assertRaises(ValueError):
            rsi.advance(self.reopen(), exp.pending["trial"], **inputs)
        self.assertFalse((self.root / "001").exists())

    def test_terminal_event_cannot_be_edited_without_detection(self):
        rsi.start(self.root, **self.inputs({}))
        path = self.root / "000/event.json"
        event = load(path)
        event["measurement"]["ids"] = []
        path.write_text(rsi.json_text(event), encoding="utf-8", newline="")
        with self.assertRaises(ValueError):
            self.reopen()

    def test_concurrent_answers_cannot_overwrite_history(self):
        exp = rsi.start(self.root, **self.inputs({self.risks[0]: "pass"}))
        stale = self.reopen()
        self.step(exp, {})
        with self.assertRaises(OSError):
            rsi.advance(stale, exp.pending["trial"], **self.inputs({self.risks[0]: "pass"}, exp))
        self.assertEqual(self.reopen().best, 1)

    def test_local_recursion_limit_and_reversible_patch(self):
        # Use a fixed, incomplete owner index even when the repository itself has no drift.
        paths, texts, stages, source = rsi.source()
        for owner in {stage["owner"] for stage in stages.values()}:
            texts[owner] = f"---\nname: {owner}\n---\n\n# 测试\n"
        with patch("rsi.source", return_value=(paths, texts, stages, source)):
            result = rsi.start(self.root, offline=True, limit=3)
            self.assertEqual(result.stop, "limit")
            self.assertEqual(self.reopen().best, 3)
            self.assertEqual(result.report()["score"]["passed"], 3)
            work = self.folder / "copy"
            for name in set(i["candidate"] for i in result.history[1:]):
                path = work / paths[name]
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(texts[name].encode())
            diff = self.root / result.report()["best_patch"]
            for reverse, expected in [([], result.versions[3]), (["-R"], texts)]:
                subprocess.run(["git", "-c", "core.autocrlf=false", "apply", *reverse, str(diff)],
                               cwd=work, check=True)
                for name, rel in paths.items():
                    if (work / rel).exists():
                        self.assertEqual((work / rel).read_bytes(), expected[name].encode())

    def test_unchanged_or_new_failure_category_cannot_count_as_a_fix(self):
        before = {"a": "missed/coverage", "b": "wrong_reason/decision"}
        changed = policy.compare(before, {"a": "pass", "b": "missed/decision"}, ["a"])
        self.assertFalse(changed["accepted"])
        self.assertEqual(changed["regressions"], ["b"])
        with self.assertRaises(ValueError):
            policy.compare(before, {"a": "pass"}, ["a"])
