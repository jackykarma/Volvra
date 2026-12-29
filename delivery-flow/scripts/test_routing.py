"""入口只读分流、来源快照和后续提级。"""
import copy
import json
from pathlib import Path
import subprocess
import tempfile
import unittest

from flow_git import GitOps
import routing


RID = "REQ-20261229-settings-help-1"


def facts(**changes):
    return {
        "kind": "requirement", "goal": "把帮助改成使用帮助", "expected": "只改入口文字",
        "basis": [{"source": "sources/request.md", "finding": "只改设置页帮助"},
                  {"source": "app/HelpRow.kt", "finding": "设置页独立按钮，未共享"}],
        "existing_code": True, "ui_scope": "reuse", "pages": ["P01"], "modules": ["settings"],
        "changes": ["copy"], "shared": False, "reversible": True, "unknowns": [],
        "risk_review": {"applicable": [], "unknown": [], "basis": "只改标题，不影响权限或数据"},
        **changes,
    }


def bug(**changes):
    return facts(kind="bug", goal="优化导出", expected="导出继续可用",
                 observed="导出空目录时退出", expected_basis="原版导出用例要求空态可用",
                 changes=["fix"], **changes)


class RoutingTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.req = self.root / "workspace" / RID
        self.source = self.req / "sources/request.md"
        self.code = self.root / "app/HelpRow.kt"
        for path in (self.source, self.code):
            path.parent.mkdir(parents=True)
            path.write_text("独立按钮", encoding="utf-8")

    def build(self, data):
        return routing.build(self.root, data, req=self.req)

    def test_grades_entry_and_ux_are_separate(self):
        cases = [
            (facts(), "small", "change", "light"),
            (facts(changes=["resource"], ui_scope="none", pages=[]), "small", "change", "light"),
            (facts(changes=["interaction"], ui_scope="design"), "local", "brief", "standard"),
            (facts(changes=["copy", "resource"]), "local", "brief", "standard"),
            (facts(shared=True), "cross-module", "full", "standard"),
            (facts(modules=["settings", "support"]), "cross-module", "full", "standard"),
            (facts(reversible=False), "high-risk", "full", "full"),
            (facts(changes=["migration"]), "high-risk", "full", "full"),
            (facts(existing_code=False, ui_scope="design", changes=["feature"]), "system", "full", "full"),
            (facts(unknowns=["仍无法确定影响范围"]), "system", "full", "full"),
        ]
        for data, level, profile, grade in cases:
            with self.subTest(data=data):
                route = self.build(data)
                self.assertEqual((level, profile, grade),
                                 (route["level"], route["entry_profile"], route["minimum_tech_grade"]))
                self.assertEqual(route["ui_scope"], data["ui_scope"])
                self.assertEqual(data, route["facts"])
        result = self.build(facts())
        self.assertIn("change.md", result["required"])
        self.assertIn("experience/page-contracts.json", result["required"])
        self.assertIn("ux-design", result["omitted"])
        self.assertNotIn("ux-review", result["omitted"])

    def test_risk_and_system_scope_coexist(self):
        risk = {"applicable": ["R05", "R01"], "unknown": [], "basis": "改保留期限可能提前删除"}
        self.assertEqual("high-risk", self.build(facts(risk_review=risk))["level"])
        route = self.build(facts(risk_review=risk, changes=["global"], ui_scope="design"))
        self.assertEqual("system", route["level"])
        self.assertEqual(["R01", "R05"], route["red_lines"])
        self.assertEqual("full", route["minimum_tech_grade"])
        project = dict(risk, applicable=[], project=["KB-architecture-0002"])
        self.assertEqual("high-risk", self.build(facts(risk_review=project))["level"])

    def test_uncertainty_and_wrong_user_labels(self):
        self.assertEqual("investigate", routing.triage(self.root, {"goal": "修一下这里"})["action"])
        request = facts(goal="这是个 Bug，怎么不能加水印", relation="change",
                        changes=["feature"], ui_scope="design")
        report = bug(relation="harm")
        for item in request, report:
            del item["kind"]
        split = routing.triage(self.root, {"items": [request, report]})
        self.assertEqual("split", split["action"])
        self.assertEqual(["requirement", "bug"], [p["routing"]["kind"] for p in split["items"]])
        self.assertIsNone(split["items"][1]["routing"]["level"])
        self.assertEqual("defect", split["items"][1]["routing"]["entry_profile"])
        with self.assertRaises(ValueError):
            self.build({"items": [request, report]})
        self.assertEqual("investigate", routing.triage(self.root, facts(relation="uncertain"))["action"])

    def test_existing_work_is_read_only_and_never_inferred_from_branch_alone(self):
        state = self.req / "flow/state.json"
        state.parent.mkdir()
        for status in ("preparing", "running", "paused"):
            blob = json.dumps({"requirement_id": RID, "status": status, "stage": "tech-design"})
            state.write_text(blob, encoding="utf-8")
            result = routing.triage(self.root, {"candidate_id": RID})
            self.assertEqual(("continue", RID), (result["action"], result["requirement_id"]))
            self.assertEqual(blob, state.read_text(encoding="utf-8"))
            self.assertFalse((state.parent / "progress.md").exists())
            with self.assertRaises(ValueError):
                self.build(facts(candidate_id=RID))
        state.write_text(json.dumps({"requirement_id": RID, "status": "awaiting-decision"}), encoding="utf-8")
        result = routing.triage(self.root, facts(candidate_id=RID))
        self.assertEqual("new", result["action"])
        self.assertTrue(any(ref["requirement_id"] == RID for ref in result["routing"]["related"]))
        for item in ({"candidate_id": RID + "x"}, {"candidate_ids": [RID + "z", RID + "y"]}):
            self.assertEqual("investigate", routing.triage(self.root, item)["action"])

    def test_missing_and_untrusted_facts_do_not_shortcut_gates(self):
        for key in ("goal", "existing_code", "expected", "basis", "modules", "shared", "reversible",
                    "risk_review", "changes", "ui_scope", "pages", "unknowns"):
            data = facts()
            del data[key]
            with self.subTest(key=key), self.assertRaises(ValueError):
                self.build(data)
        for data in (facts(level="small"), facts(skip_stages=["build-check"]), facts(shared=0),
                     facts(reversible="false"), facts(changes=["interaction"]), facts(pages=["P0"]),
                     facts(changes=["unknown"]), facts(modules=["same", "same"]), facts(ui_scope="none"),
                     facts(risk_review={"applicable": [], "basis": "没查", "unknown": ["R01"]}),
                     facts(risk_review={"applicable": ["R12"], "basis": "编号写错", "unknown": []}),
                     facts(goal="token=secret"), facts(relation="harm"), bug(ui_scope="design"),
                     facts(related=[{"source": "原话", "goal": "另增水印", "status": "accepted"}])):
            with self.subTest(data=data), self.assertRaises(ValueError):
                self.build(data)
        for key in ("observed", "expected_basis"):
            data = bug()
            del data[key]
            with self.assertRaises(ValueError):
                self.build(data)

    def test_source_is_local_non_empty_and_pinned(self):
        for path in ("../secret", "D:/secret", "app/../app/HelpRow.kt", "sources/missing",
                     "workspace/" + RID + "/sources/request.md", "sources/../flow/state.json"):
            with self.subTest(path=path), self.assertRaises(ValueError):
                self.build(facts(basis=[{"source": path, "finding": "只改标题"}]))
        empty = self.req / "sources/empty"
        empty.touch()
        with self.assertRaises(ValueError):
            self.build(facts(basis=[{"source": "sources/empty", "finding": "无内容"}]))
        route = self.build(facts())
        self.assertEqual(64, len(route["basis"][0]["sha256"]))
        self.source.write_text("另加按钮", encoding="utf-8")
        with self.assertRaises(ValueError):
            routing.recheck(self.root, route, req=self.req)

    def test_project_source_must_match_committed_version(self):
        def run(*args):
            subprocess.run(["git", *args], cwd=self.root, check=True, capture_output=True)
        run("init", "-q")
        run("add", "app/HelpRow.kt")
        run("-c", "user.name=test", "-c", "user.email=test@example.org", "commit", "-qm", "baseline")
        git = GitOps(self.root)
        route = routing.build(self.root, facts(), req=self.req, git=git)
        self.assertEqual(git.head_commit(), route["baseline_commit"])
        self.code.write_text("实际共用", encoding="utf-8")
        with self.assertRaises(ValueError):
            routing.build(self.root, facts(), req=self.req, git=git)
        run("add", "app/HelpRow.kt")
        run("-c", "user.name=test", "-c", "user.email=test@example.org", "commit", "-qm", "share")
        with self.assertRaises(ValueError):
            routing.recheck(self.root, route, req=self.req, git=git)

    def test_proposed_escalation_does_not_rewrite_or_downgrade(self):
        current = self.build(facts())
        before = copy.deepcopy(current)
        for updates, expected in (({"modules": ["support"]}, "cross-module"), ({"shared": True}, "cross-module"),
                                  ({"paths": ["app/shared/HelpRow.kt"]}, "cross-module"),
                                  ({"paths": ["app/repository/Entry.kt"]}, "high-risk"),
                                  ({"concurrency": True}, "high-risk"), ({"unknown": True}, "system")):
            with self.subTest(updates=updates):
                self.assertEqual(expected, routing.escalate(current, **updates)["level"])
        high = routing.escalate(current, red_lines=["R05"])
        self.assertEqual(("high-risk", "full", "full"),
                         (high["level"], high["minimum_tech_grade"], high["entry_profile"]))
        self.assertEqual(high, routing.escalate(high))
        self.assertNotIn("prd-review", high["omitted"])
        self.assertEqual(before, current)
        defect = routing.escalate(self.build(bug()), red_lines=["R01"])
        self.assertEqual((None, "defect", "full"),
                         (defect["level"], defect["entry_profile"], defect["minimum_tech_grade"]))
