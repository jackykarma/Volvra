"""7.0 入口、模式、续跑及实际阶段派发。"""
import json
import sys

from test_flow import FlowCase, RID, C1, C2, HAPPY, flow


CHANGE = """# 帮助标题
- 来源：设置页反馈
- 旧值：帮助
- 新值：使用帮助
- 范围：设置页独立资源
- 不变项：保持点击目标
- 风险排除：仅显示资源，无共享调用方和其他副作用
- 撤回方法：恢复资源原值
## 验收要点
- 4.1.1 新标题为使用帮助
"""
BUG = """# 空结果异常
- 来源：导出崩溃反馈
- 版本：测试包 A
- 实际结果：空结果时崩溃
- 期望结果：显示空状态
- 期望依据：已有产品约定
- 初始条件：选中一个空相册
- 恢复边界：只恢复空状态
## 验收要点
- 4.1.1 空相册导出保持可用
"""


def facts(kind="requirement", ui="none", existing=True):
    data = dict(kind=kind, goal="修正帮助标题", expected="显示帮助内容",
                basis=[dict(source="sources/request.md", finding="按原话只替换独立文案")],
                existing_code=existing, ui_scope=ui, pages=[] if ui == "none" else ["P01"],
                modules=["settings"], changes=["copy"] if existing else ["global"],
                shared=False, reversible=True, risk_review=dict(applicable=[], unknown=[],
                basis="只显示静态示例，未触及数据和权限"), unknowns=[])
    if existing:
        data["basis"].append(dict(source="settings.py", finding="仅当前模块调用"))
    if kind == "bug":
        data.update(goal="修复空相册导出", changes=["fix"], observed="空相册导出时崩溃",
                    expected="显示空状态", expected_basis="已有产品约定",
                    reported_version="测试包 A", repro_steps=["选择空相册并导出"])
    return data


