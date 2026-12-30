"""分层建议不放宽实测要求。工程原件只能在独立审查之后由 QA 按本版索引复核。"""
import io
import json
from contextlib import redirect_stdout
from copy import deepcopy
from unittest.mock import patch

import qa_evidence as qa
import quality_layers as layers
import quality_tasks
import tdd_records
from test_flow import C1, C2, GUARDS, HAPPY, RID, SPECIALISTS, FlowCase


class LayerPlan(FlowCase):
    def setUp(self):
        super().setUp()
        self.state_data = dict(engineering={"efficiency_version": 1}, flags={"has_ui": False},
                               quality={"defects": {}}, evidence={}, mode="auto", completed=["tech-design"],
                               design_guards={}, technical_decisions={"assessments": [{"design_guards": GUARDS}],
                                                                     "decisions": []})

    def read(self, marker):
        plan = HAPPY["test-planning"][qa.PLAN].replace("- 优先级：P0", "- 优先级：P1" + marker)
        self.write(qa.PLAN, plan)
        self.state_data["evidence"]["plan"] = qa.plan(self.req, self.state_data, ["4.1.1", "4.1.2"])
        return self.state_data["evidence"]["plan"]

    def test_preflight_groups_and_warns_without_removing_attachments(self):
        tags = ["data", "api", "interaction,data", "device", "api,ui", "motion", "data"]
        plan = "".join(f"### TC-{i} 测试\n- 追溯：4.1.1\n- 取证：{tag}\n" for i, tag in enumerate(tags, 1))
        self.write(qa.PLAN, plan + "- 优先级：P0\n- 测试层：unit\n")
        with patch("android_device.Device") as device, redirect_stdout(io.StringIO()) as out:
            self.assertEqual(qa.main(["--plan", str(self.req / qa.PLAN), "--layers"]), 1)
        device.assert_not_called()
        result = json.loads(out.getvalue())
        info = result["layers"]
        self.assertEqual(info["counts"], {"unit": 1, "integration": 2, "ui": 3, "device": 1})
        self.assertEqual(info["downshift"], {"TC-1": "unit", "TC-2": "integration"})
        self.assertEqual(info["gaps"], {"TC-7": {"declared": "unit", "required": "integration"}})
        self.assertEqual(info["engineering_combinations"], {"unit": ["TC-3", "TC-7"], "integration": ["TC-5"]})
        self.assertEqual(result["requires"]["recording"], 2)
        self.assertEqual(result["requires"]["readback"], 6)

    def test_markers_are_optional_and_old_plans_are_unchanged(self):
        self.assertNotIn("layers", self.read(""))
        old = deepcopy(self.state_data)
        marked = self.read("\n- 测试层：device")
        self.assertEqual(marked["layers"], {"TC-01": "device"})
        self.assertEqual(marked["cases"], old["evidence"]["plan"]["cases"])
        self.assertEqual(qa.feasibility(self.state_data)["layers"]["downshift"], {"TC-01": "unit"})
        for note in ("无", "", "unit\n- 测试层：integration"):
            with self.subTest(note=note), self.assertRaisesRegex(ValueError, "测试层"):
                self.read("\n- 测试层：" + note)
        self.state_data["engineering"].clear()
        self.assertNotIn("layers", self.read("\n- 测试层：老项目自定义"))
        self.assertNotIn("layers", qa.feasibility(self.state_data))

    def test_formal_plan_rechecks_smoke_and_risk_after_mapping(self):
        self.read("\n- 测试层：unit")
        state = self.state_data
        quality_tasks.plan(state, {"specialists": SPECIALISTS})
        for data in (dict(impact_map={"smoke": ["TC-01"]}),
                     dict(impact_map={"modules": {"profile": {"cases": ["TC-01"], "risks": ["identity"]}}}),
                     dict(entry_criteria={"4.1.1": {"blocking": True}})):
            with self.subTest(data=data), self.assertRaisesRegex(ValueError, "TC-01"):
                quality_tasks.plan(dict(state, **data), {"specialists": SPECIALISTS})

    def test_required_interface_device_and_ui_remain_in_their_own_layers(self):
        plan = self.read("")
        cases = [
            dict(tags=["ui", "data"]), dict(tags=["data"], integration="I1"),
            dict(tags=["data"], performance={"environment": "physical"}), dict(tags=["device"]),
            dict(tags=["api", "interaction"]), dict(tags=["data"]), dict(tags=["data"]),
            dict(tags=["data"], performance={"environment": "emulator"}),
        ]
        plan["cases"] = [dict(c, id=f"TC-{i}", clauses=["4.1.1"]) for i, c in enumerate(cases, 1)]
        self.state_data.update(entry_criteria={"4.1.1": {"blocking": True}}, test_policies=[
            dict(scope="麦克风", cases=["TC-6"], defects=[], rule="physical-only"),
            dict(scope="耳机", cases=["TC-7"], defects=[], rule="defer")])
        info = layers.summary(self.state_data)
        self.assertEqual(info["recommended"], dict(unit=[], integration=["TC-2", "TC-7"],
                                                   ui=["TC-1", "TC-5"], device=["TC-3", "TC-4", "TC-6", "TC-8"]))
        self.assertEqual(info["physical_only"], ["TC-3", "TC-6"])
        self.assertEqual(info["deferred"], ["TC-7"])
        self.assertEqual(info["downshift"], {})
        self.assertEqual(info["engineering_combinations"], dict(unit=["TC-1"], integration=["TC-2", "TC-5"]))


