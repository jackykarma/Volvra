"""按原始条款、提交差异和同轮测试交叉核对首版实现。"""
import json
import sys
import unittest
from copy import deepcopy
from unittest.mock import patch

from test_flow import C1, C2, RID, FlowCase, flow
from test_engineering_tdd import seed_tdd


def slice_for(test="test_keep", clause="4.1.1", path="cleaner.py"):
    return dict(test=test, behavior="未到期的原件可重新打开", clauses=[clause], paths=[path],
                counterexample="删除 29 天时按拍摄时间清理会误删")


class TraceTest(unittest.TestCase):
    def setUp(self):
        self.state = flow.Flow.initial_state(RID, True)
        self.state.update(stage="implementation", status="running", delivery_base=C1,
                          entry_clauses=["4.1.1", "4.1.2"], entry_criteria={"4.1.2": {"blocking": True}})
        self.items = [slice_for(), slice_for("test_restore", "4.1.2", "restore.py")]
        self.items[1].update(behavior="恢复后原件可用", counterexample="清理沿用扫描结果误删已恢复原件")
        self.changed = ["cleaner.py", "restore.py", "workspace/ignored", ".volvra/knowledge/index.md"]

    def check(self):
        flow.engineering_trace.validate(self.state, self.items, self.changed)

    def test_collects_both_missing_directions_before_submission(self):
        self.check()
        self.items.pop()
        with self.assertRaisesRegex(ValueError, r"4\.1\.2.*restore.py"):
            self.check()

    def test_rejects_bogus_references_and_empty_counterexamples(self):
        for key, value in (("paths", ["other.py"]), ("paths", ["../cleaner.py"]),
                           ("paths", ["workspace/ignored"]), ("paths", [["cleaner.py"]]),
                           ("clauses", ["4.1.1", "4.1.1"]), ("clauses", ["4.4.4"]),
                           ("counterexample", "待补充"), ("counterexample", self.items[0]["behavior"]),
                           ("test", "test_restore")):
            with self.subTest(key=key, value=value), self.assertRaises(ValueError):
                with patch.dict(self.items[0], {key: value}):
                    self.check()

    def test_plan_has_no_git_requirement_but_final_diff_cannot_be_unknown(self):
        flow.engineering_trace.validate(self.state, self.items, planning=True)
        with self.assertRaises(ValueError):
            flow.engineering_trace.validate(self.state, self.items, None)
        with self.assertRaises(ValueError):
            flow.engineering_trace.validate(self.state, [], planning=True)

    def test_delta_retains_affected_rules_and_revision_resets_full_coverage(self):
        self.state["engineering"]["trend"].append(dict(revision=0, round=1, commit=C1, tdd=deepcopy(self.items)))
        self.state["build_commit"] = C1
        self.items.pop()
        self.changed = ["cleaner.py"]
        self.check()
        self.changed = ["restore.py"]
        self.items[0]["paths"] = self.changed
        with self.assertRaisesRegex(ValueError, "4.1.2"):
            self.check()
        self.state["revision"] = 1
        self.state["build_commit"] = None
        with self.assertRaisesRegex(ValueError, "4.1.2"):
            self.check()

    def test_context_uses_latest_decision_and_does_not_show_private_qa(self):
        self.state["technical_decisions"] = {"decisions": [dict(
            id="TD-001", spec_refs=["4.1.1"], revisions=[dict(spec_refs=["prd.md §4.1.2"])])]}
        self.state["evidence"]["plan"] = {"cases": [dict(id="TC-99", clauses=["4.1.2"])]}
        context = flow.engineering_trace.context(self.state)
        self.assertEqual(context["decisions"], {"TD-001": ["4.1.2"]})
        self.assertNotIn("TC-99", str(context))
        self.assertEqual(context["blocking"], ["4.1.2"])
        with self.assertRaisesRegex(ValueError, "TD-002"):
            flow.engineering_trace.check_design(self.state, [dict(id="TD-002", spec_refs=["失效条款 4.5.6"])])

    def test_switching_the_two_rules_between_changed_files_loses_both_guards(self):
        self.state["engineering"]["trend"].append(dict(revision=0, round=1, commit=C1, tdd=deepcopy(self.items)))
        self.items[0]["paths"], self.items[1]["paths"] = self.items[1]["paths"], self.items[0]["paths"]
        with self.assertRaisesRegex(ValueError, r"cleaner.py.*4\.1\.1.*restore.py.*4\.1\.2"):
            self.check()

    def test_regression_for_original_bug_cannot_be_attached_to_an_unrelated_clause(self):
        self.state["quality"]["defects"]["BUG-1"] = dict(cases=["TC-01"], history=[dict(revision=0)])
        self.state["evidence"]["plan"] = {"cases": [dict(id="TC-01", clauses=["4.1.2"])]}
        with self.assertRaisesRegex(ValueError, "BUG-1.*test_keep"):
            flow.engineering_trace.validate(self.state, self.items, self.changed,
                                            fixes=[dict(id="BUG-1", regression="test_keep")])
        flow.engineering_trace.validate(self.state, self.items, self.changed,
                                        fixes=[dict(id="BUG-1", regression="test_restore")])
        self.state["quality"]["reproduction"] = {"clause_ids": ["4.1.1"]}
        with self.assertRaisesRegex(ValueError, "BUG-1.*test_restore"):
            flow.engineering_trace.validate(self.state, self.items, self.changed,
                                            fixes=[dict(id="BUG-1", regression="test_restore")])

    def test_preview_rejects_stale_drafts_and_missing_fix_before_reading_logs(self):
        draft = {"commit": C2, "tdd": self.items}
        self.state["stage"] = "fix"
        self.state["quality"]["defects"]["BUG-1"] = {"status": "open"}
        with self.assertRaisesRegex(ValueError, "修订号"):
            flow.engineering_quality.preview_trace(None, self.state, dict(draft, revision=1))
        with self.assertRaisesRegex(ValueError, "BUG-1"):
            flow.engineering_quality.preview_trace(None, self.state, draft, head=C2)

    def test_matrix_reaches_authors_and_reviewers_but_old_tasks_keep_their_inputs(self):
        self.state["flags"]["has_ui"] = False
        for stage in ("implementation", "fix", "engineering-review"):
            self.state["stage"] = stage
            instance = flow.Flow(".", flow.load_json(flow.DEFAULT_CONFIG), None)
            self.assertIn("requirement-coverage.json", instance.inputs(self.state))
        del self.state["engineering"]["trace_version"]
        self.assertNotIn("requirement-coverage.json", instance.inputs(self.state))

    def test_old_projects_do_not_opt_in_on_revision(self):
        del self.state["engineering"]["trace_version"]
        self.assertFalse(flow.engineering_trace.enabled(self.state))


