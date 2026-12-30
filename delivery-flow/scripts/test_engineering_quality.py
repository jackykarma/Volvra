"""工程质量协议与回环。一般状态转换用内存 Git，取证和工作区检测使用真实 Git。"""
import sys
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from unittest.mock import patch

from test_flow import (C1, C2, DEFECT, ENGINEERING_PLAN, FIX, GUARDS, HAPPY, ISSUE, RID, FlowCase, flow, profile_text)


REVIEW = "engineering/engineering-review.md"
BUILD = "engineering/build-readiness.md"
SELF = "engineering/volvra-code-review.md"
DESIGN = "engineering/code-design.md"
BRANCH = f"artifact/{RID}"
BLOCKER = {
    "id": "ENG-01", "level": "blocker", "location": "Cleaner.purge",
    "evidence": "恢复后仍删除原件", "change": "先核对删除标记",
    "benefit": "防止误删", "risk": "增加一次事务", "verify": "交错运行恢复和删除",
}


def with_issue(blocked):
    text = HAPPY["engineering-review"][REVIEW]
    if blocked:
        text = text.replace("评审结论：通过", "评审结论：需修改")
    return {REVIEW: text + "\nENG-01 恢复与清理的时序核对"}


class EngineeringTest(FlowCase):
    def accept(self, stage, verdict="pass", **kwargs):
        ok, errors, state = self.advance(stage, verdict, **kwargs)
        self.assertTrue(ok, errors)
        return state

    def reject(self, stage, reason, **kwargs):
        ok, errors, state = self.advance(stage, **kwargs)
        self.assertFalse(ok)
        self.assertIn(reason, " ".join(errors))
        self.assertEqual(state["stage"], stage)

    def implement(self, plan=ENGINEERING_PLAN, existing=False):
        self.start(existing=existing)
        files = dict(HAPPY["tech-design"])
        if existing:
            files["engineering/investigation.md"] = "读取入口、写入方、已有回归基线"
        self.accept("tech-design", tech_grade="light", files=files, engineering_plan=plan)
        self.accept("test-planning")
        self.accept("test-case-review")

    def ready_for_checks(self, plan=ENGINEERING_PLAN):
        self.init_project()
        self.implement(plan)
        head = self.commit_implementation()
        self.accept("implementation", commit=head)
        self.accept("engineering-review", commit=head)
        return head

    def real_build(self, plan=ENGINEERING_PLAN):
        head = self.ready_for_checks(plan)
        for kind, command in plan["commands"].items():
            self.flow.engineering_check(RID, kind, "PC", command)
        return head

    def test_engineering_check_allows_pause_and_discards_result_even_after_resume(self):
        self.ready_for_checks()
        command = ENGINEERING_PLAN["commands"]["unit"]

        def execute(*args):
            self.flow.pause(RID, "暂停检查")
            self.flow.resume(RID, "")
            return 0

        with patch.object(flow.engineering_evidence, "_execute", side_effect=execute):
            with self.assertRaisesRegex(flow.FlowError, "变更"):
                self.flow.engineering_check(RID, "unit", "PC", command)
        state = self.state()
        self.assertEqual(state["status"], "running")
        self.assertFalse(state["engineering"]["results"])
        self.assertEqual(state["history"][-1]["result"], "resumed")
        with self.assertRaisesRegex(ValueError, "未登记"):
            flow.engineering_evidence._latest(self.req, state, "unit")

    def test_parallel_checks_merge_results_and_reject_duplicate(self):
        self.ready_for_checks()
        both = Barrier(2, timeout=10)

        def check(kind):
            return self.flow.engineering_check(RID, kind, "PC", ENGINEERING_PLAN["commands"][kind])

        def execute(root, req, commit, env, command, log, before_execute):
            self.assertEqual(req, self.req)
            before_execute()
            if command == ENGINEERING_PLAN["commands"]["unit"]:
                with self.assertRaisesRegex(flow.FlowError, "执行中"):
                    check("unit")
            both.wait()
            return 0

        with patch.object(flow.engineering_evidence, "_execute", side_effect=execute), ThreadPoolExecutor(2) as pool:
            results = {entry["kind"]: entry for entry in pool.map(check, ("unit", "build"))}
        eng = self.state()["engineering"]
        self.assertEqual(eng["results"], results)
        self.assertEqual(len(eng["runs"]), 2)

    def test_low_memory_or_shared_host_slot_prevents_reservation(self):
        self.ready_for_checks()
        command = ENGINEERING_PLAN["commands"]["build"]
        with patch("capture_pool._memory_mib") as memory, patch.object(flow.engineering_evidence, "reserve") as reserve:
            memory.return_value = (2047, 8192)
            with self.assertRaisesRegex(flow.FlowError, "2047 MiB"):
                self.flow.engineering_check(RID, "build", "PC", command)
            memory.return_value = (8192, 2048)
            with flow.capture_pool.workers(self.root, self.req, {}, "TC-01", {}), \
                    self.assertRaisesRegex(flow.FlowError, "当前上限"):
                self.flow.engineering_check(RID, "build", "PC", command)
            reserve.assert_not_called()
        self.assertFalse(self.state()["engineering"]["results"])

    def test_abort_during_checkout_prevents_project_command_start(self):
        self.ready_for_checks()
        git = flow.engineering_evidence._git
        command = ENGINEERING_PLAN["commands"]["build"]
        program = flow.engineering_evidence.subprocess.run
        calls = []

        def checkout(*args):
            result = git(*args)
            if "checkout" in args:
                self.flow.abort(RID, "终止提测")
            return result

        def execute(argv, **options):
            if argv == command:
                calls.append(argv)
            return program(argv, **options)

        with patch.object(flow.engineering_evidence, "_git", side_effect=checkout), \
                patch("subprocess.run", side_effect=execute), self.assertRaisesRegex(flow.FlowError, "变更"):
            self.flow.engineering_check(RID, "build", "PC", command)
        self.assertEqual(calls, [])
        self.assertEqual(self.state()["status"], "aborted")
        self.assertFalse(self.state()["engineering"]["results"])

    def commit_sample(self):
        (self.root / "sample.py").write_text("value = 1\n", encoding="utf-8")
        self.run_command("git", "add", "sample.py")
        self.run_command("git", "-c", "user.name=FlowTest", "-c", "user.email=test@example.invalid",
                         "-c", "commit.gpgsign=false", "commit", "--quiet", "-m",
                         "test: 验证需求分支\n\n修改点：\n- 添加临时项目的 sample.py")
        return self.run_command("git", "rev-parse", "HEAD")

    def test_start_switches_before_implementation_and_keeps_original_branch_at_base(self):
        base = self.init_project()
        original = self.run_command("git", "branch", "--show-current")
        self.implement()
        self.assertEqual(self.run_command("git", "branch", "--show-current"), BRANCH)
        self.assertEqual(self.action()["target_branch"], BRANCH)
        head = self.commit_sample()
        self.accept("implementation", commit=head)
        self.assertNotEqual(head, base)
        self.assertEqual(self.run_command("git", "rev-parse", BRANCH), head)
        self.assertEqual(self.run_command("git", "rev-parse", original), base)

    def test_original_branch_commit_cannot_pass_even_after_switching_back(self):
        base = self.init_project()
        original = self.run_command("git", "branch", "--show-current")
        self.implement()
        issued = self.action()
        self.run_command("git", "switch", original)
        head = self.commit_sample()
        with patch.object(self, "action", return_value=issued):
            self.reject("implementation", BRANCH, commit=head)
        self.assertEqual(self.run_command("git", "rev-parse", BRANCH), base)
        self.run_command("git", "switch", BRANCH)
        self.reject("implementation", "完整 HEAD", commit=head)
        self.assertIsNone(self.state()["build_commit"])
        self.assertEqual(self.state()["engineering"]["trend"], [])

    def test_start_reuses_same_tip_without_touching_untracked_files(self):
        self.init_project()
        self.run_command("git", "branch", BRANCH)
        note = self.root / "local.txt"
        note.write_bytes(b"local")
        self.start()
        self.assertEqual(self.run_command("git", "branch", "--show-current"), BRANCH)
        self.assertEqual(note.read_bytes(), b"local")

    def test_start_keeps_divergent_branch_and_current_worktree_intact(self):
        head = self.init_project()
        original = self.run_command("git", "branch", "--show-current")
        other = self.run_command("git", "rev-parse", "HEAD^")
        self.run_command("git", "branch", BRANCH, other)
        with self.assertRaisesRegex(flow.FlowError, "git log"):
            self.start()
        self.assertEqual(self.run_command("git", "branch", "--show-current"), original)
        self.assertEqual(self.run_command("git", "rev-parse", "HEAD"), head)
        self.assertEqual(self.run_command("git", "rev-parse", BRANCH), other)
        self.assertFalse(self.flow.state_path(RID).exists())

    def test_start_does_not_switch_detached_head_or_move_staged_changes(self):
        self.init_project()
        original = self.run_command("git", "branch", "--show-current")
        self.run_command("git", "switch", "--detach")
        with self.assertRaisesRegex(flow.FlowError, "游离.*git switch"):
            self.start()
        self.assertEqual(self.run_command("git", "branch", "--show-current"), "")
        self.run_command("git", "switch", original)
        pending = self.root / "pending.py"
        pending.write_bytes(b"staged")
        self.run_command("git", "add", "pending.py")
        pending.write_bytes(b"unstaged")
        with self.assertRaisesRegex(flow.FlowError, "未提交.*git status"):
            self.start()
        self.assertEqual(self.run_command("git", "branch", "--show-current"), original)
        self.assertEqual(self.run_command("git", "branch", "--list", BRANCH), "")
        self.assertEqual(self.run_command("git", "show", ":pending.py"), "staged")
        self.assertEqual(pending.read_bytes(), b"unstaged")
        self.assertFalse(self.flow.state_path(RID).exists())

    def test_switch_after_dispatch_blocks_same_commit_without_spending_retry(self):
        self.init_project()
        original = self.run_command("git", "branch", "--show-current")
        self.implement()
        head = self.commit_implementation()
        for stage in ("implementation", "engineering-review"):
            issued = self.action()
            before = self.state()
            self.run_command("git", "switch", original)
            blocked = self.action()
            self.assertEqual(blocked["action"], "branch-required")
            self.assertEqual(blocked["target_branch"], BRANCH)
            self.assertIn(f"git switch {BRANCH}", blocked["reason"])
            self.assertNotIn("receipt", blocked)
            ok, errors, unchanged = self.flow.complete(RID, stage)
            self.assertFalse(ok)
            self.assertIn("缺少回执", str(errors))
            self.assertEqual(unchanged, before)
            with patch.object(self, "action", return_value=issued):
                self.reject(stage, BRANCH, commit=head, tdd=[])
            self.assertEqual(self.state(), before)
            self.assertEqual(self.run_command("git", "branch", "--show-current"), original)
            self.run_command("git", "switch", BRANCH)
            self.assertEqual(self.action()["receipt"], issued["receipt"])
            self.accept(stage, commit=head)
        self.run_command("git", "switch", "--detach")
        with self.assertRaisesRegex(flow.FlowError, "游离.*git switch"):
            self.flow.engineering_check(RID, "unit", "PC", ENGINEERING_PLAN["commands"]["unit"])
        self.assertEqual(self.state()["engineering"]["results"], {})

    def test_design_commands_baseline_and_alternatives(self):
        self.start()
        self.assertIn("volvra-code-design", self.action()["skills"])
        self.reject("tech-design", "替代检查", tech_grade="light",
                    engineering_plan=dict(ENGINEERING_PLAN, exemptions={}))
        self.reject("tech-design", "上限", tech_grade="light",
                    engineering_plan=dict(ENGINEERING_PLAN, limits={"other": 2}))
        self.accept("tech-design", tech_grade="light")
        self.write(DESIGN, "事后改成另一种设计")
        self.assertEqual(self.action()["action"], "revision-required")

    def test_prepare_explains_both_setup_paths_without_activating_profile(self):
        (self.root / flow.KNOWLEDGE_DIR / "profile.md").unlink()
        self.flow.prepare(RID, auto=True)
        prepared = self.state()
        setup = self.action()["project_setup"]
        self.assertEqual(setup["skill"], "volvra-project-init")
        self.assertEqual(setup["new_phase"], "configuration")
        self.assertEqual(setup["new"], ["volvra-project-bootstrap"])
        self.assertEqual(self.flow.project_setup(RID)["project_setup"]["new_phase"], "baseline")
        self.assertEqual(self.flow.project_setup(RID, has_ui=True)["project_setup"]["new_phase"], "configuration")
        self.assertEqual(setup["existing"], ["volvra-project-onboarding"])
        self.assertTrue(self.flow.start(RID, False, False))
        self.assertFalse((self.root / flow.KNOWLEDGE_DIR / "profile.md").exists())
        self.write_profile(profile_text())
        self.assertNotIn("project_setup", self.action())
        self.assertEqual(self.state(), prepared)
        self.assertEqual(self.flow.start(RID, False, False), [])
        self.assertEqual(self.state()["mode"], "auto")

    def test_concurrent_change_requires_challenge_and_reproducible_case(self):
        self.start()
        plan = dict(ENGINEERING_PLAN, concurrency=True)
        self.reject("tech-design", "standard", tech_grade="light", engineering_plan=plan)
        self.reject("tech-design", "共享状态", tech_grade="standard", engineering_plan=plan)
        files = dict(HAPPY["tech-design"])
        files[DESIGN] += "\n共享状态：删除标志\n原子边界：同一事务争抢\n取消与恢复：撤销写入"
        self.accept("tech-design", tech_grade="standard", engineering_plan=plan, files=files)
        for stage in ("tech-review", "design-challenge", "test-planning", "test-case-review"):
            self.accept(stage)
        self.reject("implementation", "并发验证")
        files = dict(HAPPY["implementation"])
        files[SELF] += "\n并发验证：test_restore_first 在可控调度器验证写入顺序"
        self.accept("implementation", files=files)

    def test_author_cannot_hide_negative_or_conflicting_conclusion(self):
        self.implement()
        for note in ("结论：不可合入", "结论：可合入\n- **结论**：不可合入"):
            files = dict(HAPPY["implementation"])
            files[SELF] = note + "\n提交号：{commit}"
            self.reject("implementation", "结论", files=files)
        self.assertEqual(self.state()["engineering"]["trend"], [])
        self.accept("implementation")
        self.assertNotIn(SELF, self.action()["inputs"])
        self.assertNotIn("engineering/simplification.md", self.action()["inputs"])

    def test_new_project_rejects_over_limit_and_skipped_simplification(self):
        self.implement()
        self.assertIn("volvra-project-scaffold", self.action()["skills"])
        self.reject("implementation", "超过", measurements={"nesting": 5})
        self.reject("implementation", "不可跳过", skipped=[{"skill": "volvra-code-simplification", "reason": "小改"}])
        self.accept("implementation")

    def test_existing_project_no_increase_and_visible_debt(self):
        self.implement(dict(ENGINEERING_PLAN, baseline={"nesting": 6}), existing=True)
        self.assertNotIn("volvra-project-scaffold", self.action()["skills"])
        self.reject("implementation", "超过", measurements={"nesting": 7})
        self.accept("implementation", measurements={"nesting": 5})
        debt = dict(BLOCKER, level="debt", evidence="两处筛选条件重复")
        self.reject("engineering-review", "owner", findings=[debt], files=with_issue(False))
        self.accept("engineering-review", findings=[dict(debt, owner="相册组", trigger="再次扩展规则")],
                    files=with_issue(False))
        quality = self.flow.metrics(RID)["engineering"]
        self.assertEqual(quality["trend"][0]["delta"], {"nesting": -1})
        self.assertEqual(quality["open_debt"], ["ENG-01"])
        self.assertIn("再次扩展规则", self.flow.report(RID))

    def test_author_cannot_self_approve_or_degrade(self):
        self.implement()
        self.accept("implementation", executor="author")
        self.reject("engineering-review", "隔离", executor="author")
        text = flow.DEGRADED_NOTE + "\n" + HAPPY["engineering-review"][REVIEW]
        self.reject("engineering-review", "隔离", isolation="degraded", files={REVIEW: text})
        self.accept("engineering-review")

    def test_mixed_project_cannot_hide_new_code_in_old_baseline(self):
        self.start(existing=True)
        files = {**HAPPY["tech-design"], "engineering/investigation.md": "已核对旧模块"}
        args = dict(tech_grade="standard", files=files, design_guards=dict(GUARDS, scope="mixed"))
        self.reject("tech-design", "混合工程", **args)
        plan = dict(ENGINEERING_PLAN, baseline={"depth": 7, "new.depth": 5},
                    limits={"depth": 4, "new.depth": 4})
        self.reject("tech-design", "基线须为零", **args, engineering_plan=plan)
        plan["baseline"]["new.depth"] = 0
        self.accept("tech-design", **args, engineering_plan=plan)
        for stage in ("tech-review", "design-challenge", "test-planning", "test-case-review"):
            self.accept(stage)
        self.reject("implementation", "超过", measurements={"depth": 6, "new.depth": 5})
        self.accept("implementation", measurements={"depth": 7, "new.depth": 4})

    def test_review_feedback_is_frozen_and_issue_ids_match_exactly(self):
        self.implement()
        self.accept("implementation")
        self.reject("engineering-review", "隔离", executor="tech-design-session")
        self.accept("engineering-review", "fail", findings=[BLOCKER], files=with_issue(True))
        path = self.req / REVIEW
        original = path.read_bytes()
        self.write(REVIEW, "已通过")
        with self.assertRaisesRegex(flow.FlowError, "已变化"):
            self.action()
        path.write_bytes(original)
        self.git.head = C2
        self.accept("implementation", commit=C2)
        files = {REVIEW: with_issue(False)[REVIEW].replace("ENG-01", "ENG-010")}
        self.reject("engineering-review", "报告引用", commit=C2, files=files,
                    resolved={"ENG-01": "已核对修改"})

    def test_reject_reimplement_and_verify_original_finding(self):
        self.implement()
        self.accept("implementation")
        self.assertEqual(self.action()["review"]["scope"]["coverage"], "requirement")
        self.accept("engineering-review", "fail", findings=[BLOCKER], files=with_issue(True), executor="first")
        self.assertIn(REVIEW, self.action()["inputs"])
        self.reject("implementation", "新提交")
        self.git.head = C2
        self.accept("implementation", commit=C2, measurements={"nesting": 0})
        review = self.action()["review"]
        self.assertEqual((review["mode"], review["previous_commit"]), ("verify", C1))
        self.assertEqual(review["scope"]["coverage"], "requirement")
        self.assertEqual(tuple(self.action()["engineering"]["questions"]), ("复验范围",))
        self.reject("engineering-review", "隔离", commit=C2, executor="first")
        self.reject("engineering-review", "阻塞项", commit=C2, executor="second")
        self.accept("engineering-review", files={REVIEW: "提交号：{commit}\n评审结论：通过\n复验范围：ENG-01 恢复与清理时序"},
                    commit=C2, executor="second",
                    resolved={"ENG-01": "逆序操作已验证，恢复后未删除"})
        eng = self.flow.metrics(RID)["engineering"]
        self.assertEqual([r["commit"] for r in eng["trend"]], [C1, C2])
        self.assertEqual(eng["issues"]["ENG-01"]["resolution"]["commit"], C2)
        self.assertFalse(eng["blockers"])

    def test_review_scope_uses_submitted_diff_without_qa_materials(self):
        self.implement()
        self.accept("implementation")
        self.accept("engineering-review", "fail", findings=[BLOCKER], files=with_issue(True), executor="first")
        self.git.head = C2
        self.accept("implementation", commit=C2)
        state = self.state()
        state["delivery_risk"] = dict(level="cross-module", base=C1, build=C2, changed=["src/star.py"],
                                      direct=["star"], modules=["gallery", "star"], checks=[],
                                      requirement_base="a" * 40, requirement_changed=["src/old.py", "src/star.py"],
                                      qa_changed=["qa/private.py"], cases=["TC-hidden"])
        state["delta"] = {"full_reasons": [], "cases": ["TC-hidden"]}

        def review_scope(work):
            state["delivery_risk"] = work
            self.flow.save_state(RID, state)
            action = self.action()
            self.assertNotIn("TC-hidden", str(action["review"]))
            self.assertNotIn("qa/private.py", str(action["review"]))
            self.assertFalse(any(path.startswith("quality/") for path in action["inputs"]))
            return action["review"]["scope"]

        work = state["delivery_risk"]
        local = review_scope(work)
        self.assertEqual(local["coverage"], "delta")
        self.assertEqual((local["direct"], local["indirect"]), (["star"], ["gallery"]))
        self.assertEqual((local["base"], local["changed"]), (C1, ["src/star.py"]))
        for change in (dict(level="system"), dict(level="high-risk"), dict(unknown=["src/star.py"]),
                       dict(checks=["star"]), dict(changed=None), dict(base=None)):
            with self.subTest(change=change):
                scope = review_scope(dict(work, **change))
                self.assertEqual(scope["coverage"], "requirement")
                self.assertEqual(scope["base"], "a" * 40)
                self.assertIn("src/old.py", scope["changed"])
        state["delta"]["full_reasons"] = ["全局模块"]
        self.assertEqual(review_scope(work)["coverage"], "requirement")

    def test_build_gate_cannot_pass_on_report_alone_and_can_return(self):
        self.implement()
        self.accept("implementation")
        with self.assertRaises(flow.FlowError):
            self.flow.engineering_check(RID, "build", "PC", ["python"])
        self.accept("engineering-review")
        self.reject("build-check", "缺少当前轮次")
        negative = {BUILD: HAPPY["build-check"][BUILD].replace("可提测", "不可提测")}
        self.reject("build-check", "不一致", files=negative)
        self.accept("build-check", "fail", files=negative)
        self.assertEqual(self.action()["stage"], "implementation")
        self.assertIn(BUILD, self.action()["inputs"])
        self.assertNotIn("engineering-review", self.state()["completed"])
        self.git.head = C2
        self.accept("implementation", commit=C2)
        self.assertEqual(self.action()["stage"], "engineering-review")

    def test_worktree_and_commit_drift(self):
        self.init_project()
        self.implement()
        head = self.commit_implementation()
        (self.root / "dirty.py").touch()
        self.reject("implementation", "未提交", commit=head)
        (self.root / "dirty.py").unlink()
        self.reject("implementation", "完整 HEAD", commit=head[:8])
        self.accept("implementation", commit=head)
        self.accept("engineering-review", commit=head)
        (self.root / "new.py").touch()
        with self.assertRaisesRegex(flow.FlowError, "未提交"):
            self.flow.engineering_check(RID, "unit", "PC", ENGINEERING_PLAN["commands"]["unit"])

    def test_no_merge_or_smoke_failure_may_pass(self):
        self.implement()
        self.accept("implementation")
        self.accept("engineering-review")
        for key, reason in (("合入检查", "失败"), ("工程自测", "未执行")):
            body = HAPPY["build-check"][BUILD].replace(key + "：通过", key + "：" + reason)
            self.reject("build-check", key, files={BUILD: body})

    def test_unchecked_review_cannot_pass(self):
        self.implement()
        self.accept("implementation")
        report = HAPPY["engineering-review"][REVIEW]
        self.reject("engineering-review", "可读性", files={
            REVIEW: report.replace("筛选条件直接使用删除时间", "未核查")})
        self.accept("engineering-review", files={
            REVIEW: report.replace("筛选条件直接使用删除时间", "核对清理入口，撤权后未执行写入")})

    def test_success_prefix_does_not_override_missing_verification(self):
        self.implement()
        self.accept("implementation")
        self.accept("engineering-review")
        for key, reason in (("合入检查", "未核查主干"), ("工程自测", "主流程未执行，未保留任何记录")):
            body = HAPPY["build-check"][BUILD].replace(key + "：通过，", key + "：通过，" + reason + "，")
            self.reject("build-check", key, files={BUILD: body})

    def test_failed_command_remains_visible_and_blocks_build(self):
        commands = dict(ENGINEERING_PLAN["commands"], unit=[sys.executable, "-c", "raise SystemExit(3)"])
        head = self.real_build(dict(ENGINEERING_PLAN, commands=commands))
        self.reject("build-check", "unit 工程检查未通过", commit=head)
        self.assertEqual(self.action()["engineering"]["results"]["unit"]["exit_code"], 3)

    def test_real_tool_output_must_match_measurements(self):
        command = [sys.executable, "-c", """print('VOLVRA_METRICS {"nesting": 3}')"""]
        commands = dict(ENGINEERING_PLAN["commands"], complexity=command)
        exempt = dict(ENGINEERING_PLAN["exemptions"])
        del exempt["complexity"]
        plan = dict(ENGINEERING_PLAN, commands=commands, exemptions=exempt, measure_from={"nesting": "complexity"})
        head = self.real_build(plan)
        self.reject("build-check", "实测 nesting", commit=head)

    def test_qa_cannot_reuse_author_or_accept_changed_logs(self):
        head = self.real_build()
        state = self.accept("build-check", commit=head)
        self.reject("verification", "不能复用", commit=head, executor=state["engineering"]["authors"][0])
        path = state["engineering"]["results"]["static"]["log"]
        self.write(path, "伪造通过")
        self.reject("verification", "日志", commit=head, collect=False)

    def test_fix_author_cannot_retest_own_defect(self):
        state = {"engineering": {"authors": ["fix-author"], "reviews": []},
                 "quality": {"delivery": {"tasks": {"retest": {"executor": "fix-author"}}}}}
        with self.assertRaisesRegex(ValueError, "不能复用"):
            flow.engineering_quality.validate(self.req, state, {
                "verdict": "fail", "stage": "verification", "executor": "qa-owner",
            }, self.git)

    def test_run_project_tests_and_compare_tool_measurement_across_gates(self):
        self.init_project()
        (self.root / "test_retention.py").write_text(
            "from unittest import TestCase\nfrom retention import expired\n"
            "class Retention(TestCase):\n    def test_boundary(self):\n"
            "        self.assertTrue(expired(30))\n        self.assertFalse(expired(29))\n", encoding="utf-8")
        self.run_command("git", "add", "test_retention.py")
        self.run_command("git", "-c", "user.name=FlowTest", "-c", "user.email=test@example.invalid",
                         "-c", "commit.gpgsign=false", "commit", "--quiet", "-m",
                         "test: 添加示例边界测试\n\n修改点：\n- 覆盖保留期边界")
        commands = {
            "build": [sys.executable, "-m", "py_compile", "retention.py"],
            "static": [sys.executable, "-m", "tabnanny", "retention.py"],
            "unit": [sys.executable, "-m", "unittest", "discover"],
            "regression": [sys.executable, "-m", "unittest", "test_retention.Retention.test_boundary"],
            "complexity": [sys.executable, "-c", (
                "import ast,json,pathlib; tree=ast.parse(pathlib.Path('retention.py').read_text()); "
                "print('VOLVRA_METRICS',json.dumps({'branches':sum(isinstance(n,ast.If) for n in ast.walk(tree))}))")],
        }
        plan = dict(ENGINEERING_PLAN, commands=commands, baseline={"branches": 0}, limits={"branches": 4},
                    measure_from={"branches": "complexity"}, exemptions={"duplication": "检查函数复用", "architecture": "单模块"})
        self.implement(plan)
        head = self.commit_implementation()
        self.accept("implementation", commit=head, measurements={"branches": 0})
        self.accept("engineering-review", commit=head)
        for kind, command in commands.items():
            entry = self.flow.engineering_check(RID, kind, "PC", command)
            if kind == "unit":
                self.assertIn(b"Ran 1 test", (self.req / entry["log"]).read_bytes())
        self.accept("build-check", commit=head)
        self.assertTrue(self.flow.metrics(RID)["engineering"]["trend"][0]["checked"])
        self.accept("verification", commit=head)
        self.accept("product-acceptance", commit=head)
        self.reject("quality-review", "不能复用", commit=head, executor="implementation-session")
        self.accept("quality-review", commit=head)
        self.accept("release-gate", commit=head)

    def test_source_drift_after_build_cannot_get_qa_evidence_or_pass(self):
        head = self.real_build()
        self.accept("build-check", commit=head)
        sample = self.sample_evidence()
        self.flow.record_evidence(RID, "TC-01", build=head, environment="PC", summary="边界", status="passed", **sample)
        (self.root / "local.py").touch()
        with self.assertRaisesRegex(flow.FlowError, "未提交"):
            self.flow.record_evidence(RID, "TC-01", build=head, environment="PC", summary="边界", status="passed", **sample)
        self.reject("verification", "未提交", commit=head, collect=False)
        self.run_command("git", "add", "local.py")
        self.run_command("git", "-c", "user.name=FlowTest", "-c", "user.email=test@example.invalid",
                         "-c", "commit.gpgsign=false", "commit", "--quiet", "-m",
                         "test: 模拟提测后修改\n\n修改点：\n- 增加测试文件")
        self.reject("verification", "HEAD 已变化", commit=head, collect=False)

    def test_design_blocker_allows_only_independently_reviewed_candidates(self):
        old = self.real_build()
        self.accept("build-check", commit=old)
        self.flow.record_evidence(RID, "TC-01", build=old, environment="PC", summary="提前清理",
                                  status="failed", **self.sample_evidence(failed=True))
        files = {**HAPPY["verification"], "quality/defects.md": DEFECT + DEFECT.replace("BUG-01", "BUG-02")}
        self.accept("verification", "fail", files=files, commit=old, collect=False,
                    blocking_issues=[ISSUE, dict(ISSUE, id="BUG-02")])
        self.flow.revise(RID, "tech", "重新设计分享边界")
        self.flow.pause(RID, "用户要求暂停")
        self.assertFalse(self.action()["recovery"]["runnable"])
        self.flow.resume(RID, "按原要求复核")
        self.flow.stages["tech-design"]["max_loops"] = 0
        state = self.accept("tech-design", "fail", tech_grade="light",
                            blocking_issues=[{"id": "TR-01", "severity": "P0", "open": True}])
        self.assertFalse(state["pause"]["needs_answer"])
        task, = self.action()["recovery"]["runnable"]
        self.assertEqual(task["step"], "candidate")
        new = self.commit_sample()
        batch = {"step": "candidate", "executor": "repair-session", "revision": 1,
                 "commit": new, "base": old, "independence": "清理日期计算不触及受阻的分享授权",
                 "fixes": [FIX], "blocked_fixes": [{"id": "BUG-02", "reason": "撤权风险", "unblock": "重评方案"}]}
        for patch_data in ({"revision": 0}, {"base": new}, {"blocked_fixes": []}, {"commit": old}):
            with self.assertRaises(flow.FlowError):
                self.flow.repair_batch(RID, {**batch, **patch_data})
        self.flow.repair_batch(RID, batch)
        task, = self.action()["recovery"]["runnable"]
        self.assertEqual(task["step"], "review")
        self.assertEqual(task["fix_ids"], ["BUG-01"])
        self.assertEqual(task["must_hold"], ["BUG-02"])
        report = self.req / "quality/defects.md"
        original = report.read_bytes()
        report.write_bytes(original + b"changed")
        self.assertFalse(self.action()["recovery"]["runnable"])
        report.write_bytes(original)
        with self.assertRaises(flow.FlowError):
            self.flow.resume(RID, "补充证明")
        review = {"step": "review", "executor": "repair-session", "isolation": "isolated",
                  "verdict": "pass", "commit": new, "revision": 1, "evidence": "核对清理边界回归记录"}
        with self.assertRaises(flow.FlowError):
            self.flow.repair_batch(RID, review)
        state = self.flow.repair_batch(RID, dict(review, executor="candidate-reviewer"))
        checks = self.action()["recovery"]["runnable"]
        self.assertEqual([task["step"] for task in checks], ["qa-retest"])
        self.assertEqual(checks[0]["commit"], new)
        self.assertEqual(checks[0]["scope"], ["BUG-01"])
        with self.assertRaisesRegex(ValueError, "不能代改"):
            flow.engineering_quality.author(self.req, state, dict(commit=new, executor="candidate-reviewer"))
        self.assertEqual(state["status"], "paused")
        self.assertIsNone(state["build_commit"])
        self.assertEqual({b["status"] for b in state["quality"]["defects"].values()}, {"open"})
        self.flow.resume(RID, "新的撤权实现可验证，开始复核")
        self.assertEqual(self.action()["stage"], "tech-design")

    def test_review_return_during_fix_reopens_original_defect(self):
        old = self.real_build()
        self.accept("build-check", commit=old)
        self.flow.record_evidence(RID, "TC-01", build=old, environment="PC", summary="提前清理",
                                  status="failed", **self.sample_evidence(failed=True))
        files = {**HAPPY["verification"], "quality/defects.md": DEFECT}
        files["quality/acceptance-test.md"] = "结论：不可交出\n构建 {c7}\n{results}"
        self.accept("verification", "fail", files=files, commit=old, collect=False, blocking_issues=[ISSUE],
                    conclusions={"quality/volvra-code-review.md": "pass", "quality/acceptance-test.md": "fail"})
        issued = self.action()
        self.assertEqual(issued["target_branch"], BRANCH)
        self.run_command("git", "-c", "user.name=FlowTest", "-c", "user.email=test@example.invalid",
                         "-c", "commit.gpgsign=false", "commit", "--allow-empty", "-m",
                         "test: 模拟修复提交\n\n修改点：\n- 生成首次复验版本")
        new = self.run_command("git", "rev-parse", "HEAD")
        self.run_command("git", "switch", "-c", "other")
        self.assertEqual(self.action()["action"], "branch-required")
        with patch.object(self, "action", return_value=issued):
            self.reject("fix", BRANCH, commit=new, fixes=[FIX])
        self.assertEqual(self.state()["build_commit"], old)
        self.run_command("git", "switch", BRANCH)
        self.accept("fix", commit=new, fixes=[FIX])
        self.accept("engineering-review", "fail", commit=new, files=with_issue(True),
                    findings=[BLOCKER], executor="fix-reviewer")
        self.assertEqual(self.action()["stage"], "fix")
        self.assertEqual(self.action()["quality"]["fix_ids"], [ISSUE["id"]])
        self.reject("fix", "新提交", commit=new, fixes=[FIX])
