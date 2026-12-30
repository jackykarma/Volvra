"""验证整单预算、失联保护与原流程门禁互不覆盖。"""
from datetime import datetime, timedelta
from unittest import mock

import flow_budget
import flow_reporting
from test_flow import FlowCase, RID, flow
from test_routed_flow import CHANGE, facts


class BudgetTests(FlowCase):
    def setUp(self):
        super().setUp()
        self.flow = flow.Flow(self.root, flow.load_json(flow.DEFAULT_CONFIG), self.git)
        self.write("sources/request.md", "调整设置帮助标题")
        (self.root / "settings.py").write_text("label = 'help'", encoding="utf-8")
        self.write("change.md", CHANGE)
        self.clock = datetime.fromisoformat("2026-12-29T08:32:11+08:00")
        patch = mock.patch.object(flow, "now_text", side_effect=lambda: self.clock.isoformat())
        patch.start()
        self.addCleanup(patch.stop)

    def after(self, minutes):
        self.clock += timedelta(minutes=minutes)
        return self.action()

    def decision(self, action, **extra):
        return {"token": action["budget"]["token"], "actor": "auto",
                "evidence": "上轮已核对原始日志", "next_step": "只复核未完成的两项", **extra}

    def test_polling_does_not_keep_a_lost_session_alive(self):
        self.flow.prepare(RID, auto=True, routing_data=facts())
        previous = self.after(29)
        self.assertEqual(previous["action"], "prepare")
        action = self.after(1)
        self.assertEqual(action["action"], "checkpoint")
        self.assertEqual(action["continuation"], "resolve")
        self.assertEqual(action["budget"]["reasons"], ["inactive"])
        self.assertNotIn("owner_skill", action)
        report = self.flow.report(RID)
        self.assertIn("活动待核实", report)
        self.assertIn("未登记的离线时间无法单独核算", report)
        self.assertEqual(action["progress"]["runtime"]["confirmation_wait_seconds"], 0)
        self.assertEqual(action["progress"]["runtime"]["budget_seconds"], 1800)
        self.assertNotIn("token", action["progress"]["budget"])
        with self.assertRaisesRegex(flow.FlowError, "已改变"):
            self.flow.checkpoint(RID, self.decision(previous))
        with self.assertRaisesRegex(flow.FlowError, "核实"):
            self.flow.checkpoint(RID, self.decision(action))
        with self.assertRaisesRegex(flow.FlowError, "心跳"):
            self.flow.checkpoint(RID, self.decision(action), heartbeat=True)
        self.flow.checkpoint(RID, self.decision(action, worker="stopped"))
        self.assertEqual(self.action()["action"], "prepare")
        self.assertFalse(self.state()["dispatch_budget"]["extended"])
        self.assertEqual(self.action()["budget"]["active_seconds"], 1800)

    def test_limit_crosses_revisions_and_allows_only_one_autonomous_extension(self):
        self.flow.prepare(RID, auto=True, routing_data=facts())
        for _ in range(4):
            action = self.after(20)
            self.flow.checkpoint(RID, {"token": action["budget"]["token"]}, heartbeat=True)
        self.assertEqual(self.flow.start(RID, False, True), [])
        self.flow.revise(RID, "requirements", "修正标题长度上限")
        action = self.after(10)
        self.assertEqual(action["budget"]["reasons"], ["time"])
        self.assertEqual(action["budget"]["active_seconds"], 5400)
        with self.assertRaisesRegex(flow.FlowError, "暂停派发"):
            self.flow.start(RID, False, True)
        with self.assertRaisesRegex(flow.FlowError, "minutes"):
            self.flow.checkpoint(RID, self.decision(action, minutes=300))
        result = self.flow.checkpoint(RID, self.decision(action))
        self.assertEqual(result["limit_seconds"], 7200)
        with self.assertRaises(flow.FlowError):
            self.flow.checkpoint(RID, self.decision(action))
        self.flow.checkpoint(RID, self.decision(self.after(20)), heartbeat=True)
        again = self.after(10)
        self.assertEqual(again["continuation"], "await-decision")
        self.assertTrue(again["progress"]["needs_user"])
        with self.assertRaisesRegex(flow.FlowError, "用户决定"):
            self.flow.checkpoint(RID, self.decision(again))
        result = self.flow.checkpoint(RID, self.decision(again, actor="human", minutes=15))
        self.assertEqual(result["limit_seconds"], 8100)
        self.assertEqual(result["checks"], 2)

    def test_explicit_budget_respects_confirmation_and_does_not_restart_on_resume(self):
        with self.assertRaises(flow.FlowError):
            self.flow.prepare(RID, routing_data=facts(), budget_minutes=0)
        self.flow.prepare(RID, routing_data=facts(), budget_minutes=15)
        self.after(5)
        with self.assertRaisesRegex(flow.FlowError, "不能重设"):
            self.flow.prepare(RID, routing_data=facts(), budget_minutes=90)
        self.assertEqual(self.flow.start(RID, False, True), [])
        paused = self.after(600)
        self.assertEqual(paused["pause"]["kind"], "requirements")
        self.assertEqual(paused["budget"]["active_seconds"], 300)
        self.flow.resume(RID, "确认新标题", "requirements")
        self.assertEqual(self.after(9)["action"], "run-stage")
        action = self.after(1)
        self.assertEqual(action["action"], "checkpoint")
        self.assertTrue(action["budget"]["needs_user"])
        self.assertNotIn("parallel_review", action)
        with self.assertRaises(flow.FlowError):
            flow_budget.guard(self.state(), self.clock.isoformat())

    def test_preparation_wait_is_in_elapsed_time_but_never_charged_to_dispatch(self):
        self.flow.prepare(RID, auto=True, routing_data=facts(), budget_minutes=15)
        self.after(5)
        self.flow.pause(RID, "项目画像仍需确认", waiting=True)
        original = self.state()
        paused = self.after(60)
        self.assertIn("项目画像仍需确认", paused["progress"]["next_step"])
        fields = ("elapsed_seconds", "budget_seconds", "confirmation_wait_seconds", "current_wait_seconds")
        for view in (paused["progress"]["runtime"], self.flow.metrics(RID)):
            self.assertEqual([view.get(k) for k in fields], [3900, 300, 3600, 3600])
        self.assertEqual(self.flow.metrics(RID)["human_wait_seconds"], 0)
        self.assertEqual(self.flow.report(RID).count("本次已等 1 时 0 分"), 1)
        self.assertEqual(self.state(), original)
        self.flow.resume(RID, "确认按现有项目接入", "entry-answer")
        resumed = self.after(1)
        for view in (resumed["progress"]["runtime"], self.flow.metrics(RID)):
            self.assertEqual([view[k] for k in fields], [3960, 360, 3600, 0])
        self.assertEqual(self.flow.metrics(RID)["human_wait_seconds"], 3600)
        self.assertEqual(resumed["budget"]["active_seconds"], 360)
        self.assertEqual(self.after(9)["action"], "checkpoint")

    def test_interruption_keeps_the_stage_and_does_not_forget_earlier_failures(self):
        self.assertEqual(self.flow.start(RID, False, True, auto=True, routing_data=facts()), [])
        state = self.state()
        state["loops"]["tech-design"] = 1
        state["dispatch_budget"]["reworks"] = 3
        self.flow.save_state(RID, state)
        self.flow.pause(RID, "已核实原进程退出", interrupted=True)
        paused = self.after(400)
        self.assertEqual(paused["recovery"]["source"], "interrupted")
        self.assertFalse(paused["recovery"]["runnable"])
        with self.assertRaisesRegex(flow.FlowError, "已归档"):
            self.flow.resume(RID, "")
        self.flow.resume(RID, "已核对构建和设备，无待收回执")
        state = self.state()
        self.assertEqual(state["loops"]["tech-design"], 1)
        self.assertEqual(self.action()["stage"], "tech-design")
        self.assertEqual(self.action()["budget"]["active_seconds"], 0)
        state["dispatch_budget"]["reworks"] += 1
        self.flow.save_state(RID, state)
        action = self.action()
        self.assertEqual(action["budget"]["reasons"], ["rework"])
        self.assertFalse(action["progress"]["needs_user"])
        self.flow.checkpoint(RID, self.decision(action))
        self.assertEqual(self.action()["budget"]["limit_reworks"], 6)
        self.assertEqual(self.action()["budget"]["limit_seconds"], 5400)

    def test_previous_tasks_do_not_get_new_gates_or_count_unverified_as_measured(self):
        self.assertIsNone(flow_budget.inspect({}, self.clock.isoformat()))
        state = dict(status="running", stage="verification", quality={"defects": {}},
                     history=[dict(at=self.clock.isoformat(), stage="build-check", result="pass")])
        coverage = dict(current=True, cases=23, missing=42, unreadable=0, unverified=13)
        now = self.clock + timedelta(seconds=1151)
        def estimate():
            return flow_reporting._runtime(state, {}, coverage, now)["remaining_capture_seconds"]
        self.assertEqual(estimate(), round(1151 * 42 / 10))
        coverage["unverified"] = 23
        self.assertIsNone(estimate())

    def test_automatic_recovery_cannot_dispatch_new_support_after_limit(self):
        self.assertEqual(self.flow.start(RID, False, True, auto=True, routing_data=facts()), [])
        state = self.state()
        state.update(status="paused", pause={"source": "loop", "stage": "tech-design", "reason": "方案超限"})
        state["dispatch_budget"]["reworks"] = 4
        self.flow.save_state(RID, state)
        action = self.action()
        self.assertEqual(action["action"], "checkpoint")
        self.assertNotIn("cancel_support", action)
        with self.assertRaisesRegex(flow.FlowError, "暂停派发"):
            self.flow.support(RID, {"verdict": "running"})
        self.flow.checkpoint(RID, self.decision(action))
        self.assertEqual(self.action()["action"], "paused")
        self.assertEqual(self.action()["recovery"]["source"], "loop")

    def test_same_second_writes_invalidate_token_without_rolling_over_budget(self):
        self.flow.prepare(RID, auto=True, routing_data=facts())
        token = self.action()["budget"]["token"]
        self.flow.checkpoint(RID, {"token": token}, heartbeat=True)
        with self.assertRaisesRegex(flow.FlowError, "已改变"):
            self.flow.checkpoint(RID, {"token": token}, heartbeat=True)
