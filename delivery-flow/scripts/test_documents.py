"""文档修订、入口与历史恢复。每个用例都在独立临时工程里运行。"""
import entry_spec
from test_flow import C1, C2, DEFECT, FIX, HAPPY, ISSUE, PRD, RETEST, REVIEW_OK, RID, FlowCase, flow
from test_modes import UX


class DocumentTest(FlowCase):
    def setUp(self):
        super().setUp()
        (self.req / "volvra-prd-review.md").rename(self.req / "prd-review.md")

    def test_product_sources_keep_design_only_for_reused_ui(self):
        original = "sources/original/request.md"
        design = "sources/design/screen.png"
        for path in (original, design, "sources/reference.jpg", "sources/reference/style.png",
                     "sources/.draft/input.md", "sources/original/.notes"):
            self.write(path, "材料")
        self.write("sources/empty.txt", "")
        self.assertEqual(flow.product_sources(self.req), [original])
        for ui in ("none", "design", "reuse"):
            state = {"routing": {"entry_profile": "change", "ui_scope": ui}}
            paths = entry_spec.paths(self.req, state, {"ui_artifacts": []})
            expected = [design, original] if ui == "reuse" else [original]
            self.assertEqual([path for path in paths if path.startswith("sources/")], expected)

    def test_deleted_content_is_not_a_retired_clause(self):
        self.write("prd.md", PRD.replace("- 4.1.2 未超期的照片保留",
                   "- **4.1.2** 原相册已删除时仍可恢复照片\n- 4.1.3：已删除"))
        self.start()
        self.assertTrue(self.advance("tech-design", tech_grade="light")[0])
        files = dict(HAPPY["test-planning"])
        name = "quality/test-cases.md"
        files[name] = files[name].replace("、4.1.2", "")
        ok, errors, _ = self.advance("test-planning", files=files)
        self.assertFalse(ok)
        self.assertIn("4.1.2", str(errors))
        self.assertTrue(self.advance("test-planning")[0])
        self.assertEqual(self.state()["evidence"]["plan"]["coverage"]["clauses"], 2)

    def test_clause_numbers_near_chinese_words_and_explicit_retirement(self):
        section = """- 见条款4.1.2和4.1.3，已删除内容可恢复
- 4.1.4 已删除的照片不显示
- **4.1.5** （已删除）不再要求用户确认
| 4.1.6 | 已删除 | 需求变更 |
- 4.1.7：已删除
- 4.1.8.2 是四级编号
- `4.1.9` 【已删除】 改见条款4.1.3
"""
        self.assertEqual(flow.prd_clause_ids(section), ["4.1.2", "4.1.3", "4.1.4"])
        self.write("quality/acceptance-test.md", "4.1.10 通过\n4.1.2 通过")
        errors = self.flow.check_clauses(RID, self.flow.stages["verification"])
        self.assertIn("4.1.1", str(errors))

    def test_acceptance_receives_frozen_product_sources_and_decisions(self):
        self.write("sources/original/request.md", "用户原话")
        self.write("flow/review/原意清单.md", "恢复照片")
        self.write("sources/reference/image.png", "参考")
        self.start_legacy(auto=False)
        self.flow.resume(RID, "同意本版", confirm="requirements")
        self.write("sources/unconfirmed.md", "后来放入的材料")
        for stage in ("tech-design", "test-planning", "test-case-review", "implementation", "verification"):
            self.assertNotIn("sources/original/request.md", self.action()["inputs"])
            args = {"tech_grade": "light"} if stage == "tech-design" else {}
            self.assertTrue(self.advance(stage, **args)[0])
        self.assertEqual(self.action()["stage"], "product-acceptance")
        inputs = self.action()["inputs"]
        for path in ("sources/original/request.md", "flow/review/原意清单.md", "flow/decisions.md"):
            self.assertEqual(inputs.count(path), 1)
        self.assertNotIn("sources/reference/image.png", inputs)
        self.assertNotIn("sources/unconfirmed.md", inputs)
        self.write("sources/original/request.md", "替换原话")
        self.assertEqual(self.action()["target"], "requirements")

    def test_lost_or_corrupt_object_never_publishes_incomplete_export(self):
        self.start()
        record, = self.flow.document_history(RID)
        obj = self.req / "flow/.history/objects" / record["files"]["prd-review.md"]
        obj.write_bytes(b"corrupt")
        out = self.root / "export"
        for _ in range(2):
            with self.assertRaisesRegex(flow.FlowError, "缺失或损坏"):
                self.flow.restore(RID, record["id"], out)
            self.assertFalse(out.exists())
            obj.unlink(missing_ok=True)

    def test_history_rejects_path_escape_and_missing_record(self):
        self.start()
        out = self.root / "export"
        for number, path in ((0, "prd.md"), (100, None), (1, "../prd.md")):
            with self.assertRaises(flow.FlowError):
                self.flow.restore(RID, number, out, path)
        with self.assertRaises(flow.FlowError):
            self.flow.restore(RID, 1, self.req / "copy")
        self.assertFalse(out.exists())

    def test_report_lists_only_current_documents_and_proactive_revision_impact(self):
        self.write_prototype()
        self.flow.start(RID, True, False, style="简洁")
        self.flow.resume(RID, "确认规则", confirm="requirements")
        self.advance("ux-design", files=UX)
        self.flow.resume(RID, "确认交互", confirm="ux")
        self.advance("tech-design", tech_grade="light")
        self.advance("test-planning")
        self.assertIn("quality/test-cases.md", self.flow.report(RID))
        self.flow.revise(RID, "ux", "调整交互")
        self.assertIn("tech-design", self.action()["impact"]["affected_stages"])
        report = self.flow.report(RID)
        self.assertIn("prd.md", report)
        self.assertNotIn("quality/test-cases.md", report)
        self.assertNotIn("experience/visual-spec.md", report)
        self.assertEqual(self.state()["confirmations"]["requirements"]["record"], 1)

    def test_prior_review_cannot_be_edited_or_replaced_by_an_empty_round(self):
        previous = "## 评审记录 1\n需求修订：0\n结论：可交付\n"
        self.write("prd-review.md", previous)
        self.start()
        self.flow.revise(RID, "requirements", "变更规则")
        for review in (previous + "## 评审记录 2\n需求修订：1\n",
                       previous.replace("修订：0", "修订：1"),
                       previous + "## 评审记录 2\n需求修订：1\n结论：可交付\n结论：不可交付",
                       previous + "## 评审记录 2\n需求修订：1\n结论：可交付\n隔离情况：未隔离"):
            self.write("prd-review.md", review)
            self.assertTrue(self.flow.preflight(RID)[0])

    def test_review_and_qa_history_are_preserved_across_three_revisions(self):
        self.clarification()
        with (self.req / "requirement-clarification.md").open("a", encoding="utf-8") as handle:
            for i in range(2, 21):
                handle.write(f"| Q-{i:02} | 规则 {i} | 无 | 沿用 | 需求方 | 13:{i:02} |\n")
        review = "## 评审记录 1\n结论：不可交付\n"
        for revision in range(4):
            if revision:
                self.flow.revise(RID, "requirements", f"修改规则 {revision}")
            review += f"## 评审记录 {revision + 2}\n需求修订：{revision}\n结论：可交付\n"
            self.write("prd-review.md", review)
            self.write("prd.md", PRD + f"规则 {revision} 〔澄清 C-01〕")
            self.start()
        self.assertEqual(len(self.flow.document_history(RID, "prd.md")), 4)
        self.assertEqual(len(list(self.req.rglob("*.md"))), 3)
        self.assertEqual(self.action()["inputs"].count("prd.md"), 1)
        self.assertEqual(len({r["files"]["requirement-clarification.md"]
                              for r in self.flow.document_history(RID)}), 1)

    def test_old_state_keeps_snapshot_and_confirmation_path(self):
        (self.req / "prd-review.md").rename(self.req / "volvra-prd-review.md")
        self.flow.prepare(RID)
        state = self.state()
        state.pop("documents")
        state.pop("engineering")
        self.flow.save_state(RID, state)
        self.assertEqual(self.flow.start(RID, False, False), [])
        self.flow.resume(RID, "已确认", confirm="requirements")
        rel = self.state()["confirmations"]["requirements"]["snapshot"]
        self.assertTrue((self.req / rel / "volvra-prd-review.md").exists())
        self.assertTrue(self.advance("tech-design", tech_grade="light")[0])
        self.assertNotIn("documents", self.state())

    def test_design_challenge_returns_editable_scheme_and_protects_upstream(self):
        self.start()
        self.advance("tech-design", tech_grade="standard")
        self.assertTrue(self.advance("tech-review")[0])
        rejected = {"quality/design-challenge.md": "方案结论：需修改后重新挑战\nDC-01 缺少上限"}
        self.assertTrue(self.advance("design-challenge", "fail", files=rejected,
                                     blocking_issues=[{"id": "DC-01", "severity": "P0", "open": True}])[0])
        name = "engineering/volvra-tech-design.md"
        self.write(name, "已调整")
        action = self.action()
        self.assertEqual(action["stage"], "tech-design")
        self.assertNotIn(name, action["inputs"])
        self.assertTrue(self.advance("tech-design", tech_grade="standard", repairs={"DC-01": "限制峰值"},
                                     files={**HAPPY["tech-design"], name: "已调整"})[0])
        self.assertEqual(self.action()["stage"], "design-challenge")
        self.write("prd.md", PRD + "改动")
        self.assertEqual(self.action()["target"], "requirements")

    def test_ux_failure_drops_invalid_verification_inputs_after_fix(self):
        self.write_prototype()
        self.start_legacy(ui=True)
        self.advance("ux-design", files=UX)
        self.advance("tech-design", tech_grade="light")
        for stage in ("test-planning", "test-case-review", "implementation", "verification"):
            self.assertTrue(self.advance(stage)[0])
        files = dict(HAPPY["ux-review"])
        files["experience/usability-walkthrough-report.md"] = "发布结论：阻断发布"
        self.assertTrue(self.advance("ux-review", "fail", files=files)[0])
        self.assertTrue(self.advance("fix", commit=C2)[0])
        action = self.action()
        self.assertEqual(action["stage"], "verification")
        self.assertNotIn("quality/acceptance-test.md", action["inputs"])
        self.assertEqual(action["inputs"].count("engineering/build-readiness.md"), 1)
        record, = self.flow.document_history(RID, "quality/ui-fidelity-test.md")
        self.assertIn("quality/evidence/manifest.json", record["files"])
        self.assertEqual(record["build_commit"], C1)

    def test_old_unchanged_artifact_cannot_be_implicitly_resubmitted(self):
        self.start()
        self.advance("tech-design", tech_grade="light")
        self.flow.revise(RID, "tech", "切换方案")
        ok, errors, _ = self.advance("tech-design", tech_grade="light", files={})
        self.assertFalse(ok)
        self.assertIn("本轮回执", str(errors))

    def test_handoff_rejects_overwritten_test_strategy_and_names_record_for_restore(self):
        self.start()
        self.advance("tech-design", tech_grade="light")
        self.advance("test-planning")
        self.assertTrue(self.advance("test-case-review")[0])
        name = "quality/volvra-test-strategy.md"
        record, = self.flow.document_history(RID, name)
        self.write(name, "换成过期的测试策略")
        with self.assertRaisesRegex(flow.FlowError, f"记录 {record['id']}"):
            self.action()
        self.assertIn("已变化或丢失", self.flow.report(RID))
        self.write(name, HAPPY["test-planning"][name])
        self.assertEqual(self.action()["stage"], "implementation")

    def test_latest_review_cannot_mix_revision_numbers_or_inherit_old_approval(self):
        for text in ("## 评审记录 1\n需求修订：1\n结论：可交付",
                     "## 评审记录 1\n需求修订：0\n需求修订：1\n结论：可交付",
                     "## 评审记录 1\n结论：不可交付\n## 评审记录 2\n上一轮结论：可交付"):
            with self.subTest(text=text):
                self.write("prd-review.md", text)
                self.assertTrue(self.flow.preflight(RID)[0])

    def test_reference_to_superseded_decision_rejected(self):
        self.clarification()
        path = self.req / "requirement-clarification.md"
        self.write(path.name, path.read_text(encoding="utf-8").replace("已明确", "已替代"))
        self.write("prd.md", PRD + "〔澄清 C-01〕")
        self.assertIn("已替代", str(self.flow.preflight(RID)[0]))

    def test_blocked_clarification_and_missing_answers_are_not_ready(self):
        self.clarification()
        self.write("prd.md", PRD + "〔澄清 C-01〕")
        text = (self.req / "requirement-clarification.md").read_text(encoding="utf-8")
        for bad in (text.replace("已明确", "待问"), text.replace("可进入 PRD", "澄清中"),
                    text.replace("Q-01", "Q-02", 1), text + "## 3. 挂起事项\n| 编号 | 是否阻塞开工 |\n| C-02 | 是 |"):
            with self.subTest(bad=bad):
                self.write("requirement-clarification.md", bad)
                self.assertTrue(self.flow.preflight(RID)[0])

    def test_only_last_review_controls_entry_including_isolation_and_revision(self):
        first = "## 评审记录 1\n需求修订：1\n隔离情况：未隔离\n结论：不可交付\n"
        second = "## 评审记录 2\n隔离情况：已隔离\n结论：可交付\n"
        self.write("prd-review.md", first + second)
        self.start()
        self.flow.revise(RID, "requirements", "调整规则")
        self.assertIn("需求修订", str(self.flow.preflight(RID)[0]))
        self.write("prd-review.md", first + second + "## 评审记录 3\n需求修订：1\n结论：不可交付")
        self.assertIn("不能进入流程", str(self.flow.preflight(RID)[0]))
        self.write("prd-review.md", first + second + "## 评审记录 3\n需求修订：1\n结论：可交付")
        self.start()

    def test_ambiguous_paths_are_rejected(self):
        for old, new in (("volvra-prd-review.md", "prd-review.md"),
                         ("volvra-requirement-clarification.md", "requirement-clarification.md")):
            self.write(old, REVIEW_OK)
            self.write(new, REVIEW_OK)
            self.assertIn("同时存在", str(self.flow.preflight(RID)[0]))
            (self.req / old).unlink()

    def clarification(self, answer="30 天"):
        self.write("requirement-clarification.md", f"""# 澄清记录
> 状态：可进入 PRD
## 1. 澄清清单
| 编号 | 维度 | 澄清项 | 状态 | 结论 | 依据 |
| --- | --- | --- | --- | --- | --- |
| C-01 | 规则 | 保留期 | 已明确 | {answer} | Q-01 |
## 2. 问答记录
| 编号 | 问题 | 选项 | 回答（原话） | 回答人 | 时间 |
| Q-01 | 保留多久 | 无 | {answer} | 产品 | 12:30 |
""")

    def test_clarification_links_append_only_and_change_detection(self):
        self.clarification()
        self.assertIn("C-01", str(self.flow.preflight(RID)[0]))
        self.write("prd.md", PRD.replace("4.1.1 超过", "4.1.1 〔澄清 C-01〕超过"))
        self.start()
        self.assertNotIn("requirement-clarification.md", self.action()["inputs"])
        self.clarification("60 天")
        action = self.action()
        self.assertEqual(action["target"], "requirements")
        self.assertEqual(action["changed_files"], ["requirement-clarification.md"])
        self.assertIn("test-planning", action["affected_stages"])
        self.flow.revise(RID, "requirements", "延长保留期")
        self.write("prd-review.md", REVIEW_OK + "需求修订：1")
        self.assertIn("问答", str(self.flow.preflight(RID)[0]))
        (self.req / "requirement-clarification.md").unlink()
        self.assertIn("澄清记录", str(self.flow.preflight(RID)[0]))
        self.clarification()
        with (self.req / "requirement-clarification.md").open("a", encoding="utf-8") as handle:
            handle.write("| Q-02 | 是否要调整 | 无 | 保持原样 | 产品 | 13:00 |\n")
        self.start()

    def test_duplicate_content_shared_and_export_isolated(self):
        self.start()
        self.assertFalse((self.req / "flow/baselines").exists())
        self.flow.revise(RID, "requirements", "更正评审说明")
        self.write("prd-review.md", REVIEW_OK + "需求修订：1")
        self.start()
        records = self.flow.document_history(RID, "prd.md")
        self.assertEqual([r["revision"] for r in records], [0, 1])
        self.assertEqual(len(list((self.req / "flow/.history/objects").iterdir())), 3)
        out = self.root / "export"
        self.flow.restore(RID, records[0]["id"], out)
        self.assertEqual((out / "prd-review.md").read_text(encoding="utf-8"), REVIEW_OK)
        self.assertNotEqual((out / "prd-review.md").read_bytes(), (self.req / "prd-review.md").read_bytes())
        with self.assertRaises((flow.FlowError, FileExistsError)):
            self.flow.restore(RID, records[0]["id"], out)
        self.assertNotIn("flow/.history", str(self.action()["inputs"]))

    def test_original_prd_in_ux_inputs_tech_and_ux_history_survive_revision(self):
        self.write_prototype()
        intent = flow.load_json(self.req / "product-intent.json")
        intent["pages"]["P01"]["source"] = "sources/prd.md"
        self.write("sources/prd.md", "原始规格：超过保留期的照片进入清理")
        flow.write_json(self.req / "product-intent.json", intent)
        self.write("sources/reference/样例.png", "风格参考")
        self.start(ui=True)
        self.assertIn("sources/prd.md", self.action()["inputs"])
        self.assertIn("sources/reference/样例.png", self.action()["inputs"])
        self.assertTrue(self.advance("ux-design", files=UX)[0])
        self.assertTrue(self.advance("tech-design", tech_grade="light")[0])
        tech = "engineering/volvra-tech-design.md"
        self.write(tech, "调整方案")
        self.assertEqual(self.action()["target"], "tech")
        self.flow.revise(RID, "tech", "修改技术选型")
        self.assertTrue(self.advance("tech-design", files={**HAPPY["tech-design"], tech: "调整方案"}, tech_grade="light")[0])
        self.write("experience/visual-spec.md", "新视觉规范")
        self.assertNotIn("entry", self.action()["affected_stages"])
        self.flow.revise(RID, "ux", "视觉调整")
        self.assertEqual(self.action()["stage"], "ux-design")
        self.assertEqual(len(self.flow.document_history(RID, "prd.md")), 1)
        self.assertEqual(len(self.flow.document_history(RID, tech)), 2)
        self.assertEqual(len(self.flow.document_history(RID, "experience/visual-spec.md")), 1)

    def test_failed_and_passed_verification_saved_separately(self):
        self.start_legacy()
        self.advance("tech-design", tech_grade="light")
        self.advance("test-planning")
        self.assertTrue(self.advance("test-case-review")[0])
        self.advance("implementation")
        failed = dict(HAPPY["verification"], **{"quality/volvra-code-review.md": "审查结论：打回"})
        failed["quality/defects.md"] = DEFECT
        self.assertTrue(self.advance("verification", "fail", files=failed, blocking_issues=[ISSUE])[0])
        self.assertTrue(self.advance("fix", commit=C2, fixes=[FIX])[0])
        passed = {**HAPPY["verification"], "quality/retest.md": RETEST}
        self.assertTrue(self.advance("verification", commit=C2, files=passed)[0])
        records = self.flow.document_history(RID, "quality/acceptance-test.md")
        self.assertEqual([(r["result"], r["build_commit"]) for r in records], [("fail", C1), ("pass", C2)])
        self.assertEqual(len(self.state()["evidence"]["runs"]), 2)
