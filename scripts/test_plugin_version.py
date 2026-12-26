"""
/*********************************************************************************
 ** Copyright (C), 2019-2029, limao
 ** All rights reserved.
 **
 ** File: - test_plugin_version.py
 ** Description: plugin_version.py 的测试，覆盖版本号解析、一致性校验、升版同步和 CHANGELOG 搬移。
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
import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import plugin_version as pv  # noqa: E402

CHANGELOG = """# 更新日志

## [Unreleased]

### 新增

- 新技能 A

## [0.1.0] - 2026-12-25

- 初版
"""


class RepoCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.write("VERSION", "0.1.0\n")
        self.write("CHANGELOG.md", CHANGELOG)
        for rel in pv.MANIFESTS:
            self.write_manifest(rel, {"name": "volvra", "version": "0.1.0", "description": "中文描述"})

    def tearDown(self):
        self._tmp.cleanup()

    def write(self, rel, text):
        path = self.root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")

    def write_manifest(self, rel, data):
        self.write(rel, json.dumps(data, ensure_ascii=False))

    def read(self, rel):
        return (self.root / rel).read_text(encoding="utf-8")

    def manifest(self, rel):
        return json.loads(self.read(rel))


class ParseTest(unittest.TestCase):
    def test_bumps_each_part_and_resets_lower(self):
        self.assertEqual(pv.bumped("1.2.3", "major"), "2.0.0")
        self.assertEqual(pv.bumped("1.2.3", "minor"), "1.3.0")
        self.assertEqual(pv.bumped("1.2.3", "patch"), "1.2.4")

    def test_rejects_invalid_versions(self):
        for bad in ("1.2", "v1.2.3", "01.2.3", "1.2.3-beta", ""):
            with self.subTest(bad=bad), self.assertRaises(pv.VersionError):
                pv.parse(bad)


class CheckTest(RepoCase):
    def test_supported_manifests(self):
        self.assertCountEqual(pv.MANIFESTS, (".cursor-plugin/plugin.json", ".codex-plugin/plugin.json"))

    def test_consistent_repo_passes(self):
        self.assertEqual(pv.check(self.root), [])

    def test_reports_manifest_version_mismatch(self):
        self.write_manifest(pv.MANIFESTS[1], {"name": "volvra", "version": "0.0.9"})
        problems = pv.check(self.root)
        self.assertEqual(len(problems), 1)
        self.assertIn(pv.MANIFESTS[1], problems[0])

    def test_reports_missing_manifest(self):
        (self.root / pv.MANIFESTS[0]).unlink()
        self.assertTrue(any("缺少插件清单" in p for p in pv.check(self.root)))

    def test_reports_name_mismatch(self):
        self.write_manifest(".codex-plugin/plugin.json", {"name": "other", "version": "0.1.0"})
        self.assertTrue(any("name 不一致" in p for p in pv.check(self.root)))

    def test_reports_missing_changelog_entry(self):
        self.write("CHANGELOG.md", CHANGELOG.replace("## [0.1.0] - 2026-12-25", "## [0.0.1] - 2026-12-01"))
        self.assertTrue(any("0.1.0" in p for p in pv.check(self.root)))

    def test_reports_invalid_version_file(self):
        self.write("VERSION", "v0.1\n")
        self.assertEqual(len(pv.check(self.root)), 1)


class BumpTest(RepoCase):
    def test_bump_syncs_version_manifests_and_changelog(self):
        new_version = pv.bump(self.root, "minor", today=date(2027, 1, 2))

        self.assertEqual(new_version, "0.2.0")
        self.assertEqual(self.read("VERSION"), "0.2.0\n")
        for rel in pv.MANIFESTS:
            data = self.manifest(rel)
            self.assertEqual(data["version"], "0.2.0")
            self.assertEqual(data["description"], "中文描述")
        changelog = self.read("CHANGELOG.md")
        unreleased = changelog.index("## [Unreleased]")
        released = changelog.index("## [0.2.0] - 2027-01-02")
        entry = changelog.index("- 新技能 A")
        previous = changelog.index("## [0.1.0]")
        self.assertTrue(unreleased < released < entry < previous)
        self.assertEqual(pv.unreleased_body(changelog)[2].strip(), "")
        self.assertEqual(pv.check(self.root), [])

    def test_bump_refuses_empty_unreleased(self):
        self.write("CHANGELOG.md", "# 更新日志\n\n## [Unreleased]\n\n## [0.1.0] - 2026-12-25\n\n- 初版\n")
        with self.assertRaises(pv.VersionError):
            pv.bump(self.root, "patch")
        self.assertEqual(self.read("VERSION"), "0.1.0\n")

    def test_bump_refuses_inconsistent_repo(self):
        self.write_manifest(pv.MANIFESTS[0], {"name": "volvra", "version": "9.9.9"})
        with self.assertRaises(pv.VersionError):
            pv.bump(self.root, "patch")
        self.assertEqual(self.read("VERSION"), "0.1.0\n")


class MainTest(RepoCase):
    def test_check_exit_codes(self):
        self.assertEqual(pv.main(["--root", str(self.root), "check"]), 0)
        self.write("VERSION", "0.3.0\n")
        self.assertEqual(pv.main(["--root", str(self.root), "check"]), 1)


if __name__ == "__main__":
    unittest.main()
