"""真实流程入口、Git 差异、同版证据和增量复验契约。"""
from copy import deepcopy
import json

import case_catalog
import change_scope as scope
import motion_checks
import page_fidelity as fidelity
import qa_evidence
import routing
from test_flow import FlowCase, RID, C1, C2, HAPPY, flow
import test_page_samples as samples
from test_routed_flow import facts


MAP = {"modules": {"star": {"paths": ["src/star/"], "cases": ["TC-01"], "data": ["favorites"]},
                   "gallery": {"paths": ["src/gallery/"], "cases": ["TC-02"], "depends_on": ["star"]},
                   "index": {"paths": ["Index.kt"], "data": ["favorites"], "cases": ["TC-03"]},
                   "editor": {"paths": ["photo/"], "cases": ["TC-04"], "pages": ["P01"], "motion": ["M01"]}},
       "smoke": ["TC-01"]}


class Diff:
    def __init__(self, *paths):
        self.paths = list(paths)

    def changed_files(self, base, head):
        return self.paths if base and head else None


class ScopeTest(FlowCase):
    def setUp(self):
        super().setUp()
        self.s = self.flow.initial_state(RID, True)
        self.s.update(stage="implementation", status="running", delivery_base=C1, build_commit=C1)
        self.s["flags"].update(page_ids={"P01": "4.1.1"}, motion_ids=["M01"], has_ui=True, page_refs=[], visual_source="h5")
        self.s["baselines"] = {"ux": {"hashes": {}}}
        self.cases = [{"id": f"TC-0{i}", "title": "核对保留期", "tags": [], "requires": ["log"],
                       "clauses": ["4.1.1"], "priority": "P1"} for i in range(1, 5)]
        self.s["evidence"]["plan"] = {"cases": self.cases, "sha256": "abc"}
        scope.plan(self.s, {"impact_map": deepcopy(MAP)})

    def test_account_for_shared_data_and_callers(self):
        result = scope.calculate(self.s, Diff("src/star/Button.kt"), C1, C2)
        self.assertEqual(result["direct"], ["star"])
        self.assertEqual(result["indirect"], ["gallery", "index"])
        self.assertEqual(result["cases"], ["TC-04"])
        self.assertEqual(result["pages"], ["P01"])
        self.assertEqual(result["motion"], ["M01"])

    def test_mandatory_clause_must_be_measured_again_on_a_new_build(self):
        self.cases[-1]["page_id"] = "P01"
        self.s["entry_criteria"] = {"4.1.1": {"blocking": True}}
        result = scope.calculate(self.s, Diff("src/star/Button.kt"), C1, C2)
        self.assertEqual(result["cases"], [])
        self.assertEqual(result["pages"], [])

    def test_gallery_readers_do_not_propagate_unrelated_writes_or_test_edits(self):
        test = "app/src/androidTest/java/gallery/GalleryChecks.java"
        modules = {
            "timeline": {"paths": ["Timeline.java"], "reads": ["scope"], "cases": ["TC-01"]},
            "home": {"paths": ["DeviceGallery.java"], "depends_on": ["timeline"],
                     "reads": ["scope"], "test_paths": [test], "cases": ["TC-02"]},
            "search": {"paths": ["SearchPage.java"], "reads": ["scope"], "cases": ["TC-03"]},
            "index": {"paths": ["Index.java"], "writes": ["scope"], "cases": ["TC-04"]},
        }
        scope.plan(self.s, {"impact_map": {"smoke": ["TC-01"], "modules": modules}})
        self.s["flags"]["red_line_checks"] = True
        diff = Diff("Timeline.java", "DeviceGallery.java", test)
        work = scope.prepare_author(self.s, diff, C2)
        self.assertEqual(work["checks"], ["home", "timeline"])
        self.assertEqual(self.s["delta"]["cases"], ["TC-03", "TC-04"])
        self.assertEqual(self.s["delta"]["full_reasons"], [])
        self.assertEqual(scope.module_work(self.s, Diff("Index.java"), C2)["checks"], sorted(modules))
        for path in ("app/src/androidTest/java/gallery/OtherChecks.java", "NewPage.java"):
            mixed = Diff(test, path)
            self.assertIn("@unmapped", scope.module_work(self.s, mixed, C2)["checks"])
            self.assertEqual(scope.calculate(self.s, mixed, C1, C2)["cases"], [])
        # 改测试不会污染其他模块的检查，但同时改生产逻辑时仍按依赖传播。
        modules["index"]["test_paths"] = [test]
        self.assertEqual(scope.affected(modules, [test])[1], {"home", "index"})
        self.assertTrue(scope._still_valid(modules, "search", [test]))
        self.assertFalse(scope._still_valid(modules, "search", [test, "Index.java"]))
        modules["timeline"]["paths"].append("app/src/")
        self.assertIn("timeline", scope.affected(modules, [test])[1])

    def test_writes_reach_transitive_readers_competing_writers_and_legacy_data(self):
        modules = {
            "save": {"paths": ["save"], "writes": ["rows"]},
            "merge": {"paths": ["merge"], "writes": ["rows"]},
            "index": {"paths": ["index"], "reads": ["rows"], "writes": ["days"]},
            "legacy": {"paths": ["legacy"], "data": ["days"]},
            "ui": {"paths": ["ui"], "reads": ["days"]},
            "viewer": {"paths": ["viewer"], "depends_on": ["ui"]},
        }
        self.assertEqual(scope.affected(modules, ["save"])[1], set(modules))
        self.assertEqual(scope.affected(modules, ["ui"])[1], {"ui", "viewer"})
        self.assertEqual(scope.affected(modules, [], roots=["legacy"])[1], {"legacy", "index", "ui", "viewer"})

    def test_test_path_guard_and_review_preview(self):
        test = "tests/gallery.py"
        mapping = deepcopy(MAP)
        for field, invalid in (("test_paths", ["src/main/java/Foo.java"]), ("test_paths", ["tests/"]),
                               ("test_paths", ["tests/../app.py"]), ("reads", ["scope", "scope"]),
                               ("writes", "marks")):
            with self.subTest(field=field, value=invalid), self.assertRaises(ValueError):
                scope.plan(self.s, {"impact_map": {"smoke": ["TC-01"], "modules": {
                    "home": {"paths": ["home"], "cases": ["TC-01"], field: invalid}}}})
        mapping["modules"]["gallery"]["test_paths"] = [test]
        scope.plan(self.s, {"impact_map": mapping})
        with self.assertRaisesRegex(ValueError, "TC-03"):
            case_catalog.plan(self.root, self.s, {"case_assets": {"TC-03": {"scripts": [test]}}})
        self.s.update(stage="test-case-review", case_assets={"TC-02": {"scripts": [test, "tests/new.py"]}})
        self.write("context/test-planning.scope.json", json.dumps({"paths": ["src/star/view", "New.java"]}))
        action = {}
        scope.dispatch(self.s, action, self.git, self.req)
        review = action["delivery"]["mapping_review"]
        self.assertEqual(review["unmapped"], ["New.java", "tests/new.py"])
        self.assertEqual(review["undirected_data"], ["favorites"])
        self.assertEqual(review["reuse_ceiling"], {"cases": 3, "pages": 1, "motion": 1})
        self.assertEqual(action["delivery"]["impact_sha256"], scope.digest(mapping))
        self.s.update(stage="implementation", path_checks_version=1, build_commit=None)
        with self.assertRaisesRegex(ValueError, "没有实现差异"):
            scope.validate(self.s, Diff(test), {"verdict": "pass", "commit": C2})

    def test_mapping_review_reports_unavoidable_full_retest_before_implementation(self):
        self.s["flags"]["page_ids"]["P02"] = "4.1.2"
        self.s["impact_map"]["modules"]["editor"].update(pages=["P01", "P02"], risks=["privacy"])
        for c in self.cases:
            c["priority"] = "P0"
        preview = scope.mapping_review(self.s, self.req)
        self.assertTrue(preview["scope_missing"])
        self.assertEqual(preview["all_pages"], ["editor"])
        self.assertEqual(preview["reuse_ceiling"], {"cases": 0, "pages": 0, "motion": 0})

    def test_local_fix_on_58_pages_vs_global_theme(self):
        pages = {f"P{i:02}": f"4.1.{i}" for i in range(1, 59)}
        cases = [{"id": f"TC-{i:02}", "page_id": f"P{i:02}", "priority": "P1"} for i in range(1, 59)]
        modules = {f"m{i}": {"paths": [f"page{i}.kt"], "cases": [f"TC-{i:02}"], "pages": [f"P{i:02}"]}
                   for i in range(1, 59)}
        modules["m2"]["depends_on"] = ["m1"]
        modules["m2"]["data"] = modules["m3"]["data"] = ["favorites"]
        self.s["flags"]["page_ids"] = pages
        self.s["evidence"]["plan"]["cases"] = cases
        scope.plan(self.s, {"impact_map": {"smoke": ["TC-01"], "modules": modules}})
        result = scope.calculate(self.s, Diff("page1.kt"), C1, C2)
        self.assertEqual(pages.keys() - set(result["pages"]), {"P01", "P02", "P03"})
        self.assertEqual(scope.classify(self.s, ["page1.kt"])["level"], "cross-module")
        self.assertFalse(scope.calculate(self.s, Diff("app/theme.css"), C1, C2)["pages"])
        self.assertEqual(scope.classify(self.s, ["app/theme.css"])["level"], "system")

    def test_sensitive_shared_unmapped_and_unrelated_commits(self):
        for path in ("src/star/permissions.kt", "src/star/theme/style.css", "unknown", "src/star/schema.sql"):
            result = scope.calculate(self.s, Diff(path), C1, C2)
            self.assertTrue(result["full_reasons"])
            self.assertFalse(result["pages"] or result["cases"])
        self.assertFalse(scope.calculate(self.s, self.git, C1, C2)["cases"])
        diff = Diff()
        self.assertEqual(scope.module_work(self.s, diff, C2)["checks"], [])
        diff.paths = None
        self.assertEqual(scope.module_work(self.s, diff, C2)["checks"], ["@unmapped"])
        self.assertEqual(scope.classify(self.s, ["src/star/permissions.kt"])["level"], "high-risk")

    def test_author_identifier_and_authentication_share_routing_and_delta_rules(self):
        self.write("sources/request.md", "只改作者名称")
        route = routing.build(self.root, dict(facts(), basis=[
            dict(source="sources/request.md", finding="只改作者名称")]), req=self.req, git=self.git)
        for file in ("AuthorNameLabel.kt", "BookAuthorId.kt", "author/name.py", "AUTHOR_INFO.xml",
                     "authors/label.py"):
            path = "src/star/" + file
            with self.subTest(path=path):
                self.assertEqual(routing.escalate(route, paths=[path])["level"], "small")
                self.assertEqual(scope.calculate(self.s, Diff(path), C1, C2)["cases"], ["TC-04"])
                self.assertFalse(scope.module_work(self.s, Diff(path), C2)["checks"])
                self.assertTrue(scope._still_valid(MAP["modules"], "editor", [path]))
        for file in ("auth.py", "AuthToken.kt", "AuthOrGuest.kt", "auth/session.ts", "OAuth2Callback.kt", "UserAuth.kt",
                     "authorization.py", "Authorizer.kt", "AuthorisationGate.kt", "AUTHORIZATION.cs",
                     "Authentication.kt", "auth_service.py", "Author/Permissions.kt", "Schema.sql"):
            path = "src/star/" + file
            with self.subTest(path=path):
                self.assertEqual(routing.escalate(route, paths=[path])["level"], "high-risk")
                self.assertFalse(scope.calculate(self.s, Diff(path), C1, C2)["cases"])
                self.assertEqual(scope.module_work(self.s, Diff(path), C2)["checks"], ["star"])
                self.assertFalse(scope._still_valid(MAP["modules"], "editor", [path]))

    def test_verification_distinguishes_mandatory_retests_from_global_changes(self):
        self.s["entry_criteria"] = {"4.1.1": {"blocking": True}}
        scope.prepare_author(self.s, Diff("src/star/Icon.kt"), C2)
        self.s.update(stage="verification", build_commit=C2)
        action = {}
        scope.dispatch(self.s, action, self.git, self.req)
        summary = action["delivery"]["verification_scope"]
        self.assertIn("必验条款", summary["full_reasons"])
        self.assertIn("直接改动", summary["case_reasons"]["TC-01"])
        self.assertIn("冒烟", summary["case_reasons"]["TC-01"])
        for key in ("TC-02", "TC-03"):
            self.assertIn("依赖或共享数据", summary["case_reasons"][key])
        self.assertIn("必验条款", summary["case_reasons"]["TC-04"])
        self.assertEqual(self.s["delta"]["full_reasons"], [])

    def test_mapping_checked_by_independent_reviewer(self):
        for field, item in (("paths", "../app"), ("pages", "P55"), ("depends_on", "unknown")):
            mapping = deepcopy(MAP)
            mapping["modules"]["star"][field] = [item]
            with self.assertRaises(ValueError):
                scope.plan(self.s, {"impact_map": mapping})
        self.s["stage"] = "test-case-review"
        with self.assertRaisesRegex(ValueError, "impact_sha256"):
            scope.validate(self.s, self.git, {"verdict": "pass"})
        scope.validate(self.s, self.git, {"verdict": "pass", "impact_sha256": scope.digest(MAP)})

    def test_no_reuse_for_risk_smoke_current_findings_or_defects(self):
        for extra in ({"priority": "P0"}, {"red_lines": ["R01"]}, {"decisions": ["TD-01"]},
                      {"performance": "first-content"}):
            self.cases[-1].update(extra)
            self.assertFalse(scope.calculate(self.s, Diff("src/star/Icon.kt"), C1, C2)["cases"])
            for key in extra:
                self.cases[-1].pop(key)
        self.s["quality"]["defects"] = {"BUG-001": {"status": "pending-retest", "cases": ["TC-04"]}}
        self.assertFalse(scope.calculate(self.s, Diff("src/star/Icon.kt"), C1, C2)["cases"])
        self.assertNotIn("TC-01", scope.calculate(self.s, Diff("photo/edit"), C1, C2)["cases"])

    def test_early_independent_check_tracks_module_changes(self):
        self.s["impact_map"]["modules"]["star"]["risks"] = ["data"]
        g = Diff("src/star/Favorite.kt")
        author = {"verdict": "pass", "executor": "dev", "commit": C2}
        with self.assertRaisesRegex(ValueError, "module-check"):
            scope.validate(self.s, g, author)
        item = {"module": "star", "author": "dev", "test": "save", "isolation": "isolated",
                "counterexample": "离开后立刻返回", "observation": "状态与持久化相同", **author}
        with self.assertRaisesRegex(ValueError, "隔离"):
            scope.checkpoint(self.req, self.s, dict(item, executor="dev "), g, C2)
        scope.checkpoint(self.req, self.s, dict(item, executor="observer"), g, C2)
        scope.validate(self.s, g, author)
        with self.assertRaisesRegex(ValueError, "module-check"):
            scope.validate(self.s, g, dict(author, commit="d" * 40))

    def test_qa_reuses_verified_result_only_explicitly_and_actual_failure_wins(self):
        self.s["stage"] = "verification"
        self.write(qa_evidence.PLAN, "计划")
        self.s["evidence"]["plan"]["sha256"] = qa_evidence.digest(self.req / qa_evidence.PLAN)
        self.write("evidence.log", "读回完成")
        def record(build, status):
            qa_evidence.collect(self.req, self.s, "TC-04", build=build, environment="desktop", summary="实际",
                                status=status, log=self.req / "evidence.log")
        record(C1, "passed")
        scope.remember(self.s, qa_evidence.manifest(self.req, self.s))
        scope.prepare_author(self.s, Diff("src/star/Icon.kt"), C2)
        self.s["build_commit"] = C2
        archive = qa_evidence.manifest(self.req, self.s)
        self.assertEqual(archive["cases"][-1]["attempts"], 0)
        self.assertEqual(archive["cases"][-1]["inherited_from"], C1)
        self.assertIn("继承", qa_evidence.table(archive))
        self.assertIn("继承", qa_evidence.render(archive))
        self.write("flow/capture.json", '{"cases":{"TC-04":{"recording_ms":1000}}}')
        self.assertEqual(qa_evidence.manifest(self.req, self.s)["cases"][-1]["status"], "unverified")
        self.write("flow/capture.json", '{}')
        self.s["page_bank"] = {"verification": {"P01": {"row": {"case": "TC-04"}}}}
        self.assertIn("P01", fidelity._prior(self.s, "verification"))
        record(C2, "failed")
        self.assertNotIn("P01", fidelity._prior(self.s, "verification"))
        actual = qa_evidence.manifest(self.req, self.s)["cases"][-1]
        self.assertNotIn("inherited_from", actual)
        self.assertEqual(actual["status"], "failed")
        path = self.req / qa_evidence.ROOT / archive["runs"][0]["files"][0]["path"]
        path.write_text("篡改", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "原始证据"):
            qa_evidence.manifest(self.req, self.s)

    def test_incremental_screens_and_motion_recheck_original_digest(self):
        self.write(fidelity.INTENT, json.dumps(samples.INTENT))
        self.write(fidelity.CONTRACT, json.dumps({"P01": samples.SPEC}))
        samples.baseline(self.req, self.s)
        checks = samples.checks(self.req, "implementation", C1, {
            "revision": 0, "fidelity": {"dimensions": fidelity.dimensions(self.s)}})
        fidelity.validate(self.req, self.s, {"verdict": "pass", "commit": C1, "page_checks": checks})
        motion_checks._combine(self.s, {"M01": {"判定": "通过"}}, ["M01"], "自查", C1)
        self.s["stage"] = "fix"
        scope.prepare_author(self.s, Diff("src/star/Icon.kt"), C2)
        action = {"stage": "fix", "inputs": []}
        self.s["baselines"]["requirements"] = {"hashes": {}}
        fidelity.dispatch(action, self.s)
        self.assertEqual(action["fidelity"]["required_pages"], [])
        motion_checks._combine(self.s, {}, ["M01"], "自查", C2)
        receipt = {"verdict": "pass", "commit": C2, "page_checks": {}}
        fidelity.validate(self.req, self.s, receipt)
        self.assertEqual(self.s["page_reviews"]["fix"]["inherited"], {"P01": C1})
        samples.screen(self.req, checks["P01"]["screen"], 73)
        with self.assertRaisesRegex(ValueError, "已变化"):
            fidelity.validate(self.req, self.s, receipt)
        scope.prepare_author(self.s, Diff("photo/editor.kt"), C2)
        with self.assertRaisesRegex(ValueError, "P01"):
            fidelity.validate(self.req, self.s, receipt)
        with self.assertRaisesRegex(ValueError, "M01"):
            motion_checks._combine(self.s, {}, ["M01"], "自查", C2)

    def test_shared_p0_page_closes_scope_regardless_of_order(self):
        for c in self.cases[-2:]:
            c["page_id"] = "P01"
        self.cases[-2]["priority"] = "P0"
        for _ in range(2):
            result = scope.calculate(self.s, Diff("src/star/mark.kt"), C1, C2)
            self.assertFalse(result["pages"] or result["cases"])
            self.cases.reverse()

    def test_partial_motion_and_empty_self_check_table(self):
        from test_motion import observations, DESIGN
        self.s["stage"] = "ux-review"
        self.s["flags"]["motion_ids"] = ["M01", "M02"]
        self.s["quality"]["delivery"] = {}
        sample = observations(self.req, C1)["M01"]
        sample["sha256"] = qa_evidence.digest(self.req / sample["recording"])
        self.s["motion_bank"] = {"ux-review": {"M01": {"build": C1, "row": {"observation": sample}}}}
        self.s["build_commit"] = C2
        receipt = {"verdict": "pass", "conclusions": {motion_checks.REVIEW: "pass"}}
        self.write(motion_checks.SPEC, DESIGN[motion_checks.SPEC])
        receipt["motion_checks"] = {"M02": observations(self.req, C2)["M02"]}
        header = f"动效构建：{C2}\n## 动效验收\n|编号|判定|走查依据|\n|---|---|---|\n"
        self.write(motion_checks.REVIEW, header + "|M02|通过|返回时命中原缩略图|")
        motion_checks.validate(self.req, self.s, receipt)
        self.write(motion_checks.REVIEW, header)
        receipt["motion_checks"] = {}
        motion_checks.validate(self.req, self.s, receipt)
        self.s["stage"] = "fix"
        self.s["motion_bank"]["author"] = self.s["motion_bank"]["ux-review"]
        self.write(motion_checks.SELF, "## 动效自查\n|编号|实现位置|判定|自查依据|\n|---|---|---|---|")
        motion_checks.validate(self.req, self.s, dict(receipt, commit=C2))

    def test_git_rename_reports_source_and_destination(self):
        base = self.init_project()
        self.write_source("old.kt")
        self.run_command("git", "add", "old.kt")
        self.run_command("git", "commit", "-m", "test: 准备旧模块")
        first = self.git.head_commit()
        self.run_command("git", "mv", "old.kt", "next.kt")
        self.run_command("git", "commit", "-m", "test: 移动模块")
        self.assertEqual(set(self.git.changed_files(first, self.git.head_commit())), {"old.kt", "next.kt"})
        self.assertIsNone(self.git.changed_files(self.git.head_commit(), base))

    def write_source(self, name):
        (self.root / name).write_text("source", encoding="utf-8")


