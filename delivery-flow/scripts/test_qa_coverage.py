"""产品验收条款与质量计划、当前构建证据的对应关系。"""
import json

import change_scope
import defect_tracking
import qa_evidence as qa
from test_change_scope import Diff
from test_flow import C1, C2, HAPPY, RID, FlowCase


STARTUP = dict(metric="startup", unit="ms", op="<=", target=500, environment="host", samples=3)


class CoverageTest(FlowCase):
    def setUp(self):
        super().setUp()
        self.s = dict(requirement_id=RID, revision=1, build_commit=C1, stage="verification", status="running",
                      flags={"has_ui": False}, delivery_version=6, evidence={"runs": {}},
                      entry_criteria={"4.1.1": {"blocking": True}, "4.1.2": {"blocking": False}})

    def plan(self, *rows):
        text = ""
        for n, (ref, spec) in enumerate(rows, 1):
            text += f"### TC-{n} 测试 {n}\n- 追溯：{ref}\n- 取证：data\n"
            if spec:
                text += f"- 性能：{json.dumps(spec)}\n"
        self.write(qa.PLAN, text)
        self.s["evidence"]["plan"] = qa.plan(self.req, self.s, ["4.1.1", "4.1.2"])

    def record(self, case, status):
        files = {} if status == "unverified" else self.sample_evidence(failed=status == "failed")
        qa.collect(self.req, self.s, case, build=C1, environment="隔离环境", summary="核对回读",
                   status=status, **files)

    def check(self):
        qa.check_required_criteria(self.s, qa.manifest(self.req, self.s))

    def test_each_performance_clause_requires_matching_case_and_all_six_fields(self):
        self.s["routing"] = {"performance": {"readiness": "blocked"}}
        self.s["entry_criteria"]["4.1.1"]["performance"] = STARTUP
        for change in ({"metric": "render"}, {"unit": "s"}, {"op": ">="}, {"target": 900},
                       {"environment": "emulator"}, {"samples": 1}):
            with self.subTest(change=change), self.assertRaisesRegex(ValueError, "4.1.1.*性能"):
                self.plan(("4.1.1", dict(STARTUP, **change)), ("4.1.2", STARTUP))
        with self.assertRaisesRegex(ValueError, "4.1.1.*性能"):
            self.plan(("4.1.1、4.1.2", None))
        self.s["entry_criteria"]["4.1.2"] = dict(blocking=True, performance=dict(STARTUP, target=300))
        with self.assertRaisesRegex(ValueError, "4.1.2.*性能"):
            self.plan(("4.1.1、4.1.2", STARTUP))
        self.plan(("4.1.1、4.1.2", None), ("4.1.1", STARTUP), ("4.1.2", dict(STARTUP, target=300)))

    def test_legacy_performance_plan_does_not_require_entry_criteria(self):
        del self.s["entry_criteria"]
        self.s["routing"] = {"performance": {"readiness": "unknown"}}
        self.plan(("4.1.1、4.1.2", None))
        self.check()

    def test_all_cases_of_required_clause_must_pass_including_retries(self):
        self.plan(("4.1.1、4.1.2", None), ("4.1.1", None))
        self.record("TC-1", "passed")
        for status in (None, "unverified", "failed", "passed"):
            if status:
                self.record("TC-2", status)
            with self.subTest(status=status), self.assertRaisesRegex(ValueError, "4.1.1.*TC-2"):
                self.check()

    def test_only_current_passes_count(self):
        self.plan(("4.1.1", None), ("4.1.2", None))
        self.record("TC-1", "passed")
        self.record("TC-2", "unverified")
        self.check()
        for change in ({"build": C2}, {"revision": 0}, {"status": "failed"}, {"superseded": True}):
            data = qa.manifest(self.req, self.s)
            data["runs"][0].update(change)
            with self.subTest(change=change), self.assertRaisesRegex(ValueError, "4.1.1.*TC-1"):
                qa.check_required_criteria(self.s, data)
        data = qa.manifest(self.req, self.s)
        data["cases"].pop(0)
        with self.assertRaisesRegex(ValueError, "4.1.1"):
            qa.check_required_criteria(self.s, data)

    def test_replanning_can_retain_reviewed_evidence_only_on_same_build(self):
        self.plan(("4.1.1", None), ("4.1.2", None))
        change_scope.plan(self.s, {"impact_map": {"smoke": ["TC-2"], "modules": {
            "main": {"paths": ["main/"], "cases": ["TC-1"]},
            "other": {"paths": ["other/"], "cases": ["TC-2"]}}}})
        self.record("TC-1", "passed")
        self.record("TC-2", "failed")
        change_scope.remember(self.s, qa.manifest(self.req, self.s))
        self.assertNotIn("TC-1", change_scope.reuse_cases(self.s, Diff("other/fix.py"), C2)["cases"])
        self.s.update(completed=[], quality={"defects": {}, "exceptions": {"TC-2": {"kind": "environment"}}})
        defect_tracking.after_failure(self.s)
        notes = {"TC-2": "已更换测试数据"}
        defect_tracking.check_replan(self.s, dict(verdict="pass", case_corrections=notes))
        review = dict(verdict="pass", isolation="isolated", case_checks=notes,
                      case_retest={"affected": ["TC-2"], "basis": "只有 TC-2 使用该样本"})
        defect_tracking.check_replan(self.s, review, review=True)
        self.assertTrue(defect_tracking.approve_replan(self.s))
        data = qa.manifest(self.req, self.s)
        self.assertEqual(C1, data["cases"][0]["inherited_from"])
        qa.check_required_criteria(self.s, data)
        data["cases"][0]["inherited_from"] = C2
        with self.assertRaisesRegex(ValueError, "4.1.1.*TC-1"):
            qa.check_required_criteria(self.s, data)

    def prepare_release(self, pending_clause):
        self.start_legacy()
        self.advance("tech-design", tech_grade="light")
        files = dict(HAPPY["test-planning"])
        files[qa.PLAN] += f"""
### TC-02 错过清理时间后恢复运行
- 追溯：{pending_clause}
- 取证：data
- 优先级：P1
- 前置条件与数据构造：设备关机期间照片到期
- 步骤：重启后运行清理任务并查询文件和媒体索引
- 预期结果（应发生）：清除到期文件和记录
- 预期结果（不应发生）：不重复清理
"""
        for stage in ("test-planning", "test-case-review", "implementation"):
            ok, errors, _ = self.advance(stage, files=files if stage == "test-planning" else None)
            self.assertTrue(ok, errors)
        self.flow.record_evidence(RID, "TC-02", build=C1, environment="本机",
                                  summary="缺少可重启的隔离设备", status="unverified")
        for stage in ("verification", "product-acceptance", "quality-review"):
            ok, errors, state = self.advance(stage)
            self.assertTrue(ok, errors)
        # 只模拟新入口交给准出阶段的条款，保留一条已通过和一条未验证的真实记录。
        state["entry_criteria"] = self.s["entry_criteria"]
        self.flow.save_state(RID, state)
        report = {qa.RELEASE: "准出建议：建议有条件放行\n绑定 {c7}\n{results}"}
        return self.advance("release-gate", files=report)

    def test_optional_gap_still_allows_conditional_release(self):
        ok, errors, _ = self.prepare_release("4.1.2")
        self.assertTrue(ok, errors)

    def test_missing_required_evidence_blocks_conditional_release_but_accepts_no_go(self):
        ok, errors, _ = self.prepare_release("4.1.1")
        self.assertFalse(ok)
        self.assertIn("必验条款", str(errors))
        report = {qa.RELEASE: "准出建议：建议不放行\n绑定 {c7}\n{results}"}
        ok, errors, _ = self.advance("release-gate", "fail", files=report)
        self.assertTrue(ok, errors)
