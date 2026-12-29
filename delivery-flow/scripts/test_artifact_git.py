"""在独立临时仓库验证交付物审计，不使用当前项目的索引。"""
import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import artifact_git


class ArtifactGitTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()
        self.req = self.root / "workspace" / "需求 001"
        self.req.mkdir(parents=True)
        # 即使从 Git 钩子运行测试，也不沿用外部仓库、暂存区和全局忽略规则。
        env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull, GIT_CEILING_DIRECTORIES=str(self.root.parent))
        isolated = patch.dict(os.environ, env, clear=True)
        isolated.start()
        self.addCleanup(isolated.stop)

    def git(self, *args):
        subprocess.run(["git", *args], cwd=self.root, capture_output=True, check=True)

    def init(self, *args):
        self.git("init", "--quiet", *args)
        self.git("config", "core.autocrlf", "false")
        self.git("config", "core.safecrlf", "false")
        (self.root / ".gitignore").write_bytes(b"build/\n*.webm\n")
        (self.root / ".gitattributes").write_bytes(b"* -text\n*.log text eol=lf\n")

    def write(self, name, data):
        path = self.req / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)

    def test_no_repo_or_missing_git_is_not_a_clean_index(self):
        for missing in (False, True):
            with self.subTest(missing=missing), patch("artifact_git.subprocess.run",
                                                    wraps=subprocess.run,
                                                    side_effect=FileNotFoundError if missing else None):
                report = artifact_git.inspect_index(self.req, {})
                self.assertFalse(report["available"])
                self.assertTrue(report["error"])
                self.assertEqual(report["staged"], {"count": 0, "samples": []})
                json.dumps(report)

    def test_unborn_repo_ignored_evidence_and_staged_temporary_are_scoped_and_read_only(self):
        self.init()
        build = "engineering/evidence/r0-4/build/1/result.json"
        video = "quality/evidence/录像.webm"
        log = "engineering/tdd/中文 记录.log"
        temp = "quality/local/临时.txt"
        files = {build: "evidence", video: "evidence", log: "evidence", temp: "temporary",
                 "build/tmp": "temporary", "说明.txt": "supplement", "交付.md": "delivery"}
        for name in files:
            self.write(name, b"first\nsecond\r\n")
        self.write("清单外.txt", b"unrelated")
        (self.req.parent / "其他需求.txt").write_bytes(b"external")
        self.git("add", "--", ".")
        self.write(temp, b"changed after staging")
        index = self.root / ".git/index"
        before = index.stat().st_mtime_ns, index.read_bytes()
        opened = set()
        original = Path.open

        def record_open(path, *args, **kwargs):
            opened.add(path)
            return original(path, *args, **kwargs)

        with patch.object(Path, "open", record_open):
            report = artifact_git.inspect_index(self.req, files)
        self.assertEqual(opened, {self.req / log, self.req / "交付.md"})
        self.assertEqual(before, (index.stat().st_mtime_ns, index.read_bytes()))
        self.assertTrue(report["available"])
        self.assertEqual(report["staged"]["count"], 4)
        self.assertEqual(report["staged_temporary"], {"count": 1, "samples": [temp]})
        self.assertEqual(report["ignored_evidence"], {"count": 2, "samples": [build, video]})
        self.assertEqual(report["line_endings"], {"count": 1, "samples": [log]})
        self.assertEqual(report["content_mismatch"]["count"], 0)
        self.assertEqual(report, json.loads(json.dumps(report)))

    def test_cross_chunk_mixed_endings_and_real_differences_in_sha256_repo(self):
        self.init("--object-format=sha256")
        files = {"大文件.log": "evidence", "反向.md": "delivery", "原稿.md": "delivery",
                 "快照.bin": "history", "空白.txt": "delivery", "已删除.txt": "evidence"}
        block = b"x" * (artifact_git._CHUNK - 1)
        self.write("大文件.log", block + b"\r\n" + block + b"\n")
        self.write("反向.md", b"a\r\nb\r")
        self.write("原稿.md", b"one\n")
        self.write("快照.bin", b"\x00" + block + b"\x01")
        self.write("空白.txt", b"")
        self.write("已删除.txt", b"missing")
        self.git("add", "--", ".")
        self.write("反向.md", b"a\nb\r")
        self.write("原稿.md", b"two\r\n")
        self.write("快照.bin", b"\x00" + block + b"\x02")
        (self.req / "已删除.txt").unlink()
        report = artifact_git.inspect_index(self.req, files)
        self.assertTrue(report["available"])
        self.assertEqual(report["line_endings"]["samples"], sorted(["大文件.log", "反向.md"]))
        self.assertEqual(report["content_mismatch"]["samples"], sorted(["原稿.md", "快照.bin", "已删除.txt"]))

    def test_large_lists_keep_counts_and_sample_paths_only(self):
        self.init()
        files = {f"临时/{n:03d}.txt": "temporary" for n in range(32)}
        for name in files:
            self.write(name, b"data")
        self.git("add", "--", ".")
        report = artifact_git.inspect_index(self.req, files)
        for key in ("staged", "staged_temporary"):
            self.assertEqual(report[key], {"count": len(files), "samples": sorted(files)[:10]})


if __name__ == "__main__":
    unittest.main()
