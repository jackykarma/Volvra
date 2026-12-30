"""跨提交沿用切片原件，覆盖真实 Git、独立评审和失败时的保守回退。"""
import json
import sys
from copy import deepcopy
from unittest.mock import patch

import engineering_quality
import engineering_reuse as reuse
import engineering_tdd
import engineering_trace
import tdd_records
from test_flow import FlowCase, RID, HAPPY, flow
from test_slice_flow import plan, draft, CLAUSES
from test_fixtures import isolated_cli


def slices():
    parts = []
    items = []
    for i, (key, ref) in enumerate(zip(("sort", "limit"), CLAUSES), 1):
        sid = f"S{i}"
        parts.append(dict(plan()["slices"][0], id=sid, owns=[ref], goal=f"按 {key} 判断"))
        items.append(dict(draft()["tdd"][0], slice=sid, clauses=[ref], points={ref: ["then"]},
                          layer="unit", test=f"test_{key}", paths=[f"{key}.py", f"tests/test_{key}.py"]))
    return dict(slices=parts, integrations=[]), dict(tdd=items)


def mapping():
    return dict(smoke=["TC-01"], modules={
        "limit": dict(paths=["limit.py"], test_paths=["tests/test_limit.py"], cases=["TC-01"]),
        "sort": dict(paths=["sort.py"], test_paths=["tests/test_sort.py"], cases=["TC-02"])})


