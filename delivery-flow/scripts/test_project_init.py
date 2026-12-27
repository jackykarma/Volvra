"""初始化向导与需求工作区。"""
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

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

    def test_platform_before_environment_and_resume(self):
        first = self.run_wizard()
        self.assertEqual(first["next"], "project")
        self.assertIn("android", first["choices"]["platforms"])
        self.assertFalse(first["tools"])
        self.assertEqual(list(self.root.iterdir()), [])
        android = self.save(dict(kind="new", platforms=["android"], goal="浏览图片"))
        self.assertIn("adb", android["tools"])
        self.assertNotIn("xcodebuild", android["tools"])
        self.assertEqual(android["next"], "knowledge")
        self.assertIn("共建", android["choices"]["sources"]["product"])
        self.assertEqual(self.run_wizard()["answers"], android["answers"])
        self.save(dict(secret="不可保存"), ok=False)
        self.assertEqual(self.run_wizard()["answers"], android["answers"])

    def test_knowledge_only_skips_engineering_questions(self):
        self.save(dict(kind="new", platforms=["ios"], goal="本地记账"))
        self.save(dict(decision="survey"), ok=False)
        self.save(dict(decision="knowledge"), ok=False)
        result = self.save(dict(storage="git", sources={k: "待定" for k in ("product", "domain", "ux", "ui")},
                                content="templates", decision="knowledge"))
        self.assertEqual(result["next"], "knowledge-only")
        self.assertEqual(self.save(dict(decision="pause"))["next"], "engineering")

    def test_recommendations_do_not_save_choices_and_domains_can_resume_individually(self):
        prototype = self.root / "prototype"
        prototype.mkdir()
        (prototype / "index.html").touch()
        result = self.run_wizard()
        self.assertEqual(result["suggestions"]["kind"]["value"], "new")
        self.assertFalse(result["answers"])
        result = self.save(dict(kind="new", platforms=["ios"], goal="相册"))
        self.assertTrue(result["suggestions"]["storage"]["reason"])
        self.save(dict(storage="git", content="gradual", sources={"product": "链接"}))
        remaining = self.run_wizard()
        self.assertEqual(set(remaining["choices"]["sources"]), {"domain", "ux", "ui"})
        self.save(dict(decision="knowledge"), ok=False)
        result = self.save(dict(sources={"domain": "聚合", "ux": "待定", "ui": "共建"}))
        self.assertEqual(result["answers"]["sources"]["product"], "链接")
        self.assertEqual(result["next"], "engineering")

    def test_knowledge_only_and_changed_platform_reset(self):
        self.save(dict(kind="new", platforms=["web"], goal="记事"))
        knowledge = dict(storage="git", sources={k: "共建" for k in ("product", "domain", "ux", "ui")}, content="draft")
        self.save(knowledge)
        self.save(dict(stack="React", constraints="本地存储", architecture="按规模推荐"))
        partial = self.save(dict(environment="浏览器", tests="单元测试", missing="defer",
                                 isolation="branch", base="HEAD", commits="ask"))
        self.assertEqual(partial["next"], "confirm")
        self.assertEqual(self.save({"decision": "knowledge"})["next"], "knowledge-only")
        changed = self.save(dict(platforms=["ios"]))
        self.assertNotIn("decision", changed["answers"])
        self.assertNotIn("tests", changed["answers"])
        self.assertIn("xcodebuild", changed["tools"])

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
        self.save(dict(kind="existing", platforms=["android"], goal="相册"))
        self.assertEqual(self.run_wizard()["next"], "scope")
        self.save(dict(baseline="bad", scope="首页", method="capture"), ok=False)

    def test_site_requires_framework_and_profile_cannot_be_approved_in_wizard(self):
        self.save(dict(kind="new", platforms=["android", "ios"], goal="读书"))
        result = self.save(dict(storage="site", sources={k: "共建" for k in
                              ("product", "domain", "ux", "ui")}, content="draft"))
        self.assertEqual(result["missing"], ["site"])
        self.save(dict(site="unknown"), ok=False)
        self.save(dict(decision="execute"), ok=False)
        result = self.save(dict(site="mkdocs", stack="Flutter"))
        self.assertIn("flutter", result["tools"])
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
