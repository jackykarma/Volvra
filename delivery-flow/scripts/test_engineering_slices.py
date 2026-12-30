"""覆盖编码前的跨片分工、轮次绑定与返工边界。"""
import unittest
from copy import deepcopy
from unittest.mock import patch

import change_scope
import engineering_quality
import engineering_slices as slices
import engineering_trace as trace
import slice_plan
from test_slice_plan import behavior, integration


A, B, C = "4.1.1", "4.1.2", "4.1.3"


def item(sid, test, points, **extras):
    return dict(slice=sid, test=test, behavior="用户能看到当前视频的正确进度",
                counterexample="旧视频的回调把新视频进度改为 30 秒", clauses=list(points),
                points=points, paths=[test + ".py"], **extras)


class EngineeringSlicesTest(unittest.TestCase):
    def setUp(self):
        self.eng = dict(slice_version=1, round=0, trend=[], tdd_runs=[])
        self.state = dict(engineering=self.eng, revision=0, stage="implementation", history=[],
                          entry_clauses=[A, B, C], entry_criteria={A: {"blocking": True, "performance": {}}})
        self.plan = dict(slices=[behavior("S1", A), behavior("S2", B), behavior("S3", C)],
                         integrations=[integration("I1", ["S2", "S1"], [A, B])])
        self.plan["slices"][1].update(depends_on=["S1"], protects=[A])
        self.eng["slice_plan"] = slice_plan.build(self.state, self.plan)
        self.items = [item("S1", "open_video", {A: ["then", "forbidden", "performance"]}),
                      item("S1", "edge", {A: ["exception", "boundary"]}),
                      item("S2", "switch", {B: ["then"]}),
                      item("S2", "late", {A: ["forbidden"], B: ["then"]}, integrations=["I1"]),
                      item("S3", "duration", {C: ["then"]})]

    def check(self, planning=True):
        return trace.validate(self.state, self.items, [i["paths"][0] for i in self.items], planning=planning)

    def register(self):
        self.check()
        record = slices.register(self.state, self.items)
        self.state["history"].append(dict(result="slices-registered", sha256=change_scope.digest(record)))
        self.eng["slice_registration"] = record

    def run_test(self, name, phase="green", exit_code=0):
        self.eng["tdd_runs"].append(dict(test=name, phase=phase, round=self.eng["round"] + 1,
                                         revision=0, exit_code=exit_code))

    def test_owner_must_cover_all_points_even_when_another_slice_guards_its_rule(self):
        self.assertEqual(self.check()["integrations"], ["I1"])
        for point in ("forbidden", "performance"):
            with self.subTest(point=point), patch.dict(self.items[0], points={A: ["then"]}):
                with self.assertRaisesRegex(ValueError, point):
                    self.check()
        self.items.pop(1)
        with self.assertRaisesRegex(ValueError, "boundary.*exception"):
            self.check()

    def test_design_blockers_require_bound_owner_tests_and_cannot_be_moved(self):
        self.eng["review_evidence_version"] = 1
        self.state["review_cycle"] = {"design": {"risks": {"TR-01": {"clauses": [A, B]},
                                                            "DC-01": {"clauses": [A]}}}}
        a, b = self.items[0], self.items[2]
        for ids in ([], ["TR-01"], ["other"], ["TR-01", "TR-01"], [None], "TR-01"):
            with patch.dict(a, risk_ids=ids), self.assertRaisesRegex(ValueError, "risk_ids"):
                self.check()
        a["risk_ids"] = ["TR-01", "DC-01"]
        with self.assertRaisesRegex(ValueError, "4.1.2"):
            self.check()
        b["risk_ids"] = ["TR-01"]
        with patch.dict(self.items[3], risk_ids=["DC-01"]), self.assertRaisesRegex(ValueError, "DC-01"):
            self.check()
        with patch.dict(a, kind="visual", reason="纯界面"), self.assertRaisesRegex(ValueError, "TR-01"):
            self.check()
        self.register()
        self.check(planning=False)
        self.run_test("open_video")
        a["risk_ids"].remove("DC-01")
        self.items[1]["risk_ids"] = ["DC-01"]
        with self.assertRaisesRegex(ValueError, "改绑"):
            self.register()
        with self.assertRaisesRegex(ValueError, "不一致"):
            self.check(planning=False)

    def test_stability_finding_keeps_original_test_and_clauses_until_closed(self):
        original = deepcopy(self.items)
        name = original[0]["test"]
        issue = dict(round=1, level="blocker", stability={"category": "test", "tests": [name]})
        self.eng.update(stability_version=1, round=1, issues={"ENG-01": issue},
                        trend=[dict(revision=0, round=1, tdd=original)])
        self.check()
        self.items[0]["test"] = "unrelated"
        with self.assertRaisesRegex(ValueError, "专项复验"):
            self.check()
        issue["resolution"] = {"evidence": "原反例已核实"}
        self.check()

    def test_untouched_risk_does_not_force_retesting_on_second_round(self):
        self.eng.update(review_evidence_version=1, round=1, trend=[dict(revision=0, tdd=[])])
        self.state["review_cycle"] = {"design": {"risks": {"TR-01": {"clauses": [A]}}}}
        self.items = self.items[-1:]
        self.assertEqual(self.check()["slices"], ["S3"])

    def test_first_integration_only_when_last_participant_available(self):
        row = self.items[3]
        for values in (dict(slice="S1"), dict(integrations=["I1", "I1"]), dict(integrations=["I8"]),
                       dict(clauses=[B], points={B: ["then"]}), dict(slice="S3")):
            with self.subTest(values=values), patch.dict(row, values), self.assertRaises(ValueError):
                self.check()
        self.items.remove(row)
        with self.assertRaisesRegex(ValueError, "缺联测 I1"):
            self.check()

    def test_bad_types_exceptions_and_out_of_scope_tests_rejected_before_registration(self):
        for value in (dict(slice=[]), dict(slice="S3"), dict(kind="skip"), dict(kind="visual"),
                      dict(points={}), dict(points={A: ["then", "then"]}), dict(points={A: [[]]}),
                      dict(points={A: ["maybe"]}), dict(kind="regression")):
            with self.subTest(value=value), patch.dict(self.items[0], value), self.assertRaises(ValueError):
                self.check()

    def test_preparation_does_not_substitute_for_behavior(self):
        setup = dict(behavior("S4"), kind="prerequisite")
        self.plan["slices"].insert(0, setup)
        self.plan["slices"][1]["depends_on"] = ["S4"]
        self.eng["slice_plan"] = slice_plan.build(self.state, self.plan)
        with self.assertRaisesRegex(ValueError, "S4 无测试"):
            self.check()
        self.items.append(item("S4", "migrate", {A: ["then"]}))
        self.check()
        with patch.dict(self.items[-1], clauses=[C], points={C: ["then"]}), self.assertRaises(ValueError):
            self.check()

    def test_capture_checks_round_test_phase_and_prior_progress(self):
        self.register()
        before = lambda name, phase: slices.before_capture(self.state, name, phase)
        before("open_video", "red")
        with self.assertRaisesRegex(ValueError, "尚未登记"):
            before("another", "red")
        with self.assertRaisesRegex(ValueError, "baseline"):
            before("switch", "baseline")
        self.run_test("open_video")
        with self.assertRaisesRegex(ValueError, "S1"):
            before("switch", "red")
        self.run_test("edge")
        before("switch", "red")
        self.run_test("edge", exit_code=1)
        with self.assertRaisesRegex(ValueError, "S1"):
            before("switch", "red")
        self.eng["round"] += 1
        with self.assertRaisesRegex(ValueError, "register"):
            before("open_video", "red")

    def test_draft_has_estimates_but_test_identity_and_submitted_diff_are_checked(self):
        with self.assertRaisesRegex(ValueError, "register"):
            self.check(False)
        self.register()
        self.items[0]["paths"] = ["actual.py"]
        self.check(False)
        with patch.dict(self.items[0], behavior="自动播放"), self.assertRaisesRegex(ValueError, "登记"):
            self.check(False)
        self.eng["slice_registration"]["tests"]["open_video"]["behavior"] = "自动播放"
        with self.assertRaisesRegex(ValueError, "最近登记"):
            self.check(False)

    def test_fix_rechecks_related_slices_only_and_cannot_reuse_the_last_registration(self):
        self.register()
        self.eng["trend"].append(dict(revision=0, tdd=deepcopy(self.items)))
        self.eng["round"] = 1
        self.state["stage"] = "fix"
        self.items = self.items[:2]
        with self.assertRaisesRegex(ValueError, "I1"):
            self.check()
        self.items.append(item("S1", "guard", {A: ["then"], B: ["then"]},
                               kind="regression", integrations=["I1"]))
        self.assertEqual(self.check()["slices"], ["S1"])
        with self.assertRaisesRegex(ValueError, "register"):
            self.check(False)
        self.register()
        self.check(False)
        self.items = [item("S3", "duration", {C: ["then"]})]
        self.assertEqual(self.check()["integrations"], [])

    def test_design_review_checks_every_slice_and_joint_case(self):
        notes = dict(S1="首帧可回退", S2="独立切换", S3="时长可核实")
        with self.assertRaisesRegex(ValueError, "I1"):
            slices.review(self.state, dict(slice_review=notes), bool)
        notes["I1"] = "释放旧回调后画面不动"
        slices.review(self.state, dict(slice_review=notes), bool)

    def test_fix_in_new_file_needs_original_owner_and_other_linked_scenarios(self):
        self.plan["integrations"].append(integration("I2", ["S1", "S3"], [A, C]))
        self.eng["slice_plan"] = slice_plan.build(self.state, self.plan)
        self.eng.update(round=1, trend=[dict(revision=0, tdd=self.items)])
        bug = dict(history=[dict(revision=0)], status="open", cases=["TC-08"])
        self.state.update(stage="fix", status="running", quality=dict(defects={"BUG-2": bug}),
                          evidence=dict(plan=dict(cases=[dict(id="TC-08", clauses=[A])])))
        row = item("S2", "new_guard", {A: ["then"], B: ["then"]}, integrations=["I1"])
        fix = dict(id="BUG-2", regression="new_guard")
        with self.assertRaisesRegex(ValueError, "BUG-2"):
            engineering_quality.preview_trace(None, self.state, dict(tdd=[row]))
        with self.assertRaisesRegex(ValueError, "S1.*4.1.1.*I2"):
            engineering_quality.preview_trace(None, self.state, dict(tdd=[row], fixes=[fix]))
        with self.assertRaisesRegex(ValueError, "S1.*4.1.1.*I2"):
            trace.validate(self.state, [row], row["paths"], fixes=[fix])

    def test_later_slice_regression_baseline_must_precede_first_fix(self):
        self.items[3]["kind"] = "regression"
        self.register()
        with self.assertRaisesRegex(ValueError, "回归基线 late"):
            slices.before_capture(self.state, "open_video", "green")
        slices.before_capture(self.state, "late", "baseline")
        self.run_test("late", "baseline")
        slices.before_capture(self.state, "open_video", "green")
        with self.assertRaisesRegex(ValueError, "S1"):
            slices.before_capture(self.state, "switch", "red")
