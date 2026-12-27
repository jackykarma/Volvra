"""知识库入口继续提供原有 Git 接口和错误类型。"""
import tempfile
import unittest

import kb


class KnowledgeGitTest(unittest.TestCase):
    def test_entry_point_exposes_same_git_objects_and_errors(self):
        import kb_git
        self.assertIs(kb.GitOps, kb_git.GitOps)
        self.assertIs(kb.KbError, kb_git.KbError)
        with tempfile.TemporaryDirectory() as root:
            with self.assertRaisesRegex(kb.KbError, "知识版本无效"):
                kb.GitOps(root).knowledge_snapshot("not-a-commit")
