"""首版只取实际提交的独立评审结果，修复和修订不能改写首版。"""
from copy import deepcopy
import unittest

import engineering_quality
import flow_reporting
from test_engineering_quality import BLOCKER, with_issue
from test_flow import C1, C2, RID, FlowCase
from test_flow_reporting import event, report, sample


def candidate(eng, revision, commit, verdict=None):
    row = dict(revision=revision, round=len(eng["trend"]) + 1, commit=commit)
    eng["trend"].append(dict(row, values={}))
    if verdict:
        eng["reviews"].append(dict(row, verdict=verdict))


class FirstPassFlow(FlowCase):
    def test_repair_cannot_rewrite_the_actual_first_review(self):
        self.start()
        for stage, args in (("tech-design", {"tech_grade": "light"}), ("test-planning", {}),
                            ("test-case-review", {}), ("implementation", {})):
            ok, errors, _ = self.advance(stage, **args)
            self.assertTrue(ok, errors)
        data = self.flow.metrics(RID)["engineering"]
        self.assertIn("first_pass", data)
        self.assertIsNone(data["first_pass"]["first_review"])
        self.assertFalse(self.advance("engineering-review", executor="implementation-session")[0])
        ok, errors, _ = self.advance("engineering-review", "fail", findings=[BLOCKER], files=with_issue(True))
        self.assertTrue(ok, errors)
        self.git.head = C2
        self.assertTrue(self.advance("implementation", commit=C2)[0])
        ok, errors, _ = self.advance("engineering-review", commit=C2, files=with_issue(False),
                                     resolved={"ENG-01": "两种交错均已复验"})
        self.assertTrue(ok, errors)
        stats = self.flow.metrics(RID)["engineering"]["first_pass"]
        self.assertEqual(stats["first_review"], "fail")
        row = stats["by_revision"]["0"]
        self.assertEqual(row["first_commit"], C1)
        self.assertEqual((row["first_blockers"], row["later_blockers"]), (1, 0))
        self.assertEqual((row["reviews"], row["review_returns"]), (2, 1))
        self.assertIsNone(row["qa_new"])
        self.assertIn("首评退回", self.flow.report(RID))


