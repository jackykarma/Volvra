"""新老需求共同维护项目级用例，所有测试都使用独立的临时 Git 仓库。"""
import hashlib
from unittest.mock import patch

import case_catalog
import case_library
import case_lifecycle
import case_store
import knowledge_flow
from test_flow import FlowCase, RID


class LifecycleTest(FlowCase):
    def setUp(self):
        super().setUp()
        self.base = self.init_project()

    def stage(self, name="收藏", *, number="01", step="添加", revision=0, tc="TC-01",
              assets=None, changes=None, feature="favorite"):
        rid = f"REQ-20261229-favorite-edit-{number}"
        self.req = self.root / "workspace" / rid
        self.write("quality/test-cases.md", f"### {tc} {name}\n- 步骤：{step}\n")
        file = self.req / "quality/test-cases.md"
        plan = {"cases": [{"id": tc, "title": name, "clauses": ["1.2.3"], "tags": ["data"]}],
                "signatures": {tc: hashlib.sha256(step.encode()).hexdigest()},
                "sha256": hashlib.sha256(file.read_bytes()).hexdigest()}
        state = {"requirement_id": rid, "revision": revision, "delivery_version": 6, "delivery_base": self.base,
                 "evidence": {"plan": plan}, "quality": {"defects": {}}, "flags": {},
                 "impact_map": {"smoke": [tc], "modules": {feature: {"paths": [feature + ".py"], "cases": [tc]}}}}
        receipt = {"verdict": "pass", "case_assets": {tc: assets or {}}, "case_changes": changes or []}
        case_catalog.plan(self.root, state, receipt)
        knowledge_flow.archive(self.req, state, "test-planning", receipt)
        return state

    def accept(self, state):
        receipt = {"verdict": "pass", "asset_sha256": state.get("case_change_review", {}).get("asset_sha256")}
        case_catalog.validate_review(self.root, state, receipt)
        case_library.archive(self.req, state, "test-case-review", receipt)
        return case_store.load(self.root)

    def test_stable_id_new_version_and_defect_protection(self):
        state = self.stage()
        key, = self.accept(state)["active"]
        state["quality"]["defects"]["BUG-01"] = {
            "cases": ["TC-01"], "status": "closed", "severity": "P0",
            "history": [{"regression": "cancelFavoriteWrite"}]}
        case_library.archive(self.req, state, "verification", {"verdict": "pass"})
        self.assertEqual(state["regression_cases"], ["TC-01"])
        data = case_store.load(self.root)
        self.assertEqual(data["suites"]["defect-regression"], [key])
        case = data["active"][key]
        self.assertEqual(next(iter(case["bugs"].values()))["regression"], "cancelFavoriteWrite")
        update = self.stage(number="02", step="批量添加", assets={"asset_id": key})
        with self.assertRaisesRegex(ValueError, "asset_sha256"):
            case_catalog.validate_review(self.root, update, {"verdict": "pass"})
        data = self.accept(update)
        self.assertEqual(update["regression_cases"], ["TC-01"])
        self.assertEqual(data["active"][key]["version"], 2)
        self.assertEqual(len(data["active"][key]["origins"]), 2)
        self.assertIn("批量添加", data["active"][key]["body"])
        self.assertNotIn("批量添加", data["history"][key][0]["definition"]["body"])
        self.assertEqual(data["suites"]["defect-regression"], [key])

    def test_same_local_number_different_scenarios_survive_and_duplicate_merges(self):
        old, = self.accept(self.stage())["active"]
        data = self.accept(self.stage("移除", number="02", step="删除"))
        self.assertEqual(len(data["active"]), 2)
        data = self.accept(self.stage(number="03", tc="TC-18"))
        self.assertEqual(len(data["active"]), 2)
        self.assertEqual(len(data["active"][old]["origins"]), 2)
        # 不同环境的同一套步骤只列候选。
        data = self.accept(self.stage(number="04", assets={"environment": "只读设备"}))
        self.assertEqual(len(data["active"]), 3)
        self.assertIn(old, data["index"]["possible_duplicates"][0])

    def test_approved_merge_and_retirement_survive_reimport(self):
        first, = self.accept(self.stage())["active"]
        second, = self.accept(self.stage(number="02", step="单击添加"))["active"].keys() - {first}
        changes = [{"action": "merge", "id": second, "into": first, "reason": "两种入口已合并"}]
        data = self.accept(self.stage(number="03", changes=changes))
        self.assertEqual(data["retired"][second]["status"], "merged")
        self.assertEqual(data["retired"][second]["disposition"]["into"], first)
        self.assertNotIn(second, data["suites"]["regression"])
        retired = [{"action": "retire", "id": first, "reason": "收藏功能下线"}]
        data = self.accept(self.stage("标签", number="04", feature="tag", assets={"restricted": True}, changes=retired))
        self.assertEqual(data["active"], {})
        self.assertEqual(data["retired"][first]["status"], "deprecated")
        self.assertEqual(case_catalog.status(self.root, "sync", False)["current"], 0)

    def test_cross_revision_update_and_stale_review(self):
        key, = self.accept(self.stage())["active"]
        waiting = self.stage(number="02", changes=[{"action": "retire", "id": key, "reason": "下线"}])
        data = self.accept(self.stage(revision=1, step="二次确认"))
        self.assertEqual(data["active"][key]["version"], 2)
        with self.assertRaisesRegex(ValueError, "asset_sha256"):
            case_catalog.validate_review(self.root, waiting, {"verdict": "pass",
                                         "asset_sha256": waiting["case_change_review"]["asset_sha256"]})
        with self.assertRaises(ValueError):
            self.stage(number="03", changes=[{"action": "merge", "id": key, "into": key, "reason": "错误合并"}])

    def test_resource_and_design_drift_and_no_phantom_versions(self):
        script = self.root / "favorite.py"
        script.write_text("print(1)", encoding="utf-8")
        state = self.stage(assets={"scripts": ["favorite.py"], "fixtures": ["photos.txt"]})
        self.write("prd.md", "# 收藏")
        key, = self.accept(state)["active"]
        data = self.accept(state)
        self.assertEqual(data["active"][key]["version"], 1)
        self.assertIn("fixtures-missing", data["active"][key]["issues"])
        self.write("prd.md", "# 改为批量操作")
        script.write_text("print(2)", encoding="utf-8")
        (self.root / "photos.txt").write_text("samples", encoding="utf-8")
        case_catalog.status(self.root, "sync", False)
        data = case_store.load(self.root)
        self.assertEqual(data["active"][key]["status"], "needs-review")
        self.assertEqual(set(data["active"][key]["issues"]),
                         {"requirements-or-design-changed", "scripts-changed", "fixtures-changed"})
        self.assertEqual(len(data["scripts"]["favorite.py"]["versions"]), 2)
        self.assertIsNone(data["scripts"]["favorite.py"]["execution"]["success_rate"])

    def test_deletion_is_flagged_and_never_silently_drops_coverage(self):
        path = self.root / "favorite.py"
        path.write_text("enabled=True", encoding="utf-8")
        def commit(title):
            self.run_command("git", "add", "-A", "--", "favorite.py")
            self.run_command("git", "-c", "user.name=FlowTest", "-c", "user.email=test@example.invalid",
                             "-c", "commit.gpgsign=false", "commit", "-qm", title)
        commit("创建功能")
        self.base = self.git.head_commit()
        key, = self.accept(self.stage())["active"]
        path.unlink()
        commit("移除功能")
        other = self.stage(number="02", feature="tags")
        proposal = case_library.recommend(self.req, other, self.git, "test-planning")
        self.assertEqual(proposal["retirement_candidates"], [key])
        self.assertIn(key, case_store.load(self.root)["active"])

    def test_private_case_is_absent_and_secret_does_not_escape(self):
        for args in ({"assets": {"restricted": True}}, {"step": "password=mustNeverBePublished"}):
            state = self.stage(**args)
            self.assertFalse(self.accept(state)["active"])
            self.assertTrue(state["warnings"])
        self.assertFalse((self.root / case_store.ROOT).exists())

    def test_git_gate_only_excludes_the_exact_data_path(self):
        nested = self.root / case_store.ROOT / "index.json" / "run.py"
        nested.parent.mkdir(parents=True)
        nested.write_text("print(1)", encoding="utf-8")
        with self.assertRaises(ValueError):
            self.git.clean_head()

    def test_number_change_keeps_version_and_late_import_cannot_replace_live_definition(self):
        key, = self.accept(self.stage())["active"]
        data = self.accept(self.stage(number="02", tc="TC-99"))
        self.assertEqual(data["active"][key]["version"], 1)
        old = self.stage(number="03")
        snapshot = case_library.snapshot(self.req, old, "test-case-review")
        snapshot["base"] = "0" * 40
        case_lifecycle.apply(data, snapshot, historical=True)
        self.assertEqual(data["active"][key]["id"], "TC-99")
        self.assertEqual(data["active"][key]["baseline"], self.base)
        self.assertNotIn(key, data["history"])

    def test_mixed_module_omits_restricted_page_and_motion(self):
        snapshot = {"requirement_id": RID, "revision": 0, "cases": {
            "TC-01": {"page_id": "P01", "motion_ids": ["M1"]},
            "TC-02": {"restricted": True, "page_id": "P02", "motion_ids": ["M1", "M2"]}},
            "impact_map": {"smoke": ["TC-01", "TC-02"], "modules": {
                "shared": {"paths": ["app/"], "cases": ["TC-01", "TC-02"],
                           "pages": ["P01", "P02"], "motion": ["M1", "M2"]}}}}
        public = case_lifecycle.public(snapshot, [])
        shared = public["impact_map"]["modules"]["shared"]
        self.assertEqual((shared["motion"], shared["pages"]), (["M1"], ["P01"]))
        self.assertEqual(public["impact_map"]["smoke"], ["TC-01"])

    def test_shared_cache_receives_late_bug_events_and_restriction_without_rewriting_history(self):
        from pathlib import Path
        sibling = self.root / "workspace/other"
        self.run_command("git", "worktree", "add", "--detach", "--quiet", str(sibling), self.base)
        state = self.stage(name="首次公开正文")
        key, = self.accept(state)["active"]
        self.assertEqual(case_catalog.status(sibling, "sync", False)["current"], 1)
        bug = {"cases": ["TC-01"], "severity": "P0", "history": []}
        state["quality"]["defects"]["BUG-01"] = bug
        for status in ("open", "closed"):
            bug.update(status=status)
            bug["history"].append({"status": status})
            case_library.archive(self.req, state, "verification", {"verdict": "pass"})
            report = case_catalog.status(sibling, "sync", False)
            self.assertEqual((report["imported"], report["regression"]), (0, 1))
            entry = case_store.load(sibling)["active"][key]
            self.assertEqual(next(iter(entry["bugs"].values()))["status"], status)
            self.assertEqual(entry["version"], 1)
        state["case_assets"] = {"TC-01": {"restricted": True}}
        data = self.accept(state)
        self.assertFalse(data["active"])
        self.assertNotIn("首次公开正文", str(data))
        self.assertEqual(case_catalog.status(sibling, "sync", False)["current"], 0)
        cache = case_store.cache_directory(self.root) / (state["requirement_id"] + "-r0.json")
        self.assertNotIn("首次公开正文", Path(cache).read_text(encoding="utf-8"))
        self.assertIn("撤回", str(state["warnings"]))

    def test_retired_script_runs_still_count_once(self):
        sample = {"scripts": ["tests/star.py"]}
        first, = self.accept(self.stage(assets=sample))["active"]
        data = self.accept(self.stage(number="02", step="删除", assets=sample))
        for key, row in data["active"].items():
            row["observations"] = {key: {"script": "tests/star.py", "sha256": "a" * 64,
                                         "success": key != first}}
        case_lifecycle.retire(data, [{"action": "retire", "id": first, "reason": "功能下线"}], RID)
        case_catalog.refresh(self.root, data)
        stat = data["scripts"]["tests/star.py"]["execution"]
        self.assertEqual((stat["runs"], stat["success_rate"]), (2, 0.5))

    def test_withdrawing_merged_origin_does_not_delete_the_public_target(self):
        source = self.stage("独有正文")
        label = source["requirement_id"] + "-r0"
        old, = self.accept(source)["active"]
        data = self.accept(self.stage("公开目标", number="02", step="删除"))
        target, = data["active"].keys() - {old}
        change = {"action": "merge", "id": old, "into": target, "reason": "条款合并"}
        case_lifecycle.retire(data, [change], "review")
        case_lifecycle.withdraw(data, {**source, "withdrawn": ["TC-01"]}, [])
        self.assertIn(target, data["active"])
        self.assertNotIn("独有正文", str(data))
        self.assertFalse(data["index"]["sources"][label]["assets"])

    def test_empty_sibling_can_withdraw_the_cache_but_conflicting_plan_keeps_data(self):
        sibling = self.root / "workspace/sibling"
        self.run_command("git", "worktree", "add", "--detach", "--quiet", str(sibling), self.base)
        state = self.stage("将撤回正文")
        key, = self.accept(state)["active"]
        req = sibling / "workspace" / state["requirement_id"]
        path = req / "quality/test-cases.md"
        path.parent.mkdir(parents=True)
        path.write_bytes((self.req / "quality/test-cases.md").read_bytes())
        state["case_assets"] = {"TC-01": {"restricted": True}}
        case_library.archive(req, state, "test-case-review", {"verdict": "pass"})
        cache = case_store.cache_directory(self.root) / (state["requirement_id"] + "-r0.json")
        self.assertNotIn("将撤回正文", cache.read_text(encoding="utf-8"))
        other = case_store.read_json(cache)
        other.pop("digest")
        other["plan_sha256"] = other["withdrawn_plan"] = "f" * 64
        case_store.write_cache(cache, other)
        result = case_catalog.status(self.root, "sync", False)
        self.assertIn("撤回摘要冲突", str(result["warnings"]))
        self.assertIn(key, case_store.load(self.root)["active"])

    def test_actual_workflow_requires_digest_before_update(self):
        original = self.req
        key, = self.accept(self.stage())["active"]
        self.req = original
        self.start()
        self.assertTrue(self.advance("tech-design", tech_grade="light")[0])
        result = self.advance("test-planning", case_assets={"TC-01": {"asset_id": key}})
        self.assertTrue(result[0], result[1])
        review = self.action()["delivery"]["asset_review"]
        self.assertEqual(review["bindings"], {"TC-01": key})
        self.assertFalse(self.advance("test-case-review")[0])
        self.assertEqual(case_store.load(self.root)["active"][key]["version"], 1)
        outcome = self.advance("test-case-review", asset_sha256=review["asset_sha256"])
        self.assertTrue(outcome[0], outcome[1])
        self.assertEqual(case_store.load(self.root)["active"][key]["version"], 2)

    def test_failed_write_preserves_previous_generation(self):
        first = self.accept(self.stage())
        sample = self.stage(number="02", step="改动")
        replace = case_store.os.replace
        def fail(src, dest):
            if dest.name == "index.json" and dest.parent.name == "testing":
                raise OSError("模拟发布中断")
            return replace(src, dest)
        with patch.object(case_store.os, "replace", side_effect=fail), self.assertRaises(OSError):
            self.accept(sample)
        self.assertEqual(case_store.load(self.root), first)
