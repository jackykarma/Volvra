"""用真实仓库验证 Git 检查和临时项目隔离。"""
import subprocess
from unittest.mock import patch

from test_flow import FlowCase, flow


class GitOpsTest(FlowCase):
    def test_flow_reexports_git_and_command_errors(self):
        import flow_git
        self.assertIs(flow.GitOps, flow_git.GitOps)
        self.assertIs(flow.FlowError, flow_git.FlowError)

    def test_engineering_checks_branch_and_commit_together_and_rechecks_changes(self):
        head = self.init_project()
        state = {"requirement_id": "sample"}
        branch = "artifact/sample"
        self.git.ensure_branch(branch)
        with patch.object(subprocess, "run", wraps=subprocess.run) as run:
            self.assertEqual(flow.engineering_quality.checked_head(state, self.git), head)
            self.assertEqual(run.call_count, 2)
        self.run_command("git", "switch", "--detach")
        with self.assertRaises(flow.engineering_quality.BranchError):
            flow.engineering_quality.checked_head(state, self.git)
        self.run_command("git", "switch", branch)
        pending = self.root / "待提交.txt"
        pending.write_bytes(b"untracked")
        with self.assertRaisesRegex(ValueError, "未提交"):
            self.git.clean_head(branch)
        self.assertEqual(self.git.clean_head(tracked_only=True), head)
        self.run_command("git", "add", pending.name)
        with self.assertRaisesRegex(ValueError, "未提交"):
            self.git.clean_head(tracked_only=True)

    def test_clean_head_compares_other_refs_and_handles_detached_head(self):
        head = self.init_project()
        self.run_command("git", "branch", "other")
        self.assertEqual(self.git.clean_head("other"), head)
        self.run_command("git", "branch", "-f", "other", "HEAD^")
        with self.assertRaisesRegex(ValueError, "指向不同"):
            self.git.clean_head("other")
        with self.assertRaisesRegex(ValueError, "无法确定"):
            self.git.clean_head("missing")
        self.run_command("git", "switch", "--detach", "other")
        self.assertIsNone(self.git.current_branch())
        self.assertEqual(self.git.clean_head("other"), self.run_command("git", "rev-parse", "HEAD"))

    def test_unborn_head_cannot_pass_clean_check(self):
        self.run_command("git", "init", "--quiet")
        with self.assertRaisesRegex(ValueError, "无法确定"):
            flow.GitOps(self.root).clean_head(tracked_only=True)

    def test_tree_object_is_not_a_valid_head(self):
        self.init_project()
        tree = self.run_command("git", "rev-parse", "HEAD^{tree}")
        (self.root / ".git" / "HEAD").write_text(tree + "\n", encoding="ascii")
        with self.assertRaisesRegex(ValueError, "无法确定"):
            self.git.clean_head()

    def test_repeated_setup_uses_independent_git_objects_index_and_refs(self):
        head = self.init_project()
        self.run_command("git", "branch", "private")
        (self.root / "local").write_bytes(b"private changes")
        self.run_command("git", "add", "local")
        oid = self.run_command("git", "rev-parse", ":local")
        other = FlowCase()
        other.setUp()
        self.addCleanup(other.tearDown)
        with patch.object(subprocess, "run", wraps=subprocess.run) as run:
            self.assertEqual(other.init_project(), head)
            self.assertEqual(run.call_count, 0)
        self.assertEqual(other.run_command("git", "branch", "--list", "private"), "")
        self.assertEqual(other.git.clean_head(), head)
        lookup = subprocess.run(["git", "cat-file", "-e", oid], cwd=other.root, capture_output=True)
        self.assertNotEqual(lookup.returncode, 0)
        self.assertEqual(other.run_command("git", "rev-list", "--count", "HEAD"), "2")
        base = other.run_command("git", "rev-parse", "HEAD^")
        profile = other.run_command("git", "show", f"HEAD:{flow.KNOWLEDGE_DIR}/profile.md")
        self.assertIn(f"base_commit: {base}", profile)
