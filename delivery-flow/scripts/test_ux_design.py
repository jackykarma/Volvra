"""定稿前的派发、分维度保真、回执与旧单兼容。"""
import json
import unittest

from test_flow import FlowCase, RID, flow
from test_modes import UX
import page_fidelity
import test_page_samples as samples
import ux_design


VISUAL = "sources/design/visual.png"
INTERACTION = "sources/design/steps.md"
NEW_SKILLS = {*ux_design.EXPLORE, ux_design.CRITIQUE}


class DesignFlowTest(FlowCase):
    def setUp(self):
        super().setUp()
        self.write_prototype()

    def assert_route(self, kind):
        task = self.action()
        self.assertEqual(task["stage"], "ux-design")
        self.assertEqual(task["execution"], "inline")
        self.assertFalse(task["isolation"])
        expected = NEW_SKILLS if kind == "explore" else {ux_design.CRITIQUE} if kind else set()
        self.assertEqual(NEW_SKILLS.intersection(task["skills"]), expected)
        if kind:
            self.assertEqual(task["design_review"], dict(kind=kind, pages={"P01": "4.1.1"}, version=1,
                             isolation=True, guide="docs/design/ux-design.md"))
        else:
            self.assertNotIn("design_review", task)
        return task

    def test_auto_reference_needs_comparison_before_sealing(self):
        self.write("sources/reference/brand.png", "仅参考排版")
        self.start(ui=True)
        self.assert_route("explore")
        ok, errors, state = self.advance("ux-design", files=UX, design_review=None)
        self.assertFalse(ok)
        self.assertIn("design_review", str(errors))
        self.assertNotIn("ux", state["baselines"])
        ok, errors, state = self.advance("ux-design", files=UX)
        self.assertTrue(ok, errors)
        self.assertIn(page_fidelity.CONTRACT, state["baselines"]["ux"]["hashes"])
        self.assertEqual(self.action()["stage"], "tech-design")
        self.assertNotIn("design_review", self.action())
        self.assertIn("选用「底栏」", self.flow.report(RID))

    def test_formal_input_wins_over_style_mode_and_h5(self):
        self.write(VISUAL, "正式视觉稿")
        self.assertEqual(self.flow.start(RID, True, True, design_input="visual",
                                         style="偏好蓝色", visual_source="h5"), [])
        self.flow.switch_auto(RID)
        self.assertEqual(self.assert_route("preserve")["visual_source"], "h5")
        row = dict(samples.SPEC, source=page_fidelity.DESIGN, provided={"visual": VISUAL})
        ok, errors, _ = self.advance("ux-design", files={**UX, page_fidelity.CONTRACT: json.dumps({"P01": row})})
        self.assertFalse(ok)
        self.assertIn("source 须引用", str(errors))
        ok, errors, _ = self.advance("ux-design", files=UX)
        self.assertTrue(ok, errors)
        self.assertEqual(self.action()["stage"], "tech-design")
        self.assertIn("原稿保真与补缺", self.flow.report(RID))

    def test_late_interaction_and_withdrawal_refresh_dispatch(self):
        self.start(ui=True)
        self.assert_route("explore")
        self.write(INTERACTION, "先选照片再恢复")
        self.flow.revise(RID, "ux", "补交交互稿", design_input="interaction")
        self.assertEqual(self.assert_route("preserve")["visual_source"], "h5")
        ok, errors, _ = self.advance("ux-design", files=UX, design_review=samples.design_review("explore"))
        self.assertFalse(ok)
        self.assertIn("preserve", str(errors))
        ok, errors, _ = self.advance("ux-design", files=UX)
        self.assertTrue(ok, errors)
        (self.req / INTERACTION).unlink()
        self.flow.revise(RID, "ux", "撤销交互稿", design_input="none")
        self.assert_route("explore")

    def test_preference_does_not_add_manual_gates(self):
        self.assertEqual(self.flow.start(RID, True, False, style="按品牌手册"), [])
        self.flow.resume(RID, "确认需求", confirm="requirements")
        self.assertEqual(self.assert_route("explore")["design"]["strategy"], "preference")
        ok, errors, _ = self.advance("ux-design", files=UX)
        self.assertTrue(ok, errors)
        self.assertEqual(self.action()["pause"]["kind"], "ux")

    def test_existing_no_research_and_degraded_is_visible(self):
        self.start(ui=True, existing=True)
        self.assert_route("extend")
        review = samples.design_review("extend")
        review.update(isolation="degraded", reviewer=review["author"], limitation="宿主无法隔离，仅作者自检")
        ok, errors, _ = self.advance("ux-design", files=UX, design_review=review)
        self.assertTrue(ok, errors)
        self.assertIn("未独立评审，宿主无法隔离", self.flow.report(RID))

    def test_skip_keeps_original_receipt(self):
        self.assertEqual(self.flow.start(RID, True, False, auto=True, visual_source="skip"), [])
        self.assertNotIn("volvra-visual-design", self.assert_route(None)["skills"])

    def test_pre_upgrade_state_does_not_gain_review_on_resume(self):
        self.flow.prepare(RID, auto=True)
        state = self.state()
        self.assertEqual(state.pop("design_review_version"), 1)
        self.flow.save_state(RID, state)
        self.assertEqual(self.flow.start(RID, True, False), [])
        self.assert_route(None)
        ok, errors, _ = self.advance("ux-design", files=UX)
        self.assertTrue(ok, errors)

    def test_partial_cannot_leave_every_page_unbound(self):
        self.write(VISUAL, "正式稿")
        self.assertEqual(self.flow.start(RID, True, False, auto=True, design_input="partial"), [])
        self.assert_route("preserve")
        row = dict(samples.SPEC, source=page_fidelity.DESIGN, provided={})
        samples.screen(self.req, row["reference"], 8)
        files = {**UX, page_fidelity.CONTRACT: json.dumps({"P01": row})}
        ok, errors, _ = self.advance("ux-design", files=files, artifacts=[*files, row["reference"]])
        self.assertFalse(ok)
        self.assertIn("正式稿未关联", str(errors))


