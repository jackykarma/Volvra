"""复现旧版中验证失败被门禁拒绝，随后修订技术方案丢失缺陷台账。"""
from copy import deepcopy
from unittest.mock import patch

import flow_reconcile as reconcile
from test_design_guards import REFUTED, SAFE
from test_flow import C1, C2, DEFECT, ENGINEERING_PLAN, FIX, HAPPY, ISSUE, K1, RETEST, RID, FlowCase, flow


EXCEPTION = {"case": "TC-092", "kind": "test-case", "owner": "QA",
             "reason": "再次点按取消选择", "next_step": "区分首次选择与重复点按后复测"}


class HistoricalFailure(FlowCase):
    def setUp(self):
        super().setUp()
        self.start_legacy()
        self.assertTrue(self.advance("tech-design", tech_grade="light")[0])
        files = dict(HAPPY["test-planning"])
        case = files["quality/test-cases.md"].split("### TC-01")[1]
        files["quality/test-cases.md"] += "\n### TC-092" + case
        self.assertTrue(self.advance("test-planning", files=files)[0])
        for stage in ("test-case-review", "implementation"):
            self.assertTrue(self.advance(stage)[0])
        for key in ("TC-01", "TC-092"):
            self.flow.record_evidence(RID, key, build=C1, environment="隔离环境", summary="与回读不符",
                                      status="failed", **self.sample_evidence(True))
        for _ in range(2):
            ok, errors, state = self.advance("verification", "fail", collect=False, blocking_issues=[ISSUE],
                                           files={**HAPPY["verification"], "quality/defects.md": DEFECT})
            self.assertFalse(ok)
            self.assertIn("TC-092", str(errors))
        # 模拟旧版没有 pending_findings，修订时清除了计划、验证任务和提测构建。
        state["quality"].pop("pending_findings")
        self.flow.save_state(RID, state)
        self.flow.revise(RID, "tech", "证据推翻了原来的设计假设")
        self.old = self.state()
        self.old.update(status="paused", stage="tech-design", loops={"tech-design": 3},
                        pause={"stage": "tech-design", "reason": "tech-design 回环超过 2 次", "needs_answer": False})
        self.old["history"].append({"stage": "tech-design", "result": "fail"})
        self.source = self.req / "flow/receipts/verification-2.json"

    def receipt(self, **changes):
        task = reconcile.task(self.req, self.old)
        self.assertIsNotNone(task)
        binding = {k: task[k] for k in ("step", "revision", "attempt", "build", "receipt_sha256", "report_sha256")}
        return {**binding, "executor": "independent-qa", "isolation": "isolated", "result": "restored",
                "case_exceptions": [EXCEPTION], **changes}

    def test_replays_only_the_last_rejected_receipt_and_never_advances_the_flow(self):
        original = deepcopy(self.old)
        before = self.source.read_bytes()
        with patch("qa_evidence.manifest", side_effect=AssertionError("派发不能核验全部原件")):
            task = reconcile.task(self.req, self.old)
            self.assertIsNotNone(task)
            self.assertEqual((task["step"], task["revision"], task["attempt"], task["build"]),
                             ("reconcile", 0, 2, C1))
            self.assertEqual(task["issues"], {"BUG-01": "P0"})
            self.assertEqual(task["exception_cases"], ["TC-092"])
        self.assertEqual(self.old, original)
        data = self.receipt()
        reconcile.submit(self.req, self.old, data, "now")
        ledger = self.old["quality"]
        self.assertEqual(ledger["verified"], {"revision": 0, "build": C1, "failed": 2})
        self.assertEqual(ledger["defects"]["BUG-01"]["status"], "open")
        self.assertEqual(ledger["defects"]["BUG-01"]["history"][0]["attempt"], 2)
        self.assertEqual(ledger["exceptions"]["TC-092"]["revision"], 0)
        self.assertNotIn("delivery", ledger)
        self.assertNotIn("pending_findings", ledger)
        self.assertEqual(self.source.read_bytes(), before)
        self.assertEqual({**self.old, "quality": original["quality"]}, original)
        self.assertIsNone(reconcile.task(self.req, self.old))
        with self.assertRaises(ValueError):
            reconcile.submit(self.req, self.old, data, "again")

    def test_legacy_resume_requires_audit_even_without_engineering(self):
        self.assertNotIn("engineering", self.old)
        self.flow.save_state(RID, self.old)
        task, = self.action()["recovery"]["runnable"]
        self.assertEqual(task["step"], "reconcile")
        self.assertEqual(task["guide"], "docs/design/paused-work.md")
        with self.assertRaisesRegex(flow.FlowError, "先登记旧版验证失败"):
            self.flow.resume(RID, "改用新的测试方案")
        self.assertEqual(self.state(), self.old)
        self.flow.support(RID, self.receipt())
        self.assertEqual(self.action()["recovery"]["runnable"], [])
        self.flow.resume(RID, "改用新的测试方案")
        self.assertEqual(self.state()["status"], "running")
        self.assertEqual(self.state()["quality"]["defects"]["BUG-01"]["status"], "open")

    def test_rejects_wrong_binding_missing_correction_and_reused_context_atomically(self):
        original = deepcopy(self.old)
        for change in ({"case_exceptions": []}, {"build": C2}, {"attempt": 1}, {"revision": 1},
                       {"isolation": "degraded"}, {"executor": "verification-session"},
                       {"executor": "acceptance-session"}, {"result": "pass"}):
            with self.subTest(change=change), self.assertRaises(ValueError):
                reconcile.submit(self.req, self.old, self.receipt(**change), "now")
            self.assertEqual(self.old, original)

    def test_stale_report_receipt_plan_or_evidence_cannot_create_an_entry(self):
        original = deepcopy(self.old)
        for path in (self.source, self.req / "quality/defects.md", self.req / "quality/test-cases.md",
                     next((self.req / "quality/evidence").rglob("*.log"))):
            data = self.receipt()
            before = path.read_bytes()
            try:
                path.write_bytes(before + b" ")
                with self.subTest(path=path.name), self.assertRaises(ValueError):
                    reconcile.submit(self.req, self.old, data, "now")
                self.assertEqual(self.old, original)
            finally:
                path.write_bytes(before)

    def test_never_overwrites_accepted_results_or_unrelated_history(self):
        for entry in ({"defects": {"BUG-02": {}}}, {"verified": {"build": C2}}, {"pending_findings": {"X": {}}}):
            state = deepcopy(self.old)
            state["quality"].update(entry)
            self.assertIsNone(reconcile.task(self.req, state))
        self.old["history"].append({"stage": "verification", "result": "pass"})
        self.assertIsNone(reconcile.task(self.req, self.old))

    def test_unrecoverable_without_source_stays_blocked_until_restored(self):
        before = self.source.read_bytes()
        self.source.unlink()
        data = self.receipt(result="unrecoverable", reason="原回执缺失", next_step="核对归档备份", case_exceptions=[])
        reconcile.submit(self.req, self.old, data, "now")
        self.assertTrue(reconcile.task(self.req, self.old)["retry_only"])
        with self.assertRaises(ValueError):
            reconcile.check_release(self.old)
        self.source.write_bytes(before)
        reconcile.submit(self.req, self.old, self.receipt(), "later")
        self.assertEqual(self.old["quality"]["reconciliation"]["result"], "restored")
        self.assertEqual(self.old["quality"]["reconciliation_history"][0]["result"], "unrecoverable")

    def test_unrecoverable_requires_fresh_independent_verification_including_original_scope(self):
        path = next((self.req / "quality/evidence").rglob("*.log"))
        path.unlink()
        reason = {"result": "unrecoverable", "reason": "旧日志丢失", "next_step": "重新构造同场景验证",
                  "case_exceptions": []}
        with self.assertRaises(ValueError):
            reconcile.submit(self.req, self.old, self.receipt(**{**reason, "next_step": "无"}), "now")
        reconcile.submit(self.req, self.old, self.receipt(**reason), "now")
        ledger = self.old["quality"]
        self.assertEqual(ledger["reconciliation"]["required_cases"], ["TC-01", "TC-092"])
        self.assertEqual(ledger["defects"], {})
        self.assertNotIn("verified", ledger)
        self.old.update(build_commit=C2, completed=["verification"])
        ledger["verified"] = {"revision": 1, "build": C2}
        ledger["delivery"] = {"tasks": {"acceptance": {"result": "passed"}},
                              "cases": {"TC-01": "passed", "TC-092": "passed"}}
        closed = {"status": "closed", "stage": "verification", "revision": 1, "build": C2}
        bug = {"severity": "P0", "status": "closed", "history": [closed], "cases": ["TC-01"],
               "report": {"title": "提前清理照片"}}
        ledger["defects"] = {"BUG-01": bug}
        reconcile.check_release(self.old)
        for mapping, key, value in ((bug, "severity", "P1"), (bug, "status", "open"), (bug, "cases", []),
                                    (bug["report"], "title", "另一张同编号单"), (closed, "revision", 0),
                                    (closed, "build", C1), (ledger["delivery"]["cases"], "TC-092", "unverified"),
                                    (ledger["delivery"], "degraded", True), (ledger["verified"], "build", C1),
                                    (ledger, "red_line_gaps", {"R01": ["TC-092"]})):
            with self.subTest(key=key, value=value), patch.dict(mapping, {key: value}), self.assertRaises(ValueError):
                reconcile.check_release(self.old)

    def test_old_receipt_cannot_replace_reviewed_defects_during_a_manual_retry(self):
        data = self.receipt(result="unrecoverable", reason="证据需要找回", next_step="找回原件", case_exceptions=[])
        reconcile.submit(self.req, self.old, data, "now")
        before = deepcopy(self.old)
        self.source.write_bytes(self.source.read_bytes() + b" ")
        with self.assertRaises(ValueError):
            reconcile.submit(self.req, self.old, self.receipt(), "later")
        self.assertEqual(self.old, before)

    def new_verification_after_loss(self):
        root = self.req / "quality/evidence"
        lost = next(root.rglob("*.log"))
        original = flow.qa_evidence.digest(lost)
        lost.unlink()
        self.flow.save_state(RID, self.old)
        data = self.receipt(result="unrecoverable", reason="原始日志丢失", next_step="重跑全部关联用例",
                            case_exceptions=[])
        self.flow.support(RID, data)
        self.flow.resume(RID, "已明确原阻塞范围，按新方案重验")
        plan = {**HAPPY["test-planning"], "quality/test-cases.md":
                (self.req / "quality/test-cases.md").read_text(encoding="utf-8")}
        for stage, params in (("tech-design", {"tech_grade": "light"}), ("test-planning", {"files": plan}),
                              ("test-case-review", {}), ("implementation", {"commit": C2})):
            ok, errors, _ = self.advance(stage, **params)
            self.assertTrue(ok, errors)
        self.record_cases(C2, first_failed=True)
        return root, lost, original

    def record_cases(self, build, first_failed=False):
        for case in ("TC-01", "TC-092"):
            fail = first_failed and case == "TC-01"
            self.flow.record_evidence(RID, case, build=build, environment="隔离环境", summary="新构建回读",
                                      status="failed" if fail else "passed", **self.sample_evidence(fail))

    def test_historical_loss_preserves_new_execution_and_requires_formal_retest(self):
        root, lost, original = self.new_verification_after_loss()
        self.flow.evidence_report(RID)
        audit = self.state()["quality"]["reconciliation"]
        relative = lost.relative_to(root).as_posix()
        self.assertEqual(audit["missing_files"][relative]["sha256"], original)
        manifest = flow.load_json(root / "manifest.json")
        historical = next(r for r in manifest["runs"] if r.get("missing_files"))
        self.assertEqual(historical["status"], "failed")
        self.assertEqual(historical["missing_files"][0]["path"], relative)
        html = (root / "index.html").read_text(encoding="utf-8")
        self.assertIn("历史附件缺失", html)
        self.assertNotIn('href="' + relative + '"', html)
        ok, errors, state = self.advance("verification", "fail", collect=False, commit=C2, blocking_issues=[ISSUE],
                                         files={**HAPPY["verification"], "quality/defects.md": DEFECT})
        self.assertTrue(ok, errors)
        with self.assertRaises(ValueError):
            reconcile.check_release(state)
        self.git.commits.add(K1)
        self.assertTrue(self.advance("fix", commit=K1, fixes=[FIX])[0])
        self.record_cases(K1)
        files = {**HAPPY["verification"], "quality/retest.md": RETEST.replace(C1[:7], C2[:7])}
        ok, errors, state = self.advance("verification", files=files, collect=False, commit=K1)
        self.assertTrue(ok, errors)
        self.assertEqual(state["quality"]["defects"]["BUG-01"]["status"], "closed")
        reconcile.check_release(state)
        for stage in ("product-acceptance", "quality-review", "release-gate"):
            ok, errors, _ = self.advance(stage, commit=K1)
            self.assertTrue(ok, errors)

    def test_later_loss_cannot_extend_the_frozen_exception(self):
        first, second = (self.req / "quality/evidence").rglob("*.log")
        first.unlink()
        data = self.receipt(result="unrecoverable", reason="原始日志丢失", next_step="新构建复核", case_exceptions=[])
        reconcile.submit(self.req, self.old, data, "now")
        before = deepcopy(self.old)
        second.unlink()
        with self.assertRaisesRegex(ValueError, "旧附件缺口已登记"):
            reconcile.submit(self.req, self.old, data, "later")
        self.assertEqual(self.old, before)

    def test_absence_is_bound_to_original_run_file_and_digest_only(self):
        root, lost, _ = self.new_verification_after_loss()
        state = self.state()
        for mismatch in ({"revision": 0}, {"build_commit": C1}):
            with self.subTest(mismatch=mismatch), self.assertRaises(ValueError):
                flow.qa_evidence.manifest(self.req, {**state, **mismatch})
        for revision in ("r0", "r1"):
            for file in (next((root / revision).rglob("result.json")), next((root / revision).rglob("*.log"))):
                before = file.read_bytes()
                try:
                    file.write_bytes(b"changed")
                    with self.assertRaises(ValueError):
                        flow.qa_evidence.manifest(self.req, state)
                    file.unlink()
                    with self.assertRaises(ValueError):
                        flow.qa_evidence.manifest(self.req, state)
                finally:
                    file.write_bytes(before)
        lost.write_bytes(b"changed")
        with self.assertRaises(ValueError):
            flow.qa_evidence.manifest(self.req, state)
        lost.unlink()
        binding = state["quality"]["reconciliation"]["missing_files"][lost.relative_to(root).as_posix()]
        for field in ("run", "sha256", "run_sha256"):
            with patch.dict(binding, {field: "wrong"}), self.assertRaises(ValueError):
                flow.qa_evidence.manifest(self.req, state)
        flow.qa_evidence.manifest(self.req, state)


