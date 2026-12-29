"""跨需求只复用定义与线索，不带入任何旧版通过状态。"""
import hashlib
import json
from pathlib import Path

from test_flow import FlowCase, RID, flow
import knowledge_flow


class LibraryTest(FlowCase):
    def setUp(self):
        super().setUp()
        self.base = self.init_project()
        modules = {"favorite": {"paths": ["app/star.py"], "cases": ["TC-1"], "data": ["marks"]},
                   "library": {"paths": ["app/gallery/"], "cases": ["TC-2"], "depends_on": ["favorite"]},
                   "search": {"paths": ["app/search/"], "cases": ["TC-3"], "data": ["marks"]},
                   "video": {"paths": ["app/movie/"], "cases": ["TC-4", "TC-5"]}}
        cases = [{"id": f"TC-{n}", "title": f"行为 {n}", "clauses": ["1.2.3"],
                  "red_lines": ["R01"] if n == 1 else [], "priority": "P1"} for n in range(1, 6)]
        body = "".join(f"### {c['id']} {c['title']}\n- 步骤：打开图库\n" for c in cases)
        self.write("quality/test-cases.md", body)
        path = self.req / "quality/test-cases.md"
        plan = {"cases": cases, "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}
        self.state1 = {"requirement_id": RID, "delivery_version": 6, "delivery_base": self.base, "revision": 0,
                       "impact_map": {"modules": modules, "smoke": ["TC-5"]},
                       "evidence": {"plan": plan}, "quality": {"defects": {}}}
        self.other = {"requirement_id": RID + "-2", "delivery_version": 6, "delivery_base": self.base}

    def archive(self):
        attributes = {"TC-1": {"environment": "本地模拟器", "scripts": ["tests/star.py"], "features": ["收藏"]}}
        knowledge_flow.archive(self.req, self.state1, "test-planning",
                               {"verdict": "pass", "case_assets": attributes})
        knowledge_flow.archive(self.req, self.state1, "test-case-review", {"verdict": "pass"})

    def recommendation(self, stage="test-planning", state=None, req=None):
        action = {"stage": stage, "owner": "volvra-qa-owner", "action": "run-stage"}
        knowledge_flow.dispatch(req or self.req, state or self.other, action, self.git)
        return action.get("case_library")

    def test_only_accepted_cases_shared_with_qa(self):
        knowledge_flow.archive(self.req, self.state1, "test-case-review", {"verdict": "fail"})
        self.assertEqual(self.recommendation()["groups"], [])
        self.archive()
        self.assertIsNone(self.recommendation("engineering-review"))
        self.assertIsNone(self.recommendation("test-case-review"))
        self.assertIsNone(self.recommendation(state={"requirement_id": RID}))
        self.assertFalse(self.recommendation(state=self.state1)["groups"])
        self.write("context/test-planning.scope.json", '{"paths": ["app/star.py"]}')
        proposal = self.recommendation()
        self.assertEqual(proposal["mode"], "targeted")
        group = proposal["groups"][0]
        self.assertIn("direct", group["selected"]["TC-1"])
        self.assertIn("indirect", group["selected"]["TC-2"])
        self.assertIn("indirect", group["selected"]["TC-3"])
        self.assertNotIn("TC-4", group["selected"])
        self.assertIn("smoke", group["selected"]["TC-5"])
        path = Path(group["source"])
        asset = json.loads(path.read_text(encoding="utf-8"))
        self.assertIn("打开图库", asset["cases"]["TC-1"]["body"])
        self.assertEqual(asset["cases"]["TC-1"]["scripts"], ["tests/star.py"])
        self.assertEqual(asset["cases"]["TC-1"]["environment"], "本地模拟器")
        self.assertEqual(asset["cases"]["TC-1"]["features"], ["收藏"])
        self.assertNotIn("volvra/cases", self.run_command("git", "status", "--short"))
        self.state1["quality"]["defects"] = {"BUG-007": {"cases": ["TC-1"], "severity": "P0", "status": "open"}}
        knowledge_flow.archive(self.req, self.state1, "verification", {"verdict": "fail"})
        row = json.loads(path.read_text(encoding="utf-8"))["cases"]["TC-1"]
        self.assertEqual(row["defects"]["BUG-007"]["severity"], "P0")
        self.assertNotIn("passed", str(row))

    def test_real_diff_wins_over_planning_guess_and_uncertainty_expands(self):
        self.archive()
        for path in ("unknown.py", "app/Theme.css"):
            self.write("context/test-planning.scope.json", json.dumps({"paths": [path]}))
            result = self.recommendation()
            self.assertEqual(result["mode"], "full")
            self.assertEqual(len(result["groups"][0]["selected"]), 5)
        self.write("context/test-planning.scope.json", '{"paths": ["app/movie/player.py"]}')
        self.assertNotIn("TC-1", self.recommendation()["groups"][0]["selected"])
        (self.root / "app").mkdir(exist_ok=True)
        (self.root / "app/star.py").write_text("star = 1\n", encoding="utf-8")
        self.run_command("git", "add", "app/star.py")
        self.run_command("git", "-c", "user.name=Test", "-c", "user.email=t@example.invalid",
                         "-c", "commit.gpgsign=false", "commit", "-qm", "test: 修改收藏逻辑\n\n修改点：\n- 加入收藏标记")
        self.other["build_commit"] = self.git.head_commit()
        actual = self.recommendation("verification")
        self.assertIn("TC-1", actual["groups"][0]["selected"])
        self.assertNotIn("TC-4", actual["groups"][0]["selected"])

    def test_current_directional_map_merges_with_archived_owners(self):
        modules = self.state1["impact_map"]["modules"]
        modules["favorite"].pop("data")
        modules["favorite"]["reads"] = ["marks"]
        self.archive()
        self.other["impact_map"] = {"modules": {
            "search": {"paths": ["app/search/"], "test_paths": ["tests/search.py"]},
            "source": {"paths": ["app/source.py"], "writes": ["marks"]}}}
        for path, expected in (("app/star.py", {"TC-1", "TC-2", "TC-5"}),
                               ("tests/search.py", {"TC-3", "TC-5"}),
                               ("app/source.py", {"TC-1", "TC-2", "TC-3", "TC-5"})):
            with self.subTest(path=path):
                self.write("context/test-planning.scope.json", json.dumps({"paths": [path]}))
                self.assertEqual(set(self.recommendation()["groups"][0]["selected"]), expected)

    def test_unavailable_or_changed_archive_never_becomes_evidence(self):
        self.archive()
        group = self.recommendation()["groups"][0]
        Path(group["source"]).write_text('{"revision":0}', encoding="utf-8")
        result = self.recommendation()
        self.assertEqual(result["mode"], "full")
        self.assertEqual(result["groups"], [])
        self.assertIn("warning", result)
        self.assertNotIn("evidence", self.other)

    def test_sibling_worktree_can_reuse_assets_without_committing_them(self):
        self.archive()
        sibling = self.root / "workspace/worktree"
        self.run_command("git", "worktree", "add", "--detach", "--quiet", str(sibling), self.base)
        req = sibling / "workspace" / self.other["requirement_id"]
        req.mkdir(parents=True)
        self.assertEqual(self.recommendation(req=req)["groups"][0]["requirement_id"], RID)
        self.assertFalse(self.run_command("git", "-C", str(sibling), "status", "--short", "-uno"))

    def test_invalid_case_metadata_is_rejected_at_planning(self):
        self.state1["stage"] = "test-planning"
        for fields in ({"TC-9": {}}, {"TC-1": {"scripts": ["../other/app.py"]}},
                       {"TC-1": {"environment": ["unknown"]}}):
            errors = knowledge_flow.check(self.req, {}, {}, self.state1, {"verdict": "pass", "case_assets": fields})
            self.assertTrue(errors)
        state = dict(self.state1, stage="test-case-review", knowledge_usage=[])
        self.assertTrue(knowledge_flow.check(self.req, {}, {"code_commit": self.base,
            "current_facts": {"code_commit": "unknown"}}, state, {}))
        self.assertEqual(state["knowledge_usage"], [])

    def test_reviewed_plan_changed_before_archive_is_rejected(self):
        self.write("quality/test-cases.md", "unreviewed")
        self.archive()
        self.assertIn("用例", self.state1["warnings"][-1])
        self.assertEqual(self.recommendation()["groups"], [])

    def test_empty_knowledge_prompts_refresh_without_pausing_or_overwriting_authorization(self):
        state = {"delivery_version": 6, "delivery_base": self.base, "stage": "tech-design",
                 "knowledge_commit": self.git.last_commit(".volvra/knowledge"), "requirement_id": RID,
                 "knowledge_usage": [], "intake": [{"key": "emulator", "decision": "仅限模拟器"}]}
        knowledge_flow.baseline(flow.KB_SCRIPT, self.root, state)
        self.assertEqual(state["knowledge_baseline"]["code_commit"], self.base)
        action = {"stage": "tech-design", "owner": "volvra-dev-owner", "action": "run-stage"}
        data = {"commit": state["knowledge_commit"], "domains": ["code"], "include_restricted": False,
                "context": "context/tech-design.md", "code_commit": self.base}
        manifest = knowledge_flow.run(flow.KB_SCRIPT, self.root, "pack", RID, "tech-design", "--current-facts",
                                      "--commit", state["knowledge_commit"], "--domains", "code")
        self.assertEqual(knowledge_flow.check(self.req, data, manifest, state, {"attempt": 1}), [])
        usage = state["knowledge_usage"][0]
        self.assertTrue(usage["needs_refresh"])
        self.assertFalse(usage["needs_review"])
        knowledge_flow.dispatch(self.req, state, action, self.git)
        self.assertTrue(action["knowledge_health"]["needs_refresh"])
        self.assertEqual(state["intake"][0]["decision"], "仅限模拟器")