class AdaptiveFlowTest(FlowCase):
    def test_switch_auto_keeps_baseline_and_reuses_plan(self):
        self.write("prd.md", (self.req / "prd.md").read_text("utf-8").replace("AI 已确认", "待确认"))
        self.assertEqual(self.flow.start(RID, False, False), [])
        before = self.state()
        self.assertEqual(before["pause"]["kind"], "requirements")
        self.flow.switch_auto(RID)
        self.flow.switch_auto(RID)
        state = self.state()
        self.assertEqual(state["baselines"], before["baselines"])
        self.assertEqual(state["confirmations"], {})
        self.assertEqual(state["mode"], "auto")
        self.assertEqual(state["status"], "running")
        self.assertEqual(self.action()["stage"], "tech-design")
        self.assertEqual(sum(h["result"] == "mode-changed" for h in state["history"]), 1)
        self.assertTrue(self.advance("tech-design", tech_grade="light")[0])
        mapping = {"modules": {"text": {"paths": ["copy.xml"], "cases": ["TC-01"]}}, "smoke": ["TC-01"]}
        self.assertTrue(self.advance("test-planning", impact_map=mapping)[0])
        review = self.action()
        self.assertEqual(review["delivery"]["impact_map"], mapping)
        ok, errors, _ = self.advance("test-case-review", impact_sha256=review["delivery"]["impact_sha256"])
        self.assertTrue(ok, errors)
        self.assertEqual(self.action()["delivery"]["level"], "small")

    def test_failed_author_does_not_move_risk_baseline(self):
        self.start()
        for stage in ("tech-design", "test-planning", "test-case-review"):
            ok, errors, _ = self.advance(stage, **({"tech_grade": "light"} if stage == "tech-design" else {}))
            self.assertTrue(ok, errors)
        self.git.head = C2
        self.git.changed_files = lambda base, head: [] if base == head else ["auth.py"]
        files = dict(HAPPY["implementation"])
        name = "engineering/volvra-code-review.md"
        files[name] = files[name].replace("可合入", "不可合入")
        ok, errors, state = self.advance("implementation", "fail", commit=C2, files=files)
        self.assertTrue(ok, errors)
        self.assertIsNone(state["build_commit"])
        ok, errors, _ = self.advance("implementation", commit=C2)
        self.assertFalse(ok)
        self.assertIn("module-check", str(errors))
        self.flow.module_check(RID, {"commit": C2, "module": "@unmapped", "executor": "observer",
                                     "author": "implementation-session", "test": "revoke", "isolation": "isolated",
                                     "counterexample": "撤权后打开旧图", "observation": "无旧图", "verdict": "pass"})
        ok, errors, _ = self.advance("implementation", commit=C2)
        self.assertTrue(ok, errors)

    def test_manual_pause_does_not_become_authorization(self):
        self.flow.prepare(RID)
        s = self.state()
        s.update(status="paused", pause={"manual": True, "reason": "停止"})
        self.flow.save_state(RID, s)
        self.flow.switch_auto(RID)
        self.assertTrue(self.state()["pause"]["manual"])
        self.assertEqual(self.state()["status"], "paused")