class ReuseTest(FlowCase):
    def passed(self, stage, **kwargs):
        ok, errors, _ = self.advance(stage, **kwargs)
        self.assertTrue(ok, errors)

    def prepare(self):
        self.init_project()
        self.start()
        state = self.state()
        state.update(entry_clauses=CLAUSES)
        state["engineering"].update(slice_version=1, stability_version=1, review_evidence_version=1,
                                    efficiency_version=1)
        self.flow.save_state(RID, state)
        design, self.data = slices()
        self.passed("tech-design", tech_grade="light", slice_plan=design)
        files = dict(HAPPY["test-planning"])
        path = "quality/test-cases.md"
        original = files[path]
        other = "### TC-02 " + original.split("### TC-01 ")[1].replace("P0", "P1")
        files[path] = original.replace("4.1.1、4.1.2", CLAUSES[1]) + "\n" + other.replace("4.1.1、4.1.2", CLAUSES[0])
        self.passed("test-planning", files=files, impact_map=mapping())
        self.passed("test-case-review", impact_sha256=self.action()["delivery"]["impact_sha256"])
        self.assertIn("efficiency", self.action()["engineering"]["tdd"])
        self.flow.register_slices(RID, self.data)
        self.inputs = dict(config=[], data=[], environment="isolated-python-test")
        flow.write_json(self.req / reuse.MANIFEST, self.inputs)

    def execute(self, i):
        item = self.data["tdd"][i]
        name = item["test"]
        module = item["paths"][0].split(".")[0]
        code, test = (self.root / p for p in item["paths"])
        test.parent.mkdir(exist_ok=True)
        # 在项目根目录加载被测代码，避免测试模块与已安装的同名包冲突。
        command = [sys.executable, "-B", "-c", f"exec(open('{item['paths'][1]}').read())"]
        test.write_text(f"from {module} import limit\nprint('{name}')\nassert limit == 30, 'limit boundary'\n")
        code.write_text("limit = 31\n")
        self.assertEqual(engineering_tdd.capture(self.flow, RID, "red", name, command)["exit_code"], 1)
        code.write_text("limit = 30\n")
        self.assertEqual(engineering_tdd.capture(self.flow, RID, "green", name, command)["exit_code"], 0)
        self.run_command("git", "add", "--", *item["paths"])
        self.run_command("git", "-c", "commit.gpgsign=false", "-c", "user.name=Test",
                         "-c", "user.email=tests@example.invalid", "commit", "--quiet", "-m",
                         f"test: 验证切片 {module}\n\n修改点：\n- 实跑 {name} 的边界值")
        item["failure"] = "AssertionError: limit boundary"
        return engineering_tdd.capture(self.flow, RID, "verify", name, command)

    def preview(self):
        return json.loads(self.run_command(*isolated_cli(flow.__file__), "trace", RID, "--reuse"))

    def check(self, state, data):
        return engineering_quality.preview_trace(self.req, state, data, head=data["commit"], git=self.git)

    def test_two_real_commits_preserve_origin_and_do_not_forge_a_new_run(self):
        self.prepare()
        first = self.execute(0)
        second = self.execute(1)
        self.assertNotEqual(first["commit"], second["commit"])
        head = self.data["commit"] = second["commit"]
        before = self.state()
        preview = self.preview()
        self.assertEqual(preview["current"], ["test_limit"])
        self.assertEqual(preview["rerun"], {})
        self.assertEqual(preview["reused"], {"test_sort": reuse.source(first)})
        self.assertEqual(before, self.state())
        self.assertEqual(self.check(before, self.data)["reused"], preview["reused"])
        self.passed("implementation", commit=head, tdd=self.data["tdd"])
        info = self.action()["engineering"]["tdd"]
        self.assertEqual(info["reused"], preview["reused"])
        self.assertEqual(len(info["runs"]), 6)
        report = engineering_trace.report(self.state(), [])
        linked = report["clauses"][CLAUSES[0]]["tests"][0]
        self.assertEqual(linked["reused_from"]["commit"], first["commit"])
        self.assertEqual(linked["layer"], "unit")
        self.passed("engineering-review", commit=head)
        with (self.req / first["log"]).open("ab") as stream:
            stream.write(b"changed")
        with self.assertRaisesRegex(ValueError, "日志"):
            tdd_records.recheck(self.req, self.state())

    def test_pending_batch_invalidates_slice_progress_and_regression_baseline(self):
        self.prepare()
        self.execute(0)
        state = self.state()
        eng = state["engineering"]
        self.assertEqual(flow.engineering_slices.context(state)["progress"]["S1"], "tested")
        eng["batches"] = [dict(revision=0, round=1, after=3, phase="verify", tests=["test_sort"])]
        self.assertEqual(flow.engineering_slices.context(state)["progress"]["S1"], "pending")
        self.assertEqual(tdd_records.pending_tests(state, 1, phase="baseline"), set())
        eng["batches"][0]["phase"] = "baseline"
        eng["batches"][0]["tests"] = ["test_limit"]
        self.assertEqual(tdd_records.pending_tests(state, 1, phase="baseline"), set())
        eng["slice_registration"]["tests"]["test_limit"]["kind"] = "regression"
        self.assertEqual(tdd_records.pending_tests(state, 1, phase="baseline"), {"test_limit"})

    def test_environment_fallback_failed_diagnostic_and_fresh_verify(self):
        self.prepare()
        first = self.execute(0)
        self.data["commit"] = self.execute(1)["commit"]
        state = self.state()
        for spec in (dict(self.inputs, environment="another-sdk"), dict(self.inputs, data=["../bad"]),
                     dict(self.inputs, config=["missing.properties"]), {}, None):
            flow.write_json(self.req / reuse.MANIFEST, spec)
            with self.assertRaisesRegex(ValueError, "复测"):
                self.check(state, self.data)
        flow.write_json(self.req / reuse.MANIFEST, self.inputs)
        for name in ("TZ", "PYTHONOPTIMIZE", "JAVA_TOOL_OPTIONS"):
            with patch.dict("os.environ", {name: "changed"}), self.assertRaisesRegex(ValueError, "环境"):
                self.check(state, self.data)
        self.write("checks/case.log", "FAILED test_sort")
        with self.assertRaisesRegex(ValueError, "波动"):
            self.check(state, self.data)
        self.assertIn("test_sort", self.preview()["rerun"])
        (self.req / "checks/case.log").unlink()
        (self.req / reuse.MANIFEST).unlink()
        engineering_tdd.capture(self.flow, RID, "verify", first["test"], first["command"])
        self.assertNotIn("reused", self.check(self.state(), self.data))

    def test_impact_and_protected_cases_never_reuse(self):
        self.prepare()
        run = self.execute(0)
        state = self.state()
        source = state["engineering"]["slice_registration"]["paths"][run["test"]]

        def reason(s, paths=("limit.py",), runs=None, actual=source):
            with patch.object(self.git, "changed_files", return_value=paths):
                return reuse.Decision(self.req, s, self.git, run["commit"]).reason(run, runs or [run], {}, actual)
        self.assertIsNone(reason(state))
        for paths in (None, [], ["unmapped.py"], ["settings.gradle.kts"], ["src/common/foo"],
                      ["tests/test_sort.py"], ["sort.py"], ["privacy.py"]):
            self.assertTrue(reason(state, paths), paths)
        self.assertTrue(reason(state, runs=[dict(run, exit_code=1), run]))
        self.assertTrue(reason(state, actual=["sort.py"]))
        for same_slice in (False, True):
            changed = deepcopy(state)
            eng = changed["engineering"]
            if same_slice:
                eng["slice_registration"]["tests"]["test_limit"]["slice"] = "S1"
            else:
                eng["slice_plan"]["slices"][0]["depends_on"] = ["S2"]
            actual = deepcopy(self.data["tdd"])
            actual[1]["paths"].append("extra.py")
            decision = reuse.Decision(self.req, changed, self.git, run["commit"], items=actual)
            self.assertIn("有调整", decision.reason(run, [run], {}, source))
        changed = deepcopy(state)
        changed["engineering"]["concurrency"] = True
        self.assertIn("并发", reason(changed))
        for key, value in (("integrations", ["I1"]), ("risk_ids", ["DC-01"]), ("layer", "device")):
            changed = deepcopy(state)
            changed["engineering"]["slice_registration"]["tests"]["test_sort"][key] = value
            self.assertTrue(reason(changed))
        for field, value in (("priority", "P0"), ("red_lines", ["privacy"]), ("integration", "I1")):
            changed = deepcopy(state)
            changed["evidence"]["plan"]["cases"][1][field] = value
            self.assertTrue(reason(changed))
        for key in ("depends_on", "reads", "risks"):
            changed = deepcopy(state)
            modules = changed["impact_map"]["modules"]
            modules["limit"]["writes"] = ["rows"]
            modules["sort"][key] = ["limit" if key == "depends_on" else "rows"]
            self.assertIn("影响" if key != "risks" else "风险", reason(changed))
        state["impact_map"]["smoke"].append("TC-02")
        self.assertIn("冒烟", reason(state))

    def test_registration_guards_layer_and_legacy_never_opts_in(self):
        self.prepare()
        invalid = deepcopy(self.data)
        invalid["tdd"][0]["layer"] = "host"
        with self.assertRaisesRegex(ValueError, "layer"):
            self.flow.register_slices(RID, invalid)
        self.execute(0)
        invalid["tdd"][0]["layer"] = "integration"
        with self.assertRaisesRegex(ValueError, "改绑"):
            self.flow.register_slices(RID, invalid)
        self.data["commit"] = self.execute(1)["commit"]
        state = self.state()
        del state["engineering"]["efficiency_version"]
        with self.assertRaisesRegex(ValueError, "最终提交"):
            tdd_records.validate(self.req, state, dict(self.data, stage="implementation"), git=self.git, reused={})
