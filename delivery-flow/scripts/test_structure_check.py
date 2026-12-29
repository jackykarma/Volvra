"""在临时源码目录验证三类检查与工程度量取证。"""
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import engineering_metrics


SCRIPT = Path(__file__).resolve().with_name("structure_check.py")


class FlowArchitectureTest(unittest.TestCase):
    def test_flow_imports_are_acyclic(self):
        result = subprocess.run(
            [sys.executable, "-X", "utf8", str(SCRIPT), "architecture", "--root", ".",
             "--limit", "cyclic_modules=0"],
            cwd=SCRIPT.parent, capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(result.returncode, 0, result.stderr)


class StructureTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        (self.root / "src").mkdir()

    def write(self, name, source):
        path = self.root / "src" / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(source, encoding="utf-8")

    def check(self, kind, *args, code=0):
        result = subprocess.run([sys.executable, "-X", "utf8", str(SCRIPT), kind, "--root", "src", *args],
                                cwd=self.root, capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(result.returncode, code, result.stderr)
        if code == 2:
            self.assertEqual(result.stdout, "")
            return result.stderr
        prefix = "VOLVRA_METRICS "
        self.assertTrue(result.stdout.startswith(prefix))
        self.assertEqual(len(result.stdout.splitlines()), 1)
        metrics = json.loads(result.stdout[len(prefix):])
        log = self.root / "execution.log"
        log.write_text(result.stderr + result.stdout, encoding="utf-8")
        eng = {"measure_from": dict.fromkeys(metrics, kind), "trend": [{"values": metrics}]}
        engineering_metrics.verify_sources(self.root, eng, {kind: {"log": log.name}})
        return metrics, result.stderr

    def test_branches_exclude_nested_functions_and_flag_only_over_limit(self):
        self.write("rules.py", """raise AssertionError("源码不能被执行")
async def read(flag):
    def convert(value):
        return value if flag else None
    if flag:
        for v in [1]:
            yield convert(v)
""")
        self.write("test_rules.py", "invalid syntax")
        args = ("--exclude", "test_*.py", "--limit")
        self.assertEqual(self.check("complexity", *args, "max_branches=2")[0], {"max_branches": 2})
        values, detail = self.check("complexity", *args, "max_branches=1", code=1)
        self.assertEqual(values, {"max_branches": 2})
        self.assertIn("rules.py:2", detail)

    def test_duplicate_bodies_ignore_docstrings_but_distinguish_constants(self):
        source = "def first(x):\n    'doc'\n    x += 1\n    x *= 2\n    return x\n"
        self.write("first.py", source)
        self.write("same.py", source.replace("first", "second").replace("doc", "other"))
        self.write("other.py", source.replace("*= 2", "*= 3"))
        values, detail = self.check("duplication", "--limit", "duplicate_bodies=0", code=1)
        self.assertEqual(values, {"duplicate_bodies": 1})
        self.assertIn("first.py:1", detail)
        self.assertIn("same.py:1", detail)
        self.assertEqual(self.check("duplication", "--min-statements", "4")[0], {"duplicate_bodies": 0})

    def test_cycles_exclude_dependants_and_cover_relative_and_aliased_imports(self):
        self.write("app/__init__.py", "from . import model")
        self.write("app/model.py", "from . import ui as view\nimport app.ui\nimport app.ui_misc")
        self.write("app/ui.py", "from app.model import load")
        self.write("outside.py", "import app.model")
        self.write("self_loop.py", "import self_loop")
        args = ("--forbid", "app.model:app.ui", "--limit", "cyclic_modules=0")
        values, detail = self.check("architecture", *args, code=1)
        self.assertEqual(values, {"cyclic_modules": 3, "forbidden_imports": 1})
        self.assertIn("app.model", detail)
        self.assertIn("app.ui", detail)
        self.write("app/model.py", "import app.ui_misc")
        self.write("self_loop.py", "")
        self.assertEqual(self.check("architecture", *args)[0], {"cyclic_modules": 0, "forbidden_imports": 0})

    def test_cycle_with_self_import_reports_each_group_once(self):
        self.write("a.py", "def run():\n    import b")
        self.write("b.py", "import a, b")
        self.write("vendor/obsolete.py", "invalid syntax")
        values, detail = self.check("architecture", "--exclude", "vendor")
        self.assertEqual(values["cyclic_modules"], 2)
        self.assertEqual(detail.strip(), "cycle: a, b")

    def test_forbidden_direction_can_block_external_import(self):
        self.write("domain/cart.py", "from infra.db import query")
        args = ("--forbid", "domain:infra", "--limit", "forbidden_imports=0")
        self.assertEqual(self.check("architecture", *args, code=1)[0]["forbidden_imports"], 1)
        self.write("domain/cart.py", "from infrastructure import service")
        self.assertEqual(self.check("architecture", *args)[0]["forbidden_imports"], 0)

    def test_empty_scopes_parse_errors_and_bad_rules_never_emit_metrics(self):
        self.check("architecture", code=2)
        self.write("broken.py", "def incomplete(")
        self.assertIn("broken.py", self.check("complexity", code=2))
        self.write("broken.py", "pass")
        for args in (("architecture", "--forbid", "typo:target"),
                     ("architecture", "--forbid", "broken:"),
                     ("architecture", "--limit", "max_branches=1"),
                     ("architecture", "--root", ".."),
                     ("architecture", "--limit", "cyclic_modules=1", "--limit", "cyclic_modules=0"),
                     ("complexity",),
                     ("complexity", "--limit", "max_branches=-1"),
                     ("duplication", "--min-statements", "0"),
                     ("complexity", "--exclude", "*.py")):
            with self.subTest(args=args):
                self.check(*args, code=2)
