"""交付指标按历史事件复算，避免修订、暂停和重试改变统计口径。"""
import hashlib
import json
import tempfile
import unittest
from copy import deepcopy
from datetime import datetime
from pathlib import Path

import flow_budget
import flow_reporting


def event(second, stage, result, **extra):
    return {"at": f"2026-12-28T09:00:{second:02d}+08:00", "stage": stage, "result": result, **extra}


def sample(*history, **extra):
    return {"requirement_id": "REQ-20261228-demo-1", "stage": "tech-design", "status": "running",
            "revision": 0, "flags": {}, "runs": {}, "completed": [], "build_commit": None,
            "history": list(history), **extra}


def report(state):
    return flow_reporting.report(state, [], [], Path(__file__).with_suffix(".no-decisions"))


BASE = "a" * 40
HEAD = "b" * 40


class ProgressTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.req = Path(temp.name)
        self.state = sample(build_commit=BASE, stage="verification", completed=["build-check"],
                            quality={"defects": {}}, evidence={"runs": {}})
        self.action = {"action": "run-stage", "owner": "volvra-qa-owner"}

    def snapshot(self, head=BASE):
        previous = deepcopy((self.state, self.action))
        data = flow_reporting.progress(self.req, self.state, self.action, head,
                                       ["build-check", "verification", "release-gate"])
        self.assertEqual((self.state, self.action), previous)
        output = flow_reporting.progress_markdown(data)
        self.assertNotIn("受限内容", output + json.dumps(data, ensure_ascii=False))
        return data, output

    def test_joint_return_counts_three_reworks_and_four_failed_receipts(self):
        self.state.update(delivery_version=6, history=[
            event(0, "entry", "pass"), event(1, "tech-review", "fail", review_return=False),
            event(2, "design-challenge", "fail", review_return=True),
            event(3, "test-planning", "format-error"), event(4, "test-planning", "gate-fail"),
            event(5, "test-case-review", "fail"), event(6, "engineering-review", "fail")])
        flow_budget.begin(self.state)
        self.state["dispatch_budget"]["reworks"] = 3
        flow_budget.record(self.state, self.state["history"][-1]["at"])
        self.action["budget"] = flow_budget.inspect(self.state, self.state["history"][-1]["at"])
        data, output = self.snapshot()
        for text in (output, report(self.state)):
            self.assertIn("正式返工 3 次", text)
            self.assertIn("失败回执 4 份", text)
            self.assertIn("格式补正 1 次", text)
            self.assertIn("门禁补正 1 次", text)
            self.assertNotIn("已打回", text)
        runtime = data["runtime"]
        self.assertEqual(sum(runtime["rework"].values()), 4)
        fields = ("formal_reworks", "failed_receipts", "format_errors", "gate_failures")
        for record in (runtime, flow_reporting.metrics(self.state, [])):
            self.assertEqual([record.get(k) for k in fields], [3, 4, 1, 1])

    def write(self, path, record):
        file = self.req / path
        file.parent.mkdir(parents=True, exist_ok=True)
        raw = json.dumps(record).encode()
        file.write_bytes(raw)
        return hashlib.sha256(raw).hexdigest()

    def run_case(self, case, status, attempt=1, revision=0, build=BASE):
        rel = f"r{revision}/build-{build}/{case}/run-{attempt:03d}/result.json"
        entry = {"revision": revision, "build": build, "case": case, "status": status,
                 "run": attempt, "summary": "受限内容", "files": [{"path": "受限内容"}]}
        self.state["evidence"]["runs"][rel] = self.write("quality/evidence/" + rel, entry)

    def test_legacy_gate_receipts_are_deduplicated_and_old_build_is_not_current(self):
        self.state.update(status="paused", stage="tech-design", build_commit=None, revision=1, completed=[],
                          history=[event(1, "build-check", "pass", commit=BASE),
                                   event(2, "verification", "gate-fail"), event(3, "verification", "gate-fail"),
                                   event(4, "verification", "revised", revision=0, previous_build=BASE)])
        for attempt in (1, 2, 3):
            self.write(f"flow/receipts/verification-{attempt}.json", {
                "stage": "verification", "attempt": attempt, "revision": 0, "commit": BASE, "verdict": "fail",
                "blocking_issues": [{"id": "BUG-1", "severity": "P0", "summary": "受限内容"},
                                    {"id": f"BUG-{2 if attempt < 3 else 3}", "severity": "P1"}]})
        self.run_case("TC-01", "failed")
        self.run_case("TC-02", "unverified")
        self.run_case("TC-02", "unverified", attempt=2)
        self.action = {"action": "paused", "recovery": {"source": "loop", "owner": "volvra-flow-owner",
                       "needs_answer": False, "runnable": [{"step": "reconcile", "owner": "volvra-qa-owner"}]}}
        data, output = self.snapshot(HEAD)
        self.assertEqual(data.get("baseline"), BASE)
        self.assertFalse(data["head_matches_baseline"])
        self.assertFalse(data["coverage"]["current"])
        self.assertEqual(data["coverage"]["runs"], 3)
        self.assertEqual(data["coverage"]["cases"], 2)
        self.assertEqual(data["defects"]["gate_failures"], 2)
        self.assertEqual(data["defects"]["unregistered"], 2)
        self.assertEqual(data["defects"]["registered"], 0)
        self.assertEqual(data["defects"]["unregistered_by_severity"], {"P0": 1, "P1": 1})
        self.assertIn("未登记", output)
        self.assertIn("对账", output)
        self.assertIn("历史", output)
        self.assertFalse(data["needs_user"])
        self.assertTrue(data["release_blocked"])

    def test_raw_coverage_separates_failed_retries_unverified_and_missing_cases(self):
        self.state["evidence"]["plan"] = {"cases": [{"id": f"TC-0{i}", "title": "受限内容"} for i in range(1, 6)]}
        self.run_case("TC-01", "failed", build=HEAD)
        self.run_case("TC-01", "passed")
        self.run_case("TC-02", "failed")
        self.run_case("TC-02", "passed", attempt=2)
        self.run_case("TC-03", "unverified")
        self.run_case("TC-04", "failed")
        data, output = self.snapshot()
        self.assertEqual(data.get("completed"), ["build-check"])
        self.assertEqual(data["pending"], ["verification", "release-gate"])
        coverage = data["coverage"]
        self.assertEqual([coverage[k] for k in ("planned", "runs", "cases", "passed", "failed", "unstable",
                                               "unverified", "missing", "uncovered")], [5, 5, 4, 1, 1, 1, 1, 1, 2])
        self.assertIn("未覆盖 2", output)
        self.assertIn("正式独立验证未登记", output)
        self.assertEqual(data["owner"], "volvra-qa-owner")

    def test_replan_and_damaged_record_do_not_hide_missing_coverage(self):
        self.run_case("TC-01", "failed")
        self.run_case("TC-01", "passed", attempt=2)
        self.run_case("TC-02", "passed")
        evidence = self.state["evidence"]
        evidence["plan"] = {"cases": [{"id": "TC-01"}, {"id": "TC-02"}]}
        evidence["replan_after"] = 1
        evidence["runs"][list(evidence["runs"])[-1]] = "0" * 64
        data, output = self.snapshot()
        self.assertIn("coverage", data)
        self.assertEqual(data["coverage"]["passed"], 1)
        self.assertEqual(data["coverage"]["missing"], 1)
        self.assertEqual(data["coverage"]["unreadable"], 1)
        self.assertIn("无法核对", output)

    def test_support_and_candidate_checks_cannot_close_or_replace_independent_retest(self):
        self.state["quality"].update(defects={"D-1": {"status": "pending-retest", "severity": "P0"},
                                             "D-2": {"status": "reopened", "severity": "P1"}},
                                     pending_findings={"D-3": {"title": "受限内容"}}, exceptions={"TC-01": {}},
                                     candidate_repairs=[{"revision": 0, "commit": HEAD, "fixes": [{"id": "D-1"}],
                                                         "review": {"verdict": "pass"}}])
        self.state["engineering"] = {"results": {"unit": {"status": "passed", "commit": BASE, "log": "受限内容"}}}
        support = {"task_id": "test-01", "revision": 0, "commit": HEAD, "step": "qa-retest", "executor": "受限内容"}
        self.state["support"] = [dict(support, verdict="running"),
                                 dict(support, verdict="checked", checked=["D-1"], gaps=["D-2"], report="受限内容")]
        self.action.update(test_policies=[{"scope": "性能验证", "rule": "physical-only", "reason": "受限内容",
                                           "cases": ["受限内容"]}, {"scope": "兼容性", "rule": "defer"}])
        data, output = self.snapshot(HEAD)
        self.assertIn("support", data)
        self.assertEqual(len(data["support"]), 1)
        self.assertEqual(data["support"][0]["verdict"], "checked")
        self.assertEqual(data["support"][0]["gaps"], 1)
        self.assertEqual(data["defects"]["pending_retest"], 1)
        self.assertEqual(data["defects"]["open"], 1)
        self.assertEqual(data["defects"]["pending_findings"], 1)
        self.assertEqual(data["defects"]["exceptions"], 1)
        self.assertIsNone(data["verification"])
        self.assertTrue(data["release_blocked"])
        for phrase in ("工程自测", "候选修复", "正式独立验证未登记", "性能验证", "仅真机", "延期"):
            self.assertIn(phrase, output)

    def test_unknown_build_and_human_pause_do_not_invent_progress(self):
        self.state = sample(status="paused", pause={"kind": "requirements", "reason": "受限内容"})
        self.action = {"action": "paused", "pause": self.state["pause"]}
        data, output = self.snapshot(None)
        self.assertTrue(data.get("needs_user"))
        self.assertIsNone(data["head_matches_baseline"])
        self.assertIsNone(data["coverage"]["planned"])
        self.assertIn("暂无取证", output)
        self.assertIn("确认需求", output)
        self.assertFalse(list(self.req.iterdir()))

    def test_failed_release_gate_stays_blocked_after_knowledge_capture(self):
        self.state.update(status="awaiting-decision", completed=["build-check", "verification", "release-gate"],
                          history=[event(1, "verification", "pass"), event(2, "release-gate", "fail"),
                                   event(3, "knowledge-capture", "pass")])
        self.state["quality"]["verified"] = {"revision": 0, "build": BASE, "passed": 3, "details": "受限内容"}
        self.action = {"action": "awaiting-decision"}
        data, output = self.snapshot()
        self.assertTrue(data.get("release_blocked"))
        self.assertTrue(data["needs_user"])
        self.assertEqual(data["verification"]["passed"], 3)
        self.assertIn("准出未通过", output)
        self.state["history"][1]["result"] = "pass"
        self.assertFalse(self.snapshot()[0]["release_blocked"])

    def test_candidate_with_only_revision_and_commit_and_human_restrictions(self):
        self.state["quality"]["candidate_repairs"] = [{"revision": 0, "commit": HEAD}]
        self.state["test_policies"] = [{"actor": "human", "rule": "defer", "reason": "受限内容"},
                                       {"actor": "human", "rule": "clear"}, {"rule": "defer"}]
        self.assertEqual(flow_reporting.participation(self.state)["human_decisions_recorded"], 2)
        self.assertIn("候选修复 bbbbbbb", report(self.state))
        self.assertIn("候选修复 bbbbbbb", self.snapshot()[1])

    def test_runnable_and_running_steps_remain_separate_and_do_not_expose_scope(self):
        self.state.update(status="paused")
        self.action = {"action": "paused", "recovery": {
            "runnable": [{"step": "qa-regression", "owner": "volvra-qa-owner", "scope": ["受限内容"]}],
            "running": [{"step": "ux-walkthrough", "owner": "volvra-ux-owner", "executor": "受限内容"}]}}
        data, output = self.snapshot()
        self.assertEqual(data["running"][0]["step"], "ux-walkthrough")
        self.assertIn("体验团队", output)
        self.assertIn("质量团队", output)
        self.assertIn("待派发", output)

    def test_historical_plan_has_a_denominator_only_when_its_record_matches(self):
        self.state.update(status="paused", revision=1, build_commit=None,
                          history=[event(3, "verification", "revised", revision=0, previous_build=BASE)])
        self.run_case("TC-01", "failed")
        name = "quality/test-cases.md"
        text = "".join(f"### TC-0{i} 受限内容\n- 追溯：4.1.1\n- 取证：data\n" for i in (1, 2)).encode()
        (self.req / name).write_bytes(text)
        self.state["documents"] = {"records": [{"stage": "test-planning", "result": "pass", "revision": 0,
                                                 "files": {name: hashlib.sha256(text).hexdigest()}}]}
        self.assertEqual(self.snapshot()[0]["coverage"]["planned"], 2)
        (self.req / name).write_bytes(text + b"changed")
        self.assertIsNone(self.snapshot()[0]["coverage"]["planned"])

    def test_unrecoverable_history_and_deferred_work_remain_blocked(self):
        self.state.update(status="awaiting-decision", completed=["verification", "release-gate"],
                          history=[event(2, "release-gate", "pass")])
        self.state["quality"].update(verified={"revision": 0, "build": BASE, "passed": 3},
                                     reconciliation={"result": "unrecoverable", "issues": {}, "reason": "受限内容"})
        self.action = {"action": "awaiting-decision", "test_policies": [{"scope": "真机性能", "rule": "defer"}]}
        data, output = self.snapshot()
        self.assertTrue(data["release_blocked"])
        self.assertIn("历史台账无法恢复", output)
        self.assertIn("延期测试未完成", output)

    def test_gate_reconciliation_distinguishes_unlinked_cases_and_staged_findings(self):
        self.state["history"] = [event(2, "verification", "gate-fail")]
        self.state["quality"]["pending_findings"] = {"D-1": {}}
        self.action["recovery"] = {"runnable": [{"step": "reconcile", "issues": {"D-1": "P1", "D-2": "P0"},
                                                 "exception_cases": ["受限内容"]}]}
        data, output = self.snapshot()
        self.assertEqual(data["defects"].get("gate_issues"), 2)
        self.assertEqual(data["defects"]["unregistered"], 1)
        self.assertEqual(data["defects"]["pending_findings"], 1)
        self.assertIn("未关联缺陷的失败用例 1 条", output)

    def test_new_author_commit_is_not_an_accepted_build(self):
        self.state.update(stage="engineering-review", completed=["implementation"], engineering={},
                          build_commit=HEAD, history=[event(1, "build-check", "pass", commit=BASE),
                                                      event(2, "verification", "fail", commit=BASE),
                                                      event(3, "fix", "pass", commit=HEAD)])
        self.run_case("TC-01", "failed")
        data, _ = self.snapshot(HEAD)
        self.assertEqual(data["baseline"], BASE)
        self.assertFalse(data["head_matches_baseline"])
        self.assertEqual(data["coverage"]["failed"], 1)

    def test_old_unfinished_support_is_not_listed_as_running_after_a_change(self):
        self.state["support"] = [{"step": "qa-retest", "task_id": "old", "revision": 0, "commit": BASE,
                                  "verdict": "running", "executor": "受限内容"}]
        data, output = self.snapshot(HEAD)
        self.assertEqual(data["running"], [])
        self.assertNotIn("进行中", output)

    def test_latest_cancelled_claim_is_not_an_active_or_completed_check(self):
        task = {"step": "qa-retest", "task_id": "cancel", "revision": 0, "commit": BASE}
        self.state["support"] = [dict(task, verdict="running"), dict(task, verdict="cancelled")]
        self.assertEqual(flow_reporting.OUTCOMES.get("cancelled"), "已撤销")
        data, output = self.snapshot()
        self.assertEqual(data["running"], [])
        self.assertEqual(len(data["support"]), 1)
        self.assertEqual(data["support"][0]["checked"], 0)
        self.assertIn("已撤销", output)

    def test_physical_only_scope_must_be_rechecked_against_evidence(self):
        self.state.update(status="awaiting-decision", completed=["verification", "release-gate"],
                          history=[event(2, "release-gate", "pass")])
        self.state["quality"]["verified"] = {"revision": 0, "build": BASE, "passed": 1}
        self.state["test_policies"] = [{"scope": "设备分享", "rule": "physical-only",
                                        "cases": ["TC-01"], "defects": [], "actor": "human"}]
        self.action = {"action": "awaiting-decision", "test_policies": self.state["test_policies"]}
        self.run_case("TC-01", "passed")
        data, output = self.snapshot()
        self.assertTrue(data["release_blocked"])
        self.assertIn("真机验证尚未完成", output)

