"""短规格、原意复核与复用页面的入口约束。"""
import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import case_catalog
import entry_spec
import motion_checks
import page_fidelity
import red_line_review
import red_lines
from test_flow import ENGINEERING_PLAN, HAPPY, RID, FlowCase, flow
from test_page_samples import PAGE, SPEC, screen


ENTRY = json.loads((Path(__file__).resolve().parents[1] / "stages.json").read_text("utf-8"))["entry"]
SOURCE = "sources/request.md"
CHANGE = """# 设置入口文案
- 来源：sources/request.md
- 旧值：帮助
- 新值：使用帮助
- 范围：仅设置页
- 不变项：点击目标保持不变
- 风险排除：本页独占标题，不读写数据
- 撤回方法：还原标题
## 验收要点
- 4.1.1 使用帮助完整显示
"""
BUG = """# 导出异常
- 来源：sources/request.md
- 版本：6.1
- 实际结果：空相册导出时闪退
- 期望结果：仍能返回列表
- 期望依据：原版导出规格第 4 条
- 初始条件：打开空相册
- 恢复边界：保持现有格式
## 验收要点
- 4.1.1 导出空相册后仍可返回
"""
BRIEF = """# 空态按钮
- 状态：AI 已确认
- 目标：空态页可返回
- 范围：本地图库
- 规则：空列表时可点击返回
- 异常：超时仅提示
- 不变项：保留原有操作
- 风险：不涉及持久化
## 验收要点
- 4.1.1 空态能返回
"""


class EntrySpecTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.req = Path(tmp.name).resolve() / "workspace" / "demo"
        self.write(SOURCE, PAGE["quote"])
        basis = {"source": SOURCE, "finding": "需求原件", "origin": "task",
                 "sha256": hashlib.sha256((self.req / SOURCE).read_bytes()).hexdigest()}
        self.route = {"entry_profile": "change", "basis": [basis], "ui_scope": "none", "pages": [],
                      "red_lines": [], "project_red_lines": []}
        self.flags = {}
        self.state = {"routing": self.route, "flags": self.flags, "entry_version": 1, "entry_revision": 0,
                      "path_checks_version": 1, "motion_version": 1, "revision": 0}
        self.write("change.md", CHANGE)

    def write(self, name, body):
        dest = self.req / name
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(body if isinstance(body, str) else json.dumps(body), encoding="utf-8")

    def errors(self):
        return entry_spec.check(self.req, None, self.state, ENTRY, True, self.flags)

    def test_change_and_defect_do_not_read_residual_prd(self):
        self.write("prd.md", "## 9. 验收要点\n- 4.9.9 不属于本次材料")
        for profile, path, body in (("change", "change.md", CHANGE), ("defect", "bug.md", BUG)):
            self.route["entry_profile"] = profile
            self.write(path, body)
            self.assertEqual(self.errors(), [])
            self.assertEqual(entry_spec.clauses(self.req, self.state), ["4.1.1"])
            self.assertEqual(set(entry_spec.paths(self.req, self.state, ENTRY)), {path, SOURCE})
            self.assertEqual(red_line_review.risk_inputs([path]), [path])
            self.write(path, body.split("##")[0])
            self.assertTrue(self.errors())
            with self.assertRaises(ValueError):
                entry_spec.clauses(self.req, self.state)

    def test_no_empty_duplicate_or_retired_assertion(self):
        for text in ("4.1.1", "4.1.1 已删除", "4.1.1.1 标题", "4.1.1 标题\n- 4.1.1 重复", "4.1.1 待填"):
            with self.subTest(text=text):
                self.write("change.md", CHANGE.replace("4.1.1 使用帮助完整显示", text))
                self.assertTrue(self.errors())

    def test_change_requires_all_facts_and_independent_original_intent(self):
        for key in ("来源", "范围", "旧值", "新值", "不变项", "风险排除", "撤回方法"):
            self.write("change.md", CHANGE.replace(key + "：", "漏填："))
            self.assertTrue(self.errors(), key)
        review = {"scope": "只改设置", "risks": "检查有无截断", "expected": "仍跳帮助页", "sources": [SOURCE]}
        passed = {"verdict": "pass", "intent_review": review, "isolation": "isolated"}
        entry_spec.check_intent(self.state, passed)
        for invalid in ({"intent_review": {}}, {"intent_review": dict(review, sources=["prd.md"])},
                        {"isolation": "degraded"}, {"intent_review": dict(review, scope="待填")}):
            with self.assertRaisesRegex(ValueError, "intent_review"):
                entry_spec.check_intent(self.state, {**passed, **invalid})
        entry_spec.check_intent(self.state, {"verdict": "fail"})

    def test_defect_guards_follow_actual_spec_and_routing(self):
        self.route.update(entry_profile="defect", red_lines=["R01"])
        self.write("bug.md", BUG)
        self.assertTrue(self.errors())
        self.write("bug.md", BUG + "- 适用红线：R01\n")
        self.assertEqual(self.errors(), [])
        self.assertEqual(entry_spec.rules(self.req, self.state), ["R01"])
        self.write("bug.md", BUG + "- 适用红线：R09\n")
        self.assertTrue(self.errors())
        self.write("bug.md", BUG.replace("- 期望依据", "- 漏填") + "- 适用红线：R01\n")
        self.assertTrue(self.errors())

    def test_design_sources_are_separate_and_new_originals_are_detected(self):
        self.route.update(entry_profile="brief", ui_scope="design", pages=["P01"])
        self.write("sources/design/mock.html", "正式稿")
        self.write("sources/reference/sample.html", "风格参考")
        paths = entry_spec.paths(self.req, self.state, ENTRY)
        self.assertIn(SOURCE, paths)
        self.assertNotIn("sources/design/mock.html", paths)
        self.assertNotIn("sources/reference/sample.html", paths)
        self.write("sources/more.md", "新增限制")
        self.assertIn("sources/more.md", entry_spec.paths(self.req, self.state, ENTRY))

    def test_project_rules_cannot_be_omitted_or_substituted_with_a_source(self):
        rule = "KB-architecture-0002"
        self.write("change.md", CHANGE + f"- 项目红线：禁止改写原件（{rule}）\n")
        self.assertTrue(self.errors())
        self.route.update(entry_profile="defect", project_red_lines=[rule])
        self.write("bug.md", BUG + f"- 参考规格：{rule}\n")
        self.assertTrue(self.errors())
        self.write("bug.md", BUG + f"- 项目红线：禁止改写原件（{rule}）\n")
        self.assertEqual(self.errors(), [])
        self.route["red_lines"] = ["R01"]
        self.write("bug.md", BUG + f"- 适用红线：R01；项目红线 {rule}\n")
        self.assertEqual(self.errors(), [])

    def test_case_catalog_follows_active_material_and_old_pages(self):
        self.reuse()
        self.assertEqual(self.errors(), [])
        self.write("prd.md", "过期的入口")
        self.write("flow/state.json", self.state)
        group = {"requirement_id": "demo"}
        before = case_catalog._references(self.req.parents[1], group)
        self.assertNotIn("prd.md", before)
        self.assertIn("change.md", before)
        screen(self.req, SPEC["reference"], 100)
        self.assertNotEqual(case_catalog._references(self.req.parents[1], group), before)

    def test_full_drops_retired_only(self):
        self.route["entry_profile"] = "full"
        self.write("prd.md", "## 9. 验收要点\n- 4.1.1 已删除\n- 4.1.2 已删除的照片保留\n## 附录\n4.1.3")
        self.assertEqual(entry_spec.clauses(self.req, self.state), ["4.1.2"])

    def test_brief_review_and_prototype(self):
        self.route.update(entry_profile="brief", ui_scope="design", pages=["P01"])
        self.write("prd.md", BRIEF)
        self.write(page_fidelity.INTENT, {"pages": {"P01": dict(PAGE, source=SOURCE)}, "assumptions": {}})
        self.assertTrue(self.errors())
        review = "- 需求修订：0\n- 结论：可交付\n- 原意核对：P01"
        self.write("prd-review.md", review)
        self.assertTrue(self.errors())
        for path in ENTRY["ui_artifacts"]:
            self.write(path, "可回查的原型")
        self.assertEqual(self.errors(), [])
        self.assertEqual(self.flags["page_ids"], {"P01": "4.1.1"})
        for invalid in ("需求修订：1", "隔离情况：未隔离", "结论：不可交付"):
            self.write("prd-review.md", review + "\n- " + invalid)
            self.assertTrue(self.errors())

    def reuse(self, **overrides):
        self.route.update(ui_scope="reuse", pages=["P01"])
        self.flags.update(has_ui=True, visual_source="skip")
        self.write(page_fidelity.INTENT, {"pages": {"P01": dict(PAGE, source=SOURCE)}, "assumptions": {}})
        spec = dict(SPEC, source=SOURCE, difference="仅改可见标题")
        spec.update(overrides)
        self.write(page_fidelity.CONTRACT, {"P01": spec})
        screen(self.req, SPEC["reference"], 55)

    def test_reuse_preserves_the_reference_without_creating_design(self):
        self.reuse()
        self.assertEqual(self.errors(), [])
        self.assertEqual(self.flags["page_refs"], [SPEC["reference"]])
        paths = entry_spec.paths(self.req, self.state, ENTRY)
        self.assertEqual(set(paths), {"change.md", SOURCE, page_fidelity.INTENT, page_fidelity.CONTRACT,
                                      SPEC["reference"]})
        hashes = {p: hashlib.sha256((self.req / p).read_bytes()).hexdigest() for p in paths}
        self.state.update(baselines={"requirements": {"hashes": hashes}})
        action = {"stage": "tech-design", "inputs": []}
        page_fidelity.dispatch(action, self.state)
        self.assertIn(page_fidelity.CONTRACT, action["inputs"])
        self.assertEqual(action["fidelity"]["dimensions"], ["function", "interaction", "layout", "visual"])
        row = dict(PAGE, screen="flow/screens/0/B/fix/old.png", after_screen="flow/screens/0/B/fix/new.png")
        screen(self.req, row["screen"], 55)
        screen(self.req, row["after_screen"], 65)
        with self.assertRaisesRegex(ValueError, "对照图"):
            page_fidelity._screens(self.req, self.state, "fix", "P01", row, PAGE, "B", None)
        screen(self.req, row["screen"], 56)
        self.assertEqual(len(page_fidelity._screens(self.req, self.state, "fix", "P01", row, PAGE, "B", None)), 2)

    def test_reuse_must_keep_scope_and_source(self):
        for invalid in ({"source": "../fake"}, {"difference": "待填"}, {"controls": []}, {"facts": {}}):
            self.reuse(**invalid)
            self.assertTrue(self.errors(), invalid)
        self.reuse()
        self.route["pages"] = ["P02"]
        self.assertTrue(self.errors())

    def test_reuse_cannot_replace_the_original_quote_with_a_working_copy(self):
        self.reuse()
        changed = dict(PAGE, source="change.md", quote="使用帮助完整显示")
        self.write(page_fidelity.INTENT, {"pages": {"P01": changed}, "assumptions": {}})
        self.assertTrue(self.errors())

    def test_reuse_motion_requires_matching_existing_spec(self):
        self.reuse(motion_ids=["M01"])
        self.assertTrue(self.errors())
        self.write(motion_checks.SPEC, "## 动效清单\n|" + "|".join(motion_checks.DESIGN) + "|\n"
                   + "|---" * len(motion_checks.DESIGN) + "|\n|M01|旧稿|返回|收起|1 到 0|200ms|线性|停止|立即收起|")
        self.assertEqual(self.errors(), [])
        self.assertEqual(self.flags["motion_ids"], ["M01"])
        self.assertIn(motion_checks.SPEC, entry_spec.paths(self.req, self.state, ENTRY))


