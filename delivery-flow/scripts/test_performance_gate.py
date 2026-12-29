"""固定测量条件，以隔离脚本模拟不同取证结果，不连接设备。"""
import json
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest

import entry_protocol
import performance_gate
import qa_evidence
import routing
from test_fixtures import isolate_host
from test_routing import facts


class PerformanceTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.req = self.root / "workspace/REQ-1"
        isolate_host(self, self.req)
        self.plan = self.req / qa_evidence.PLAN
        self.plan.parent.mkdir(parents=True)
        self.script = self.root / "measure.py"
        self.spec = dict(metric="startup", unit="ms", op="<=", target=500, environment="host", samples=2)
        self.values = dict(metric="startup", unit="ms", baseline_build="a" * 40, build="b" * 40,
                           baseline=[1400, 1560], candidate=[420, 500])
        self.state = {"requirement_id": "REQ-1", "revision": 1, "build_commit": self.values["build"],
                      "stage": "verification", "status": "running", "flags": {"has_ui": False},
                      "case_assets": {"TC-1": {"scripts": ["measure.py"]}},
                      "routing": {"performance": {"readiness": "blocked"}, "existing_code": True,
                                  "baseline_commit": self.values["baseline_build"]},
                      "evidence": {"runs": {}}}
        self.configure()

    def configure(self, tag="data", **updates):
        spec = json.dumps({**self.spec, **updates})
        self.plan.write_text(f"### TC-1 首屏\n- 追溯：1.1.1\n- 取证：{tag}\n- 性能：{spec}\n", encoding="utf-8")
        self.state["evidence"]["plan"] = qa_evidence.plan(self.req, self.state, ["1.1.1"])

    def collect(self, **opts):
        return qa_evidence.collect(self.req, self.state, "TC-1", build=self.values["build"],
                                   environment="专用测试环境", summary="核对首屏", **opts)

    def measure(self, **changes):
        result = dict(expected=True, actual=True, performance={**self.values, **changes})
        self.script.write_text("import os, pathlib\n"
                               "out = pathlib.Path(os.environ['VOLVRA_EVIDENCE_DIR'])/'readback.json'\n"
                               f"out.write_text({json.dumps(result)!r}, encoding='utf-8')", encoding="utf-8")
        return self.collect(command=[sys.executable, str(self.script)])

    def release(self):
        performance_gate.check_release(self.req, self.state, qa_evidence.manifest(self.req, self.state))

    def test_routing_preserves_grade_and_reuse_and_highlights_missing_env(self):
        request = facts(changes=["performance"], performance=dict(readiness="blocked", reason="仅有模拟器"))
        route = routing.triage(self.root, request)["routing"]
        self.assertEqual(("standard", "reuse", "brief"),
                         (route["minimum_tech_grade"], route["ui_scope"], route["entry_profile"]))
        self.assertIn("ux-design", route["omitted"])
        summary = entry_protocol.summary({"routing": route, "quality": {}})
        self.assertIn("性能未验证", summary["performance"]["advice"])
        request.pop("performance")
        report = dict(request, kind="bug", relation="deviation", observed="首页超出原约定",
                      expected_basis="原有承诺为一秒", changes=["fix", "performance"])
        split = routing.triage(self.root, {"items": [report, request]})
        self.assertEqual("split", split["action"])
        self.assertEqual(["defect", "brief"], [i["routing"]["entry_profile"] for i in split["items"]])
        self.assertEqual("unknown", split["items"][0]["routing"]["performance"]["readiness"])

    def test_measurement_check_never_grants_access(self):
        for invalid in [None, {"readiness": "ready"}, {"readiness": "ready", "reason": "个人路径 C:/test"},
                        {"readiness": "passed", "reason": "已运行"}, {"grant_device": True}]:
            data = facts(changes=["performance"], performance=invalid)
            self.assertEqual("investigate", routing.triage(self.root, data)["action"])
        data = facts(performance={"readiness": "ready", "reason": "有设备"})
        self.assertEqual("investigate", routing.triage(self.root, data)["action"])

    def test_planning_legacy_compatibility_and_malformed_criteria(self):
        for bad in ({"target": True}, {"target": float("inf")}, {"target": "500"}, {"samples": 0},
                    {"environment": "any"}, {"op": []}, {"tag": "ui"}):
            with self.subTest(bad=bad), self.assertRaisesRegex(ValueError, "性能"):
                self.configure(**bad)
        self.state["routing"].pop("performance")
        self.configure(target=False)
        self.assertNotIn("performance", self.state["evidence"]["plan"]["cases"][0])
        performance_gate.check_release(self.req, self.state, {})

    def test_missing_criteria_do_not_block_planning_but_block_release(self):
        self.plan.write_text("### TC-1 功能\n- 追溯：1.1.1\n- 取证：data\n", encoding="utf-8")
        plan = qa_evidence.plan(self.req, self.state, ["1.1.1"])
        self.state["evidence"]["plan"] = plan
        self.assertIn("只能验证功能", str(qa_evidence.feasibility(self.state)))
        with self.assertRaisesRegex(ValueError, "未规划性能指标"):
            self.release()

    def test_unavailable_then_verified_each_sample_including_boundary(self):
        self.assertEqual("unverified", self.collect(status="unverified")["status"])
        with self.assertRaisesRegex(ValueError, "缺少本构建"):
            self.release()
        self.assertEqual("passed", self.measure()["status"])
        self.release()
        for change in ({"source": "import"}, {"revision": 0}, {"build": "c" * 40},
                       {"device_kind": "emulator"}, {"superseded": True}, {"script_run": {}}):
            data = qa_evidence.manifest(self.req, self.state)
            data["runs"][-1].update(change)
            with self.subTest(change=change), self.assertRaises(ValueError):
                performance_gate.check_release(self.req, self.state, data)

    def test_no_manual_import_or_unregistered_command(self):
        with self.assertRaisesRegex(ValueError, "手工导入"):
            self.collect(status="passed")
        with self.assertRaisesRegex(ValueError, "case_assets"):
            self.collect(command=[sys.executable, "-c", "print(1)"])
        self.assertFalse(self.state["evidence"]["runs"])
        self.state.pop("case_assets")
        self.assertIn("TC-1 缺少测量脚本", str(qa_evidence.feasibility(self.state)))

    def test_new_project_measures_current_build_without_inventing_a_baseline(self):
        self.state["routing"].update(existing_code=False, baseline_commit=None)
        self.configure(op=">=", target=90, unit="fps")
        self.values.pop("baseline")
        self.values.pop("baseline_build")
        self.assertEqual("passed", self.measure(unit="fps", candidate=[90, 100])["status"])
        self.release()

    def test_interruption_keeps_a_completed_overrun_even_before_verdict_is_written(self):
        folder = self.req / qa_evidence.ROOT / qa_evidence.run_path(1, self.values["build"], "TC-1", 1)
        folder.mkdir(parents=True)
        data = dict(expected=True, actual=True, performance=dict(self.values, candidate=[320, 530]))
        (folder / "readback.json").write_text(json.dumps(data), encoding="utf-8")
        qa_evidence.recover(self.req, self.state)
        self.assertEqual("failed", qa_evidence.manifest(self.req, self.state)["cases"][0]["status"])

    def test_incomplete_or_stale_readback_is_unverified(self):
        for change in ({"baseline_build": self.values["build"]}, {"build": "c" * 40}, {"metric": "wrong"},
                       {"unit": "s"}, {"candidate": []}, {"baseline": None}, {"candidate": [True, 12]},
                       {"candidate": [0, float("nan")]}, {"candidate": [125, float("inf")]}):
            with self.subTest(change=change):
                self.assertEqual("unverified", self.measure(**change)["status"])
        with self.assertRaisesRegex(ValueError, "缺少本构建"):
            self.release()

    def test_one_timeout_stays_visible_after_retry(self):
        self.assertEqual("failed", self.measure(candidate=[100, 501])["status"])
        self.assertEqual("passed", self.measure()["status"])
        with self.assertRaisesRegex(ValueError, "缺少本构建"):
            self.release()

    def test_physical_device_must_be_bound_and_permitted(self):
        self.configure(environment="physical")
        with self.assertRaisesRegex(ValueError, "绑定"):
            self.measure()
        phone = SimpleNamespace(physical_only=False)
        rule = dict(self.spec, environment="physical")
        with self.assertRaisesRegex(ValueError, "绑定"):
            performance_gate.resources_for(rule, phone, {"devices": "emulator"})
        policy = {"devices": "auto", "serials": ["only"]}
        selected = performance_gate.resources_for(rule, phone, policy)
        self.assertTrue(phone.physical_only)
        self.assertEqual("auto", policy["devices"])
        self.assertEqual({"devices": "physical", "serials": ["only"]}, selected)
        with self.assertRaisesRegex(ValueError, "限真机"):
            performance_gate.resources_for(dict(rule, environment="emulator"), phone, policy)
