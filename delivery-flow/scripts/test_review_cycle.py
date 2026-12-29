"""同一版设计的两方评审、集中返工和修复验证。"""
from test_flow import CHALLENGE, DECISION, RID, UPDATE, FlowCase, flow


TECH = "tech-review"
QA = "design-challenge"
T = "engineering/tech-review.md"
Q = "quality/design-challenge.md"
TR = dict(CHALLENGE, id="TR-01")
REPAIR = {"TR-01": "方案第 3 节增加窗口上限", "DC-01": "第 4 节增加撤权后清空缓存"}
PROOF = {"TR-01": "第 3 节同一窗口最多取两张图", "DC-01": "撤权重入后旧缩略图不再可见"}


class ReviewCycleTest(FlowCase):
    def accept(self, *args, **kwargs):
        ok, errors, _ = self.advance(*args, **kwargs)
        self.assertTrue(ok, errors)

    def reject(self, stage, message, *args, **kwargs):
        before = self.state()
        ok, errors, state = self.advance(stage, *args, **kwargs)
        self.assertFalse(ok)
        self.assertIn(message, str(errors))
        self.assertEqual(before["review_cycle"], state["review_cycle"])
        self.assertEqual(before["technical_decisions"], state["technical_decisions"])

    def design(self, **kwargs):
        self.accept("tech-design", tech_grade="standard", **kwargs)

    def both_fail(self):
        self.start()
        self.design()
        self.accept(TECH, "fail", files={T: "TR-01 未限制窗口"}, blocking_issues=[TR])
        self.accept(QA, "fail", files={Q: "DC-01 撤权时旧图仍可见"}, blocking_issues=[CHALLENGE])

    def test_parallel_actions_are_independent_and_both_may_reject(self):
        self.start()
        self.design()
        first = self.action()
        second = first["parallel_review"]
        self.assertEqual(first["review"]["mode"], "full")
        self.assertEqual(second["stage"], QA)
        self.assertNotEqual(first["receipt"], second["receipt"])
        self.assertNotEqual(first["knowledge"]["context"], second["knowledge"]["context"])
        for task in (first, second):
            self.assertNotIn("engineering/volvra-tech-design.md", task["inputs"])
            self.assertIn("engineering/volvra-tech-design.md", task["review_inputs"])
            self.assertEqual(task["review"]["design_attempt"], 1)
        self.accept(TECH, "fail", files={T: "TR-01 窗口"}, blocking_issues=[TR])
        current = self.action()
        self.assertEqual(current.pop("progress")["stage"], QA)
        self.assertEqual(current.pop("continuation"), "continue")
        self.assertEqual(current, second)
        self.assertNotIn(T, second["inputs"] + second["review_inputs"])
        self.assertEqual(self.flow.metrics(RID)["loop_backs"], 0)
        self.reject(QA, "design_attempt", design_attempt=0)
        self.accept(QA, "fail", files={Q: "DC-01 撤权"}, blocking_issues=[CHALLENGE])
        action = self.action()
        self.assertEqual(action["review"], {"mode": "repair", "issues": {TECH: ["TR-01"], QA: ["DC-01"]}})
        self.assertTrue({T, Q} <= set(action["inputs"]))
        self.assertEqual(self.flow.metrics(RID)["loop_backs"], 1)
        self.assertEqual(self.state()["loops"]["tech-design"], 1)
        self.write(T, "被作者覆盖")
        with self.assertRaisesRegex(flow.FlowError, "已变化"):
            self.action()

    def test_no_silent_closure_and_no_restarting_full_review(self):
        self.both_fail()
        self.reject("tech-design", "repairs", tech_grade="standard", repairs={"TR-01": "只修一项"})
        self.design(repairs=REPAIR)
        first = self.action()
        self.assertEqual(first["review"]["mode"], "verify")
        self.assertEqual(first["review"]["repairs"], {"TR-01": REPAIR["TR-01"]})
        self.assertEqual(first["parallel_review"]["review"]["repairs"], {"DC-01": REPAIR["DC-01"]})
        self.assertEqual(first["decision_ids"], [])
        self.reject(TECH, "resolved", files={T: "TR-01 已通过"})
        self.reject(TECH, "resolved", files={T: "TR-01 已通过"}, resolved={"TR-01": "待定"})
        self.accept(TECH, files={T: "TR-01 已核对"}, resolved={"TR-01": PROOF["TR-01"]})
        self.reject(QA, "超出原阻塞项", "fail", files={Q: "DC-02 新意见"},
                    blocking_issues=[dict(CHALLENGE, id="DC-02")])
        self.accept(QA, "fail", files={Q: "DC-01 未修复"}, blocking_issues=[CHALLENGE])
        self.assertEqual(self.action()["review"]["issues"], {QA: ["DC-01"]})
        self.design(repairs={"DC-01": REPAIR["DC-01"]})
        self.assertEqual(self.action()["stage"], QA)
        self.assertEqual(self.action()["review"]["mode"], "verify")
        self.accept(QA, files={Q: "DC-01 撤权测试通过"}, resolved={"DC-01": PROOF["DC-01"]})
        self.assertEqual(self.action()["stage"], "test-planning")
        self.assertTrue({TECH, QA} <= set(self.state()["completed"]))
        self.assertEqual(self.flow.metrics(RID)["loop_backs"], 2)

    def test_engineering_only_repair_skips_quality_and_checks_linked_decisions(self):
        self.start()
        self.design(technical_decisions=[DECISION, dict(DECISION, id="TD-002")])
        self.accept(TECH, "fail", files={T: "TR-01 未限制窗口"}, blocking_issues=[TR],
                    decision_updates=[dict(UPDATE, defects=["TR-01"]), dict(UPDATE, id="TD-002")])
        self.accept(QA)
        self.design(technical_decisions=[DECISION, dict(DECISION, id="TD-002")], repairs={"TR-01": REPAIR["TR-01"]})
        self.assertEqual(self.action()["decision_ids"], ["TD-001"])
        self.assertNotIn("parallel_review", self.action())
        self.reject(TECH, "超出修复验证范围", decision_updates=[UPDATE, dict(UPDATE, id="TD-002")])
        self.accept(TECH, files={T: "TR-01 已修复"}, resolved={"TR-01": PROOF["TR-01"]})
        self.assertEqual(self.action()["stage"], "test-planning")
        self.assertEqual(self.state()["runs"][QA], 1)
        self.assertEqual([len(r["updates"]) for r in self.state()["technical_decisions"]["decisions"]], [3, 2])

    def test_reports_and_pending_results_are_protected(self):
        self.start()
        self.write("engineering/tech-review-old.md", "已有报告")
        self.design()
        draft = "engineering/tech-review-4-independent-risks.md"
        self.write(draft, "清单")
        self.reject(TECH, "中间文件", files={T: "工程通过"})
        self.assertEqual(self.state()["history"][-1]["result"], "format-error")
        (self.req / draft).unlink()
        self.assertEqual((self.req / "engineering/tech-review-old.md").read_text(encoding="utf-8"), "已有报告")
        self.reject(TECH, "阻塞项", "fail", files={T: "建议统一用词"})
        self.accept(TECH)
        self.accept(QA, "needs-human", human_decisions=[{"id": "Q", "summary": "需确认环境"}])
        self.assertEqual(self.action()["action"], "paused")
        self.flow.resume(RID, "已确认环境")
        self.assertEqual(self.action()["stage"], QA)
        self.assertEqual(self.state()["runs"][TECH], 3)
        self.write(T, "意见被改写")
        with self.assertRaisesRegex(flow.FlowError, "已变化"):
            self.action()

    def test_manual_pause_keeps_return_budget_and_material_change_notifies_both(self):
        self.start()
        self.design()
        self.accept(TECH)
        self.accept(QA, "fail", files={Q: "DC-01 撤权"}, blocking_issues=[CHALLENGE])
        self.flow.pause(RID, "确认变更影响")
        self.flow.resume(RID, "已核对")
        self.assertEqual(self.state()["loops"]["tech-design"], 1)
        self.design(repairs={"DC-01": REPAIR["DC-01"]}, review_impact="撤权时清空缓存改变数据隔离边界")
        action = self.action()
        self.assertEqual(action["review"]["repairs"], {})
        self.assertIn("隔离边界", action["review"]["impact"])
        self.assertEqual(action["parallel_review"]["review"]["mode"], "verify")

    def test_only_changed_slice_plan_reopens_both_reviews_without_a_decision_change(self):
        self.start()
        state = self.state()
        state["entry_clauses"] = ["4.1.1", "4.1.2"]
        state["engineering"]["slice_version"] = 1
        self.flow.save_state(RID, state)
        row = dict(id="S1", goal="清理到期照片", owns=state["entry_clauses"], depends_on=[],
                   protects=[], shared=[], verify="核对保留期两侧的文件", rollback="恢复清理条件")
        plan = dict(slices=[row], integrations=[])
        self.design(slice_plan=plan)
        self.accept(TECH, slice_review={"S1": "用两张照片验证到期判断，原条件可回退"})
        self.accept(QA, "fail", files={Q: "DC-01 缺少重启回读"}, blocking_issues=[CHALLENGE])

        # 补显式修订号后，规范化的计划仍相同，仅原退回方复验。
        self.design(slice_plan=dict(plan, revision=0), repairs={"DC-01": "补充回读说明"})
        self.assertEqual(self.action()["stage"], QA)
        self.assertNotIn("parallel_review", self.action())
        self.accept(QA, "fail", files={Q: "DC-01 回读未核对索引"}, blocking_issues=[CHALLENGE])

        updated = dict(row, verify="重启后同时核对文件和媒体索引")
        self.design(slice_plan=dict(plan, slices=[updated]), repairs={"DC-01": updated["verify"]})
        action = self.action()
        self.assertEqual(action["stage"], TECH)
        self.assertIn("切片", action["review"]["impact"])
        self.assertEqual(action["parallel_review"]["stage"], QA)
        self.assertEqual(action["review"]["repairs"], {})
        self.reject(TECH, "slice_review", slice_review={})
        self.accept(TECH, slice_review={"S1": "重启后能分别核对到期和未到期记录"})
        self.accept(QA, files={Q: "DC-01 重启回读通过"}, resolved={"DC-01": "文件与媒体索引一致"})
        self.assertEqual(self.action()["stage"], "test-planning")

    def test_revision_keeps_evidence_but_starts_a_new_baseline(self):
        self.start()
        self.design()
        self.accept(TECH)
        self.flow.revise(RID, "tech", "改为按用户分组")
        self.assertEqual(len(self.state()["technical_decisions"]["decisions"][0]["updates"]), 1)
        self.design()
        self.assertEqual(self.action()["review"]["mode"], "full")
        self.assertEqual(self.action()["review"]["design_attempt"], 2)
        self.reject(TECH, "design_attempt", design_attempt=1)

    def test_inflight_v2_receipts_keep_serial_review(self):
        self.start()
        state = self.state()
        del state["review_cycle"]
        self.flow.save_state(RID, state)
        self.design()
        self.assertNotIn("review", self.action())
        self.accept(TECH, "fail", files={T: "评审结论：需修改"})
        self.assertEqual(self.action()["stage"], "tech-design")
