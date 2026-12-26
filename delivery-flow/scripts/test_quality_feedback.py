"""按需求、上线版本和观察期记录反馈。"""
from copy import deepcopy

from test_flow import C1, RID, FlowCase, flow


class FeedbackTest(FlowCase):
    def setUp(self):
        super().setUp()
        self.start_legacy()
        self.advance("tech-design", tech_grade="light")
        for stage in ("test-planning", "test-case-review", "implementation", "verification",
                      "product-acceptance", "quality-review", "release-gate", "knowledge-capture"):
            ok, errors, _ = self.advance(stage)
            self.assertTrue(ok, errors)
        common = dict(severity="P1", skill="acceptance-testing", evidence="复核记录 15")
        issue = dict(common, kind="defect", confirmed=True, fixed=True, closed=True, reopened=False,
                     protection="test_keep_file", discovery="pre")
        self.batch = dict(build=C1, version="v3.2", released_on="2026-12-20", through="2026-12-26", records=[
            dict(issue, id="D-1", reopened=True, protection=None),
            dict(issue, id="D-2", discovery="post", classification="missed", severity="P0",
                 review="未考虑时区", action="补跨时区用例", owner="用例设计组"),
            dict(issue, id="D-3", discovery="post", classification="verified", case="TC-01"),
            dict(common, kind="defect", id="D-4", confirmed=False, discovery="pre"),
            dict(common, kind="audit", id="A-1", case="TC-01", passed=False, action="重核原件"),
            dict(common, kind="injection", id="I-1", detected=True, skill="device-testing"),
            dict(common, kind="injection", id="I-2", detected=False),
        ])

    def test_rates_use_distinct_denominators_and_no_data_is_not_zero(self):
        self.flow.feedback(RID, self.batch)
        feedback = self.flow.metrics(RID)["quality"]["feedback"]
        self.assertEqual(feedback["version"], "v3.2")
        self.assertEqual({k: (v["numerator"], v["denominator"]) for k, v in feedback["rates"].items()},
                         {"detection": (1, 2), "escape": (2, 3), "audit_failure": (1, 1),
                          "false_alarm": (1, 4), "reopen": (1, 3), "risk_miss": (1, 2),
                          "regression_protection": (2, 3)})
        self.assertIsNone(feedback["by_severity"]["P0"]["detection"]["rate"])
        self.assertEqual(feedback["by_skill"]["device-testing"]["detection"]["rate"], 1)
        self.assertIn("补跨时区用例", self.flow.report(RID))
        self.assertEqual(self.state()["status"], "awaiting-decision")

    def test_invalid_snapshots_are_atomic(self):
        for changes in (dict(build="other"), dict(through="2026-12-19"),
                        dict(records=self.batch["records"] * 2), dict(records=[])):
            with self.assertRaises(flow.FlowError):
                self.flow.feedback(RID, dict(self.batch, **changes))
        for changes in (dict(classification="verified", case="TC-99"), dict(owner=""),
                        dict(classification="deferred"), dict(skill="unknown"), dict(fixed="yes"),
                        dict(classification="gap", case="TC-01")):
            batch = deepcopy(self.batch)
            batch["records"][1].update(changes)
            with self.assertRaises(flow.FlowError):
                self.flow.feedback(RID, batch)
        self.assertNotIn("feedback", self.state()["quality"])

    def test_history_is_append_only(self):
        self.flow.feedback(RID, self.batch)
        with self.assertRaises(flow.FlowError):
            self.flow.feedback(RID, self.batch)
        newer = dict(self.batch, through="2026-12-28")
        with self.assertRaises(flow.FlowError):
            self.flow.feedback(RID, dict(newer, records=newer["records"][1:]))
        edited = deepcopy(newer)
        edited["records"][-1]["detected"] = True
        with self.assertRaises(flow.FlowError):
            self.flow.feedback(RID, edited)
        self.flow.feedback(RID, newer)
        self.assertEqual(len(self.state()["quality"]["feedback"]), 2)
        self.assertEqual(self.flow.metrics(RID)["quality"]["feedback"]["rates"]["detection"]["denominator"], 2)