class FirstPassMetrics(unittest.TestCase):
    def test_no_outcome_and_old_workflows(self):
        self.assertNotIn("engineering", flow_reporting.metrics(sample(), []))
        state = sample(engineering=engineering_quality.initial())
        data = flow_reporting.metrics(state, [])["engineering"]
        self.assertIn("first_pass", data)
        stats = data["first_pass"]
        self.assertEqual(stats["by_revision"], {})
        self.assertIsNone(stats["first_review"])
        candidate(state["engineering"], 0, C1)
        self.assertIn("首评未知", report(state))
        row = flow_reporting.metrics(state, [])["engineering"]["first_pass"]["by_revision"]["0"]
        for key in ("first_blockers", "later_blockers", "build_returns", "qa_new", "qa_reopens"):
            self.assertIsNone(row[key])

    def test_review_rounds_revisions_and_debt_do_not_mix(self):
        eng = engineering_quality.initial()
        candidate(eng, 1, C1, "fail")
        candidate(eng, 1, C2, "fail")
        candidate(eng, 2, "a" * 40, "pass")
        eng["issues"] = {"ENG-1": dict(commit=C1, round=1, level="blocker", resolution={"commit": C2}),
                         "ENG-2": dict(commit=C2, round=2, level="blocker"),
                         "ENG-3": dict(commit=C2, round=2, level="debt")}
        state = sample(event(1, "build-check", "format-error", commit=C1),
                       event(2, "build-check", "fail", commit="a" * 40), engineering=eng, revision=2)
        old = deepcopy(state)
        stats = flow_reporting.metrics(state, [])["engineering"]["first_pass"]
        self.assertEqual((stats["first_revision"], stats["first_review"]), (1, "fail"))
        first, revised = stats["by_revision"].values()
        self.assertEqual((first["first_blockers"], first["later_blockers"], first["review_returns"]), (1, 1, 2))
        self.assertIsNone(first["build_returns"])
        self.assertEqual((revised["first_review"], revised["build_returns"]), ("pass", 1))
        self.assertEqual(old, state)

    def test_unreviewed_first_revision_cannot_inherit_success(self):
        eng = engineering_quality.initial()
        candidate(eng, 0, C1)
        candidate(eng, 1, C2, "pass")
        stats = flow_reporting.metrics(sample(engineering=eng, revision=1), [])["engineering"]["first_pass"]
        self.assertIsNone(stats["first_review"])
        self.assertEqual(stats["by_revision"]["1"]["first_review"], "pass")

    def test_pending_repair_does_not_reset_or_inflate_completed_checks(self):
        eng = engineering_quality.initial()
        candidate(eng, 0, C1, "fail")
        candidate(eng, 0, C2, "fail")
        candidate(eng, 0, "e" * 40)
        eng["issues"] = {"ENG-1": dict(commit=C1, round=1, level="blocker"),
                         "ENG-2": dict(commit=C2, round=2, level="blocker")}
        row = flow_reporting.metrics(sample(engineering=eng), [])["engineering"]["first_pass"]["by_revision"]["0"]
        self.assertEqual((row["reviews"], row["later_blockers"], row["review_returns"]), (2, 1, 2))

    def test_missing_round_or_revision_cannot_promote_a_later_candidate(self):
        eng = engineering_quality.initial()
        candidate(eng, 0, C1, "fail")
        candidate(eng, 1, C2, "pass")
        del eng["reviews"][0]["round"]
        state = sample(engineering=eng, revision=1)
        self.assertIsNone(flow_reporting.metrics(state, [])["engineering"]["first_pass"]["first_review"])
        del eng["trend"][0]["revision"]
        self.assertIsNone(flow_reporting.metrics(state, [])["engineering"]["first_pass"]["first_review"])

    def test_no_defects_is_distinct_from_unverified(self):
        eng = engineering_quality.initial()
        candidate(eng, 0, C1, "pass")
        state = sample(event(1, "build-check", "pass", commit=C1),
                       event(2, "verification", "gate-fail", commit=C1),
                       engineering=eng, evidence={}, quality={"defects": {}})
        row = flow_reporting.metrics(state, [])["engineering"]["first_pass"]["by_revision"]["0"]
        self.assertEqual(row["build_returns"], 0)
        self.assertIsNone(row["qa_new"])
        state["history"].append(event(3, "verification", "pass", commit=C1))
        row = flow_reporting.metrics(state, [])["engineering"]["first_pass"]["by_revision"]["0"]
        self.assertEqual((row["qa_new"], row["qa_retests"], row["qa_reopens"]), (0, 0, 0))

    def test_qa_excludes_original_bug_advice_and_administrative_reopens(self):
        eng = engineering_quality.initial()
        candidate(eng, 0, C1, "pass")
        candidate(eng, 1, C2, "pass")

        def change(stage, status, revision=0):
            return {"stage": stage, "status": status, "revision": revision, "build": C2 if revision else C1}

        bugs = {"BUG-1": {"status": "closed", "history": [
                    change("bug-reproduce", "open"), change("fix", "pending-retest"),
                    change("revise", "reopened"), change("fix", "pending-retest"),
                    change("verification", "reopened"), change("fix", "pending-retest", 1),
                    change("verification", "closed", 1)]},
                "BUG-2": {"status": "open", "history": [change("verification", "open")]},
                "BUG-3": {"status": "suggestion", "history": [change("verification", "suggestion")]},
                "BUG-4": {"status": "deferred", "history": [change("verification", "deferred", 1)]}}
        state = sample(event(1, "verification", "fail", commit=C1), event(2, "verification", "pass", commit=C2),
                       quality={"defects": bugs}, engineering=eng, evidence={}, revision=1)
        rows = flow_reporting.metrics(state, [])["engineering"]["first_pass"]["by_revision"]
        self.assertEqual([(r["qa_new"], r["qa_reopens"], r["qa_retests"]) for r in rows.values()],
                         [(1, 1, 1), (1, 0, 1)])
        del bugs["BUG-1"]["history"]
        rows = flow_reporting.metrics(state, [])["engineering"]["first_pass"]["by_revision"]
        self.assertIsNone(rows["0"]["qa_new"])

    def test_aggregate_counts_each_requirement_once_and_excludes_unknowns(self):
        import first_pass_metrics

        reports = []
        for index, outcome in enumerate(("fail", "pass", None)):
            eng = engineering_quality.initial()
            candidate(eng, 0, C1, outcome)
            candidate(eng, 1, C2, "pass")
            reports.append(flow_reporting.metrics(sample(engineering=eng, requirement_id=f"req-{index}"), []))
        reports.append(flow_reporting.metrics(sample(), []))
        self.assertEqual(first_pass_metrics.aggregate(reports),
                         {"numerator": 1, "denominator": 2, "unknown": 2, "rate_percent": 50.0})
        self.assertIsNone(first_pass_metrics.aggregate(reports[-1:])["rate_percent"])
        with self.assertRaises(ValueError):
            first_pass_metrics.aggregate(reports + reports)
