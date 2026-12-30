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
from test_fixtures import isolate_host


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
        isolate_host(self, self.req)
        self.plan = {"round": 1, "checks": list(CHECKS), "commands": dict.fromkeys(CHECKS, COMMAND)}
        self.state = {"revision": 0, "build_commit": self.head, "engineering": self.plan}

    def run_check(self, kind):
        return evidence.run(self.root, self.req, self.state, kind, "本机 Python", self.plan["commands"][kind])

    def validate(self):
        return evidence.validate(self.req, self.state, self.head)

    def test_no_genuine_pass_in_test_summaries(self):
        for output in [
                "Ran 0 tests in 0.001s\nOK", "Ran 2 tests in 0.1s\nOK (skipped=1, expected failures=1)",
                "Ran 1 test in 0.1s\nOK (expected failures=1)", "Ran 1 test in 0.1s\nOK (skipped=1)",
                "=== no tests ran in 0.1s ===", "No tests found, exiting with code 0",
                "collected 0 items", "0 tests collected", "=== 1 skipped, 1 xfailed in 0.2s ===",
                "\x1b[33m2 xfailed\x1b[0m in 0.3s", "0 passed, 2 skipped", "test result: ok. 0 passed; 2 ignored",
                "Tests run: 2, Failures: 0, Errors: 0, Skipped: 2", "2 tests completed, 2 skipped",
                "Tests: 2 skipped, 2 total", "0 tests passed", "1 test ... skipped",
                "No tests passed", "0 tests found", "Ran 0 tests", "2 expectedFailures",
                "--- SKIP: TestOffline (0.00s)\nPASS", "# tests 1\n# pass 0\n# skipped 1",
        ]:
            with self.subTest(output=output):
                self.assertTrue(evidence.no_tests_passed(output.splitlines()))
        for output in [
                "Ran 3 tests in 0.1s\nOK (skipped=1, expected failures=1)",
                "Ran 0 tests in 0.1s\nOK\nRan 1 test in 0.1s\nOK", "Tests: 1 skipped, 2 passed, 3 total",
                "Tests run: 2, Failures: 0, Errors: 0, Skipped: 1", "2 tests completed, 1 skipped",
                "1 passed, 1 xfailed in 0.1s", "10 passed, 0 skipped", "done",
                "test_no_tests_found ... ok", "test_no_run ... skipped\nRan 2 tests in 0.01s\nOK (skipped=1)",
                "test result: ok. 1 passed; 0 failed; 1 ignored\ntest result: ok. 0 passed; 0 failed",
                "--- SKIP: TestOffline (0.00s)\n--- PASS: TestSave (0.00s)\nPASS",
        ]:
            with self.subTest(output=output):
                self.assertFalse(evidence.no_tests_passed(output.splitlines()))

    def test_zero_exit_cannot_override_unexecuted_suite(self):
        script = ("import unittest\n"
                  "class Case(unittest.TestCase):\n"
                  "    @unittest.skip('offline')\n"
                  "    def test_reopen(self): self.fail()\n"
                  "    @unittest.expectedFailure\n"
                  "    def test_boundary(self): self.assertEqual(29,30)\n"
                  "unittest.main(verbosity=2)\n")
        self.plan["commands"]["unit"] = [sys.executable, "-c", script]
        self.plan["commands"]["regression"] = [sys.executable, "-c", script, "Case.test_reopen"]
        for kind in CHECKS:
            entry = self.run_check(kind)
            if kind in ("unit", "regression"):
                self.assertEqual(entry["exit_code"], 0)
                self.assertEqual(entry["status"], "failed")
                self.assertIn("用例", entry["error"])
        with self.assertRaisesRegex(ValueError, "unit"):
            self.validate()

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

    @patch("evidence_files.restricted_windows", return_value=True)
    def test_restricted_checkout_preserves_commit_worktree_and_status(self, _restricted):
        req = self.root / "workspace" / "REQ-001"
        req.mkdir(parents=True, exist_ok=True)

        def status():
            return subprocess.check_output(["git", "status", "--porcelain", "--untracked-files=all"], cwd=self.root)

        before = status()
        command = [sys.executable, "-c",
                   "from pathlib import Path\n"
                   "assert Path('.git/HEAD').read_text().strip() == " + repr(self.head) + "\n"
                   "assert not Path('.git/objects/info/alternates').exists()\n"
                   "assert Path('source.txt').read_bytes() == b'tracked'\n"
                   "assert not Path('local.txt').exists()\n"
                   "Path('source.txt').write_bytes(b'copy')"]
        with tempfile.TemporaryFile() as log:
            code = evidence._execute(self.root, req, self.head, os.environ.copy(), command, log,
                                     lambda: self.assertEqual(status(), before))
            self.assertEqual(code, 0)
            with self.assertRaisesRegex(ValueError, "提交发生变化"):
                evidence._execute(self.root, req, "0" * 40, os.environ.copy(), command, log)
        self.assertEqual(list(req.iterdir()), [])
        self.assertEqual((self.root / "source.txt").read_bytes(), b"edited")
        self.assertEqual(status(), before)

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
