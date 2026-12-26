"""用真实的临时 Git 项目检验工程检查的执行与归档。"""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import engineering_evidence as evidence


CHECKS = ("build", "static", "unit", "regression")
COMMAND = [sys.executable, "-c", "print('done')"]


class EngineeringEvidenceTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        project = tempfile.TemporaryDirectory()
        cls.addClassCleanup(project.cleanup)
        cls.root = Path(project.name)

        def git(*args):
            return subprocess.check_output(["git", *args], cwd=cls.root).decode().strip()

        git("init", "--quiet")
        source = cls.root / "source.txt"
        source.write_bytes(b"tracked")
        git("add", "source.txt")
        git("-c", "user.name=FlowTest", "-c", "user.email=test@example.invalid", "-c", "commit.gpgsign=false",
            "commit", "--quiet", "-m", "test: 建立工程检查基线\n\n修改点：\n- 写入临时项目样本")
        cls.head = git("rev-parse", "HEAD")
        source.write_bytes(b"edited")
        (cls.root / "local.txt").touch()

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.req = Path(directory.name)
        self.plan = {"round": 1, "checks": list(CHECKS), "commands": dict.fromkeys(CHECKS, COMMAND)}
        self.state = {"revision": 0, "build_commit": self.head, "engineering": self.plan}

    def run_check(self, kind):
        return evidence.run(self.root, self.req, self.state, kind, "本机 Python", self.plan["commands"][kind])

    def validate(self):
        return evidence.validate(self.req, self.state, self.head)

    def test_only_explicit_planned_argv_runs(self):
        for commands in ({}, {"unit": COMMAND}, {**self.plan["commands"], "misc": COMMAND}):
            with self.subTest(commands=commands), self.assertRaises(ValueError):
                evidence.validate_commands(commands)
        for invalid in ([], "echo test", ["  "], [1], ["test", None], ["test", "\0"]):
            commands = {**self.plan["commands"], "unit": invalid}
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                evidence.validate_commands(commands)
        with patch("subprocess.run") as invoke:
            for args in (("static", "pc", []), ("static", "pc", ["fake"]), ("unit", " ", COMMAND),
                         ("other", "pc", COMMAND), ("../build", "pc", COMMAND)):
                with self.subTest(args=args), self.assertRaises(ValueError):
                    evidence.run(self.root, self.req, self.state, *args)
            for checks in (["unit"], [*CHECKS, "unit"], [*CHECKS, "architecture"]):
                self.plan["checks"] = checks
                with self.subTest(checks=checks), self.assertRaises(ValueError):
                    self.run_check("unit")
            invoke.assert_not_called()

    def test_clean_head_isolated_from_worktree_and_argv_preserved(self):
        script = ("from pathlib import Path\nimport sys\n"
                  "print('copy', Path('.git/HEAD').read_text().strip(), flush=True)\n"
                  "assert not Path('local.txt').exists()\n"
                  "source = Path('source.txt')\n"
                  "assert source.read_bytes() == b'tracked'\n"
                  "source.write_bytes(b'temp')\n"
                  "print('diagnostic', sys.argv[1], file=sys.stderr)\n")
        command = [sys.executable, "-c", script, "space & value"]
        self.plan["commands"]["build"] = command
        entry = self.run_check("build")
        self.assertEqual((entry["command"], entry["environment"]), (command, "本机 Python"))
        self.assertEqual((entry["commit"], entry["revision"], entry["round"]), (self.head, 0, 1))
        self.assertEqual((entry["status"], entry["exit_code"]), ("passed", 0))
        log = (self.req / entry["log"]).read_bytes()
        self.assertIn(f"copy {self.head}".encode(), log)
        self.assertIn(b"diagnostic space & value", log)
        self.assertNotIn(b"failed", log)
        self.assertEqual((self.root / "source.txt").read_bytes(), b"edited")

    def test_same_commit_round_revision_and_all_checks_required_at_every_gate(self):
        for kind in ("complexity", "duplication", "architecture"):
            self.plan["checks"].append(kind)
            self.plan["commands"][kind] = COMMAND
        entries = {kind: self.run_check(kind) for kind in self.plan["checks"][:-1]}
        with self.assertRaisesRegex(ValueError, "architecture"):
            self.validate()
        entries["architecture"] = self.run_check("architecture")
        with patch("subprocess.run") as invoke:
            self.assertEqual(self.validate(), entries)
            invoke.assert_not_called()
        with patch.dict(self.state, revision=2), self.assertRaises(ValueError):
            self.validate()
        with patch.dict(self.plan, round=2), self.assertRaises(ValueError):
            self.validate()
        with patch.dict(self.plan["commands"], unit=["another"]), self.assertRaisesRegex(ValueError, "unit"):
            self.validate()
        other = "f" * 40
        with self.assertRaises(ValueError):
            evidence.validate(self.req, self.state, other)
        with patch.dict(self.state, build_commit=other):
            with self.assertRaises(ValueError):
                evidence.validate(self.req, self.state, other)
            with self.assertRaises(ValueError):
                self.run_check("unit")
        log = self.req / entries["unit"]["log"]
        original = log.read_bytes()
        log.write_bytes(b"edited")
        with self.assertRaisesRegex(ValueError, "unit"):
            self.validate()
        log.write_bytes(original)
        result = self.req / next(iter(self.plan["runs"]))
        result.write_text("{}", encoding="utf-8")
        with self.assertRaises(ValueError):
            self.validate()

    @patch.dict(os.environ, TEST_FINDINGS="0")
    def test_failed_latest_blocks_previous_pass_and_history_survives_retry(self):
        script = "import os,sys\nprint('findings')\nsys.exit(int(os.environ['TEST_FINDINGS']))"
        self.plan["commands"]["static"] = [sys.executable, "-c", script]
        for kind in CHECKS:
            self.run_check(kind)
        previous = json.loads(json.dumps(self.state))
        with patch.dict(os.environ, TEST_FINDINGS="2"):
            failed = self.run_check("static")
        self.assertEqual((failed["status"], failed["exit_code"]), ("failed", 2))
        with self.assertRaisesRegex(ValueError, "static"):
            self.validate()
        with self.assertRaises(ValueError):
            evidence.validate(self.req, previous, self.head)
        latest = self.run_check("static")
        self.assertEqual(self.validate()["static"], latest)
        self.assertIn(b"findings", (self.req / failed["log"]).read_bytes())
        self.assertEqual(len(self.plan["runs"]), 6)

    def test_release_audits_prior_rounds_without_using_their_outcomes(self):
        old = self.run_check("unit")
        self.plan["round"] += 1
        for kind in CHECKS:
            self.run_check(kind)
        self.state["stage"] = "release-gate"
        self.validate()
        (self.req / old["log"]).write_bytes(b"edited")
        with self.assertRaisesRegex(ValueError, "unit"):
            self.validate()

    def test_missing_history_cannot_be_replaced_by_new_execution(self):
        earlier = self.run_check("build")
        missing = (self.req / earlier["log"]).parent.resolve()
        self.assertTrue(missing.is_relative_to(self.req.resolve()))
        missing.rename(self.req / "backup")
        latest = self.run_check("build")
        self.assertNotEqual(earlier["log"], latest["log"])
        self.assertEqual(len(self.plan["runs"]), 2)
        with self.assertRaisesRegex(ValueError, "build"):
            self.validate()

    def test_timeout_records_failed_execution_without_retry(self):
        execute = subprocess.run
        attempts = []

        def timeout(command, **options):
            if command == COMMAND:
                attempts.append(command)
                raise subprocess.TimeoutExpired(command, options["timeout"])
            return execute(command, **options)

        with patch("subprocess.run", side_effect=timeout):
            failed = self.run_check("unit")
        self.assertEqual(attempts, [COMMAND])
        self.assertEqual((failed["status"], failed["exit_code"]), ("failed", None))
        self.assertIn(b"timed out", (self.req / failed["log"]).read_bytes())

    def test_process_launch_failure_retains_evidence(self):
        self.plan["commands"]["build"] = ["missing-volvra-test-command"]
        failed = self.run_check("build")
        self.assertEqual((failed["status"], failed["exit_code"]), ("failed", None))
        self.assertTrue((self.req / failed["log"]).read_bytes())
        self.assertEqual(len(self.plan["runs"]), 1)
        with self.assertRaisesRegex(ValueError, "build"):
            self.validate()
