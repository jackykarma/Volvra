"""真实运行边界反例，并从提测提交复核变异结果。"""
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import engineering_evidence as evidence
from test_flow import ENGINEERING_PLAN, RID, FlowCase

SCRIPT = str(Path(__file__).with_name("mutation_check.py").resolve())
TARGET = "def expired(days):\n    return days >= 30\n"
TEST = """import unittest
from pathlib import Path
from retention import expired

class Retention(unittest.TestCase):
    def test_boundary(self):
        self.assertFalse(Path('scratch').exists())
        Path('scratch').touch()
        self.assertTrue(expired(30))
"""
COMMAND = [sys.executable, SCRIPT, "retention.py", "--test", "test_retention.Retention.test_boundary"]


class MutationCheckTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)

    def check(self, *options, source=TARGET, test=TEST, code=0):
        target = self.root / "retention.py"
        target.write_text(source, encoding="utf-8")
        (self.root / "test_retention.py").write_text(test, encoding="utf-8")
        result = subprocess.run([*COMMAND, *options], cwd=self.root, capture_output=True,
                                env=dict(os.environ, PYTHONUTF8="1"), encoding="utf-8", timeout=20)
        self.assertEqual(result.returncode, code, (result.stdout, result.stderr))
        self.assertEqual(target.read_text(encoding="utf-8"), source)
        self.assertFalse((self.root / "scratch").exists())
        return result.stdout + result.stderr

    def test_real_boundary_and_surviving_mutant(self):
        output = self.check("--line", "2", "--operator", "boundary")
        self.assertIn("VOLVRA_MUTATION", output)
        self.assertIn("AssertionError", output)
        self.check("--operator", "equality", source=TARGET.replace(">=", "=="))
        output = self.check(test=TEST.replace("expired(30)", "expired(31)"), code=1)
        self.assertIn("survived", output)
        self.assertIn("retention.py:2", output)

    def test_invalid_baseline_skip_error_timeout_or_changed_suite_cannot_kill(self):
        for test in (TEST.replace("expired(30)", "expired(29)"),
                     TEST.replace("def test_boundary", "@unittest.skip('off')\n    def test_boundary"),
                     TEST.replace("class Retention", "import missing_setup_module\nclass Retention"),
                     TEST.replace("    def test_boundary", "    def setUp(self): self.assertTrue(expired(30))\n"
                                                            "    def test_boundary"),
                     TEST.replace("self.assertTrue(expired(30))", "if not expired(30): raise RuntimeError()"),
                     TEST + "\nif not expired(30): del Retention.test_boundary\n"):
            with self.subTest(test=test):
                self.assertNotIn("VOLVRA_MUTATION", self.check(test=test, code=2))
        late = TEST.replace("self.assertTrue(expired(30))", "if not expired(30): __import__('time').sleep(5)")
        self.assertIn("timeout", self.check("--timeout", "1", test=late, code=2))

    def test_changed_baseline_does_not_credit_a_flaky_failure(self):
        # 人为制造两次运行之间的外部状态变化，确认原样复测能发现漂移。
        marker = str(self.root / "attempts")
        flaky = TEST.replace("self.assertTrue(expired(30))",
                             f"self.assertFalse(Path({marker!r}).exists())\n        Path({marker!r}).touch()")
        self.assertIn("baseline", self.check(test=flaky, code=2))

    def test_only_test_body_subtest_assertions_can_kill(self):
        assertion = "with self.subTest('day 30'):\n            self.assertTrue(expired(30))"
        body = TEST.replace("self.assertTrue(expired(30))", assertion)
        self.assertIn("killed", self.check(test=body))
        for phase in ("setUp", "tearDown"):
            with self.subTest(phase=phase):
                fixture = TEST.replace("self.assertTrue(expired(30))", "self.assertTrue(True)")
                fixture += f"\n    def {phase}(self):\n        {assertion}\n"
                self.assertNotIn("VOLVRA_MUTATION", self.check(test=fixture, code=2))

    def test_selection_must_be_nonempty_and_within_budget(self):
        source = TARGET + "# a >= b\nnote = 'x == y'\nflag = 3 == 3\n"
        self.check("--line", "2", source=source)
        for args in (("--line", "3"), ("--line", "4"), ("--line", "2", "--line", "99"),
                     ("--line", "2", "--operator", "equality"), ("--limit", "1"), ("--timeout", "0")):
            with self.subTest(args=args):
                self.check(*args, source=source, code=2)

    def test_empty_malformed_and_partial_tool_summaries(self):
        path = self.root / "execution.log"
        ok = 'VOLVRA_MUTATION {"total":2,"killed":2}'
        for value in ("", "0 tests", "VOLVRA_MUTATION broken", ok + "\n" + ok, ok.replace("2", "0"),
                      ok.replace("2", "true"), ok.replace("2", "3", 1),
                      'VOLVRA_MUTATION {"total":2,"killed":1,"killed":2}', ok + "\n  " + ok):
            with self.subTest(value=value):
                path.write_text("{}\n" + value, encoding="utf-8")
                self.assertTrue(evidence._empty_suite(path, "mutation"))
        path.write_text("{}\n" + ok, encoding="utf-8")
        self.assertFalse(evidence._empty_suite(path, "mutation"))


class MutationGateTest(FlowCase):
    def test_plan_opt_in_requires_archive_from_same_commit(self):
        self.init_project()
        self.start()
        commands = dict(ENGINEERING_PLAN["commands"], mutation=COMMAND)
        ok, errors, _ = self.advance("tech-design", tech_grade="light",
                                     engineering_plan=dict(ENGINEERING_PLAN, commands=commands))
        self.assertTrue(ok, errors)
        for stage in ("test-planning", "test-case-review"):
            self.assertTrue(self.advance(stage)[0])
        (self.root / "test_retention.py").write_text(TEST, encoding="utf-8")
        self.run_command("git", "add", "--", "test_retention.py")
        head = self.commit_implementation()
        for stage in ("implementation", "engineering-review"):
            self.assertTrue(self.advance(stage, commit=head)[0])
        for kind, command in ENGINEERING_PLAN["commands"].items():
            self.flow.engineering_check(RID, kind, "PC", command)
        ok, errors, _ = self.advance("build-check", commit=head)
        self.assertFalse(ok)
        self.assertIn("mutation", str(errors))
        entry = self.flow.engineering_check(RID, "mutation", "PC", COMMAND)
        self.assertEqual(entry["status"], "passed", (self.req / entry["log"]).read_bytes())
        self.assertTrue(self.advance("build-check", commit=head)[0])
