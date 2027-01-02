"""
/*********************************************************************************
 ** Copyright (C), 2019-2029, limao
 ** All rights reserved.
 **
 ** File: - test_install_plugin.py
 ** Description: install_plugin.py 的测试，覆盖插件技能发现、符号链接处理、路径说明、旧入口迁移和配置注册。
 ** Version: 1.0
 ** Date: 2026/12/25
 ** Author: limao
 **
 ** ------------------------------- Revision History: ----------------------------
 ** <author> <date> <version> <desc>
 ** ------------------------------------------------------------------------------
 ** limao 2026/12/25 1.0 INIT
 *********************************************************************************/
"""

import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import install_plugin as ip  # noqa: E402

SKILL = "---\nname: {name}\ndescription: 演示技能\n---\n\n# {name}\n"


class OwnerSkillCase(unittest.TestCase):
    def test_product_skill_resources_and_examples(self):
        product = ip.ROOT / "teams/product-design/skills"
        for entry in product.glob("*/SKILL.md"):
            guide = entry.parent
            examples = guide / "eval/evals.json"
            if not examples.exists():
                continue
            with self.subTest(skill=guide.name):
                data = ip.load_json(examples)
                self.assertEqual(data["skill_name"], guide.name)
                for field in ("id", "name"):
                    values = [case[field] for case in data["evals"]]
                    self.assertEqual(len(values), len(set(values)))
                for case in data["evals"]:
                    for rel in case["files"]:
                        self.assertTrue((guide / rel).is_file(), rel)

    def test_flow_and_team_owners_are_skills_only(self):
        config = ip.load_json(ip.ROOT / "delivery-flow/stages.json")
        owners = {stage["owner"] for stage in config["stages"].values()}
        self.assertTrue(set(config["subagent_owners"]) <= owners)
        owners.add("volvra-flow-owner")
        self.assertFalse(list((ip.ROOT / ".agents/skills").glob("volvra-*-owner")))
        entries = {}
        for directory in ip.skill_dirs(ip.ROOT):
            for path in (ip.ROOT / directory).glob("*/SKILL.md"):
                name = path.parent.name
                self.assertNotIn(name, entries)
                entries[name] = path
        self.assertEqual({name for name in entries if name.endswith("-owner")}, owners)
        for name in owners:
            with self.subTest(owner=name):
                path = entries[name]
                if name == "volvra-flow-owner":
                    self.assertEqual(path, ip.ROOT / "delivery-flow/skills" / name / "SKILL.md")
                else:
                    self.assertEqual(path.parents[3], ip.ROOT / "teams")
                self.assertFalse(path.parent.is_symlink())
                header, _, body = path.read_text(encoding="utf-8").partition("\n---\n")
                self.assertIn(f"name: {name}", header.splitlines())
                self.assertNotIn('agent_type="volvra-', body)
                if name != "volvra-flow-owner":
                    self.assertIn("## 路由规则", body)
                    self.assertIn("## 定位与边界", body)
        for cfg in config["stages"].values():
            team_skills = [*cfg["skills"], *cfg.get("engineering_skills", ()),
                           *cfg.get("legacy", {}).get("skills", ())]
            self.assertTrue(set(team_skills) <= entries.keys())
            for skill in team_skills:
                self.assertEqual(entries[skill].parents[1], entries[cfg["owner"]].parents[1])
        for manifest in (ip.CURSOR_MANIFEST, ip.CODEX_MANIFEST):
            data = ip.load_json(ip.ROOT / manifest)
            self.assertNotIn("agents", data)
        self.assertFalse(list(ip.ROOT.glob("teams/*/volvra-*-owner.md")))
        for directory in (".agents/agents", ".codex/agents", ".codebuddy/agents"):
            self.assertFalse(list((ip.ROOT / directory).glob("volvra-*-owner.*")))
            self.assertFalse((ip.ROOT / directory).is_symlink())

    def test_installed_manifests_expose_all_six_owners_without_project_entries(self):
        # 使用仓库的真实清单及技能文件，模拟在没有 .agents/skills 的业务项目里加载插件。
        owners = {f"volvra-{role}-owner" for role in ("flow", "product", "ux", "dev", "qa", "data")}
        files = [ip.CURSOR_MANIFEST, ip.CODEX_MANIFEST, "VERSION", "delivery-flow/stages.json"]
        for folder in ip.skill_dirs(ip.ROOT):
            files.extend(path.relative_to(ip.ROOT).as_posix() for path in (ip.ROOT / folder).glob("*/SKILL.md"))
        product = ip.ROOT / "teams/product-design/skills"
        for folder in ("references", "templates"):
            files.extend(p.relative_to(ip.ROOT).as_posix() for p in product.glob(f"*/{folder}/*.md"))
        files.append("teams/quality/skills/volvra-eval/agents/openai.yaml")
        files.append("delivery-flow/skills/volvra-rsi/agents/openai.yaml")
        files.extend(ip.INIT_RESOURCES)
        with tempfile.TemporaryDirectory() as tmp:
            cursor = ip.install_cursor(ip.ROOT, tmp, files)
            codex = ip.install_codex(ip.ROOT, tmp, files)
            for location, manifest in ((cursor["dir"], ip.CURSOR_MANIFEST),
                                       (codex["dir"], ip.CODEX_MANIFEST),
                                       (codex["cache"], ip.CODEX_MANIFEST)):
                with self.subTest(location=location):
                    plugin = Path(location)
                    skills = plugin / ip.load_json(plugin / manifest)["skills"]
                    self.assertEqual(skills, plugin / "skills")
                    self.assertFalse(list((plugin / ".agents/skills").glob("volvra-*-owner")))
                    self.assertEqual({p.name for p in skills.glob("volvra-*-owner")}, owners)
                    # 安装副本从扁平目录发现技能，跨技能引用也须在此处可读。
                    for entry in product.glob("*/SKILL.md"):
                        installed = skills / entry.parent.name
                        for guide in [installed / "SKILL.md", *installed.glob("references/*.md")]:
                            for rel in re.findall(r"\]\(([^)]+\.md)\)", guide.read_text(encoding="utf-8")):
                                if rel.startswith(("references/", "templates/", "../")):
                                    self.assertTrue((guide.parent / rel).is_file(), (guide, rel))
                    for name in ("volvra-eval", "volvra-rsi"):
                        entry = skills / name
                        header = (entry / "SKILL.md").read_text(encoding="utf-8").split("\n---\n", 1)[0]
                        self.assertIn("name: " + name, header.splitlines())
                        self.assertEqual("disable-model-invocation: true" in header.splitlines(),
                                         manifest == ip.CURSOR_MANIFEST)
                        if manifest == ip.CODEX_MANIFEST:
                            policy = (entry / "agents/openai.yaml").read_text(encoding="utf-8")
                            self.assertIn("  allow_implicit_invocation: false", policy.splitlines())
                    for name in ("volvra-code-design", "volvra-code-simplification", "volvra-engineering-code-review"):
                        self.assertTrue((skills / name / "SKILL.md").is_file())
                    for rel in ("references/questions.md", "references/survey.md", "references/tools.md"):
                        self.assertTrue((skills / "volvra-project-init" / rel).is_file())
                    self.assertTrue((plugin / "delivery-flow/scripts/android_ui.py").is_file())
                    for name in owners | ip.INIT_SKILLS:
                        entry = skills / name / "SKILL.md"
                        self.assertTrue(entry.is_file() and not entry.is_symlink())
                        text = entry.read_text(encoding="utf-8")
                        header, _, body = text.partition("\n---\n")
                        self.assertIn(f"name: {name}", header.splitlines())
                        self.assertRegex(header, r"(?m)^description: \S")
                        self.assertIn(ip.NOTE_MARKER, body)
                        self.assertIn("`delivery-flow/`", body)
                        self.assertNotIn("`templates/`", body)


class InstallCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        base = Path(self._tmp.name)
        self.root = base / "repo"
        self.home = base / "home"
        self.write("VERSION", "1.2.3\n")
        self.write_json(ip.CURSOR_MANIFEST, {
            "name": "volvra", "version": "1.2.3",
            "skills": ["./.agents/skills/", "./delivery-flow/skills/", "./teams/demo/skills/"],
        })
        self.write_json(ip.CODEX_MANIFEST, {"name": "volvra", "version": "1.2.3", "description": "演示"})
        self.write_json("delivery-flow/stages.json", {"stages": {"demo": {"owner": "volvra-dev-owner"}}})
        self.write(".agents/skills/shared-a/SKILL.md", SKILL.format(name="shared-a"))
        self.write("teams/demo/skills/volvra-dev-owner/SKILL.md", SKILL.format(name="volvra-dev-owner"))
        self.write("delivery-flow/skills/volvra-flow-owner/SKILL.md", SKILL.format(name="volvra-flow-owner"))
        for name in ip.INIT_SKILLS:
            base = "delivery-flow" if name == "volvra-project-init" else "teams/demo"
            self.write(f"{base}/skills/{name}/SKILL.md", SKILL.format(name=name))
        for rel in ip.INIT_RESOURCES:
            self.write(rel, "示例")
        self.write("teams/demo/skills/demo-b/SKILL.md", SKILL.format(name="demo-b"))
        self.write("teams/demo/skills/demo-b/bin/tool.txt", "资源")
        self.write(".workbuddy/skills/shared-a/SKILL.md", "别名目录")
        self.write("teams/demo/__pycache__/x.pyc", "cache")
        self.link("teams/demo/skills/demo-b/reference.txt", "bin/tool.txt")
        self.files = [p.relative_to(self.root).as_posix() for p in self.root.rglob("*") if p.is_file() or p.is_symlink()]

    def tearDown(self):
        self._tmp.cleanup()

    def write(self, rel, text):
        path = self.root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")

    def write_json(self, rel, data):
        self.write(rel, json.dumps(data, ensure_ascii=False))

    def link(self, rel, target):
        path = self.root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        try:
            os.symlink(os.path.normpath(target), path)
        except OSError:
            path.write_text("资源", encoding="utf-8")

    def test_cursor_install_dereferences_links_and_skips_aliases(self):
        result = ip.install_cursor(self.root, self.home, self.files)
        dst = Path(result["dir"])
        reference = dst / "teams/demo/skills/demo-b/reference.txt"
        self.assertFalse(reference.is_symlink())
        self.assertEqual(reference.read_text(encoding="utf-8"), "资源")
        owner = dst / "teams/demo/skills/volvra-dev-owner/SKILL.md"
        text = owner.read_text(encoding="utf-8")
        self.assertTrue(text.startswith("---\nname: volvra-dev-owner"))
        self.assertIn(ip.NOTE_MARKER, text)
        self.assertIn(dst.as_posix(), text)
        self.assertFalse((dst / ".workbuddy").exists())
        self.assertFalse((dst / "teams/demo/__pycache__").exists())
        skill = (dst / "teams/demo/skills/demo-b/SKILL.md").read_text(encoding="utf-8")
        self.assertEqual(skill.count(ip.NOTE_MARKER), 1)
        self.assertEqual(result["skills"], 4 + len(ip.INIT_SKILLS))
        self.assertEqual(ip.load_json(dst / ip.CURSOR_MANIFEST)["skills"], "./skills/")
        self.assertTrue((dst / "skills/demo-b/bin/tool.txt").is_file())
        self.assertFalse((self.home / ".cursor/agents").exists())
        self.assertNotIn("agents", ip.load_json(dst / ip.CURSOR_MANIFEST))

    def test_install_excludes_repository_runs_but_keeps_team_resources(self):
        excluded = ("eval/answers.json", "workspace/archive/quality/P02/public/task.md",
                    "teams/demo/skills/demo-b/.gitkeep",
                    "workspace/demo/quality/evidence/results.md")
        resources = ("teams/quality/eval/README.md", "teams/demo/skills/demo-b/eval/evals.json",
                     "teams/knowledge-data/templates/profile.md")
        for rel in (*excluded, *resources):
            self.write(rel, "样例")
        files = self.files + [*excluded, *resources]
        cursor = ip.install_cursor(self.root, self.home, files)
        codex = ip.install_codex(self.root, self.home, files)
        for location in (cursor["dir"], codex["dir"], codex["cache"]):
            with self.subTest(location=location):
                plugin = Path(location)
                self.assertFalse((plugin / "eval").exists())
                self.assertFalse((plugin / "workspace").exists())
                self.assertFalse(any(plugin.rglob(".gitkeep")))
                for rel in (*resources, "skills/demo-b/eval/evals.json"):
                    self.assertTrue((plugin / rel).is_file(), rel)

    def test_upgrade_retires_only_previous_installer_entries(self):
        for host, suffix, install in (("cursor", ".md", ip.install_cursor), ("codex", ".toml", ip.install_codex)):
            with self.subTest(host=host):
                first = install(self.root, self.home, self.files)
                self.assertEqual(first["retired_agents"], [])
                agents = self.home / f".{host}" / "agents"
                agents.mkdir(parents=True)
                note = ip.LEGACY_NOTE.format(root=Path(first["dir"]).as_posix())
                generated = f"旧入口\n{note}\n本地备注\n"
                for role in ("flow", "dev"):
                    (agents / f"volvra-{role}-owner{suffix}").write_text(generated, encoding="utf-8")
                keep = {
                    "volvra-qa-owner": "用户自建",
                    "volvra-ux-owner": ip.NOTE_MARKER,
                    "volvra-custom-owner": generated,
                    "other": "其他插件",
                }
                for name, text in keep.items():
                    (agents / (name + suffix)).write_text(text, encoding="utf-8")
                backup = self.home / ".volvra/legacy-agents" / host / ("volvra-dev-owner" + suffix)
                backup.parent.mkdir(parents=True)
                backup.write_text("上次备份", encoding="utf-8")
                result = install(self.root, self.home, self.files)
                self.assertEqual(len(result["retired_agents"]), 2)
                self.assertEqual(backup.read_text(encoding="utf-8"), "上次备份")
                for path in result["retired_agents"]:
                    self.assertEqual(Path(path).read_text(encoding="utf-8"), generated)
                self.assertCountEqual([p.stem for p in agents.iterdir()], keep.keys())
                self.assertEqual(install(self.root, self.home, self.files)["retired_agents"], [])
                for name, text in keep.items():
                    self.assertEqual((agents / (name + suffix)).read_text(encoding="utf-8"), text)

    def test_reinstall_replaces_previous_copy(self):
        ip.install_cursor(self.root, self.home, self.files)
        stale = self.home / ".cursor/plugins/local/volvra/stale.txt"
        stale.write_text("旧文件", encoding="utf-8")
        ip.install_cursor(self.root, self.home, self.files)
        self.assertFalse(stale.exists())

    def test_import_check_reports_syntax_error_in_shared_dependency(self):
        entry = "delivery-flow/scripts/flow.py"
        helper = "delivery-flow/scripts/helper.py"
        self.write(entry, "import helper")
        self.write(helper, "def broken(")
        with self.assertRaisesRegex(ip.InstallError, "helper.py"):
            ip.check_flow_imports(self.root, [entry, helper])

    def test_cli_rejects_untracked_flow_imports_before_replacing_hosts(self):
        self.write("delivery-flow/scripts/flow.py", "import os.path, planning as plan\nfrom approval import check\n")
        self.write("delivery-flow/scripts/planning.py", "from records import read\nraise RuntimeError('不应执行模块')")
        self.write("delivery-flow/scripts/records.py", "def read(): pass")
        self.write("delivery-flow/scripts/scratch.py", "未被引用的本地草稿")
        subprocess.run(["git", "init", "-q"], cwd=self.root, check=True)
        subprocess.run(["git", "add", "-f", "--", *self.files, "delivery-flow/scripts/flow.py"],
                       cwd=self.root, check=True, capture_output=True)
        previous = [Path(install(self.root, self.home, self.files)["dir"]) / "previous.txt"
                    for install in (ip.install_cursor, ip.install_codex)]
        for marker in previous:
            marker.write_text("旧版", encoding="utf-8")
        cmd = [sys.executable, "-B", ip.__file__, "--root", self.root, "--home", self.home]
        result = subprocess.run(cmd, capture_output=True, encoding="utf-8")
        self.assertEqual(result.returncode, 1, result.stderr)
        for name in ("planning.py", "approval.py"):
            self.assertIn(name, result.stdout)
        self.assertNotIn("scratch.py", result.stdout)
        self.assertTrue(all(marker.is_file() for marker in previous))
        self.write("delivery-flow/scripts/approval.py", "def check(): pass")
        subprocess.run(["git", "add", "-f", "--", "delivery-flow/scripts/planning.py",
                        "delivery-flow/scripts/approval.py"], cwd=self.root, check=True, capture_output=True)
        result = subprocess.run(cmd, capture_output=True, encoding="utf-8")
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertIn("records.py", result.stdout)
        self.assertTrue(all(marker.is_file() for marker in previous))
        subprocess.run(["git", "add", "-f", "--", "delivery-flow/scripts/records.py"],
                       cwd=self.root, check=True, capture_output=True)
        result = subprocess.run(cmd, capture_output=True, encoding="utf-8")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertFalse(any(marker.exists() for marker in previous))

    def test_codex_install_flattens_skills_and_writes_manifest(self):
        old_cache = self.home / ".codex/plugins/cache/volvra-local/volvra/0.0.1"
        old_cache.mkdir(parents=True)
        result = ip.install_codex(self.root, self.home, self.files)
        plugin = Path(result["dir"])
        self.assertEqual(result["skills"], 4 + len(ip.INIT_SKILLS))
        owner = Path("skills/volvra-dev-owner/SKILL.md")
        self.assertIn(plugin.as_posix(), (plugin / owner).read_text(encoding="utf-8"))
        self.assertTrue((Path(result["cache"]) / owner).is_file())
        self.assertFalse((self.home / ".codex/agents").exists())
        self.assertTrue((plugin / "skills/demo-b/bin/tool.txt").is_file())
        manifest = json.loads((plugin / ip.CODEX_MANIFEST).read_text(encoding="utf-8"))
        self.assertEqual(manifest["skills"], "./skills/")
        self.assertEqual(manifest["interface"]["displayName"], "Volvra")
        market = json.loads((plugin.parent.parent / ".agents/plugins/marketplace.json").read_text(encoding="utf-8"))
        self.assertEqual(market["plugins"][0]["source"]["path"], "./plugins/volvra")
        self.assertFalse(old_cache.exists())
        self.assertTrue((Path(result["cache"]) / "skills/demo-b/SKILL.md").is_file())

    def test_config_registration_is_idempotent(self):
        config = self.home / ".codex/config.toml"
        config.parent.mkdir(parents=True)
        config.write_text('model = "x"\n', encoding="utf-8")
        ip.install_codex(self.root, self.home, self.files)
        self.assertFalse(ip.register_config(config, self.home / "m"))
        text = config.read_text(encoding="utf-8")
        self.assertTrue(text.startswith('model = "x"'))
        self.assertEqual(text.count("[marketplaces.volvra-local]"), 1)
        self.assertEqual(text.count('[plugins."volvra@volvra-local"]'), 1)
        self.assertTrue(config.with_name("config.toml.volvra-bak").is_file())

    def test_duplicate_skill_names_fail(self):
        self.write(".agents/skills/volvra-dev-owner/SKILL.md", SKILL.format(name="volvra-dev-owner"))
        files = self.files + [".agents/skills/volvra-dev-owner/SKILL.md"]
        for install in (ip.install_cursor, ip.install_codex):
            with self.subTest(install=install.__name__), self.assertRaisesRegex(ip.InstallError, "技能重名"):
                install(self.root, self.home, files)

    def test_missing_entry_does_not_replace_previous_installation(self):
        for install in (ip.install_cursor, ip.install_codex):
            result = install(self.root, self.home, self.files)
            for name in ("volvra-flow-owner", "volvra-project-init"):
                with self.subTest(install=install.__name__, name=name):
                    missing = f"delivery-flow/skills/{name}/SKILL.md"
                    with self.assertRaisesRegex(ip.InstallError, f"缺少 {name}"):
                        install(self.root, self.home, [path for path in self.files if path != missing])
                    self.assertTrue((Path(result["dir"]) / "skills" / name / "SKILL.md").is_file())

    def test_invalid_owner_metadata_fails_before_install(self):
        self.write("teams/demo/skills/volvra-dev-owner/SKILL.md", "---\nname: volvra-dev-owner\n---\n")
        with self.assertRaisesRegex(ip.InstallError, "技能名称或描述"):
            ip.install_cursor(self.root, self.home, self.files)

    def test_missing_survey_does_not_remove_plugin(self):
        previous = Path(ip.install_cursor(self.root, self.home, self.files)["dir"])
        with self.assertRaisesRegex(ip.InstallError, "project_survey"):
            ip.install_cursor(self.root, self.home, [p for p in self.files if not p.endswith("project_survey.py")])
        self.assertTrue((previous / "skills/volvra-app-exploration/SKILL.md").is_file())

    def test_broken_symlink_fails(self):
        try:
            os.symlink(os.path.normpath("../missing.md"), self.root / ".agents/skills/broken.md")
        except OSError:
            self.skipTest("当前环境无法创建符号链接")
        with self.assertRaises(ip.InstallError):
            ip.install_cursor(self.root, self.home, self.files + [".agents/skills/broken.md"])

    def test_annotate_without_front_matter_prepends_note(self):
        text = ip.annotate("# 标题\n", Path("/plugin"))
        self.assertTrue(text.startswith("> " + ip.NOTE_MARKER))
        self.assertEqual(ip.annotate(text, Path("/plugin")), text)


if __name__ == "__main__":
    unittest.main()
