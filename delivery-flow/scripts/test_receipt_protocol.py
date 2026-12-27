"""结构化回执、人工报告与门禁计数的边界。"""
import unittest
from test_flow import CHALLENGE, FlowCase, RID, flow

REPORT = "quality/design-challenge.md"
RELEASE = "quality/volvra-release-gate.md"


class ProtocolTest(FlowCase):
    def setUp(self):
        super().setUp()
        self.start()
        self.assertTrue(self.advance("tech-design", tech_grade="standard")[0])

    def test_new_actions_describe_enums_and_reject_missing_codes(self):
        self.assertEqual(self.action()["conclusion_options"]["engineering/tech-review.md"],
                         {"pass": "通过", "fail": "需修改"})
        ok, errors, state = self.advance("tech-review", conclusions={})
        self.assertFalse(ok)
        self.assertIn("conclusions", str(errors))
        self.assertNotIn("tech-review", state["attempts"])
        self.assertTrue(self.advance("tech-review")[0])

    def test_bad_json_and_unknown_enum_do_not_spend_gate_or_loop_budget(self):
        self.assertTrue(self.advance("tech-review")[0])
        self.write(self.action()["receipt"], "{")
        self.assertFalse(self.flow.complete(RID, "design-challenge")[0])
        for value in ({REPORT: "通过"}, {REPORT: []}, {REPORT: "pass", "extra": "fail"}, None):
            ok, errors, state = self.advance("design-challenge", conclusions=value)
            self.assertFalse(ok, errors)
            self.assertEqual(state["status"], "running")
            self.assertNotIn("design-challenge", state["attempts"])
            self.assertNotIn("design-challenge", state["loops"])
        self.assertEqual(self.flow.metrics(RID)["format_errors"], 5)
        ok, errors, state = self.advance("design-challenge", "fail",
            files={REPORT: "DC-01 写入顺序会破坏一致性，请调整。"}, conclusions={REPORT: "fail"},
            blocking_issues=[CHALLENGE])
        self.assertTrue(ok, errors)
        self.assertEqual(state["stage"], "tech-design")
        self.assertEqual(state["loops"]["tech-design"], 1)

    def test_ordinary_prose_needs_no_fixed_phrase(self):
        self.assertTrue(self.advance("tech-review", files={"engineering/tech-review.md": "方案与约束相符。"})[0])
        ok, errors, state = self.advance("design-challenge", files={REPORT: "满足约束，灰度后复查。"},
                                         conclusions={REPORT: "conditional"})
        self.assertTrue(ok, errors)
        self.assertEqual(state["history"][-1]["conclusions"], {REPORT: "conditional"})

    def test_conflicting_mirror_cannot_pass(self):
        ok, errors, _ = self.advance("tech-review", files={"engineering/tech-review.md": "评审结论：需修改"})
        self.assertFalse(ok)
        self.assertIn("结论", str(errors))

    def test_explicit_fail_code_overrides_positive_verdict(self):
        ok, errors, state = self.advance("tech-review", files={"engineering/tech-review.md": "缺少边界说明"},
                                         conclusions={"engineering/tech-review.md": "fail"})
        self.assertFalse(ok)
        self.assertIn("推出 fail", str(errors))
        self.assertEqual(state["attempts"]["tech-review"], 1)

    def test_bad_field_types_do_not_trigger_the_retry_limit(self):
        for owner in (None, "", ["volvra-dev-owner"]):
            ok, errors, state = self.advance("tech-review", owner=owner)
            self.assertFalse(ok, errors)
            self.assertEqual(state["history"][-1]["result"], "format-error")
            self.assertEqual(state["status"], "running")
        self.assertTrue(self.advance("tech-review")[0])

    def test_wrong_owner_is_a_gate_failure(self):
        ok, errors, state = self.advance("tech-review", owner="volvra-qa-owner")
        self.assertFalse(ok)
        self.assertEqual(state["history"][-1]["result"], "gate-fail")

    def test_json_duplicate_keys_rejected(self):
        self.write(self.action()["receipt"], '{"verdict":"fail","verdict":"pass"}')
        ok, errors, state = self.flow.complete(RID, "tech-review")
        self.assertFalse(ok)
        self.assertIn("重复", str(errors))
        self.assertNotIn("tech-review", state["attempts"])


class ConclusionTest(unittest.TestCase):
    def setUp(self):
        import receipt_protocol
        self.protocol = receipt_protocol
        self.rules = flow.load_json(flow.DEFAULT_CONFIG)["stages"]

    def test_all_configured_reports_have_closed_enums(self):
        options = [self.protocol.options(cfg) for cfg in self.rules.values()]
        self.assertEqual(sum(map(len, options)), 9)
        for reports in options:
            for choices in reports.values():
                self.assertIn("pass", choices)
                self.assertIn("fail", choices)

    def test_unverified_cannot_be_approved(self):
        for code, blocked in (("pass", True), ("conditional", False), ("fail", False)):
            self.assertEqual(bool(self.protocol.check_results({RELEASE: code}, "fail" if code == "fail" else "pass",
                False, {"passed", "unverified"})), blocked)
        self.assertTrue(self.protocol.check_results({RELEASE: "conditional"}, "pass", False, {"unverified"}))

    def test_one_rejection_outweighs_another_approval(self):
        self.assertTrue(self.protocol.check_results({"a": "pass", "b": "fail"}, "pass", False, set()))
        self.assertFalse(self.protocol.check_results({"a": "pass", "b": "fail"}, "fail", False, set()))

    def test_negative_suffix_never_approves_release(self):
        rule = self.rules["release-gate"]["conclusions"][0]
        line = "准出建议：建议放行的条件尚未满足，暂不放行"
        self.assertIsNotNone(self.protocol.mirror_error(line, rule, "pass"))
        self.assertNotEqual(flow.evaluate_conclusion(flow.DEFAULT_CONFIG, rule, line)[0], "pass")
        self.assertIsNone(self.protocol.mirror_error("本轮抽验满足放量要求。", rule, "pass"))
