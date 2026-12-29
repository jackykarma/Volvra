"""双模式入口、材料保护、确认和恢复。"""
from unittest.mock import patch

from test_flow import C1, C2, DECISION, DEFECT, FIX, HAPPY, ISSUE, PRD, RETEST, RID, UPDATE, FlowCase, flow


UX = {
    **HAPPY["ux-design"],
    "experience/visual-design.html": "视觉稿",
    "experience/visual-spec.md": "视觉规范",
}


class ModeTest(FlowCase):
    def test_prepare_pins_mode_before_prd_across_sessions(self):
        (self.req / "prd.md").unlink()
        self.flow.prepare(RID, auto=True)
        self.assertEqual(self.action()["action"], "prepare")
        self.flow = flow.Flow(self.root, self.flow.config, self.git)
        self.assertEqual(self.action()["mode"], "auto")
        self.write("prd.md", PRD.replace("已确认", "AI 已确认"))
        self.assertEqual(self.flow.preflight(RID), ([], []))
        self.assertEqual(self.flow.start(RID, False, False), [])
        self.assertEqual(self.action()["stage"], "tech-design")
        self.assertEqual(self.action()["mode"], "auto")
        self.flow.pause(RID, "缺账号")
        self.assertEqual(self.action()["mode"], "auto")
        self.flow.resume(RID, "账号已经配置")
        self.assertEqual(self.action()["mode"], "auto")

    def test_cannot_switch_mode_or_treat_pending_as_auto(self):
        self.write("prd.md", PRD.replace("已确认", "待确认"))
        self.assertTrue(self.flow.start(RID, False, False, auto=True))
        self.flow.prepare(RID)
        with self.assertRaises(flow.FlowError):
            self.flow.start(RID, False, False, auto=True)
        self.assertEqual(self.flow.start(RID, False, False), [])
        self.assertEqual(self.action()["pause"]["kind"], "requirements")

    def test_default_semi_asks_for_style_after_requirements_then_ux(self):
        self.write_prototype()
        self.assertEqual(self.flow.start(RID, True, False), [])
        self.assertEqual(self.action()["mode"], "semi")
        self.assertEqual(self.action()["pause"]["kind"], "requirements")
        self.assertIn("prototype/index.html", self.action()["pause"]["artifacts"])
        for kind, answer in ((None, "确认"), ("ux", "确认"), ("requirements", " ")):
            with self.assertRaises(flow.FlowError):
                self.flow.resume(RID, answer, confirm=kind)
        with self.assertRaises(flow.FlowError):
            self.flow.complete(RID, "ux-design")
        self.flow.resume(RID, "同意原型", confirm="requirements")
        self.assertEqual(self.action()["pause"]["kind"], "style")
        self.flow.resume(RID, "按所附截图", confirm="style")
        self.assertEqual(self.action()["design"]["style"], "按所附截图")
        self.assertIn("prototype/index.html", self.action()["inputs"])
        self.assertTrue(self.advance("ux-design", files=UX)[0])
        self.assertEqual(self.action()["pause"]["kind"], "ux")
        self.flow.resume(RID, "确认设计", confirm="ux")
        self.assertEqual(self.action()["stage"], "tech-design")
        self.assertEqual(set(self.state()["confirmations"]), {"requirements", "ux"})
        self.assertIn("按所附截图", self.flow.report(RID))

    def test_no_ui_has_one_gate_and_no_ui_fidelity_testing(self):
        self.start_legacy(auto=False)
        self.flow.resume(RID, "需求确认", confirm="requirements")
        self.assertEqual(self.action()["stage"], "tech-design")
        self.assertTrue(self.advance("tech-design", tech_grade="light")[0])
        self.advance("test-planning")
        self.assertTrue(self.advance("test-case-review")[0])
        self.advance("implementation")
        self.assertEqual(self.action()["stage"], "verification")
        self.assertNotIn("volvra-ui-fidelity-testing", self.action()["skills"])

    def test_existing_product_without_code_changes_inherits_design(self):
        self.write_prototype()
        self.flow.start(RID, True, False, project="existing")
        self.flow.resume(RID, "确认", confirm="requirements")
        self.assertEqual(self.action()["design"]["strategy"], "existing")
        self.assertEqual(self.action()["visual_source"], "h5")

    def test_new_product_with_preference_does_not_ask_again(self):
        self.write_prototype()
        self.flow.start(RID, True, True, project="new", style="自由发挥")
        self.flow.resume(RID, "确认", confirm="requirements")
        self.assertEqual(self.action()["design"]["strategy"], "preference")

    def test_auto_new_project_and_reference_is_not_formal_design(self):
        self.write_prototype()
        self.write("sources/reference.png", "参考图")
        self.start(ui=True)
        self.assertEqual(self.action()["design"]["strategy"], "autonomous")
        self.assertIn("sources/reference.png", self.action()["inputs"])
        self.assertTrue(self.advance("ux-design", files=UX)[0])
        self.assertEqual(self.action()["stage"], "tech-design")
        self.assertEqual(self.flow.metrics(RID)["pauses"], 0)

    def test_provided_design_overrides_existing_and_tracks_source(self):
        self.write_prototype()
        self.write("sources/design/mock.png", "原稿")
        self.flow.start(RID, True, True, design_input="both")
        self.flow.resume(RID, "确认需求", confirm="requirements")
        self.assertEqual(self.action()["design"]["strategy"], "provided")
        self.assertEqual(self.action()["visual_source"], "external")
        self.assertIn("sources/design/mock.png", self.action()["inputs"])
        self.assertTrue(self.advance("ux-design", files=UX)[0])
        self.assertIn("sources/design/mock.png", self.action()["pause"]["artifacts"])

    def test_partial_or_interaction_only_requires_visual_design(self):
        self.write_prototype()
        self.write("sources/design/mock.png", "局部原稿")
        self.flow.start(RID, True, False, design_input="partial")
        self.flow.resume(RID, "通过", confirm="requirements")
        self.assertEqual(self.action()["visual_source"], "h5")
        self.assertIn("experience/visual-design.html", self.action()["artifacts"])

    def test_missing_sources_and_contradictory_options_rejected(self):
        self.write_prototype()
        self.assertTrue(self.flow.start(RID, True, False, design_input="visual"))
        for kwargs in ({"style": " "}, {"visual_source": "skip", "design_input": "visual"},
                       {"visual_source": "external", "design_input": "interaction"}):
            with self.assertRaises(flow.FlowError):
                self.flow.start(RID, True, False, **kwargs)
        with self.assertRaises(flow.FlowError):
            self.flow.start(RID, False, False, style="warm")
        self.assertFalse(self.flow.state_path(RID).exists())

    def test_interaction_only_in_existing_project_needs_visual_work_without_style_question(self):
        self.write_prototype()
        self.write("sources/design/wireframe.html", "交互稿")
        self.assertEqual(self.flow.start(RID, True, True, design_input="interaction"), [])
        self.flow.resume(RID, "同意规格与原型", confirm="requirements")
        self.assertEqual(self.action()["design"]["strategy"], "provided")
        self.assertIn("experience/visual-design.html", self.action()["artifacts"])
        self.assertIn("sources/design/wireframe.html", self.action()["inputs"])

    def test_existing_auto_project_includes_investigation_and_inherits_ui(self):
        self.write_prototype()
        self.start(ui=True, existing=True)
        self.assertEqual(self.action()["design"]["strategy"], "existing")
        self.advance("ux-design", files=UX)
        self.assertIn("engineering/investigation.md", self.action()["artifacts"])

    def test_light_grade_must_explain_absence_of_key_decisions(self):
        self.start_legacy()
        ok, errors, state = self.advance("tech-design", tech_grade="light", technical_decisions=None)
        self.assertFalse(ok)
        self.assertIn("technical_decisions", str(errors))
        self.assertNotIn("technical_decisions", state)
        self.assertTrue(self.advance("tech-design", tech_grade="light", technical_decisions=[],
                                     no_decision_reason="沿用既有实现，只调整文案")[0])
        self.assertTrue(self.advance("test-planning")[0])
        self.assertTrue(self.advance("test-case-review")[0])
        self.assertTrue(self.advance("implementation")[0])
        self.assertEqual(self.action()["decision_ids"], [])

    def test_authorization_record_survives_design_challenge_for_engineering(self):
        self.start()
        self.advance("tech-design", tech_grade="full", human_decisions=[{"summary": "本地演练"}])
        self.flow.resume(RID, "只在沙盒执行迁移演练")
        self.assertTrue(self.advance("tech-review")[0])
        self.advance("design-challenge")
        self.advance("test-planning")
        self.assertTrue(self.advance("test-case-review")[0])
        self.assertIn("flow/decisions.md", self.action()["inputs"])

    def test_exhausted_gate_retries_do_not_bypass_scheduled_confirmations(self):
        self.write_prototype()
        self.flow.start(RID, True, True)
        self.flow.resume(RID, "确认", confirm="requirements")
        for _ in range(3):
            self.assertFalse(self.advance("ux-design", files=UX, owner="wrong")[0])
        self.assertEqual(self.action()["pause"]["source"], "gate")
        self.assertIsNone(self.action()["pause"].get("kind"))
        self.flow.resume(RID, "已准备好稿件")
        self.assertTrue(self.advance("ux-design", files=UX)[0])
        self.assertEqual(self.action()["pause"]["kind"], "ux")

    def test_authorization_does_not_substitute_for_ux_confirmation(self):
        self.write_prototype()
        self.flow.start(RID, True, True)
        self.flow.resume(RID, "同意", confirm="requirements")
        self.advance("ux-design", files=UX, human_decisions=[{"summary": "授权"}])
        with self.assertRaises(flow.FlowError):
            self.flow.revise(RID, "ux", "重新调整")
        self.flow.resume(RID, "同意授权")
        self.assertEqual(self.action()["pause"]["kind"], "ux")

    def test_revise_invalidates_only_affected_approvals_and_preserves_attempts(self):
        self.write_prototype()
        self.flow.start(RID, True, True)
        self.flow.resume(RID, "同意", confirm="requirements")
        self.advance("ux-design", files=UX)
        self.flow.resume(RID, "同意", confirm="ux")
        self.write("experience/visual-spec.md", "改动")
        self.assertEqual(self.action()["action"], "revision-required")
        with self.assertRaises(flow.FlowError):
            self.flow.complete(RID, "tech-design")
        self.flow.revise(RID, "ux", "视觉稿调整")
        self.assertEqual(self.action()["attempt"], 2)
        self.assertEqual(set(self.state()["confirmations"]), {"requirements"})
        self.assertEqual(self.state()["completed"], [])
        self.assertFalse(self.advance("ux-design", files=UX, revision=0)[0])
        self.assertTrue(self.advance("ux-design", files=UX, revision=1)[0])
        self.assertEqual(self.action()["pause"]["kind"], "ux")

    def test_changed_prototype_blocks_resume_and_requires_new_review(self):
        self.write_prototype()
        self.flow.start(RID, True, False)
        self.write("prototype/index.html", "不同原型")
        with self.assertRaises(flow.FlowError):
            self.flow.resume(RID, "同意", confirm="requirements")
        self.flow.revise(RID, "requirements", "流程调整")
        self.assertEqual(self.action()["action"], "prepare")
        self.assertEqual(self.action()["revision_reason"], "流程调整")
        self.assertEqual(self.state()["confirmations"], {})
        self.assertTrue(self.flow.start(RID, True, False))
        self.write("volvra-prd-review.md", "- 结论：不可交付")
        self.assertTrue(self.flow.start(RID, True, False))
        self.assertEqual(self.state()["status"], "preparing")
        self.write("volvra-prd-review.md", "- 结论：可交付\n- 需求修订：1\n- 原意核对：P01")
        self.assertEqual(self.flow.start(RID, True, False), [])
        self.assertEqual(self.action()["pause"]["kind"], "requirements")

    def test_auto_protects_approved_material_without_human_gates(self):
        self.write_prototype()
        self.start(ui=True)
        self.write("prototype/index.html", "替换后的原型")
        self.assertEqual(self.action()["target"], "requirements")
        self.flow.revise(RID, "requirements", "重新评审原型")
        self.write("volvra-prd-review.md", "结论：可交付\n需求修订：1\n- 原意核对：P01")
        self.assertEqual(self.flow.start(RID, True, False), [])
        self.assertEqual(self.action()["mode"], "auto")
        self.assertTrue(self.advance("ux-design", files=UX)[0])
        self.write("experience/visual-spec.md", "调整视觉")
        self.assertEqual(self.action()["target"], "ux")
        self.flow.revise(RID, "ux", "视觉调整")
        self.assertEqual(self.action()["stage"], "ux-design")

    def test_explicit_authorization_cannot_be_resumed_empty(self):
        self.start()
        self.advance("tech-design", verdict="needs-human", human_decisions=[{"summary": "额外授权"}])
        with self.assertRaises(flow.FlowError):
            self.flow.resume(RID, " ")
        self.flow.resume(RID, "只授权本地迁移演练")
        self.assertEqual(self.action()["decision"], "只授权本地迁移演练")

    def test_disappearing_external_asset_blocks_design(self):
        self.write_prototype()
        self.write("sources/design/input.md", "已提供稿件 v1")
        self.flow.start(RID, True, False, auto=True, design_input="visual")
        (self.req / "sources/design/input.md").unlink()
        self.assertEqual(self.action()["action"], "revision-required")
        with self.assertRaises(flow.FlowError):
            self.flow.revise(RID, "ux", "更新来源")

    def test_late_design_keeps_requirements_and_updates_artifacts(self):
        self.write_prototype()
        self.assertEqual(self.flow.start(RID, True, False, style="简洁"), [])
        self.flow.resume(RID, "确认规格", confirm="requirements")
        self.assertTrue(self.advance("ux-design", files=UX)[0])
        self.flow.resume(RID, "确认设计", confirm="ux")
        approval = self.state()["confirmations"]["requirements"]
        self.write("sources/design/new.md", "正式视觉稿 v2")
        self.assertEqual(self.action()["target"], "ux")
        self.flow.revise(RID, "ux", "仅更新配色", design_input="visual")
        task = self.action()
        self.assertEqual(task["visual_source"], "external")
        self.assertEqual(task["design"]["input"], "visual")
        self.assertIn("sources/design/new.md", task["inputs"])
        self.assertNotIn("experience/visual-design.html", task["artifacts"])
        self.assertEqual(self.state()["confirmations"], {"requirements": approval})
        self.assertTrue(self.advance("ux-design", files={p: UX[p] for p in task["artifacts"] if p in UX})[0])
        self.assertEqual(self.action()["pause"]["kind"], "ux")
        self.flow.resume(RID, "确认新设计", confirm="ux")
        self.assertEqual(self.action()["stage"], "tech-design")
        self.assertEqual(self.state()["confirmations"]["requirements"], approval)

    def test_ux_source_revision_is_atomic_and_cannot_hide_business_changes(self):
        self.write_prototype()
        self.start(ui=True)
        before = self.state()
        with self.assertRaises(flow.FlowError):
            self.flow.revise(RID, "ux", "没有材料", design_input="both")
        self.assertEqual(self.state(), before)
        self.write("sources/design/page.md", "局部稿")
        with self.assertRaises(flow.FlowError):
            self.flow.revise(RID, "ux", "不匹配", design_input="partial", visual_source="external")
        self.assertEqual(self.state(), before)
        self.flow.revise(RID, "ux", "补齐视觉", design_input="partial")
        self.assertEqual(self.action()["visual_source"], "h5")
        (self.req / "sources/design/page.md").unlink()
        self.flow.revise(RID, "ux", "撤回稿件", design_input="none", style="沿用品牌色")
        self.assertEqual(self.action()["design"]["style"], "沿用品牌色")
        self.write("prd.md", PRD + "新规则")
        with self.assertRaises(flow.FlowError):
            self.flow.revise(RID, "ux", "范围已变", style="简约")
        self.assertEqual(self.action()["target"], "requirements")

    def test_revision_cannot_reuse_previous_build(self):
        self.write_prototype()
        self.start(ui=True)
        for _ in range(2):
            self.assertTrue(self.advance("ux-design", files=UX)[0])
            self.assertTrue(self.advance("tech-design", tech_grade="light")[0])
            self.advance("test-planning")
            self.assertTrue(self.advance("test-case-review")[0])
            if self.state()["revision"] == 0:
                self.assertTrue(self.advance("implementation")[0])
                self.flow.revise(RID, "ux", "改变核心交互")
            else:
                self.assertFalse(self.advance("implementation")[0])
                self.git.head = C2
                self.assertTrue(self.advance("implementation", commit=C2)[0])

    def test_changed_technical_choice_reruns_challenge_and_keeps_confirmed_ux(self):
        self.write_prototype()
        self.flow.start(RID, True, False, style="现代")
        self.flow.resume(RID, "确认", confirm="requirements")
        self.advance("ux-design", files=UX)
        self.flow.resume(RID, "确认", confirm="ux")
        self.advance("tech-design", tech_grade="standard")
        self.assertTrue(self.advance("tech-review")[0])
        self.advance("design-challenge")
        self.advance("test-planning")
        self.flow.revise(RID, "tech", "验证后更换方案")
        self.assertEqual(self.state()["completed"], ["ux-design"])
        self.assertEqual(set(self.state()["confirmations"]), {"requirements", "ux"})
        self.assertEqual(self.action()["stage"], "tech-design")
        changed = dict(DECISION, choice="分批加载", revision_reason="内存不足")
        self.assertTrue(self.advance("tech-design", tech_grade="standard", technical_decisions=[changed])[0])
        self.assertEqual(self.action()["stage"], "tech-review")
        self.assertTrue(self.advance("tech-review")[0])
        self.assertTrue(self.advance("design-challenge")[0])
        record = self.state()["technical_decisions"]["decisions"][0]
        self.assertEqual(record["updates"][-1]["revision"], 1)

    def test_report_handles_rejected_receipt_without_losing_decisions(self):
        self.start()
        self.write(self.action()["receipt"], "{")
        self.assertFalse(self.flow.complete(RID, "tech-design")[0])
        self.advance("tech-design", tech_grade="standard")
        self.assertIn("technical-decisions.md", self.flow.report(RID))

    def test_release_update_does_not_replace_unverified_by_stage_verdict(self):
        self.start_legacy()
        self.advance("tech-design", tech_grade="light")
        for stage in ("test-planning", "test-case-review", "implementation", "verification", "product-acceptance", "quality-review", "release-gate"):
            self.assertTrue(self.advance(stage, decision_updates=[UPDATE])[0])
        updates = self.state()["technical_decisions"]["decisions"][0]["updates"]
        self.assertEqual(updates[0]["stage"], "test-planning")
        self.assertEqual(updates[-1]["stage"], "release-gate")
        self.assertEqual(updates[-1]["result"], "unverified")

    def test_legacy_run_continues_using_original_receipt_contract(self):
        self.start_legacy()
        state = self.state()
        del state["mode"]
        self.flow.save_state(RID, state)
        self.assertEqual(self.action()["mode"], "legacy")
        ok, errors, _ = self.advance("tech-design", tech_grade="full")
        self.assertFalse(ok)
        self.assertIn("完整级", str(errors))
        self.assertTrue(self.advance("tech-design", tech_grade="light", technical_decisions=None)[0])

    def test_archive_rejects_invalid_receipt_and_recovers_after_export_failure(self):
        self.start()
        ok, errors, state = self.advance("tech-design", tech_grade="full", technical_decisions=[])
        self.assertFalse(ok)
        self.assertIn("technical_decisions", str(errors))
        self.assertNotIn("technical_decisions", state)
        with patch.object(flow.technical_decisions, "export", side_effect=OSError("disk full")):
            with self.assertRaises(OSError):
                self.advance("tech-design", tech_grade="full")
        self.assertEqual(self.action()["stage"], "tech-review")
        self.assertEqual(self.action()["decision_ids"], ["TD-001"])
        self.assertIn("engineering/technical-decisions.json", self.action()["review_inputs"])
        self.assertTrue((self.req / "engineering/technical-decisions.md").exists())
        self.assertFalse(self.advance("tech-review", decision_updates=[])[0])
        self.assertTrue(self.advance("tech-review")[0])
        archive = flow.load_json(self.req / "engineering/technical-decisions.json")
        self.assertEqual(archive["decisions"][0]["updates"], [])
        self.assertTrue(self.advance("design-challenge")[0])
        archive = flow.load_json(self.req / "engineering/technical-decisions.json")
        self.assertEqual([u["stage"] for u in archive["decisions"][0]["updates"]],
                         ["tech-review", "design-challenge"])

    def test_decision_log_preserves_first_choice_across_rejection_fix_and_retest(self):
        self.start_legacy(auto=False)
        self.flow.resume(RID, "确认", confirm="requirements")
        self.assertTrue(self.advance("tech-design", tech_grade="standard")[0])
        self.assertTrue(self.advance("tech-review")[0])
        rejected = {"quality/design-challenge.md": "方案结论：需修改后重新挑战"}
        self.assertTrue(self.advance("design-challenge", "fail", files=rejected)[0])
        self.assertIn("quality/design-challenge.md", self.action()["inputs"])
        changed = dict(DECISION, choice="按时间分片", revision_reason="内存限制")
        self.assertTrue(self.advance("tech-design", tech_grade="standard", technical_decisions=[changed])[0])
        for stage in ("tech-review", "design-challenge", "test-planning", "test-case-review", "implementation"):
            self.assertTrue(self.advance(stage)[0])
        rejected = dict(HAPPY["verification"])
        rejected["quality/volvra-code-review.md"] = "审查结论：打回"
        rejected["quality/defects.md"] = DEFECT.replace("BUG-01", "D-001")
        self.assertTrue(self.advance("verification", "fail", files=rejected,
                                     blocking_issues=[dict(ISSUE, id="D-001")],
                                     decision_updates=[dict(UPDATE, defects=["D-001"], cause="implementation")])[0])
        self.assertIn("quality/acceptance-test.md", self.action()["inputs"])
        self.assertTrue(self.advance("fix", commit=C2, fixes=[dict(FIX, id="D-001")])[0])
        passed = {**HAPPY["verification"], "quality/retest.md": RETEST.replace("BUG-01", "D-001")}
        self.assertTrue(self.advance("verification", commit=C2, files=passed)[0])
        for stage in ("product-acceptance", "quality-review", "release-gate", "knowledge-capture"):
            ok, errors, _ = self.advance(stage, commit=C2)
            self.assertTrue(ok, errors)
        archive = flow.load_json(self.req / "engineering/technical-decisions.json")
        self.assertEqual(archive["mode"], "semi")
        decision, = archive["decisions"]
        self.assertEqual(decision["choice"], DECISION["choice"])
        self.assertEqual(decision["revisions"][0]["choice"], changed["choice"])
        checks = [u for u in decision["updates"] if u["stage"] == "verification"]
        self.assertEqual([u["build_commit"] for u in checks], [C1, C2])
        self.assertEqual(checks[0]["defects"], ["D-001"])
        self.assertEqual(decision["updates"][-1]["result"], "unverified")