class TraceJourney(FlowCase):
    def test_previews_and_formal_gate_share_real_git_diff_and_tdd_logs(self):
        self.init_project()
        self.start()
        for stage in ("tech-design", "test-planning", "test-case-review"):
            extra = {"tech_grade": "light"} if stage == "tech-design" else {}
            ok, errors, _ = self.advance(stage, **extra)
            self.assertTrue(ok, errors)
        state = self.state()
        state.update(entry_clauses=["4.1.1", "4.1.2"])
        self.flow.save_state(RID, state)
        self.assertEqual(self.action()["engineering"]["trace"]["required"], state["entry_clauses"])
        plan = self.req / "draft.json"
        def cli(*args):
            return json.loads(self.run_command(sys.executable, flow.SCRIPT_DIR / "flow.py", "trace", RID, *args))

        row = slice_for(path="retention.py")
        row["clauses"].append("4.1.2")
        flow.write_json(plan, {"tdd": [row]})
        self.assertTrue(cli("--plan", str(plan))["ok"])
        self.assertEqual(state, self.state())
        head = self.commit_implementation()
        receipt = dict(stage="implementation", commit=head)
        seed_tdd(self.req, state, receipt)
        item = receipt["tdd"][0]
        item.update(paths=row["paths"], counterexample=row["counterexample"], clauses=["4.1.1"])
        self.flow.save_state(RID, state)
        ok, errors, _ = self.advance("implementation", commit=head, tdd=receipt["tdd"])
        self.assertFalse(ok)
        self.assertIn("4.1.2", str(errors))
        self.assertEqual(self.state()["engineering"]["trend"], [])
        item["clauses"] = row["clauses"]
        flow.write_json(plan, receipt)
        before = self.state()
        self.assertTrue(cli("--check", str(plan))["ok"])
        self.assertEqual(before, self.state())
        ok, errors, _ = self.advance("implementation", commit=head, tdd=receipt["tdd"])
        self.assertTrue(ok, errors)
        report = cli()
        self.assertEqual(report["files"]["retention.py"], ["4.1.1", "4.1.2"])
        self.assertEqual(report["clauses"]["4.1.1"]["tests"][0]["commit"], head)
        self.assertNotIn("TC-01", str(report))
        self.assertTrue(self.advance("engineering-review", commit=head)[0])
        for kind, command in self.state()["engineering"]["commands"].items():
            self.flow.engineering_check(RID, kind, "local", command)
        self.assertTrue(self.advance("build-check", commit=head)[0])
        self.assertTrue(self.advance("verification", commit=head)[0])
        case = cli()["clauses"]["4.1.1"]["qa"][0]
        self.assertEqual((case["id"], case["status"]), ("TC-01", "passed"))
        self.assertTrue(case["latest"])
