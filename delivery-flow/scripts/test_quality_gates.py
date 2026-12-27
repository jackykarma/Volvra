"""用例评审和逐单复验，使用临时项目及伪构建。"""
import json
import re

from test_flow import C1, C2, DEFECT, FIX, HAPPY, ISSUE, K1, RETEST, RID, FlowCase, flow


class ReviewTest(FlowCase):
    def setUp(self):
        super().setUp()
        self.start()
        self.advance("tech-design", tech_grade="light")

    def test_clause_ids_alone_are_not_an_executable_plan(self):
        files = dict(HAPPY["test-planning"])
        files["quality/test-cases.md"] = "### TC-01 清理\n- 追溯：4.1.1、4.1.2\n- 取证：data\n"
        ok, errors, state = self.advance("test-planning", files=files)
        self.assertFalse(ok)
        self.assertIn("TC-01", str(errors))
        self.assertNotIn("plan", state["evidence"])

    def test_case_fields_and_faults_are_checked_individually(self):
        name = "quality/test-cases.md"
        text = HAPPY["test-planning"][name]
        for old, new in (("步骤：", "其他："), ("30 天的文件及记录消失", "功能正常"),
                         ("提前一天清理", "按拍摄时间删除"), ("| TC-01 |", "| TC-02 |"),
                         ("预期结果（不应发生）", "备注")):
            with self.subTest(old=old), self.assertRaises(ValueError):
                self.write(name, text.replace(old, new))
                flow.qa_evidence.plan(self.req, self.state(), {"4.1.1", "4.1.2"})

    def test_independent_review_returns_feedback_and_invalidates_old_plan(self):
        self.assertTrue(self.advance("test-planning")[0])
        action = self.action()
        self.assertEqual(action["stage"], "test-case-review")
        self.assertTrue(action["isolation"])
        self.assertEqual(action["execution"], "subagent")
        self.assertNotIn("quality/test-cases.md", action["inputs"])
        self.assertIn("quality/test-cases.md", action["review_inputs"])
        self.assertFalse(self.advance("test-case-review", isolation="degraded")[0])
        name = "quality/test-cases-review.md"
        rejected = {name: HAPPY["test-case-review"][name].replace("评审结论：通过", "评审结论：需修改")}
        rejected[name] += "\nCR-01 缺少跨日场景"
        issue = {"id": "CR-01", "severity": "P0", "open": True}
        ok, errors, state = self.advance("test-case-review", "fail", files=rejected, blocking_issues=[issue])
        self.assertTrue(ok, errors)
        self.assertNotIn("plan", state["evidence"])
        self.assertNotIn("test-planning", state["completed"])
        self.assertIn(name, self.action()["inputs"])
        files = dict(HAPPY["test-planning"])
        files["quality/test-cases.md"] += "\n补充边界\n"
        self.assertFalse(self.advance("test-planning", files=files)[0])
        self.assertTrue(self.advance("test-planning", files=files, repairs={"CR-01": "TC-01 增加跨日边界"})[0])
        self.assertEqual(self.action()["review"]["mode"], "verify")
        stale = {name: HAPPY["test-case-review"][name].replace("{plan}", action["plan_sha256"])}
        self.assertFalse(self.advance("test-case-review", files=stale)[0])
        verified = {name: HAPPY["test-case-review"][name] + "\nCR-01 跨日场景已覆盖"}
        self.assertFalse(self.advance("test-case-review", files=verified)[0])
        self.assertTrue(self.advance("test-case-review", files=verified, resolved={"CR-01": "核对 TC-01 跨日断言"})[0])
        self.assertEqual(self.action()["stage"], "implementation")
        self.assertNotIn(name, self.action()["inputs"])
        self.assertNotIn("quality/test-cases.md", self.action()["inputs"])

    def test_review_verdict_requires_specific_evidence_and_fresh_references(self):
        self.advance("test-planning")
        name = "quality/test-cases-review.md"
        text = HAPPY["test-case-review"][name]
        for content in (text.replace("TC-01", "TC-88"), text.replace("独立风险", "备注"),
                        text + "- 评审结论：需修改\n"):
            self.assertFalse(self.advance("test-case-review", files={name: content})[0])

    def test_earlier_workflows_keep_original_plan_and_order(self):
        state = self.state()
        state.pop("quality", None)
        state["flags"].pop("case_review", None)
        state["flags"].pop("quality_review", None)
        self.flow.save_state(RID, state)
        files = dict(HAPPY["test-planning"])
        files["quality/test-cases.md"] = "### TC-01 清理\n- 追溯：4.1.1、4.1.2\n- 取证：data\n"
        self.assertTrue(self.advance("test-planning", files=files)[0])
        self.assertEqual(self.action()["stage"], "implementation")


