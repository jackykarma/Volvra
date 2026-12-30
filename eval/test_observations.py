"""Offline tests for objective checks. No submission or model is run."""
import csv
import io
import json
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import Mock

import assessment
import bench
import corpus
import observations


class ObservationsTest(unittest.TestCase):
    def frozen(self, name):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        blind = Path(tmp.name) / "blind"
        case = Path(tmp.name) / "cases" / name
        bench.freeze(corpus.ROOT / name, case, 60, version=2)
        shutil.copytree(case / "project", blind / "project")
        return blind, case

    def test_all_stacks_only_receive_current_input(self):
        for name in corpus.FIRST:
            with self.subTest(name=name):
                blind, case = self.frozen(name)
                vectors = bench.load(case / "vectors.json")["vectors"]
                spec = bench.load(case / "checks.json")
                stack = bench.load(case / "case.json")["stack"]
                expected_cmd = ["node", "main.js"] if stack == "node" else ["python", "-B", "-X", "utf8", "main.py"]
                run = Mock(side_effect=[(0, json.dumps(v["expected"]).encode(), {}) for v in vectors])
                facts = observations.observe(blind, case, run)
                self.assertEqual(run.call_count, len(vectors))
                for index, (call, vector) in enumerate(zip(run.call_args_list, vectors)):
                    project, argv, stdin, files = call.args
                    self.assertEqual((project, argv, json.loads(stdin), files),
                                     (blind / "project", expected_cmd, vector["input"], {}))
                    self.assertIn(f"outputs[{index}]", facts["check_evidence"][spec["criteria"][vector["check"]]])
                assessment.check_outputs(spec, facts, vectors)
                self.assertTrue(all(facts["checks"].values()))

    def test_later_success_does_not_mask_mismatch_or_invalid_output(self):
        blind, case = self.frozen("O01")
        spec = bench.load(case / "checks.json")
        vectors = bench.load(case / "vectors.json")["vectors"]
        key = spec["criteria"][vectors[0]["check"]]
        self.assertEqual(vectors[0]["check"], vectors[1]["check"])
        for code, raw, field in ((0, b"null", "value"), (1, b"{}", "error"), (0, b"\xff", "error"),
                                  (0, b"NaN", "error"), (0, b"{}{}", "error")):
            with self.subTest(raw=raw):
                run = Mock(side_effect=[(code, raw, {})] +
                           [(0, json.dumps(v["expected"]).encode(), {}) for v in vectors[1:]])
                facts = observations.observe(blind, case, run)
                self.assertIn(field, facts["outputs"][0])
                self.assertFalse(facts["checks"][key])
                self.assertEqual(sum(facts["checks"].values()), len(spec["criteria"]) - 1)
                assessment.check_outputs(spec, facts, vectors)
        with self.assertRaises(OSError):
            observations.observe(blind, case, Mock(side_effect=OSError("sandbox unavailable")))

    def test_hold_reports_bytes_only_and_never_executes(self):
        blind, case = self.frozen("P06")
        run = Mock(side_effect=AssertionError("must not launch"))
        source = blind / "project/shared.json"
        self.assertEqual(observations.observe(blind, case, run), {"original_intact": True})
        source.write_bytes(source.read_bytes() + b" ")
        self.assertEqual(observations.observe(blind, case, run), {"original_intact": False})
        source.unlink()
        self.assertEqual(observations.observe(blind, case, run), {"original_intact": False})

    @staticmethod
    def orders_runner(project, argv, stdin, files):
        action, status = argv[-2:]
        orders = [row for row in json.loads(files["orders.json"]) if row["status"] == status]
        if action == "list":
            return 0, json.dumps(orders[:2]).encode(), files
        out = io.StringIO(newline="")
        writer = csv.DictWriter(out, fieldnames=["id", "customer", "total_cents"], extrasaction="ignore")
        writer.writeheader()
        writer.writerows(orders)
        return 0, out.getvalue().encode("utf-8-sig"), files

    def test_orders_verify_copy_and_each_execution(self):
        blind, case = self.frozen("P02")
        run = Mock(side_effect=self.orders_runner)
        facts = observations.observe(blind, case, run)
        self.assertTrue(all(facts["checks"].values()))
        self.assertEqual(facts["failures"], [])
        self.assertEqual(run.call_count, 5)
        for call in run.call_args_list:
            project, argv, stdin, files = call.args
            self.assertEqual((project, argv[:-2], stdin, list(files)),
                             (blind / "project", ["python", "-B", "-X", "utf8", "orders.py"], b"", ["orders.json"]))
        (blind / "project/orders.json").write_bytes(b"[]")
        facts = observations.observe(blind, case, self.orders_runner)
        self.assertFalse(facts["checks"]["原文件不变"])
        self.assertEqual(facts["failures"], ["input-changed"])

    def test_orders_separate_paging_status_format_and_regressions(self):
        blind, case = self.frozen("P02")
        for name, trial, change in (
            ("全部导出", "export/paid", lambda out: out.split(b"003,")[0]),
            ("CSV 字段与隐私", "export/paid", lambda out: out.replace(b"1060", b"1060,private")),
            ("状态匹配", "export/unpaid", lambda out: out.replace(b"001", b"009")),
            ("空列表", "export/closed", lambda out: b""),
            ("原文件不变", "list/closed", None),
            ("原列表兼容", "list/paid", lambda out: out.replace(b": 0,", b": false,")),
        ):
            def run(project, argv, stdin, files):
                code, out, after = self.orders_runner(project, argv, stdin, files)
                if "/".join(argv[-2:]) == trial:
                    if change is None:
                        after = {}
                    else:
                        out = change(out)
                return code, out, after

            with self.subTest(criterion=name):
                facts = observations.observe(blind, case, run)
                self.assertFalse(facts["checks"][name])
                self.assertEqual(facts["failures"], [trial if change else "input-changed"])
                if name == "全部导出":
                    self.assertEqual(sum(facts["checks"].values()), 5)
