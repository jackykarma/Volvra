"""技术决策的原始记录、修订、阶段证据与导出。"""

import json
import tempfile
import unittest
from copy import deepcopy
from pathlib import Path
from unittest.mock import patch

import technical_decisions as td


NOW = "2026-12-26T17:45:03+08:00"
DECISION = {
    "id": "TD-001", "category": "缓存", "spec_refs": ["4.1.1"], "actor": "ai",
    "context": "目录页重复读取封面", "basis": "调查报告第 2 节",
    "choice": "按目录缓存", "rationale": "目录切换时能一次释放",
    "alternatives": [{"option": "按用户缓存", "rejected_reason": "跨目录保留的封面太多"}],
    "risks": "重命名可能导致缓存失效", "reversibility": "关闭缓存开关",
    "reconsider_when": "单目录超过 10 MB", "validation": "测量最大目录的内存峰值",
}
DESIGN = {"stage": "tech-design", "attempt": 1, "verdict": "pass", "tech_grade": "standard",
          "technical_decisions": [DECISION]}
UPDATE = {"id": "TD-001", "result": "unverified", "cause": "unknown",
          "summary": "还未测量内存峰值", "evidence": "quality/acceptance-test.md 第 2 节"}
CHECK = {"stage": "verification", "attempt": 1, "verdict": "pass", "decision_updates": [UPDATE]}


