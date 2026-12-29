"""用真实分离工作树核查提前修复，并在完整交接中检查缺陷和复验门禁。"""
from datetime import datetime
import json
from pathlib import Path
import subprocess
import sys
import tempfile
from unittest import mock

import capture_pool
import flow_reporting
import live_quality as live
import qa_evidence as qa
import quality_tasks
from test_flow import C1, C2, DEFECT, ENGINEERING_PLAN, FIX, HAPPY, ISSUE, RETEST, RID, SPECIALISTS, FlowCase, flow


class LiveCliCase(FlowCase):
    def test_confirm_dispatches_before_collection_and_blocks_only_live_execution(self):
        head = self.init_project()
        self.start()
        for stage in ("tech-design", "test-planning", "test-case-review", "implementation", "engineering-review"):
            extra = {"tech_grade": "light"} if stage == "tech-design" else {}
            if stage == "implementation":
                head = self.commit_implementation()
            if stage in ("implementation", "engineering-review"):
                extra["commit"] = head
            if stage == "test-planning":
                extra["specialists"] = dict(SPECIALISTS, exploration={"required": True, "reason": "探索跨日故障"})
            ok, errors, _ = self.advance(stage, **extra)
            self.assertTrue(ok, errors)
        for key, command in ENGINEERING_PLAN["commands"].items():
            self.flow.engineering_check(RID, key, "PC", command)
        ok, errors, _ = self.advance("build-check", commit=head)
        self.assertTrue(ok, errors)
        cycle = self.action()["quality"]["round"]
        self.write(f"quality/live/{cycle}/BUG-01.md", f"BUG-01 提前清理照片 P0 {head} TC-01")
        operation = self.req / "confirm.json"
        flow.write_json(operation, {"task": "review", "executor": "review-session", "round": cycle,
                                   "id": "BUG-01", "cases": ["TC-01"], "severity": "P0",
                                   "title": "提前清理照片", "action": "confirm"})
        result = json.loads(self.run_command(sys.executable, flow.__file__, "live-qa", RID, "--file", str(operation)))
        self.assertEqual(result["quality"]["live"]["repairs"][0]["base"], head)
        self.assertEqual(result["progress"]["coverage"]["runs"], 0)
        self.write(f"quality/live/{cycle}/BUG-02.md", f"BUG-02 跨日清理错误 P0 {head} TC-01")
        self.assertIn("exploration", result["quality"]["ready"])
        for action in ("report", "confirm", "activity"):
            with self.assertRaisesRegex(flow.FlowError, "共用执行上下文"):
                self.flow.live_qa(RID, {"task": "exploration", "executor": "review-session", "round": cycle,
                                         "id": "BUG-02", "cases": ["TC-01"], "severity": "P0",
                                         "title": "跨日清理错误", "action": action, "status": "running"})
        self.assertNotIn("BUG-02", live.findings(self.state()))
        with self.assertRaisesRegex(flow.FlowError, "暂停"):
            self.flow.record_evidence(RID, "TC-01", build=head, environment="隔离环境", summary="执行清理",
                                      command=[sys.executable, "-c", "print('should not run')"])
        archived = self.flow.record_evidence(RID, "TC-01", build=head, environment="隔离环境",
                                             summary="已因 BUG-01 暂停", status="unverified")
        self.assertEqual(archived["case_status"], "unverified")


