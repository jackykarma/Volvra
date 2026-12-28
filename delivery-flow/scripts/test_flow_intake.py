"""需求准备和修订期间的范围核对。"""
import json
import sys
import unittest

import flow_intake
from test_flow import RID, FlowCase, flow


NOW = "2026-12-28T08:00:00+08:00"


class IntakeTests(unittest.TestCase):
    def setUp(self):
        self.state = {"requirement_id": "REQ-20261228-demo-1", "mode": "auto", "status": "preparing",
                      "stage": "entry", "revision": 0}

    def record(self, key, decision, actor="human"):
        flow_intake.record(self.state, key, decision, actor, NOW)

    def test_control_list_is_local_to_the_requirement_and_does_not_preapprove_profile(self):
        other = {**self.state, "requirement_id": "REQ-20261228-other-2"}
        self.record("emulator", "仅允许在测试模拟器安装和运行调试包")
        result = flow_intake.brief(self.state)
        self.assertIn("checklist", result)
        self.assertNotIn("performance-device", result["checklist"])
        self.assertIn("真机优先", result["device_policy"])
        self.assertIn("product-scope", result["checklist"])
        self.assertNotIn("profile-activation", result["checklist"])
        self.assertIn("画像", str(result["reserved"]))
        self.assertIn("发布", str(result["reserved"]))
        self.assertNotIn("emulator", result["checklist"])
        self.assertEqual(result["effective"]["emulator"], self.state["intake"][0])
        self.assertEqual(flow_intake.brief(other)["effective"], {})
        self.assertNotIn("intake", other)

    def test_idempotent_replay_and_revocation_keep_both_decisions(self):
        self.record("emulator", " 仅允许安装测试包 ")
        self.record("emulator", "仅允许安装测试包")
        self.state.update(stage="verification", status="paused", revision=1)
        self.record("emulator", "撤销安装权限")
        self.assertEqual(len(self.state.get("intake", [])), 2)
        item = flow_intake.brief(self.state)["effective"]["emulator"]
        self.assertEqual(item, {"key": "emulator", "decision": "撤销安装权限", "actor": "human",
                                "revision": 1, "stage": "verification", "status": "paused", "at": NOW})
        self.assertEqual(self.state["intake"][0]["revision"], 0)

    def test_auto_assumption_never_overrides_human_or_grants_permissions(self):
        self.record("product-scope", "默认只处理本地样本", "auto")
        self.record("product-scope", "只处理空列表")
        for key in ("product-scope", "profile-activation", "performance-device", "emulator", "tools", "local-commit"):
            with self.subTest(key=key), self.assertRaises(ValueError):
                self.record(key, "允许", "auto")
        self.assertEqual(len(self.state["intake"]), 2)
        self.assertEqual(flow_intake.brief(self.state)["effective"]["product-scope"]["actor"], "human")

    def test_invalid_or_private_inputs_leave_no_trace(self):
        for value in (" ", "a\nb", "password=sample", "测试令牌：sample", "test@example.invalid",
                      "https://example.invalid/?code=sample", "C:\\Users\\Example\\device.txt", None):
            with self.subTest(value=value), self.assertRaises(ValueError):
                self.record("tools", value)
        with self.assertRaises(ValueError):
            self.record("publish", "允许")
        with self.assertRaises(ValueError):
            self.record("emulator", "允许", "script")
        for status in ("aborted", "awaiting-decision"):
            self.state["status"] = status
            with self.assertRaises(ValueError):
                self.record("emulator", "允许")
        self.assertNotIn("intake", self.state)


class IntakeFlowTests(FlowCase):
    def test_cli_record_is_preserved_on_start_and_revise_without_changing_pause(self):
        self.flow.prepare(RID, auto=True)
        self.assertNotIn("emulator", self.action()["intake"]["checklist"])
        self.assertNotIn("performance-device", self.action()["intake"]["checklist"])
        summary = self.root / "范围.txt"
        summary.write_text("仅允许模拟器安装测试包，不允许录屏。", encoding="utf-8-sig")
        result = self.run_command(sys.executable, str(flow.SCRIPT_DIR / "flow.py"), "intake", RID,
                                  "--key", "emulator", "--decision", str(summary))
        self.assertNotIn("emulator", json.loads(result)["checklist"])
        self.start()
        self.assertEqual(self.action()["intake"]["effective"]["emulator"]["status"], "preparing")
        self.flow.pause(RID, "核对测试包")
        self.flow.intake(RID, "emulator", "撤销测试包安装和运行授权")
        self.assertEqual(self.action()["action"], "paused")
        self.flow.resume(RID, "")
        self.flow.revise(RID, "requirements", "调整本地测试范围")
        intake = self.action()["intake"]
        self.assertEqual(intake["effective"]["emulator"]["decision"], "撤销测试包安装和运行授权")
        self.assertNotIn("emulator", intake["checklist"])
        self.assertEqual(self.flow.metrics(RID)["human_decisions_recorded"], 2)
        self.assertNotIn("撤销测试包", self.flow.report(RID))

    def test_record_does_not_approve_semi_confirmation_or_activate_profile(self):
        self.flow.prepare(RID)
        self.flow.intake(RID, "profile-activation", "拒绝当前版本，要求补验")
        self.assertEqual(self.flow.start(RID, False, False), [])
        self.assertEqual(self.action()["pause"]["kind"], "requirements")
        self.assertEqual(self.state()["confirmations"], {})
        self.assertEqual(self.action()["intake"]["checklist"], {})
        with self.assertRaises(flow.FlowError):
            self.flow.intake(RID, "profile-activation", "自动批准", actor="auto")
        self.assertEqual(len(self.state()["intake"]), 1)