class RedLineRecovery(FlowCase):
    def test_paused_flow_preserves_failed_red_line_tasks_and_refuted_defects(self):
        head = self.init_project()
        self.start()
        files = dict(HAPPY["test-planning"])
        text = files["quality/test-cases.md"] + "\n- 红线：R01\n- 验证决策：TD-001\n"
        files["quality/test-cases.md"] = text + "\n### TC-092" + text.split("### TC-01")[1]
        for stage, params in (("tech-design", {"tech_grade": "full", "design_guards": SAFE}),
                              ("tech-review", {}), ("design-challenge", {}), ("test-planning", {"files": files}),
                              ("test-case-review", {}), ("implementation", {}), ("engineering-review", {})):
            if stage == "implementation":
                head = self.commit_implementation()
                self.review_retention(head)
            ok, errors, _ = self.advance(stage, commit=head, **params)
            self.assertTrue(ok, errors)
        for kind, command in ENGINEERING_PLAN["commands"].items():
            self.flow.engineering_check(RID, kind, "PC", command)
        self.assertTrue(self.advance("build-check", commit=head)[0])
        for key in ("TC-01", "TC-092"):
            self.flow.record_evidence(RID, key, build=head, environment="隔离环境", summary="回读失败",
                                      status="failed", **self.sample_evidence(True))
        ok, errors, state = self.advance(
            "verification", "fail", commit=head, collect=False, blocking_issues=[ISSUE],
            files={**HAPPY["verification"], "quality/defects.md": DEFECT},
            decision_updates=[dict(REFUTED, id="TD-001", defects=["BUG-01"])])
        self.assertFalse(ok)
        self.assertIn("TC-092", str(errors))
        state["quality"].pop("pending_findings")
        self.flow.save_state(RID, state)
        state = self.flow.revise(RID, "tech", "重新评估写入保护")
        state.update(status="paused", pause={"source": "loop", "stage": "tech-design", "needs_answer": False})
        self.flow.save_state(RID, state)
        task, = self.action()["recovery"]["runnable"]
        self.assertEqual(task["step"], "reconcile")
        data = {**{k: task[k] for k in reconcile.BINDING}, "result": "restored", "isolation": "isolated",
                "executor": "independent-reconcile", "case_exceptions": [EXCEPTION]}
        with self.assertRaises(flow.FlowError):
            self.flow.support(RID, {**data, "executor": "implementation-session"})
        updated = self.flow.support(RID, data)
        ledger = updated["quality"]
        self.assertEqual(ledger["defects"]["BUG-01"]["red_lines"], ["R01"])
        self.assertEqual(ledger["red_line_gaps"], {"R01": ["TC-092"]})
        self.assertEqual(ledger["reconciliation"]["refuted_defects"], ["BUG-01"])
        self.assertIsNone(updated["build_commit"])
        self.assertNotIn("plan", updated["evidence"])
        self.assertEqual(updated["status"], "paused")
