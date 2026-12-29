"""原件、逐页实现和本构建的独立验证必须一致。"""
from copy import deepcopy
import json

from test_flow import C1, C2, ENGINEERING_PLAN, HAPPY, RID, FlowCase, flow
from test_modes import UX
import page_fidelity as fidelity
import test_page_samples as samples


class FidelityTest(FlowCase):
    def setUp(self):
        super().setUp()
        self.write_prototype()

    def intent(self, data):
        self.write(fidelity.INTENT, json.dumps(data, ensure_ascii=False))

    def accept(self, stage, **kw):
        ok, errors, _ = self.advance(stage, **kw)
        self.assertTrue(ok, errors)

    def reject(self, stage, reason, **kw):
        ok, errors, state = self.advance(stage, **kw)
        self.assertFalse(ok)
        self.assertIn(reason, str(errors))
        self.assertEqual(state["stage"], stage)

    def design(self):
        self.start(ui=True)
        self.accept("ux-design", files=UX)

    def plan(self):
        self.design()
        self.accept("tech-design", tech_grade="light")
        self.accept("test-planning")
        self.accept("test-case-review")

    def test_entry_sources_and_independent_review(self):
        self.flow.prepare(RID, auto=True)
        self.assertEqual(self.action()["ui_fidelity"]["intent"], fidelity.INTENT)
        (self.req / fidelity.INTENT).unlink()
        self.assertIn(fidelity.INTENT, str(self.flow.preflight(RID, True)))
        self.intent(samples.INTENT)
        self.write("sources/product.md", "从图库打开照片，直接进入编辑")
        self.assertIn("原始需求", str(self.flow.start(RID, True, False)))
        data = deepcopy(samples.INTENT)
        data["pages"]["P01"].update(source="sources/product.md", quote="请先导入副本")
        self.intent(data)
        self.assertIn("引文", str(self.flow.start(RID, True, False)))
        data["pages"]["P01"]["quote"] = "直接进入编辑"
        self.intent(data)
        self.write("volvra-prd-review.md", "- 结论：可交付")
        self.assertIn("原意核对", str(self.flow.start(RID, True, False)))

    def test_all_assumptions_classified_no_unrelated_platform_approval(self):
        data = deepcopy(samples.INTENT)
        self.intent(dict(data, assumptions={}))
        self.assertIn("Q1", str(self.flow.start(RID, True, False)))
        row = {"impact": "change", "reason": "改为先导入副本", "pages": ["P01"], "check": "进入编辑",
               "alternative": "直接编辑", "decision": "Q-01", "answer": "1", "scope": "先导入副本"}
        data["assumptions"]["Q1"] = row
        self.intent(data)
        self.assertIn("问答", str(self.flow.start(RID, True, False)))
        self.write("volvra-requirement-clarification.md", """## 2. 问答记录
|编号|问题|选项|回答|回答人|日期|
|---|---|---|---|---|---|
|Q-01|使用哪种平台|1 Android，2 iOS|1|需求方|12 月|
""")
        self.assertIn("明确范围", str(self.flow.start(RID, True, False)))
        row.update(impact="preserve", reason="设备原件只读，保留直接编辑")
        self.intent(data)
        self.start(ui=True)

    def test_design_cannot_rewrite_five_tools_or_real_waveform(self):
        data = deepcopy(samples.INTENT)
        tools = ["剪辑", "音频", "滤镜", "文字", "贴纸"]
        data["pages"]["P01"].update(controls=tools, facts={"视频轨": "实际抽帧", "原声": "波形"})
        self.intent(data)
        self.start(ui=True)
        row = dict(samples.SPEC, source=fidelity.DESIGN, controls=["剪辑", "变速", "调色", "字幕", "贴纸", "音频"])
        self.reject("ux-design", "顺序", files={**UX, fidelity.CONTRACT: json.dumps({"P01": row})})
        row.update(controls=tools, facts={"视频轨": "色块", "原声": "等高条"})
        self.reject("ux-design", "页面特征", files={**UX, fidelity.CONTRACT: json.dumps({"P01": row})})
        self.assertNotIn("ux", self.state()["baselines"])

    def test_reference_is_mandatory_and_pinned(self):
        self.start(ui=True)
        row = dict(samples.SPEC, source=fidelity.DESIGN)
        self.reject("ux-design", "deleted.png", files={**UX, fidelity.CONTRACT: json.dumps({"P01": row})})
        self.accept("ux-design", files=UX)
        self.assertIn(samples.SPEC["reference"], self.action()["inputs"])
        samples.screen(self.req, samples.SPEC["reference"], 22)
        self.assertEqual(self.action()["target"], "ux")
        self.flow.revise(RID, "ux", "更新参考图")
        self.assertNotIn("page_refs", self.state()["flags"])
        self.write(fidelity.INTENT, "{}")
        self.assertEqual(self.action()["target"], "requirements")

    def test_external_design_cannot_be_replaced_by_prototype(self):
        self.write("sources/design/official.md", "外部视觉稿")
        self.assertEqual(self.flow.start(RID, True, False, auto=True, design_input="visual"), [])
        row = dict(samples.SPEC, source=fidelity.PROTOTYPE)
        self.reject("ux-design", "设计来源", files={**UX, fidelity.CONTRACT: json.dumps({"P01": row})})

    def test_new_source_and_changed_entry_require_impact_and_regression(self):
        self.design()
        self.write("sources/request.md", "首页展示已授权的照片")
        self.assertEqual(self.action()["target"], "requirements")
        self.flow.revise(RID, "requirements", "新增授权后的首页")
        data = deepcopy(samples.INTENT)
        data["pages"]["P01"].update(source="sources/request.md", quote="首页展示已授权的照片", data="已授权图库")
        self.write("volvra-prd-review.md", "- 结论：可交付\n- 需求修订：1\n- 原意核对：P01")
        self.intent(data)
        self.assertIn("新增、修改或移除", str(self.flow.start(RID, True, False)))
        data["changes"] = {"P01": {"reason": "增加全部授权", "impact": "首页与相簿共用索引",
                                  "regression": "从首页验证查看、编辑和撤销授权"}}
        self.intent(data)
        self.start(ui=True)
        self.assertNotIn("page_reviews", self.state())
        self.assertIn("sources/request.md", self.action()["inputs"])

    def test_new_entry_needs_separate_case_and_real_route(self):
        cases = self.req / "cases.md"
        path = "quality/test-cases.md"
        template = HAPPY["test-planning"][path].replace("- 取证：data", "- 页面：P01\n- 取证：ui")
        pages = {"P01": "4.1.1", "P02": "4.1.1"}
        self.write("cases.md", template)
        with self.assertRaisesRegex(ValueError, "P02"):
            flow.qa_evidence.read_cases(cases, pages=pages)
        self.write("cases.md", template.replace("取证：ui", "取证：data"))
        with self.assertRaisesRegex(ValueError, "ui"):
            flow.qa_evidence.read_cases(cases, pages=pages)

    def test_tech_and_review_trace_original_source(self):
        self.design()
        self.reject("tech-design", "P01", tech_grade="light", page_checks={})
        self.accept("tech-design", tech_grade="light")
        self.accept("test-planning")
        rows = samples.checks(self.req, "test-case-review", C1, self.action())
        rows["P01"]["quote"] = "自行改写工作稿"
        self.reject("test-case-review", "原始条款", page_checks=rows)

    def test_entry_defines_initial_state_and_ordered_actions(self):
        self.flow.prepare(RID, auto=True)
        self.assertEqual(self.action()["ui_fidelity"]["path_checks_version"], 1)
        for field, wrong in (("initial", None), ("steps", []), ("steps", ["点播放"]),
                             ("steps", [{"action": "点播放", "after": "待定"}])):
            with self.subTest(field=field, wrong=wrong):
                data = deepcopy(samples.INTENT)
                data["pages"]["P01"][field] = wrong
                self.intent(data)
                self.assertIn(field, str(self.flow.preflight(RID, True)))

    def test_pausing_later_does_not_prove_initial_pause(self):
        data = deepcopy(samples.INTENT)
        page = data["pages"]["P01"]
        page.update(initial="停在首帧，未播放", steps=[{"action": "点播放", "after": "播放中"},
                                                    {"action": "点暂停", "after": "停在当前帧"}])
        self.intent(data)
        self.plan()
        state = self.state()
        action = self.action()
        self.assertEqual(action["fidelity"]["path_checks_version"], 1)
        row = samples.checks(self.req, "implementation", C1, action)["P01"]
        row.update(initial=page["initial"], steps=page["steps"])
        self.assertTrue(fidelity.check_page(self.req, state, "P01", row, C1)["ok"])
        for field, wrong in (("initial", "已自动播放"), ("initial", "可暂停"),
                             ("steps", page["steps"][1:]), ("steps", page["steps"][::-1]),
                             ("steps", [page["steps"][0], {"action": "点暂停", "after": "仍在播放"}]),
                             ("after_screen", None), ("after_screen", row["screen"])):
            with self.subTest(field=field, wrong=wrong), self.assertRaisesRegex(ValueError, field):
                fidelity.check_page(self.req, state, "P01", {**row, field: wrong}, C1)

    def test_window_images_bound_to_each_state_and_minimum_dimensions(self):
        self.plan()
        state = self.state()
        row = samples.checks(self.req, "implementation", C1, self.action())["P01"]
        samples.screen(self.req, row["after_screen"], 82)
        with self.assertRaisesRegex(ValueError, "同一张"):
            fidelity.check_page(self.req, state, "P01", row, C1)
        for width, height in ((1, 1), (120, 1), (1, 120)):
            with self.subTest(width=width, height=height), self.assertRaisesRegex(ValueError, "像素"):
                samples.screen(self.req, row["after_screen"], 24, width, height)
                fidelity.check_page(self.req, state, "P01", row, C1)
        samples.screen(self.req, row["after_screen"], 24)
        samples.screen(self.req, row["screen"], 82, 1, 1)
        with self.assertRaisesRegex(ValueError, "像素"):
            fidelity.check_page(self.req, state, "P01", row, C1)

    def test_legacy_page_accepts_single_original_screen(self):
        self.flow.prepare(RID, auto=True)
        state = self.state()
        state.pop("path_checks_version", None)
        self.flow.save_state(RID, state)
        data = deepcopy(samples.INTENT)
        for k in ("initial", "steps"):
            data["pages"]["P01"].pop(k, None)
        self.intent(data)
        self.plan()
        action = self.action()
        self.assertNotIn("path_checks_version", action["fidelity"])
        row = samples.checks(self.req, "implementation", C1, action)["P01"]
        for k in ("initial", "steps", "after_screen"):
            row.pop(k, None)
        samples.screen(self.req, row["screen"], 82, 1, 1)
        self.assertTrue(fidelity.check_page(self.req, self.state(), "P01", row, C1)["ok"])

    def test_display_only_page_needs_only_initial_image(self):
        data = deepcopy(samples.INTENT)
        data["pages"]["P01"].update(controls=[], steps=[])
        self.intent(data)
        self.start(ui=True)
        state = self.state()
        spec = dict(samples.SPEC, source=fidelity.DESIGN, controls=[])
        self.write(fidelity.CONTRACT, json.dumps({"P01": spec}))
        samples.screen(self.req, spec["reference"], 8)
        fidelity.validate(self.req, state, {"verdict": "pass", "artifacts": [spec["reference"]]})
        state["baselines"]["ux"] = {"hashes": {spec["reference"]: flow.qa_evidence.digest(self.req / spec["reference"])}}
        state["evidence"]["plan"] = {"cases": []}
        state["stage"] = "implementation"
        row = samples.checks(self.req, "implementation", C1, self.action())["P01"]
        row.update(controls=[], steps=[])
        row.pop("after_screen")
        result = fidelity.check_page(self.req, state, "P01", row, C1)
        self.assertNotIn("after_screen_sha256", result)

    def test_fix_must_verify_original_after_screen_before_reuse(self):
        self.plan()
        state = self.state()
        rows = samples.checks(self.req, "implementation", C1, self.action())
        fidelity.validate(self.req, state, {"verdict": "pass", "commit": C1, "page_checks": rows})
        state.update(stage="fix", build_commit=C1)
        receipt = {"verdict": "pass", "commit": C2, "page_checks": {}}
        fidelity.validate(self.req, state, receipt)
        samples.screen(self.req, rows["P01"]["after_screen"], 57)
        with self.assertRaisesRegex(ValueError, "原始核对截图已变化"):
            fidelity.validate(self.req, state, receipt)

    def test_author_cannot_claim_design_or_demo_as_actual(self):
        self.plan()
        rows = samples.checks(self.req, "implementation", C1, self.action())
        self.assertEqual(self.action()["fidelity"]["check"][2], "page-check")
        state = self.state()
        self.assertTrue(fidelity.check_page(self.req, state, "P01", rows["P01"], C1)["ok"])
        state["test_policies"] = [{"scope": "本机图库", "rule": "physical-only", "cases": ["TC-01"],
                                   "defects": []}]
        with self.assertRaisesRegex(ValueError, "physical-only"):
            fidelity.check_page(self.req, state, "P01", rows["P01"], C1)
        rows["P01"]["data"] = "示例库"
        self.reject("implementation", "data", page_checks=rows)
        rows["P01"]["data"] = samples.PAGE["data"]
        samples.screen(self.req, rows["P01"]["screen"], 8)
        self.reject("implementation", "设计对照图", page_checks=rows)
        self.assertNotIn("implementation", self.state()["page_reviews"])

    def test_each_verdict_and_commit_are_checked_on_fix(self):
        self.plan()
        state = self.state()
        state["stage"] = "fix"
        rows = samples.checks(self.req, "fix", C2, self.action())
        receipt = {"page_checks": rows, "verdict": "pass", "commit": C2}
        row = rows["P01"]
        for field, wrong in (("entry", "从调试菜单直达"), ("environment", "offscreen"),
                             ("journey", ["选择", "导入副本"]), ("controls", list(reversed(row["controls"]))),
                             ("facts", {"列表": "按拍摄时间"}), ("build", C1), ("screen", "../test.png")):
            broken = dict(receipt, page_checks={"P01": {**row, field: wrong}})
            with self.subTest(field=field), self.assertRaises(ValueError):
                fidelity.validate(self.req, state, broken)
        for dim in fidelity.DIMENSIONS:
            row["checks"][dim]["result"] = "unverified"
            with self.assertRaisesRegex(ValueError, dim):
                fidelity.validate(self.req, state, receipt)
            row["checks"][dim]["result"] = "pass"
        fidelity.validate(self.req, state, receipt)
        self.assertIn("fix", state["page_reviews"])

    def test_full_flow_binds_latest_qa_screen_and_rechecks_release(self):
        self.init_project()
        self.plan()
        commit = self.commit_implementation()
        self.accept("implementation", commit=commit)
        self.accept("engineering-review", commit=commit)
        for kind, cmd in ENGINEERING_PLAN["commands"].items():
            self.flow.engineering_check(RID, kind, "PC", cmd)
        self.accept("build-check", commit=commit)
        self.assertEqual(self.action()["quality"]["tasks"]["ui"]["fidelity"]["pages"], {"P01": "4.1.1"})
        self.flow.record_evidence(RID, "TC-01", build=commit, environment="PC", summary="实测本机图库",
                                  status="passed", **self.sample_evidence())
        rows = samples.checks(self.req, "verification", commit, self.action())
        evidence = flow.qa_evidence.manifest(self.req, self.state())
        for field in ("screen", "after_screen"):
            broken = deepcopy(rows)
            broken["P01"][field] = "quality/evidence/old.png"
            with self.subTest(field=field), self.assertRaisesRegex(ValueError, "最新执行记录"):
                fidelity.validate(self.req, self.state(), {"verdict": "pass", "page_checks": broken}, evidence)
        self.accept("verification", commit=commit, collect=False)
        self.reject("ux-review", "P01", commit=commit, page_checks={})
        self.accept("ux-review", commit=commit)
        self.accept("product-acceptance", commit=commit)
        self.accept("quality-review", commit=commit)
        self.assertIn("| P01 | 4.1.1 | 通过 | 通过 | 通过 | 通过 | 通过 |", self.flow.report(RID))
        page = self.state()["page_reviews"]["implementation"]["rows"]["P01"]
        for field in ("screen", "after_screen"):
            path = self.req / page[field]
            previous = path.read_bytes()
            samples.screen(self.req, page[field], 15)
            with self.subTest(field=field):
                self.reject("release-gate", "页面证据变动", commit=commit)
            path.write_bytes(previous)
        self.accept("release-gate", commit=commit)

    def test_finding_requires_engineering_response_and_independent_retest(self):
        self.plan()
        state = self.state()
        self.write("flow/ui.md", "UI-08 本机与示例数据入口不同")
        report = {"report": "flow/ui.md", "checked": ["P01"], "commit": C1,
                  "sha256": flow.qa_evidence.digest(self.req / "flow/ui.md")}
        data = {"findings": {"UI-08": {"page": "P01", "severity": "P1", "expected": "实际入口",
                                      "actual": "示例页面", "evidence": "试用记录 1"}}}
        fidelity.register(state, data, report)
        rows = {"P01": {"case": "TC-01"}}
        with self.assertRaisesRegex(ValueError, "UI-08"):
            fidelity._recheck(self.req, state, "fix", rows, C2)
        rows["P01"]["retest"] = {"UI-08": "从授权后的首页进入查看器"}
        fidelity._recheck(self.req, state, "fix", rows, C2)
        self.assertIn("UI-08", fidelity.pending(state))
        fidelity._recheck(self.req, state, "verification", rows, C2)
        self.assertFalse(fidelity.pending(state))

    def test_manual_pause_cannot_be_skipped_by_changing_scope(self):
        self.design()
        self.flow.pause(RID, "等待客户授权")
        with self.assertRaisesRegex(flow.FlowError, "授权暂停"):
            self.flow.revise(RID, "requirements", "改动入口")

    def test_in_flight_v4_keeps_motion_without_page_receipts(self):
        self.flow.prepare(RID, auto=True)
        state = self.state()
        del state["fidelity_version"]
        self.flow.save_state(RID, state)
        (self.req / fidelity.INTENT).unlink()
        self.start(ui=True)
        self.assertIn("motion", self.action())
        self.assertNotIn("fidelity", self.action())
        self.accept("ux-design", files=UX)
        self.accept("tech-design", tech_grade="light")
