"""
/*********************************************************************************
 ** Copyright (C), 2019-2029, limao
 ** All rights reserved.
 **
 ** File: - test_install_plugin.py
 ** Description: install_plugin.py 的测试，覆盖符号链接展开、别名目录排除、路径说明、Codex 技能汇总、Owner 入口与配置注册。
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
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import install_plugin as ip  # noqa: E402

OWNER = "---\nname: volvra-demo-owner\ndescription: 演示\n---\n\n# 演示 Owner\n\n技能位于 `teams/demo/skills/`。\n"
SKILL = "---\nname: {name}\ndescription: 演示技能\n---\n\n# {name}\n"
TOML = 'name = "volvra-demo-owner"\ndeveloper_instructions = """\n你的角色定义在仓库文件 teams/demo/volvra-demo-owner.md。先读取。\n"""\n'


class OwnerSkillCase(unittest.TestCase):
    def test_owner_skills_match_registered_agents(self):
        agents = (ip.ROOT / ip.CODEX_AGENTS).glob("volvra-*-owner.toml")
        owners = {agent.stem for agent in agents}
        entries = [
            path
            for directory in ip.skill_dirs(ip.ROOT)
            for path in (ip.ROOT / directory).glob("volvra-*-owner/SKILL.md")
        ]
        self.assertTrue(owners)
        self.assertCountEqual((path.parent.name for path in entries), owners)
        for path in entries:
            name = path.parent.name
            with self.subTest(owner=name):
                header, _, body = path.read_text(encoding="utf-8").partition("\n---\n")
                self.assertIn(f"name: {name}", header.splitlines())
                self.assertIn(f'agent_type="{name}"', body)


class InstallCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        base = Path(self._tmp.name)
        self.root = base / "repo"
        self.home = base / "home"
        self.write("VERSION", "1.2.3\n")
        self.write_json(ip.CURSOR_MANIFEST, {
            "name": "volvra", "version": "1.2.3", "agents": "./.agents/agents/",
            "skills": ["./.agents/skills/", "./teams/demo/skills/"],
        })
        self.write_json(ip.CODEX_MANIFEST, {"name": "volvra", "version": "1.2.3", "description": "演示"})
        self.write(".agents/skills/shared-a/SKILL.md", SKILL.format(name="shared-a"))
        self.write("teams/demo/skills/demo-b/SKILL.md", SKILL.format(name="demo-b"))
        self.write("teams/demo/skills/demo-b/bin/tool.txt", "资源")
        self.write("teams/demo/volvra-demo-owner.md", OWNER)
        self.write(".codex/agents/volvra-demo-owner.toml", TOML)
        self.write(".claude/skills/shared-a/SKILL.md", "别名目录")
        self.write("teams/demo/__pycache__/x.pyc", "cache")
        self.linked = self.link(".agents/agents/volvra-demo-owner.md", "../../teams/demo/volvra-demo-owner.md")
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
            return True
        except OSError:
            path.write_text(OWNER, encoding="utf-8")
            return False

    def test_cursor_install_dereferences_links_and_skips_aliases(self):
        result = ip.install_cursor(self.root, self.home, self.files)
        dst = Path(result["dir"])
        agent = dst / ".agents/agents/volvra-demo-owner.md"
        self.assertFalse(agent.is_symlink())
        text = agent.read_text(encoding="utf-8")
        self.assertTrue(text.startswith("---\nname: volvra-demo-owner"))
        self.assertIn(ip.NOTE_MARKER, text)
        self.assertIn(dst.as_posix(), text)
        self.assertFalse((dst / ".claude").exists())
        self.assertFalse((dst / "teams/demo/__pycache__").exists())
        skill = (dst / "teams/demo/skills/demo-b/SKILL.md").read_text(encoding="utf-8")
        self.assertEqual(skill.count(ip.NOTE_MARKER), 1)
        if self.linked:
            self.assertEqual(result["annotated"], 4)

    def test_cursor_agents_install_to_user_dir(self):
        agents_dir = self.home / ".cursor/agents"
        agents_dir.mkdir(parents=True)
        (agents_dir / "volvra-removed-owner.md").write_text("旧定义", encoding="utf-8")
        (agents_dir / "my-agent.md").write_text("用户自己的", encoding="utf-8")
        result = ip.install_cursor(self.root, self.home, self.files)
        self.assertEqual(result["agents"], ["volvra-demo-owner.md"])
        text = (agents_dir / "volvra-demo-owner.md").read_text(encoding="utf-8")
        self.assertTrue(text.startswith("---\nname: volvra-demo-owner"))
        self.assertIn(Path(result["dir"]).as_posix(), text)
        self.assertFalse((agents_dir / "volvra-removed-owner.md").exists())
        self.assertTrue((agents_dir / "my-agent.md").exists())
        manifest = json.loads((Path(result["dir"]) / ip.CURSOR_MANIFEST).read_text(encoding="utf-8"))
        self.assertNotIn("agents", manifest)
        self.assertEqual(len(manifest["skills"]), 2)

    def test_reinstall_replaces_previous_copy(self):
        ip.install_cursor(self.root, self.home, self.files)
        stale = self.home / ".cursor/plugins/local/volvra/stale.txt"
        stale.write_text("旧文件", encoding="utf-8")
        ip.install_cursor(self.root, self.home, self.files)
        self.assertFalse(stale.exists())

    def test_codex_install_flattens_skills_and_writes_manifest(self):
        old_cache = self.home / ".codex/plugins/cache/volvra-local/volvra/0.0.1"
        old_cache.mkdir(parents=True)
        result = ip.install_codex(self.root, self.home, self.files)
        plugin = Path(result["dir"])
        self.assertEqual(result["skills"], 2)
        self.assertTrue((plugin / "skills/shared-a/SKILL.md").is_file())
        self.assertTrue((plugin / "skills/demo-b/bin/tool.txt").is_file())
        manifest = json.loads((plugin / ip.CODEX_MANIFEST).read_text(encoding="utf-8"))
        self.assertEqual(manifest["skills"], "./skills/")
        self.assertEqual(manifest["interface"]["displayName"], "Volvra")
        market = json.loads((plugin.parent.parent / ".agents/plugins/marketplace.json").read_text(encoding="utf-8"))
        self.assertEqual(market["plugins"][0]["source"]["path"], "./plugins/volvra")
        self.assertFalse(old_cache.exists())
        self.assertTrue((Path(result["cache"]) / "skills/demo-b/SKILL.md").is_file())

    def test_codex_agents_use_absolute_definition_path(self):
        agents_dir = self.home / ".codex/agents"
        agents_dir.mkdir(parents=True)
        (agents_dir / "volvra-removed-owner.toml").write_text("旧入口", encoding="utf-8")
        (agents_dir / "other.toml").write_text("其他", encoding="utf-8")
        result = ip.install_codex(self.root, self.home, self.files)
        self.assertEqual(result["agents"], ["volvra-demo-owner.toml"])
        text = (agents_dir / "volvra-demo-owner.toml").read_text(encoding="utf-8")
        plugin = Path(result["dir"]).as_posix()
        self.assertIn(f"文件 {plugin}/teams/demo/volvra-demo-owner.md", text)
        self.assertNotIn("仓库文件", text)
        self.assertIn(ip.NOTE_MARKER, text)
        self.assertTrue(text.rstrip().endswith('"""'))
        self.assertFalse((agents_dir / "volvra-removed-owner.toml").exists())
        self.assertTrue((agents_dir / "other.toml").exists())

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
        self.write("teams/demo/skills/shared-a/SKILL.md", SKILL.format(name="shared-a"))
        files = self.files + ["teams/demo/skills/shared-a/SKILL.md"]
        with self.assertRaises(ip.InstallError):
            ip.install_codex(self.root, self.home, files)

    def test_broken_symlink_fails(self):
        try:
            os.symlink(os.path.normpath("../missing.md"), self.root / ".agents/agents/broken.md")
        except OSError:
            self.skipTest("当前环境无法创建符号链接")
        with self.assertRaises(ip.InstallError):
            ip.install_cursor(self.root, self.home, self.files + [".agents/agents/broken.md"])

    def test_annotate_without_front_matter_prepends_note(self):
        text = ip.annotate("# 标题\n", Path("/plugin"))
        self.assertTrue(text.startswith("> " + ip.NOTE_MARKER))
        self.assertEqual(ip.annotate(text, Path("/plugin")), text)


if __name__ == "__main__":
    unittest.main()
