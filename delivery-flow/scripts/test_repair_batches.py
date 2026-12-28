"""混合 QA 失败、分批修复和暂停期间的候选提交。"""
from test_flow import C1, C2, DEFECT, FIX, HAPPY, ISSUE, K1, RETEST, RID, FlowCase, flow


CASE = {"case": "TC-01", "kind": "test-case", "owner": "QA", "reason": "重复点击会取消选中",
        "next_step": "拆开重复输入与再次点击，重测两条路径"}
HOLD = {"id": "BUG-02", "reason": "分享授权验证受阻", "unblock": "验证撤权后的在途读取"}
OTHER = dict(ISSUE, id="BUG-02")


class RepairTest(FlowCase):
    def setUp(self):
        super().setUp()
        self.start_legacy()
        self.advance("tech-design", tech_grade="light")
        for stage in ("test-planning", "test-case-review", "implementation"):
            ok, errors, _ = self.advance(stage)
            self.assertTrue(ok, errors)
        self.record(C1, True)

    def record(self, build, failed=False):
        self.flow.record_evidence(RID, "TC-01", build=build, environment="隔离设备", summary="核对实际记录",
                                  status="failed" if failed else "passed", **self.sample_evidence(failed))

    def fail(self, report, issues, **extra):
        return self.advance("verification", "fail", files={**HAPPY["verification"], "quality/defects.md": report},
                            blocking_issues=issues, collect=False, **extra)

    def both(self):
        ok, errors, _ = self.fail(DEFECT + DEFECT.replace("BUG-01", "BUG-02"), [ISSUE, OTHER])
        self.assertTrue(ok, errors)

    def test_unlinked_failure_does_not_erase_other_findings(self):
        report = DEFECT.replace("TC-01", "无")
        for _ in range(2):
            ok, errors, state = self.fail(report, [ISSUE])
            self.assertFalse(ok)
            self.assertIn("TC-01", str(errors))
            self.assertEqual(list(state["quality"]["pending_findings"]), ["BUG-01"])
            self.assertFalse(state["quality"]["defects"])
        with self.assertRaises(flow.FlowError):
            self.flow.revise(RID, "tech", "重审原方案")
        ok, errors, state = self.fail(report, [ISSUE], case_exceptions=[CASE])
        self.assertTrue(ok, errors)
        self.assertFalse(state["quality"].get("pending_findings"))
        self.assertEqual(state["quality"]["exceptions"]["TC-01"]["kind"], "test-case")
        self.assertEqual(self.action()["quality"]["fix_ids"], ["BUG-01"])
        self.assertNotIn("重复点击", str(self.action()))
        self.flow.revise(RID, "tech", "重审原方案")
        self.assertIn("BUG-01", self.state()["quality"]["defects"])
        self.assertIn("TC-01", self.state()["quality"]["exceptions"])

    def test_malformed_or_linked_exceptions_do_not_waive_defects(self):
        for rows in ([CASE, CASE], [dict(CASE, kind="ignore")], [dict(CASE, case="TC-99")]):
            self.assertFalse(self.fail(DEFECT, [ISSUE], case_exceptions=rows)[0])
        self.assertFalse(self.state()["quality"]["defects"])

    def test_batch_retests_only_repaired_ids_and_preserves_hold(self):
        self.both()
        self.assertFalse(self.advance("fix", commit=C2, fixes=[FIX], blocked_fixes=[dict(HOLD, id="BUG-01")])[0])
        ok, errors, state = self.advance("fix", commit=C2, fixes=[FIX], blocked_fixes=[HOLD])
        self.assertTrue(ok, errors)
        self.assertEqual(self.action()["quality"]["retest_ids"], ["BUG-01"])
        self.assertEqual(state["quality"]["defects"]["BUG-02"]["status"], "open")
        self.record(C2)
        files = {**HAPPY["verification"], "quality/retest.md": RETEST}
        self.assertFalse(self.advance("verification", commit=C2, files=files, collect=False)[0])
        ok, errors, state = self.advance("verification", "fail", commit=C2, files=files, collect=False)
        self.assertTrue(ok, errors)
        self.assertEqual(state["quality"]["defects"]["BUG-01"]["status"], "closed")
        self.assertEqual(self.action()["action"], "paused")
        self.assertFalse(self.action()["pause"]["needs_answer"])
        with self.assertRaises(flow.FlowError):
            self.flow.resume(RID, "")
        self.flow.resume(RID, "已完成隔离设备上的撤权测试")
        self.assertEqual(self.action()["quality"]["fix_ids"], ["BUG-02"])
        self.git.commits.add(K1)
        self.assertTrue(self.advance("fix", commit=K1, fixes=[dict(FIX, id="BUG-02")])[0])
        self.assertEqual(self.action()["quality"]["retest_ids"], ["BUG-02"])

    def test_only_recorded_independent_items_are_eligible_during_a_design_loop(self):
        self.both()
        state = self.state()
        state.update(status="paused", stage="tech-design", loops={"tech-design": 3}, engineering={},
                     pause={"stage": "tech-design", "reason": "tech-design 回环超过 2 次", "needs_answer": False})
        state["history"].append({"stage": "tech-design", "result": "fail"})
        state["technical_decisions"] = {"decisions": [{"updates": [{"result": "refuted", "defects": ["BUG-02"]}]}]}
        task, = flow.flow_recovery.recovery(state)["runnable"]
        self.assertEqual(task["eligible"], ["BUG-01"])
        self.assertEqual(task["must_hold"], ["BUG-02"])
        state["pause"]["reason"] = "先停下来"
        self.assertFalse(flow.flow_recovery.recovery(state)["runnable"])
        state["pause"].update(source="loop", needs_answer=True)
        self.assertFalse(flow.flow_recovery.recovery(state)["runnable"])

    def test_withdraw_after_baseline_change_never_closes_a_defect(self):
        self.both()
        state = self.state()
        state.update(status="paused", stage="tech-design", pause={"stage": "tech-design", "source": "loop"})
        state["quality"]["candidate_repairs"] = [{"commit": C2, "revision": 0}]
        self.flow.save_state(RID, state)
        self.write("prd.md", "范围已变更")
        action = self.action()
        self.assertEqual(action["action"], "revision-required")
        withdraw = {**action["withdraw_candidate"], "reason": "需求基线变化，候选不再适用"}
        for change in ({"reason": ""}, {"revision": 1}, {"commit": C1}):
            with self.assertRaises(flow.FlowError):
                self.flow.repair_batch(RID, {**withdraw, **change})
        updated = self.flow.repair_batch(RID, withdraw)
        batch, = updated["quality"]["candidate_repairs"]
        self.assertEqual(batch["review"]["verdict"], "withdrawn")
        self.assertEqual(updated["status"], "paused")
        self.assertTrue(all(d["status"] == "open" for d in updated["quality"]["defects"].values()))
        with self.assertRaises(flow.FlowError):
            self.flow.repair_batch(RID, withdraw)
        self.flow.resume(RID, "改从新需求重新评估")
        self.assertEqual(self.action()["action"], "revision-required")

    def test_dispute_only_replans_without_an_empty_engineering_task(self):
        ok, errors, _ = self.advance("verification", "fail", collect=False, case_exceptions=[CASE])
        self.assertTrue(ok, errors)
        self.assertEqual(self.action()["stage"], "test-planning")
        self.assertIn("TC-01", self.action()["quality"]["exceptions"])
        notes = {"TC-01": "分别检查一次点击与再次点击的状态"}
        self.assertEqual(self.action()["quality"]["case_corrections"], ["TC-01"])
        self.assertFalse(self.advance("test-planning", case_corrections=notes)[0])
        path = "quality/test-cases.md"
        original = HAPPY["test-planning"][path]
        changed = {**HAPPY["test-planning"], path: original.replace("步骤：", "步骤：先核对一次与两次点击的状态，再")}
        ok, errors, _ = self.advance("test-planning", files=changed, case_corrections=notes)
        self.assertTrue(ok, errors)
        self.assertFalse(self.advance("test-case-review")[0])
        self.assertNotIn("replan_after", self.state()["evidence"])
        ok, errors, state = self.advance("test-case-review", case_checks=notes)
        self.assertTrue(ok, errors)
        self.assertEqual(state["quality"]["case_reviews"][0]["case_checks"], notes)
        self.assertEqual(self.action()["stage"], "verification")
        self.assertFalse(self.advance("verification", collect=False)[0])
        self.record(C1)
        ok, errors, state = self.advance("verification", collect=False)
        self.assertTrue(ok, errors)
        self.assertFalse(state["quality"]["exceptions"])
        self.assertEqual(len(state["evidence"]["runs"]), 2)
        self.assertEqual(state["quality"]["exception_history"][-1]["result"], "passed")
        archive = self.req / "quality/evidence"
        self.assertIn("[第 2 次]", (archive / "results.md").read_text(encoding="utf8"))
        self.assertIn("旧计划，不计入本轮", (archive / "index.html").read_text(encoding="utf8"))