class DefectTest(FlowCase):
    def setUp(self):
        super().setUp()
        self.start_legacy()
        self.advance("tech-design", tech_grade="light")
        for stage in ("test-planning", "test-case-review", "implementation"):
            ok, errors, _ = self.advance(stage)
            self.assertTrue(ok, errors)
        self.record(C1, failed=True)

    def record(self, build, failed=False):
        self.flow.record_evidence(RID, "TC-01", build=build, environment="设备 A", summary="回读照片",
                                  status="passed", **self.sample_evidence(failed))

    def discover(self, report=DEFECT, issues=None, **extra):
        files = dict(HAPPY["verification"])
        if report:
            files["quality/defects.md"] = report
        return self.advance("verification", "fail", files=files, collect=False,
                            blocking_issues=[ISSUE] if issues is None else issues, **extra)

    def verify(self, report=RETEST, verdict="pass", build=C2, **extra):
        files = dict(HAPPY["verification"])
        if report:
            files["quality/retest.md"] = report
        return self.advance("verification", verdict, files=files, commit=build, collect=False, **extra)

    def test_failure_requires_report_and_association_with_failed_case(self):
        for report, issues in ((None, []), (DEFECT, []), (DEFECT.replace("TC-01", "无"), [ISSUE])):
            ok, errors, state = self.discover(report, issues)
            self.assertFalse(ok, errors)
            self.assertFalse(state["quality"]["defects"])

    def test_handoff_retest_and_history_survive_rejected_receipts(self):
        self.assertTrue(self.discover()[0])
        self.assertEqual(self.action()["quality"]["fix_ids"], ["BUG-01"])
        self.assertIn("quality/defects.md", self.action()["inputs"])
        self.assertFalse(self.advance("fix", commit=C2)[0])
        self.assertFalse(self.advance("fix", commit=C2, fixes=[FIX], decision_updates=[])[0])
        self.assertEqual(self.state()["quality"]["defects"]["BUG-01"]["status"], "open")
        self.assertTrue(self.advance("fix", commit=C2, fixes=[FIX])[0])
        action = self.action()
        self.assertEqual(action["quality"]["retest_ids"], ["BUG-01"])
        self.assertIn("quality/defects.md", action["inputs"])
        self.assertIn("quality/retest.md", action["artifacts"])
        self.record(C2)
        self.assertFalse(self.verify(None)[0])
        self.assertFalse(self.verify(RETEST.replace("通过，切换", "失败，切换"))[0])
        ok, errors, state = self.verify()
        self.assertTrue(ok, errors)
        bug = state["quality"]["defects"]["BUG-01"]
        self.assertEqual([e["status"] for e in bug["history"]], ["open", "pending-retest", "closed"])
        self.assertEqual(bug["history"][1]["build"], C2)
        self.assertIn("run-001", str(bug["history"][0]["runs"]))
        self.assertIn("BUG-01", self.flow.report(RID))
        self.assertTrue(self.flow.document_history(RID, "quality/retest.md"))
        quality = self.flow.metrics(RID)["quality"]
        self.assertEqual(quality["plan"], {"cases": 1, "clauses": 2, "rules": 1, "faults": 2})
        self.assertEqual(quality["verified"]["passed"], 1)
        self.assertEqual(quality["defects"], {"closed": 1})

    def test_two_bugs_one_reopens_and_only_that_one_is_dispatched(self):
        both = DEFECT + DEFECT.replace("BUG-01", "BUG-02")
        self.assertTrue(self.discover(both, [ISSUE, dict(ISSUE, id="BUG-02")])[0])
        self.assertFalse(self.advance("fix", commit=C2, fixes=[FIX])[0])
        fix2 = dict(FIX, id="BUG-02")
        self.assertTrue(self.advance("fix", commit=C2, fixes=[FIX, fix2])[0])
        self.record(C2)
        self.assertFalse(self.verify()[0])
        partial = RETEST.replace("BUG-01", "BUG-02").replace("关单", "部分修复，重开").replace("通过，切换", "失败，切换")
        self.assertFalse(self.verify(RETEST + partial)[0])
        ok, errors, _ = self.verify(RETEST + partial, "fail")
        self.assertTrue(ok, errors)
        self.assertEqual(self.action()["quality"]["fix_ids"], ["BUG-02"])
        self.git.commits.add(K1)
        self.assertTrue(self.advance("fix", commit=K1, fixes=[fix2])[0])
        self.record(K1)
        self.assertTrue(self.verify(RETEST.replace("BUG-01", "BUG-02").replace(C1[:7], C2[:7]), build=K1)[0])

    def test_cannot_close_against_unverified_case(self):
        self.assertTrue(self.discover()[0])
        self.assertTrue(self.advance("fix", commit=C2, fixes=[FIX])[0])
        self.flow.record_evidence(RID, "TC-01", build=C2, environment="设备 A", summary="无设备", status="unverified")
        ok, errors, _ = self.verify()
        self.assertFalse(ok)
        self.assertIn("TC-01", str(errors))

    def test_original_description_and_fix_evidence_cannot_be_replaced(self):
        self.assertTrue(self.discover()[0])
        self.write("quality/defects.md", "无缺陷")
        with self.assertRaisesRegex(flow.FlowError, "defects.md"):
            self.action()
        self.write("quality/defects.md", DEFECT.replace("{c7}", C1[:7]))
        self.assertFalse(self.advance("fix", commit=C2, fixes=[dict(FIX, before="")])[0])
        self.assertTrue(self.advance("fix", commit=C2, fixes=[FIX])[0])
        self.record(C2)
        self.assertFalse(self.verify(RETEST.replace(C1[:7], C2[:7]))[0])
        self.assertFalse(self.verify(RETEST.replace(FIX["regression"], "无"))[0])
        self.write("quality/defects.md", DEFECT.replace("{c7}", C1[:7]).replace("提前清理", "无须清理"))
        self.assertFalse(self.verify()[0])
        self.assertEqual(self.state()["quality"]["defects"]["BUG-01"]["status"], "pending-retest")

    def test_revision_requires_fresh_fix_and_retest(self):
        self.assertTrue(self.discover()[0])
        self.assertTrue(self.advance("fix", commit=C2, fixes=[FIX])[0])
        self.flow.revise(RID, "tech", "更换技术方案")
        self.advance("tech-design", tech_grade="light")
        self.advance("test-planning")
        self.advance("test-case-review")
        self.git.commits.add(K1)
        self.assertEqual(self.action()["quality"]["fix_ids"], ["BUG-01"])
        self.assertFalse(self.advance("implementation", commit=K1)[0])
        self.assertTrue(self.advance("implementation", commit=K1, fixes=[FIX])[0])
        self.record(K1)
        self.assertFalse(self.verify(None, build=K1)[0])
        self.assertTrue(self.verify(build=K1)[0])

    def test_revision_with_renumbered_case_requires_explicit_mapping(self):
        self.assertTrue(self.discover()[0])
        self.flow.revise(RID, "tech", "调整回归集")
        self.advance("tech-design", tech_grade="light")
        plan = {k: v.replace("TC-01", "TC-02") for k, v in HAPPY["test-planning"].items()}
        self.assertTrue(self.advance("test-planning", files=plan)[0])
        review = {k: v.replace("TC-01", "TC-02") for k, v in HAPPY["test-case-review"].items()}
        self.assertTrue(self.advance("test-case-review", files=review)[0])
        self.assertTrue(self.advance("implementation", commit=C2, fixes=[FIX])[0])
        self.flow.record_evidence(RID, "TC-02", build=C2, environment="设备 A", summary="重跑", status="passed",
                                  **self.sample_evidence())
        changed = RETEST.replace("TC-01", "TC-02")
        self.assertFalse(self.verify(changed)[0])
        self.assertTrue(self.verify(changed + "- 用例变更依据：TC-01 由 TC-02 覆盖相同反例\n")[0])

    def test_failed_case_cannot_be_waived_or_downgraded(self):
        self.assertFalse(self.discover(issues=[dict(ISSUE, blocks_release=False)])[0])
        suggestion = dict(ISSUE, severity="建议", blocks_release=False)
        self.assertFalse(self.discover(DEFECT.replace("P0", "建议"), [suggestion])[0])
        self.assertFalse(self.discover(DEFECT, [ISSUE, ISSUE])[0])

    def test_loop_limit_preserves_repair_task_on_resume(self):
        self.flow.stages["verification"]["max_loops"] = 0
        self.assertTrue(self.discover()[0])
        self.assertEqual(self.action()["action"], "paused")
        self.flow.resume(RID, "继续修复")
        self.assertEqual(self.action()["stage"], "fix")
        self.assertEqual(self.action()["quality"]["fix_ids"], ["BUG-01"])

    def test_retest_can_close_one_and_add_a_new_independent_finding(self):
        self.assertTrue(self.discover()[0])
        self.assertTrue(self.advance("fix", commit=C2, fixes=[FIX])[0])
        self.record(C2)
        files = {**HAPPY["verification"], "quality/retest.md": RETEST,
                 "quality/defects.md": DEFECT.replace("{c7}", C1[:7]) + DEFECT.replace("BUG-01", "BUG-02")}
        ok, errors, state = self.advance("verification", "fail", commit=C2, collect=False, files=files,
                                         blocking_issues=[dict(ISSUE, id="BUG-02")])
        self.assertTrue(ok, errors)
        self.assertEqual(state["quality"]["defects"]["BUG-01"]["status"], "closed")
        self.assertEqual(self.action()["quality"]["fix_ids"], ["BUG-02"])

    def test_published_defect_and_retest_examples_work_together(self):
        source = (flow.SCRIPT_DIR.parents[1] / "docs/design/quality-gates.md").read_text(encoding="utf-8")
        _, _, report, retest = re.findall(r"```markdown\n(.*?)```", source, re.S)
        issues, fixes = [json.loads(text) for text in re.findall(r"```json\n(.*?)```", source, re.S)]
        self.assertTrue(self.discover(report, issues["blocking_issues"])[0])
        self.assertTrue(self.advance("fix", commit=C2, **fixes)[0])
        self.record(C2)
        ok, errors, _ = self.verify(retest)
        self.assertTrue(ok, errors)


