"""用临时 Git 仓库验证图谱的授权、版本和故障处理，不依赖机器上的图谱工具。"""

import argparse
import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import kb_graph


class GraphTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name).resolve()
        self.root = self.home / "sample project"
        self.root.mkdir()
        self.git("init", "-q")
        self.git("config", "user.name", "test")
        self.git("config", "user.email", "test@example.org")
        self.head = self.commit("v1")
        self.tool = self.home / "code-review-graph.exe"
        self.tool.write_bytes(b"fixture")
        self.tool.chmod(0o700)
        self.version = "2.4.0.1"
        self.calls = []
        self.fault = None
        self.query_reply = dict(status="ok", results=[dict(file_path="caller.py", name="save")])
        self.parser = argparse.ArgumentParser()
        kb_graph.register(self.parser.add_subparsers())
        self.real_run = subprocess.run
        for mock in (patch.object(Path, "home", return_value=self.home),
                     patch.object(subprocess, "run", side_effect=self.simulate)):
            mock.start()
            self.addCleanup(mock.stop)

    def git(self, *args):
        return subprocess.run(["git", *args], capture_output=True, check=True, cwd=self.root,
                              encoding="utf-8").stdout.strip()

    def commit(self, value):
        (self.root / "api.py").write_text(value, encoding="utf-8")
        (self.root / "caller.py").write_text("api()", encoding="utf-8")
        self.git("add", ".")
        self.git("commit", "-qm", value)
        return self.git("rev-parse", "HEAD")

    def simulate(self, cmd, **options):
        if Path(cmd[0]).name.lower() in ("git", "git.exe"):
            return self.real_run(cmd, **options)
        self.assertEqual(Path(cmd[0]), self.tool)
        self.assertFalse(options.get("shell"))
        self.assertGreater(options["timeout"], 0)
        env = options["env"]
        self.assertFalse(Path(env["CRG_HOME"]).is_relative_to(self.root))
        self.assertFalse(Path(options["cwd"]).is_relative_to(self.root))
        op = cmd[1]
        self.calls.append(op)
        if self.fault:
            self.fault(op)
        if op == "--version":
            return subprocess.CompletedProcess(cmd, 0, "code-review-graph " + self.version)
        self.assertEqual(Path(cmd[cmd.index("--repo") + 1]), self.root)
        data = Path(env["CRG_DATA_DIR"])
        self.assertFalse(data.is_relative_to(self.root))
        if op in ("build", "update", "status"):
            self.assertEqual(Path(cmd[cmd.index("--data-dir") + 1]), data)
        db = data / "graph.db"
        self.db = db
        if op in ("build", "update"):
            if op == "update":
                self.assertEqual(cmd[cmd.index("--base") + 1], db.read_text())
            db.write_text(self.head)
            return subprocess.CompletedProcess(cmd, 0, "")
        if op == "status":
            reply = dict(built_at_commit=db.read_text(), current_sha=self.head, files=2,
                         build_incomplete=False)
        elif op == "query":
            self.assertIn("callers_of", cmd)
            self.assertIn("API", cmd)
            reply = self.query_reply
        elif op == "impact":
            self.assertIn("api.py", cmd)
            reply = dict(status="ok", impacted_nodes=[dict(file_path="caller.py", name="C:/src/caller.py")],
                         impacted_files=[str(self.root / "caller.py"), "../secret"])
        else:
            self.fail(f"不允许的命令 {op}")
        return subprocess.CompletedProcess(cmd, 0, json.dumps(reply))

    def graph(self, *args):
        return kb_graph.dispatch(SimpleNamespace(root=self.root), self.parser.parse_args(["graph", *args]))

    def enable(self):
        return self.graph("enable", "--version", self.version, "--tool", str(self.tool))

    def test_repository_cannot_opt_in_or_supply_executable(self):
        config = self.root / ".volvra" / "graph.json"
        config.parent.mkdir()
        config.write_text(json.dumps(dict(tool=str(self.tool), version=self.version)))
        self.assertEqual(kb_graph.ensure(self.root)["status"], "disabled")
        local = self.root / self.tool.name
        local.write_bytes(b"not trusted")
        local.chmod(0o700)
        self.assertFalse(self.graph("enable", "--version", self.version, "--tool", str(local))["ok"])
        self.assertEqual(self.calls, [])

    def test_explicit_version_and_binary_must_match(self):
        self.assertFalse(self.graph("enable", "--version", "1.0", "--tool", str(self.tool))["ok"])
        self.assertEqual(kb_graph.ensure(self.root)["status"], "disabled")
        self.assertEqual(self.enable()["action"], "build")
        self.calls.clear()
        self.tool.write_bytes(b"changed")
        self.assertEqual(kb_graph.ensure(self.root)["status"], "fallback")
        self.assertEqual(self.calls, [])

    def test_no_cache_can_be_created_under_repository(self):
        with patch.object(Path, "home", return_value=self.root):
            self.assertEqual(self.enable()["status"], "fallback")
        self.assertFalse((self.root / ".volvra").exists())
        self.assertEqual(self.calls, [])

    def test_empty_project_waits_for_first_commit_and_isolated_grant(self):
        original = self.root
        self.root = self.home / "empty"
        self.root.mkdir()
        self.git("init", "-q")
        self.git("config", "user.name", "test")
        self.git("config", "user.email", "test@example.org")
        self.assertEqual(self.enable()["status"], "fallback")
        self.assertEqual(self.graph("status")["status"], "enabled")
        self.assertEqual(kb_graph.ensure(original)["status"], "disabled")
        self.head = self.commit("initial")
        self.assertEqual(kb_graph.ensure(self.root)["action"], "build")

    def test_reuse_update_upgrade_and_disable(self):
        self.assertEqual(self.enable()["action"], "build")
        first_db = self.db
        result = self.graph("ensure", "--seed", "API", "--seed", "api.py", "--commit", self.head)
        self.assertEqual((result["status"], result["action"]), ("ready", "reuse"))
        self.assertCountEqual(result["related"], ["caller.py", "save"])
        self.assertIn("impact", self.calls)
        self.assertIn("query", self.calls)
        self.head = self.commit("v2")
        self.assertEqual(kb_graph.ensure(self.root)["action"], "update")
        self.assertEqual(first_db.read_text(), self.head)
        self.version = "2.5.0"
        self.assertEqual(kb_graph.ensure(self.root)["status"], "fallback")
        self.assertEqual(self.enable()["action"], "rebuild")
        self.assertNotEqual(self.db, first_db)
        self.assertEqual(self.calls.count("build"), 2)
        self.calls.clear()
        self.assertEqual(self.graph("status")["version"], self.version)
        self.assertEqual(self.graph("disable")["status"], "disabled")
        self.assertEqual(kb_graph.ensure(self.root)["status"], "disabled")
        self.assertEqual(self.calls, [])

    def test_wrong_revision_changed_tracked_or_new_code_blocks_query(self):
        self.enable()
        self.calls.clear()
        self.assertEqual(kb_graph.ensure(self.root, commit="1" * 40)["status"], "fallback")
        (self.root / "new.py").touch()
        self.assertEqual(kb_graph.ensure(self.root)["status"], "fallback")
        (self.root / "new.py").unlink()
        (self.root / "api.py").write_text("dirty")
        self.assertEqual(kb_graph.ensure(self.root)["status"], "fallback")
        self.git("add", "api.py")
        self.assertEqual(kb_graph.ensure(self.root)["status"], "fallback")
        self.assertNotIn("query", self.calls)
        self.assertNotIn("update", self.calls)

    def test_context_documents_allowed_but_workspace_code_blocks_reuse(self):
        self.enable()
        for name in ("workspace/REQ/context/test.md", "workspace/REQ/state.json", ".volvra/knowledge/index.json"):
            path = self.root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.touch()
        self.assertEqual(kb_graph.ensure(self.root)["action"], "reuse")
        (self.root / "workspace/REQ/test.py").touch()
        self.assertEqual(kb_graph.ensure(self.root)["status"], "fallback")

    def test_only_managed_test_data_is_ignored_and_cannot_seed_code_search(self):
        self.enable()
        for name in ("index.json", "cases/active.json", "deprecated/cases.json", "history/versions.json",
                     "suites/index.json", "modules/index.json", "scripts/index.json", "fixtures/index.json"):
            path = self.root / ".volvra/testing" / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("{}", encoding="utf-8")
        asset = ".volvra/testing/cases/active.json"
        self.git("add", "--", asset)
        self.query_reply = dict(status="ok", results=[dict(file_path=asset, name="PrivateCase")])
        result = kb_graph.ensure(self.root, seeds=[asset, "API"])
        self.assertEqual(result["action"], "reuse")
        self.assertEqual(result["related"], [])
        self.assertNotIn("impact", self.calls)
        (self.root / ".volvra/testing/index.json").unlink()
        for name in ("scripts/check.py", "cases/other.json", "index.json/nested.py"):
            with self.subTest(path=name):
                path = self.root / ".volvra/testing" / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.touch()
                self.assertEqual(kb_graph.ensure(self.root)["status"], "fallback")
                path.unlink()

    def test_invalid_input_is_not_forwarded_and_malformed_reply_falls_back(self):
        self.enable()
        seeds = ["--version", "../secret", "C:/outside", ".git/config", "workspace/state.json",
                 str(self.root / "api.py"), "api.py/../api.py"]
        result = kb_graph.ensure(self.root, seeds=seeds)
        self.assertEqual(result["related"], [])
        self.assertNotIn("query", self.calls)
        self.assertNotIn("impact", self.calls)
        self.query_reply = []
        result = kb_graph.ensure(self.root, seeds=["api.py", "API"])
        self.assertEqual((result["status"], result["related"]), ("fallback", []))

    def test_absent_tool_and_corrupt_approval_never_run_another_binary(self):
        self.enable()
        self.calls.clear()
        self.tool.unlink()
        result = kb_graph.ensure(self.root)
        self.assertEqual(result["status"], "fallback")
        self.assertNotIn(str(self.home), result["reason"])
        grant = next(self.home.rglob("approval.json"))
        grant.write_text("{}", encoding="utf-8")
        self.assertEqual(kb_graph.ensure(self.root)["status"], "fallback")
        self.assertEqual(self.calls, [])

    def test_stale_database_is_not_reused_even_if_manifest_matches(self):
        self.enable()
        self.db.write_text("a" * 40)
        self.assertEqual(kb_graph.ensure(self.root)["action"], "rebuild")
        self.assertEqual(self.db.read_text(), self.head)

    def test_failed_update_invalidates_index_and_does_not_leak_results(self):
        self.enable()
        self.head = self.commit("v2")

        def timeout(op):
            if op == "update":
                self.db.write_text(self.head)
                raise subprocess.TimeoutExpired(["update"], 1)

        self.fault = timeout
        result = kb_graph.ensure(self.root, seeds=["API"])
        self.assertEqual((result["status"], result["related"]), ("fallback", []))
        self.assertNotIn("query", self.calls)
        self.fault = None
        self.assertEqual(kb_graph.ensure(self.root)["action"], "rebuild")

    def test_changes_while_querying_discard_matches(self):
        self.enable()

        def dirty(op):
            if op == "query":
                (self.root / "api.py").write_text("dirty")

        self.fault = dirty
        result = kb_graph.ensure(self.root, seeds=["API"])
        self.assertEqual((result["status"], result["related"]), ("fallback", []))

    def test_concurrent_build_does_not_read_partial_index(self):
        nested = []

        def during_build(op):
            if op == "build":
                nested.append(kb_graph.ensure(self.root))

        self.fault = during_build
        self.assertEqual(self.enable()["status"], "ready")
        self.assertEqual(nested[0]["status"], "fallback")
        self.assertEqual(self.calls.count("build"), 1)


if __name__ == "__main__":
    unittest.main()
