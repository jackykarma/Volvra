"""历史用例只能提供已评审的定义，不得带入执行结果或改变当前资产。"""
import hashlib
import json
import tempfile
import unittest
from pathlib import Path

import case_import


BODY = "### TC-001 收藏\n- 步骤：点收藏\n- 预期：已收藏"
SHA = hashlib.sha256(BODY.encode()).hexdigest()
DEFINITION = {"id": "TC-001", "title": "收藏", "clauses": ["4.1.1"], "tags": ["data"],
              "requires": ["log", "readback"], "priority": "P0", "red_lines": ["R02"],
              "decisions": ["TD-001"], "motion_ids": ["M01"], "page_id": "P01"}


class ImportTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()
        self.legacy = self.root / ".git/volvra/cases-v6"

    def workspace(self, rid="REQ-B", **updates):
        req = self.root / "workspace" / rid
        (req / "flow").mkdir(parents=True)
        (req / "quality").mkdir()
        (req / "quality/test-cases.md").write_bytes(BODY.encode())
        plan = {"sha256": SHA, "cases": [dict(DEFINITION, status="passed")],
                "signatures": {"TC-001": "a" * 64}}
        state = {"requirement_id": rid, "revision": 1, "completed": ["test-planning", "test-case-review"],
                 "evidence": {"plan": plan, "runs": [{"raw": "原始证据"}]},
                 "quality": {"defects": {"BUG-7": {"severity": "P0", "status": "open",
                                                  "cases": ["TC-001"], "report": "原始证据"}}}}
        (req / "flow/state.json").write_text(json.dumps({**state, **updates}), encoding="utf-8-sig")
        return req

    def cache(self, rid="REQ-A", revision=0, *, fields=None, **updates):
        row = dict(DEFINITION, body=BODY, features=["收藏"], defects={}, scripts=["tests/star.py"],
                   environment="模拟器", signature=None, attempts=["原始证据"], asset_id="旧标识")
        row.update(fields or {})
        doc = {"schema": 1, "requirement_id": rid, "revision": revision, "stage": "verification",
               "plan_sha256": SHA, "base": "b" * 40, "build": "c" * 40, "cases": {"TC-001": row},
               "impact_map": {"modules": {"star": {"paths": ["app/star.py"], "cases": ["TC-001"]}},
                              "smoke": ["TC-001"]}, "case_changes": ["退役"], **updates}
        path = self.legacy / f"{rid}-r{revision}.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        # 独立生成 6.0 旧缓存，避免读写两端同时改变摘要格式却仍能通过测试。
        digest = hashlib.sha256(json.dumps(doc, sort_keys=True).encode()).hexdigest()
        path.write_text(json.dumps({**doc, "digest": digest}), encoding="utf-8")
        return path

    def test_reviewed_pre_v6_workspace_keeps_definition_and_defect_clues_only(self):
        self.workspace()
        docs, warnings = case_import.discover(self.root, None)
        self.assertEqual(warnings, [])
        self.assertEqual(len(docs), 1)
        self.assertEqual(docs[0]["stage"], "test-case-review")
        self.assertEqual(docs[0]["cases"]["TC-001"], {
            **DEFINITION, "body": BODY, "features": ["收藏"], "scripts": [], "environment": "",
            "signature": "a" * 64, "defects": {"BUG-7": {"severity": "P0", "status": "open"}}})
        self.assertNotIn("原始证据", str(docs))
        self.assertFalse((self.root / ".git").exists())

    def test_both_sources_are_read_only_ordered_by_id_and_numeric_revision(self):
        self.workspace()
        self.cache("REQ-C")
        self.workspace("REQ-C")
        self.cache(revision=10)
        path = self.cache(revision=2)
        before = path.read_bytes()
        self.cache("REQ-B", 1)
        docs, warnings = case_import.discover(self.root, self.legacy, exclude="REQ-C")
        self.assertEqual(warnings, [])
        self.assertEqual([(d["requirement_id"], d["revision"]) for d in docs],
                         [("REQ-A", 2), ("REQ-A", 10), ("REQ-B", 1)])
        self.assertEqual(docs[0]["cases"]["TC-001"]["scripts"], ["tests/star.py"])
        self.assertEqual(docs[0]["impact_map"]["smoke"], ["TC-001"])
        self.assertEqual(docs[-1]["cases"]["TC-001"]["scripts"], [])
        for text in ("原始证据", "digest", "asset_id", "case_changes"):
            self.assertNotIn(text, str(docs))
        self.assertEqual(path.read_bytes(), before)

    def test_skip_matches_without_reopening_markdown_and_conflicts_never_overwrite(self):
        req = self.workspace()
        self.cache("REQ-B", 1)
        (req / "quality/test-cases.md").unlink()
        self.assertEqual(case_import.discover(self.root, self.legacy, skip={("REQ-B", 1): SHA}), ([], []))
        docs, warnings = case_import.discover(self.root, self.legacy, skip={("REQ-B", 1): "d" * 64})
        self.assertEqual(docs, [])
        self.assertIn("REQ-B", str(warnings))

    def test_conflicting_cache_cannot_replace_reviewed_workspace(self):
        self.workspace()
        self.cache("REQ-B", 1, plan_sha256="f" * 64)
        docs, warnings = case_import.discover(self.root, self.legacy)
        self.assertEqual([doc["plan_sha256"] for doc in docs], [SHA])
        self.assertIn("REQ-B", str(warnings))

    def test_legacy_cache_survives_worktree_without_state_and_markdown_hard_breaks(self):
        (self.root / "workspace/REQ-A").mkdir(parents=True)
        body = BODY.replace("\n", "  \r\n")
        self.cache(fields={"body": body}, plan_sha256=hashlib.sha256(body.encode()).hexdigest())
        docs, warnings = case_import.discover(self.root, self.legacy)
        self.assertEqual(warnings, [])
        self.assertEqual(docs[0]["cases"]["TC-001"]["body"], body)

    def test_revoked_review_blocks_same_revision_cache_without_losing_prior_revision(self):
        self.workspace(completed=["test-planning"])
        self.cache("REQ-B", 1)
        self.cache("REQ-B", 0)
        docs, warnings = case_import.discover(self.root, self.legacy)
        self.assertEqual([d["revision"] for d in docs], [0])
        self.assertIn("REQ-B", str(warnings))

    def test_reviewed_asset_keeps_restrictions_but_metadata_cannot_replace_markdown(self):
        assets = {"TC-001": {"restricted": True, "asset_id": "QA-" + "a" * 20,
                             "fixtures": ["tests/fixtures/star.json"]}}
        records = [{"revision": 1, "stage": "test-planning", "result": "pass", "files": {case_import.PLAN: SHA}},
                   {"revision": 1, "stage": "test-case-review", "result": "fail"},
                   {"revision": 1, "stage": "test-case-review", "result": "pass"}]
        self.workspace(case_assets=assets, documents={"records": records})
        self.workspace("REQ-X", case_assets={"TC-001": {"body": BODY + "\n未评审内容"}})
        docs, warnings = case_import.discover(self.root, None)
        self.assertEqual([d["requirement_id"] for d in docs], ["REQ-B"])
        row = docs[0]["cases"]["TC-001"]
        self.assertTrue(row["restricted"])
        self.assertEqual(row["fixtures"], ["tests/fixtures/star.json"])
        self.assertNotIn("asset_id", row)
        self.assertIn("REQ-X", str(warnings))

    def test_missing_review_changed_file_and_invalid_provenance_are_reported_per_source(self):
        self.workspace("REQ-1", completed=["test-planning"])
        self.workspace("REQ-2", evidence={})
        self.workspace("REQ-3", revision=True)
        self.workspace("REQ-4", build_commit="123")
        self.workspace("REQ-5", requirement_id="REQ-X")
        self.workspace("REQ-6", documents={"records": [
            {"stage": "test-planning", "revision": 1, "result": "pass", "files": {"quality/test-cases.md": SHA}},
            {"stage": "test-case-review", "revision": 1, "result": "fail"}]})
        (self.workspace("REQ-7") / "quality/test-cases.md").write_text("修改", encoding="utf-8")
        (self.workspace("REQ-8") / "flow/state.json").write_text("[]", encoding="utf-8")
        self.workspace("REQ-9", evidence={"plan": {"cases": [DEFINITION, DEFINITION], "sha256": SHA}})
        self.workspace("REQ-OK", completed=["test-case-review", "verification", "release-gate"])
        docs, warnings = case_import.discover(self.root, None)
        self.assertEqual([(d["requirement_id"], d["stage"]) for d in docs], [("REQ-OK", "release-gate")])
        for i in range(1, 10):
            self.assertIn(f"REQ-{i}", str(warnings))

    def test_untrusted_cache_cannot_break_scan_or_bypass_validation_with_recomputed_digest(self):
        path = self.cache("REQ-1")
        path.write_bytes(path.read_bytes().replace(b"verification", b"release-gate"))
        self.cache("REQ-2", plan_sha256="x" * 64)
        self.cache("REQ-3", stage="test-planning")
        self.cache("REQ-4", impact_map={"modules": {"mod": {"paths": ["../"]}}, "smoke": ["TC-001"]})
        self.cache("REQ-5", cases=[])
        self.cache("REQ-6").rename(self.legacy / "REQ-6-r2.json")
        self.cache("REQ-7").write_bytes(b"{")
        self.cache("REQ-8", fields={"scripts": ["../outside"]})
        self.cache("REQ-9", fields={"signature": "短摘要"})
        self.cache("REQ-OK")
        docs, warnings = case_import.discover(self.root, self.legacy)
        self.assertEqual([d["requirement_id"] for d in docs], ["REQ-OK"])
        for i in range(1, 10):
            self.assertIn(f"REQ-{i}", str(warnings))

    def test_linked_states_and_caches_are_not_used(self):
        req = self.workspace()
        (self.root / "copy1").hardlink_to(req / "flow/state.json")
        (self.root / "copy2").hardlink_to(self.cache())
        (self.root / "copy3").hardlink_to(self.workspace("REQ-C") / "quality/test-cases.md")
        docs, warnings = case_import.discover(self.root, self.legacy)
        self.assertEqual(docs, [])
        self.assertEqual(len(warnings), 3)

    def test_linked_directories_cannot_supply_other_projects_cases(self):
        self.workspace()
        self.cache()
        project = self.root / "another-project"
        project.mkdir()
        try:
            (project / "workspace").symlink_to(self.root / "workspace", target_is_directory=True)
            (project / "legacy").symlink_to(self.legacy, target_is_directory=True)
        except OSError as exc:
            self.skipTest(str(exc))
        docs, warnings = case_import.discover(project, project / "legacy")
        self.assertEqual(docs, [])
        self.assertEqual(len(warnings), 2)
