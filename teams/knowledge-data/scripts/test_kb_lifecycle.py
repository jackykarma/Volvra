"""围绕同一需求验证知识准入、补查、回流、替代和撤销。"""

import json
import unittest
from unittest.mock import patch

import kb
import kb_lifecycle
import test_kb


class LifecycleTest(unittest.TestCase):
    def setUp(self):
        self.fx = test_kb.KnowledgeTest()
        self.fx.setUp()
        self.addCleanup(self.fx.tearDown)
        self.db = self.fx.kb
        self.req = self.fx.root / "workspace/REQ-1"
        self.ref = f"app/Trash.kt#L1@{self.fx.c1}"

    def add(self, n, header="", body="处理回收站照片", **kw):
        eid = f"KB-code-{n:04d}"
        path = self.db.kb / self.fx.add_entry(eid, "code", [self.ref], body=body, **kw)
        text = kb.read_text(path).replace("applies_when: 回收站条目被恢复时", "applies_when: " + body[:8])
        path.write_text(text.replace("status: ", header + "\nstatus: "), encoding="utf-8")
        return eid

    def save(self):
        self.assertEqual(self.db.check(), [])
        return self.fx.commit("test: 固定临时知识版本\n\n修改点：\n- 保存示例条目")

    def pack(self, commit, budget=60000, **kw):
        return self.db.pack("REQ-1", "implementation", commit, ["code"], False, budget, **kw)

    def review(self, eid, decision, **kw):
        return kb_lifecycle.review(self.db, eid, decision, "负责人", "评审记录第 2 项", **kw)

    def test_query_budget_scope_and_feedback_snapshot(self):
        self.add(1, "modules:\n  - login", "锁定登录账号")
        match = self.add(2, "modules:\n  - TrashWorker\nlevel: L3")
        self.add(3, restricted="quality", body="回收站受限样本")
        pin = self.save()
        self.fx.write_repo("workspace/REQ-1/prd.md", "恢复回收站的照片")
        first = self.pack(pin)
        self.assertEqual([match], [r["id"] for r in first["delivered"]])
        self.assertEqual("L3", first["delivered"][0]["level"])
        self.assertNotIn("样本", kb.read_text(self.req / "context/implementation.md"))
        self.fx.write_repo("workspace/REQ-1/context/implementation.scope.json", '{"modules":["login"]}')
        second = self.pack(pin)
        self.assertEqual(len(second["delivered"]), 2)
        self.assertTrue((self.req / first["archive"] / "manifest.json").exists())
        self.assertNotEqual(first["archive"], second["archive"])
        index = json.loads(kb.read_text(self.db.kb / "index.json"))
        self.assertEqual(index["reverse"]["modules"]["TrashWorker"], [match])

    def test_graph_expansion_and_commit_forwarding(self):
        eid = self.add(1, "symbols:\n  - restorePhoto")
        commit = self.save()
        graph = {"status": "ready", "related": ["restorePhoto"], "commit": commit}
        with patch("kb_graph.ensure", return_value=graph) as call:
            pack = self.pack(commit, query="syncCloud", code_commit=commit)
            self.assertEqual(call.call_args.kwargs["commit"], commit)
            self.assertEqual(pack["delivered"][0]["id"], eid)
            self.assertIn("代码图谱", pack["delivered"][0]["reasons"])

    def test_one_sided_conflict_from_another_domain_and_stale_mandatory(self):
        rule = self.add(1, body="恢复照片")
        clash = "KB-domain-0001"
        path = self.db.kb / self.fx.add_entry(clash, "domain", [self.ref])
        path.write_text(kb.read_text(path).replace("status: ", f"conflicts_with:\n  - {rule}\nstatus: "), encoding="utf-8")
        pin = self.save()
        self.assertEqual({x["id"] for x in self.pack(pin, query=rule)["delivered"]}, {rule, clash})
        overdue = self.add(3, "level: L1", status="stale")
        self.assertEqual(self.pack(self.save())["missing_required"], [overdue])

    def test_project_rules_explicit_links_and_critical_gap(self):
        global_id = self.add(1, "level: L1", "保留用户原件")
        dependency = self.add(2, body="定时任务的清理范围")
        self.fx.add_entry("KB-domain-0001", "domain", [self.ref])
        req = self.add(3, f"requires:\n  - {dependency}\nconflicts_with:\n  - KB-domain-0001", "完整恢复")
        pin = self.save()
        full = self.pack(pin, query=req)
        self.assertEqual({item["id"] for item in full["delivered"]}, {global_id, dependency, req, "KB-domain-0001"})
        self.assertTrue(all(row["required"] for row in full["delivered"]))
        fail = self.pack(pin, 420, query=req)
        self.assertTrue(fail["missing_required"])
        self.assertEqual(fail["delivered"], [])
        self.assertIn("暂缓派发", kb.read_text(self.req / "context/implementation.md"))
        unknown = self.pack(pin, required=["KB-domain-9999"])
        self.assertEqual(unknown["missing_required"], ["KB-domain-9999"])

    def test_empty_list_cannot_confirm_an_entry(self):
        errors = self.db.check_confirmation("entry.md", {"confirmed_by": [], "confirmed_at": "2026-01-01"})
        self.assertTrue(any("confirmed_by" in error for error in errors))

    def test_no_restricted_link_or_invalid_lists(self):
        target = self.add(1, restricted="quality")
        self.add(2, "related_entries:\n  - " + target)
        self.add(3, "review_on: 2026-02-30\nlevel: L0\nsymbols: flat")
        errors = "\n".join(self.db.check())
        for label in ("受限", "review_on", "level", "symbols"):
            self.assertIn(label, errors)

    def test_approval_replacement_retirement_preserve_pinned_versions(self):
        eid = self.add(1, status="candidate")
        before = self.save()
        self.review(eid, "activate")
        active = self.save()
        self.assertEqual(self.pack(before)["delivered"], [])
        self.assertEqual(self.pack(active)["delivered"][0]["id"], eid)
        self.fx.write_repo("workspace/REQ-1/flow/state.json", json.dumps({
            "status": "running", "knowledge_commit": active}))
        replace = self.add(2, status="candidate", supersedes=eid)
        self.review(replace, "activate")
        new = self.save()
        impact = kb_lifecycle.impact(self.db)
        self.assertEqual(impact["affected"][0]["issues"][0]["reason"], "superseded")
        self.assertEqual([replace], [row["id"] for row in self.pack(new)["delivered"]])
        self.review(replace, "retire")
        end = self.save()
        self.assertEqual(self.pack(end)["delivered"], [])
        self.assertEqual(self.db.status()["retired"], [replace])
        self.assertEqual(self.pack(active)["delivered"][0]["id"], eid)
        with self.assertRaises(ValueError):
            self.review(replace, "activate")
        self.assertIn("评审记录", kb.read_text(self.db.kb / "log.md"))

    def test_forbidden_flag_prevents_writing_even_archives(self):
        self.add(1, restricted="quality")
        pin = self.save()
        with self.assertRaisesRegex(ValueError, "质量"):
            self.db.pack("REQ-1", "implementation", pin, ["code"], True, 60000)
        self.assertFalse((self.req / "context").exists())

    def test_build_commit_is_used_for_comparison_not_head(self):
        self.add(1)
        pin = self.save()
        self.fx.write_repo("app/Trash.kt", "modified")
        self.fx.commit("test: 改动基线后代码\n\n修改点：\n- 更新清理代码样本")
        manifest = self.pack(pin, code_commit=pin[:9])
        self.assertEqual(manifest["code_commit"], pin)
        self.assertFalse(manifest["delivered"][0]["possibly_stale"])
        self.assertTrue(self.pack(pin)["delivered"][0]["possibly_stale"])
        with self.assertRaises(ValueError):
            self.pack(pin, code_commit="abcdef0")

    def test_due_refresh_expired_and_reported(self):
        overdue = self.add(1, "review_on: 2000-01-01")
        ended = self.add(2, "expires_on: 2000-02-05")
        error = self.add(3)
        commit = self.save()
        self.assertNotIn(ended, {item["id"] for item in self.pack(commit)["delivered"]})
        self.assertEqual(set(self.db.status()["review_due"]), {overdue, ended})
        self.db.stale(commit, True, [error])
        self.assertEqual(set(self.db.status()["stale"]), {overdue, ended, error})
        with self.assertRaises(ValueError):
            self.review(ended, "refresh")
        self.review(overdue, "refresh", review_on="2999-02-28")
        self.assertEqual(self.db.status()["active_by_domain"]["code"], 1)

    def test_source_change_requires_valid_locator(self):
        eid = self.add(1, status="candidate")
        self.save()
        with self.assertRaises(ValueError):
            self.review(eid, "activate", sources=[self.ref.replace("#L1", "#L900000")])
        self.assertIn(eid, self.db.status()["candidates"])

    def test_concurrent_retirement_wins_over_stale_refresh(self):
        eid = self.add(1)
        self.save()
        other = kb.Knowledge(self.db.root, self.db.git)
        original = self.db.apply_changes

        def concurrent_edit(*args):
            kb_lifecycle.review(other, eid, "retire", "负责人", "规则取消")
            original(*args)

        with patch.object(self.db, "apply_changes", side_effect=concurrent_edit):
            with self.assertRaisesRegex(ValueError, "准备期间"):
                self.review(eid, "refresh")
        self.assertEqual(self.db.status()["retired"], [eid])

    def test_rollback_and_concurrent_writer(self):
        first = self.add(1, status="candidate")
        path = self.db.kb / "entries/code" / (first + ".md")
        self.save()
        original = {name: name.read_bytes() for name in self.db.kb.rglob("*") if name.is_file()}
        with self.assertRaises(ValueError):
            self.db.apply_changes({path: "broken"}, "refresh", "无效改动")
        self.assertEqual(original, {name: name.read_bytes() for name in self.db.kb.rglob("*") if name.is_file()})
        (self.db.kb / ".write.lock").touch()
        with self.assertRaises(ValueError):
            self.review(first, "activate")
        self.assertEqual(original[path], path.read_bytes())

    def test_new_revision_and_revocation_take_effect_even_for_pinned_source(self):
        table = test_kb.SOURCES.replace("读取方式 | 修订标识 |", "读取方式 | 修订标识 | 当前修订 | 读取状态 |")
        table = table.replace("导出 | 版本号 |", "导出 | 版本号 | v1 | available |")
        self.fx.write_kb("sources.md", table)
        self.fx.add_entry("KB-ui-0001", "ui", ["SRC-figma-ds#button@v1"], ownership="business")
        pin = self.save()
        def deliver():
            return self.db.pack("REQ-1", "ux-design", pin, ["ui"], False, 60000)
        self.assertEqual(deliver()["delivered"][0]["possibly_stale"], [])
        self.fx.write_kb("sources.md", table.replace("v1", "v2"))
        self.assertTrue(deliver()["delivered"][0]["possibly_stale"])
        self.assertTrue(self.db.stale(pin, False)["stale"])
        self.fx.write_kb("sources.md", table.replace("available", "revoked"))
        self.assertEqual(deliver()["delivered"], [])
