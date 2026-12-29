"""用例评审和逐单复验，使用临时项目及伪构建。"""
import json
import re

import defect_tracking as defects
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

    def test_unverified_retest_cannot_reopen_or_replace_failure_baseline(self):
        self.assertTrue(self.discover()[0])
        self.assertTrue(self.advance("fix", commit=C2, fixes=[FIX])[0])
        self.flow.record_evidence(RID, "TC-01", build=C2, environment="离线", summary="无设备", status="unverified")
        report = re.sub("通过，.*", "未验证，无设备", RETEST)
        for conclusion in ("未修复，重开", "部分修复，重开", "待补测"):
            with self.subTest(conclusion=conclusion):
                submitted = report.replace("关单", conclusion)
                if conclusion == "部分修复，重开":
                    submitted = submitted.replace("变体：未验证", "变体：失败")
                ok, errors, state = self.verify(submitted, "fail", outcomes={"retest": "unverified"})
                self.assertFalse(ok, errors)
                bug = state["quality"]["defects"]["BUG-01"]
                self.assertEqual(bug["status"], "pending-retest")
                self.assertEqual(defects.last_failure(bug)["build"], C1)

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


class RetestEvidenceTest(FlowCase):
    def setUp(self):
        super().setUp()
        self.bugs = {}
        self.s = dict(quality=dict(version=2, defects=self.bugs), delivery_version=6, revision=1,
                      runs={"verification": 2}, stage="verification", build_commit=C2, history=[])
        self.receipt = dict(commit=C2, attempt=2, isolation="isolated", executor="qa",
                            artifacts=[defects.RETEST], blocking_issues=[], verdict="pass")

    def prepare_bugs(self, ids):
        self.write(defects.REPORT, "".join(DEFECT.replace("{c7}", C1[:7]).replace("BUG-01", key)
                                           .replace("TC-01", case) for key, case in ids.items()))
        defects.discover(self.req, self.s, dict(commit=C1, attempt=1, blocking_issues=[
            dict(ISSUE, id=key) for key in ids]), {tc: {} for tc in ids.values()}, list, "discovered")
        self.s["stage"] = "fix"
        defects.fixes(self.s, dict(commit=C2, attempt=1, fixes=[dict(FIX, id=key) for key in ids]), "fixed")
        self.s["stage"] = "verification"

    def verify(self, report, statuses, **kwargs):
        build = self.receipt["commit"]
        self.write(defects.RETEST, report.replace("{c7}", build[:7]))
        evidence = {"cases": [], "runs": []}
        for case, status in statuses.items():
            attempts = ["failed", "passed"] if status == "unstable" else [status]
            evidence["cases"].append(dict(id=case, status=flow.qa_evidence.verdict(attempts)))
            for index, attempt in enumerate(attempts, 1):
                evidence["runs"].append(dict(case=case, status=attempt, build=build, revision=1,
                                             files=[dict(path=f"{case}-{index}.json")]))
        defects.verify(self.req, self.s, self.receipt, evidence, "checked", **kwargs)

    def test_pending_retest_survives_until_same_build_is_verified(self):
        self.prepare_bugs({"BUG-01": "TC-01"})
        blocked = re.sub("通过，.*", "未验证，设备离线", RETEST).replace("关单", "待补测")
        with self.assertRaisesRegex(ValueError, "失败"):
            self.verify(blocked.replace("待补测", "未修复，重开"), {"TC-01": "unverified"})
        for status in ("passed", "failed", "unstable"):
            with self.subTest(status=status), self.assertRaisesRegex(ValueError, "待补测"):
                self.verify(blocked, {"TC-01": status})
        finding = dict(status="done", result="failed", binding={"build": C2}, executor="reviewer", defects=["BUG-01"])
        conflict = blocked.replace("变体：未验证，设备离线", "变体：失败，清理服务仍使用拍摄日期")
        with self.assertRaisesRegex(ValueError, "待补测"):
            self.verify(conflict, {"TC-01": "unverified"}, delivery={"tasks": {"review": finding}})
        self.verify(blocked, {"TC-01": "unverified"})
        bug = self.bugs["BUG-01"]
        self.assertEqual(bug["status"], "pending-retest")
        self.assertEqual(bug["history"][-1]["compare_build"], C1)
        self.assertEqual(bug["history"][-1]["regression"], FIX["regression"])
        self.assertEqual(bug["history"][-1]["report"]["结论"], "待补测")
        self.assertIn(defects.RETEST, defects.current_reports(self.s))
        self.assertEqual(defects.last_failure(bug)["build"], C1)
        self.verify(RETEST, {"TC-01": "passed"})
        self.assertEqual(bug["status"], "closed")

    def test_waiting_defect_is_not_dispatched_alongside_failed_one(self):
        self.prepare_bugs({"BUG-01": "TC-01", "BUG-02": "TC-02", "BUG-03": "TC-03"})
        self.receipt["verdict"] = "fail"
        waiting = re.sub("通过，.*", "未验证，设备离线", RETEST).replace("关单", "待补测")
        failed = RETEST.replace("BUG-01", "BUG-02").replace("TC-01", "TC-02").replace(
            "通过，29 天的照片保留", "失败，29 天的照片消失").replace("关单", "未修复，重开")
        passed = RETEST.replace("BUG-01", "BUG-03").replace("TC-01", "TC-03")
        self.verify(waiting + failed + passed, {"TC-01": "unverified", "TC-02": "failed", "TC-03": "passed"})
        self.assertEqual(defects.pending(self.bugs, "reopened", "open"), ["BUG-02"])
        self.assertEqual(defects.pending(self.bugs, "closed"), ["BUG-03"])
        self.s["stage"] = "fix"
        defects.fixes(self.s, dict(commit=K1, attempt=2, fixes=[dict(FIX, id="BUG-02")]), "next fix")
        defects.revise(self.s, "工程评审退回本批修复", "review")
        self.assertEqual(defects.pending(self.bugs, "reopened"), ["BUG-02"])
        defects.fixes(self.s, dict(commit=K1, attempt=3, fixes=[dict(FIX, id="BUG-02")]), "review fix")
        self.s.update(stage="verification", build_commit=K1)
        self.receipt.update(commit=K1, verdict="pass")
        closed = RETEST.replace("BUG-01", "BUG-02").replace("TC-01", "TC-02").replace(C1[:7], C2[:7])
        self.verify(RETEST + closed, {"TC-01": "passed", "TC-02": "passed"})
        self.assertEqual(defects.pending(self.bugs, "closed"), sorted(self.bugs))
        self.assertEqual(defects.last_failure(self.bugs["BUG-01"])["build"], C1)
        self.assertEqual(defects.last_failure(self.bugs["BUG-02"])["build"], C2)

    def test_new_variant_run_can_reopen_an_independent_bug(self):
        self.prepare_bugs({"BUG-01": "TC-01"})
        self.bugs["BUG-01"]["history"][0]["stage"] = "bug-reproduce"
        self.receipt["verdict"] = "fail"
        variant = RETEST.replace("TC-01", "TC-01、TC-02").replace("关单", "部分修复，重开").replace(
            "通过，切换时区后仍保留", "不稳定，切换时区后首次清理误删")
        self.verify(variant, {"TC-01": "passed", "TC-02": "unstable"})
        self.assertEqual(defects.last_failure(self.bugs["BUG-01"])["build"], C2)

    def test_reopen_without_failed_case_requires_matching_independent_evidence(self):
        for key, case, status in (("retest", "TC-01", "passed"), ("review", "无", "passed"),
                                  ("exploration", "TC-01", "unverified")):
            with self.subTest(key=key):
                self.bugs.clear()
                self.prepare_bugs({"BUG-01": case})
                self.receipt["verdict"] = "fail"
                passed = RETEST.replace("TC-01", case).replace("关单", "部分修复，重开")
                if status == "unverified":
                    passed = passed.replace("通过，29 天的照片保留", "未验证，原设备离线")
                variant = passed.replace("通过，切换时区后仍保留", "失败，切换时区时仍按拍摄日期清理")
                statuses = {"TC-01": status}
                task = dict(status="done", result="failed", binding={"build": C2}, executor="specialist",
                            defects=["BUG-01"])
                board = {"tasks": {key: task}}
                for report, tasks in ((passed, board), (re.sub("证据：.*", "证据：无", variant), board),
                                      (re.sub("证据：.*", "证据：未验证", variant), board),
                                      (variant, {"tasks": {"acceptance": task}}),
                                      (variant, {"tasks": {key: dict(task, executor="qa")}}),
                                      (variant, {"tasks": {key: dict(task, defects=["BUG-02"])}}),
                                      (variant, {"tasks": {key: dict(task, binding={"build": C1})}})):
                    with self.assertRaisesRegex(ValueError, "失败"):
                        self.verify(report, statuses, delivery=tasks)
                self.verify(variant, statuses, delivery=board)
                self.assertEqual(self.bugs["BUG-01"]["status"], "reopened")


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
