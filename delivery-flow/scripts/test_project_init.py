"""初始化向导与需求工作区。"""
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from project_init import wizard
from test_flow import FlowCase, RID, flow


class WizardTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)

    def run_wizard(self, *args, ok=True):
        result = subprocess.run([sys.executable, flow.SCRIPT_DIR / "project_init.py", *args],
                                cwd=self.root, capture_output=True)
        self.assertEqual(result.returncode, 0 if ok else 1, result.stderr or result.stdout)
        return json.loads(result.stdout)

    def save(self, answers, ok=True):
        return self.run_wizard("--answers", json.dumps(answers), ok=ok)

    def assert_question(self, state, field, domain=None):
        self.assertEqual(state["missing"], [field])
        self.assertEqual(state["question"]["field"], field)
        self.assertEqual(state["question"].get("domain"), domain)
        self.assertEqual(state["question"]["text"].count("？"), 1)
        self.assertLessEqual(set(state["choices"]), {field})
        self.assertLessEqual(set(state["suggestions"]), {field})
        self.assertEqual(set(state["optional_tools"]), {field} & {"graph", "artemis"})
        if domain:
            self.assertEqual(list(state["choices"]["sources"]), [domain])

    def test_platform_before_environment_and_resume(self):
        first = self.run_wizard()
        self.assertEqual(first["next"], "project")
        self.assert_question(first, "kind")
        self.assertFalse(first["tools"])
        self.assertEqual(list(self.root.iterdir()), [])
        platform = self.save(dict(kind="new"))
        self.assert_question(platform, "platforms")
        self.assertIn("android", platform["choices"]["platforms"])
        android = self.save(dict(platforms=["android"]))
        self.assertFalse(android["tools"])
        self.assertEqual(android["next"], "knowledge")
        self.assert_question(android, "sources", "product")
        self.assertNotIn("goal", android["answers"])
        self.assertIn("共建", android["choices"]["sources"]["product"])
        self.assertEqual(self.run_wizard()["answers"], android["answers"])
        self.save(dict(secret="不可保存"), ok=False)
        self.assertEqual(self.run_wizard()["answers"], android["answers"])

    def test_all_modes_wait_for_one_answer_and_resume_at_the_same_domain(self):
        for mode in ("recommended", "custom", "quick"):
            with self.subTest(mode=mode), patch("project_init.discover") as probe:
                root = self.root.resolve() / mode
                root.mkdir()
                result = wizard(root, mode, {"kind": "new", "platforms": ["android"]})
                for domain in ("product", "domain", "ux", "ui"):
                    self.assert_question(result, "sources", domain)
                    self.assertEqual(wizard(root)["question"], result["question"])
                    self.assertFalse(result["tools"])
                    result = wizard(root, patch={"sources": {domain: "共建"}})
                self.assert_question(result, "storage")
                self.assert_question(wizard(root, patch={"storage": "site"}), "site")
                self.assert_question(wizard(root, patch={"site": "mkdocs"}), "content")
                probe.assert_not_called()

    def test_android_guidance_waits_for_each_choice_until_confirmation(self):
        root = self.root.resolve()
        result = wizard(root, patch=dict(kind="new", platforms=["android"], storage="git",
                                        sources=dict.fromkeys(("product", "domain", "ux", "ui"), "共建")))
        for field, answer in (("content", "gradual"), ("graph", "skip"),
                              ("missing", "guide"), ("artemis", "later"), ("commits", "ask"), ("decision", "execute")):
            self.assert_question(result, field)
            if field == "missing":
                self.assertIn("真机优先", result["device_policy"])
                self.assertNotIn("environment", result["answers"])
                self.assertIn("adb", result["tools"])
                self.assertNotIn("xcodebuild", result["tools"])
            if field == "decision":
                wizard(root, patch={"decision": "pause"})
                self.assert_question(wizard(root), "decision")
            result = wizard(root, patch={field: answer})
        self.assertEqual(result["next"], "execute")
        self.assertIsNone(result["question"])
        self.assertFalse(result["missing"])
        self.assertFalse({"stack", "constraints", "architecture", "tests", "isolation", "base"} & result["answers"].keys())
        self.assertEqual(result["git_defaults"], {"isolation": "branch", "base": "HEAD"})
        self.assertEqual(result["deferred"], ["stack", "constraints", "architecture", "tests"])

    def test_new_project_with_old_answers_resumes_without_selecting_a_framework(self):
        for mode in ("recommended", "custom", "quick"):
            with self.subTest(mode=mode):
                root = self.root.resolve() / mode
                root.mkdir()
                selected = dict(kind="new", platforms=["ios"], storage="git", content="templates",
                                sources=dict.fromkeys(("product", "domain", "ux", "ui"), "待定"),
                                graph="later", stack="Swift", base="develop", isolation="worktree")
                result = wizard(root, mode, selected)
                self.assert_question(result, "missing")
                self.assertIn("真机优先", result["device_policy"])
                result = wizard(root, patch={"environment": "模拟器", "missing": "guide"})
                self.assert_question(result, "commits")
                self.assertEqual(result["answers"]["environment"], "模拟器")
                result = wizard(root, patch={"commits": "manual"})
                self.assert_question(result, "decision")
                self.assertFalse(result["git_defaults"])
                self.assertEqual(result["answers"]["stack"], "Swift")
                self.assertNotIn("stack", result["deferred"])
                self.assertEqual(wizard(root)["answers"]["isolation"], "worktree")

    def test_filling_another_domain_preserves_volunteered_answers(self):
        self.save(dict(kind="new", platforms=["android"], stack="Kotlin", storage="git",
                       sources={"product": "链接", "ui": "待定"}))
        result = self.save(dict(sources={"domain": "共建"}))
        self.assert_question(result, "sources", "ux")
        self.assertEqual(result["answers"]["stack"], "Kotlin")
        result = self.save(dict(sources={"ux": "共建"}))
        self.assert_question(result, "content")
        self.assertEqual(result["answers"]["stack"], "Kotlin")

    def test_resume_paused_android_setup_without_a_requirement(self):
        state = self.root / "workspace/project-init/wizard.json"
        state.parent.mkdir(parents=True)
        progress = dict(mode="recommended", answers=dict(kind="new", platforms=["android"], decision="pause"))
        state.write_text(json.dumps(progress), encoding="utf-8")
        before = state.read_bytes()
        result = self.run_wizard()
        self.assertEqual(result["next"], "knowledge")
        self.assert_question(result, "sources", "product")
        self.assertEqual(state.read_bytes(), before)
        self.assert_question(self.save(dict(sources={"product": "待定"})), "sources", "domain")
        self.assertNotIn("decision", self.run_wizard()["answers"])

    def test_full_setup_without_product_input(self):
        self.run_wizard("--mode", "quick", "--answers", '{"kind":"new","platforms":["cli"]}')
        self.save(dict(storage="git", sources={k: "待定" for k in ("product", "domain", "ux", "ui")},
                       content="gradual", graph="skip"))
        self.save(dict(stack="Python", constraints="仅用标准库", architecture="单模块"))
        result = self.save(dict(environment="本机", tests="unittest", missing="guide",
                                isolation="branch", base="HEAD", commits="ask"))
        self.assertEqual(result["next"], "confirm")
        result = self.save(dict(decision="execute"))
        self.assertEqual(result["next"], "execute")
        self.assertNotIn("goal", result["answers"])

    def test_legacy_goal_is_optional_and_does_not_reset_configuration(self):
        self.save(dict(kind="new", platforms=["web"], goal="旧版记录", storage="git",
                       sources={"product": "链接"}, content="gradual"))
        self.assertEqual(self.run_wizard()["next"], "knowledge")
        result = self.save(dict(goal="兼容旧输入"))
        self.assertEqual(result["missing"], ["sources"])
        self.assertEqual(result["answers"]["sources"], {"product": "链接"})

    def test_knowledge_only_skips_engineering_questions(self):
        self.save(dict(kind="new", platforms=["ios"]))
        self.save(dict(decision="survey"), ok=False)
        self.save(dict(decision="knowledge"), ok=False)
        result = self.save(dict(storage="git", sources={k: "待定" for k in ("product", "domain", "ux", "ui")},
                                content="templates", decision="knowledge"))
        self.assertEqual(result["next"], "knowledge-only")
        self.assertEqual(self.save(dict(decision="pause"))["missing"], ["graph"])
        self.assert_question(self.save(dict(graph="skip")), "missing")

    def test_recommendations_do_not_save_choices_and_domains_can_resume_individually(self):
        prototype = self.root / "prototype"
        prototype.mkdir()
        (prototype / "index.html").touch()
        result = self.run_wizard()
        self.assertEqual(result["suggestions"]["kind"]["value"], "new")
        self.assertFalse(result["answers"])
        result = self.save(dict(kind="new", platforms=["ios"]))
        self.assert_question(result, "sources", "product")
        self.save(dict(sources={"product": "链接"}))
        remaining = self.run_wizard()
        self.assert_question(remaining, "sources", "domain")
        self.save(dict(decision="knowledge"), ok=False)
        result = self.save(dict(sources={"domain": "聚合", "ux": "待定", "ui": "共建"}))
        self.assertEqual(result["answers"]["sources"]["product"], "链接")
        self.assert_question(result, "storage")
        self.assertTrue(result["suggestions"]["storage"]["reason"])
        result = self.save(dict(storage="git", content="gradual"))
        self.assertEqual(result["missing"], ["graph"])
        self.assert_question(self.save(dict(graph="later")), "missing")

    def test_graph_belongs_to_knowledge_and_artemis_to_android_testing(self):
        self.save(dict(kind="new", platforms=["android", "ios"]))
        result = self.save(dict(storage="git", content="gradual",
                                sources={k: "共建" for k in ("product", "domain", "ux", "ui")}))
        self.assertEqual((result["next"], result["missing"]), ("knowledge", ["graph"]))
        self.assertEqual(result["optional_tools"]["graph"]["owner"], "volvra-data-owner")
        self.assertNotIn("artemis", result["optional_tools"])
        self.assertIn("install", result["choices"]["graph"])
        self.save(dict(graph="skip"))
        self.save(dict(stack="Flutter", constraints="不联网", architecture="单模块"))
        result = self.save(dict(environment="模拟器", tests="单测", missing="guide",
                                isolation="branch", base="HEAD", commits="ask"))
        self.assertEqual((result["next"], result["missing"]), ("verification", ["artemis"]))
        self.assertEqual(result["optional_tools"]["artemis"]["owner"], "volvra-qa-owner")
        self.assertEqual(self.save(dict(artemis="existing"))["next"], "confirm")
        self.assertEqual(self.run_wizard()["answers"]["graph"], "skip")
        self.assertEqual(self.save(dict(decision="execute"))["next"], "execute")
        result = self.save(dict(platforms=["ios"]))
        self.assertNotIn("artemis", result["answers"])
        self.assertNotIn("artemis", result["optional_tools"])
        self.assertEqual(result["answers"]["graph"], "skip")
        self.save(dict(artemis="install"), ok=False)

    def test_tools_only_does_not_require_baseline_or_product_scope(self):
        self.save(dict(kind="existing", platforms=["web"], decision="tools"), ok=False)
        result = self.save(dict(kind="existing", platforms=["web"], decision="tools", graph="guide"))
        self.assertEqual(result["next"], "tools-only")
        self.assertEqual(self.run_wizard()["next"], "tools-only")
        self.assertNotIn("artemis", result["optional_tools"])
        self.assertFalse((self.root / flow.KNOWLEDGE_DIR).exists())
        self.save(dict(graph="bad"), ok=False)

    def test_knowledge_only_and_changed_platform_reset(self):
        self.save(dict(kind="new", platforms=["web"]))
        knowledge = dict(storage="git", sources={k: "共建" for k in ("product", "domain", "ux", "ui")}, content="draft")
        self.save(dict(knowledge, graph="guide"))
        environment = self.save(dict(stack="React", constraints="本地存储", architecture="按规模推荐"))
        self.assertIn("node", environment["tools"])
        partial = self.save(dict(environment="浏览器", tests="单元测试", missing="defer",
                                 isolation="branch", base="HEAD", commits="ask"))
        self.assertEqual(partial["next"], "confirm")
        self.assertEqual(self.save({"decision": "knowledge"})["next"], "knowledge-only")
        changed = self.save(dict(platforms=["ios"]))
        self.assertNotIn("decision", changed["answers"])
        self.assertNotIn("tests", changed["answers"])
        self.assert_question(changed, "sources", "product")
        self.assertFalse(changed["tools"])

    def test_existing_scan_and_dangerous_path(self):
        (self.root / "AndroidManifest.xml").touch()
        (self.root / "feature.kt").touch()
        (self.root / "README.md").touch()
        result = self.run_wizard("--mode", "quick")
        self.assertIn("android", result["detected"]["platforms"])
        self.assertEqual(result["detected"]["kind"], "existing")
        self.assertFalse(result["tools"])
        self.assertEqual(result["mode"], "quick")
        self.save(dict(kind="new"), ok=False)
        self.save(dict(kind="existing", platforms=["android"]))
        result = self.run_wizard()
        self.assertEqual(result["next"], "scope")
        self.assert_question(result, "baseline")
        self.save(dict(baseline="bad", scope="首页", method="capture"), ok=False)

    def test_site_requires_framework_and_profile_cannot_be_approved_in_wizard(self):
        self.save(dict(kind="new", platforms=["android", "ios"]))
        result = self.save(dict(storage="site", sources={k: "共建" for k in
                              ("product", "domain", "ux", "ui")}, content="draft"))
        self.assertEqual(result["missing"], ["site"])
        self.save(dict(site="unknown"), ok=False)
        self.save(dict(decision="execute"), ok=False)
        result = self.save(dict(site="mkdocs", stack="Flutter"))
        self.assert_question(result, "graph")
        environment = self.save(dict(graph="later", constraints="无", architecture="单模块"))
        self.assertIn("flutter", environment["tools"])
        self.assertIn("xcodebuild", environment["tools"])
        self.assertFalse((self.root / flow.KNOWLEDGE_DIR).exists())


