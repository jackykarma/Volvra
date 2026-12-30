"""用临时 Git 项目验证切片从设计归档、编码前登记到整版交回。"""
import json
import subprocess
import sys
from copy import deepcopy
from unittest.mock import patch

import engineering_tdd
from test_flow import CHALLENGE, FlowCase, RID, flow
from test_fixtures import isolated_cli
from test_fixtures import TEST as SAMPLE_TEST
from test_requirement_coverage import coverage, write_coverage
from test_routed_flow import facts


PATH = "engineering/slice-plan.json"
CLAUSES = ["4.1.1", "4.1.2"]
TEST = "test_retention_boundary"


def plan():
    row = dict(id="S1", goal="仅清理保留期已满的文件", owns=CLAUSES, depends_on=[], shared=[],
               protects=[], verify="回读满 30 天和未满 30 天的两份样本", rollback="恢复原清理条件")
    return {"slices": [row], "integrations": []}


def draft():
    row = dict(slice="S1", behavior="仅满 30 天的文件进入清理", clauses=CLAUSES, test=TEST,
               paths=["retention.py"], counterexample="将满 30 天误判为未到期",
               points={ref: ["then"] for ref in CLAUSES})
    return dict(stage="implementation", revision=0, round=1, tdd=[row])


class SliceJourney(FlowCase):
    def prepare(self, *, legacy=False, real=False):
        if real:
            self.init_project()
        self.start()
        state = self.state()
        state["entry_clauses"] = CLAUSES
        if legacy:
            state["engineering"].pop("slice_version", None)
        else:
            state["engineering"]["slice_version"] = 1
        self.flow.save_state(RID, state)

    def passed(self, stage, **fields):
        ok, errors, _ = self.advance(stage, **fields)
        self.assertTrue(ok, errors)

    def to_implementation(self):
        self.passed("tech-design", tech_grade="light", slice_plan=plan())
        self.passed("test-planning")
        self.passed("test-case-review")
        self.assertEqual(self.action()["stage"], "implementation")

    def trace(self, option, data, *, rejected=False):
        path = self.req / "draft.json"
        flow.write_json(path, data)
        before = self.state()
        result = subprocess.run([sys.executable, "-B", flow.__file__, "trace", RID, option, path],
                                cwd=self.root, capture_output=True, encoding="utf-8", timeout=30)
        self.assertEqual(result.returncode, 2 if rejected else 0, (result.stdout, result.stderr))
        reply = json.loads(result.stdout)
        self.assertEqual(reply["ok"], not rejected, reply)
        if rejected or option != "--register":
            self.assertEqual(self.state(), before)
        return reply

    def test_design_requires_plan_and_independent_review_checks_each_slice(self):
        self.prepare()
        info = self.action()["engineering"]["slices"]
        self.assertEqual(info["version"], 1)
        self.assertEqual(info["path"], PATH)
        self.assertEqual(info["points"], {ref: ["then"] for ref in CLAUSES})
        ok, errors, _ = self.advance("tech-design", tech_grade="standard")
        self.assertFalse(ok)
        self.assertIn("slice_plan", str(errors))
        self.assertFalse((self.req / PATH).exists())
        self.passed("tech-design", tech_grade="standard", slice_plan=plan())
        self.assertEqual(flow.load_json(self.req / PATH), dict(plan(), revision=0))
        state = self.state()
        checksum = state["baselines"]["tech"]["hashes"][PATH]
        self.assertEqual(state["documents"]["records"][-1]["files"][PATH], checksum)
        # 隔离评审者先从规格独立列出风险，再收到技术方案与切片计划。
        action = self.action()
        for review in (action, action["parallel_review"]):
            self.assertNotIn(PATH, review["inputs"])
            self.assertIn(PATH, review["review_inputs"])
        ok, errors, _ = self.advance("tech-review", slice_review={})
        self.assertFalse(ok)
        self.assertIn("S1", str(errors))
        self.passed("tech-review", slice_review={"S1": "两侧阈值可独立复测，清理规则可随提交回退"})

    def test_trace_without_slice_version_keeps_original_protocol(self):
        self.prepare(legacy=True)
        self.assertNotIn("slices", self.action()["engineering"])
        self.passed("tech-design", tech_grade="light")
        self.assertNotIn(PATH, self.action()["inputs"])
        self.assertFalse((self.req / PATH).exists())
        self.flow.revise(RID, "tech", "复核原方案")
        self.assertNotIn("slices", self.action()["engineering"])

    def test_new_routed_work_binds_the_reviewed_coverage_dependencies(self):
        self.flow = flow.Flow(self.root, flow.load_json(flow.DEFAULT_CONFIG), self.git)
        self.write("sources/request.md", "只清理满 30 天的照片")
        self.flow.prepare(RID, auto=True, routing_data=facts(existing=False))
        matrix = write_coverage(self.req, self.state()["routing"])
        old = self.action()["coverage"]["prd_sha256"]
        refs = {"4.1.1": ["4.1.2"], "4.1.2": []}
        flow.write_json(self.req / coverage.MATRIX, dict(matrix, dependencies=refs))
        review = flow.load_json(self.req / coverage.REVIEW)
        review["coverage_sha256"] = self.action()["coverage"]["coverage_sha256"]
        flow.write_json(self.req / coverage.REVIEW, review)
        new = self.action()["coverage"]["prd_sha256"]
        name = "volvra-prd-review.md"
        self.write(name, (self.req / name).read_text(encoding="utf-8").replace(old, new))
        self.assertEqual(self.flow.start(RID, False, False), [])
        points = self.action()["engineering"]["slices"]["points"]
        self.assertEqual(set(points["4.1.1"]), {"then", "forbidden", "boundary", "exception"})
        state = self.state()
        self.assertEqual(state["slice_dependencies"], refs)
        self.assertEqual(state["engineering"]["review_evidence_version"], 1)
        self.assertEqual(state["engineering"]["stability_version"], 1)
        self.assertEqual(state["engineering"]["efficiency_version"], 1)
        stripped = deepcopy(state)
        del stripped["engineering"]["efficiency_version"]
        with self.assertRaisesRegex(flow.FlowError, "证据复用协议"):
            flow.entry_protocol.check(stripped)
        changed = deepcopy(state)
        del changed["engineering"]["stability_version"]
        with self.assertRaisesRegex(flow.FlowError, "稳定性复验协议"):
            flow.entry_protocol.check(changed)
        stripped = deepcopy(state)
        del stripped["engineering"]["review_evidence_version"]
        with self.assertRaisesRegex(flow.FlowError, "风险验证协议"):
            flow.entry_protocol.check(stripped)
        for changed in (dict(state, slice_dependencies={}), dict(state, engineering={})):
            self.flow.save_state(RID, changed)
            with self.assertRaises(flow.FlowError):
                self.action()

    def test_blocker_from_design_follows_registered_test_until_independent_review(self):
        self.prepare(real=True)
        state = self.state()
        state["engineering"]["review_evidence_version"] = 1
        self.flow.save_state(RID, state)
        self.passed("tech-design", tech_grade="standard", slice_plan=plan())
        self.assertIn("blocking_field", self.action()["review"])
        self.passed("tech-review", slice_review={"S1": "保留期边界已核实"})
        doc = {"quality/design-challenge.md": "DC-01 保留期不足也被清理"}
        bad = self.advance("design-challenge", "fail", files=doc, blocking_issues=[CHALLENGE])
        self.assertFalse(bad[0])
        self.assertIn("clauses", str(bad[1]))
        ok, errors, _ = self.advance("design-challenge", "fail", files=doc,
                                     blocking_issues=[dict(CHALLENGE, clauses=CLAUSES)])
        self.assertTrue(ok, errors)
        self.passed("tech-design", tech_grade="standard", slice_plan=plan(), repairs={"DC-01": "先比较保留天数"})
        self.passed("design-challenge", files={"quality/design-challenge.md": "DC-01 复核阈值"},
                    resolved={"DC-01": "第 29 天仍可恢复，第 30 天清理"})
        self.passed("test-planning")
        self.passed("test-case-review")
        risks = self.action()["engineering"]["slices"]["design_risks"]
        self.assertEqual(risks["DC-01"]["repair"], "先比较保留天数")
        data = draft()
        data["tdd"][0]["test"] = SAMPLE_TEST
        with self.assertRaisesRegex(ValueError, "DC-01"):
            self.flow.register_slices(RID, data)
        data["tdd"][0]["risk_ids"] = ["DC-01"]
        self.flow.register_slices(RID, data)
        head = self.commit_implementation()
        self.passed("implementation", commit=head)
        review = self.action()["engineering"]
        self.assertEqual(review["slices"]["design_risks"]["DC-01"], {
            "stage": "design-challenge", "clauses": CLAUSES, "basis": "第 29 天仍可恢复，第 30 天清理"})
        evidence = review["evidence_review"]
        self.assertEqual(evidence[SAMPLE_TEST]["risk_ids"], ["DC-01"])
        ok, errors, _ = self.advance("engineering-review", commit=head)
        self.assertFalse(ok)
        self.assertIn("evidence_review", str(errors))
        self.passed("engineering-review", commit=head, evidence_review={SAMPLE_TEST: "第 29 天未清理，满 30 天才清理"})
        self.assertIn(SAMPLE_TEST, self.state()["engineering"]["reviews"][-1]["evidence_review"])
        self.flow.revise(RID, "tech", "改变保留范围")
        self.assertFalse(self.state()["review_cycle"])

    def test_revision_rejects_a_changed_export_and_an_old_registration(self):
        self.prepare(real=True)
        self.to_implementation()
        old = draft()
        self.trace("--register", old)
        self.write(PATH, "{}")
        action = self.action()
        self.assertEqual(action["action"], "revision-required")
        self.assertEqual(action["target"], "tech")
        self.assertIn(PATH, action["changed_files"])
        self.trace("--register", old, rejected=True)
        self.flow.revise(RID, "tech", "重新核实切片覆盖")
        self.assertEqual(self.action()["stage"], "tech-design")
        self.assertNotIn("slice_registration", self.state()["engineering"])
        self.to_implementation()
        self.assertEqual(flow.load_json(self.req / PATH)["revision"], 1)
        self.assertFalse(self.action()["engineering"]["slices"]["registered"])
        self.trace("--register", old, rejected=True)
        self.trace("--register", dict(old, revision=1))

    def test_stability_recheck_uses_original_command_and_keeps_the_current_round(self):
        self.prepare(real=True)
        state = self.state()
        state["engineering"].update(stability_version=1, review_evidence_version=1)
        self.flow.save_state(RID, state)
        self.to_implementation()
        data = draft()
        self.write("checks/old.log", f"FAILED {TEST}")
        self.flow.register_slices(RID, data)
        command = [sys.executable, "-B", "-c",
                   f"from retention import expired; print('{TEST}'); assert expired(30), 'retention boundary'"]
        (self.root / "retention.py").write_text("def expired(days): return days > 30\n", encoding="utf8")
        engineering_tdd.capture(self.flow, RID, "red", TEST, command)
        (self.root / "retention.py").write_text("def expired(days): return days >= 30\n", encoding="utf8")
        engineering_tdd.capture(self.flow, RID, "green", TEST, command)
        head = self.commit_implementation()
        engineering_tdd.capture(self.flow, RID, "verify", TEST, command)
        data.update(commit=head)
        item = data["tdd"][0]
        item["failure"] = "AssertionError: retention boundary"
        self.trace("--check", data)
        self.write("checks/warm.log", f"FAILED {TEST} - AssertionError: worker busy")
        self.flow.register_slices(RID, data)
        self.trace("--check", data, rejected=True)
        probe = [sys.executable, "-B", "-c", f"print('FAILED {TEST}'); raise SystemExit(1)"]
        engineering_tdd.capture(self.flow, RID, "diagnostic", TEST, probe)
        task = self.action()["engineering"]["stability"]["recheck"][TEST]
        self.assertEqual((task["failed"], task["logs"]), ([4], ["checks/warm.log"]))
        reply = json.loads(self.run_command(*isolated_cli(engineering_tdd.__file__), RID, "recheck", TEST))
        self.assertEqual([r["command"] for r in reply["attempts"]], [command, command])
        self.assertEqual(self.state()["engineering"]["round"], 0)
        self.trace("--check", data, rejected=True)
        item["instability"] = dict(category="environment", cause="前一次测试进程占用资源",
                                   control="保持原提交，清空测试队列", evidence="两次保留期边界值均正确",
                                   failed=[4], logs=["checks/warm.log"], passed=6)
        self.trace("--check", data)
        self.passed("implementation", commit=head, tdd=data["tdd"])
        self.assertIn(TEST, self.action()["engineering"]["evidence_review"])
        self.passed("engineering-review", commit=head, evidence_review={TEST: "复查两次日志，边界值均正确"})
        self.assertEqual(self.action()["stage"], "build-check")

    def test_registration_binds_real_test_before_execution_and_final_receipt(self):
        self.prepare(real=True)
        self.to_implementation()
        info = self.action()["engineering"]["slices"]
        self.assertEqual(info["order"], ["S1"])
        self.assertIn(PATH, self.action()["inputs"])
        data = draft()
        self.trace("--plan", data)
        self.assertFalse(self.action()["engineering"]["slices"]["registered"])
        bad = deepcopy(data)
        del bad["tdd"][0]["points"]["4.1.1"]
        self.trace("--register", bad, rejected=True)
        self.trace("--register", dict(data, round=2), rejected=True)
        pending = self.root / "future.py"
        pending.write_text("def early(): return True\n", encoding="utf-8")
        self.trace("--register", data, rejected=True)
        pending.unlink()
        with patch.object(engineering_tdd, "_execute") as execute:
            with self.assertRaises((ValueError, flow.FlowError)):
                engineering_tdd.capture(self.flow, RID, "red", TEST, ["runner"])
            execute.assert_not_called()
        self.trace("--register", data)
        registered = self.state()
        self.assertEqual(self.flow.register_slices(RID, data)["round"], 1)
        self.assertEqual(self.state(), registered)
        self.assertEqual(self.action()["engineering"]["slices"]["progress"], {"S1": "pending"})
        command = [sys.executable, "-B", "-c",
                   f"from retention import expired; print('{TEST}'); "
                   "assert not expired(29) and expired(30), 'retention boundary'"]

        def run(phase, code):
            record = engineering_tdd.capture(self.flow, RID, phase, TEST, command)
            self.assertEqual(record["exit_code"], code)

        source = self.root / "retention.py"
        source.write_text("def expired(days):\n    return days > 30\n", encoding="utf-8")
        run("red", 1)
        with patch.object(engineering_tdd, "_execute", return_value=(f"{TEST} ... skipped".encode(), 0, False)):
            with self.assertRaisesRegex(ValueError, "跳过测试"):
                engineering_tdd.capture(self.flow, RID, "green", TEST, command)
        self.assertEqual(self.action()["engineering"]["slices"]["progress"], {"S1": "pending"})
        changed = deepcopy(data)
        changed["tdd"][0]["counterexample"] = "按拍摄时间而非删除时间清理"
        self.trace("--register", changed, rejected=True)
        source.write_text("def expired(days):\n    return days >= 30\n", encoding="utf-8")
        run("green", 0)
        head = self.commit_implementation()
        run("verify", 0)
        self.assertEqual(self.action()["engineering"]["slices"]["progress"], {"S1": "tested"})
        data["commit"] = head
        data["tdd"][0]["failure"] = "AssertionError: retention boundary"
        changed["commit"] = head
        changed["tdd"][0]["failure"] = data["tdd"][0]["failure"]
        self.trace("--check", changed, rejected=True)
        ok, errors, _ = self.advance("implementation", commit=head, tdd=changed["tdd"])
        self.assertFalse(ok, errors)
        self.assertFalse(self.state()["engineering"]["trend"])
        self.trace("--check", data)
        self.passed("implementation", commit=head, tdd=data["tdd"])
        self.assertEqual(self.action()["engineering"]["tdd"]["slices"], data["tdd"])
        self.passed("engineering-review", commit=head)
        for kind, argv in self.state()["engineering"]["commands"].items():
            self.flow.engineering_check(RID, kind, "local", argv)
        self.passed("build-check", commit=head)
        self.passed("verification", commit=head)
