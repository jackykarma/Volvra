"""临时项目中核对派发范围、版本、在途变更和采纳反馈。"""

import json
import sys
from unittest.mock import patch

from test_flow import FlowCase, RID, flow


class KnowledgeFlowTest(FlowCase):
    def test_invalid_committed_profile_blocks_preflight_and_start_before_branch_creation(self):
        self.init_project()
        path = self.root / flow.KNOWLEDGE_DIR / "profile.md"
        valid = path.read_text(encoding="utf-8")
        for field, value in (("profile_version", "0"), ("confirmed_by", "无"), ("confirmed_at", "2026-02-30")):
            with self.subTest(field=field):
                line = next(line for line in valid.splitlines() if line.startswith(field + ":"))
                self.write_profile(valid.replace(line, f"{field}: {value}"))
                self.run_command("git", "add", flow.KNOWLEDGE_DIR)
                self.run_command("git", "-c", "user.name=FlowTest", "-c", "user.email=test@example.invalid",
                                 "-c", "commit.gpgsign=false", "commit", "--quiet",
                                 "-m", f"test: 测试画像生效条件\n\n修改点：\n- 设置无效的 {field}")
                errors, _ = self.flow.preflight(RID, auto=True)
                self.assertIn(field, str(errors))
                self.assertEqual(self.flow.start(RID, False, False, auto=True), errors)
                self.assertFalse(self.flow.state_path(RID).exists())
                self.assertEqual(self.run_command("git", "branch", "--list", f"artifact/{RID}"), "")

    def test_preflight_checks_only_profile_and_leaves_index_untouched(self):
        self.init_project()
        index = self.root / flow.KNOWLEDGE_DIR / "index.json"
        self.assertEqual(self.flow.preflight(RID, auto=True), ([], []))
        self.assertFalse(index.exists())
        self.start()
        self.assertFalse(index.exists())

    def test_missing_profile_checker_blocks_start(self):
        with patch.object(flow, "KB_SCRIPT", self.root / "missing.py"):
            errors = self.flow.start(RID, False, False, auto=True)
        self.assertIn("check-profile", str(errors))
        self.assertFalse(self.flow.state_path(RID).exists())
        self.assertEqual(self.git.branches, [])

    def test_usage_aggregated_only_when_receipt_passes_checks(self):
        self.start()
        wrong = [{"id": "KB-code-0001", "result": "used", "reason": "误报已采用"}]
        ok, errors, state = self.advance("tech-design", tech_grade="light", knowledge_feedback=wrong)
        self.assertFalse(ok)
        self.assertIn("实际投递", str(errors))
        self.assertEqual(state["knowledge_usage"], [])
        missing = [{"id": "KB-code-0001", "result": "missed", "reason": "需要清理并发规则"}]
        ok, errors, state = self.advance("tech-design", tech_grade="light", knowledge_feedback=missing)
        self.assertTrue(ok, errors)
        self.assertEqual(self.flow.metrics(RID)["knowledge"]["missed"], 1)
        self.assertIn("漏检 1", self.flow.report(RID))
        self.assertEqual(flow.knowledge_flow.capture(state)["feedback"][0]["id"], "KB-code-0001")

    def test_reject_working_image_that_is_not_in_pinned_snapshot(self):
        self.init_project()
        path = self.root / flow.KNOWLEDGE_DIR / "profile.md"
        path.write_text(path.read_text(encoding="utf-8") + "\n新红线\n", encoding="utf-8")
        errors, _ = self.flow.preflight(RID, False, True)
        self.assertIn("项目画像与固定提交不一致", str(errors))

    def prepare_reference(self):
        self.init_project()
        def cli(*args):
            return json.loads(self.run_command(sys.executable, str(flow.KB_SCRIPT), *args))
        cli("init")
        source = self.root / "workspace" / "source.json"
        data = {"modes": {"ui": {"mode": "链接", "owner": "设计组"}}, "sources": [{
            "id": "SRC-design", "domain": "ui", "method": "MCP", "location": "figma:trash",
            "owner": "设计组", "anchor": "Trash", "status": "available", "revision": "v1",
            "reference_id": "KB-ui-0001", "applies_when": "回收站"}]}
        flow.write_json(source, data)
        cli("source-sync", "--input", str(source))
        cli("review", "KB-ui-0001", "activate", "--by", "体验负责人", "--reason", "核对 Trash v1")
        self.write("prd.md", (self.req / "prd.md").read_text(encoding="utf-8") + "\nKB-ui-0001\n")
        self.run_command("git", "add", ".volvra/knowledge")
        self.run_command("git", "-c", "user.name=FlowTest", "-c", "user.email=test@example.invalid",
                         "-c", "commit.gpgsign=false", "commit", "--quiet",
                         "-m", "test: 建立测试知识库\n\n修改点：\n- 添加已确认引用")
        self.start()
        action = self.action()
        result = json.loads(self.run_command(sys.executable, *action["knowledge"]["command"][1:]))
        self.assertEqual(result["delivered"][0]["id"], "KB-ui-0001")
        self.assertTrue(result["delivered"][0]["required"])
        return cli, source

    def test_required_error_pauses_and_creates_review_signal(self):
        cli, _ = self.prepare_reference()
        ok, errors, state = self.advance("tech-design", tech_grade="light", pack=False,
            knowledge_feedback=[{"id": "KB-ui-0001", "result": "error", "reason": "适用范围有误"}])
        self.assertTrue(ok, errors)
        self.assertEqual(state["status"], "paused")
        self.assertIn("必需知识", state["pause"]["reason"])
        self.assertIn("knowledge_alert", self.action())
        self.assertEqual(cli("stale", "--since", state["knowledge_commit"])["stale"][0]["id"], "KB-ui-0001")
        with self.assertRaises(flow.FlowError):
            self.flow.resume(RID, "")

    def test_changed_text_is_rejected(self):
        self.prepare_reference()
        self.write("context/tech-design.md", "错误版本")
        ok, errors, _ = self.advance("tech-design", tech_grade="light", pack=False)
        self.assertFalse(ok)
        self.assertIn("正文", str(errors))

    def test_revoked_after_dispatch_rejected_before_next_commit(self):
        cli, source = self.prepare_reference()
        flow.write_json(source, {"sources": [{"id": "SRC-design", "status": "revoked"}]})
        change = cli("source-sync", "--input", str(source))
        self.assertEqual(change["cache"]["invalidated"], 2)
        self.assertNotIn("KB-ui-0001", (self.req / "context/tech-design.md").read_text(encoding="utf-8"))
        self.assertIn("knowledge_alert", self.action())
        ok, errors, _ = self.advance("tech-design", tech_grade="light", pack=False)
        self.assertFalse(ok)
        self.assertTrue("授权" in str(errors) or "正文" in str(errors), errors)

    def test_explicit_full_revision_can_replace_knowledge_without_erasing_old_pin(self):
        self.start()
        original = self.state()["knowledge_commit"]
        self.git.knowledge_commit = "b" * 40
        with self.assertRaises(flow.FlowError):
            self.flow.revise(RID, "tech", "变更知识", refresh_knowledge=True)
        self.flow.revise(RID, "requirements", "已确认规则改版", refresh_knowledge=True)
        state = self.state()
        self.assertEqual(state["knowledge_commit"], "b" * 40)
        self.assertEqual(state["history"][-1]["previous_knowledge_commit"], original)
        self.assertEqual(state["status"], "preparing")

    def test_quality_feedback_does_not_leak_into_capture(self):
        state = {"knowledge_usage": [{"restricted": True, "delivered": 1, "omitted": 0,
                                     "feedback": [{"id": "KB-quality-0088", "result": "error"}]}]}
        data = flow.knowledge_flow.capture(state)
        self.assertEqual(data["summary"]["error"], 1)
        self.assertNotIn("KB-quality-0088", str(data))
