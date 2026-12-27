"""可选工具的授权边界、安装命令和诊断结果。测试不联网、不接触设备。"""
import argparse
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import project_tools as tools
from project_init import wizard


class ToolTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name).resolve()
        self.root = self.home / "repo"
        self.root.mkdir()
        home = patch.object(Path, "home", return_value=self.home)
        home.start()
        self.addCleanup(home.stop)
        self.args = argparse.Namespace(root=self.root, tool="graph", action="install", path=None,
                                       version="2.4.0.1", confirm=True, python=None)

    def select(self, **answers):
        return wizard(self.root, patch=dict(kind="new", platforms=["android"], decision="tools") | answers)

    def fake_tool(self, folder, name):
        path = tools.executable(folder / ".venv", tools.COMMANDS[name])
        path.parent.mkdir(parents=True)
        path.touch()
        return path

    def test_plan_does_not_run_commands_and_discovery_ignores_project_tools(self):
        self.args.action = "plan"
        path = self.fake_tool(self.root, "graph")
        with patch.object(tools.shutil, "which", return_value=str(path)), patch.object(tools, "run") as run:
            self.assertFalse(tools.execute(self.args)["paths"])
            self.assertFalse((self.home / ".volvra").exists())
            self.assertFalse((self.root / "workspace").exists())
            run.assert_not_called()
        graph = self.fake_tool(tools.destination(self.root, "graph", "2.4.0.1"), "graph")
        result = self.select(graph="existing")
        info = result["optional_tools"]["graph"]
        self.assertIn(str(graph), info["paths"])
        self.assertEqual(info["suggestion"]["value"], "existing")

    def test_choices_do_not_grant_installation_permission(self):
        with patch.object(tools, "run") as run:
            for mode in ("skip", "later", "guide", "existing"):
                self.select(graph=mode)
                with self.subTest(mode=mode), self.assertRaises(ValueError):
                    tools.execute(self.args)
            self.select(graph="install", decision="pause")
            with self.assertRaises(ValueError):
                tools.execute(self.args)
            self.select(graph="install")
            self.args.confirm = False
            with self.assertRaises(ValueError):
                tools.execute(self.args)
            run.assert_not_called()
        self.assertFalse((self.home / ".volvra").exists())

    def test_android_fallback_is_visible_before_device_access(self):
        with patch.object(tools, "run") as external:
            report = tools.plan(self.root, "artemis")
            choice = self.select(artemis="later")["optional_tools"]["artemis"]
            self.assertEqual(report["fallback"], ("uiautomator", "adb", "manual"))
            self.assertEqual(choice["fallback"], report["fallback"])
            self.assertEqual(report["uiautomator"], "not_probed")
            external.assert_not_called()

    def test_tools_only_never_replays_an_earlier_choice(self):
        self.select(graph="install")
        result = self.select(artemis="guide")
        self.assertEqual(result["tool_scope"], ["artemis"])
        self.assertEqual(wizard(self.root)["tool_scope"], ["artemis"])
        with patch.object(tools, "install") as install, self.assertRaisesRegex(ValueError, "范围"):
            tools.execute(self.args)
        install.assert_not_called()

    def test_artemis_wrong_commit_does_not_contact_device(self):
        path = self.fake_tool(self.home, "artemis")
        (self.home / ".git").mkdir()
        with patch.object(tools, "find_external", return_value="git"), \
                patch.object(tools, "run", return_value=("a" * 40, 0)) as run:
            with self.assertRaisesRegex(ValueError, "提交"):
                tools.verify(self.root, "artemis", path, "b" * 40)
            self.assertEqual(run.call_count, 1)
            self.assertIn("rev-parse", run.call_args.args[0])

    def test_knowledge_only_does_not_install(self):
        self.select(graph="install", decision="knowledge", storage="git", content="templates",
                    sources={k: "待定" for k in ("product", "domain", "ux", "ui")})
        with patch.object(tools, "install") as install, self.assertRaises(ValueError):
            tools.execute(self.args)
        install.assert_not_called()

    def test_graph_install_uses_private_env_without_host_hooks(self):
        self.select(graph="install")
        def fake(command, folder, timeout):
            if "pip" in command:
                self.fake_tool(folder, "graph")
        with patch.object(tools, "run", side_effect=fake) as run:
            result = tools.execute(self.args)
            self.assertEqual(result["status"], "installed")
            self.assertNotIn(self.root, Path(result["path"]).parents)
            self.assertIn("code-review-graph==2.4.0.1", run.call_args.args[0])
            self.assertEqual(run.call_count, 2)
            with self.assertRaisesRegex(ValueError, "已存在"):
                tools.execute(self.args)
            self.assertEqual(run.call_count, 2)
        self.args.path = Path(result["path"])
        self.args.action = "verify"
        with patch.object(tools, "run", return_value=("code-review-graph 2.4.0.1", 0)):
            self.assertEqual(tools.execute(self.args)["status"], "version-checked")
            self.args.version = "0.0.1"
            with self.assertRaises(ValueError):
                tools.execute(self.args)

    def test_only_approved_artemis_commit_and_no_mcp(self):
        self.select(artemis="install")
        self.args.tool = "artemis"
        self.args.version = "a" * 40
        self.args.python = "3.12"
        def fake(command, folder, timeout):
            if "sync" in command:
                self.fake_tool(folder, "artemis")
        with patch.object(tools, "find_external", side_effect=lambda root, cmd: cmd), \
                patch.object(tools, "run", side_effect=fake) as run:
            self.assertEqual(tools.execute(self.args)["status"], "installed")
        steps = [c.args[0] for c in run.call_args_list]
        self.assertIn(tools.ARTEMIS_URL, steps[1])
        self.assertIn(self.args.version, steps[1])
        self.assertIn("--frozen", steps[-1])
        self.assertEqual(steps[-1][-2:], ["--python", "3.12"])
        self.assertFalse(any("mcp" in row or "--fix" in row or "doctor" in row for row in steps))

    def test_doctor_respects_json_verdict_and_suppresses_details(self):
        self.select(artemis="existing")
        self.args.tool = "artemis"
        self.args.action = "verify"
        self.args.path = self.fake_tool(self.home, "artemis")
        self.args.version = None
        for verdict, check, code, status in (("ready", "pass", 0, "ready"), ("degraded", "pass", 0, "degraded"),
                                              ("ready", "missing", 0, "blocked"), ("blocked", "fail", 1, "blocked")):
            report = json.dumps(dict(verdict=verdict, checks=[dict(status=check, required=True, detail="PRIVATE")]))
            with self.subTest(verdict=verdict), patch.object(tools, "run", return_value=(report, code)) as run:
                result = tools.execute(self.args)
                self.assertEqual(result["status"], status)
                self.assertNotIn("PRIVATE", str(result))
                self.assertEqual(run.call_args.args[0][1:], ["doctor", "--json"])

    def test_no_project_binary_or_arbitrary_version(self):
        with patch.object(tools, "run") as run:
            with self.assertRaises(ValueError):
                tools.verify(self.root, "artemis", self.fake_tool(self.root, "artemis"), None)
            for name, version in (("graph", "../a"), ("graph", "1.0 --extra-index-url"),
                                  ("artemis", "main"), ("artemis", "1.0")):
                with self.subTest(version=version), self.assertRaises(ValueError):
                    tools.install(self.root, name, version)
            run.assert_not_called()