class WaiverTest(FlowCase):
    def test_p1_needs_recorded_decision_and_conditional_release(self):
        self.start_legacy()
        self.advance("tech-design", tech_grade="light")
        for stage in ("test-planning", "test-case-review", "implementation"):
            self.assertTrue(self.advance(stage)[0])
        issue = dict(ISSUE, severity="P1", blocks_release=False,
                     waiver=dict(impact="需手动更新", reason="可绕行", accepted_by="负责人", deadline="下一版本"))
        files = {**HAPPY["verification"], "quality/defects.md": DEFECT.replace("P0", "P1").replace("TC-01", "无")}
        self.assertFalse(self.advance("verification", files=files, blocking_issues=[issue])[0])
        self.flow.pause(RID, "等待负责人评估")
        self.flow.resume(RID, "同意延期 BUG-01")
        self.assertTrue(self.advance("verification", files=files, blocking_issues=[issue])[0])
        self.assertTrue(self.advance("product-acceptance")[0])
        self.assertTrue(self.advance("quality-review")[0])
        self.assertEqual(self.action()["quality"]["defects"]["BUG-01"]["status"], "deferred")
        self.assertFalse(self.advance("release-gate")[0])
        files = {"quality/volvra-release-gate.md": "准出建议：建议有条件放行 BUG-01 绑定 {c7}\n{results}"}
        self.assertTrue(self.advance("release-gate", files=files)[0])
