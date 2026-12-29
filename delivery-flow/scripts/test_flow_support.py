"""暂停期间专项、授权边界和恢复后的正式门禁。"""
from unittest.mock import patch

import flow_policy
from test_flow import C1, C2, RID, HAPPY, FlowCase, flow


POLICY = {"scope": "系统分享", "rule": "physical-only", "reason": "留到真机", "actor": "human",
          "cases": ["TC-01"], "defects": ["BUG-01"]}


class SupportTest(FlowCase):
    def setUp(self):
        super().setUp()
        self.start()
        state = self.state()
        state.update(stage="tech-design", status="paused", completed=["ux-design"],
                     pause={"reason": "重审分享方案", "source": "loop", "needs_answer": False})
        state["flags"]["has_ui"] = True
        self.write_prototype()
        self.flow.capture_baseline(state, "requirements")
        for key in self.flow.confirmation_files(state, "ux"):
            self.write(key, "设计稿")
        self.flow.capture_baseline(state, "ux")
        plan = flow.qa_evidence.PLAN
        self.write(plan, HAPPY["test-planning"][plan])
        flow.document_history.capture(self.req, self.git, state, "test-planning", [plan], "pass", flow.now_text())
        state["history"].append(dict(stage="verification", result="revised", previous_build=C1,
                                     revision=0, at=flow.now_text()))
        state["revision"] = 1
        self.git.head = C2
        self.flow.save_state(RID, state)

    def tasks(self):
        return {t["step"]: t for t in self.action()["recovery"]["runnable"]}

    def claim(self, task, name=None):
        claim = {k: task[k] for k in ("step", "revision", "task_id", "commit")}
        claim.update(isolation="isolated", executor=name or "session-" + task["step"], verdict="running")
        self.flow.support(RID, claim)
        return claim

    def test_change_while_auto_technical_loop_preserves_original_pause_and_findings(self):
        state = self.state()
        state["flags"]["page_ids"] = {"P01": "4.1.1"}
        state["baselines"]["sources"] = {"hashes": {}}
        self.write("product-intent.json", "{}")
        self.flow.capture_baseline(state, "requirements")
        self.flow.save_state(RID, state)
        task = self.tasks()["ui-fidelity"]
        self.assertEqual(task["scope"], ["P01"])
        claim = self.claim(task)
        with self.assertRaisesRegex(flow.FlowError, "在办专项"):
            self.flow.revise(RID, "requirements", "新增设备图库入口")
        self.write(task["report"], "UI-01 五个工具被改成了六个")
        data = dict(claim, verdict="findings", checked=["P01"], gaps=[], summary="视频工具栏不符")
        with self.assertRaisesRegex(flow.FlowError, "findings"):
            self.flow.support(RID, data)
        data["findings"] = {"UI-01": {"severity": "P1", "page": "P01", "expected": "五个主工具",
                                       "actual": "六个主工具", "evidence": "时间线首屏"}}
        self.flow.support(RID, data)
        self.assertEqual(self.action()["progress"]["defects"]["pending_findings"], 1)
        self.assertIn("UI-01", self.action()["recovery"]["page_findings"])
        changed = self.flow.revise(RID, "requirements", "新增设备图库入口")
        self.assertEqual(changed["status"], "preparing")
        self.assertIn("UI-01", changed["quality"]["page_findings"])
        self.assertIsNone(changed["build_commit"])
        self.assertEqual(changed["history"][-1]["stage"], "tech-design")
        self.assertEqual(changed["impact"]["prior_pause"]["source"], "loop")

    def test_continue_claim_wait_and_stop_only_after_all_tasks(self):
        self.assertEqual(self.action()["continuation"], "continue")
        tasks = self.tasks()
        self.assertEqual(set(tasks), {"ux-walkthrough", "ui-fidelity", "qa-regression"})
        self.assertEqual(tasks["ux-walkthrough"]["inputs"], [])
        self.assertNotIn("TC-01", str(tasks["ux-walkthrough"]))
        self.assertIn("experience/interaction-spec.md", tasks["ui-fidelity"]["inputs"])
        self.assertEqual(tasks["qa-regression"]["scope"], ["TC-01"])
        claims = [self.claim(t) for t in tasks.values()]
        self.assertEqual(self.action()["continuation"], "wait-for-results")
        self.assertEqual(len(self.action()["recovery"]["running"]), 3)
        for claim in claims:
            task = tasks[claim["step"]]
            data = dict(claim, verdict="checked", checked=task["scope"], gaps=[], summary="回读记录一致")
            with self.assertRaises(flow.FlowError):
                self.flow.support(RID, data)
            self.write(task["report"], "已对照实际文件及重启后的记录")
            with self.assertRaises(flow.FlowError):
                self.flow.support(RID, dict(data, executor="other"))
            self.flow.support(RID, data)
            with self.assertRaises(flow.FlowError):
                self.flow.support(RID, data)
        action = self.action()
        self.assertEqual(action["continuation"], "blocked")
        self.assertEqual(len(action["progress"]["support"]), 3)
        self.assertTrue(action["progress"]["release_blocked"])
        self.assertEqual(self.state()["completed"], ["ux-design"])
        self.assertIsNone(self.state()["build_commit"])
        self.assertTrue((self.req / "flow/progress.md").is_file())
        self.assertIn("交付进度", self.flow.report(RID))
        self.git.head = C1
        self.assertEqual(len(self.tasks()), 3)

    def test_overdue_claims_require_audited_cancellation_and_explicit_retry(self):
        tasks = self.tasks()
        with patch("flow.now_text", return_value="2001-01-01T00:00:00+08:00"):
            claims = [self.claim(t) for t in tasks.values()]
        before = self.state()["support"]
        for _ in range(2):
            action = self.action()
            self.assertEqual(action["continuation"], "resolve")
            self.assertEqual(len(action["recovery"]["overdue"]), len(claims))
            self.assertEqual(len(action["recovery"]["running"]), len(claims))
            self.assertFalse(action["recovery"]["runnable"])
            self.assertNotIn("session-", str(action["progress"]))
        self.assertEqual(before, self.state()["support"])
        claim = claims[0]
        cancel = dict(claim, verdict="cancelled", reason="已核对原进程退出及原始材料")
        for invalid in (cancel, dict(cancel, stopped=True, executor="different"),
                        dict(cancel, stopped=True, commit=C1), dict(cancel, stopped=True, reason="")):
            with self.assertRaises(flow.FlowError):
                self.flow.support(RID, invalid)
        retry = dict(step=claim["step"], task_id=claim["task_id"], verdict="retry", reason="现场已核实，设备可用")
        with self.assertRaises(flow.FlowError):
            self.flow.support(RID, retry)
        self.flow.support(RID, dict(cancel, stopped=True))
        self.assertTrue(self.state()["support"][-1]["stopped"])
        self.assertNotIn(claim["step"], self.tasks())
        self.flow.support(RID, retry)
        replacement = self.tasks()[claim["step"]]
        self.assertNotEqual(replacement["task_id"], claim["task_id"])
        self.assertNotEqual(replacement["report"], tasks[claim["step"]]["report"])
        with self.assertRaises(flow.FlowError):
            self.claim(replacement, claim["executor"])
        self.claim(replacement, "new-session")
        with self.assertRaises(flow.FlowError):
            self.flow.support(RID, dict(claim, verdict="checked"))
        self.assertEqual(len(self.action()["recovery"]["overdue"]), len(claims) - 1)

    def test_knowledge_manual_decision_semi_drift_and_branch_do_not_dispatch(self):
        state = self.state()
        for change in ({"manual": True}, {"needs_answer": True}, {"source": "knowledge"}, {"source": "gate"}):
            self.flow.save_state(RID, {**state, "pause": {**state["pause"], **change}})
            self.assertFalse(self.tasks())
        self.flow.save_state(RID, dict(state, mode="semi"))
        self.assertFalse(self.tasks())
        self.flow.save_state(RID, state)
        self.git.branches.append("main")
        self.assertFalse(self.tasks())
        self.git.branches.pop()
        self.write("prd.md", "需求已修改")
        self.assertEqual(self.action()["action"], "revision-required")

    def test_cannot_reuse_author_or_submit_stale_claim(self):
        state = self.state()
        state["engineering"]["authors"] = ["dev"]
        self.flow.save_state(RID, state)
        tasks = self.tasks()
        with self.assertRaises(flow.FlowError):
            self.claim(tasks["qa-regression"], "dev")
        claim = self.claim(tasks["qa-regression"])
        with self.assertRaises(flow.FlowError):
            self.claim(tasks["ui-fidelity"], claim["executor"])
        self.git.head = C1
        with self.assertRaises(flow.FlowError):
            self.flow.support(RID, claim)
        self.git.head = C2
        self.flow.test_policy(RID, dict(POLICY, rule="defer"))
        self.assertNotIn("qa-regression", self.tasks())
        self.assertFalse(self.action()["recovery"]["running"])
        with self.assertRaises(flow.FlowError):
            self.flow.support(RID, dict(claim, verdict="checked"))

    def test_physical_scope_blocked_on_emulator_without_reprompt(self):
        self.flow.test_policy(RID, POLICY)
        job = self.tasks()["qa-regression"]
        self.assertEqual(job["physical_only"], ["TC-01"])
        claim = self.claim(job)
        self.write(job["report"], "只有模拟器，真实分享留待真机")
        report = dict(claim, checked=["TC-01"], gaps=[], verdict="checked", summary="核查接收应用")
        with self.assertRaises(flow.FlowError):
            self.flow.support(RID, dict(report, device_kind="emulator"))
        self.flow.support(RID, dict(report, checked=[], gaps=["TC-01"], verdict="blocked"))
        self.assertNotIn("qa-regression", self.tasks())
        self.assertTrue(self.action()["recovery"]["blocked_tasks"])
        self.assertFalse(self.action()["progress"]["needs_user"])
        self.flow.support(RID, dict(step=job["step"], task_id=job["task_id"], verdict="retry",
                                    reason="真机已经接入"))
        self.assertNotEqual(self.tasks()[job["step"]]["task_id"], job["task_id"])

    def test_stale_claim_can_be_cancelled_without_restoring_old_commit(self):
        claim = self.claim(self.tasks()["qa-regression"])
        self.git.head = C1
        action = self.action()
        self.assertEqual(action["continuation"], "resolve")
        self.assertEqual(action["cancel_support"][0]["task_id"], claim["task_id"])
        with self.assertRaisesRegex(flow.FlowError, "专项检查"):
            self.flow.resume(RID, "新方案")
        self.flow.support(RID, dict(task_id=claim["task_id"], verdict="cancelled", reason="切换构建"))
        self.assertNotIn("cancel_support", self.action())
        self.assertFalse(flow.flow_support.in_flight(self.state()))

    def test_no_linked_case_does_not_drop_defect_restrictions(self):
        state = self.state()
        state["quality"]["defects"] = {"BUG-01": {"status": "open", "cases": []}}
        self.flow.save_state(RID, state)
        self.flow.test_policy(RID, dict(POLICY, cases=[]))
        self.assertEqual(self.tasks()["qa-retest"]["physical_only"], ["BUG-01"])
        self.assertTrue(flow_policy.release_gaps(self.state(), {"cases": [], "runs": []}))

    def test_dependency_holds_only_affected_defects(self):
        state = self.state()
        state.update(stage="fix", pause={"source": "dependency", "reason": "等待设备"})
        state["quality"].update(blocked_fixes={"BUG-02": {}}, defects={
            "BUG-01": {"status": "open", "cases": ["TC-01"]},
            "BUG-02": {"status": "open", "cases": ["TC-02"]}})
        self.flow.save_state(RID, state)
        self.assertEqual(self.tasks()["qa-retest"]["scope"], ["BUG-01"])
        self.assertEqual(self.action()["recovery"]["excluded_cases"], ["TC-02"])
        self.flow.test_policy(RID, dict(POLICY, rule="defer"))
        self.assertNotIn("qa-retest", self.tasks())
        self.assertIn("ux-walkthrough", self.tasks())


