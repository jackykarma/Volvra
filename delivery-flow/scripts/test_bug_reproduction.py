"""独立 Bug 的原版失败和修复版验证必须来自两次不同的执行。"""
import json
import subprocess
import sys
import tempfile
import unittest
from copy import deepcopy
from pathlib import Path

import defect_tracking
import flow_policy
from flow_git import GitOps
from test_flow import ENGINEERING_PLAN, HAPPY, RID, FlowCase, flow
from test_routed_flow import BUG, facts


CASES = ["TC-01", "TC-02", "TC-03"]
PATH = "quality/reproduction/original.json"
REPORT = "quality/reproduction.md"
FIX = {"id": "BUG-1", "root_cause": "目录为空", "change": "处理空目录",
       "regression": "test_empty", "before": "原版失败", "after": "已通过"}


class BugReproduction(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.req = self.root / "workspace" / "sample"
        self.git = GitOps(self.root)
        self.run_git("init", "-q")
        self.a = self.commit("A")
        self.b = self.commit("B")
        self.run_git("switch", "-c", "artifact/sample", self.a)
        self.state = {
            "entry_version": 1, "routing": {"kind": "bug", "red_lines": [], "risk_review": {"unknown": []}},
            "entry_clauses": ["4.1.1"], "status": "running", "revision": 0, "mode": "auto",
            "stage": "bug-reproduce", "requirement_id": "sample", "delivery_base": self.a,
            "build_commit": None, "quality": {"version": 2, "defects": {}},
            "engineering": {"authors": [], "reviews": [], "designers": []},
            "evidence": {"runs": {}}, "completed": [], "flags": {},
        }
        self.data = dict(outcome="confirmed", severity="P0", baseline_commit=self.a, environment="Android 15",
                         source="导出规范 4.1.1", clause_ids=["4.1.1"], steps="点导出", actual="崩溃",
                         expected="空列表提示", evidence=[PATH], red_lines=[])
        self.write_reproduction()

    def run_git(self, *args):
        subprocess.run(["git", *args], cwd=self.root, check=True, capture_output=True)

    def commit(self, name):
        (self.root / "sample.txt").write_text(name)
        self.run_git("add", "sample.txt")
        self.run_git("-c", "user.email=qa@example.org", "-c", "user.name=QA", "-c", "commit.gpgsign=false",
                     "commit", "-qm", f"test: 设置复现基线\n\n修改点：\n- 将 sample.txt 的值设为 {name}")
        return self.git.head_commit()

    def write(self, name, body):
        path = self.req / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(body, encoding="utf-8")

    def write_reproduction(self):
        self.write(REPORT, f"{self.a} 4.1.1 {self.data['outcome']} 原版核对")
        self.write(self.data["evidence"][0], json.dumps(self.data, ensure_ascii=False))

    def validate(self, stage="bug-reproduce", **extra):
        import bug_reproduction
        self.state["stage"] = stage
        receipt = dict(stage=stage, verdict="pass", executor="qa-" + stage, isolation="isolated", attempt=1,
                       artifacts=[REPORT], blocking_issues=[])
        if stage == "bug-reproduce":
            receipt["reproduction"] = deepcopy(self.data)
        receipt.update(extra)
        candidate = deepcopy(self.state)
        bug_reproduction.validate(self.req, candidate, receipt, self.git, "today")
        self.state = candidate

    def test_first_fix_uses_real_original_even_after_engineering_rejection(self):
        bug = {"history": [{"build": self.a, "stage": "bug-reproduce", "status": "open"}],
               "status": "open", "cases": CASES}
        self.state["quality"]["defects"]["BUG-1"] = bug
        self.state["stage"] = "fix"
        for commit in (self.b, "f" * 40):
            try:
                defect_tracking.fixes(self.state, dict(commit=commit, fixes=[FIX], attempt=1), "now")
            except StopIteration:
                self.fail("未找到 bug-reproduce 的原版失败记录")
            self.assertEqual(bug["history"][-1]["compare_build"], self.a)
            defect_tracking.revise(self.state, "工程评审退回", "now")
        bug["history"].append({"build": self.b, "stage": "verification", "status": "reopened"})
        defect_tracking.fixes(self.state, dict(commit="c" * 40, fixes=[FIX], attempt=2), "now")
        self.assertEqual(bug["history"][-1]["compare_build"], self.b)

    def test_scope_restrictions_before_plan_apply_to_original(self):
        flow_policy.record(self.state, dict(scope="导出", actor="human", rule="defer", reason="暂不验证"), "now")
        with self.assertRaisesRegex(ValueError, "延期"):
            self.validate()
        flow_policy.record(self.state, dict(scope="导出", actor="human", rule="physical-only", reason="仅真机"), "now")
        with self.assertRaisesRegex(ValueError, "真机"):
            self.validate()

    def test_unverified_reopen_does_not_replace_failed_baseline(self):
        bug = {"history": [{"stage": "bug-reproduce", "status": "open", "build": self.a},
                           {"stage": "fix", "status": "pending-retest", "compare_build": self.a, "build": self.b}],
               "status": "pending-retest", "cases": CASES}
        self.state["stage"] = "verification"
        result = {"对照构建": self.a, "修复构建": self.b, "结论": "未修复，重开", "复验用例": "、".join(CASES)}
        with self.assertRaisesRegex(ValueError, "失败"):
            defect_tracking.retest(self.state, dict(commit=self.b, attempt=1), "BUG-1", bug, result,
                                   {tc: {"status": "unverified"} for tc in CASES}, list, "now")

    def test_wrong_base_original_and_unisolated_qa_are_rejected(self):
        for override in ({"isolation": "degraded"}, {"reproduction": dict(self.data, baseline_commit=self.b)},
                         {"reproduction": dict(self.data, clause_ids=["4.9.9"])},
                         {"reproduction": dict(self.data, evidence=["../sample.txt"])},
                         {"reproduction": dict(self.data, severity="建议")}, {"commit": self.a}):
            with self.subTest(override=override), self.assertRaises(ValueError):
                self.validate(**override)
        self.write(PATH, json.dumps(dict(self.data, actual=self.data["expected"])))
        with self.assertRaises(ValueError):
            self.validate()

    def plan(self, ids=CASES):
        self.write("quality/defects.md", f"""## BUG-1 导出空列表闪退
- 构建：{self.a}
- 级别：P0
- 定级理由：主路径崩溃
- 关联用例：{'、'.join(ids)}
- 版本与环境：Android 15
- 前置条件与数据构造：空列表
- 复现步骤：点导出
- 实际结果：崩溃
- 期望结果：空列表提示
- 证据：{PATH}
- 复现率与触发条件：2/2
- 影响面：无照片时
- 来源：导出规范 4.1.1
""")
        self.state["evidence"]["plan"] = dict(sha256="1" * 64,
            cases=[{"id": tc, "clauses": ["4.1.1"], "priority": "P0"} for tc in CASES],
            signatures={tc: tc for tc in CASES})
        self.validate("test-planning", artifacts=["quality/defects.md"])

    def test_review_is_atomic_and_cannot_register_a_second_ticket(self):
        self.validate()
        self.assertIsNone(self.state["build_commit"])
        self.assertEqual(self.state["evidence"]["runs"], {})
        self.assertEqual(self.state["quality"]["defects"], {})
        with self.assertRaises(ValueError):
            self.plan(["TC-01"])
        self.plan()
        self.assertEqual(self.state["quality"]["defects"], {})
        with self.assertRaises(ValueError):
            self.validate("test-case-review", executor="qa-test-planning")
        self.validate("test-case-review", verdict="fail")
        self.assertEqual(self.state["quality"]["defects"], {})
        self.plan()
        self.validate("test-case-review")
        self.state["revision"] += 1
        self.plan()
        self.validate("test-case-review")
        self.assertEqual(list(self.state["quality"]["defects"]), ["BUG-1"])
        bug = self.state["quality"]["defects"]["BUG-1"]
        self.assertEqual((bug["status"], bug["cases"]), ("open", CASES))
        self.assertEqual(len(bug["history"]), 1)
        self.assertEqual(bug["history"][0]["stage"], "bug-reproduce")
        self.assertEqual(bug["history"][0]["build"], self.a)

    def test_review_rechecks_plan_report_and_original_bytes(self):
        self.validate()
        self.plan()
        for path in (PATH, "quality/defects.md", REPORT):
            original = (self.req / path).read_bytes()
            self.write(path, "被替换")
            with self.subTest(path=path), self.assertRaises(ValueError):
                self.validate("test-case-review")
            (self.req / path).write_bytes(original)
        self.state["evidence"]["plan"]["sha256"] = "2" * 64
        with self.assertRaises(ValueError):
            self.validate("test-case-review")

    def test_changed_counterexample_requires_fresh_original_evidence(self):
        self.validate()
        self.plan()
        self.validate("test-case-review", verdict="fail")
        plan = self.state["evidence"]["plan"]
        plan["cases"][0]["priority"] = "P1"
        with self.assertRaisesRegex(ValueError, "P0"):
            self.validate("test-planning", artifacts=["quality/defects.md"])
        plan["cases"][0]["priority"] = "P0"
        plan["signatures"]["TC-01"] = signature = "f" * 64
        with self.assertRaisesRegex(ValueError, "reproduction_update"):
            self.validate("test-planning", artifacts=["quality/defects.md"])
        update = dict(signature=signature, evidence=[PATH])
        with self.assertRaisesRegex(ValueError, "原版"):
            self.validate("test-planning", artifacts=["quality/defects.md"], reproduction_update=update)
        filename = "quality/reproduction/recheck.json"
        update["evidence"] = [filename]
        self.write(filename, json.dumps(dict(self.data, signature=signature)))
        self.validate("test-planning", artifacts=["quality/defects.md"], reproduction_update=update)
        self.write(filename, "旧反例")
        with self.assertRaisesRegex(ValueError, "改变"):
            self.validate("test-case-review")
        self.write(filename, json.dumps(dict(self.data, signature=signature)))
        self.validate("test-case-review")
        self.assertIn(PATH, self.state["quality"]["reproduction"]["evidence"])

    def test_fix_requires_new_descendant_and_independent_author(self):
        self.validate()
        self.plan()
        self.validate("test-case-review")
        self.state["stage"] = "fix"
        receipt = dict(commit=self.b, fixes=[FIX], attempt=1)
        defect_tracking.fixes(self.state, receipt, "now")
        with self.assertRaisesRegex(ValueError, "复现|作者"):
            self.validate("fix", **receipt, executor="qa-bug-reproduce")
        self.validate("fix", **receipt, executor="author")
        self.run_git("switch", "--orphan", "unrelated")
        unrelated = self.commit("unrelated")
        with self.assertRaises(ValueError):
            self.validate("fix", commit=unrelated, fixes=[FIX], executor="author")

    def test_after_closure_ux_return_and_tech_revision_allow_only_real_followup_changes(self):
        import bug_reproduction
        self.validate()
        self.plan()
        self.validate("test-case-review")
        self.state["stage"] = "fix"
        with self.assertRaisesRegex(ValueError, "至少修复"):
            self.validate("fix", commit=self.b, fixes=[], executor="author")
        receipt = dict(commit=self.b, fixes=[FIX], attempt=1)
        defect_tracking.fixes(self.state, receipt, "now")
        self.validate("fix", **receipt, executor="author")
        bug = self.state["quality"]["defects"]["BUG-1"]
        self.state["stage"] = "verification"
        result = {"对照构建": self.a, "修复构建": self.b, "结论": "关单", "复验用例": "、".join(CASES),
                  "回归保护用例": FIX["regression"], "证据": "三份回读", "修复前对照": "可复现，导出空列表崩溃",
                  **{key: "通过，按步骤逐项核对" for key in defect_tracking.CHECKS}}
        defect_tracking.retest(self.state, dict(commit=self.b, attempt=1, isolation="isolated"), "BUG-1", bug,
                               result, {tc: {"status": "passed"} for tc in CASES}, list, "now")
        closed = deepcopy(bug)
        other = self.commit("other")
        self.run_git("switch", "--detach", self.b)
        self.run_git("-c", "user.email=qa@example.org", "-c", "user.name=QA", "-c", "commit.gpgsign=false",
                     "commit", "--allow-empty", "-qm", "test: 模拟空提交\n\n修改点：\n- 核对关单后的差异检查")
        empty = self.git.head_commit()
        head = self.commit("followup")
        self.state["stage"] = "fix"
        for revised in (False, True):
            with self.subTest(tech_revision=revised):
                self.state.update(build_commit=None if revised else self.b, revision=int(revised))
                action = {"stage": "fix"}
                bug_reproduction.dispatch(self.req, self.state, action)
                self.assertEqual(action["reproduction"]["followup_base"], self.b)
                for invalid in (other, self.b, empty):
                    with self.assertRaisesRegex(ValueError, "新代码差异"):
                        self.validate("fix", commit=invalid, fixes=[], executor="author")
                receipt = dict(commit=head, fixes=[], attempt=2, executor="author")
                defect_tracking.fixes(self.state, receipt, "now")
                self.validate("fix", **receipt)
                self.assertEqual(self.state["quality"]["defects"]["BUG-1"], closed)
        self.state["quality"]["defects"]["BUG-2"] = {"status": "open"}
        with self.assertRaisesRegex(ValueError, "至少修复"):
            self.validate("fix", commit=head, fixes=[], executor="author")

    def test_terminal_results_require_each_entry_clause_in_receipt_report_and_originals(self):
        self.state["entry_clauses"].append("4.1.2")
        self.data.pop("severity")
        for outcome in ("already-fixed", "no-product-defect"):
            with self.subTest(outcome=outcome):
                self.state["quality"].pop("reproduction_history", None)
                self.data.update(outcome=outcome, actual=self.data["expected"])
                self.write_reproduction()
                with self.assertRaisesRegex(ValueError, r"4\.1\.2"):
                    self.validate()
                both = dict(self.data, clause_ids=["4.1.2", "4.1.1"])
                self.write(REPORT, f"{self.a} 4.1.1 4.1.20 {outcome}")
                with self.assertRaisesRegex(ValueError, "报告"):
                    self.validate(reproduction=both)
                self.write(REPORT, f"{self.a} 4.1.1 4.1.2 {outcome}")
                with self.assertRaisesRegex(ValueError, r"4\.1\.2"):
                    self.validate(reproduction=both)
                self.assertNotIn("reproduction_history", self.state["quality"])
                # 保留第一条的原件，只为缺失条款补查。
                extra = "quality/reproduction/second.log"
                self.write(extra, f"{self.a} Android 15 空列表提示 4.1.2")
                self.validate(reproduction=dict(both, evidence=[PATH, extra]))
                entry = self.state["quality"]["reproduction_history"][0]
                self.assertEqual(set(entry["evidence"]), {PATH, extra})

    def test_verified_retest_gap_allows_handoff_but_never_positive_release(self):
        self.validate()
        self.plan()
        self.validate("test-case-review")
        bug = self.state["quality"]["defects"]["BUG-1"]
        bug["status"] = "pending-retest"
        with self.assertRaisesRegex(ValueError, "关单"):
            self.validate("verification")
        self.state["quality"]["delivery"] = {"pending_retests": ["BUG-1"]}
        for stage in ("verification", "product-acceptance", "quality-review"):
            self.validate(stage)
        self.validate("release-gate", verdict="fail")
        with self.assertRaisesRegex(ValueError, "关单"):
            self.validate("release-gate")
        self.state["quality"]["defects"]["BUG-1"]["status"] = "reopened"
        with self.assertRaisesRegex(ValueError, "关单"):
            self.validate("verification")

    def test_confirmed_can_report_first_failure_before_other_checks(self):
        self.state["entry_clauses"].append("4.1.2")
        self.validate()
        self.assertEqual(self.state["quality"]["reproduction"]["clause_ids"], ["4.1.1"])

    def test_terminal_physical_policy_requires_each_clause_on_device(self):
        flow_policy.record(self.state, dict(scope="导出", actor="human", rule="physical-only", reason="仅真机"), "now")
        self.state["entry_clauses"].append("4.1.2")
        self.data.pop("severity")
        self.data.update(outcome="already-fixed", actual=self.data["expected"], clause_ids=["4.1.1", "4.1.2"])
        self.write(REPORT, f"{self.a} 4.1.1 4.1.2 already-fixed")
        extra = "quality/reproduction/second.json"
        self.data["evidence"].append(extra)
        self.write(PATH, json.dumps(dict(self.data, clause_ids=["4.1.1"], device_kind="physical")))
        self.write(extra, json.dumps(dict(self.data, clause_ids=["4.1.2"], device_kind="emulator")))
        with self.assertRaisesRegex(ValueError, r"4\.1\.2"):
            self.validate()
        self.write(extra, json.dumps(dict(self.data, clause_ids=["4.1.2"], device_kind="physical")))
        self.validate()

    def test_terminal_result_cannot_hide_decisions_or_knowledge_review(self):
        self.data.pop("severity")
        for outcome in ("no-product-defect", "already-fixed"):
            self.data.update(outcome=outcome, actual=self.data["expected"])
            self.write_reproduction()
            with self.subTest(outcome=outcome):
                with self.assertRaisesRegex(ValueError, "needs-human"):
                    self.validate(human_decisions=["确认目标版本"])
                self.state["knowledge_usage"] = [dict(stage="bug-reproduce", attempt=1, needs_review=True)]
                with self.assertRaisesRegex(ValueError, "needs-human"):
                    self.validate()
                self.assertNotIn("reproduction_history", self.state["quality"])
                self.state.pop("knowledge_usage")
        self.state["knowledge_usage"] = [dict(stage="bug-reproduce", attempt=1, needs_review=True)]
        self.validate(attempt=2)

    def test_unconfirmed_result_is_not_a_repaired_bug(self):
        self.validate(verdict="fail", reproduction=dict(outcome="inconclusive", reason="缺设备", next_step="补真机"))
        self.assertNotIn("reproduction", self.state["quality"])
        self.data.update(outcome="expected-behavior", actual="空列表提示")
        self.data.pop("severity")
        self.write_reproduction()
        with self.assertRaisesRegex(ValueError, "脱敏"):
            self.validate(reproduction=dict(self.data, source="user@example.org"))
        self.validate()
        self.assertNotIn("reproduction", self.state["quality"])
        self.write("bug-assessment.md", "expected-behavior 符合现行承诺 no-change")
        self.validate("bug-assessment", assessment="no-change", artifacts=["bug-assessment.md"])
        self.data["outcome"] = "no-product-defect"
        self.data["evidence"] = ["quality/reproduction/assessed.json"]
        self.write_reproduction()
        self.state["quality"]["pending_findings"] = {"BUG-2": {}}
        with self.assertRaises(ValueError):
            self.validate()
        self.state["quality"].pop("pending_findings")
        self.validate()
        self.assertEqual(self.state["quality"]["defects"], {})
        self.assertIsNone(self.state["build_commit"])


class BugJourney(FlowCase):
    def commit_settings(self, expression):
        (self.root / "settings.py").write_text(f"def export(items):\n    return {expression}\n", encoding="utf-8")
        self.run_command("git", "add", "settings.py")
        self.run_command("git", "-c", "user.name=FlowTest", "-c", "user.email=test@example.invalid",
                         "-c", "commit.gpgsign=false", "commit", "--quiet", "-m",
                         "test: 设置导出样例\n\n修改点：\n- 在 settings.py 设置导出样例的空列表行为")
        return self.git.head_commit()

    def checked(self, stage, **extra):
        ok, errors, state = self.advance(stage, **extra)
        self.assertTrue(ok, (stage, errors))
        return state

    def verify_export(self, cmd, head, comparison, *, failed=False):
        for kind, command in ENGINEERING_PLAN["commands"].items():
            self.flow.engineering_check(RID, kind, "PC", command)
        self.checked("build-check", commit=head)
        self.assertEqual(self.action()["quality"]["retest_ids"], ["BUG-1"])
        for case, value, expected in zip(CASES, ("[]", "list(filter(bool, [None]))", "['x']"), ("empty", "empty", "x")):
            result = self.run_command(*cmd[:-1], cmd[-1].replace("export([])", f"export({value})"))
            self.write("run.log", f"export({value}) => {result}")
            self.write("readback.json", json.dumps(dict(actual=result, expected=expected)))
            self.flow.record_evidence(RID, case, build=head, environment="PC", summary="核对导出返回值",
                                      status="passed" if result == expected else "failed",
                                      log=self.req / "run.log", readback=self.req / "readback.json")
        retest = f"""## BUG-1 空结果导出崩溃
- 对照构建：{comparison}
- 修复构建：{head}
- 复验用例：{'、'.join(CASES)}
- 修复前对照：可复现，运行导出反例
- 原始反例：通过，空列表返回 empty
- 变体：通过，过滤后为空时返回 empty
- 相邻行为回归：{'失败，非空列表返回最后一项的长度' if failed else '通过，正常返回首项'}
- 各来源确认：通过，核实原始反馈
- 回归保护用例：{FIX['regression']}
- 证据：当前构建的三份回读结果
- 结论：{'部分修复，重开' if failed else '关单'}
"""
        files = {**HAPPY["verification"], "quality/retest.md": retest}
        if failed:
            files["quality/acceptance-test.md"] = "结论：不可交出\n构建 {c7}\n{results}"
            return self.checked("verification", files=files, commit=head, collect=False, verdict="fail",
                                conclusions={"quality/volvra-code-review.md": "pass",
                                             "quality/acceptance-test.md": "fail"})
        return self.checked("verification", files=files, commit=head, collect=False)

    def test_original_failure_to_independent_retest_in_git(self):
        self.init_project()
        self.flow = flow.Flow(self.root, flow.load_json(flow.DEFAULT_CONFIG), self.git)
        base = self.commit_settings("items[0]")
        self.write("sources/request.md", "空相册导出崩溃")
        for rel in ("prd.md", "volvra-prd-review.md"):
            (self.req / rel).unlink()
        self.flow.prepare(RID, auto=True, routing_data=facts("bug"))
        self.write("bug.md", BUG)
        self.assertEqual(self.flow.start(RID, False, True), [])
        self.assertEqual(self.action()["reproduction"]["baseline_commit"], base)
        script = ("from settings import export\ntry: print(export([]))\n"
                  "except IndexError: print('IndexError')")
        cmd = [sys.executable, "-B", "-c", script]
        self.assertEqual(self.run_command(*cmd), "IndexError")
        data = dict(outcome="confirmed", baseline_commit=base, severity="P0", clause_ids=["4.1.1"],
                    actual="IndexError", expected="empty", steps="导出空列表", source="已有产品约定",
                    environment="PC", red_lines=[], evidence=[PATH])
        self.write(PATH, json.dumps(data))
        state = self.checked("bug-reproduce", files={REPORT: f"{base} 4.1.1 confirmed"},
                             executor="baseline-qa", reproduction=data)
        self.assertIsNone(state["build_commit"])
        self.assertEqual(state["stage"], "tech-design")
        tech = {**HAPPY["tech-design"], "engineering/investigation.md": "读取空列表首项时抛出异常"}
        self.checked("tech-design", tech_grade="standard", files=tech, slice_plan=self.single_slice("空列表安全导出"))
        for stage in ("tech-review", "design-challenge"):
            self.checked(stage, **({"slice_review": {"S1": "覆盖空列表和正常导出，分支可撤回"}}
                                   if stage == "tech-review" else {}))
        files = dict(HAPPY["test-planning"])
        text = files["quality/test-cases.md"].split("### TC-01")[0]
        for tc, title in zip(CASES, ("空列表", "过滤后为空", "正常列表")):
            text += f"""### {tc} {title}
- 追溯：4.1.1
- 取证：data
- 优先级：P0
- 前置条件与数据构造：构造{title}样本
- 步骤：导出{title}
- 预期结果（应发生）：有内容时返回首项，空时返回 empty
- 预期结果（不应发生）：进程异常退出
"""
        files["quality/test-cases.md"] = text
        files["quality/defects.md"] = f"""## BUG-1 空结果导出崩溃
- 构建：{base}
- 级别：P0
- 定级理由：主路径崩溃
- 关联用例：TC-01、TC-02、TC-03
- 版本与环境：PC
- 前置条件与数据构造：空列表
- 复现步骤：导出空列表
- 实际结果：IndexError
- 期望结果：empty
- 证据：{PATH}
- 复现率与触发条件：1/1
- 影响面：空列表
- 来源：已有产品约定
"""
        impact = {"modules": {"settings": {"paths": ["settings.py"], "cases": CASES}}, "smoke": ["TC-01"]}
        self.checked("test-planning", files=files, impact_map=impact)
        self.checked("test-case-review", impact_sha256=flow.change_scope.digest(impact))
        self.assertEqual(self.action()["quality"]["fix_ids"], ["BUG-1"])
        # 工程退回未提测的提交，原版仍是唯一经 QA 核实的失败对照。
        self.register_sample("settings.py", "导出空列表时读取首项", [FIX])
        rejected = self.commit_settings("items[0] if len(items) > 1 else 'empty'")
        self.checked("fix", commit=rejected, fixes=[FIX])
        problem = dict(id="ENG-01", level="blocker", location="settings.export",
                       evidence="只含一项时也返回 empty", change="检查列表非空",
                       benefit="保留首项", risk="判断条件改变", verify="检查非空列表")
        review = "engineering/engineering-review.md"
        rejected_text = HAPPY["engineering-review"][review].replace("评审结论：通过", "评审结论：需修改")
        self.checked("engineering-review", verdict="fail", commit=rejected, findings=[problem],
                     files={review: rejected_text + "\nENG-01 单项列表被当作空列表"})
        self.assertEqual(self.action()["quality"]["fix_ids"], ["BUG-1"])
        self.register_sample("settings.py", "单项列表被当作空列表", [FIX])
        failed = self.commit_settings("len(items[-1]) if items else 'empty'")
        state = self.checked("fix", commit=failed, fixes=[FIX])
        self.assertEqual(state["quality"]["defects"]["BUG-1"]["history"][-1]["compare_build"], base)
        self.checked("engineering-review", commit=failed, resolved={"ENG-01": "单项列表不再触发空列表分支"},
                     files={review: "提交号：{commit}\n评审结论：通过\n复验范围：ENG-01 单项列表分支"})
        state = self.verify_export(cmd, failed, base, failed=True)
        self.assertEqual(state["stage"], "fix")
        self.assertEqual(self.action()["quality"]["fix_ids"], ["BUG-1"])
        self.register_sample("settings.py", "导出单项列表时仍未返回首项", [FIX])
        head = self.commit_settings("items[0] if items else 'empty'")
        self.assertEqual(self.run_command(*cmd), "empty")
        self.checked("fix", commit=head, fixes=[FIX])
        self.checked("engineering-review", commit=head)
        state = self.verify_export(cmd, head, failed)
        bug = state["quality"]["defects"]["BUG-1"]
        self.assertEqual([e["status"] for e in bug["history"]],
                         ["open", "pending-retest", "reopened", "pending-retest", "reopened", "pending-retest", "closed"])
        self.assertEqual([e["compare_build"] for e in bug["history"] if "compare_build" in e], [base, base, failed])
        self.assertEqual(state["quality"]["verified"]["passed"], 3)
        self.assertNotIn("implementation", state["completed"])
        self.assertNotIn(base, str(state["evidence"]["runs"]))
        for stage in ("product-acceptance", "quality-review", "release-gate", "knowledge-capture"):
            state = self.checked(stage, commit=head)
        self.assertEqual(state["status"], "awaiting-decision")
