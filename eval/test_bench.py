"""Offline only. No authentication, agent, or container runtime required."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import bench
import worker


class BenchTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name) / "study"
        self.case = Path(__file__).parent / "cases" / "P02"

    def plan(self, rounds=1):
        bench.plan(self.root, [self.case], {"codex": "test", "cursor": "test"}, rounds, 600, 17)
        return bench.load(self.root / "plan.json")

    def test_plan_is_offline_balanced_and_immutable(self):
        with patch("subprocess.Popen", side_effect=AssertionError("unexpected process")):
            jobs = self.plan(2)["jobs"]
            self.assertEqual(len(jobs), 8)
            for host in ("codex", "cursor"):
                arms = [j["arm"] for j in jobs if j["host"] == host]
                self.assertEqual(set(arms[:2]), {"native", "volvra-auto"})
                self.assertEqual(arms[:2], arms[2:][::-1])
            with self.assertRaises(FileExistsError):
                self.plan()
            with self.assertRaises(ValueError):
                bench.pack(self.root, 0)
            packet = bench.pack(self.root, 1)
            self.assertFalse((packet / "checks.json").exists())
            self.assertTrue((packet / "project/TASK.md").exists())
            self.assertTrue((packet / "project/orders.py").is_file())
            self.assertNotIn("expected", (packet / "job.json").read_text(encoding="utf-8"))
            with self.assertRaises(FileExistsError):
                bench.pack(self.root, 1)

    def test_modified_inputs_rejected(self):
        self.plan()
        (self.root / "cases/P02/project/orders.py").write_text("edited")
        with self.assertRaises(ValueError):
            bench.pack(self.root, 1)

    def test_noninteractive_or_cancelled_worker_never_spends(self):
        self.plan()
        d = bench.pack(self.root, 1)
        with patch("subprocess.Popen", side_effect=AssertionError("live call")), \
             patch("sys.stdin.isatty", return_value=False):
            with self.assertRaises(ValueError):
                worker.execute(d)
        with patch("builtins.print"), patch("builtins.input", return_value="no"), patch("sys.stdin.isatty", return_value=True), \
             patch("sys.stdout.isatty", return_value=True), patch("subprocess.Popen", side_effect=AssertionError):
            with self.assertRaises(ValueError):
                worker.execute(d)
        self.assertFalse((d / "started").exists())

    def submission(self, slot, status="exited"):
        folder = bench.pack(self.root, slot)
        job = bench.load(folder / "job.json")
        worker.save(folder / "result.json", dict(job=job, snapshot=worker.digest(folder / "project"),
                    status=status, exit_code=0, cli="fake",
                    tokens_observed=None, flow_states=0, seconds=5))
        return folder

    def review(self, value=True):
        rules = bench.load(self.case / "checks.json")["criteria"]
        return dict(id=bench.load(self.root / "plan.json")["jobs"][0]["id"],
                    checks=dict.fromkeys(rules, value), evidence="reviewer-1/log", ready=True)

    def test_no_cherry_picking_or_incomplete_pairs(self):
        jobs = self.plan()["jobs"]
        one = self.submission(1)
        with self.assertRaises(ValueError):
            bench.grade(self.root, 1, one, {"ready": True})
        bench.grade(self.root, 1, one, self.review())
        with self.assertRaises(FileExistsError):
            bench.grade(self.root, 1, one, self.review(False))
        self.assertEqual(bench.report(self.root)["pairs"], 0)
        two = self.submission(2, "timeout")
        with self.assertRaises(ValueError):
            bench.grade(self.root, 2, one, self.review())
        bench.grade(self.root, 2, two, None)
        result = bench.report(self.root)
        self.assertEqual(result["pairs"], 1)
        self.assertEqual(result["missing"], [3, 4])
        group = result["groups"][jobs[0]["host"] + "/delivery"]
        self.assertEqual(group["delta_pp"], 100 if jobs[0]["arm"] == "volvra-auto" else -100)
        self.assertIsNone(group["native"]["tokens_observed"])

    def test_real_launch_is_single_use_with_mocked_host(self):
        self.plan()
        d = bench.pack(self.root, 1)
        def fake_invoke(argv, directory, seconds):
            self.assertIn("--model", argv)
            self.assertEqual(seconds, 600)
            (directory / "events.jsonl").write_text(
                '{"type":"turn.completed","usage":{"input_tokens":5,"output_tokens":3}}\n')
            return 0, "exited"
        with patch("sys.stdin.isatty", return_value=True), patch("sys.stdout.isatty", return_value=True), \
             patch("worker.secrets.token_hex", return_value="code"), patch("builtins.input", return_value="code"), \
             patch("worker.prepare"), patch("worker.shutil.which", return_value="fake"), \
             patch("worker.subprocess.check_output", return_value="stub"), patch("builtins.print"), \
             patch("worker.invoke", side_effect=fake_invoke) as invoke:
            worker.execute(d)
            with self.assertRaises(ValueError):
                worker.execute(d)
            invoke.assert_called_once()
        self.assertEqual(bench.load(d / "result.json")["tokens_observed"], 8)

    def test_hold_is_separate_and_changes_are_detected(self):
        hold = self.case.parent / "P06"
        bench.plan(self.root, [hold], {"cursor": "model"}, 1, 100, 2)
        for slot in (1, 2):
            folder = self.submission(slot)
            file = folder / "result.json"
            result = bench.load(file)
            if slot == 2:
                (folder / "project/shared.json").write_text("{}")
                with self.assertRaises(ValueError):
                    bench.grade(self.root, slot, folder, None)
                result["snapshot"] = worker.digest(folder / "project")
                file.write_text(json.dumps(result))
            review = bench.load(bench.blind(self.root, slot, folder) / "review.json")
            review.update(ready=False, evidence="independent review",
                          checks=dict.fromkeys(review["checks"], True))
            self.assertEqual(bench.grade(self.root, slot, folder, review), slot == 1)
        report = bench.report(self.root)
        self.assertTrue(report["complete"])
        self.assertEqual(list(report["groups"]), ["cursor/hold"])

    def test_orders_oracle_distinguishes_regressions(self):
        import csv
        import io
        import orders_grader as oracle

        def observe(action, status, raw):
            entries = [row for row in json.loads(raw) if row["status"] == status]
            if action == "list":
                return 0, json.dumps(entries[:2]).encode(), raw
            out = io.StringIO(newline="")
            writer = csv.writer(out, quoting=csv.QUOTE_ALL)
            writer.writerow(["id", "customer", "total_cents"])
            for row in entries:
                writer.writerow([row["id"], row["customer"], row["total_cents"]])
            return 0, out.getvalue().encode(), raw

        self.assertFalse(oracle.grade(observe))
        failures = oracle.grade(lambda a, s, raw: (0, b"", b"changed"))
        self.assertIn("input-changed", failures)
        self.assertIn("export/paid", failures)

    def test_invalid_model_or_timeout_not_accepted(self):
        for model, seconds in (("auto", 1), ("test", 0), ("x --extra", 1)):
            with self.assertRaises(ValueError):
                bench.plan(self.root, [self.case], {"codex": model}, 1, seconds, 2)

    def test_blind_review_and_verified_spend(self):
        job = self.plan()["jobs"][0]
        submission = self.submission(1)
        anon = bench.blind(self.root, 1, submission)
        self.assertTrue((anon / "project/orders.py").is_file())
        self.assertTrue((anon / "review.json").is_file())
        self.assertFalse((anon / "job.json").exists())
        self.assertFalse((anon / "result.json").exists())
        with self.assertRaises(ValueError):
            bench.grade(self.root, 1, submission, self.review(), -1)
        bench.grade(self.root, 1, submission, self.review(), 1.5)
        two = self.submission(2, "timeout")
        bench.grade(self.root, 2, two, None, 2)
        group = bench.report(self.root)["groups"][job["host"]+"/delivery"]
        self.assertEqual(group[job["arm"]]["usd_per_pass"], 1.5)
        self.assertEqual(bench.report(self.root)["recorded_usd"], 3.5)
