"""分片评审基于已提交代码，整版交接仍须核对干净工作区。"""
from test_flow import RID, FlowCase, flow


class SliceReviewTest(FlowCase):
    def setUp(self):
        super().setUp()
        self.base = self.init_project()
        self.start()
        mapping = {"smoke": ["TC-01"], "modules": {
            "retention": {"paths": ["expiry.py"], "risks": ["boundary"], "cases": ["TC-01"]},
            "label": {"paths": ["label.py"]}}}
        for stage, fields in [("tech-design", {"tech_grade": "light"}),
                              ("test-planning", {"impact_map": mapping}),
                              ("test-case-review", {"impact_sha256": flow.change_scope.digest(mapping)})]:
            ok, errors, _ = self.advance(stage, **fields)
            self.assertTrue(ok, errors)

    def commit(self, path, code):
        (self.root / path).write_text(code, encoding="utf-8")
        self.run_command("git", "add", "--", path)
        self.run_command("git", "-c", "user.name=FlowTest", "-c", "user.email=test@example.invalid",
                         "-c", "commit.gpgsign=false", "commit", "--quiet", "-m",
                         f"test: 验证分片复核\n\n修改点：\n- 改动测试项目的 {path}")
        return self.git.head_commit()

    def review(self, head, verdict="pass"):
        self.flow.module_check(RID, dict(module="retention", author="dev", executor="reviewer",
                                         isolation="isolated", commit=head, test="expiry_window",
                                         counterexample="保留第 29 天的项目", observation="测试结果已记录", verdict=verdict))

    def test_first_delivery_needs_changes(self):
        ok, errors, _ = self.advance("implementation", commit=self.base)
        self.assertFalse(ok)
        self.assertIn("没有实现差异", str(errors))

    def test_pending_work_does_not_prevent_independent_review(self):
        first = self.commit("expiry.py", "days = 30")
        (self.root / "label.py").touch()
        self.review(first)
        self.assertFalse(self.advance("implementation", commit=first)[0])
        self.commit("label.py", "name = 'title'")
        self.assertEqual(self.action()["delivery"]["pending_checks"], [])
        self.commit("expiry.py", "days = 32")
        self.assertEqual(self.action()["delivery"]["pending_checks"], ["retention"])

    def test_late_result_only_survives_unrelated_commits(self):
        first = self.commit("expiry.py", "days = 30")
        self.commit("label.py", "name = 'title'")
        self.review(first)
        self.assertEqual(self.action()["delivery"]["pending_checks"], [])
        self.commit("expiry.py", "days = 31")
        with self.assertRaisesRegex(flow.FlowError, "重新核对"):
            self.review(first)

    def test_failure_cannot_be_overwritten_by_relabeling(self):
        head = self.commit("expiry.py", "days = 31")
        self.review(head, "fail")
        with self.assertRaisesRegex(flow.FlowError, "修复"):
            self.review(head)
        other = self.commit("label.py", "name = 'title'")
        with self.assertRaisesRegex(flow.FlowError, "修复"):
            self.review(other)
        self.review(self.commit("expiry.py", "days = 30"))
        self.assertFalse(self.action()["delivery"]["pending_checks"])

    def test_failed_optional_check_needs_resolution(self):
        head = self.commit("label.py", "caption = ''")
        row = dict(module="label", author="dev", executor="reviewer", isolation="isolated", commit=head,
                   test="caption", counterexample="标题不得为空", observation="未核查", verdict="pass")
        with self.assertRaisesRegex(flow.FlowError, "实测"):
            self.flow.module_check(RID, row)
        self.flow.module_check(RID, dict(row, observation="显示空标题", verdict="fail"))
        self.assertIn("label", self.action()["delivery"]["pending_checks"])
        self.assertFalse(self.advance("implementation", commit=head)[0])
