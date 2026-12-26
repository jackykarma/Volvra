"""基准题与评分规则自检。模拟答卷只验证评分器，不代表专业技能的实测表现。"""
import importlib.util
import unittest
from copy import deepcopy
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2] / "teams/quality/eval"
SPEC = importlib.util.spec_from_file_location("quality_eval", ROOT / "evaluate.py")
evaluation = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(evaluation)


class EvaluationTest(unittest.TestCase):
    def setUp(self):
        self.bank = evaluation.bank()
        self.sheet = evaluation.export(self.bank)
        for item in self.sheet["items"]:
            item["answer"] = self.bank[item["id"]]["answer"]
            item["reason"] = "人工核对判定依据"

    def test_export_is_blind_and_complete(self):
        self.assertGreaterEqual(len(self.bank), 60)
        for skill in {v["skill"] for v in self.bank.values()}:
            rows = [v for v in self.bank.values() if v["skill"] == skill]
            self.assertCountEqual([v["type"] for v in rows], evaluation.TYPES)
        for row in evaluation.export(self.bank)["items"]:
            self.assertEqual(set(row), {"id", "skill", "prompt", "answer", "reason"})
            self.assertFalse(row["answer"] or row["reason"])

    def test_wrong_answer_vs_miss_and_instability(self):
        other = deepcopy(self.sheet)
        passed = [r for r in other["items"] if r["answer"] == "pass"]
        risks = [r for r in other["items"] if r["answer"] != "pass"]
        passed[0]["answer"] = "coverage"
        risks[0]["answer"] = "pass"
        risks[1]["answer"] = "evidence" if risks[1]["answer"] != "evidence" else "scope"
        result = evaluation.score(self.bank, [self.sheet, other])
        self.assertEqual(result["overall"]["false_alarms"], 1)
        self.assertEqual(result["overall"]["missed"], 1)
        self.assertEqual(result["overall"]["wrong_reason"], 1)
        self.assertEqual(result["overall"]["unstable"], 3)
        self.assertEqual(len(result["errors"]), 3)
        self.assertIsNone(evaluation.score(self.bank, [self.sheet])["overall"]["stability"])

    def test_do_not_compare_different_sets_or_omit_hard_cases(self):
        for edit in (lambda s: s.update(version="yesterday"), lambda s: s["items"].pop(),
                     lambda s: s["items"].append(s["items"][0]), lambda s: s["items"][0].update(reason="")):
            other = deepcopy(self.sheet)
            edit(other)
            with self.assertRaises(ValueError):
                evaluation.score(self.bank, [other])