class LiveCase(FlowCase):
    def setUp(self):
        super().setUp()
        self.start_legacy()
        for stage in ("tech-design", "test-planning", "test-case-review", "implementation"):
            result = self.advance(stage, **({"tech_grade": "light"} if stage == "tech-design" else {}))
            self.assertTrue(result[0], result[1])
        state = self.state()
        state["delivery_version"] = 6
        self.flow.save_state(RID, state)
        self.cycle = self.action()["quality"]["round"]
        self.data = {"task": "review", "executor": "review-session", "round": self.cycle, "id": "BUG-01",
                     "cases": ["TC-01"], "severity": "P0", "title": "提前清理照片"}
        self.note = f"quality/live/{self.cycle}/BUG-01.md"
        self.write(self.note, f"BUG-01 提前清理照片 P0 {C1} TC-01\n复现时看到原件删除")

    def update(self, action, **fields):
        self.flow.live_qa(RID, {**self.data, "action": action, **fields})

    def test_budget_preserves_active_qa_but_blocks_new_claims(self):
        state = self.state()
        flow.flow_budget.begin(state)
        self.flow.save_state(RID, state)
        self.update("activity", status="running")
        state = self.state()
        state["dispatch_budget"]["reworks"] = 4
        self.flow.save_state(RID, state)
        action = self.action()
        self.assertEqual(action["action"], "checkpoint")
        self.assertEqual(action["progress"]["runtime"]["tasks"]["review"]["status"], "running")
        self.update("activity", status="done")
        with self.assertRaisesRegex(flow.FlowError, "暂停派发"):
            self.update("activity", status="running")

    def test_next_reads_each_result_once_and_counts_interrupted_failures(self):
        folder = self.req / qa.ROOT / qa.run_path(0, C1, "TC-01", 1)
        folder.mkdir(parents=True)
        (folder / "readback.json").write_text('{"expected":42,"actual":7}', encoding="utf-8")
        self.flow.evidence_report(RID, recover=True)
        self.assertEqual(self.action()["progress"]["coverage"]["failed"], 1)
        self.flow.record_evidence(RID, "TC-01", build=C1, environment="本地", summary="重试通过",
                                  status="passed", **self.sample_evidence())
        reads = []
        original = Path.open

        def count(path, mode="r", *args, **kwargs):
            if "r" in mode and path.name in ("result.json", "interrupted.json"):
                reads.append(path.name)
            return original(path, mode, *args, **kwargs)

        with mock.patch.object(Path, "open", count):
            coverage = self.action()["progress"]["coverage"]
        self.assertEqual(sorted(reads), ["interrupted.json", "result.json"])
        self.assertEqual((coverage["unstable"], coverage["passed"]), (1, 0))
        (folder / "interrupted.json").write_text("{}", encoding="utf-8")
        action = self.action()
        self.assertEqual(action["quality"]["recovery_queue"]["TC-01"]["kind"], "restore")
        self.assertEqual(action["progress"]["coverage"]["passed"], 0)
        self.assertEqual(action["progress"]["coverage"]["unverified"], 1)
        with self.assertRaises(flow.FlowError):
            self.flow.evidence_report(RID)

    def test_stopped_reviewer_can_transfer_only_after_independent_snapshot_review(self):
        self.update("activity", status="running")
        self.update("confirm")
        old = self.action()["quality"]["tasks"]["review"]
        finding = live.findings(self.state())["BUG-01"]
        fields = {"previous_executor": "review-session", "executor": "replacement", "isolation": "isolated",
                  "snapshots": {"BUG-01": finding["sha256"]}, "reason": "确认原会话已退出",
                  "review": "原构建清理时误删未到期原件，与快照和回读相符"}
        with self.assertRaisesRegex(flow.FlowError, "stopped"):
            self.update("handoff", **fields)
        self.update("activity", status="stopped", reason="原会话退出，已核对现场")
        self.flow.pause(RID, "检查现场")
        self.flow.resume(RID, "保留快照，由独立会话复核")
        dispatch = self.action()["quality"]["live"]["handoff_ready"]["review"]
        self.assertEqual(dispatch["snapshots"], fields["snapshots"])
        for invalid in ({"snapshots": {}}, {"previous_executor": "other"}, {"isolation": "degraded"},
                        {"executor": "review-session"}, {"review": "通过"}, {"review": ""}, {"round": "old"}):
            with self.assertRaises(flow.FlowError):
                self.update("handoff", **{**fields, **invalid})
        original = (self.req / self.note).read_bytes()
        self.write(self.note, "已改变")
        with self.assertRaisesRegex(flow.FlowError, "快照"):
            self.update("handoff", **fields)
        (self.req / self.note).write_bytes(original)
        self.update("handoff", **fields)
        state = self.state()
        self.assertEqual(live.findings(state)["BUG-01"], finding)
        self.assertEqual(live.handoffs(state, self.cycle, "review")[0]["review"], fields["review"])
        self.assertEqual(live.paused_cases(state), {"TC-01"})
        with self.assertRaisesRegex(flow.FlowError, "接管"):
            self.update("activity", status="done")
        report = "审查结论：打回\n已核实 BUG-01"
        self.write(old["artifact"], report)
        task = self.action()["quality"]["tasks"]["review"]
        self.assertNotEqual(old["receipt"], task["receipt"])
        data = dict(task["binding"], result="failed", isolation="isolated", defects=["BUG-01"], summary="误删未到期原件")
        late = dict(data, executor="review-session")
        flow.write_json(self.req / task["receipt"], dict(data, result="passed", defects=[]))
        self.assertEqual(self.action()["quality"]["tasks"]["review"]["status"], "invalid")
        flow.write_json(self.req / task["receipt"], late)
        self.assertEqual(self.action()["quality"]["tasks"]["review"]["status"], "invalid")
        flow.write_json(self.req / task["receipt"], data)
        flow.write_json(self.req / old["receipt"], late)
        self.assertEqual(self.action()["quality"]["tasks"]["review"]["executor"], "replacement")
        files = {**HAPPY["verification"], "quality/defects.md": DEFECT, old["artifact"]: report}
        ok, errors, _ = self.advance("verification", "fail", files=files, blocking_issues=[ISSUE],
                                     outcomes={"review": "failed"})
        self.assertTrue(ok, errors)
        self.assertEqual(self.action()["quality"]["fix_ids"], ["BUG-01"])

    def test_premature_failure_receipt_does_not_block_handoff_of_unconfirmed_finding(self):
        self.update("report")
        task = self.action()["quality"]["tasks"]["review"]
        self.write(task["artifact"], "已报告 BUG-01，待查")
        task = self.action()["quality"]["tasks"]["review"]
        flow.write_json(self.req / task["receipt"], dict(task["binding"], result="failed", isolation="isolated",
                                                        defects=["BUG-01"], summary="误删未到期原件"))
        self.update("activity", status="stopped", reason="原会话已退出")
        quality = self.action()["quality"]
        self.assertEqual(quality["tasks"]["review"]["status"], "invalid")
        snapshots = quality["live"]["handoff_ready"]["review"]["snapshots"]
        self.update("handoff", previous_executor="review-session", executor="replacement", isolation="isolated",
                    snapshots=snapshots, reason="原进程已停止", review="核对原始反例及回读后确认误删")
        self.update("confirm", executor="replacement")
        self.assertEqual(self.action()["quality"]["tasks"]["review"]["status"], "ready")

    def test_second_handoff_after_dismissal_still_uses_a_new_receipt(self):
        self.update("report")
        previous = "review-session"
        for name in ("second", "third"):
            self.update("activity", executor=previous, status="stopped", reason="原进程已退出")
            task = self.action()["quality"]["live"]["handoff_ready"]["review"]
            if name == "third":
                self.assertEqual(task["snapshots"], {})
            self.update("handoff", previous_executor=previous, executor=name, isolation="isolated",
                        snapshots=task["snapshots"], reason="核实会话停止", review="已核对原记录及排除依据")
            if name == "second":
                self.update("dismiss", executor=name, reason="样本编号错误，现已排除")
            previous = name
        self.assertIn("handoff-2", self.action()["quality"]["tasks"]["review"]["receipt"])
        with self.assertRaises(flow.FlowError):
            self.update("activity", status="done", executor="second")

    def test_handoff_covers_all_active_findings_and_preserves_repair(self):
        self.second_task()
        self.update("confirm")
        self.update("report", id="BUG-02", title="跨日清理错误")
        self.update("activity", status="stopped", reason="原会话已退出")
        with mock.patch.object(self.git, "create_workspace", create=True, return_value={"commit": C1}):
            self.update("claim", executor="engineer")
        snapshots = self.action()["quality"]["live"]["handoff_ready"]["review"]["snapshots"]
        fields = dict(previous_executor="review-session", isolation="isolated", reason="前会话已停止",
                      review="已核对两个原始反例的回读")
        with self.assertRaisesRegex(flow.FlowError, "全部"):
            self.update("handoff", executor="replacement", snapshots={"BUG-01": snapshots["BUG-01"]}, **fields)
        with self.assertRaisesRegex(flow.FlowError, "不能执行"):
            self.update("handoff", executor="engineer", snapshots=snapshots, **fields)
        self.update("handoff", executor="replacement", snapshots=snapshots, **fields)
        self.update("confirm", id="BUG-02", executor="replacement")
        rows = live.findings(self.state())
        self.assertEqual(rows["BUG-01"]["worker"], "engineer")
        self.assertEqual(rows["BUG-02"]["status"], "confirmed")
        self.update("activity", status="stopped", reason="已确认会话中断", executor="replacement")
        with self.assertRaisesRegex(flow.FlowError, "独立"):
            self.update("handoff", snapshots=snapshots, **dict(fields, previous_executor="replacement"))

    def test_paused_and_interrupted_pilots_are_replaced_without_replay(self):
        state = self.state()
        cases = state["evidence"]["plan"]["cases"]
        cases.extend(dict(cases[0], id=key) for key in ("TC-02", "TC-03", "TC-04"))
        self.flow.save_state(RID, state)
        self.assertEqual(self.action()["delivery"]["capture"]["pilots"], ["TC-01"])
        self.update("confirm")
        self.flow.record_evidence(RID, "TC-01", build=C1, environment="临时设备",
                                  summary="已因 BUG-01 停止", status="unverified")
        self.assertEqual(self.action()["delivery"]["capture"]["ready"], ["TC-02"])
        (self.req / qa.ROOT / qa.run_path(0, C1, "TC-02", 1)).mkdir(parents=True)
        self.flow.evidence_report(RID, recover=True)
        capture = self.action()["delivery"]["capture"]
        self.assertEqual(capture["pilots"], ["TC-03"])
        self.assertEqual(capture["waiting"], {"TC-03": ["TC-04"]})
        self.assertEqual(capture["ready"], ["TC-03"])
        self.assertEqual(len(self.state()["evidence"]["runs"]), 2)

    def test_review_uses_last_qa_build_not_last_engineering_attempt(self):
        self.assertEqual(self.action()["quality"]["tasks"]["review"]["review_scope"]["mode"], "full")
        state = self.state()
        baseline = "a" * 40
        state.update(delivery_base=baseline, build_commit=C2,
                     qa_anchor={"revision": 0, "build": C1, "plan": state["evidence"]["plan"]["sha256"]},
                     delivery_risk={"build": C2, "base": "b" * 40, "changed": ["ui/button.py"],
                                    "qa_base": C1, "qa_changed": ["lib/filter.py", "ui/button.py"],
                                    "requirement_base": baseline,
                                    "requirement_changed": ["entry.py", "lib/filter.py", "ui/button.py"]},
                     impact_map={"modules": {"query": {"paths": ["lib/"], "data": ["album"]},
                                             "ui": {"paths": ["ui/"]}, "reader": {"paths": ["read/"], "data": ["album"]},
                                             "caller": {"paths": ["show/"], "depends_on": ["reader"]}}})
        prior = {"binding": {"build": C1}, "result": "failed"}
        state["quality"]["delivery"] = {"tasks": {"review": prior}}
        git = mock.Mock()
        scope = quality_tasks.review_scope(state, git)
        self.assertEqual((scope["mode"], scope["base"], scope["indirect"]), ("fix", C1, ["caller", "reader"]))
        self.assertEqual(scope["affected_paths"], ["lib/", "read/", "show/", "ui/"])
        state["delivery_risk"]["qa_changed"].append("lib/permission.py")
        expanded = quality_tasks.review_scope(state, git)
        self.assertEqual((expanded["mode"], expanded["base"]), ("full", baseline))
        self.assertIn("entry.py", expanded["changed"])
        git.changed_files.assert_not_called()
        state["delivery_risk"]["qa_base"] = baseline
        git.changed_files.return_value = None
        self.assertEqual(quality_tasks.review_scope(state, git)["mode"], "full")
        git.changed_files.assert_called_once_with(C1, C2)

    def test_protected_reviewer_cannot_claim_or_confirm_and_title_must_fit_ledger(self):
        s = self.state()
        s["evidence"]["plan"].update(planner="planner", scope_reviewer="blind")
        self.flow.save_state(RID, s)
        for key in ("R01", "acceptance"):
            with self.assertRaises(ValueError):
                live.check_worker(s, {"R01": {"red_line": "R01"}}, self.cycle, key, "blind")
        with self.assertRaisesRegex(flow.FlowError, "单行"):
            self.update("confirm", title="一\n二")
        self.update("confirm")
        with self.assertRaisesRegex(flow.FlowError, "隔离"):
            self.update("claim", executor="blind")

    def test_pause_during_material_preflight_stops_execution(self):
        with mock.patch("capture_pool.preflight", side_effect=lambda *args: self.update("confirm")), \
                mock.patch("qa_evidence.capture") as capture:
            result = self.flow.record_evidence(RID, "TC-01", build=C1, environment="临时目录",
                                               summary="准备执行", command=["unused"])
        capture.assert_not_called()
        self.assertEqual(result["status"], "unverified")
        self.assertIn("暂停", result["summary"])

    def test_immediate_dispatch_and_retest(self):
        self.update("report")
        self.assertFalse(self.action()["quality"]["live"]["repairs"])
        with self.assertRaisesRegex(flow.FlowError, "实时发现"):
            self.flow.revise(RID, "requirements", "重新验证")
        self.update("confirm")
        action = self.action()
        self.assertEqual(action["stage"], "verification")
        self.assertEqual(action["quality"]["live"]["repairs"][0]["id"], "BUG-01")
        self.assertEqual(action["quality"]["tasks"]["acceptance"]["paused_cases"], ["TC-01"])
        self.assertEqual(action["progress"]["runtime"]["live_findings"], {"confirmed": 1})
        self.assertNotIn("提前清理照片", str(action["progress"]))
        self.assertEqual(live.retest_cases(self.state()), {"TC-01"})
        with self.assertRaisesRegex(ValueError, "暂停"):
            live.check_case(self.state(), "TC-01", None, True)
        live.check_case(self.state(), "TC-01", "unverified", False)
        live.check_case(self.state(), "TC-02", None, True)
        self.assertFalse(self.advance("verification")[0])
        files = {**HAPPY["verification"], "quality/defects.md": DEFECT}
        ok, err, _ = self.advance("verification", "fail", files=files, collect=False, blocking_issues=[ISSUE],
                                  outcomes={"review": "failed"})
        self.assertTrue(ok, err)
        self.assertEqual(self.action()["quality"]["fix_ids"], ["BUG-01"])
        self.assertFalse(live.paused_cases(self.state()))
        self.assertTrue(self.advance("fix", commit=C2, fixes=[FIX])[0])
        self.assertEqual(self.action()["quality"]["retest_ids"], ["BUG-01"])
        self.assertFalse(self.advance("verification", commit=C2)[0])
        files = {**HAPPY["verification"], "quality/retest.md": RETEST}
        self.assertTrue(self.advance("verification", commit=C2, files=files, collect=False)[0])
        self.assertFalse(live.retest_cases(self.state()))

    def test_tamper_stale_and_wrong_claim_rejected(self):
        with self.assertRaisesRegex(flow.FlowError, "轮次"):
            self.update("report", round="old")
        with self.assertRaisesRegex(flow.FlowError, "用例"):
            self.update("report", cases=["TC-00"])
        self.update("confirm")
        with self.assertRaisesRegex(flow.FlowError, "隔离"):
            self.update("claim")
        with self.assertRaisesRegex(flow.FlowError, "覆盖"):
            self.update("dismiss", reason="无需处理")
        self.write(self.note, "改动证据")
        with self.assertRaisesRegex(flow.FlowError, "修改"):
            self.update("claim", executor="dev")
        ok, errors, _ = self.advance("verification")
        self.assertFalse(ok)
        self.assertIn("快照", str(errors))

    def test_report_dismissal_is_auditable(self):
        self.update("report")
        with self.assertRaisesRegex(flow.FlowError, "reason"):
            self.update("dismiss")
        self.update("dismiss", reason="选错同名样本，核对 ID 后已排除")
        self.assertFalse(live.busy(self.state()))
        self.assertTrue(self.advance("verification")[0])

    def second_task(self):
        state = self.state()
        state["evidence"]["plan"]["specialists"]["exploration"] = {"required": True, "reason": "跨日探索"}
        self.flow.save_state(RID, state)
        self.write(f"quality/live/{self.cycle}/BUG-02.md", f"BUG-02 跨日清理错误 P0 {C1} TC-01")

    def test_qa_receipt_and_repair_claims_reserve_executor(self):
        self.second_task()
        self.write("quality/exploratory-sessions.md", f"实际构建 {C1} 核对跨日边界")
        task = self.action()["quality"]["tasks"]["exploration"]
        flow.write_json(self.req / task["receipt"], dict(task["binding"], result="passed", isolation="isolated",
                                                       executor="explorer", summary="跨日与本地时区检查通过"))
        self.assertEqual(self.action()["quality"]["tasks"]["exploration"]["status"], "done")
        with self.assertRaisesRegex(flow.FlowError, "共用执行上下文"):
            self.update("confirm", executor="explorer")
        self.update("confirm")
        with self.assertRaisesRegex(flow.FlowError, "隔离"):
            self.update("claim", executor="explorer")

    def test_live_sessions_cannot_cross_specialties_or_reenter_qa_after_claim(self):
        self.second_task()
        self.update("activity", status="running")
        other = {"task": "exploration", "id": "BUG-02", "title": "跨日清理错误"}
        with self.assertRaisesRegex(flow.FlowError, "共用执行上下文"):
            self.update("report", **other)
        self.update("confirm")
        with self.assertRaisesRegex(flow.FlowError, "原专项"):
            self.update("confirm", id="BUG-03", executor="other-reviewer")
        with mock.patch.object(self.git, "create_workspace", create=True, return_value={"commit": C1}):
            self.update("claim", executor="early-dev")
        with self.assertRaisesRegex(flow.FlowError, "不能执行"):
            self.update("activity", **other, executor="early-dev", status="running")
        self.update("withdraw", reason="缺失依赖")
        with self.assertRaisesRegex(flow.FlowError, "不能执行"):
            self.update("confirm", **other, executor="early-dev")
        self.update("confirm", **other, executor="explorer")
        self.assertEqual(len(self.action()["quality"]["live"]["repairs"]), 2)

    def test_formal_failure_can_precede_candidate_completion(self):
        self.update("confirm")
        with mock.patch.object(self.git, "create_workspace", create=True, return_value={"commit": C1}):
            self.update("claim", executor="dev")
        files = {**HAPPY["verification"], "quality/defects.md": DEFECT}
        ok, errors, _ = self.advance("verification", "fail", files=files, blocking_issues=[ISSUE],
                                     outcomes={"review": "failed"})
        self.assertTrue(ok, errors)
        self.assertIn("BUG-01", self.action()["quality"]["early_repairs"])
        self.assertFalse(self.advance("fix", commit=C2, fixes=[FIX])[0])
        self.update("withdraw", reason="原工作树缺离线依赖，改为正式修复")
        self.assertNotIn("BUG-01", self.action()["quality"]["early_repairs"])
        self.assertTrue(self.advance("fix", commit=C2, fixes=[FIX])[0])
        self.assertEqual(self.action()["quality"]["retest_ids"], ["BUG-01"])

    def test_activity_times_and_recovery_no_executor_or_evidence_in_progress(self):
        times = ["2026-12-28T15:10:00+08:00", "2026-12-28T15:11:40+08:00"]
        with mock.patch.object(flow, "now_text", side_effect=times):
            self.update("activity", status="running")
            self.update("activity", status="waiting", resource="device", reason="保密样本")
        with self.assertRaisesRegex(flow.FlowError, "领取"):
            self.update("activity", status="running", executor="other")
        self.assertNotIn("review", self.action()["quality"]["ready"])
        state = self.state()
        state["history"] = [{"at": "2026-12-28T15:10:00+08:00", "result": "pass", "stage": "build-check"}]
        current = datetime.fromisoformat("2026-12-28T16:10:00+08:00")
        data = flow_reporting._runtime(state, self.action(), {"cases": 12, "missing": 6, "unreadable": 0,
                                                            "current": True}, current)
        self.assertEqual(data["remaining_capture_seconds"], 1800)
        self.assertEqual(data["tasks"]["review"]["running_seconds"], 100)
        self.assertEqual(data["tasks"]["review"]["waiting_seconds"], 3500)
        self.assertIn("断点", str(data["recovery"]))
        self.assertNotIn("保密样本", str(data))
        self.assertNotIn("review-session", str(data))

    def test_real_worktree_isolation_and_candidate_scope(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "app"
            root.mkdir()

            def git(folder, *command):
                return subprocess.check_output(["git", "-c", "user.name=qa", "-c", "user.email=test@example.org",
                                                *command], cwd=folder, text=True).strip()

            git(root, "init", "-q", "-b", f"artifact/{RID}")
            (root / "app.txt").write_text("v1", encoding="utf-8")
            git(root, "add", "app.txt")
            git(root, "commit", "-q", "-m", "v1")
            ops = flow.GitOps(root)
            state = self.state()
            state["build_commit"] = base = ops.head_commit()
            cycle = live.round_id(state)
            self.write(f"quality/live/{cycle}/BUG-01.md", f"BUG-01 提前清理照片 P0 {base} TC-01")

            def submit(action, **fields):
                live.submit(self.req, state, {**self.data, "action": action, "round": cycle, **fields},
                            ops, flow.now_text())

            submit("confirm")
            submit("claim", executor="dev")
            row = live.findings(state)["BUG-01"]
            folder = Path(row["workspace"]["root"])
            self.assertNotEqual(folder, root)
            self.assertTrue(live.busy(state))
            with self.assertRaisesRegex(ValueError, "候选"):
                live.integrate(state, [FIX])
            with self.assertRaisesRegex(ValueError, "新提交"):
                submit("candidate", executor="dev", commit=base, summary="保留原件")
            (folder / "app.txt").write_text("v2", encoding="utf-8")
            git(folder, "commit", "-qam", "v2")
            sha = git(folder, "rev-parse", "HEAD")
            submit("candidate", executor="dev", commit=sha, summary="保留原件")
            self.assertEqual(row["candidate"], sha)
            self.assertEqual(ops.head_commit(), base)
            self.assertEqual((root / "app.txt").read_text(encoding="utf-8"), "v1")
            self.assertEqual(live.paused_cases(state), {"TC-01"})
            with self.assertRaisesRegex(ValueError, "replacement_reason"):
                live.integrate(state, [FIX])
            live.integrate(state, [dict(FIX, from_commit=sha)])
            self.assertEqual(row["status"], "integrated")

    def test_coverage_distinguishes_inherited_from_current_execution(self):
        state = self.state()
        state["reuse"] = {"build": C1, "revision": 0, "cases": ["TC-01"],
                          "plan": state["evidence"]["plan"]["sha256"], "proofs": {"TC-01": "prior-record"}}
        summary = flow_reporting._coverage(self.req, state, 0, C1, True, [])
        self.assertEqual((summary["inherited"], summary["missing"]), (0, 1))
        state["reuse"]["signatures"] = {"TC-01": capture_pool.signature(self.root, {}, "TC-01")}
        summary = flow_reporting._coverage(self.req, state, 0, C1, True, [])
        self.assertEqual((summary["inherited"], summary["missing"], summary["cases"]), (1, 0, 0))
        self.flow.record_evidence(RID, "TC-01", build=C1, environment="测试环境", summary="核对清理前后",
                                  status="passed", **self.sample_evidence())
        state["evidence"] = self.state()["evidence"]
        summary = flow_reporting._coverage(self.req, state, 0, C1, True, [])
        self.assertEqual((summary["inherited"], summary["missing"], summary["cases"]), (0, 0, 1))
