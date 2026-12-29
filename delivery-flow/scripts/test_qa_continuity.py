"""同构建补测只重做失效项。缺少实测不能变成通过，也不应捏造缺陷。"""
import re
import unittest
from copy import deepcopy

import qa_evidence as qa
import quality_tasks
import test_engineering_quality as engineering
import test_page_fidelity as ui
import test_retest_flow as rt
from test_flow import C1, DEFECT, ENGINEERING_PLAN, FIX, HAPPY, ISSUE, RETEST, RID


class ContinuityTest(unittest.TestCase):
    def project(self, cls):
        t = cls()
        self.addCleanup(t.doCleanups)
        t.setUp()
        self.addCleanup(t.tearDown)
        return t

    def test_resume_reuses_only_intact_independent_review(self):
        t = self.project(rt.RetestFlowTest)
        t.finish("verification")
        old = t.state()["quality"]["delivery"]["tasks"]["review"]
        t.connect()
        t.flow.resume_retests(RID)
        tasks = t.action()["quality"]["tasks"]
        self.assertEqual(tasks["review"]["review_scope"]["mode"], "reuse")
        self.assertEqual(tasks["review"]["receipt"], old["receipt"])
        self.assertEqual(tasks["review"]["digest"], old["digest"])
        self.assertNotEqual(tasks["acceptance"]["status"], "done")
        state = t.state()
        for key, value in (("revision", 7), ("impact_map", {"modules": {"new": {}}}),
                           ("technical_decisions", {"decisions": [{"id": "new"}]}),
                           ("test_policies", {"physical": "defer"}), ("ux_conditions", {"items": {"UX-1": {}}})):
            with self.subTest(key=key):
                dirty = deepcopy(state)
                dirty[key] = value
                self.assertNotEqual(quality_tasks.board(t.req, dirty)["tasks"]["review"]["status"], "done")
        for path in (old["receipt"], old["artifact"]):
            file = t.req / path
            original = file.read_bytes()
            file.write_bytes(original + b" ")
            self.assertNotEqual(quality_tasks.board(t.req, state)["tasks"]["review"]["status"], "done")
            file.write_bytes(original)
        t.flow.record_evidence(RID, "TC-01", build=state["build_commit"], environment="PC", summary="复现失败",
                               status="failed", **t.sample_evidence(failed=True))
        self.assertNotEqual(t.action()["quality"]["tasks"]["review"]["status"], "done")

    def test_same_page_requires_checks_until_all_cases_explicitly_unverified(self):
        cases = [{"id": key, "page_id": "P01"} for key in ("TC-01", "TC-02")]
        state = {"evidence": {"plan": {"cases": cases}}}
        for status in (None, "passed", "failed", "unstable"):
            statuses = {"TC-01": "unverified", "TC-02": status}
            self.assertEqual(quality_tasks.page_gaps(state, statuses), {})

    def page_gap(self):
        t = self.project(ui.FidelityTest)
        t.init_project()
        t.plan()
        head = t.commit_implementation()
        t.accept("implementation", commit=head)
        t.accept("engineering-review", commit=head)
        for kind, cmd in ENGINEERING_PLAN["commands"].items():
            t.flow.engineering_check(RID, kind, "PC", cmd)
        t.accept("build-check", commit=head)
        t.flow.record_evidence(RID, "TC-01", build=head, environment="离线", summary="图库尚未授权",
                               status="unverified", wait_for="manual")
        self.assertEqual(t.action()["quality"]["tasks"]["ui"]["fidelity"]["unverified_pages"], {"P01": ["TC-01"]})
        t.accept("verification", commit=head, collect=False, page_checks={})
        self.assertEqual(t.action()["fidelity"]["unverified_pages"], {"P01": ["TC-01"]})
        self.assertEqual(t.action()["fidelity"]["required_pages"], [])
        return t, head

    def test_pending_bug_can_report_no_go_then_close_on_the_same_fix(self):
        t = self.project(engineering.EngineeringTest)
        before = t.real_build()
        t.accept("build-check", commit=before)
        t.flow.record_evidence(RID, "TC-01", build=before, environment="PC", summary="提前清理",
                               status="failed", **t.sample_evidence(failed=True))
        files = {**HAPPY["verification"], "quality/defects.md": DEFECT,
                 qa.ACCEPTANCE: "结论：不可交出\n构建 {c7}\n{results}"}
        t.accept("verification", "fail", commit=before, collect=False, files=files, blocking_issues=[ISSUE],
                 conclusions={"quality/volvra-code-review.md": "pass", qa.ACCEPTANCE: "fail"})
        head = t.commit_sample()
        t.accept("fix", commit=head, fixes=[FIX])
        t.accept("engineering-review", commit=head)
        for kind, cmd in ENGINEERING_PLAN["commands"].items():
            t.flow.engineering_check(RID, kind, "PC", cmd)
        t.accept("build-check", commit=head)
        t.flow.record_evidence(RID, "TC-01", build=head, environment="设备离线", summary="真机未接入",
                               status="unverified", wait_for="manual")
        closed = RETEST.replace(C1[:7], before[:7])
        pending = re.sub("通过，.*", "未验证，设备离线", closed).replace("关单", "待补测")
        files = {**HAPPY["verification"], "quality/retest.md": pending}
        t.reject("verification", "复验专项", commit=head, files=files, collect=False)
        t.accept("verification", commit=head, files=files, collect=False, outcomes={"retest": "unverified"})
        self.assertEqual(t.state()["quality"]["delivery"]["pending_retests"], ["BUG-01"])
        for stage in ("product-acceptance", "quality-review"):
            t.accept(stage, commit=head)
        report = {qa.RELEASE: "retest BUG-01 待补测\n构建 {c7}\n{results}"}
        t.reject("release-gate", "不得有条件放行", commit=head, files=report, conclusions={qa.RELEASE: "conditional"})
        t.reject("release-gate", "待补测缺陷编号", verdict="fail", commit=head,
                 files={qa.RELEASE: "retest 待补测\n构建 {c7}\n{results}"})
        t.accept("release-gate", "fail", commit=head, files=report)
        t.flow.resume_retests(RID, confirmed=["TC-01"])
        self.assertEqual(t.action()["quality"]["retest_ids"], ["BUG-01"])
        t.accept("verification", commit=head, files={**files, "quality/retest.md": closed})
        self.assertEqual(t.state()["quality"]["defects"]["BUG-01"]["status"], "closed")
        for stage in ("product-acceptance", "quality-review", "release-gate"):
            t.accept(stage, commit=head)

    def test_missing_page_can_report_no_go_but_never_pass_or_invent_a_screen(self):
        t, head = self.page_gap()
        reports = dict.fromkeys(HAPPY["ux-review"], "P01 未验证，缺授权")
        codes = dict.fromkeys(reports, "unverified")
        t.reject("ux-review", "unverified", commit=head, page_checks={})
        t.reject("ux-review", "P01", commit=head, page_checks={"P01": {}}, files=reports, conclusions=codes)
        t.accept("ux-review", commit=head, page_checks={}, files=reports, conclusions=codes)
        t.accept("product-acceptance", commit=head, page_checks={},
                 files={"acceptance.md": "当前构建 {c7}，P01 未验证，待补测"})
        t.accept("quality-review", commit=head)
        self.assertIn("| 通过 | 通过 | 未验证 | 未验证 | 未验证 |", t.flow.report(RID))
        report = "ui P01 待补测\n构建 {c7}\n{results}"
        t.reject("release-gate", "未验证", commit=head, files={qa.RELEASE: report},
                 conclusions={qa.RELEASE: "conditional"})
        t.accept("release-gate", verdict="fail", commit=head, files={qa.RELEASE: report})
        self.assertEqual(t.state()["stage"], "knowledge-capture")
        t.flow.resume_retests(RID, confirmed=["TC-01"])
        t.flow.record_evidence(RID, "TC-01", build=head, environment="PC", summary="已授权图库",
                               status="passed", **t.sample_evidence())
        for stage in ("verification", "ux-review", "product-acceptance", "quality-review", "release-gate"):
            t.accept(stage, commit=head, collect=False)
        self.assertNotIn("unverified_pages", t.state()["quality"]["delivery"])
        self.assertIn("| 通过 | 通过 | 通过 | 通过 | 通过 |", t.flow.report(RID))