class EarlyRestrictionTest(FlowCase):
    def test_early_decision_binds_after_planning_without_renewing_permission(self):
        self.start_legacy()
        self.flow.test_policy(RID, dict(POLICY, cases=[], defects=[]))
        binding = dict(actor="auto", rule="bind", scope=POLICY["scope"], cases=["TC-01"])
        with self.assertRaises(flow.FlowError):
            self.flow.test_policy(RID, binding)
        self.advance("tech-design", tech_grade="light")
        self.assertTrue(self.advance("test-planning")[0])
        self.assertEqual(self.action()["bind_test_scopes"], [POLICY["scope"]])
        self.assertFalse(self.advance("test-case-review")[0])
        self.flow.test_policy(RID, binding)
        self.assertNotIn("bind_test_scopes", self.action())
        self.assertTrue(self.advance("test-case-review")[0])
        self.assertEqual(flow_policy.restriction(self.state(), "TC-01"), "physical-only")
        with self.assertRaises(flow.FlowError):
            self.flow.test_policy(RID, {**binding, "rule": "clear"})


class TestRestrictions(FlowCase):
    def setUp(self):
        super().setUp()
        self.start_legacy()
        self.advance("tech-design", tech_grade="light")
        for step in ("test-planning", "test-case-review", "implementation"):
            self.assertTrue(self.advance(step)[0])

    def test_overlapping_rules_are_persistent_and_user_only(self):
        for patch_data in ({"rule": "allow"}, {"reason": "token=xxx"}, {"actor": "auto"},
                           {"cases": ["TC-99"]}, {"cases": [], "defects": []}):
            with self.assertRaises(flow.FlowError):
                self.flow.test_policy(RID, {**POLICY, **patch_data})
        self.flow.test_policy(RID, POLICY)
        self.flow.test_policy(RID, POLICY)
        self.assertEqual(len(self.state()["test_policies"]), 1)
        self.flow.test_policy(RID, dict(POLICY, scope="性能测试", rule="defer"))
        self.assertEqual(flow_policy.restriction(self.state(), "TC-01"), "defer")
        self.flow.test_policy(RID, dict(scope="性能测试", rule="clear", actor="human", reason="已恢复"))
        self.assertEqual(flow_policy.restriction(self.state(), "TC-01"), "physical-only")
        self.flow.revise(RID, "tech", "重审分享设计")
        self.assertEqual(self.action()["test_policies"][0]["scope"], POLICY["scope"])

    def test_policy_stops_commands_and_pass_import_before_any_capture(self):
        args = dict(build=C1, environment="隔离设备", summary="核对真实分享")
        with patch("qa_evidence.capture") as capture:
            for rule in ("physical-only", "defer"):
                self.flow.test_policy(RID, dict(POLICY, rule=rule))
                for opts in ({"status": "passed"}, {"command": ["simulate"]}):
                    with self.assertRaises(flow.FlowError):
                        self.flow.record_evidence(RID, "TC-01", **args, **opts)
            capture.assert_not_called()
        result = self.flow.record_evidence(RID, "TC-01", status="unverified", **args)
        self.assertEqual(result["case_status"], "unverified")

    def test_late_restriction_rechecks_evidence_even_after_qa_pass(self):
        for step in ("verification", "product-acceptance", "quality-review"):
            self.assertTrue(self.advance(step)[0])
        self.flow.test_policy(RID, POLICY)
        ok, errors, _ = self.advance("release-gate")
        self.assertFalse(ok)
        self.assertIn("真机", str(errors))
        self.flow.test_policy(RID, dict(scope=POLICY["scope"], rule="clear", actor="human", reason="恢复普通测试"))
        self.assertTrue(self.advance("release-gate")[0])

    def test_only_current_device_evidence_counts(self):
        self.flow.test_policy(RID, dict(POLICY, defects=[]))
        state = self.state()
        run = dict(case="TC-01", revision=0, build=C1, device_kind="physical")
        data = {"cases": [{"id": "TC-01", "status": "passed"}], "runs": [run]}
        self.assertFalse(flow_policy.release_gaps(state, data))
        for change in (dict(device_kind="emulator"), dict(build=C2), dict(superseded=True)):
            self.assertTrue(flow_policy.release_gaps(state, {**data, "runs": [{**run, **change}]}))
        flow_policy.check_close(state, "BUG-01", ["TC-01"], ["TC-01"], data)
        by_defect = dict(state, test_policies=[{**POLICY, "cases": []}])
        flow_policy.check_close(by_defect, "BUG-01", ["TC-00"], ["TC-01"], data)
        with self.assertRaisesRegex(ValueError, "关单"):
            flow_policy.check_close(state, "BUG-01", ["TC-01"], [], data)
        self.flow.test_policy(RID, dict(POLICY, rule="defer"))
        with self.assertRaisesRegex(ValueError, "关单"):
            flow_policy.check_close(self.state(), "BUG-01", ["TC-01"], ["TC-01"], data)