class SharedEvidence(FlowCase):
    def setUp(self):
        super().setUp()
        self.write(qa.PLAN, HAPPY["test-planning"][qa.PLAN])
        item = dict(test="test_expiry", layer="unit", paths=["retention.py"], clauses=["4.1.1"],
                    counterexample="作者判断不应派发")
        case = dict(id="TC-01", priority="P1", tags=["data"], clauses=["4.1.1"], requires=["log", "readback"])
        smoke = dict(case, id="TC-02")
        plan = dict(cases=[case, smoke], specialists=SPECIALISTS, sha256=qa.digest(self.req / qa.PLAN))
        modules = {"retention": {"paths": ["retention.py"], "cases": ["TC-01", "TC-02"]}}
        self.eng = dict(efficiency_version=1, round=0, authors=["dev"])
        self.s = dict(requirement_id=RID, stage="implementation", revision=1, build_commit=C1, status="running",
                      history=[], completed=["build-check"], evidence=dict(plan=plan, runs={}), engineering=self.eng,
                      flags=dict(existing_code=True, has_ui=False), delivery_version=6, quality=dict(defects={}),
                      impact_map=dict(modules=modules, smoke=["TC-02"]))
        self.run_data = tdd_records.record(self.req, self.s, "verify", item["test"], ["runner", item["test"]],
                                           C1, b"test_expiry ... ok\n", 0)
        binding = dict(commit=C1, round=1, revision=1)
        self.eng.update(round=1, reviews=[dict(binding, executor="eng-review", verdict="pass")],
                        trend=[dict(binding, checked=True, tdd=[item])])
        self.s["stage"] = "verification"
        self.ref = dict(number=1, case="TC-01", sha256=self.run_data["sha256"],
                        basis="核实到期前一天的用例确实断言未删除，并对照同版清理条件")

    def tasks(self):
        action = dict(stage="verification", quality={}, inputs=["prd.md"], artifacts=[])
        quality_tasks.dispatch(self.req, action, self.s)
        return action["quality"]["tasks"]

    def submit(self, name, **fields):
        self.write(quality_tasks.definitions(self.s)[name]["artifact"], "核对版本 " + C1)
        task = self.tasks()[name]
        receipt = dict(task["binding"], result="passed", isolation="isolated", executor="qa-" + name, summary="核实两侧边界")
        self.write(task["receipt"], json.dumps(dict(receipt, **fields)))
        return self.tasks()[name]

    def test_no_early_handoff_or_author_conclusions_and_no_duplicate_logs(self):
        self.assertNotIn("engineering_evidence", str(self.tasks()))
        self.assertEqual(self.submit("review")["status"], "done")
        with patch("tdd_records.read", side_effect=AssertionError("派发时不应重读日志")):
            tasks = self.tasks()
        for name, row in tasks.items():
            if name != "regression":
                self.assertNotIn("engineering_evidence", row)
        offer, = tasks["regression"]["engineering_evidence"]
        self.assertEqual(offer, dict(test="test_expiry", number=1, log=self.run_data["log"],
                                     sha256=self.run_data["sha256"], cases=["TC-01"], layer="unit"))
        self.assertNotIn("作者判断", str(tasks))
        self.assertEqual(self.submit("regression", engineering_refs=[self.ref])["status"], "done")
        self.assertIn("engineering_evidence", self.tasks()["acceptance"])
        accepted = self.submit("acceptance", engineering_refs=[self.ref])
        self.assertEqual(accepted["engineering_refs"], [self.ref])
        self.assertNotIn("engineering_evidence", accepted)
        self.assertEqual(self.s["evidence"]["runs"], {})
        with self.assertRaisesRegex(ValueError, "缺少当前构建的执行记录"):
            qa.validate(self.req, self.s, "verification")

    def test_log_changes_and_invalid_references_invalidate_task(self):
        self.assertEqual(self.submit("review", engineering_refs=[self.ref])["status"], "invalid")
        self.submit("review")
        for change in (dict(case="TC-02"), dict(number=0), dict(number=True), dict(sha256="bad"),
                       dict(basis="未核查"), dict(unrelated=True)):
            with self.subTest(change=change):
                task = self.submit("regression", engineering_refs=[dict(self.ref, **change)])
                self.assertEqual(task["status"], "invalid")
        self.assertEqual(self.submit("regression", engineering_refs=[self.ref, self.ref])["status"], "invalid")
        for actor in (" dev ", "eng-review"):
            self.assertEqual(self.submit("regression", executor=actor, engineering_refs=[self.ref])["status"], "invalid")
        self.assertEqual(self.submit("regression", engineering_refs=[self.ref])["status"], "done")
        self.write(self.run_data["log"], "试图更换日志")
        self.assertIn("日志", self.tasks()["regression"]["error"])
        self.assertEqual(self.tasks()["acceptance"]["status"], "waiting")

    def test_requires_same_reviewed_current_stable_final_run(self):
        review = dict(result="passed", executor="qa")
        self.assertTrue(layers.candidates(self.s, review))
        for field, patch_values in (("eng", [dict(round=2), dict(efficiency_version=0), dict(concurrency=True)]),
                                    ("review", [dict(verdict="fail"), dict(commit=C2)]),
                                    ("trend", [dict(checked=False), dict(revision=2), dict(reused={"test_expiry": {}})]),
                                    ("test", [dict(layer=None), dict(layer="ui"), dict(risk_ids=["DC-01"]),
                                              dict(instability={"passed": 1}), dict(integrations=["I1"]),
                                              dict(clauses=["4.1.2"]), dict(paths=["missing.py"])]),
                                    ("run", [dict(commit=C2), dict(revision=2), dict(round=2), dict(phase="green"),
                                             dict(exit_code=1), dict(timed_out=True), dict(unverified=True)])):
            for change in patch_values:
                state = deepcopy(self.s)
                eng = state["engineering"]
                row = dict(eng=eng, review=eng["reviews"][0], trend=eng["trend"][0],
                           test=eng["trend"][0]["tdd"][0], run=eng["tdd_runs"][0])[field]
                row.update(change)
                with self.subTest(field=field, change=change):
                    self.assertEqual(layers.candidates(state, review), [])
        self.assertEqual(layers.candidates(self.s, dict(review, result="failed")), [])
        self.assertEqual(layers.candidates(self.s, dict(review, executor="dev")), [])
        self.eng["tdd_runs"].append(dict(self.run_data, exit_code=1, phase="diagnostic"))
        self.assertEqual(layers.candidates(self.s, review), [])

    def test_api_requires_matching_integration_layer(self):
        review = dict(result="passed", executor="qa")
        plan = self.s["evidence"]["plan"]
        plan["cases"][0]["tags"] = ["api"]
        self.assertFalse(layers.candidates(self.s, review))
        self.eng["trend"][-1]["tdd"][0]["layer"] = "integration"
        self.assertTrue(layers.candidates(self.s, review))
        plan["layers"] = {"TC-01": "device"}
        self.assertFalse(layers.candidates(self.s, review))

    def test_no_sharing_for_protected_and_restricted_cases(self):
        review = dict(result="passed", executor="qa")
        for data in (dict(quality={"defects": {"D-1": dict(status="open", cases=["TC-01"])}}),
                     dict(entry_criteria={"4.1.1": {"blocking": True}}),
                     dict(case_assets={"TC-01": {"restricted": True}}), dict(regression_cases=["TC-01"]),
                     dict(test_policies=[dict(scope="设备", rule="defer", cases=["TC-01"], defects=[])]),
                     dict(impact_map={})):
            with self.subTest(data=data):
                self.assertEqual(layers.candidates(dict(self.s, **data), review), [])
        for change in (dict(tags=["data", "interaction"]), dict(tags=["device"]), dict(integration="I1"),
                       dict(red_lines=["R01"]), dict(priority="P0"), dict(decisions=["TD-001"]),
                       dict(performance={"environment": "host"})):
            state = deepcopy(self.s)
            state["evidence"]["plan"]["cases"][0].update(change)
            with self.subTest(change=change):
                self.assertEqual(layers.candidates(state, review), [])
