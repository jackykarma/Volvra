"""用临时项目核对资源版本和真实脚本执行。"""
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import case_resources as resources
import qa_evidence
from test_fixtures import isolate_host


class ResourceTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve() / "project"
        self.root.mkdir()

    def test_only_canonical_project_paths_are_accepted(self):
        resources.validate({})
        resources.validate({"scripts": ["检查/中文 文件.py"], "fixtures": []})
        for kind in ("scripts", "fixtures"):
            for bad in (None, "a", {}, [42], [""], ["a", "a"], ["a/../b"], ["a/./b"],
                        ["a//b"], ["."], ["/a"], ["C:/a"], [r"a\b"], ["a:b"], ["NUL.txt"],
                        ["a*"], ["a\x00b"], ["a."], ["a/ "], [".git/config"]):
                with self.subTest(kind=kind, bad=bad), self.assertRaises(ValueError):
                    resources.validate({kind: bad})

    def test_scan_versions_without_running_or_copying_contents(self):
        script = self.root / "检查 文件.py"
        script.write_text("raise RuntimeError('never execute')", encoding="utf-8")
        sample = self.root / "sample.bin"
        sample.write_bytes(b"private sample")
        item = {"scripts": [script.name], "fixtures": [sample.name]}
        expected = {kind: {path.name: {"sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
                                      "status": "valid"}}
                    for kind, path in (("scripts", script), ("fixtures", sample))}
        self.assertEqual(resources.scan(self.root, item), expected)
        sample.write_bytes(b"changed sample")
        self.assertNotEqual(resources.scan(self.root, item)["fixtures"], expected["fixtures"])
        sample.rename(self.root / "moved.bin")
        self.assertEqual(resources.scan(self.root, item)["fixtures"][sample.name],
                         {"sha256": None, "status": "missing"})

    def test_script_syntax_empty_file_directory_and_corrupt_media_are_invalid(self):
        (self.root / "broken.py").write_bytes(b"if :")
        (self.root / "empty").touch()
        (self.root / "folder").mkdir()
        (self.root / "image.png").write_bytes(b"broken")
        item = {"scripts": ["broken.py", "folder"], "fixtures": ["empty", "image.png"]}
        scanned = resources.scan(self.root, item)
        self.assertEqual({k: {p: v["status"] for p, v in entries.items()} for k, entries in scanned.items()},
                         {k: dict.fromkeys(paths, "invalid") for k, paths in item.items()})

    def test_external_links_are_not_read(self):
        target = self.root.parent / "private"
        target.write_bytes(b"sensitive")
        (self.root / "linked").hardlink_to(target)
        self.assertEqual(resources.scan(self.root, {"fixtures": ["linked"]})["fixtures"],
                         {"linked": {"sha256": None, "status": "invalid"}})
        try:
            (self.root / "outside").symlink_to(self.root.parent, target_is_directory=True)
        except OSError:
            self.skipTest("系统不支持创建符号链接")
        self.assertEqual(resources.scan(self.root, {"scripts": ["outside/private"]})["scripts"],
                         {"outside/private": {"sha256": None, "status": "invalid"}})


class ScriptTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        root = Path(folder.name).resolve()
        self.req = root / "workspace/REQ-1"
        isolate_host(self, self.req)
        plan = self.req / qa_evidence.PLAN
        plan.parent.mkdir(parents=True)
        plan.write_text("### TC-1 回读\n- 追溯：1.1.1\n- 取证：data\n", encoding="utf-8")
        self.script = root / "test.py"
        self.script.write_text("raise SystemExit(7)", encoding="utf-8")
        self.cmd = [sys.executable, str(self.script), "private-argument"]
        self.state = {"stage": "verification", "status": "running", "requirement_id": "REQ-1",
                      "revision": 1, "build_commit": "a" * 40, "delivery_version": 6,
                      "case_assets": {"TC-1": {"scripts": ["test.py", "unused.py"]}},
                      "evidence": {"runs": {}, "plan": {"sha256": qa_evidence.digest(plan),
                                   "cases": qa_evidence.read_cases(plan)}}}

    def collect(self, **kwargs):
        return qa_evidence.collect(self.req, self.state, "TC-1", build=self.state["build_commit"],
                                   environment="temporary", summary="assertions", **kwargs)

    def runs(self):
        return resources.observations(self.req, self.state).get("TC-1", {})

    def test_archived_exit_codes_survive_script_changes_and_do_not_follow_case_verdicts(self):
        old = qa_evidence.digest(self.script)
        first = self.collect(command=self.cmd)
        self.assertEqual(first["exit_code"], 7)
        self.assertEqual(first.get("script_run"), {"script": "test.py", "sha256": old})
        self.assertNotIn("private-argument", json.dumps(first))
        self.script.write_text("import os, pathlib\n"
                               "out = pathlib.Path(os.environ['VOLVRA_EVIDENCE_DIR'])/'readback.json'\n"
                               "out.write_text('{\"expected\":1,\"actual\":0}')", encoding="utf-8")
        current = qa_evidence.digest(self.script)
        second = self.collect(command=self.cmd)
        self.assertEqual((second["exit_code"], second["status"]), (0, "failed"))
        self.script.unlink()
        runs = self.runs()
        self.assertEqual(list(runs.values()), [{"script": "test.py", "sha256": old, "success": False},
                                               {"script": "test.py", "sha256": current, "success": True}])
        self.assertEqual(self.runs(), runs)
        self.assertEqual(len({**runs, **self.runs()}), 2)
        self.state["evidence"]["replan_after"] = 1
        self.assertEqual(list(self.runs().values()), [list(runs.values())[1]])
        self.state["build_commit"] = "b" * 40
        self.assertEqual(self.runs(), {})

    def test_command_timeout_is_counted_once_as_unknown(self):
        with patch("subprocess.run", side_effect=subprocess.TimeoutExpired(self.cmd, timeout=300)):
            result = self.collect(command=self.cmd)
        self.assertEqual(result["status"], "unverified")
        self.assertEqual(list(self.runs().values()), [{"script": "test.py", "sha256": qa_evidence.digest(self.script),
                                                       "success": None}])

    def test_ui_failure_before_the_readback_command_is_not_a_script_exit(self):
        device = SimpleNamespace(serial="test", kind=None, adb=[], guard=None)
        ui = SimpleNamespace(device=device, prepare=lambda readback: None, perform=lambda timeout: 1,
                             report={"backend": "test", "reasons": []}, summary=lambda: "test")
        with patch("evidence_capture._screenshot"):
            result = self.collect(command=self.cmd, android="test", ui=ui)
        self.assertEqual(result["exit_code"], 1)
        self.assertNotIn("script_run", result)
        self.assertEqual(self.runs(), {})

    def test_imported_pass_unrelated_commands_and_unstarted_scripts_do_not_count(self):
        log = self.req / "fake.log"
        log.write_text("started test.py", encoding="utf-8")
        readback = self.req / "data.json"
        readback.write_text('{"expected":true,"actual":true}', encoding="utf-8")
        imported = self.collect(status="passed", log=log, readback=readback)
        self.assertEqual(imported["status"], "passed")
        self.collect(command=[sys.executable, "-c", "print('test.py')", str(self.script)])
        self.collect(command=[str(self.script.parent / "python.exe"), str(self.script)])
        self.script.write_text("from pathlib import Path\nPath(__file__).write_text('pass')", encoding="utf-8")
        self.collect(command=self.cmd)
        self.assertEqual(self.runs(), {})

    def test_old_results_or_modified_logs_cannot_prove_a_script_run(self):
        self.collect(command=self.cmd)
        self.assertEqual(len(self.runs()), 1)
        runs = self.state["evidence"]["runs"]
        rel = next(iter(runs))
        path = self.req / qa_evidence.ROOT / rel
        result = json.loads(path.read_text(encoding="utf-8"))
        result.pop("script_run")
        path.write_text(json.dumps(result), encoding="utf-8")
        runs[rel] = qa_evidence.digest(path)
        self.assertEqual(self.runs(), {})
        self.collect(command=self.cmd)
        self.assertEqual(len(self.runs()), 1)
        changed = self.req / qa_evidence.ROOT / list(runs)[1]
        changed.with_name("execution.log").write_text("changed", encoding="utf-8")
        self.assertEqual(self.runs(), {})

    def test_incomplete_or_changed_entry_does_not_discard_other_verified_runs(self):
        self.collect(command=self.cmd)
        known = self.runs()
        self.collect(command=self.cmd)
        runs = self.state["evidence"]["runs"]
        path = self.req / qa_evidence.ROOT / list(runs)[1]
        log = path.with_name("execution.log")
        original = log.read_bytes()
        log.write_bytes(b"changed")
        self.assertEqual(self.runs(), known)
        log.write_bytes(original)
        data = json.loads(path.read_text(encoding="utf-8"))
        data["script_run"].pop("sha256")
        path.write_text(json.dumps(data), encoding="utf-8")
        runs[list(runs)[1]] = qa_evidence.digest(path)
        self.assertEqual(self.runs(), known)

    def test_rates_exclude_unknown_exits_and_group_versions(self):
        data = {str(i): {"script": "s.py", "sha256": sha * 64, "success": success}
                for i, (sha, success) in enumerate([("a", True), ("a", False), ("b", None)])}
        known = {"runs": 2, "successes": 1, "unknown": 0, "success_rate": 0.5}
        unknown = {"runs": 1, "successes": 0, "unknown": 1, "success_rate": None}
        self.assertEqual(resources.summarize(data), {"s.py": {**known, "runs": 3, "unknown": 1,
                         "versions": {"a" * 64: known, "b" * 64: unknown}}})