class RoutedTest(FlowCase):
    def test_product_no_change_ends_the_assessment_loop(self):
        self.reproduce("expected-behavior")
        original = self.state()["quality"]["reproduction_history"][0]
        data = json.loads((self.req / next(iter(original["evidence"]))).read_text(encoding="utf-8"))
        ok, errors, _ = self.advance("bug-assessment", assessment="no-change",
                                     files={"bug-assessment.md": "expected-behavior 符合原约定 no-change"})
        self.assertTrue(ok, errors)
        self.assertNotIn("expected-behavior", self.action()["reproduction"]["outcomes"])
        ok, errors, state = self.advance("bug-reproduce", executor="qa-recheck", reproduction=data,
            files={"quality/reproduction.md": f"{C1} 4.1.1 expected-behavior"})
        self.assertFalse(ok)
        self.assertIn("no-change", str(errors))
        self.assertEqual(state["stage"], "bug-reproduce")
        data.update(outcome="no-product-defect", evidence=["quality/reproduction/final.json"])
        self.write(data["evidence"][0], json.dumps(data))
        ok, errors, state = self.advance("bug-reproduce", executor="independent", reproduction=data,
            files={"quality/reproduction.md": f"{C1} 4.1.1 no-product-defect"})
        self.assertTrue(ok, errors)
        self.assertEqual(state["status"], "no-change")

    def setUp(self):
        super().setUp()
        self.flow = flow.Flow(self.root, flow.load_json(flow.DEFAULT_CONFIG), self.git)
        self.write("sources/request.md", "调整设置帮助标题")
        (self.root / "settings.py").write_text("label = 'help'", encoding="utf-8")
        for name in ("prd.md", "volvra-prd-review.md"):
            (self.req / name).unlink()

    def test_requires_route_and_preserves_old_preparing_state(self):
        with self.assertRaisesRegex(flow.FlowError, "routing"):
            self.flow.prepare(RID)
        with self.assertRaisesRegex(flow.FlowError, "routing"):
            self.flow.start(RID, False, False)
        self.flow.save_state(RID, self.flow.initial_state(RID, True))
        self.assertNotIn("routing", self.action())
        self.assertIn("缺少 prd.md", self.flow.start(RID, False, False))

    def test_preview_only_and_replay(self):
        path = self.req / "facts.json"
        flow.write_json(path, facts(existing=False))
        result = self.run_command(sys.executable, flow.SCRIPT_DIR / "flow.py", "triage",
                                  "--file", path, "--requirement", RID)
        self.assertEqual(json.loads(result)["action"], "new")
        self.assertFalse(self.flow.flow_dir(RID).exists())
        self.flow.prepare(RID, routing_data=facts())
        first = self.state()
        self.flow.prepare(RID, routing_data=facts())
        self.assertEqual(self.state(), first)
        with self.assertRaises(flow.FlowError):
            self.flow.prepare(RID, auto=True, routing_data=facts())
        for name in ("entry_version", "routing"):
            broken = dict(first)
            del broken[name]
            self.flow.save_state(RID, broken)
            with self.assertRaises(flow.FlowError):
                self.action()

    def test_direct_preflight_is_read_only_and_matches_direct_start(self):
        self.init_project()
        self.run_command("git", "add", "settings.py")
        self.run_command("git", "-c", "user.name=FlowTest", "-c", "user.email=test@example.invalid",
                         "-c", "commit.gpgsign=false", "commit", "-qm",
                         "test: 设置入口基线\n\n修改点：\n- 添加设置页资源样例")
        self.write("change.md", CHANGE)
        path = self.req / "facts.json"
        flow.write_json(path, facts())
        result = self.run_command(sys.executable, flow.SCRIPT_DIR / "flow.py", "preflight",
                                  RID, "--routing", path)
        self.assertTrue(json.loads(result)["ok"])
        self.assertFalse(self.flow.flow_dir(RID).exists())
        self.assertEqual(self.flow.start(RID, False, True, routing_data=facts()), [])
        first = self.state()
        self.assertEqual(self.flow.start(RID, False, True, routing_data=facts()), [])
        self.assertEqual(self.state(), first)
        self.assertEqual(first["history"][0]["entry_version"], 1)

    def test_small_semi_no_prd_and_independent_review(self):
        self.flow.prepare(RID, routing_data=facts())
        self.write("change.md", CHANGE)
        self.assertEqual(self.action()["routing"]["level"], "small")
        self.assertEqual(self.flow.preflight(RID)[0], [])
        self.assertEqual(self.flow.start(RID, False, True), [])
        self.assertEqual(self.action()["pause"]["kind"], "requirements")
        self.flow.resume(RID, "确认新标题", "requirements")
        self.assertEqual(self.action()["stage"], "tech-design")
        self.assertNotIn("prd.md", self.action()["inputs"])
        self.assertIn("change.md", self.action()["inputs"])
        self.assertEqual(self.action()["delivery"]["recommended_grade"], "light")
        design = {**HAPPY["tech-design"], "engineering/investigation.md": "帮助资源仅设置页调用"}
        slices = dict(slices=[dict(id="S1", goal="设置页显示使用帮助", owns=["4.1.1"], depends_on=[],
                                   protects=[], shared=[], verify="核对新标题和点击目标", rollback="恢复原资源")],
                      integrations=[])
        self.assertEqual(self.advance("tech-design", tech_grade="light", files=design,
                                      slice_plan=slices)[:2], (True, []))
        plan = {k: text.replace("4.1.1、4.1.2", "4.1.1") for k, text in HAPPY["test-planning"].items()}
        self.assertEqual(self.advance("test-planning", files=plan)[:2], (True, []))
        self.assertIn("intent_review", self.action())
        ok, errors, _ = self.advance("test-case-review")
        self.assertFalse(ok)
        self.assertIn("intent_review", str(errors))
        review = {"scope": "仅改设置页文案", "expected": "使用帮助", "risks": "确认点击目标不变",
                  "sources": self.action()["intent_review"]["sources"]}
        self.assertEqual(self.advance("test-case-review", intent_review=review)[:2], (True, []))
        self.assertEqual(self.action()["stage"], "implementation")
        self.write("change.md", CHANGE + "额外承诺")
        self.assertEqual(self.action()["action"], "revision-required")

    def test_performance_check_precedes_design_and_cannot_be_silently_removed(self):
        request = dict(facts(), changes=["performance"], performance={"readiness": "blocked",
                       "reason": "目标设备暂缺"})
        self.flow.prepare(RID, routing_data=request)
        self.assertIn("目标设备暂缺", self.action()["routing"]["performance"]["advice"])
        self.assertIn("目标设备暂缺", self.flow.report(RID))
        with self.assertRaisesRegex(flow.FlowError, "缩小检查范围"):
            self.flow.revise(RID, "requirements", "仍是局部等级",
                             routing_data=dict(facts(), changes=["rule"]), expected_revision=0)
        self.assertEqual("blocked", self.action()["routing"]["performance"]["readiness"])

    def test_revise_and_stale_update(self):
        self.flow.prepare(RID, routing_data=facts())
        self.flow.revise(RID, "requirements", "实际为缺陷", routing_data=facts("bug"), expected_revision=0)
        self.assertEqual(self.action()["routing"]["kind"], "bug")
        self.assertEqual(self.state()["revision"], 1)
        with self.assertRaises(flow.FlowError):
            self.flow.revise(RID, "requirements", "旧的决定", routing_data=facts(), expected_revision=0)
        self.assertEqual(self.state()["routing"]["kind"], "bug")

    def test_bug_enters_reproduction_without_product_pause(self):
        self.flow.prepare(RID, routing_data=facts("bug"))
        self.assertEqual(self.action()["owner"], "volvra-qa-owner")
        self.write("bug.md", BUG)
        self.assertEqual(self.flow.start(RID, False, True), [])
        action = self.action()
        self.assertEqual(action["stage"], "bug-reproduce")
        self.assertTrue(action["isolation"])
        self.assertIn("fix", action["progress"]["pending"])
        self.assertNotIn("implementation", action["progress"]["pending"])
        self.assertNotIn("prototype/index.html", action["inputs"])
        self.assertFalse(self.advance("bug-reproduce", files={"quality/reproduction.md":"尚未复现"})[0])
        self.assertIsNone(self.state()["build_commit"])

    def reproduce(self, outcome):
        self.flow.prepare(RID, auto=True, routing_data=facts("bug"))
        self.write("bug.md", BUG)
        self.assertEqual(self.flow.start(RID, False, True), [])
        path = "quality/reproduction/test.json"
        data = dict(outcome=outcome, baseline_commit=C1, clause_ids=["4.1.1"], environment="测试包 A",
                    actual="显示空状态", expected="显示空状态", steps="导出空列表", source="已有约定",
                    red_lines=[], evidence=[path])
        if outcome == "confirmed":
            data.update(actual="崩溃", severity="P0")
        self.write(path, json.dumps(data))
        self.assertEqual(self.advance("bug-reproduce", files={"quality/reproduction.md": f"{C1} 4.1.1 {outcome}"},
                                      executor="original-qa", reproduction=data)[:2], (True, []))

    def test_correct_unconfirmed_bug_version(self):
        self.flow.prepare(RID, auto=True, routing_data=facts("bug"))
        self.write("bug.md", BUG)
        self.assertEqual(self.flow.start(RID, False, True), [])
        self.assertEqual(self.action()["reproduction"]["baseline_commit"], C1)
        self.git.head = C2
        self.flow.revise(RID, "requirements", "目标测试包实际为 B",
                         routing_data=dict(facts("bug"), reported_version="测试包 B"), expected_revision=0)
        self.write("bug.md", BUG.replace("测试包 A", "测试包 B"))
        self.assertEqual(self.flow.start(RID, False, True), [])
        self.assertEqual(self.action()["reproduction"]["baseline_commit"], C2)

    def test_p0_grade_cannot_go_below_standard(self):
        self.reproduce("confirmed")
        self.assertEqual(self.action()["routing"]["minimum_tech_grade"], "standard")
        self.assertIn("P0", self.flow.report(RID))
        tech = {**HAPPY["tech-design"], "engineering/investigation.md": "空结果未判断就取首项"}
        ok, errors, _ = self.advance("tech-design", tech_grade="light", files=tech)
        self.assertFalse(ok)
        self.assertIn("standard", str(errors))
        with self.assertRaises(flow.FlowError):
            self.flow.revise(RID, "requirements", "企图抹去真实偏差", routing_data=facts(), expected_revision=0)

    def test_already_fixed_is_never_a_release(self):
        self.reproduce("already-fixed")
        result = self.action()
        self.assertEqual(result["action"], "no-change")
        self.assertTrue(result["progress"]["release_blocked"])
        self.assertEqual(result["progress"]["pending"], [])
        self.assertIn("目标版本已有修复", self.flow.report(RID))
        self.assertIsNone(self.state()["build_commit"])

    def test_expected_behavior_requires_product_assessment(self):
        self.reproduce("expected-behavior")
        self.assertEqual(self.action()["stage"], "bug-assessment")
        files = {"bug-assessment.md": "expected-behavior 已符合现有约定，新增需求 requirement"}
        self.assertEqual(self.advance("bug-assessment", files=files, assessment="requirement")[:2], (True, []))
        self.assertEqual(self.action()["action"], "revision-required")
        self.flow.revise(RID, "requirements", "按新增行为处理", routing_data=facts(), expected_revision=0)
        self.assertEqual(self.action()["owner"], "volvra-product-owner")
        self.assertEqual(self.action()["revision"], 1)
        self.assertEqual(len(self.state()["quality"]["reproduction_history"]), 1)
        self.assertEqual(self.state()["quality"]["defects"], {})

    def test_scope_expands_from_actual_paths_and_dependencies(self):
        self.flow.prepare(RID, routing_data=facts())
        state = self.state()
        state["flags"]["tech_grade"] = "standard"
        self.assertEqual(flow.change_scope.classify(state)["level"], "small")
        state.update(stage="test-case-review", impact_map={"modules": {
            "settings": {"paths": ["settings.py", "shared/"]}, "other": {"paths": ["other/"]}}})
        self.assertIsNone(flow.entry_protocol.expansion(state, self.git))
        state["impact_map"]["modules"]["other"]["depends_on"] = ["settings"]
        self.assertEqual(flow.entry_protocol.expansion(state, self.git)["suggested_level"], "cross-module")
        state.update(stage="implementation", delivery_base=C1)
        self.git.head = C2
        self.git.changed_files = lambda base, head: ["shared/database.py"]
        self.assertEqual(flow.entry_protocol.expansion(state, self.git)["suggested_level"], "high-risk")
        self.git.changed_files = lambda base, head: ["unmapped.py"]
        self.assertEqual(flow.entry_protocol.expansion(state, self.git)["suggested_level"], "system")

    def test_planning_snapshot_does_not_freeze_registered_defect_ledger(self):
        self.flow.prepare(RID, routing_data=facts("bug"))
        state = self.state()
        report = "quality/defects.md"
        self.write(report, "原始缺陷")
        state["documents"]["records"].append(dict(id=1, revision=0, stage="test-planning",
                                                   files={report: flow.fingerprint(self.req / report)}))
        state.update(stage="test-case-review", completed=["test-planning"])
        self.write(report, "新内容")
        with self.assertRaises(flow.FlowError):
            self.flow.check_handoff(state)
        state["quality"]["reports"] = {report: flow.fingerprint(self.req / report)}
        state["stage"] = "verification"
        self.write(report, "新内容和第二单")
        self.flow.check_handoff(state)
        state["stage"] = "fix"
        with self.assertRaises(flow.FlowError):
            self.flow.check_handoff(state)
        state["quality"]["reports"][report] = flow.fingerprint(self.req / report)
        self.flow.check_handoff(state)

    def test_expansion_keeps_original_delivery_base(self):
        self.flow.prepare(RID, auto=True, routing_data=facts())
        self.write("change.md", CHANGE)
        self.assertEqual(self.flow.start(RID, False, True), [])
        state = self.state()
        state.update(stage="implementation", impact_map={"modules": {"settings": {"paths": ["shared/"]}}})
        self.flow.save_state(RID, state)
        self.git.head = C2
        self.git.changed_files = lambda base, head: ["shared/label.py"]
        self.assertEqual(self.action()["suggested_level"], "cross-module")
        with self.assertRaises(flow.FlowError):
            self.flow.complete(RID, "implementation")
        with self.assertRaises(flow.FlowError):
            self.flow.revise(RID, "requirements", "未更新事实", routing_data=facts(), expected_revision=0)
        self.flow.revise(RID, "requirements", "实际共用", routing_data=dict(facts(), shared=True),
                         expected_revision=0)
        self.assertEqual(self.state()["delivery_base"], C1)
        self.assertEqual(self.state()["routing"]["baseline_commit"], C2)

    def test_removing_ui_requires_explicit_resolution_of_existing_conditions(self):
        self.flow.prepare(RID, routing_data=facts(ui="reuse"))
        state = self.state()
        state["ux_conditions"] = {"build": C1, "items": {"UX-32": {"condition": "横屏入口"}}}
        self.flow.save_state(RID, state)
        data = facts()
        self.write("sources/recheck.md", "UX-32 属于本次已移除的导航入口，改动范围只含后台")
        data["basis"].append(dict(source="sources/recheck.md", finding="UX-320 与后台无关"))
        data["reassessment"] = dict(revision=0, owner="volvra-product-owner", source="sources/recheck.md")
        with self.assertRaisesRegex(flow.FlowError, "UX-32"):
            self.flow.revise(RID, "requirements", "删除入口", routing_data=data, expected_revision=0)
        data["basis"][-1]["finding"] = "已移除横屏入口，UX-32 不再适用"
        self.flow.revise(RID, "requirements", "删除入口", routing_data=data, expected_revision=0)
        self.assertNotIn("ux_conditions", self.state())
        self.assertIn("UX-32", self.state()["history"][-1]["excluded_ux"]["previous"]["items"])

    def test_only_reviewed_new_evidence_can_reduce_scope(self):
        self.flow.prepare(RID, routing_data=dict(facts(), shared=True))
        with self.assertRaises(flow.FlowError):
            self.flow.revise(RID, "requirements", "估计可以少验", routing_data=facts(), expected_revision=0)
        data = facts()
        self.write("sources/recheck.md", "产品复核仅设置页使用，未共享")
        data["basis"].append(dict(source="sources/recheck.md", finding="已排除共享"))
        data["reassessment"] = dict(revision=0, owner="volvra-product-owner", source="sources/recheck.md")
        self.flow.revise(RID, "requirements", "排除共享调用", routing_data=data, expected_revision=0)
        self.assertEqual(self.action()["routing"]["level"], "small")

    def test_start_rechecks_sources_and_ui(self):
        self.flow.prepare(RID, routing_data=facts())
        self.write("change.md", CHANGE)
        self.assertTrue(self.flow.start(RID, True, True))
        self.write("sources/request.md", "未经登记的增补")
        self.assertTrue(self.flow.start(RID, False, True))
        self.assertFalse(self.git.branches)