class ReusedPageFlowTest(FlowCase):
    def commit_title(self, title):
        (self.root / "settings.py").write_text(f"title = {title!r}\n", encoding="utf-8")
        self.run_command("git", "add", "--", "settings.py")
        self.run_command("git", "-c", "user.name=FlowTest", "-c", "user.email=test@example.invalid",
                         "-c", "commit.gpgsign=false", "commit", "--quiet", "-m",
                         f"test: 调整设置页文案\n\n修改点：\n- 将 settings.py 中的标题设为{title}")
        return self.git.head_commit()

    def test_reuse_reaches_release_with_fresh_page_evidence(self):
        from test_routed_flow import facts
        self.init_project()
        base = self.commit_title("帮助")
        self.flow = flow.Flow(self.root, flow.load_json(flow.DEFAULT_CONFIG), self.git)
        page = dict(source=SOURCE, quote="仅将帮助改为使用帮助", clause="4.1.1",
                    entry="设置页", data="本机设置", state="打开设置", journey=["打开设置", "进入帮助"],
                    initial="显示使用帮助", steps=[dict(action="点击使用帮助", after="打开帮助页")],
                    controls=["使用帮助"], facts={"标题": "使用帮助"})
        spec = dict(source="settings.py", anchor="设置页帮助入口", interaction="点击进入帮助",
                    forbidden="改变点击去向", controls=page["controls"], facts=page["facts"],
                    bounds={"使用帮助": [10, 70, 60, 18]}, profile=SPEC["profile"],
                    difference="只替换标题", reference="experience/references/help.png")
        self.write("change.md", CHANGE)
        self.write(SOURCE, page["quote"])
        self.write(page_fidelity.INTENT, json.dumps({"pages": {"P01": page}, "assumptions": {}}))
        self.write(page_fidelity.CONTRACT, json.dumps({"P01": spec}))
        screen(self.req, spec["reference"], 55)
        self.flow.prepare(RID, auto=True, routing_data=facts(ui="reuse"))
        self.assertEqual(self.flow.start(RID, True, True), [])
        self.assertEqual(self.action()["stage"], "tech-design")
        self.assertNotIn("ux", self.state()["baselines"])
        self.assertNotIn("prd.md", self.action()["inputs"])
        stages = ("tech-design", "test-planning", "test-case-review", "implementation", "engineering-review",
                  "build-check", "verification", "ux-review", "product-acceptance", "quality-review",
                  "release-gate", "knowledge-capture")
        head = base
        with patch("test_page_samples.PAGE", page), patch("test_page_samples.SPEC", spec):
            for stage in stages:
                action = self.action()
                self.assertEqual(action["stage"], stage)
                self.assertIn(page_fidelity.CONTRACT, action["inputs"])
                files = {name: body.replace("4.1.1、4.1.2", "4.1.1").replace("4.1.1 和 4.1.2", "4.1.1")
                         .replace("4.1.2", "4.1.1") for name, body in HAPPY[stage].items()}
                extra = {}
                if stage == "tech-design":
                    extra["tech_grade"] = "light"
                    extra["slice_plan"] = self.single_slice("设置页显示使用帮助")
                    files["engineering/investigation.md"] = "设置页独立使用本条文案"
                elif stage == "test-planning":
                    module = {"paths": ["settings.py"], "cases": ["TC-01"], "pages": ["P01"]}
                    extra["impact_map"] = {"modules": {"settings": module}, "smoke": ["TC-01"]}
                elif stage == "test-case-review":
                    extra["impact_sha256"] = action["delivery"]["impact_sha256"]
                    self.assertCountEqual(action["intent_review"]["sources"], [SOURCE, "settings.py"])
                    extra["intent_review"] = dict(scope="仅设置页", risks="检查标题截断",
                                                  expected="点击仍进帮助页", sources=action["intent_review"]["sources"])
                elif stage == "implementation":
                    self.register_sample("settings.py", "设置页仍显示旧标题")
                    head = self.commit_title("使用帮助")
                elif stage == "build-check":
                    for kind, command in ENGINEERING_PLAN["commands"].items():
                        self.flow.engineering_check(RID, kind, "local", command)
                ok, errors, _ = self.advance(stage, files=files, commit=head, **extra)
                self.assertTrue(ok, (stage, errors))
        self.assertEqual(self.action()["action"], "awaiting-decision")
        self.assertNotEqual(head, base)
        for stage in ("implementation", "verification", "ux-review"):
            review = self.state()["page_reviews"][stage]
            self.assertEqual(review["build"], head)
            self.assertEqual(len(review["screens"]), 2)