class WorkspaceTest(FlowCase):
    def setUp(self):
        super().setUp()
        self.root = self.root / "repo"
        self.root.mkdir()

    def workspace(self, *args, ok=True):
        result = subprocess.run([sys.executable, flow.SCRIPT_DIR / "flow.py", "workspace", RID, *args],
                                cwd=self.root, capture_output=True)
        self.assertEqual(result.returncode == 0, ok, result.stdout)
        return json.loads(result.stdout)

    def test_existing_project_asks_for_baseline_scope_and_method_separately(self):
        commit = self.init_project()
        result = wizard(self.root, patch={"kind": "existing", "platforms": ["web"]})
        for field, answer in (("baseline", commit), ("scope", "首页"), ("method", "code")):
            self.assertEqual(result["missing"], [field])
            self.assertEqual(result["question"]["field"], field)
            self.assertLessEqual(set(result["choices"]), {field})
            self.assertLessEqual(set(result["suggestions"]), {field})
            self.assertFalse(result["optional_tools"])
            result = wizard(self.root, patch={field: answer})
        self.assertEqual(result["question"]["domain"], "product")
        result = wizard(self.root, patch=dict(storage="git", content="templates", graph="skip",
                                             sources=dict.fromkeys(("product", "domain", "ux", "ui"), "链接")))
        for field, answer in (("stack", "TypeScript"), ("constraints", "沿用"), ("architecture", "现有模块"),
                              ("environment", "浏览器"), ("tests", "已有单测")):
            self.assertEqual(result["missing"], [field])
            result = wizard(self.root, patch={field: answer})

    def test_worktree_uses_local_base_and_leaves_main_checkout_intact(self):
        commit = self.init_project()
        original = self.git.current_branch()
        self.run_command("git", "branch", "stable", commit)
        (self.root / "note").write_text("untracked")
        destination = self.root.parent / (self.root.name + "-" + RID)
        result = self.workspace("--worktree", "--base", "stable")
        self.assertEqual(Path(result["root"]), destination)
        self.assertEqual(self.git.current_branch(), original)
        self.assertEqual(flow.GitOps(destination).current_branch(), "artifact/" + RID)
        self.assertFalse((destination / "note").exists())
        self.assertEqual(self.run_command("git", "-C", destination, "rev-parse", "HEAD"), commit)
        self.workspace("--worktree", "--base", "stable", ok=False)
        self.assertTrue((self.root / "note").exists())

    def test_base_only_and_no_overwrite(self):
        self.init_project()
        self.workspace("--base", "HEAD~1", ok=False)
        self.run_command("git", "branch", "base", "HEAD^")
        self.workspace("--base", "base")
        self.assertEqual(self.git.current_branch(), "artifact/" + RID)
        self.assertEqual(self.run_command("git", "rev-parse", "HEAD"), self.run_command("git", "rev-parse", "base"))
        self.workspace("--base", "base", ok=False)