class DecisionTest(unittest.TestCase):
    def setUp(self):
        self.state = {"requirement_id": "REQ-20261226-covers-1", "mode": "semi", "build_commit": None}

    def accept(self, receipt):
        self.assertEqual(td.update(self.state, receipt, NOW), [])
        return self.state.get("technical_decisions", {}).get("decisions")

    def reject(self, receipt, field):
        before = deepcopy(self.state)
        errors = td.update(self.state, receipt, NOW)
        self.assertIn(field, " ".join(errors))
        self.assertEqual(self.state, before)

    def test_initial_decision_is_a_snapshot_in_both_modes(self):
        for mode, actor in [("semi", "ai-human"), ("auto", "human")]:
            self.state["mode"] = mode
            self.state.pop("technical_decisions", None)
            receipt = deepcopy(DESIGN)
            receipt["technical_decisions"][0]["actor"] = actor
            record, = self.accept(receipt)
            receipt["technical_decisions"][0]["alternatives"].clear()
            self.assertEqual(record["alternatives"], DECISION["alternatives"])
            self.assertEqual((record["actor"], record["recorded_at"], record["attempt"]), (actor, NOW, 1))
            self.assertEqual(self.state["technical_decisions"]["mode"], mode)
            self.assertEqual(self.state["technical_decisions"]["requirement_id"], self.state["requirement_id"])

    def test_design_requires_valid_fields_and_distinct_options(self):
        for field in DECISION:
            with self.subTest(missing=field):
                item = dict(DECISION)
                item.pop(field)
                self.reject(dict(DESIGN, technical_decisions=[item]), field)
        for field, value in [
            ("id", "TD-000"), ("id", []), ("id", "TD-1"), ("actor", "bot"),
            ("spec_refs", [" "]), ("context", 1), ("risks", "\n"), ("updates", []),
            ("alternatives", []), ("alternatives", [None]), ("alternatives", [{"option": "备选"}]),
            ("alternatives", [{"option": DECISION["choice"], "rejected_reason": "重复"}]),
        ]:
            with self.subTest(field=field, value=value):
                self.reject(dict(DESIGN, technical_decisions=[dict(DECISION, **{field: value})]), field)
        for bad in (None, {}, [1], [DECISION, DECISION]):
            self.reject(dict(DESIGN, technical_decisions=bad), "technical_decisions")
        self.reject(dict(DESIGN, technical_decisions=[dict(DECISION, revision_reason=1)]), "revision_reason")

    def test_only_light_can_have_no_decisions_and_must_explain(self):
        light = dict(DESIGN, technical_decisions=[], tech_grade="light")
        self.reject(light, "no_decision_reason")
        light["no_decision_reason"] = "只改一处文案"
        for grade in ("standard", "full"):
            self.reject(dict(light, tech_grade=grade), "light")
        self.assertEqual(self.accept(light), [])
        self.assertIn("只改一处文案", str(self.state["technical_decisions"]))
        self.accept({"stage": "implementation", "attempt": 1, "verdict": "pass", "commit": "abcdef0"})
        self.reject(CHECK, "TD-001")

    def test_challenge_rejection_and_revision_retain_original_and_bind_evidence_to_its_version(self):
        self.accept(DESIGN)
        rejected = dict(UPDATE, result="refuted", cause="decision", summary="大目录超限")
        self.accept(dict(CHECK, stage="design-challenge", verdict="fail", decision_updates=[rejected]))
        change = dict(DECISION, choice="只缓存可见行")
        new = dict(DECISION, id="TD-002", choice="限制并发读取")
        second = dict(DESIGN, attempt=2, technical_decisions=[change, new])
        self.reject(second, "revision_reason")
        self.reject(dict(second, technical_decisions=[new]), "TD-001")
        change["revision_reason"] = "控制峰值"
        first, added = self.accept(second)
        self.assertEqual(first["choice"], DECISION["choice"])
        self.assertEqual(first["revisions"][0]["choice"], change["choice"])
        self.assertEqual(first["revisions"][0]["revision_reason"], "控制峰值")
        self.assertEqual(added["attempt"], 2)
        self.state["revision"] = 1
        self.accept(dict(second, attempt=3))
        self.reject(CHECK, "TD-002")
        first, added = self.accept(dict(CHECK, decision_updates=[dict(UPDATE, id="TD-002"), UPDATE]))
        self.assertEqual(len(first["revisions"]), 1)
        self.assertEqual([u["revision"] for u in first["updates"]], [0, 1])
        self.assertEqual(first["updates"][0]["verdict"], "fail")
        self.assertEqual(added["updates"][0]["revision"], 0)
        self.assertEqual(added["updates"][0]["flow_revision"], 1)

    def test_all_evidence_stages_require_one_update_per_decision(self):
        self.accept(DESIGN)
        for stage in ("design-challenge", "implementation", "verification", "fix",
                      "ux-review", "product-acceptance", "knowledge-capture"):
            with self.subTest(stage=stage):
                self.reject({"stage": stage, "verdict": "pass", "attempt": 1}, "decision_updates")
        for bad in ({}, [False], [UPDATE, UPDATE], [dict(UPDATE, id="TD-002")], [dict(UPDATE, id={})]):
            self.reject(dict(CHECK, decision_updates=bad), "decision_updates")
        for field, value in [("cause", []), ("result", "passed"), ("summary", ""), ("evidence", None),
                             ("defects", [3]), ("rework", False), ("revision", 42)]:
            self.reject(dict(CHECK, decision_updates=[dict(UPDATE, **{field: value})]), field)

    def test_verdict_and_cause_do_not_imply_a_decision_result(self):
        self.accept(DESIGN)
        for result, cause in [("refuted", "implementation"), ("supported", "decision")]:
            self.reject(dict(CHECK, decision_updates=[dict(UPDATE, result=result, cause=cause)]), "decision")
        problem = dict(UPDATE, cause="implementation", defects=["BUG-2"], rework="补上缓存清理")
        self.state["build_commit"] = "abcdef0"
        self.accept(dict(CHECK, verdict="fail", decision_updates=[problem]))
        self.accept(dict(CHECK, stage="fix", commit="1234567"))
        record, = self.accept(dict(CHECK, attempt=2, commit="1234567"))
        failed, fixed, retest = record["updates"]
        self.assertEqual((failed["build_commit"], failed["defects"], failed["rework"]),
                         ("abcdef0", ["BUG-2"], "补上缓存清理"))
        self.assertEqual((fixed["stage"], fixed["build_commit"]), ("fix", "1234567"))
        self.assertEqual((retest["attempt"], retest["result"]), (2, "unverified"))

    def test_unrelated_stages_and_pauses_do_not_start_an_archive(self):
        self.accept(dict(DESIGN, verdict="needs-human"))
        self.accept({"stage": "test-planning", "attempt": 1, "verdict": "pass"})
        with tempfile.TemporaryDirectory() as directory:
            td.export(Path(directory), self.state)
            self.assertFalse(list(Path(directory).iterdir()))

    def test_repeated_evidence_after_rejection_and_fix_is_tied_to_the_checked_build(self):
        self.accept(DESIGN)
        self.state["build_commit"] = "abcdef0"
        self.accept(dict(CHECK, stage="product-acceptance", commit="deadbee", verdict="fail"))
        self.accept(dict(CHECK, stage="fix", commit="bbccdd2"))
        supported = dict(UPDATE, result="supported", cause="none", summary="内存峰值符合预期")
        record, = self.accept(dict(CHECK, commit="bbccdd2", decision_updates=[supported]))
        self.assertEqual([u["build_commit"] for u in record["updates"]], ["abcdef0", "bbccdd2", "bbccdd2"])
        self.assertEqual(record["updates"][-1]["result"], "supported")

    def test_exports_are_rebuilt_from_state_and_failed_write_keeps_previous_file(self):
        self.accept(DESIGN)
        self.accept(CHECK)
        with tempfile.TemporaryDirectory() as directory:
            req = Path(directory)
            data = req / "engineering" / "technical-decisions.json"
            report = data.with_suffix(".md")
            td.export(req, self.state)
            original = report.read_bytes()
            for value in (DECISION["choice"], "TD-001", "未验证", UPDATE["evidence"]):
                self.assertIn(value, original.decode("utf-8"))
            self.accept(dict(CHECK, attempt=2))
            with patch.object(Path, "replace", side_effect=OSError("文件占用")):
                with self.assertRaises(OSError):
                    td.export(req, self.state)
            self.assertEqual(report.read_bytes(), original)
            self.assertEqual(set(data.parent.iterdir()), {data, report})
            report.unlink()
            data.write_text("{}", encoding="utf-8")
            td.export(req, self.state)
            self.assertEqual(json.loads(data.read_text(encoding="utf-8")), self.state["technical_decisions"])
            self.assertEqual(report.read_text(encoding="utf-8").count(UPDATE["evidence"]), 2)


if __name__ == "__main__":
    unittest.main()
