"""入口授权暂停只登记流程状态。本人明确确认原范围后仍需分流和入口检查。"""
import json
import sys

from test_flow import FlowCase, RID, flow
from test_routed_flow import CHANGE, facts


GRANT = dict(approver="settings-owner", scope="仅替换帮助按钮的标题", approved=True, evidence="设置负责人书面确认本次文案")


class EntryAuthorizationTest(FlowCase):
    def test_entry_question_is_not_an_authorization_or_an_early_start(self):
        self.flow.prepare(RID, auto=True, routing_data=facts(existing=False))
        paused = self.flow.pause(RID, "等待负责人核对画像", waiting=True)
        self.assertEqual(self.flow.pause(RID, "等待负责人核对画像", waiting=True), paused)
        action = self.action()
        self.assertEqual(action["continuation"], "await-decision")
        self.assertFalse(paused["dispatch_budget"]["active"])
        self.assertFalse(action["budget"]["reasons"])
        self.assertTrue(action["progress"]["needs_user"])
        self.assertIn("入口正在等待", str(self.flow.preflight(RID)))
        for attempt in (lambda: self.flow.start(RID, False, False),
                        lambda: self.flow.revise(RID, "requirements", "偷跑"),
                        lambda: self.flow.pause(RID, "别的问题", waiting=True),
                        lambda: self.flow.pause(RID, "待授权", waiting=True, approver="人", scope="项目"),
                        lambda: self.flow.resume(RID, "已同意", "authorization"),
                        lambda: self.flow.resume(RID, "", "entry-answer"),
                        lambda: self.flow.resume(RID, "未脱敏 https://example.invalid", "entry-answer")):
            with self.assertRaises(flow.FlowError):
                attempt()
        self.assertEqual(self.state(), paused)
        result = self.flow.resume(RID, "按负责人答复继续核实", "entry-answer")
        self.assertEqual(result["status"], "preparing")
        self.assertTrue(result["dispatch_budget"]["active"])
        self.assertNotIn("authorization", result)
        self.assertNotIn("intake", result)
        self.assertFalse(result["confirmations"])
        self.assertEqual(self.action()["action"], "prepare")

    def test_waiting_cli_and_explicit_authorization_are_separate(self):
        self.hold()
        with self.assertRaises(flow.FlowError):
            self.flow.pause(RID, "等画像", waiting=True)
        self.flow.resume(RID, json.dumps(GRANT), "authorization")
        self.flow.prepare(RID, routing_data=facts())
        grant = self.state()["authorization"]
        command = (sys.executable, "-B", flow.SCRIPT_DIR / "flow.py")
        action = json.loads(self.run_command(*command, "pause", RID, "--waiting", "--reason", "等答复"))
        self.assertEqual(action["pause"]["kind"], "entry-answer")
        path = self.root / "decision.txt"
        path.write_text("继续准备\n", encoding="utf8")
        result = json.loads(self.run_command(*command, "resume", RID, "--confirm", "entry-answer", "--decision", path))
        self.assertEqual(result["action"], "prepare")
        self.assertEqual(self.state()["authorization"], grant)

    def setUp(self):
        super().setUp()
        self.flow = flow.Flow(self.root, flow.load_json(flow.DEFAULT_CONFIG), self.git)
        self.write("sources/request.md", GRANT["scope"])
        (self.root / "settings.py").write_text("label = 'help'", encoding="utf-8")

    def hold(self, **options):
        return self.flow.pause(RID, "运营无权代为确认", approver=GRANT["approver"], scope=GRANT["scope"], **options)

    def test_cli_before_routing_no_setup_or_side_effect(self):
        rid = "REQ-20261230-template-title-1"
        path = self.root / "template.json"
        path.write_bytes(b'{"title":"original"}')
        command = (sys.executable, "-B", flow.SCRIPT_DIR / "flow.py")
        result = json.loads(self.run_command(*command, "pause", rid, "--approver", GRANT["approver"],
                                             "--reason", "缺少授权", "--scope", GRANT["scope"], "--auto"))
        self.assertEqual((result["status"], result["stage"], result["continuation"]),
                         ("paused", "entry", "await-decision"))
        self.assertEqual(result["pause"]["kind"], "authorization")
        self.assertEqual(result["recovery"]["runnable"], [])
        self.assertTrue(result["progress"]["needs_user"])
        self.assertFalse({"owner", "project_setup", "routing", "skills"} & result.keys())
        self.assertEqual([p.name for p in self.flow.req_dir(rid).iterdir()], ["flow"])
        self.assertIn(GRANT["approver"], self.flow.report(rid))
        self.assertEqual(path.read_bytes(), b'{"title":"original"}')
        decision = self.root / "decision.json"
        flow.write_json(decision, GRANT)
        action = json.loads(self.run_command(*command, "resume", rid, "--decision", decision,
                                            "--confirm", "authorization"))
        self.assertTrue(action["needs_routing"])
        self.assertIn(GRANT["evidence"], self.flow.report(rid))

    def test_persistent_and_original_authority_only(self):
        paused = self.hold(auto=True)
        self.assertEqual(self.hold(), paused)
        self.assertEqual(self.action()["action"], "paused")
        self.assertEqual(self.action()["action"], "paused")
        self.assertIn("入口缺少授权", str(self.flow.preflight(RID)))
        for attempt in (lambda: self.flow.revise(RID, "requirements", "直接继续"),
                        lambda: self.flow.start(RID, False, True, auto=True),
                        lambda: self.flow.prepare(RID, auto=True, routing_data=facts()),
                        lambda: self.flow.resume(RID, json.dumps(GRANT)),
                        lambda: self.flow.resume(RID, "可以", "requirements"),
                        lambda: self.flow.pause(RID, "加急", approver="other", scope="不限")):
            with self.assertRaises(flow.FlowError):
                attempt()
        for text in ("已同意", "null", '{"approved":false,"approved":true}', json.dumps(dict(GRANT, evidence="无")),
                     *(json.dumps(dict(GRANT, **change)) for change in (
                         {"approver": "other"}, {"scope": "允许发布"}, {"approved": False},
                         {"approved": 1}, {"evidence": " "}, {"actor": "auto"}))):
            with self.assertRaises(flow.FlowError):
                self.flow.resume(RID, text, "authorization")
        self.assertEqual(self.state(), paused)
        self.assertEqual(self.git.branches, [])

    def test_approval_returns_to_entry_without_bypassing_first_route(self):
        self.hold()
        self.flow.switch_auto(RID)
        self.assertEqual(self.action()["action"], "paused")
        self.flow.resume(RID, json.dumps(GRANT), "authorization")
        self.assertEqual(self.action()["authorization"]["scope"], GRANT["scope"])
        self.assertNotIn("evidence", self.action()["authorization"])
        self.assertTrue(self.action()["needs_routing"])
        with self.assertRaisesRegex(flow.FlowError, "routing"):
            self.flow.start(RID, False, True, routing_data=facts())
        with self.assertRaisesRegex(flow.FlowError, "routing"):
            self.flow.prepare(RID)
        self.flow.prepare(RID, routing_data=facts(), budget_minutes=40)
        state = self.state()
        self.assertNotIn("needs_routing", state)
        self.assertEqual(state["mode"], "auto")
        self.assertEqual(state["engineering"]["slice_version"], 1)
        self.assertEqual(state["history"][-1]["result"], "prepared")
        self.assertEqual(state["dispatch_budget"]["custom_minutes"], 40)
        self.assertTrue(self.flow.start(RID, False, True))
        self.write("change.md", CHANGE)
        self.assertEqual(self.flow.start(RID, False, True), [])
        self.assertEqual(self.action()["stage"], "tech-design")

    def test_already_prepared_preserves_scope_and_budget(self):
        data = facts(existing=False)
        self.flow.prepare(RID, auto=True, routing_data=data, budget_minutes=25)
        before = self.state()
        self.hold()
        self.flow.prepare(RID, auto=True, routing_data=data)
        self.assertEqual(self.action()["action"], "paused")
        self.assertFalse(self.state()["dispatch_budget"]["active"])
        self.flow.resume(RID, json.dumps(GRANT), "authorization")
        self.assertEqual(self.action()["action"], "prepare")
        after = self.state()
        self.assertEqual(after["routing"], before["routing"])
        self.assertEqual(after["dispatch_budget"]["custom_minutes"], 25)
        self.assertEqual(after["history"][0], before["history"][0])
        self.assertEqual(self.flow.metrics(RID)["human_resumes"], 1)

    def test_invalid_requests_and_abort(self):
        for opts in (dict(scope="范围"), dict(approver="负责人"), dict(approver=" ", scope="范围"),
                     dict(scope="范围", approver="负责人", interrupted=True)):
            with self.assertRaises(flow.FlowError):
                self.flow.pause(RID, "缺少授权", **opts)
        self.assertFalse(self.flow.state_path(RID).exists())
        self.hold()
        self.flow.abort(RID, "所有人拒绝")
        self.assertEqual(self.action()["action"], "aborted")
        with self.assertRaises(flow.FlowError):
            self.flow.resume(RID, json.dumps(GRANT), "authorization")
