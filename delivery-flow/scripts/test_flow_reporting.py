"""交付指标按历史事件复算，避免修订、暂停和重试改变统计口径。"""
import unittest
from pathlib import Path

import flow_reporting


def event(second, stage, result, **extra):
    return {"at": f"2026-12-28T09:00:{second:02d}+08:00", "stage": stage, "result": result, **extra}


def sample(*history, **extra):
    return {"requirement_id": "REQ-20261228-demo-1", "stage": "tech-design", "status": "running",
            "revision": 0, "flags": {}, "runs": {}, "completed": [], "build_commit": None,
            "history": list(history), **extra}


def report(state):
    return flow_reporting.report(state, [], [], Path(__file__).with_suffix(".no-decisions"))


class ReportingTests(unittest.TestCase):
    def test_revise_preserves_old_failures_and_does_not_recount_carried_ux(self):
        state = sample(event(0, "entry", "prepared"), event(1, "entry", "pass"),
                       event(2, "ux-design", "pass"), event(3, "tech-design", "gate-fail"),
                       event(4, "tech-design", "pass"), event(5, "verification", "fail"),
                       event(6, "fix", "revised", revision=0),
                       revision=1, completed=["ux-design"])
        data = flow_reporting.metrics(state, [])
        self.assertEqual(data["first_pass_rate"], 33.3)
        self.assertEqual(data["first_pass_numerator"], 1)
        self.assertEqual(data["first_pass_denominator"], 3)
        self.assertIn("1/3", report(state))
        state["history"].extend([event(7, "tech-design", "pass"), event(8, "tech-design", "pass")])
        data = flow_reporting.metrics(state, [])
        self.assertEqual(data["first_pass_rate"], 50.0)
        self.assertEqual(data["first_pass_by_revision"]["1"], {"tech-design": "pass"})

    def test_first_submitted_attempt_counts_format_and_gate_rejections_only_once(self):
        state = sample(event(0, "entry", "pass"), event(1, "tech-design", "needs-human"),
                       event(2, "tech-design", "resumed", actor="human"), event(3, "tech-design", "pass"),
                       event(4, "test-planning", "format-error"), event(5, "test-planning", "format-error"),
                       event(6, "test-planning", "pass"), event(7, "verification", "gate-fail"))
        data = flow_reporting.metrics(state, [])
        self.assertEqual(data["first_pass_rate"], 33.3)
        self.assertEqual(data["first_pass_denominator"], 3)
        self.assertEqual(data["gate_failures"], 1)
        self.assertEqual(data["format_errors"], 2)
        self.assertEqual(data["gate_failures_by_stage"], {"verification": 1})

    def test_no_attempt_does_not_treat_surviving_baselines_as_success(self):
        state = sample(event(0, "entry", "pass"), event(1, "ux-design", "paused"),
                       status="paused", completed=["ux-design"])
        self.assertIsNone(flow_reporting.metrics(state, [])["first_pass_rate"])
        self.assertIn("无样本", report(state))

    def test_decisions_exclude_automatic_recovery_and_unanswered_requests(self):
        state = sample(event(0, "entry", "prepared"), event(3, "entry", "pass"),
                       event(4, "entry", "waiting", kind="requirements"),
                       event(9, "entry", "resumed", kind="requirements", actor="human", has_decision=True),
                       event(10, "tech-design", "gate-fail"),
                       event(20, "tech-design", "resumed", actor="auto", has_decision=True),
                       event(21, "tech-design", "needs-human", decisions=[{}]),
                       event(24, "tech-design", "resumed", actor="human", has_decision=True),
                       event(25, "tech-design", "pass", decisions=[{}]), status="paused",
                       pause={"decisions": [{}]}, intake=[
                           {"key": "product-scope", "actor": "auto", "decision": "仅作为可逆假设"},
                           {"key": "emulator", "actor": "human", "decision": "不应公开的设备备注"},
                       ])
        data = flow_reporting.metrics(state, [])
        self.assertEqual(data["human_wait_seconds"], 8)
        self.assertEqual(data["auto_pause_seconds"], 10)
        self.assertEqual(data["human_resumes"], 2)
        self.assertEqual(data["auto_resumes"], 1)
        self.assertEqual(data["human_decisions_recorded"], 3)
        self.assertEqual(data["pending_decisions"], 1)
        self.assertEqual(data["auto_decisions"], 1)
        self.assertEqual(data["pauses"], 4)
        self.assertNotIn("设备备注", report(state))
        self.assertNotIn("设备备注", str(data))

    def test_unregistered_defects_do_not_imply_all_cases_passed(self):
        state = sample(event(0, "verification", "gate-fail"),
                       quality={"defects": {}, "pending_findings": {"TC-2": {}}, "exceptions": {"TC-3": {}}},
                       evidence={})
        data = flow_reporting.metrics(state, [])["quality"]
        self.assertEqual(data.get("registered_defects"), 0)
        self.assertEqual(data["pending_findings"], 1)
        self.assertEqual(data["exceptions"], 1)
        self.assertIn("正式缺陷未登记", report(state))
        self.assertIn("待确认 1", report(state))
        self.assertIn("待核实用例 1", report(state))

    def test_candidates_and_gaps_are_reported_separately_from_closed_defects(self):
        batch = {"revision": 2, "commit": "123abcf" + "0" * 33, "independence": "受限信息",
                 "fixes": [{"id": "D-1"}], "review": {"verdict": "withdrawn"}}
        state = sample(evidence={}, quality={"defects": {}, "candidate_repairs": [batch],
                                             "red_line_gaps": {"R02": ["TC-092"]},
                                             "blocked_fixes": {"D-2": {"reason": "受限信息"}}})
        result = report(state)
        self.assertIn("候选修复 123abcf（已撤回）", result)
        self.assertIn("R02 待独立复验 TC-092", result)
        self.assertIn("依赖未解决的缺陷 D-2", result)
        self.assertNotIn("受限信息", result)
        self.assertNotIn("受限信息", str(flow_reporting.metrics(state, [])))

    def test_legacy_recovery_without_actor_or_confirmation_keeps_origin_unknown(self):
        state = sample(event(0, "entry", "pass"), event(1, "verification", "gate-fail"),
                       event(6, "verification", "resumed", kind=None))
        data = flow_reporting.metrics(state, [])
        self.assertEqual(data["human_wait_seconds"], 0)
        self.assertEqual(data["unknown_pause_seconds"], 5)
        self.assertEqual(data["human_decisions_recorded"], 0)
        self.assertIn("人工决定未登记", report(state))
        self.assertIn("来源未知 1 次（暂停 0 分 5 秒）", report(state))

    def test_legacy_pause_needs_an_explicit_confirmation_to_count_human_wait(self):
        state = sample(event(0, "entry", "waiting", kind="requirements"),
                       event(2, "entry", "resumed", kind="requirements"),
                       event(3, "tech-design", "paused"), event(9, "tech-design", "resumed"))
        data = flow_reporting.metrics(state, [])
        self.assertEqual(data["human_wait_seconds"], 2)
        self.assertEqual(data["human_decisions_recorded"], 1)
        self.assertEqual(data["unknown_pause_seconds"], 6)

    def test_closed_defects_are_still_registered(self):
        state = sample(quality={"defects": {"D-1": {"status": "closed"}}}, evidence={})
        data = flow_reporting.metrics(state, [])["quality"]
        self.assertEqual(data.get("registered_defects"), 1)
        self.assertEqual(data["defects"], {"closed": 1})

    def test_feasibility_lists_case_counts_without_disclosing_case_names(self):
        state = sample(flags={"has_ui": True}, evidence={"plan": {"cases": [
            {"id": "TC-1", "tags": ["ui", "data"], "requires": ["screenshot", "readback", "log"]},
            {"id": "TC-2", "tags": ["motion"], "requires": ["screenshot", "recording", "log"]},
        ]}})
        data = flow_reporting.metrics(state, [])
        self.assertEqual(data.get("feasibility"), {
            "requires": {"screenshot": 2, "recording": 1, "readback": 1, "log": 2}, "mixed_cases": 1})
        self.assertIn("截图 2", report(state))
        self.assertNotIn("TC-1", report(state))
