"""产品验收条款与质量计划、当前构建证据的对应关系。"""
import json

import change_scope
import defect_tracking
import qa_evidence as qa
import quality_gates
import quality_tasks
import routing
from test_change_scope import Diff
from test_flow import C1, C2, HAPPY, RID, FlowCase
from test_routed_flow import facts
from test_slice_plan import behavior, integration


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

    def api_route(self):
        self.write("sources/request.md", "接口增加查询条件")
        data = dict(facts(), changes=["api", "read"],
                    basis=[dict(source="sources/request.md", finding="用户请求接口增加查询条件")])
        return routing.build(self.root, data, req=self.req, git=self.git)

    def specialist_tasks(self):
        self.s.update(quality={"defects": {}}, completed=[])
        self.s["flags"]["existing_code"] = True
        self.s["evidence"]["plan"]["specialists"] = {
            k: {"required": False, "reason": "仅验收查询接口"} for k in quality_tasks.CHOICES}
        return quality_tasks.definitions(self.s)

    def test_local_read_planning_gives_advice_without_selecting_specialists(self):
        route = self.api_route()

        def hints(state):
            action = {"stage": "test-planning", "quality": {}}
            quality_tasks.dispatch(self.req, action, state)
            return action["quality"]["specialists"]

        state = dict(self.s, routing=route)
        original = json.dumps(state, sort_keys=True)
        advice = hints(state)
        self.assertIn("局部只读", advice["formal"])
        self.assertIn("盲区", advice["exploration"])
        self.assertEqual(json.dumps(state, sort_keys=True), original)
        for other in (self.s, dict(state, engineering={"concurrency": True}),
                      dict(state, routing=dict(route, facts=dict(route["facts"], changes=["read", "write"])))):
            self.assertEqual(hints(other), quality_tasks.CHOICES)

    def test_local_read_opt_out_preserves_api_red_line_and_independent_review(self):
        route = routing.escalate(self.api_route(), red_lines=["R02", "R03"])
        guards = {"red_lines": {"R02": "TD-001", "R03": "TD-002"}}
        self.s.update(routing=route, mode="auto", design_guards={}, completed=["tech-design"],
                      quality={"defects": {}}, technical_decisions={"assessments": [{"design_guards": guards}]})
        self.s["flags"].update(existing_code=True, red_line_checks=True)
        self.s["evidence"]["plan"] = {"cases": [{"id": "TC-01", "tags": ["api"], "red_lines": ["R02", "R03"]}]}
        action = {"stage": "test-planning", "quality": {}}
        quality_tasks.dispatch(self.req, action, self.s)
        self.assertIn("局部只读", action["quality"]["specialists"]["formal"])
        self.assertNotIn("specialists", self.s["evidence"]["plan"])
        choices = {k: {"required": False, "reason": "TC-01 逐字段回读，已区分允许与禁止返回的值"}
                   for k in quality_tasks.CHOICES}
        quality_tasks.plan(self.s, {"specialists": choices})
        review = {"stage": "test-case-review", "quality": {}}
        quality_tasks.dispatch(self.req, review, self.s)
        self.assertEqual(review["quality"], {"specialists": choices})
        tasks = quality_tasks.definitions(self.s)
        for key in ("formal", "exploration"):
            self.assertEqual(tasks[key]["status"], "skipped")
        for key in ("review", "api", "regression", "R02", "R03", "acceptance"):
            self.assertIsNone(tasks[key]["skip_reason"])
            self.assertEqual(tasks[key]["isolation"], "isolated")
        guards["red_lines"]["R06"] = "TD-003"
        quality_tasks.dispatch(self.req, action, self.s)
        self.assertEqual(action["quality"]["specialists"], quality_tasks.CHOICES)

    def test_api_entry_requires_api_case_and_activates_specialist(self):
        self.s["routing"] = self.api_route()
        with self.assertRaisesRegex(ValueError, "api"):
            self.plan(("4.1.1、4.1.2", None))
        self.assertIn("api", " ".join(qa.feasibility(self.s)["actions"]))
        self.write(qa.PLAN, HAPPY["test-planning"][qa.PLAN].replace("取证：data", "取证：api device"))
        self.s["quality"] = {"defects": {}}
        self.s["evidence"]["plan"] = qa.plan(self.req, self.s, self.s["entry_criteria"])
        tasks = self.specialist_tasks()
        for key in ("api", "device"):
            self.assertIsNone(tasks[key]["skip_reason"])
            self.assertEqual(tasks[key]["scope"], ["TC-01"])

    def test_legacy_api_omission_cannot_skip_review_and_release(self):
        self.plan(("4.1.1、4.1.2", None))
        self.assertEqual(qa.reports(self.s), [])
        self.record("TC-1", "passed")
        self.check()
        self.s["routing"] = self.api_route()
        self.assertIn("quality/integration-test.md", qa.reports(self.s))
        task = self.specialist_tasks()["api"]
        self.assertIsNone(task["skip_reason"])
        self.assertEqual(task["scope"], [])
        self.assertIn("重新规划", task["acceptance"])
        task.update(status="done", result="passed", executor="api-qa")
        with self.assertRaisesRegex(ValueError, "api.*未验证"):
            quality_tasks.finish(self.s, {"executor": "qa-summary", "artifacts": [task["artifact"]]},
                                 {"tasks": {"api": task}}, qa.manifest(self.req, self.s))
        with self.assertRaisesRegex(ValueError, "api.*重新规划"):
            self.check()
        self.s["stage"] = "test-case-review"
        change_scope.validate(self.s, self.git, {"verdict": "fail"})
        with self.assertRaisesRegex(ValueError, "api.*重新规划"):
            change_scope.validate(self.s, self.git, {"verdict": "pass"})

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

    def prepare_integration(self):
        refs = ["4.1.1", "4.1.2"]
        # 条款本身可选，组合路径仍要有独立的通过依据。
        self.s["entry_criteria"]["4.1.1"]["blocking"] = False
        link = integration("I1", ["S1", "S2"], refs)
        link.update(scenario="同时放入删除 29 天和 30 天的照片并执行清理", expected="前者仍可打开，后者被清理")
        plan = dict(revision=1, slices=[behavior("S1", refs[0]), behavior("S2", refs[1])],
                    integrations=[link])
        self.s.update(engineering=dict(slice_version=1, slice_plan=plan), entry_clauses=list(refs))
        return HAPPY["test-planning"][qa.PLAN].replace("- 取证：data", "- 取证：data\n- 联测：I1")

    def test_planning_and_review_block_omissions_without_revealing_qa_to_author(self):
        example = self.prepare_integration()
        self.start()
        state = self.state()
        state["entry_clauses"] = self.s["entry_clauses"]
        state["engineering"]["slice_version"] = 1
        self.flow.save_state(RID, state)
        plan = dict(self.s["engineering"]["slice_plan"], revision=state["revision"])
        ok, errors, _ = self.advance("tech-design", tech_grade="light", slice_plan=plan)
        self.assertTrue(ok, errors)
        self.assertIn("engineering/slice-plan.json", self.action()["inputs"])
        ok, errors, _ = self.advance("test-planning")
        self.assertFalse(ok)
        self.assertIn("I1", str(errors))
        files = {**HAPPY["test-planning"], qa.PLAN: example}
        ok, errors, _ = self.advance("test-planning", files=files)
        self.assertTrue(ok, errors)
        action = self.action()
        self.assertIn("engineering/slice-plan.json", action["review_inputs"])
        self.assertNotIn("engineering/slice-plan.json", action["inputs"])
        ok, errors, _ = self.advance("test-case-review")
        self.assertFalse(ok)
        self.assertIn("I1", str(errors))
        report = HAPPY["test-case-review"][quality_gates.REVIEW].replace("对照 29 天", "I1=TC-01 对照 29 天")
        ok, errors, _ = self.advance("test-case-review", files={quality_gates.REVIEW: report})
        self.assertTrue(ok, errors)
        self.assertNotIn(qa.PLAN, self.action()["inputs"])
        self.assertNotIn(quality_gates.REVIEW, self.action()["inputs"])

    def test_integration_requires_one_case_covering_all_linked_clauses(self):
        example = self.prepare_integration()
        for marker in ("", "- 联测：I2", "- 联测：I1\n- 联测：I1", "- 联测：I1、I2", "- 联测："):
            self.write(qa.PLAN, example.replace("- 联测：I1", marker))
            with self.subTest(marker=marker), self.assertRaisesRegex(ValueError, "联测"):
                qa.plan(self.req, self.s, self.s["entry_clauses"])
        self.write(qa.PLAN, example.replace("4.1.1、4.1.2", "4.1.1") +
                   "\n### TC-02 独立验证另一条款\n- 追溯：4.1.2\n- 取证：data\n")
        with self.assertRaisesRegex(ValueError, "I1.*4.1.2"):
            qa.plan(self.req, self.s, self.s["entry_clauses"])
        self.write(qa.PLAN, example)
        del self.s["engineering"]["slice_version"]
        old = qa.plan(self.req, self.s, self.s["entry_clauses"])
        self.assertNotIn("integration", old["cases"][0])
        self.assertNotIn("联测", qa.table(dict(cases=[])))

    def test_independent_review_confirms_each_integration_case(self):
        self.write(qa.PLAN, self.prepare_integration())
        self.s["quality"] = {}
        plan = self.s["evidence"]["plan"] = qa.plan(self.req, self.s, self.s["entry_clauses"])
        template = HAPPY["test-case-review"][quality_gates.REVIEW].format(plan=plan["sha256"])
        for note in ("", "I1=TC-011", "I3=TC-01", "I1=TC-01，I2=TC-02"):
            self.write(quality_gates.REVIEW, template.replace("对照 29 天", note + " 对照 29 天"))
            with self.subTest(note=note), self.assertRaisesRegex(ValueError, "联测"):
                quality_gates.check_review(self.req, self.s, {"isolation": "isolated"})
        self.write(quality_gates.REVIEW, template.replace("对照 29 天", "I1=TC-01 对照 29 天"))
        quality_gates.check_review(self.req, self.s, {"isolation": "isolated"})

    def test_unverified_failed_and_unstable_integration_cannot_pass_release(self):
        self.write(qa.PLAN, self.prepare_integration())
        plan = self.s["evidence"]["plan"] = qa.plan(self.req, self.s, self.s["entry_clauses"])
        self.assertEqual(plan["cases"][0]["integration"], "I1")
        for status in ("unverified", "failed", "passed"):
            self.record("TC-01", status)
            with self.subTest(status=status), self.assertRaisesRegex(ValueError, "联测.*I1.*TC-01"):
                self.check()

    def test_integration_appears_in_results_and_missing_case_cannot_pass(self):
        self.write(qa.PLAN, self.prepare_integration())
        self.s["evidence"]["plan"] = qa.plan(self.req, self.s, self.s["entry_clauses"])
        self.record("TC-01", "passed")
        data = qa.manifest(self.req, self.s)
        self.check()
        self.assertIn("| 联测 |", qa.table(data))
        self.assertIn("| I1 | 通过 |", qa.table(data))
        for change in ({"build": C2}, {"revision": 0}, {"status": "failed"}, {"superseded": True},
                       {"definition": dict(data["runs"][0]["definition"], integration="I2")}):
            other = qa.manifest(self.req, self.s)
            other["runs"][0].update(change)
            with self.subTest(change=change), self.assertRaisesRegex(ValueError, "联测.*I1"):
                qa.check_required_criteria(self.s, other)
        data["cases"].clear()
        with self.assertRaisesRegex(ValueError, "联测.*I1"):
            qa.check_required_criteria(self.s, data)

    def test_optional_integration_can_keep_an_unaffected_pass_on_another_build(self):
        self.write(qa.PLAN, self.prepare_integration() +
                   "\n### TC-02 独立编辑备注\n- 追溯：4.1.3\n- 取证：data\n")
        self.s["entry_clauses"].append("4.1.3")
        self.s["engineering"]["slice_plan"]["slices"].append(behavior("S3", "4.1.3"))
        self.s["evidence"]["plan"] = qa.plan(self.req, self.s, self.s["entry_clauses"])
        change_scope.plan(self.s, {"impact_map": {"smoke": ["TC-02"], "modules": {
            "movies": {"paths": ["movies/"], "cases": ["TC-01"]},
            "notes": {"paths": ["notes/"], "cases": ["TC-02"]}}}})
        self.record("TC-01", "passed")
        self.record("TC-02", "failed")
        change_scope.remember(self.s, qa.manifest(self.req, self.s))
        self.s["reuse"] = change_scope.reuse_cases(self.s, Diff("notes/fix.py"), C2)
        self.s["build_commit"] = C2
        current = qa.manifest(self.req, self.s)
        self.assertEqual(current["cases"][0]["inherited_from"], C1)
        qa.check_required_criteria(self.s, current)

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