class ReviewValidationTest(unittest.TestCase):
    def check(self, kind, specs, supplied="none", *, skip=None, **overrides):
        strategy = {"explore": "autonomous", "preserve": "provided", "extend": "existing"}[kind]
        flags = dict(page_ids=list(specs), design=dict(strategy=strategy, input=supplied))
        state = dict(design_review_version=1, flags=flags,
                     baselines={"sources": {"hashes": {VISUAL: "v", INTERACTION: "i"}}})
        review = samples.design_review(kind)
        review["pages"] = {key: key + " 已核对恢复按钮与保留期限" for key in specs}
        review.update(overrides)
        receipt = dict(design_review=review, skipped=[{"skill": skip}] if skip else [])
        ux_design.validate(state, receipt, specs)

    def test_both_visual_interaction_and_mixed_partial(self):
        visual = dict(source=VISUAL, provided={"visual": VISUAL})
        interaction = dict(source=INTERACTION, provided={"interaction": INTERACTION})
        both = dict(source=VISUAL, provided={**visual["provided"], **interaction["provided"]})
        gap = dict(source=page_fidelity.DESIGN, provided={})
        for supplied, row in (("both", both), ("visual", visual), ("interaction", interaction)):
            self.check("preserve", {"P01": row}, supplied)
            for other in (gap, dict(row, provided={"spec": VISUAL}), dict(row, source=page_fidelity.DESIGN)):
                with self.subTest(supplied=supplied, other=other), self.assertRaises(ValueError):
                    self.check("preserve", {"P01": row, "P02": other}, supplied)
        self.check("preserve", dict(P01=visual, P02=interaction, P03=gap, P04=both), "partial")
        for bad in (dict(source=VISUAL), dict(visual, provided={}),
                    dict(both, source=INTERACTION), dict(visual, provided={"visual": "sources/reference/a.png"}),
                    dict(visual, provided={"visual": [VISUAL]})):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                self.check("preserve", {"P01": bad}, "partial")
        with self.assertRaises(ValueError):
            self.check("preserve", {"P01": visual}, "both")
        with self.assertRaises(ValueError):
            self.check("preserve", {"P01": visual}, "visual", exploration={})

    def test_rejects_missing_coverage_false_isolation_and_skip(self):
        for override in (dict(pages={}), dict(pages={"P01": "通过"}), dict(pages={"P02": "文字可读"}),
                         dict(reviewer=" DESIGN-1 "), dict(isolation="degraded"), dict(isolation=False),
                         dict(skip=ux_design.CRITIQUE), dict(skip=ux_design.EXPLORE[0])):
            with self.subTest(override=override), self.assertRaises(ValueError):
                self.check("explore", {"P01": {}}, **override)
        with self.assertRaises(ValueError):
            self.check("extend", {"P01": {}}, exploration={})
        with self.assertRaises(ValueError):
            self.check("explore", {"P01": {"provided": {}}})

    def test_alternatives_need_real_distinctions_or_single_constraint(self):
        data = samples.design_review("explore")["exploration"]
        single = dict(data, alternatives={"底栏": "勾选后显示恢复动作"})
        self.check("explore", {"P01": {}}, exploration=dict(single, single_reason="平台只允许系统底栏"))
        for bad in (None, single, dict(single, single_reason="无"), dict(data, selected="未测版"),
                    dict(data, basis="待填"), dict(data, page="P02"),
                    dict(data, alternatives={"底栏": "可见", "详情": "可见 "}),
                    dict(data, alternatives={"底栏": "a", "详情": "b", "弹窗": "c", "浮层": "d"})):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                self.check("explore", {"P01": {}}, exploration=bad)
