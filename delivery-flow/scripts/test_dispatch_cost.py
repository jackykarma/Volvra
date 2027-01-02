"""精简派发不改变门禁、任务隔离或原始回执。"""
import copy
from contextlib import redirect_stdout
import io
import json
import unittest
from pathlib import Path
from unittest.mock import Mock

from test_flow import FlowCase, RID, flow
from test_routed_flow import facts
import routing
import flow_reporting
import entry_protocol


class ProductDispatch(unittest.TestCase):
    def test_metrics_only_and_merged_entrypoints(self):
        root = Path(__file__).resolve().parents[2]
        for profile in ("change", "brief", "full", "defect"):
            bug = profile == "defect"
            for version in (1, 2):
                with self.subTest(profile=profile, version=version):
                    route = dict(entry_profile=profile, coverage_version=version,
                                 existing_code=True, required=[])
                    task = entry_protocol.prepare_action({"flags": {"bug": bug}, "routing": route})
                    self.assertEqual(len(task["skills"]), len(set(task["skills"])))
                    self.assertEqual("metrics_guide" in task, not bug)
                    if not bug:
                        self.assertTrue((root / task["metrics_guide"]).is_file())
                    self.assertEqual("volvra-prd-writing" in task["skills"], profile in ("brief", "full"))
                    self.assertEqual("volvra-defect-reporting" in task["skills"], bug)
                    for skill in task["skills"]:
                        self.assertTrue(any((base / "skills" / skill / "SKILL.md").is_file()
                                            for base in [root / "delivery-flow", *root.glob("teams/*")]), skill)


class ReadOnlyEntry(FlowCase):
    def test_shared_reading_preserves_independent_high_risk_checks(self):
        self.flow = flow.Flow(self.root, flow.load_json(flow.DEFAULT_CONFIG), self.git)
        self.write("sources/request.md", "仅本地读取授权范围内的联系人")
        (self.root / "settings.py").write_text("contacts = []", encoding="utf-8")
        data = facts()
        data["changes"] = ["feature", "read", "rule"]
        data["risk_review"].update(applicable=["R02", "R03"], basis="涉及联系人及其可见范围")
        self.flow.prepare(RID, auto=True, routing_data=data)
        action = self.flow.next_action(RID)
        coverage = action["coverage"]
        self.assertEqual(coverage["strategy"], "high-risk")
        self.assertEqual(self.state()["routing"]["minimum_tech_grade"], "full")
        self.assertEqual(coverage["combine_analysis"], ["volvra-requirement-analysis",
                         "volvra-impact-analysis"])
        self.assertEqual([t["focus"] for t in coverage["parallel"]
                          if t["skill"] == "volvra-requirement-analysis"], ["analysis", "nonfunctional"])
        self.assertEqual([t["skill"] for t in coverage["parallel"] if t["isolation"]],
                         ["volvra-requirement-challenge"])
        route = self.state()["routing"]
        self.assertTrue(routing.local_read_only(route))
        for field, value in (("changes", ["read", "write"]), ("changes", ["feature"]),
                             ("existing_code", False), ("shared", True), ("unknowns", ["依赖"]),
                             ("reversible", False), ("ui_scope", "reuse")):
            with self.subTest(field=field):
                self.assertFalse(routing.local_read_only(dict(route, facts={**data, field: value})))
        for change in ({"red_lines": ["R01"]}, {"project_red_lines": ["R09"]}, {"related": ["关联"]},
                       {"modules": ["settings", "account"]}, {"kind": "bug"}, {"impact_level": "system"}):
            self.assertFalse(routing.local_read_only({**route, **change}))


class BriefView(unittest.TestCase):
    def setUp(self):
        self.raw = dict(action="run-stage", stage="verification", budget={"reasons": []},
                        continuation="continue", progress=dict(completed=["entry"], blockers=["缺证"],
                        runtime=dict(tasks={"api": {"status": "done"}}, unreported=1, recovery=["核对"])),
                        quality=dict(ready=["R02"], tasks={
                            "R02": dict(status="ready", inputs=["source"], binding={"round": 1}),
                            "api": dict(status="done", inputs=["source"], digest="abc", artifact="api.md"),
                            "other": dict(status="invalid", error="原件变化", inputs=["source"])}))

    def test_projection_keeps_actionable_items_and_all_blockers(self):
        old = copy.deepcopy(self.raw)
        view = flow_reporting.brief_action(self.raw)
        self.assertEqual(view["quality"]["tasks"]["api"], dict(status="done", digest="abc", artifact="api.md"))
        for key in ("R02", "other"):
            self.assertEqual(view["quality"]["tasks"][key], old["quality"]["tasks"][key])
        self.assertEqual(view["progress"]["blockers"], ["缺证"])
        self.assertEqual(view["progress"]["runtime"], dict(tasks={}, unreported=1, recovery=["核对"]))
        self.assertEqual(self.raw, old)
        for action in ("checkpoint", "paused", "revision-required", "branch-required"):
            full = dict(old, action=action)
            self.assertEqual(flow_reporting.brief_action(full), full)

    def test_complete_returns_same_errors_and_uses_one_dispatch(self):
        for mode in ([], ["--brief"]):
            engine = Mock()
            engine.complete.return_value = False, ["缺证"], {}
            engine.next_action.return_value = self.raw
            args = flow.build_parser().parse_args(["complete", RID, "verification", *mode])
            with redirect_stdout(io.StringIO()) as output:
                self.assertEqual(flow.dispatch(engine, args), 1)
            engine.next_action.assert_called_once_with(RID)
            returned = json.loads(output.getvalue())
            self.assertEqual(returned["errors"], ["缺证"])
            self.assertEqual(returned["next"], flow_reporting.brief_action(self.raw) if mode else self.raw)
