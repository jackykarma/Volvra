"""提速不跳过覆盖、独立评审、版本核对和需求确认。"""
from copy import deepcopy
from unittest.mock import patch

import change_scope
import entry_spec
import requirement_coverage as coverage
import requirement_plan as plan
import routing
from test_flow import FlowCase, REVIEW_OK, RID, flow
from test_requirement_coverage import CLARIFIED, write_coverage
from test_routed_flow import facts


PRD_REVIEW = "volvra-prd-review.md"


class PlanTest(FlowCase):
    def setUp(self):
        super().setUp()
        self.flow = flow.Flow(self.root, flow.load_json(flow.DEFAULT_CONFIG), self.git)
        self.write("sources/request.md", "只处理到期照片，按名称排序摘要，导出保留编号和格式")
        (self.root / "settings.py").write_text("keep = 30", encoding="utf-8")
        self.data = dict(facts(), changes=["rule"])

    def task(self):
        return self.action()["coverage"]

    def store(self, name, data):
        flow.write_json(self.req / name, data)

    def setup_local(self, *, graph=False):
        self.flow.prepare(RID, routing_data=self.data)
        self.matrix = write_coverage(self.req, self.state()["routing"], brief=True)
        self.matrix["checks"]["数据安全与完整性"] = {"excluded": "只读隔离样本，不修改文件"}
        self.report = flow.load_json(self.req / coverage.REVIEW)
        self.write(PRD_REVIEW, REVIEW_OK)
        if graph:
            challenge = flow.load_json(self.req / coverage.CHALLENGE)
            rows = []
            for n, result in enumerate(("按名称排序", "保留文件编号", "保留文件格式"), 3):
                item, intent = f"C-0{n}", f"I-0{n}"
                challenge["intents"][intent] = dict(source="sources/request.md", text=result)
                self.matrix["intents"][intent] = [item]
                rows.append(f"| {item} | 规则 | 明细 {n} | 已明确 | {result} | sources/request.md |")
                self.matrix["criteria"][f"4.1.{n}"] = dict(self.matrix["criteria"]["4.1.1"],
                                                           items=[item], then=result)
                self.matrix["checks"]["规则"].append(item)
            self.store(coverage.CHALLENGE, challenge)
            self.write("requirement-clarification.md", CLARIFIED.replace("## 2.", "\n".join(rows) + "\n## 2."))
            self.matrix["dependencies"] = {k: [] for k in self.matrix["criteria"]}
            self.matrix["dependencies"]["4.1.3"] = ["4.1.2"]
            self.matrix["checks"]["兼容性"] = ["C-03", "C-04"]
        self.store(coverage.MATRIX, self.matrix)
        self.assertEqual(self.task()["step"], "review")

    def approve(self, *, joint=False, delta=False):
        task = self.task()
        report = dict(self.report, coverage_sha256=task["coverage_sha256"], checked=task["checks_required"])
        if joint:
            report["intent_sha256"] = task["intent_sha256"]
        if delta:
            scope = task["review_scope"]
            report.update(base_sha256=scope["base_sha256"], checked=scope["required"])
        self.store(coverage.REVIEW, report)
        return self.task()

    def draft(self):
        header = (self.req / "prd.md").read_text(encoding="utf-8").split("## 验收要点")[0]
        self.write("prd.md", header)
        lines = self.task()["acceptance_lines"]
        self.write("prd.md", header + "## 验收要点\n" + "\n".join(lines) + "\n")
        return self.task()

    def verdict(self, actor, result="可交付", prior=""):
        digest = self.task()["prd_sha256"]
        review = (prior + "\n## 评审记录\n" + f"评审者：{actor}\n需求修订：0\n隔离情况：已隔离\n"
                  f"覆盖核对：{digest}\n结论：{result}\n")
        self.write(PRD_REVIEW, review)
        return review

    def test_parallel_dispatch_and_risk_precedence(self):
        self.flow.prepare(RID, routing_data=self.data)
        task = self.task()
        self.assertEqual(task["strategy"], "simple")
        self.assertEqual(len(task["parallel"]), 4)
        self.assertEqual([(p["focus"], p["output"]) for p in task["parallel"]
                          if p["skill"] == "volvra-requirement-analysis" and not p["isolation"]],
                         [("analysis", "findings"), ("nonfunctional", "findings")])
        self.assertEqual([p["skill"] for p in task["parallel"] if p["isolation"]], [task["skill"]])
        self.assertEqual(set(task["inputs"]), {"sources/request.md", "settings.py"})
        self.assertNotIn("volvra-impact-analysis", [p["skill"] for p in plan.parallel(facts(existing=False))])
        for overrides, strategy in ((dict(changes=["feature"]), "standard"),
                                    (dict(ui_scope="design", pages=["P01"]), "standard"),
                                    (dict(shared=True), "complex"), (dict(unknowns=["范围"]), "complex"),
                                    (dict(changes=["performance"]), "high-risk"),
                                    (dict(changes=["global", "migration"]), "high-risk"),
                                    (dict(reversible=False), "high-risk")):
            with self.subTest(overrides=overrides):
                self.assertEqual(plan.strategy(routing._route({**self.data, **overrides})), strategy)
        with self.assertRaises(ValueError):
            routing._route(dict(self.data, strategy="simple"))

    def test_joint_review_keeps_seal_both_conclusions_and_confirmation(self):
        self.setup_local()
        intent = self.req / coverage.INTENT
        intent.unlink()
        task = self.task()
        self.assertNotIn("intent_sha256", task)
        self.assertEqual(task["seal_inputs"], ["settings.py", "sources/request.md"])
        self.write(coverage.INTENT, "只处理到期照片")
        self.approve(joint=True)
        self.assertEqual(self.draft()["resume_reviewer"], "reviewer")
        self.assertTrue(self.flow.preflight(RID)[0])
        self.verdict("reviewer")
        self.assertEqual(self.task()["step"], "ready")
        self.write(coverage.INTENT, "改成全部照片")
        self.assertNotIn("resume_reviewer", self.task())
        self.verdict("reviewer")
        self.assertIn("评审者须独立", str(self.flow.preflight(RID)[0]))
        self.verdict("separate")
        self.assertEqual(self.flow.start(RID, False, True), [])
        self.assertEqual(self.action()["pause"]["kind"], "requirements")

    def test_joint_review_only_first_round(self):
        self.setup_local()
        self.approve(joint=True)
        prior = self.verdict("reviewer", "不可交付")
        self.assertEqual(self.task()["skill"], "volvra-prd-writing")
        self.write("prd.md", (self.req / "prd.md").read_text(encoding="utf-8") + "\n## 附录\n补足依据\n")
        self.assertNotIn("resume_reviewer", self.task())
        self.assertIn(PRD_REVIEW, self.task()["review_inputs"])
        self.verdict("reviewer", prior=prior)
        self.assertTrue(self.flow.preflight(RID)[0])
        self.verdict("new-reviewer", prior=prior)
        self.assertEqual(self.flow.preflight(RID)[0], [])

    def test_no_self_review_or_unsealed_joint_review(self):
        self.setup_local()
        self.approve()
        for actor in ("author", "challenge", "reviewer", "无"):
            self.verdict(actor)
            self.assertIn("评审者须独立", str(self.flow.preflight(RID)[0]))
        self.matrix["checks"]["隐私保护"] = ["C-02"]
        self.store(coverage.MATRIX, self.matrix)
        task = self.task()
        self.assertEqual(task["strategy"], "high-risk")
        self.assertNotIn("seal_inputs", task)
        self.approve()
        self.verdict("reviewer")
        self.assertIn("评审者须独立", str(self.flow.preflight(RID)[0]))

    def test_grouped_questions_need_separate_answers(self):
        self.setup_local()
        both = (CLARIFIED.replace("sources/request.md", "Q-02")
                + "| Q-02 | 已超期如何处理 | 保留或清理 | 清理 | 需求方 | 12:00 |\n")
        for bad in (both.replace("| 清理 | 需求方", "| 未答复 | 需求方"),
                    CLARIFIED.replace("sources/request.md", "Q-02")):
            self.write("requirement-clarification.md", bad)
            self.assertIn("Q-02", self.task()["reason"])
            self.assertEqual(self.task()["step"], "clarify")
        self.write("requirement-clarification.md", both)
        self.assertEqual(self.task()["step"], "review")
        self.assertEqual(self.approve()["step"], "prd")

    def test_one_preflight_pass_no_cross_call_cache(self):
        self.setup_local(graph=True)
        task = self.task()
        self.store(coverage.REVIEW, dict(self.report, coverage_sha256=task["coverage_sha256"],
                                         checked=task["checks_required"]))
        details = {}
        with patch.object(entry_spec, "coverage", wraps=entry_spec.coverage) as check:
            self.flow.preflight(RID, details=details)
            self.assertEqual(check.call_count, 1)
        self.assertFalse((self.req / "flow/review/bases").exists())
        self.assertEqual(details["coverage"]["step"], "prd")
        self.matrix["checks"].pop("无障碍")
        self.store(coverage.MATRIX, self.matrix)
        self.assertIn("无障碍", str(self.flow.preflight(RID, details=details)[0]))
        self.assertEqual(details["coverage"]["step"], "clarify")

    def test_different_direct_start_facts_invalidate_preflight(self):
        route = routing.build(self.root, self.data, req=self.req, git=self.git)
        write_coverage(self.req, route, brief=True)
        self.assertEqual(self.flow.preflight(RID, routing_data=self.data)[0], [])
        for change in (dict(changes=["write"]), dict(modules=["another"]), dict(changes=["concurrency"])):
            errors = self.flow.start(RID, False, True, routing_data={**self.data, **change})
            self.assertIn("source_sha256", str(errors))
            self.assertFalse(self.flow.state_path(RID).exists())

    def test_reuse_review_is_bound_to_contract_image_and_motion(self):
        self.data.update(ui_scope="reuse", pages=["P01"])
        ref = "experience/references/old.png"
        contract = "experience/page-contracts.json"
        motion = "experience/motion-spec.md"
        self.store(contract, {"P01": dict(reference=ref, motion_ids=["M01"], forbidden="不改变入口")})
        self.write("product-intent.json", "{}")
        self.write(ref, "旧版画面占位，只测试评审摘要")
        self.write(motion, "保留原有过渡")
        self.setup_local()
        initial = self.approve()
        for path in (contract, ref, motion):
            self.assertIn(path, initial["review_inputs"])
            target = self.req / path
            data = target.read_bytes()
            target.write_bytes(data + b" ")
            self.assertNotEqual(self.task()["prd_sha256"], initial["prd_sha256"])
            target.write_bytes(data)

    def test_shared_precondition_or_state_expands_the_scope(self):
        self.setup_local(graph=True)
        for check in ("前提", "术语与状态", "冲突"):
            original = deepcopy(self.matrix)
            original["checks"][check] = ["C-01", "C-05"]
            modified = deepcopy(original)
            modified["criteria"]["4.1.1"]["given"] = "只含未过期的记录"
            data = flow.load_json(self.req / coverage.CHALLENGE)
            self.assertIsNone(plan.affected(data, modified, original, [check, "兼容性"]))

    def revise_one(self):
        self.setup_local(graph=True)
        self.approve()
        self.matrix["criteria"]["4.1.1"]["method"] = "逐行比对样例"
        self.store(coverage.MATRIX, self.matrix)
        return self.task()["review_scope"]

    def test_incremental_covers_shared_intent_transitive_dependencies_and_shared_quality(self):
        scope = self.revise_one()
        self.assertEqual(scope["mode"], "incremental")
        self.assertEqual(scope["changed"], ["4.1.1"])
        self.assertEqual(set(scope["required"]), {"I-01", "I-02", "D-01", "C-01", "C-02",
                                                 "I-03", "C-03", "I-04", "C-04",
                                                 "4.1.1", "4.1.2", "4.1.3", "4.1.4"})
        self.assertEqual(self.approve(delta=True)["step"], "prd")
        report = flow.load_json(self.req / coverage.REVIEW)
        self.store(coverage.REVIEW, dict(report, checked=[k for k in scope["required"] if k != "4.1.3"]))
        self.assertIn("独立复核遗漏", str(self.flow.preflight(RID)[0]))
        self.store(coverage.REVIEW, report)
        self.draft()
        self.verdict("prd-1")
        self.assertEqual(self.flow.start(RID, False, True), [])
        self.assertIn(scope["base_path"], self.state()["baselines"]["requirements"]["hashes"])
        self.write(scope["base_path"], "{}")
        self.assertEqual(self.action()["action"], "revision-required")

    def test_tampered_or_missing_baseline_requires_full_review(self):
        scope = self.revise_one()
        self.approve(delta=True)
        path = self.req / scope["base_path"]
        record = flow.load_json(path)
        record["criteria"]["4.1.5"]["method"] = "改写对照"
        self.store(scope["base_path"], record)
        for _ in range(2):
            task = self.task()
            self.assertEqual(task["review_scope"]["mode"], "full")
            self.assertEqual(task["step"], "review")
            path.unlink(missing_ok=True)
        self.assertEqual(self.approve()["step"], "prd")

    def test_incremental_excludes_both_prior_and_current_reviewers(self):
        self.data["changes"] = ["feature"]
        self.revise_one()
        self.report["reviewer"] = "delta-reviewer"
        self.approve(delta=True)
        self.draft()
        for actor in ("reviewer", "delta-reviewer"):
            self.verdict(actor)
            self.assertIn("评审者须独立", str(self.flow.preflight(RID)[0]))
        self.verdict("prd-reviewer")
        self.assertEqual(self.flow.preflight(RID)[0], [])

    def test_only_local_scenario_changes_can_reuse_full_review(self):
        self.revise_one()
        m = deepcopy(self.matrix)
        for change in ("blocking", "items", "dependency", "checks", "unbounded", "dangling"):
            data = deepcopy(m)
            if change == "blocking":
                data["criteria"]["4.1.1"]["blocking"] = False
            elif change == "items":
                data["criteria"]["4.1.1"]["items"].append("C-02")
            elif change == "dependency":
                data["dependencies"]["4.1.3"] = []
            elif change == "checks":
                data["checks"]["合规性"] = dict(excluded="改变排除依据")
            elif change == "unbounded":
                data["criteria"]["4.1.1"]["method"] = "参照 4.1.5 回读结果"
            else:
                data["dependencies"]["4.1.1"] = ["4.1.9"]
            self.store(coverage.MATRIX, data)
            task = self.task()
            if change == "dangling":
                self.assertEqual(task["step"], "clarify")
            else:
                self.assertEqual(task["review_scope"]["mode"], "full", change)
        self.store(coverage.MATRIX, m)
        text = (self.req / "requirement-clarification.md").read_text(encoding="utf-8")
        self.write("requirement-clarification.md", text.replace("12:00", "12:01"))
        self.assertEqual(self.task()["review_scope"]["mode"], "full")

    def test_existing_version_one_remains_separate_and_compatible(self):
        self.flow.prepare(RID, routing_data=self.data)
        state = self.state()
        route = state["routing"]
        route["coverage_version"] = 1
        state["history"][0]["route_sha256"] = change_scope.digest(route)
        self.flow.save_state(RID, state)
        self.flow.revise(RID, "requirements", "原单修订", routing_data=self.data, expected_revision=0)
        route = self.state()["routing"]
        self.assertEqual(route["coverage_version"], 1)
        self.assertNotIn("strategy", self.task())
        write_coverage(self.req, route, revision=1, brief=True)
        review = (self.req / PRD_REVIEW).read_text(encoding="utf-8")
        self.write(PRD_REVIEW, review.replace("- 评审者：prd-1\n", ""))
        self.assertEqual(self.flow.preflight(RID)[0], [])

    def test_unknown_protocol_cannot_skip_coverage(self):
        self.flow.prepare(RID, routing_data=self.data)
        state = self.state()
        for version in (True, 99, None):
            state["routing"]["coverage_version"] = version
            state["history"][0]["route_sha256"] = change_scope.digest(state["routing"])
            self.flow.save_state(RID, state)
            with self.assertRaisesRegex(flow.FlowError, "入口协议"):
                self.action()

    def test_parallel_save_during_start_cannot_mix_two_versions(self):
        self.setup_local()
        self.approve()
        self.verdict("prd-final")
        self.assertEqual(self.flow.preflight(RID)[0], [])
        def save_changed_matrix(branch):
            self.matrix["criteria"]["4.1.2"]["blocking"] = False
            self.store(coverage.MATRIX, self.matrix)
        with patch.object(self.git, "ensure_branch", side_effect=save_changed_matrix):
            self.assertIn("核对与归档之间变化", str(self.flow.start(RID, False, True)))
        self.assertEqual(self.state()["status"], "preparing")
        self.assertNotIn("entry_criteria", self.state())
        self.assertEqual(self.task()["step"], "review")
