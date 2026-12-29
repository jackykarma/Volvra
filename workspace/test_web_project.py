"""在临时 Git 仓库运行真实的订单服务测试，只替代浏览器步骤。"""
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import web_project


class WebProjectTest(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch.object(web_project, "RUNS", self.root))
        self.browser = self.enterContext(patch.object(web_project, "run_browser"))

    def test_reject_invalid_name(self):
        for name in ("", "..", "../outside", "a/b", r"a\b", "-flag", "a b"):
            with self.subTest(name=name), self.assertRaises(ValueError):
                web_project.create(name)
        self.assertFalse(list(self.root.iterdir()))

    def test_existing_run_without_project_is_preserved(self):
        folder = self.root / "archived"
        folder.mkdir()
        record = folder / "report.md"
        record.write_text("已归档", encoding="utf-8")
        with self.assertRaises(FileExistsError):
            web_project.create("archived")
        self.assertEqual(list(folder.iterdir()), [record])
        self.assertEqual(record.read_text(encoding="utf-8"), "已归档")
        self.browser.assert_not_called()

    def test_profile_keeps_project_text_and_uses_section_numbers(self):
        path = self.root / "PROJECT.md"
        path.write_text("## 二、检查\n不同的预期描述\n## 八. 浏览器\n## 九、其他\n", encoding="utf-8")
        profile = web_project.profile_body(self.root)
        self.assertIn("不同的预期描述", profile)
        self.assertEqual(profile.count("| 已验证 |"), 2)
        self.assertTrue(profile.endswith("## 九、其他"))
        path.write_text("## 二、检查\n", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "第八节"):
            web_project.profile_body(self.root)

    def test_copy_is_independent_and_passes_preflight(self):
        project = web_project.create("local_1-a")
        self.browser.assert_called_once_with(project)
        self.assertTrue((project / ".git").is_dir())
        self.assertFalse((project / "verify.py").exists())
        base = subprocess.check_output(["git", "rev-parse", "HEAD^"], cwd=project, text=True).strip()
        profile = (project / ".volvra/knowledge/profile.md").read_text(encoding="utf-8")
        self.assertIn(f"base_commit: {base}", profile)
        self.assertIn("confirmed_by: web-flow-fixture", profile)
        flow = web_project.WORKSPACE.parent / "delivery-flow/scripts/flow.py"
        result = subprocess.check_output([sys.executable, "-B", flow, "preflight"], cwd=project)
        self.assertEqual(json.loads(result), {"ok": True, "errors": [], "warnings": []})
        with self.assertRaises(FileExistsError):
            web_project.create("local_1-a")
        self.assertFalse(subprocess.check_output(["git", "status", "--porcelain"], cwd=project))

    def test_failed_smoke_keeps_only_baseline(self):
        self.browser.side_effect = subprocess.CalledProcessError(1, "smoke.py")
        with self.assertRaises(subprocess.CalledProcessError):
            web_project.create("failed")
        project = self.root / "failed/project"
        self.assertFalse((project / ".volvra").exists())
        self.assertEqual(subprocess.check_output(["git", "rev-list", "--count", "HEAD"], cwd=project).strip(), b"1")

    def test_sort_scenario_routes_and_prepares_in_auto_mode(self):
        project = web_project.create("sort")
        rid = "REQ-20261229-sort-order-amount-001"
        scenario = web_project.WORKSPACE / "scenarios/sort-amount"
        source = project / "workspace" / rid / "sources/request.md"
        source.parent.mkdir(parents=True)
        source.write_bytes((scenario / "request.md").read_bytes())
        flow = web_project.WORKSPACE.parent / "delivery-flow/scripts/flow.py"
        facts = scenario / "routing.json"

        def invoke(*args):
            return json.loads(subprocess.check_output([sys.executable, "-B", flow, *args], cwd=project))

        result = invoke("triage", "--file", facts, "--requirement", rid)
        self.assertEqual(result["action"], "new")
        self.assertEqual(result["missing_sources"], [])
        self.assertEqual(result["routing"]["level"], "high-risk")
        self.assertEqual(result["routing"]["entry_profile"], "full")
        self.assertEqual(result["routing"]["ui_scope"], "design")
        invoke("prepare", rid, "--routing", facts, "--app-name", "青屿花房", "--auto")
        task = invoke("next", rid)
        self.assertEqual(task["mode"], "auto")
        self.assertEqual(task["requirement_id"], rid)
