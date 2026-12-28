"""需求名称在新建前校验，旧需求沿用原标识。"""
import json
import subprocess
import sys

from test_flow import FlowCase, PRD, REVIEW_OK, flow


def rid(name):
    return f"REQ-20261228-{name}-003"


class RequirementNameTest(FlowCase):
    def init_repo(self):
        self.root = self.root / "repo"
        self.root.mkdir()
        self.flow.root = self.root
        self.init_project()

    def test_new_name_describes_the_change(self):
        for name in ("lumen", "jackygallery", "003", "003-004", "v2-001", "lumen-003",
                     "new-feature", "app-update", "task-001", "demo-demo",
                     "lumen-req003", "req003-req004", "req-003-id-004"):
            with self.subTest(name=name), self.assertRaisesRegex(flow.FlowError, "需求英文名"):
                self.flow.prepare(rid(name), auto=True)
            self.assertFalse(self.flow.req_dir(rid(name)).exists())
        for name in ("ux-motion-polish", "photo-export", "h5-preview", "feature-flags", "app-icon"):
            self.flow.prepare(rid(name))
            self.assertEqual(self.flow.load_state(rid(name))["requirement_id"], rid(name))

    def test_project_and_app_names_even_when_split_into_words(self):
        root = self.root / ("JackyGallery-" + rid("photo-export"))
        values = root / "app/src/main/res/values"
        values.mkdir(parents=True)
        (values / "resources.xml").write_text(
            '<resources><string name="app_name">拾光 Lumen Studio</string></resources>', encoding="utf-8")
        (root / "settings.gradle.kts").write_text('rootProject.name = "GalleryClient"', encoding="utf-8")
        (root / "package.json").write_text('{"name":"@team/photo-viewer"}', encoding="utf-8")
        project = flow.Flow(root, self.flow.config, self.git)
        for name in ("jacky-gallery", "gallery-client", "lumen-studio", "lumen-studio-v2",
                     "lumenstudio-update", "photo-viewer"):
            with self.subTest(name=name), self.assertRaisesRegex(flow.FlowError, "需求英文名"):
                project.prepare(rid(name))
        project.prepare(rid("photo-export"), auto=True)

    def test_app_names_with_marketing_suffix_or_version_and_incomplete_metadata(self):
        (self.root / "package.json").write_text("{", encoding="utf-8")
        values = self.root / "app/src/main/res/values"
        values.mkdir(parents=True)
        (values / "strings.xml").write_text("<app_name>", encoding="utf-8")
        project = flow.Flow(self.root, self.flow.config, self.git, app_names=["Lumen App", "Bright Studio 2"])
        for name in ("lumen-app-update", "lumen-android", "bright-studio-2-update", "bright-studio-fix"):
            with self.subTest(name=name), self.assertRaisesRegex(flow.FlowError, "需求英文名"):
                project.prepare(rid(name))
        project.prepare(rid("lumen-photo-export"))

    def test_workspace_checks_the_selected_git_base_before_creating_a_branch(self):
        self.init_repo()
        original = self.git.current_branch()
        self.run_command("git", "switch", "-c", "alternate")
        (self.root / "package.json").write_text('{"productName":"Bright Studio"}', encoding="utf-8")
        self.run_command("git", "add", "package.json")
        self.run_command("git", "-c", "user.name=Test", "-c", "user.email=test@example.com",
                         "commit", "-m", "alternate")
        self.run_command("git", "switch", original)
        self.assertFalse((self.root / "package.json").exists())
        for options in ([], ["--worktree"]):
            with self.subTest(options=options):
                result = subprocess.run(
                    [sys.executable, flow.SCRIPT_DIR / "flow.py", "workspace", rid("bright-studio"),
                     "--base", "alternate", *options], cwd=self.root, encoding="utf-8", capture_output=True)
                self.assertEqual(result.returncode, 2, result.stdout)
                self.assertIn("需求英文名", json.loads(result.stdout)["errors"][0])
                self.assertEqual(self.git.current_branch(), original)
                self.assertFalse(self.run_command("git", "branch", "--list", "artifact/*"))

    def test_materials_alone_cannot_bypass_preflight_or_direct_start(self):
        self.req = self.flow.req_dir(rid("lumen"))
        self.write("prd.md", PRD)
        self.write("volvra-prd-review.md", REVIEW_OK)
        for command in (self.flow.preflight, self.flow.start):
            with self.subTest(command=command.__name__), self.assertRaisesRegex(flow.FlowError, "需求英文名"):
                command(self.req.name, False, False)
        self.assertEqual(self.git.branches, [])
        self.assertFalse(self.flow.state_path(self.req.name).exists())

    def test_legacy_prepared_requirement_keeps_directory_branch_and_title(self):
        old = rid("lumen")
        self.req = self.flow.req_dir(old)
        title = "拾光 Lumen · 全产品体验精修与动效升级"
        self.write("prd.md", PRD.replace("垃圾箱自动清理 PRD", title))
        self.write("volvra-prd-review.md", REVIEW_OK)
        self.flow.save_state(old, self.flow.initial_state(old, False))
        self.assertEqual(self.flow.preflight(old), ([], []))
        self.assertEqual(self.flow.start(old, False, False), [])
        self.assertEqual(self.git.branches, ["artifact/" + old])
        self.flow.switch_auto(old)
        self.assertEqual(self.flow.next_action(old)["progress"]["requirement_title"], title)
        self.assertIn(title, self.flow.report(old))
        self.assertEqual(self.flow.load_state(old)["requirement_id"], old)

    def test_inconsistent_state_is_not_a_legacy_requirement(self):
        old = rid("lumen")
        self.flow.save_state(old, self.flow.initial_state(rid("photo-export"), True))
        with self.assertRaisesRegex(flow.FlowError, "标识.*不一致"):
            self.flow.start(old, False, False)
        self.assertEqual(self.git.branches, [])

    def test_progress_ignores_missing_or_non_text_titles(self):
        self.flow.prepare(self.req.name)
        path = self.req / "prd.md"
        path.unlink()
        self.assertIsNone(self.flow.next_action(self.req.name)["progress"]["requirement_title"])
        for source in ("# [外部链接](https://example.org)", "# <img src='url'>", "无标题"):
            path.write_text(source, encoding="utf-8")
            self.assertIsNone(self.flow.next_action(self.req.name)["progress"]["requirement_title"])

    def test_cli_rejects_product_names_before_writes_or_branch_creation(self):
        self.init_repo()
        branch = self.git.current_branch()
        for command, options in (("workspace", ["--worktree"]), ("workspace", []),
                                 ("prepare", ["--auto"]), ("preflight", []), ("start", ["--no-ui"])):
            with self.subTest(command=command, options=options):
                result = subprocess.run(
                    [sys.executable, flow.SCRIPT_DIR / "flow.py", command, rid("bright-studio"),
                     "--app-name", "Bright Studio", *options],
                    cwd=self.root, encoding="utf-8", capture_output=True)
                self.assertEqual(result.returncode, 2, result.stdout)
                self.assertIn("需求英文名", json.loads(result.stdout)["errors"][0])
                self.assertEqual(self.git.current_branch(), branch)
                self.assertFalse(self.flow.req_dir(rid("bright-studio")).exists())
                self.assertFalse(self.root.with_name(self.root.name + "-" + rid("bright-studio")).exists())
                self.assertFalse(self.run_command("git", "branch", "--list", "artifact/*"))
