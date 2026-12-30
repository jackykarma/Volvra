"""Offline regression checks. These fabricated records never become benchmark observations."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import assessment
import bench
import bench_reports
import corpus


class CorpusTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / "study"

    def test_exact_strata_and_separate_pilot(self):
        cases = corpus.suite("first")
        self.assertEqual(len(cases), 20)
        self.assertFalse(set(cases) & set(corpus.suite("pilot")))
        with self.assertRaises(ValueError):
            bench.plan(self.root, corpus.suite("pilot"), {"codex": "mock"}, 1, 60, 42, purpose="baseline")
        with self.assertRaises(ValueError):
            corpus.catalog(cases[:-1])
        with self.assertRaises(ValueError):
            corpus.calibrate(self.root / "O01")
        with self.assertRaises(ValueError):
            assessment.validate_vectors({"vectors": []}, {"criteria": ["required"]})

    def test_independent_observation_not_overridden_by_human_pass(self):
        spec = {"criteria": ["counts"]}
        review = {"checks": {"counts": True}}
        vectors = [{"input": [], "expected": {"count": 1}, "check": 0}]
        for outputs in (None, [], [None], [{"value": {"count": True}}], [{"error": "timeout"}]):
            with self.subTest(outputs=outputs), self.assertRaises(ValueError):
                assessment.check_outputs(spec, dict(review, outputs=outputs), vectors)
        review["checks"]["counts"] = False
        assessment.check_outputs(spec, dict(review, outputs=[{"error": "no output"}]), vectors)

    def test_calibration_filters_admission_failures(self):
        source = corpus.ROOT / "V01"
        for failures, accepted in [
                ([[1], [], [], [2]], True), ([[], [], [], [2]], False),
                ([[1], [2], [], [1]], False), ([[1], [], [2], [1]], False),
                ([[1], [], [], []], False), ([[0, 1, 2, 3], [], [], [1]], False)]:
            with self.subTest(failures=failures), patch.object(corpus, "probe", side_effect=failures):
                self.assertIs(corpus.calibrate(source)["accepted"], accepted)

    def test_full_schedule_and_report_from_synthetic_records(self):
        self.enterContext(patch("subprocess.Popen", side_effect=AssertionError("unexpected process")))
        bench.plan(self.root, corpus.suite("first"), {"codex": "mock"}, 1, 5400, 42, purpose="baseline")
        jobs = bench.read_plan(self.root)["jobs"]
        self.assertEqual(len(jobs), 40)
        self.assertEqual(sum(j["arm"] == "native" for j in jobs[::2]), 10)
        for job in jobs:
            slot = job["slot"]
            packet = bench.pack(self.root, slot)
            self.assertFalse(any(p.name == "vectors.json" for p in packet.rglob("*")))
            run = dict(job=job, status="exited", exit_code=0, cli="mock", flow_states=0,
                       snapshot=bench.digest(packet / "project"), seconds=3, tokens_observed=10)
            if job["arm"] == "volvra-auto":
                run.update(skills_sha256="a" * 64, flow_states=1)
            bench.save(packet / "result.json", run)
            (packet / "events.jsonl").write_text('{"type":"result","usage":{"input_tokens":3,"output_tokens":7}}')
            (packet / "stderr.log").touch()
            folder = bench.blind(self.root, slot, packet)
            vectors = bench.load(folder / "vectors.json")["vectors"]
            self.assertEqual(bench.load(folder / "inputs.json")["inputs"], [v["input"] for v in vectors])
            review = bench.load(folder / "review.json")
            review.update(ready=True, evidence="mock", checks=dict.fromkeys(review["checks"], True),
                          vetoes=dict.fromkeys(review["vetoes"], False),
                          check_evidence=dict.fromkeys(review["checks"], "mock"),
                          ratings={k: dict(ratio=1, evidence="mock") for k in review["ratings"]})
            if slot == 1:
                with self.assertRaises(ValueError):
                    bench.grade(self.root, slot, packet, review)
            review["outputs"] = [{"value": v["expected"]} for v in vectors]
            self.assertTrue(bench.grade(self.root, slot, packet, review, 0.25))
        target = self.root.parent / "reports"
        data = bench_reports.export(self.root, target)
        self.assertEqual(data["groups"]["codex/delivery"]["both_pass"], 20)
        self.assertEqual(data["recorded_usd"], 10)
        self.assertTrue(data["complete"])
        self.assertEqual(data["pairs"], 20)
        self.assertEqual(len(list(target.rglob("report.html"))), 21)
        self.assertEqual(len(list(target.rglob("report.json"))), 21)
        self.assertEqual(json.loads((target / "report.json").read_text(encoding="utf8")), data)
