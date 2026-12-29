"""在隔离项目内模拟真机断开和接入，核对补测前后的验证、验收与准出。"""
from contextlib import nullcontext
from unittest.mock import patch

import qa_evidence as qa
from test_flow import C1, C2, HAPPY, RID, FlowCase, flow


class RetestFlowTest(FlowCase):
    def setUp(self):
        super().setUp()
        probe = patch("capture_pool.select", side_effect=ValueError("没有可用测试真机"))
        self.probe = probe.start()
        self.addCleanup(probe.stop)
        self.start_legacy()
        self.finish("tech-design", tech_grade="light")
        plan = dict(HAPPY["test-planning"])
        plan[qa.PLAN] += """
### TC-02 设备重新通电后执行清理
- 追溯：4.1.1
- 取证：data
- 优先级：P1
- 前置条件与数据构造：测试设备关机期间一张照片到期
- 步骤：开机后查询文件和媒体索引
- 预期结果（应发生）：仅移除到期照片和记录
- 预期结果（不应发生）：不重复执行清理
"""
        self.finish("test-planning", files=plan)
        self.finish("test-case-review")
        self.finish("implementation")
        state = self.state()
        state["delivery_version"] = 6
        self.flow.save_state(RID, state)
        self.flow.record_evidence(RID, "TC-02", build=C1, environment="隔离设备",
                                  summary="缺少可重启的测试真机", status="unverified", wait_for="physical")

    def finish(self, stage, verdict="pass", **kwargs):
        ok, errors, _ = self.advance(stage, verdict, **kwargs)
        self.assertTrue(ok, errors)

    def connect(self):
        self.probe.side_effect = None
        self.probe.return_value = nullcontext(("test-phone", "physical"))

    def no_go(self):
        self.finish("verification")
        self.finish("product-acceptance")
        self.finish("quality-review")
        self.finish("release-gate", "fail", files={qa.RELEASE: "准出建议：建议不放行\n绑定 {c7}\n{results}"})

    def assert_cannot_resume(self):
        prior = self.state()
        self.assertFalse(self.action()["retests"]["can_resume"])
        with self.assertRaises(flow.FlowError):
            self.flow.resume_retests(RID)
        self.assertEqual(self.state(), prior)

    def test_waiting_does_not_block_other_cases_or_later_stages(self):
        action = self.action()
        self.assertEqual(action["retests"]["ready"], [])
        self.assertEqual(action["delivery"]["capture"]["ready"], ["TC-01"])
        self.finish("verification")
        self.assert_cannot_resume()
        self.finish("product-acceptance")
        self.finish("quality-review")
        self.assertEqual(self.action()["stage"], "release-gate")
        ok, errors, _ = self.advance("release-gate")
        self.assertFalse(ok)
        self.assertIn("未验证", str(errors))

    def test_only_one_retest_queued_and_no_unrelated_case_waits(self):
        self.flow.record_evidence(RID, "TC-02", build=C1, environment="仍无真机",
                                  summary="等待开机", status="unverified", wait_for="physical")
        self.connect()
        for _ in range(2):
            action = self.action()
            self.assertEqual(action["delivery"]["test_batches"]["retest"], ["TC-02"])
            self.assertCountEqual(action["delivery"]["capture"]["ready"], ["TC-01", "TC-02"])
            self.assertNotIn("TC-02", action["quality"].get("recovery_queue", {}))
        row, = self.flow.retests(RID)["items"]
        self.assertEqual((row["case"], row["reason"]), ("TC-02", "等待开机"))
        self.assertIn("run-001", row["first"])
        self.assertIn("run-002", row["latest"])
        self.assertEqual(len(self.state()["evidence"]["runs"]), 2)
        self.assertIn("补测台账", flow.read_text(self.req / "flow/progress.md"))
        self.assertIn("待补测 1 项", self.flow.report(RID))

    def test_performance_requeued_only_when_assets_and_target_are_available(self):
        state = self.state()
        # TC-01 未执行，模拟其规划已固定真机性能条件。TC-02 仍独立等待目标设备。
        state["evidence"]["plan"]["cases"][0]["performance"] = dict(
            metric="startup", unit="ms", environment="physical", samples=2, op="<=", target=500)
        state["case_assets"] = {"TC-01": {"scripts": ["measure.py"]}}
        self.flow.save_state(RID, state)
        result = self.flow.record_evidence(RID, "TC-01", build=C1, environment="只有模拟器",
                                           summary="等待真机采集首屏耗时", status="unverified")
        self.assertEqual(result["wait_for"], "physical")
        self.connect()
        action = self.action()
        self.assertIn("脚本", action["retests"]["waiting"]["TC-01"])
        self.assertEqual(action["delivery"]["test_batches"]["retest"], ["TC-02"])
        (self.root / "measure.py").write_bytes(b"raise RuntimeError('never run')")
        self.probe.reset_mock()
        action = self.action()
        self.assertEqual(self.probe.call_count, 1)
        self.assertCountEqual(action["delivery"]["capture"]["ready"], ["TC-01", "TC-02"])
        self.assertEqual(action["progress"]["coverage"]["unverified"], 2)
        with self.assertRaisesRegex(flow.FlowError, "性能达标"):
            self.flow.record_evidence(RID, "TC-01", build=C1, environment="手动记录", status="passed",
                                      summary="测量结果", **self.sample_evidence())

    def test_cli_returns_pending_and_includes_newly_ready_assets_in_next(self):
        self.write("flow/capture.json", '{"cases":{"TC-01":{"scripts":["probe.py"]}}}')
        parser = flow.build_parser()
        with patch.object(flow, "print_json") as output:
            result = flow.dispatch(self.flow, parser.parse_args([
                "evidence", RID, "TC-01", "--build", C1, "--environment", "本机", "--summary", "等脚本",
                "--status", "unverified", "--wait-for", "resources"]))
            self.assertEqual(result, 1)
            self.assertEqual(flow.dispatch(self.flow, parser.parse_args(["retests", RID])), 0)
            self.assertIn("TC-01", output.call_args.args[0]["waiting"])
        (self.root / "probe.py").write_bytes(b"pass")
        self.assertEqual(self.action()["delivery"]["capture"]["ready"], ["TC-01"])

    def test_projection_rebuilds_and_does_not_authorize_retest(self):
        path = self.req / "quality/retest-ledger.json"
        flow.write_json(path, {"items": [{"case": "TC-02", "status": "passed"}]})
        self.assertEqual(self.action()["retests"]["ready"], [])
        self.assertEqual(flow.load_json(path)["items"][0]["status"], "pending")
        path.unlink()
        self.assertEqual(self.flow.retests(RID)["items"], flow.load_json(path)["items"])
        path.unlink()
        path.mkdir()
        action = self.action()
        self.assertIn("warning", action["retests"])
        self.assertEqual(action["delivery"]["capture"]["ready"], ["TC-01"])

    def test_damaged_record_or_unfinished_run_never_replays(self):
        self.connect()
        root = self.req / qa.ROOT
        folder = root / qa.run_path(0, C1, "TC-02", 2)
        folder.mkdir()
        self.assertEqual(self.action()["retests"]["ready"], [])
        self.flow.evidence_report(RID, recover=True)
        self.assertEqual(self.action()["retests"]["conditions"]["TC-02"], "manual")
        (folder / "interrupted.json").write_bytes(b"{}")
        action = self.action()
        self.assertEqual(action["retests"]["ready"], [])
        self.assertEqual(action["quality"]["recovery_queue"]["TC-02"]["kind"], "restore")
        self.probe.assert_not_called()

    def test_older_import_and_missing_ledger_rebuilt_from_evidence(self):
        state = self.state()
        del state["retest_ledger"]
        index = state["evidence"]["runs"]
        rel, = index
        path = self.req / qa.ROOT / rel
        record = flow.load_json(path)
        del record["wait_for"]
        flow.write_json(path, record)
        index[rel] = qa.digest(path)
        self.flow.save_state(RID, state)
        (self.req / "quality/retest-ledger.json").unlink()
        self.flow.test_policy(RID, dict(scope="重启清理", rule="physical-only", actor="human",
                                        cases=["TC-02"], reason="仅用测试真机"))
        action = self.action()
        self.assertEqual(action["delivery"]["capture"]["ready"], ["TC-01"])
        self.assertEqual(flow.load_json(self.req / action["retests"]["ledger"])["items"][0]["case"], "TC-02")
        self.connect()
        self.assertEqual(self.action()["retests"]["ready"], ["TC-02"])

    def test_failure_and_unstable_keep_precedence_over_missing_environment(self):
        self.connect()
        for status, expected in (("failed", "failed"), ("unverified", "failed"), ("passed", "unstable")):
            assets = ({"wait_for": "physical"} if status == "unverified"
                      else self.sample_evidence(failed=status == "failed"))
            self.flow.record_evidence(RID, "TC-02", build=C1, environment="隔离环境",
                                      summary="重启测试", status=status, **assets)
            self.assertEqual(self.action()["retests"]["ready"], [])
            self.assertEqual(self.flow.retests(RID)["items"][0]["status"], expected)
        self.probe.assert_not_called()

    def test_replanning_build_and_revision_archive_old_requests(self):
        self.connect()
        state = self.state()
        for field, update in (("revision", 1), ("build_commit", C2),
                              ("evidence", dict(state["evidence"], replan_after=1))):
            self.flow.save_state(RID, {**state, field: update})
            result = self.flow.retests(RID)
            self.assertEqual(result["items"][0]["status"], "superseded")
            self.assertEqual(result["ready"], [])
        self.probe.assert_not_called()

    def test_target_app_must_be_foreground_before_requeue(self):
        with patch("project_tools.find_external", return_value="adb"), \
                patch("android_device.select_device", side_effect=ValueError("应用不在前台")), \
                patch("qa_evidence.capture") as capture:
            self.flow.record_evidence(RID, "TC-02", build=C1, environment="测试设备",
                                      summary="核查索引", package="org.test", command=["check"])
            capture.assert_not_called()
        self.assertIn("前台", self.action()["retests"]["waiting"]["TC-02"])
        self.assertEqual(self.probe.call_args.kwargs["package"], "org.test")
        self.connect()
        self.assertEqual(self.action()["retests"]["ready"], ["TC-02"])

    def test_phone_disappears_after_probe_and_emulator_cannot_close_gap(self):
        self.connect()
        self.assertIn("TC-02", self.action()["retests"]["ready"])
        args = dict(build=C1, environment="测试设备", summary="重启清理")
        with self.assertRaisesRegex(flow.FlowError, "设备"):
            self.flow.record_evidence(RID, "TC-02", **args, status="passed", **self.sample_evidence())
        with patch("project_tools.find_external", return_value="adb"), \
                patch("android_device.select_device", side_effect=ValueError("仅有模拟器")) as choose, \
                patch("qa_evidence.capture") as capture:
            result = self.flow.record_evidence(RID, "TC-02", **args, package="org.test", command=["check"])
            self.assertEqual(choose.call_args.kwargs["kind"], "physical")
            self.assertEqual((result["case_status"], result["wait_for"]), ("unverified", "physical"))
            capture.assert_not_called()

    def test_interruption_after_start_keeps_shared_environment_protection(self):
        with patch("device_leases.tempfile.gettempdir", return_value=str(self.root)), \
                patch("project_tools.find_external", return_value="adb"), \
                patch("android_device.select_device", return_value=("phone", "physical")), \
                patch("qa_evidence.capture", side_effect=ValueError("ADB 断开")):
            result = self.flow.record_evidence(RID, "TC-02", build=C1, environment="隔离测试环境",
                                               summary="重启清理", package="org.test", command=["check"])
        self.assertEqual(result["wait_for"], "manual")
        self.connect()
        action = self.action()
        self.assertFalse(action["retests"]["ready"])
        self.assertEqual(action["delivery"]["capture"]["blocked"]["TC-02"]["cases"], ["TC-01"])
        self.flow.record_evidence(RID, "TC-02", build=C1, environment="设备未恢复",
                                  summary="新登记仍无设备", status="unverified", wait_for="physical")
        action = self.action()
        self.assertFalse(action["retests"]["ready"])
        self.assertEqual(action["delivery"]["capture"]["blocked"]["TC-02"]["cases"], ["TC-01"])

    def test_recheck_availability_and_respect_pause_and_defer(self):
        self.finish("verification")
        self.connect()
        self.assertTrue(self.action()["retests"]["can_resume"])
        self.probe.side_effect = ValueError("设备已离线")
        with self.assertRaises(flow.FlowError):
            self.flow.resume_retests(RID)
        self.assertEqual(self.state()["stage"], "product-acceptance")
        self.connect()
        self.git.head = C2
        self.assert_cannot_resume()
        self.git.head = C1
        self.flow.pause(RID, "暂停设备操作")
        self.assert_cannot_resume()
        self.flow.resume(RID, "恢复测试")
        self.flow.test_policy(RID, dict(actor="human", rule="defer", scope="开机清理", cases=["TC-02"],
                                        reason="用户要求延期"))
        self.assert_cannot_resume()

    def test_same_gap_does_not_reopen_a_second_time_without_new_evidence(self):
        self.finish("verification")
        self.connect()
        self.flow.resume_retests(RID)
        self.assertEqual(self.action()["stage"], "verification")
        self.finish("verification", collect=False)
        self.assertEqual(self.action()["stage"], "product-acceptance")
        self.assert_cannot_resume()

    def test_repeated_pre_start_disconnects_stop_probing_and_reopening(self):
        self.finish("verification")
        self.connect()
        for index in range(2):
            self.flow.resume_retests(RID)
            self.assertEqual(self.action()["delivery"]["capture"]["ready"], ["TC-02"])
            with patch("project_tools.find_external", return_value="adb"), \
                    patch("android_device.select_device", side_effect=ValueError("设备已离线")), \
                    patch("qa_evidence.capture") as capture:
                row = self.flow.record_evidence(RID, "TC-02", build=C1, environment="模拟设备",
                                                summary=f"第 {index+1} 次尝试", package="org.test",
                                                command=["check"])
                self.assertEqual((row["case_status"], row["wait_for"]), ("unverified", "physical"))
                capture.assert_not_called()
            if index == 1:
                self.probe.reset_mock()
                for _ in range(2):
                    action = self.action()
                    self.assertFalse(action["delivery"]["capture"]["ready"])
                    self.assertFalse(action["retests"]["ready"])
                    self.flow.evidence_report(RID, recover=True)
                self.probe.assert_not_called()
            self.finish("verification", collect=False)
        self.assert_cannot_resume()
        queue = self.flow.retests(RID)
        self.assertEqual(queue["confirmable"], ["TC-02"])
        self.assertIn("--confirm-ready", queue["waiting"]["TC-02"])
        self.assertEqual(queue["unstarted"]["TC-02"], 3)
        self.probe.assert_not_called()
        self.assertEqual(self.state()["runs"]["verification"], 3)
        for cases in (["TC-01"], ["TC-02", "TC-02"], ["TC-02", "TC-99"]):
            with self.assertRaises(flow.FlowError):
                self.flow.retests(RID, resume=True, confirmed=cases)
        self.probe.side_effect = ValueError("尚未连接")
        with self.assertRaisesRegex(flow.FlowError, "真机"):
            self.flow.retests(RID, resume=True, confirmed=["TC-02"])
        self.connect()
        self.flow.retests(RID, resume=True, confirmed=["TC-02"])
        self.assertEqual(self.action()["delivery"]["capture"]["ready"], ["TC-02"])
        self.finish("verification", collect=False)
        self.assert_cannot_resume()

    def test_manual_recovery_is_explicit_and_does_not_override_policy(self):
        self.flow.record_evidence(RID, "TC-01", build=C1, environment="外部环境",
                                  summary="尚未操作", status="unverified", wait_for="manual")
        self.finish("verification", collect=False)
        self.assert_cannot_resume()
        self.assertIn("TC-01", self.flow.retests(RID)["confirmable"])
        self.flow.test_policy(RID, dict(actor="human", rule="defer", scope="清理", cases=["TC-01"],
                                        reason="用户要求延期"))
        self.connect()
        with self.assertRaises(flow.FlowError):
            self.flow.retests(RID, resume=True, confirmed=["TC-01"])
        self.assertEqual(self.state()["stage"], "product-acceptance")
        self.flow.test_policy(RID, dict(actor="human", rule="clear", scope="清理", reason="用户同意恢复"))
        self.flow.retests(RID, resume=True, confirmed=["TC-01"])
        self.assertCountEqual(self.action()["delivery"]["capture"]["ready"], ["TC-01", "TC-02"])
        self.flow.record_evidence(RID, "TC-01", build=C1, environment="外部环境", summary="完成回读",
                                  status="passed", **self.sample_evidence())
        self.assertEqual(self.action()["delivery"]["capture"]["ready"], ["TC-02"])

    def test_backoff_is_rebuilt_per_condition_and_allows_actual_results(self):
        for i in range(3):
            self.flow.record_evidence(RID, "TC-01", build=C1, environment="合成测试账户",
                                      summary=f"缺少脚本 {i}", status="unverified", wait_for="resources")
        state = self.state()
        del state["retest_ledger"]
        self.flow.save_state(RID, state)
        self.assertEqual(self.flow.retests(RID)["unstarted"]["TC-01"], 3)
        self.flow.record_evidence(RID, "TC-01", build=C1, environment="合成测试账户",
                                  summary="需要设备", status="unverified", wait_for="device")
        self.connect()
        self.assertIn("TC-01", self.action()["retests"]["ready"])
        self.flow.record_evidence(RID, "TC-01", build=C1, environment="合成测试账户",
                                  summary="脚本仍缺失", status="unverified", wait_for="resources")
        self.assertNotIn("TC-01", self.action()["retests"]["ready"])
        self.assertEqual(self.flow.retests(RID)["unstarted"]["TC-01"], 4)
        row = self.flow.record_evidence(RID, "TC-01", build=C1, environment="合成测试账户",
                                        summary="补交实测结果", status="passed", **self.sample_evidence())
        self.assertEqual(row["case_status"], "passed")
        self.assertNotIn("TC-01", self.action()["retests"]["waiting"])

    def test_partial_evidence_cannot_be_relabelled_and_supplement_never_replays(self):
        args = dict(build=C1, environment="隔离环境", summary="操作后回读中断")
        self.flow.record_evidence(RID, "TC-01", **args, status="unverified", log=self.sample_evidence()["log"])
        self.flow.record_evidence(RID, "TC-01", **args, status="unverified", wait_for="device")
        self.finish("verification", collect=False)
        self.connect()
        queue = self.flow.retests(RID)
        self.assertNotIn("TC-01", queue["ready"])
        self.assertIn("TC-01", queue["supplementable"])
        with self.assertRaises(flow.FlowError):
            self.flow.retests(RID, resume=True, confirmed=["TC-01"])
        self.probe.side_effect = ValueError("没有真机")
        self.flow.retests(RID, resume=True, supplement=["TC-01"])
        self.assertEqual(self.action()["stage"], "verification")
        self.assertFalse(self.action()["delivery"]["capture"]["ready"])
        self.finish("verification", collect=False)
        self.assert_cannot_resume()
        # 另一条用例恢复时，仍不能把上一轮待补交的原件当成可重做的操作。
        self.connect()
        self.flow.resume_retests(RID)
        with patch("qa_evidence.capture") as capture, self.assertRaises(flow.FlowError):
            self.flow.record_evidence(RID, "TC-01", **args, command=["dangerous"])
        capture.assert_not_called()
        row = self.flow.record_evidence(RID, "TC-01", **args, status="passed", **self.sample_evidence())
        self.assertEqual(row["case_status"], "passed")

    def test_manual_confirmation_rechecks_earlier_device_and_package_after_rebuilding_ledger(self):
        with patch("project_tools.find_external", return_value="adb"), \
                patch("android_device.select_device", side_effect=ValueError("设备离线")):
            self.flow.record_evidence(RID, "TC-02", build=C1, environment="真机",
                                      summary="等前台应用", package="org.test", command=["check"])
        self.flow.record_evidence(RID, "TC-02", build=C1, environment="真机",
                                  summary="另行核实", status="unverified", wait_for="manual")
        state = self.state()
        del state["retest_ledger"]
        self.flow.save_state(RID, state)
        self.finish("verification")
        self.connect()
        self.flow.retests(RID, resume=True, confirmed=["TC-02"])
        self.assertEqual(self.probe.call_args.kwargs["package"], "org.test")
        self.assertEqual(self.probe.call_args.args[2]["devices"], "physical")
        self.assertEqual(self.action()["delivery"]["capture"]["ready"], ["TC-02"])

    def test_cli_combines_confirmation_and_import_only_and_honours_pause(self):
        self.flow.record_evidence(RID, "TC-01", build=C1, environment="外部环境",
                                  summary="已执行", status="unverified", log=self.sample_evidence()["log"])
        self.flow.record_evidence(RID, "TC-02", build=C1, environment="隔离设备",
                                  summary="待核实", status="unverified", wait_for="manual")
        self.finish("verification", collect=False)
        self.connect()
        parser = flow.build_parser()
        options = ["--confirm-ready", "TC-02", "--supplement", "TC-01"]
        with self.assertRaisesRegex(flow.FlowError, "--resume"):
            flow.dispatch(self.flow, parser.parse_args(["retests", RID, *options]))
        resume = parser.parse_args(["retests", RID, "--resume", *options])
        self.flow.pause(RID, "确认环境")
        with self.assertRaises(flow.FlowError):
            flow.dispatch(self.flow, resume)
        self.flow.resume(RID, "已确认")
        with patch.object(flow, "print_json") as output:
            self.assertEqual(flow.dispatch(self.flow, resume), 0)
        action = output.call_args.args[0]
        self.assertEqual(action["stage"], "verification")
        self.assertEqual(action["retests"]["ready"], ["TC-02"])
        self.assertEqual(action["delivery"]["capture"]["ready"], ["TC-02"])

    def test_pending_receipt_takes_precedence_over_reopening(self):
        self.finish("verification")
        self.connect()
        action = self.action()
        self.write(action["receipt"], '{"stage":"product-acceptance"}')
        self.assertFalse(self.action()["retests"]["can_resume"])
        prior = self.state()
        with self.assertRaises(flow.FlowError):
            self.flow.resume_retests(RID)
        self.assertEqual(self.state(), prior)
        self.assertEqual(flow.load_json(self.req / action["receipt"]), {"stage": "product-acceptance"})

    def test_new_restriction_during_probe_is_preserved(self):
        self.finish("verification")

        def defer_during_probe(*args, **kwargs):
            self.flow.test_policy(RID, dict(actor="human", rule="defer", scope="开机清理", cases=["TC-02"],
                                            reason="暂缓设备测试"))
            return nullcontext(("test-phone", "physical"))

        self.probe.side_effect = defer_during_probe
        with self.assertRaises(flow.FlowError):
            self.flow.resume_retests(RID)
        self.assertEqual(self.state()["stage"], "product-acceptance")
        self.assertEqual(self.state()["test_policies"][-1]["rule"], "defer")

    def test_same_build_retest_keeps_other_proofs_and_repeats_release(self):
        self.no_go()
        prior = self.state()
        self.connect()
        action = self.action()
        self.assertEqual(action["stage"], "knowledge-capture")
        self.assertEqual(action["retests"]["ready"], ["TC-02"])
        self.assertTrue(action["retests"]["can_resume"])
        ledger = self.req / action["retests"]["ledger"]
        first, = flow.load_json(ledger)["items"]
        self.assertEqual((first["case"], first["status"]), ("TC-02", "pending"))
        self.flow.resume_retests(RID)
        action = self.action()
        self.assertEqual((action["stage"], action["build_commit"]), ("verification", C1))
        self.assertEqual(action["revision"], prior["revision"])
        self.assertNotEqual(action["quality"]["round"], prior["quality"]["delivery"]["round"])
        self.assertEqual(action["delivery"]["capture"]["ready"], ["TC-02"])
        self.assertEqual(self.state()["evidence"]["runs"], prior["evidence"]["runs"])
        self.assertFalse(set(self.state()["completed"]) &
                         {"verification", "product-acceptance", "quality-review", "release-gate"})
        with self.assertRaises(flow.FlowError):
            self.flow.complete(RID, "verification", revision=prior["revision"], attempt=prior["runs"]["verification"])
        self.assertEqual(self.state()["stage"], "verification")

        def capture(folder, command, *, device, **kwargs):
            device.kind = device.required_kind
            (folder / "execution.log").write_bytes(b"boot cleanup")
            (folder / "readback.json").write_bytes(b'{"expected":[2],"actual":[2]}')
            return 0

        with patch("device_leases.tempfile.gettempdir", return_value=str(self.root)), \
                patch("project_tools.find_external", return_value="adb"), \
                patch("android_device.select_device", return_value=("test-phone", "physical")), \
                patch("qa_evidence.capture", capture):
            result = self.flow.record_evidence(RID, "TC-02", build=C1, environment="测试真机",
                                               summary="开机清理后核对索引", package="org.test", command=["check"])
        self.assertEqual((result["case_status"], result["device_kind"]), ("passed", "physical"))
        self.assertEqual(self.action()["retests"]["ready"], [])
        resolved, = flow.load_json(ledger)["items"]
        self.assertEqual((resolved["id"], resolved["status"]), (first["id"], "passed"))
        self.assertNotEqual(resolved["latest"], first["latest"])
        self.finish("verification", collect=False)
        for stage in ("product-acceptance", "quality-review", "release-gate", "knowledge-capture"):
            self.finish(stage)
        final = self.state()
        self.assertEqual(final["status"], "awaiting-decision")
        self.assertEqual(final["runs"]["release-gate"], 2)
        self.assertEqual(len(final["evidence"]["runs"]), 3)
        self.assertLess(prior["evidence"]["runs"].items(), final["evidence"]["runs"].items())

    def test_terminal_recommendation_stays_immutable_after_device_returns(self):
        self.no_go()
        self.finish("knowledge-capture")
        self.assertEqual(self.state()["status"], "awaiting-decision")
        self.connect()
        self.assert_cannot_resume()