class ReportingTests(unittest.TestCase):
    def test_legacy_return_counts_use_the_final_review_and_exclude_release_denial(self):
        state = sample(event(0, "tech-review", "fail", review_return=False))
        self.assertEqual(flow_reporting.metrics(state, []).get("formal_reworks"), 0)
        state["history"] += [event(1, "design-challenge", "pass", review_return=True),
                             event(2, "release-gate", "fail")]
        data = flow_reporting.metrics(state, [])
        self.assertEqual(data["formal_reworks"], 1)
        self.assertEqual(data["failed_receipts"], 2)
        self.assertEqual(data["loop_backs"], 2)
        self.assertIsNone(data["budget_seconds"])

    def test_registered_entry_wait_includes_open_interval_and_stops_at_resume(self):
        wait = event(5, "entry", "waiting", kind="entry-answer")
        state = sample(event(0, "entry", "prepared"), wait, status="paused", stage="entry",
                       pause={"kind": "entry-answer", "needs_answer": True, "since": wait["at"]})
        now = datetime.fromisoformat(event(25, "entry", "prepared")["at"])

        def durations():
            data = flow_reporting._runtime(state, {}, {"cases": 0}, now)
            return [data.get(k) for k in ("elapsed_seconds", "confirmation_wait_seconds", "current_wait_seconds")]

        self.assertEqual(durations(), [25, 20, 20])
        state["history"].append(event(20, "entry", "resumed", kind="entry-answer", actor="human"))
        state.update(status="preparing", pause=None)
        self.assertEqual(durations(), [25, 15, 0])

    def test_confirmations_stop_at_mode_change_or_abort_and_skip_unmarked_gaps(self):
        state = sample(event(0, "entry", "prepared"), event(12, "entry", "waiting", kind="requirements"),
                       event(14, "tech-design", "mode-changed", kind="requirements"),
                       event(20, "tech-design", "paused", source="interrupted"),
                       event(30, "tech-design", "resumed", actor="auto"),
                       event(31, "tech-design", "needs-human"), event(34, "tech-design", "aborted"),
                       status="aborted")
        data = flow_reporting.metrics(state, [])
        self.assertEqual(data.get("elapsed_seconds"), 34)
        self.assertEqual(data["confirmation_wait_seconds"], 5)
        self.assertEqual(data["current_wait_seconds"], 0)
        self.assertIn("未记录派发预算", report(state))
        self.assertIn("不能据此推算实际工时", report(state))

    def test_authorization_and_knowledge_wait_exclude_manual_pause(self):
        state = sample(event(0, "entry", "paused", kind="authorization"),
                       event(3, "entry", "resumed", kind="authorization", actor="human"),
                       event(4, "tech-design", "pass", needs_answer=True, decisions=[]),
                       event(9, "tech-design", "resumed", actor="human"),
                       event(10, "test-planning", "paused"),
                       event(20, "test-planning", "resumed", actor="human"))
        data = flow_reporting.metrics(state, [])
        self.assertEqual(data["confirmation_wait_seconds"], 8)
        self.assertEqual(data["human_wait_seconds"], 18)

    def test_revise_preserves_old_failures_and_does_not_recount_carried_ux(self):
        state = sample(event(0, "entry", "prepared"), event(1, "entry", "pass"),
                       event(2, "ux-design", "pass"), event(3, "tech-design", "gate-fail"),
                       event(4, "tech-design", "pass"), event(5, "verification", "fail"),
                       event(6, "fix", "revised", revision=0),
                       revision=1, completed=["ux-design"])
        data = flow_reporting.metrics(state, [])
        self.assertEqual(data["first_pass_rate"], 33.3)
        self.assertEqual(data["first_pass_numerator"], 1)
        self.assertEqual(data["first_pass_denominator"], 3)
        self.assertIn("1/3", report(state))
        state["history"].extend([event(7, "tech-design", "pass"), event(8, "tech-design", "pass")])
        data = flow_reporting.metrics(state, [])
        self.assertEqual(data["first_pass_rate"], 50.0)
        self.assertEqual(data["first_pass_by_revision"]["1"], {"tech-design": "pass"})

    def test_first_submitted_attempt_counts_format_and_gate_rejections_only_once(self):
        state = sample(event(0, "entry", "pass"), event(1, "tech-design", "needs-human"),
                       event(2, "tech-design", "resumed", actor="human"), event(3, "tech-design", "pass"),
                       event(4, "test-planning", "format-error"), event(5, "test-planning", "format-error"),
                       event(6, "test-planning", "pass"), event(7, "verification", "gate-fail"))
        data = flow_reporting.metrics(state, [])
        self.assertEqual(data["first_pass_rate"], 33.3)
        self.assertEqual(data["first_pass_denominator"], 3)
        self.assertEqual(data["gate_failures"], 1)
        self.assertEqual(data["format_errors"], 2)
        self.assertEqual(data["gate_failures_by_stage"], {"verification": 1})

    def test_no_attempt_does_not_treat_surviving_baselines_as_success(self):
        state = sample(event(0, "entry", "pass"), event(1, "ux-design", "paused"),
                       status="paused", completed=["ux-design"])
        self.assertIsNone(flow_reporting.metrics(state, [])["first_pass_rate"])
        self.assertIn("无样本", report(state))

    def test_decisions_exclude_automatic_recovery_and_unanswered_requests(self):
        state = sample(event(0, "entry", "prepared"), event(3, "entry", "pass"),
                       event(4, "entry", "waiting", kind="requirements"),
                       event(9, "entry", "resumed", kind="requirements", actor="human", has_decision=True),
                       event(10, "tech-design", "gate-fail"),
                       event(20, "tech-design", "resumed", actor="auto", has_decision=True),
                       event(21, "tech-design", "needs-human", decisions=[{}]),
                       event(24, "tech-design", "resumed", actor="human", has_decision=True),
                       event(25, "tech-design", "pass", decisions=[{}]), status="paused",
                       pause={"decisions": [{}]}, intake=[
                           {"key": "product-scope", "actor": "auto", "decision": "仅作为可逆假设"},
                           {"key": "emulator", "actor": "human", "decision": "不应公开的设备备注"},
                       ])
        data = flow_reporting.metrics(state, [])
        self.assertEqual(data["human_wait_seconds"], 8)
        self.assertEqual(data["auto_pause_seconds"], 10)
        self.assertEqual(data["human_resumes"], 2)
        self.assertEqual(data["auto_resumes"], 1)
        self.assertEqual(data["human_decisions_recorded"], 3)
        self.assertEqual(data["pending_decisions"], 1)
        self.assertEqual(data["auto_decisions"], 1)
        self.assertEqual(data["pauses"], 4)
        self.assertNotIn("设备备注", report(state))
        self.assertNotIn("设备备注", str(data))

    def test_unregistered_defects_do_not_imply_all_cases_passed(self):
        state = sample(event(0, "verification", "gate-fail"),
                       quality={"defects": {}, "pending_findings": {"TC-2": {}}, "exceptions": {"TC-3": {}}},
                       evidence={})
        data = flow_reporting.metrics(state, [])["quality"]
        self.assertEqual(data.get("registered_defects"), 0)
        self.assertEqual(data["pending_findings"], 1)
        self.assertEqual(data["exceptions"], 1)
        self.assertIn("正式缺陷未登记", report(state))
        self.assertIn("待确认 1", report(state))
        self.assertIn("待核实用例 1", report(state))

    def test_candidates_and_gaps_are_reported_separately_from_closed_defects(self):
        batch = {"revision": 2, "commit": "123abcf" + "0" * 33, "independence": "受限信息",
                 "fixes": [{"id": "D-1"}], "review": {"verdict": "withdrawn"}}
        state = sample(evidence={}, quality={"defects": {}, "candidate_repairs": [batch],
                                             "red_line_gaps": {"R02": ["TC-092"]},
                                             "blocked_fixes": {"D-2": {"reason": "受限信息"}}})
        result = report(state)
        self.assertIn("候选修复 123abcf（已撤回）", result)
        self.assertIn("R02 待独立复验 TC-092", result)
        self.assertIn("依赖未解决的缺陷 D-2", result)
        self.assertNotIn("受限信息", result)
        self.assertNotIn("受限信息", str(flow_reporting.metrics(state, [])))

    def test_legacy_recovery_without_actor_or_confirmation_keeps_origin_unknown(self):
        state = sample(event(0, "entry", "pass"), event(1, "verification", "gate-fail"),
                       event(6, "verification", "resumed", kind=None))
        data = flow_reporting.metrics(state, [])
        self.assertEqual(data["human_wait_seconds"], 0)
        self.assertEqual(data["unknown_pause_seconds"], 5)
        self.assertEqual(data["human_decisions_recorded"], 0)
        self.assertIn("人工决定未登记", report(state))
        self.assertIn("来源未知 1 次（暂停 0 分 5 秒）", report(state))

    def test_legacy_pause_needs_an_explicit_confirmation_to_count_human_wait(self):
        state = sample(event(0, "entry", "waiting", kind="requirements"),
                       event(2, "entry", "resumed", kind="requirements"),
                       event(3, "tech-design", "paused"), event(9, "tech-design", "resumed"))
        data = flow_reporting.metrics(state, [])
        self.assertEqual(data["human_wait_seconds"], 2)
        self.assertEqual(data["human_decisions_recorded"], 1)
        self.assertEqual(data["unknown_pause_seconds"], 6)

    def test_closed_defects_are_still_registered(self):
        state = sample(quality={"defects": {"D-1": {"status": "closed"}}}, evidence={})
        data = flow_reporting.metrics(state, [])["quality"]
        self.assertEqual(data.get("registered_defects"), 1)
        self.assertEqual(data["defects"], {"closed": 1})

    def test_feasibility_lists_case_counts_without_disclosing_case_names(self):
        state = sample(flags={"has_ui": True}, evidence={"plan": {"cases": [
            {"id": "TC-1", "tags": ["ui", "data"], "requires": ["screenshot", "readback", "log"]},
            {"id": "TC-2", "tags": ["motion"], "requires": ["screenshot", "recording", "log"]},
        ]}})
        data = flow_reporting.metrics(state, [])
        self.assertEqual(data.get("feasibility"), {
            "requires": {"screenshot": 2, "recording": 1, "readback": 1, "log": 2}, "mixed_cases": 1})
        self.assertIn("截图 2", report(state))
        self.assertNotIn("TC-1", report(state))
