"""独立红线审查，从用例评审到真实 Git 构建、验证、复核和准出。"""
from unittest.mock import patch

from test_design_guards import SAFE, SUPPORTED
from test_flow import DEFECT, ENGINEERING_PLAN, FIX, HAPPY, ISSUE, RETEST, RID, FlowCase, flow


class RedLineTest(FlowCase):
    def accept(self, stage, verdict="pass", **extra):
        ok, errors, state = self.advance(stage, verdict, commit=self.head, **extra)
        self.assertTrue(ok, errors)
        return state

    def reject(self, stage, word, **extra):
        ok, errors, state = self.advance(stage, commit=self.head, **extra)
        self.assertFalse(ok)
        self.assertIn(word, str(errors))
        self.assertEqual(state["stage"], stage)

    def plan(self, *rules):
        self.head = self.init_project()
        self.start()
        self.rules = rules
        design = dict(SAFE, red_lines={key: "TD-001" for key in rules})
        self.accept("tech-design", tech_grade="full", design_guards=design)
        self.accept("tech-review")
        self.accept("design-challenge")
        files = dict(HAPPY["test-planning"])
        if rules:
            files["quality/test-cases.md"] += "\n- 红线：" + "、".join(rules) + "\n- 验证决策：TD-001\n"
        self.accept("test-planning", files=files)

    def build(self, stage="implementation", **kwargs):
        if stage == "implementation":
            self.head = self.commit_implementation()
            if self.rules:
                self.review_retention(self.head)
        self.accept(stage, **kwargs)
        self.accept("engineering-review")
        for kind, cmd in ENGINEERING_PLAN["commands"].items():
            self.flow.engineering_check(RID, kind, "PC", cmd)
        self.accept("build-check")

    def ready(self, *rules):
        self.plan(*rules)
        self.accept("test-case-review")
        self.build()

    def review_files(self, blocked=()):
        cycle = self.action()["quality"]["round"]
        lines = [f"- 验证轮次：{cycle}"]
        for key in self.rules:
            result = "阻塞，TC-01 无法排除风险" if key in blocked else "通过，已查 TC-01 的回读原件"
            lines.append(f"- {key}：{result}")
        return {**HAPPY["quality-review"], "quality/red-line-review.md": "\n".join(lines)}

    def test_mixed_assertions_keep_separate_red_line_obligations(self):
        bugs = {"BUG-1": {"severity": "P0", "status": "open", "cases": ["TC-01"]},
                "BUG-2": {"severity": "P1", "status": "open", "cases": ["TC-02"]}}
        state = {"design_guards": {}, "quality": {"defects": bugs},
                 "evidence": {"plan": {"planner": "qa", "scope_reviewer": "scope"}}}
        task = {"executor": "specialist", "skill": "privacy", "scope": ["TC-01", "TC-02"],
                "result": "failed", "defects": ["BUG-1"]}
        delivery = {"verification_executor": "lead", "tasks": {"acceptance": {"executor": "tester"}, "R02": task}}
        evidence = {"cases": [{"id": key, "status": "failed"} for key in task["scope"]]}
        receipt = {"verdict": "fail", "skipped": [], "blocking_issues": [{"id": key} for key in bugs]}
        with patch.object(flow.red_lines, "current", return_value={"red_lines": {"R02": "TD-001"}}):
            flow.red_line_review.check_tasks(state, delivery, evidence, receipt)
            self.assertEqual(state["quality"]["red_line_gaps"], {"R02": ["TC-02"]})
            self.assertEqual(bugs["BUG-1"]["red_lines"], ["R02"])
            self.assertNotIn("red_lines", bugs["BUG-2"])
            task["defects"] = ["BUG-2"]
            with self.assertRaisesRegex(ValueError, "阻塞 P0"):
                flow.red_line_review.check_tasks(state, delivery, evidence, receipt)
            task.update(result="passed", defects=[])
            receipt.update(verdict="pass", blocking_issues=[])
            with self.assertRaisesRegex(ValueError, "独立复验"):
                flow.red_line_review.check_tasks(state, delivery, evidence, receipt)
            for case in evidence["cases"]:
                case["status"] = "passed"
            flow.red_line_review.check_tasks(state, delivery, evidence, receipt)
            self.assertEqual(state["quality"]["red_line_gaps"], {})

    def test_exclusions_also_need_an_independent_basis(self):
        self.plan()
        action = self.action()
        self.assertIn("quality/red-line-scope.md", action["artifacts"])
        self.assertNotIn("red_lines", action["design_guards"])
        self.reject("test-case-review", "独立", executor="test-planning-session")
        path = "quality/red-line-scope.md"
        text = (self.req / path).read_text(encoding="utf8")
        self.reject("test-case-review", "R08", files={**HAPPY["test-case-review"], path: text.replace("R08", "R99")})
        self.reject("test-case-review", "R01", files={**HAPPY["test-case-review"],
                    path: text.replace("R01：不适用", "R01：适用")})

    def test_all_rules_dispatched_separately_and_verified(self):
        self.ready(*flow.red_lines.RULES)
        action = self.action()
        tasks = action["quality"]["tasks"]
        self.assertNotIn("additional_skills", tasks["acceptance"])
        for rule in self.rules:
            task = tasks[rule]
            self.assertEqual(task["scope"], ["TC-01"])
            self.assertEqual(task["decision"], "TD-001")
            self.assertIn(rule, tasks["acceptance"]["depends_on"])
            self.assertNotIn("engineering/volvra-code-review.md", task["inputs"])
        self.accept("verification", decision_updates=[SUPPORTED])
        self.accept("product-acceptance")
        files = self.review_files()
        self.reject("quality-review", "独立", files=files, executor="R01-session")
        self.reject("quality-review", "独立", files=files, executor="test-case-review-session")
        self.accept("quality-review", files=files)
        self.assertIn("quality/red-line-review.md", self.action()["inputs"])
        self.accept("release-gate")
        self.accept("knowledge-capture")
        stats = self.flow.metrics(RID)["quality"]["red_lines"]
        self.assertEqual(stats["coverage"]["numerator"], 8)
        self.assertEqual(stats["evidence"]["rate"], 1)
        self.assertIsNone(stats["detection"]["rate"])
        self.assertIsNone(stats["escapes"])
        self.assertIsNone(stats["false_clearances"])
        common = dict(severity="P0", skill="data-integrity-testing", evidence="核实记录", red_line="R01")
        batch = dict(build=self.head, version="1.0", released_on="2026-12-25", through="2026-12-26", records=[
            dict(common, kind="injection", id="I-1", detected=False),
            dict(common, kind="defect", id="D-1", confirmed=True, discovery="post", classification="missed",
                 fixed=False, closed=False, reopened=False, protection=None, review="中断时序遗漏",
                 action="补充中断用例", owner="质量组", false_clearance=True)])
        for changes in (dict(red_line="R09"), dict(severity="P1"), dict(false_clearance="yes")):
            with self.assertRaises(flow.FlowError):
                self.flow.feedback(RID, dict(batch, records=[dict(batch["records"][1], **changes)]))
        self.flow.feedback(RID, batch)
        stats = self.flow.metrics(RID)["quality"]["red_lines"]
        self.assertEqual((stats["detection"]["rate"], stats["escapes"], stats["false_clearances"]), (0, 1, 1))

    def test_missing_or_reused_task_and_stale_evidence(self):
        self.ready("R01")
        self.flow.record_evidence(RID, "TC-01", build=self.head, status="passed", environment="隔离样本",
                                  summary="核对文件与索引", **self.sample_evidence())
        self.write_stage_files("verification", self.action(), HAPPY["verification"], self.head)
        self.submit_tasks("verification", {"verdict": "pass"})
        task = self.action()["quality"]["tasks"]["R01"]
        path = self.req / task["receipt"]
        data = flow.load_json(path)
        path.unlink()
        codes = {"quality/volvra-code-review.md": "pass", "quality/acceptance-test.md": "pass"}
        self.reject("verification", "R01", submit=False, collect=False, executor="qa", conclusions=codes)
        flow.write_json(path, dict(data, executor="verification-session"))
        self.submit_tasks("verification", {"verdict": "pass"})
        self.reject("verification", "独立", collect=False, submit=False, executor="verification-session",
                    conclusions=codes)
        self.flow.record_evidence(RID, "TC-01", build=self.head, status="passed", environment="隔离样本",
                                  summary="另一次回读", **self.sample_evidence())
        self.assertEqual(self.action()["quality"]["tasks"]["R01"]["status"], "invalid")

    def test_corrected_plan_rechecks_red_line_on_the_same_build(self):
        self.ready("R01")
        self.flow.record_evidence(RID, "TC-01", build=self.head, environment="隔离样本", summary="样本起算点不明",
                                  status="failed", **self.sample_evidence(failed=True))
        dispute = {"case": "TC-01", "kind": "test-case", "reason": "跨时区样本的保留期起算点不明",
                   "owner": "QA", "next_step": "锁定时区和移入时刻再取证"}
        self.accept("verification", "fail", collect=False, case_exceptions=[dispute])
        path = "quality/test-cases.md"
        plan = (self.req / path).read_text(encoding="utf8").replace("步骤：", "步骤：固定时区和移入时刻，")
        self.accept("test-planning", files={**HAPPY["test-planning"], path: plan},
                    case_corrections={"TC-01": "固定时区，移入时刻精确到秒"})
        self.accept("test-case-review", case_checks={"TC-01": "跨时区的预期和回读时间统一"})
        self.assertEqual(self.action()["stage"], "verification")
        state = self.accept("verification", decision_updates=[SUPPORTED])
        self.assertEqual(state["quality"]["red_line_gaps"], {})
        history = state["quality"]["delivery"]["tasks"]["R01"]["binding"]["records"]
        self.assertEqual(len(history["TC-01"]), 1)
        self.assertEqual(len(state["evidence"]["runs"]), 2)
        self.accept("product-acceptance")
        self.accept("quality-review", files=self.review_files())
        self.accept("release-gate")

    def test_final_review_must_not_see_earlier_conclusions_first(self):
        self.ready("R08")
        self.accept("verification")
        self.accept("product-acceptance")
        self.assertEqual(self.action()["risk_inputs"], ["prd.md"])
        self.reject("quality-review", "R08", files=self.review_files())
        self.accept("quality-review", files=self.review_files(["R08"]))
        self.reject("release-gate", "TD-001")

    def test_scope_reviewer_cannot_become_implementer(self):
        self.plan("R01")
        self.accept("test-case-review")
        self.head = self.commit_implementation()
        self.review_retention(self.head)
        self.reject("implementation", "红线范围", executor="test-case-review-session")

    def test_in_flight_engineering_flow_keeps_original_contract(self):
        self.flow.prepare(RID, auto=True)
        state = self.state()
        state["design_guards"]["version"] = 1
        self.flow.save_state(RID, state)
        self.start()
        self.assertTrue(self.advance("tech-design", tech_grade="light")[0])
        self.assertTrue(self.advance("test-planning", executor=None)[0])
        self.assertNotIn("quality/red-line-scope.md", self.action()["artifacts"])
        self.assertTrue(self.advance("test-case-review", executor=None)[0])

    def test_veto_blocks_even_conditional_release(self):
        self.ready("R06", "R07")
        self.accept("verification", decision_updates=[SUPPORTED])
        self.accept("product-acceptance")
        name = "quality/red-line-review.md"
        files = self.review_files(["R06"])
        self.reject("quality-review", "R07", files={**files, name: files[name].replace("R07", "R08")})
        self.accept("quality-review", files=files)
        self.reject("release-gate", "R06", conclusions={"quality/volvra-release-gate.md": "conditional"}, files={"quality/volvra-release-gate.md":
                    "准出建议：建议有条件放行\nR06 {c7}\n{results}"})
        self.accept("release-gate", "fail", files={"quality/volvra-release-gate.md":
                    "准出建议：建议不放行\nR06 {c7}\n{results}"})

    def test_missing_evidence_cannot_be_voted_through(self):
        self.ready("R02")
        self.accept("verification", outcomes={"R02": "unverified"}, decision_updates=[SUPPORTED])
        self.accept("product-acceptance")
        self.reject("quality-review", "R02", files=self.review_files())
        self.accept("quality-review", files=self.review_files(["R02"]))
        self.reject("release-gate", "R02")

    def test_repair_requires_fresh_counterexample_and_retest(self):
        self.ready("R01")
        first = self.action()["quality"]["round"]
        old = self.head
        self.flow.record_evidence(RID, "TC-01", build=old, status="passed", environment="隔离样本",
                                  summary="回读不符", **self.sample_evidence(True))
        files = {**HAPPY["verification"], "quality/defects.md": DEFECT}
        self.reject("verification", "P0", verdict="fail", collect=False,
                    files={**files, "quality/defects.md": DEFECT.replace("级别：P0", "级别：P1")},
                    blocking_issues=[dict(ISSUE, severity="P1")])
        self.accept("verification", "fail", files=files, collect=False, blocking_issues=[ISSUE])
        self.assertEqual(self.action()["quality"]["defects"]["BUG-01"]["red_lines"], ["R01"])
        self.run_command("git", "-c", "user.name=Test", "-c", "user.email=test@example.invalid", "-c",
                         "commit.gpgsign=false", "commit", "--allow-empty", "-m", "模拟修复")
        self.head = self.run_command("git", "rev-parse", "HEAD")
        self.build("fix", fixes=[FIX])
        self.assertNotEqual(first, self.action()["quality"]["round"])
        self.assertIn("R01", self.action()["quality"]["ready"])
        files = {**HAPPY["verification"], "quality/retest.md": RETEST.replace("3f2a9c1", old[:7])}
        self.accept("verification", files=files, decision_updates=[SUPPORTED])
        self.accept("product-acceptance")
        current = self.review_files()
        path = "quality/red-line-review.md"
        self.reject("quality-review", "轮次", files={**current, path: current[path].replace(self.action()["quality"]["round"], first)})
