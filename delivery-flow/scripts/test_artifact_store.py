"""在临时项目验证只读盘点、Git 规则和项目外的归档往返。"""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from zipfile import ZipFile

import artifact_store
import flow


RID = "REQ-20261227-lumen-001"  # 老单的单词名仍可盘点和还原。


class ArtifactStoreTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.temp = Path(folder.name).resolve()
        self.root = self.temp / "项目"
        self.req = self.root / "workspace" / RID
        self.archive = self.temp / "归档.zip"
        self.output = self.temp / "原件"
        self.state = {"requirement_id": RID, "revision": 1, "stage": "tech-design", "status": "paused"}
        self.save()

    def put(self, name, content):
        path = self.req / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)
        return hashlib.sha256(content).hexdigest()

    def save(self):
        self.put("flow/state.json", json.dumps(self.state).encode())

    def cli(self, *args, code=0):
        proc = subprocess.run([sys.executable, "-B", flow.__file__, "--root", self.root,
                               "artifacts", RID, *args], capture_output=True)
        self.assertEqual(proc.returncode, code, (proc.stdout.decode(), proc.stderr.decode()))
        return json.loads(proc.stdout)

    def test_preview_groups_then_round_trip_without_links_or_caches(self):
        body = b"one\r\ntwo\n"
        sha = self.put("prd.md", body)
        self.state["baselines"] = {"requirements": {"hashes": {"prd.md": sha}}}
        self.save()
        self.put("repairs/专题/草稿.md", body)
        self.put("quality/local-v1/build/fixture.db", b"fixture")
        self.put("quality/evidence/empty", b"")
        for name in ("repairs/device/ref-profile/Default/History", "flow/.writer.lock",
                     ".volvra-tmp/step.png", "qa/old.pyc", "scripts/__pycache__/a", "flow/leases/worker-0.lock"):
            self.put(name, b"cache")
        before = {path: path.read_bytes() for path in self.req.rglob("*") if path.is_file()}
        preview = self.cli()
        self.assertEqual(preview["groups"]["temporary"]["files"], 6)
        self.assertEqual(preview["temporary_paths"]["repairs/device/ref-profile"], 1)
        self.assertEqual(preview["largest_duplicates"], {"prd.md": len(body)})
        self.assertEqual(preview["included"]["duplicate_bytes"], len(body))
        self.assertEqual(preview["groups"]["delivery"]["samples"], ["prd.md"])
        self.assertFalse(preview["git"]["available"])
        self.assertEqual(preview["verification"]["errors"]["count"], 0)
        result = self.cli("--archive", self.archive)
        with ZipFile(self.archive) as z:
            self.assertEqual(len(z.namelist()), 1 + result["included"]["objects"])
        self.assertEqual(self.cli("--restore", self.archive, "--output", self.output)["files"], 5)
        self.assertTrue((self.output / "quality/local-v1/build/fixture.db").is_file())
        self.assertFalse((self.output / "repairs/device").exists())
        self.assertEqual((self.output / "prd.md").read_bytes(), body)
        (self.output / "prd.md").write_bytes(b"changed")
        self.assertEqual((self.output / "repairs/专题/草稿.md").read_bytes(), body)
        self.assertEqual(before, {p: p.read_bytes() for p in self.req.rglob("*") if p.is_file()})

    def test_hard_link_is_not_an_independent_copy(self):
        self.put("quality/a.zip", b"123")
        try:
            os.link(self.req / "quality/a.zip", self.req / "quality/b.zip")
        except OSError as exc:
            self.skipTest(str(exc))
        self.put("quality/c.zip", b"123")
        found = self.cli()["included"]
        self.assertEqual((found["hardlinks"], found["hardlink_bytes"]), (1, 3))
        self.assertEqual((found["duplicate_files"], found["duplicate_bytes"]), (1, 3))

    def test_referenced_attachments_drafts_and_tdd(self):
        sha = self.put("quality/evidence/r0/截图.png", b"screen")
        record = {"files": [{"path": "r0/截图.png", "sha256": sha}]}
        item = self.put("quality/evidence/r0/result.json", json.dumps(record).encode())
        self.state["evidence"] = {"runs": {"r0/result.json": item}}
        log = "engineering/evidence/r0-2/build/1/execution.log"
        ref = log.replace("execution.log", "result.json")
        run = self.put(ref, json.dumps({"log": log, "sha256": self.put(log, b"log")}).encode())
        self.state["engineering"] = {"runs": {ref: run}, "tdd_runs": [{"log": "engineering/tdd/1.log",
                                           "sha256": self.put("engineering/tdd/1.log", b"tdd")}]}
        self.save()
        self.assertEqual(self.cli()["verification"]["paths"], 5)
        self.put("quality/evidence/r0/截图.png", b"new")
        self.put(log, b"changed")
        (self.req / "engineering/tdd/1.log").unlink()
        self.assertEqual(self.cli()["verification"]["errors"]["count"], 3)
        self.cli("--archive", self.archive, code=2)
        self.assertFalse(self.archive.exists())

    def test_shared_setup_log_is_checked_once_even_when_no_case_started(self):
        def file(name):
            path = f"engineering/tdd/{name}.log"
            return dict(log=path, sha256=self.put(path, name.encode()))

        setup, failed = file("batches/setup"), file("batches/failed")
        runs = [dict(file(name), batch=setup) for name in ("case1", "case2")]
        self.state["engineering"] = {"tdd_runs": runs, "batches": [setup, failed, {"interrupted": True}]}
        self.save()
        self.assertEqual(self.cli()["verification"]["paths"], 4)
        self.put(setup["log"], b"changed")
        (self.req / failed["log"]).unlink()
        self.assertCountEqual(self.cli()["verification"]["errors"]["samples"], [setup["log"], failed["log"]])

    def test_consumed_receipts_include_rejections_and_the_last_exact_bytes(self):
        first = "flow/receipts/verification-1.json"
        second = "flow/receipts/verification-2.json"
        self.put(first, b"malformed")
        sha = self.put(second, b'{"verdict":"fail"}')
        self.state.update(receipt_version=2, runs={"verification": 2},
                          last_completion={"stage": "verification", "attempt": 2, "sha256": sha})
        self.save()
        report = self.cli()["verification"]
        self.assertEqual(report["receipts"], 2)
        self.assertEqual(report["errors"]["count"], 0)
        (self.req / first).unlink()
        self.put(second, b'{"verdict":"pass"}')
        self.assertEqual(self.cli()["verification"]["errors"]["samples"], [first, second])

    def test_archive_must_match_the_identity_in_the_actual_state(self):
        body = b'{"requirement_id":"different"}'
        sha = hashlib.sha256(body).hexdigest()
        rows = {"flow/state.json": {"sha256": sha, "bytes": len(body)}}
        with ZipFile(self.archive, "w") as z:
            z.writestr("manifest.json", json.dumps({"version": 1, "requirement_id": RID, "files": rows}))
            z.writestr("objects/" + sha, body)
        self.cli("--restore", self.archive, "--output", self.output, code=2)
        self.assertFalse(self.output.exists())

    def test_explicit_protection_separates_build_evidence_and_mixed_endings(self):
        def git(*args):
            return subprocess.run(["git", *args], cwd=self.root, capture_output=True, check=True).stdout
        git("init", "-q", "--template=")
        git("config", "core.autocrlf", "true")
        git("config", "core.safecrlf", "false")
        (self.root / ".gitignore").write_bytes(b"build/\n")
        log = "engineering/evidence/r0-1/build/1/execution.log"
        body = b"one\r\ntwo\n"
        for name in (log, "quality/local/build/no", "flow/.writer.lock", "test/ref-profile/History",
                     ".volvra-tmp/movie", "quality/__pycache__/c.pyc"):
            self.put(name, body)
        self.assertEqual(self.cli()["git"]["ignored_evidence"]["count"], 1)
        self.assertEqual(self.cli("--protect")["git"]["ignored_evidence"]["count"], 0)
        self.assertEqual(git("ls-files", "-z"), b"")
        self.cli("--protect")
        git("add", "--", "workspace")
        self.assertEqual(git("show", f":workspace/{RID}/{log}"), body)
        self.assertEqual(len(git("ls-files", "-z").split(b"\0")) - 1, 4)
        index = (self.root / ".git/index").read_bytes()
        self.assertEqual(self.cli()["git"]["line_endings"]["count"], 0)
        self.assertEqual((self.root / ".git/index").read_bytes(), index)

    def test_custom_rules_block_both_writes_and_paths_are_scoped(self):
        self.put(".gitattributes", b"*.json text\n")
        self.cli("--protect", code=2)
        self.assertFalse((self.req / ".gitignore").exists())
        self.assertEqual((self.req / ".gitattributes").read_bytes(), b"*.json text\n")
        self.cli("--archive", self.req / "snapshot.zip", code=2)
        self.cli("--restore", self.archive, code=2)
        self.cli("--output", self.output, code=2)
        self.archive.write_bytes(b"keep")
        self.cli("--archive", self.archive, code=2)
        self.assertEqual(self.archive.read_bytes(), b"keep")
        self.cli("--restore", self.archive, "--output", self.output, code=2)
        self.assertFalse(self.output.exists())

    def test_protect_rejects_nested_repository_before_writing_rules(self):
        self.put("repairs/old/.git", b"worktree")
        self.cli("--protect", code=2)
        self.assertFalse((self.req / ".gitignore").exists())
        self.assertFalse((self.req / ".gitattributes").exists())

    def test_invalid_paths_and_bad_digest_never_publish_partial_restore(self):
        for name in ("../escape", "C:/escape", "x\\y", ".git/config", "CON", "bad-digest"):
            with self.subTest(name=name), self.assertRaisesRegex(ValueError, "路径|摘要"):
                valid = hashlib.sha256(b"ok").hexdigest()
                rows = {"flow/state.json": {"sha256": valid, "bytes": 2},
                        name: {"sha256": "0" * 64, "bytes": 2}}
                with ZipFile(self.archive, "w") as z:
                    z.writestr("manifest.json", json.dumps({"version": 1, "requirement_id": RID, "files": rows}))
                    z.writestr("objects/" + valid, b"ok")
                    z.writestr("objects/" + "0" * 64, b"no")
                flow.artifact_archive.restore(self.root, RID, self.archive, self.output)
            self.assertFalse(self.output.exists())
            self.assertFalse((self.temp / "escape").exists())

    def test_symlink_is_not_followed(self):
        other = self.temp / "external"
        other.mkdir()
        try:
            (self.req / "link").symlink_to(other, target_is_directory=True)
        except OSError as exc:
            self.skipTest(str(exc))
        with self.assertRaisesRegex(ValueError, "链接"):
            artifact_store.audit(self.req, self.state, flow.GitOps(self.root), archive=self.archive)
        self.assertFalse(self.archive.exists())
