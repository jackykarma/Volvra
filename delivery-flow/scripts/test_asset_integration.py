"""用临时 Git 仓库核对项目测试资产在归档、派发和克隆之间的边界。"""
import json
import sys

from test_flow import FlowCase, HAPPY, RID, flow
import knowledge_flow


OTHER = "REQ-20261226-trash-view-2048"
LIBRARY = ".volvra/testing"
FILES = ("index.json", "cases/active.json", "deprecated/cases.json", "history/versions.json",
         "suites/index.json", "modules/index.json", "scripts/index.json", "fixtures/index.json")


class AssetIntegrationTest(FlowCase):
    def setUp(self):
        super().setUp()
        self.base = self.init_project()
        self.library = self.root / LIBRARY
        self.active = self.library / "cases/active.json"
        self.write("quality/test-cases.md", HAPPY["test-planning"]["quality/test-cases.md"])
        self.source = {
            "requirement_id": RID, "revision": 0, "delivery_version": 6, "delivery_base": self.base,
            "flags": {"has_ui": False}, "quality": {"defects": {}},
            "impact_map": {"smoke": ["TC-01"], "modules": {
                "cleanup": {"paths": ["app/trash/"], "cases": ["TC-01"]}}},
        }
        plan = flow.qa_evidence.plan(self.req, self.source, ["4.1.1", "4.1.2"])
        self.source["evidence"] = {"plan": plan, "runs": {}}

    def archive(self):
        assets = {"TC-01": {"features": ["到期清理"], "environment": "本地合成图库"}}
        knowledge_flow.archive(self.req, self.source, "test-planning", {"verdict": "pass", "case_assets": assets})
        knowledge_flow.archive(self.req, self.source, "test-case-review", {"verdict": "pass"})
        self.assertTrue(self.active.is_file(), self.source.get("warnings"))

    def dispatch(self, root, *, rid=OTHER, owner="volvra-qa-owner", stage="test-planning"):
        req = root / "workspace" / rid
        req.mkdir(parents=True, exist_ok=True)
        state = {"requirement_id": rid, "delivery_version": 6, "delivery_base": self.base}
        action = {"action": "run-stage", "stage": stage, "owner": owner}
        knowledge_flow.dispatch(req, state, action, flow.GitOps(root))
        self.assertNotIn("evidence", state)
        return action.get("case_library")

    def cli(self, root, *args):
        output = self.run_command(sys.executable, flow.SCRIPT_DIR / "flow.py", "--root", root, "cases", *args)
        self.assertIsInstance(json.loads(output), dict)

    def snapshot(self):
        # 同时检查内容和时间，避免只读命令在没有变化时重写文件。
        return {p.relative_to(self.root): (p.stat().st_mtime_ns, p.read_bytes() if p.is_file() else None)
                for folder in (self.library, self.root / ".git/volvra")
                for p in [folder, *folder.rglob("*")] if p.exists()}

    def test_status_and_sync_preview_are_read_only_before_and_after_archive(self):
        for populated in (False, True):
            if populated:
                self.archive()
            before = self.snapshot()
            self.cli(self.root, "status")
            self.assertEqual(self.snapshot(), before)
            self.cli(self.root, "sync", "--dry-run")
            self.assertEqual(self.snapshot(), before)

    def test_independent_clone_reuses_committed_definitions_without_local_history(self):
        self.archive()
        for relative in FILES:
            self.assertIsInstance(flow.load_json(self.library / relative), dict, relative)
        original = flow.load_json(self.active)
        self.assertEqual(len(original), 1)
        key, row = next(iter(original.items()))
        self.assertNotEqual(key, "TC-01")
        self.assertEqual(row["title"], "到期清理")
        self.assertIn("清理后重启", row["body"])
        self.assertIn(row["status"], ("active", "needs-review"))
        self.assertGreaterEqual(row["version"], 1)
        self.run_command("git", "add", "--", LIBRARY)
        self.run_command("git", "-c", "user.name=FlowTest", "-c", "user.email=test@example.invalid",
                         "-c", "commit.gpgsign=false", "commit", "-qm",
                         "test: 同步项目用例\n\n修改点：\n- 提交测试项目的 .volvra/testing 资产")
        clone = self.root / "workspace/独立克隆"
        self.run_command("git", "clone", "--quiet", "--no-local", str(self.root), str(clone))
        self.assertFalse((clone / ".git/volvra").exists())
        self.assertFalse((clone / "workspace").exists())
        self.assertEqual(flow.load_json(clone / LIBRARY / "cases/active.json"), original)
        self.cli(clone, "sync")
        proposal = self.dispatch(clone)
        self.assertTrue(proposal["groups"], proposal)
        self.assertIn("TC-01", proposal["groups"][0]["selected"])
        self.assertEqual(flow.load_json(clone / LIBRARY / "cases/active.json"), original)

    def test_only_library_data_is_exempt_from_the_build_gate(self):
        self.archive()
        self.assertEqual(self.git.clean_head(), self.base)
        self.assertEqual(self.run_command("git", "diff", "--cached", "--name-only"), "")
        self.assertIn(f"{LIBRARY}/index.json", self.run_command("git", "ls-files", "--others", "--", LIBRARY))
        for rel in ("app.py", ".volvra/knowledge/other.json", f"{LIBRARY}/scripts/extra.py",
                    f"{LIBRARY}/cases/extra.json", f"{LIBRARY}/cases/active.json.bak"):
            with self.subTest(path=rel):
                path = self.root / rel
                path.write_text("{}", encoding="utf-8")
                with self.assertRaises(ValueError):
                    self.git.clean_head()
                path.unlink()
        self.assertEqual(self.git.clean_head(), self.base)

    def test_uncommitted_worktree_sharing_respects_requirement_and_role(self):
        sibling = self.root / "workspace/worktree"
        self.run_command("git", "worktree", "add", "--detach", "--quiet", str(sibling), self.base)
        self.archive()
        self.assertFalse((sibling / LIBRARY).exists())
        self.assertIsNone(self.dispatch(sibling, owner="volvra-dev-owner"))
        self.assertIsNone(self.dispatch(sibling, stage="test-case-review"))
        self.assertFalse(self.dispatch(sibling, rid=RID)["groups"])
        proposal = self.dispatch(sibling)
        self.assertTrue(proposal["groups"], proposal)
        self.assertEqual(proposal["groups"][0]["requirement_id"], RID)
        self.assertEqual(flow.GitOps(sibling).clean_head(), self.base)

    def test_damage_does_not_silently_fall_back_to_an_old_cache_or_overwrite_it(self):
        self.archive()
        self.active.write_bytes(b'{"unexpected":')
        result = self.dispatch(self.root)
        self.assertEqual(result["mode"], "full")
        self.assertEqual(result["groups"], [])
        self.assertIn("warning", result)
        self.assertEqual(self.active.read_bytes(), b'{"unexpected":')

    def test_linked_project_data_is_not_accepted_as_a_source(self):
        self.archive()
        other = self.root / "workspace/duplicate.json"
        other.hardlink_to(self.active)
        original = other.read_bytes()
        result = self.dispatch(self.root)
        self.assertEqual(result["mode"], "full")
        self.assertEqual(result["groups"], [])
        self.assertIn("warning", result)
        self.assertEqual(other.read_bytes(), original)

    def test_shared_assets_exclude_execution_records_and_private_defect_reports(self):
        self.archive()
        self.source["evidence"]["runs"] = {"qa-private-run": "qa-private-digest"}
        self.source["quality"]["defects"]["BUG-01"] = {
            "severity": "P0", "cases": ["TC-01"], "status": "open",
            "report": {"title": "qa-private-title", "证据": "qa-private-sample"}}
        knowledge_flow.archive(self.req, self.source, "verification", {"verdict": "fail"})
        content = b"".join(p.read_bytes() for p in self.library.rglob("*") if p.is_file())
        self.assertIn(b"BUG-01", content)
        self.assertNotIn(b"qa-private", content)
