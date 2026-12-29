"""既有需求的取证、归档及准出门禁。只用临时项目和本机测试命令。"""
import re
import sys
from unittest.mock import patch

from test_flow import C1, C2, DEFECT, FIX, HAPPY, ISSUE, RETEST, RID, FlowCase, flow


class EvidenceTest(FlowCase):
    def setup_plan(self, plan=None):
        self.start_legacy()
        self.advance("tech-design", tech_grade="light")
        files = dict(HAPPY["test-planning"])
        if plan is not None:
            files["quality/test-cases.md"] = plan
        return self.advance("test-planning", files=files)

    def ready(self):
        ok, errors, _ = self.setup_plan()
        self.assertTrue(ok, errors)
        self.assertTrue(self.advance("test-case-review")[0])
        self.assertTrue(self.advance("implementation")[0])

    def record(self, **kwargs):
        args = dict(build=C1, environment="测试环境", summary="清理任务执行", status="passed")
        args.update(kwargs)
        return self.flow.record_evidence(RID, "TC-01", **args)

    def verify(self, result=None, verdict="pass"):
        table = self.report_table() if result is None else result
        files = dict(HAPPY["verification"])
        files["quality/acceptance-test.md"] = "结论：可交出\n构建 {c7}\n" + table
        if verdict == "fail":
            files["quality/defects.md"] = DEFECT
        if "quality/retest.md" in self.action()["artifacts"]:
            files["quality/retest.md"] = RETEST
        return self.advance("verification", verdict, files=files, collect=False, commit=self.state()["build_commit"],
                            blocking_issues=[ISSUE] if verdict == "fail" else [])

    def test_results_links_resolve_in_the_archive_and_in_reports(self):
        self.ready()
        self.record(**self.sample_evidence())
        root = self.req / "quality/evidence"
        standalone = (root / "results.md").read_text(encoding="utf-8")
        embedded = self.report_table()
        result, = root.rglob("result.json")
        for folder, text in ((root, standalone), (root.parent, embedded)):
            links = re.findall(r"\]\(([^)]+)\)", text)
            self.assertEqual([folder / link for link in links], [result, result])
        self.assertEqual(embedded, flow.qa_evidence.table(flow.load_json(root / "manifest.json")))
        for table in (standalone, embedded + standalone):
            with self.subTest(table=table):
                ok, errors, _ = self.verify(table)
                self.assertFalse(ok)
                self.assertIn("evidence/", str(errors))
        self.assertTrue(self.verify()[0])

    def test_legacy_archive_is_valid_but_mixed_or_changed_results_are_rejected(self):
        self.ready()
        self.record(**self.sample_evidence())
        path = self.req / "quality/evidence/results.md"
        original = path.read_text(encoding="utf-8")
        legacy = self.report_table()
        for changed in (original.replace("](./", "](evidence/", 1),
                        original.replace("result.json", "other.json"),
                        legacy.replace("通过", "未验证")):
            with self.subTest(changed=changed), self.assertRaisesRegex(ValueError, "判定表"):
                path.write_text(changed, encoding="utf-8")
                flow.qa_evidence.validate(self.req, self.state(), "verification")
        path.write_text(legacy, encoding="utf-8")
        self.flow.evidence_report(RID)
        self.assertEqual(path.read_text(encoding="utf-8"), original)
        self.assertTrue(self.verify(legacy)[0])
        flow.qa_evidence.validate(self.req, self.state(), "quality-review")

    def test_rebuilding_a_handed_off_legacy_table_preserves_its_digest(self):
        self.ready()
        self.record(**self.sample_evidence())
        path = self.req / "quality/evidence/results.md"
        path.write_text(self.report_table(), encoding="utf-8")
        old = path.read_bytes()
        self.assertTrue(self.verify()[0])
        path.unlink()
        self.flow.evidence_report(RID)
        self.assertEqual(path.read_bytes(), old)
        self.assertEqual(self.action()["stage"], "product-acceptance")

    def test_rebuild_keeps_non_native_line_endings_for_all_handed_off_files(self):
        self.ready()
        self.record(**self.sample_evidence())
        root = self.req / "quality/evidence"
        paths = [root / name for name in flow.qa_evidence.OUTPUTS]
        eol = "\n" if sys.platform == "win32" else "\r\n"
        for path in paths:
            text = self.report_table() if path.name == "results.md" else path.read_text(encoding="utf-8")
            path.write_bytes(text.replace("\n", eol).encode())
        fixed = [path.read_bytes() for path in paths]
        self.assertTrue(self.verify()[0])
        self.flow.evidence_report(RID)
        self.assertEqual([path.read_bytes() for path in paths], fixed)
        self.assertEqual(self.action()["stage"], "product-acceptance")

    def test_plan_requires_all_clauses(self):
        ok, errors, _ = self.setup_plan(HAPPY["test-planning"]["quality/test-cases.md"].replace("、4.1.2", ""))
        self.assertFalse(ok)
        self.assertIn("4.1.2", str(errors))

    def test_no_evidence_even_if_report_claims_pass(self):
        self.ready()
        ok, errors, _ = self.verify("4.1.1 通过\n4.1.2 通过\n")
        self.assertFalse(ok)
        self.assertIn("TC-01", str(errors))

    def test_build_and_plan_are_fixed_before_execution(self):
        self.ready()
        with self.assertRaisesRegex(flow.FlowError, "构建"):
            self.record(build=C2)
        self.write("quality/test-cases.md", "换了用例")
        with self.assertRaisesRegex(flow.FlowError, "用例"):
            self.record()

    def test_command_failure_cannot_be_overwritten_by_retry(self):
        self.ready()
        def execute(code):
            script = ("import os, pathlib\n"
                      "p = pathlib.Path(os.environ['VOLVRA_EVIDENCE_DIR'])\n"
                      "(p / 'readback.json').write_text('{\"expected\":false,\"actual\":false}')\n"
                      f"exit({code})")
            return self.record(command=[sys.executable, "-c", script], status=None)
        self.assertEqual(execute(1)["status"], "failed")
        self.assertEqual(execute(0)["status"], "passed")
        manifest = flow.load_json(self.req / "quality/evidence/manifest.json")
        self.assertEqual([item["run"] for item in manifest["runs"]], [1, 2])
        self.assertEqual(manifest["cases"][0]["status"], "unstable")
        ok, errors, _ = self.verify()
        self.assertFalse(ok)
        self.assertIn("fail", str(errors))
        self.assertTrue(self.verify(verdict="fail")[0])
        self.assertEqual(self.action()["stage"], "fix")

    def test_gap_must_be_reported_and_prevents_unconditional_release(self):
        self.ready()
        self.record(status="unverified", summary="数据库不可访问")
        table = self.report_table()
        self.assertFalse(self.verify(table.replace("未验证", "通过"))[0])
        self.assertTrue(self.verify()[0])
        self.advance("product-acceptance")
        self.assertTrue(self.advance("quality-review")[0])
        self.assertFalse(self.advance("release-gate")[0])
        bold = {"quality/volvra-release-gate.md": "准出建议： **建议放行** 绑定 {c7}\n" + table}
        self.assertFalse(self.advance("release-gate", files=bold)[0])
        files = {"quality/volvra-release-gate.md": "准出建议：建议不放行 绑定 {c7}\n" + table}
        self.assertTrue(self.advance("release-gate", "fail", files=files)[0])

    def test_unmodified_data_required_through_release(self):
        self.ready()
        self.assertTrue(self.advance("verification")[0])
        self.advance("product-acceptance")
        self.assertTrue(self.advance("quality-review")[0])
        log, = (self.req / "quality/evidence").rglob("*.log")
        log.write_text("修改过的结果", encoding="utf-8")
        ok, errors, _ = self.advance("release-gate")
        self.assertFalse(ok)
        self.assertIn(log.name, str(errors))

    def test_incomplete_and_invalid_recording_never_pass(self):
        plan = HAPPY["test-planning"]["quality/test-cases.md"].replace("data", "data,interaction")
        self.assertTrue(self.setup_plan(plan)[0])
        self.assertTrue(self.advance("test-case-review")[0])
        self.advance("implementation")
        self.assertEqual(self.record(**self.sample_evidence())["status"], "unverified")
        video = self.req / "bad.mp4"
        video.write_bytes(b"".join(b"\x00\x00\x00\x30" + kind + bytes(40)
                                  for kind in (b"ftyp", b"moov", b"mdat")))
        result = self.record(recording=[video], **self.sample_evidence())
        self.assertEqual(result["status"], "unverified")
        self.assertIn("recording", result["summary"])

    def test_mismatch_overrules_manual_pass_and_short_hash_cannot_bypass_fix(self):
        self.ready()
        result = self.record(**self.sample_evidence(failed=True))
        self.assertEqual(result["status"], "failed")
        self.assertTrue(self.verify(verdict="fail")[0])
        self.git.commits.add(C1[:7])
        self.assertFalse(self.advance("fix", commit=C1[:7])[0])
        self.assertTrue(self.advance("fix", commit=C2, fixes=[FIX])[0])
        self.assertFalse(self.verify()[0])
        self.record(build=C2, **self.sample_evidence())
        self.assertTrue(self.verify()[0])
        data = flow.load_json(self.req / "quality/evidence/manifest.json")
        self.assertEqual([r["build"] for r in data["runs"]], [C1, C2])
        self.assertEqual(data["runs"][0]["definition"]["clauses"], ["4.1.1", "4.1.2"])

    def test_mutations_unregistered_links_and_missing_files(self):
        self.ready()
        self.record(**self.sample_evidence())
        root = self.req / "quality/evidence"
        table = self.report_table()
        ok, errors, _ = self.verify(table + "\n[截图](evidence/never.png)")
        self.assertFalse(ok)
        self.assertIn("never.png", str(errors))
        self.write("quality/evidence/manifest.json", "{}")
        self.assertFalse(self.verify()[0])
        self.flow.evidence_report(RID)
        png, = root.rglob("*.png")
        png.unlink()
        ok, errors, _ = self.verify()
        self.assertFalse(ok)
        self.assertIn(png.name, str(errors))

    def test_specialist_report_cannot_contradict_observation(self):
        plan = HAPPY["test-planning"]["quality/test-cases.md"].replace("data", "api")
        self.assertTrue(self.setup_plan(plan)[0])
        self.assertTrue(self.advance("test-case-review")[0])
        self.advance("implementation")
        self.record(**self.sample_evidence())
        files = {**HAPPY["verification"], "quality/integration-test.md": "{c7}\n{results}\n用例TC-01未通过"}
        ok, errors, _ = self.advance("verification", files=files, collect=False)
        self.assertFalse(ok)
        self.assertIn("integration-test", str(errors))

    def test_extra_clause_and_case_verdicts_cannot_contradict_table(self):
        self.ready()
        self.record(**self.sample_evidence())
        table = self.report_table()
        for extra in ("4.1.1 未通过", "TC-01 失败"):
            ok, errors, _ = self.verify(table + extra)
            self.assertFalse(ok)
            self.assertIn("判定与执行记录不一致", str(errors))

    def test_release_environment_versions_are_not_clause_verdicts(self):
        self.ready()
        self.record(**self.sample_evidence())
        data = flow.qa_evidence.manifest(self.req, self.state())
        table = flow.qa_evidence.table(data)
        note = ("本轮在 Windows 11 10.0.26300、Python 3.14.2 上执行。复核了[清单](evidence/manifest.json)、"
                "[索引](evidence/index.html)和 12 份原件，72 项实测值与日志和预期一致。没有失败、重试、跳过或隔离的用例。")
        body = f"构建 {C1}\n{table}\n{note}"
        self.write(flow.qa_evidence.RELEASE, body)
        flow.qa_evidence.check_report(self.req, flow.qa_evidence.RELEASE, data)
        for claim in ("Python 3.14.2 上条款 4.1.1 未通过", "条款 9.9.9 通过", "TC-999 通过", "9.9.9 未验证"):
            with self.subTest(claim=claim), self.assertRaisesRegex(ValueError, "判定与执行记录不一致"):
                self.write(flow.qa_evidence.RELEASE, body + "\n" + claim)
                flow.qa_evidence.check_report(self.req, flow.qa_evidence.RELEASE, data)

    def test_parallel_writer_cannot_overwrite_prior_state(self):
        self.ready()
        save = self.flow.save_state
        def nested(rid, state):
            with self.assertRaisesRegex(flow.FlowError, "稍后重试"):
                self.flow.pause(RID, "并发更新")
            save(rid, state)
        with patch.object(self.flow, "save_state", side_effect=nested):
            self.record(**self.sample_evidence())
        self.assertTrue(self.verify()[0])

    def test_interrupted_failed_run_blocks_old_pass(self):
        self.ready()
        self.record(**self.sample_evidence())
        with patch.object(self.flow, "save_state", side_effect=OSError("disk full")):
            with self.assertRaisesRegex(flow.FlowError, "disk full"):
                self.record(**self.sample_evidence(failed=True))
        ok, errors, _ = self.verify()
        self.assertFalse(ok)
        self.assertIn("run-002", str(errors))
        cases = self.flow.evidence_report(RID, recover=True)
        self.assertEqual(cases[0]["status"], "failed")
        self.assertEqual(self.record(**self.sample_evidence())["case_status"], "unstable")

    def test_recovery_never_turns_incomplete_output_into_pass(self):
        self.ready()
        path = f"quality/evidence/r0/build-{C1}/TC-01/run-001"
        self.write(f"{path}/result.json", '{"status":"passed"')
        cases = self.flow.evidence_report(RID, recover=True)
        self.assertEqual(cases[0]["status"], "unverified")
        self.assertEqual((self.req / path / "result.json").read_text(), '{"status":"passed"')
        self.assertEqual(self.record(**self.sample_evidence())["run"], 2)

    def test_old_state_keeps_original_receipts(self):
        self.start_legacy()
        state = self.state()
        del state["evidence"]
        del state["quality"]
        del state["flags"]["case_review"]
        state["flags"].pop("quality_review", None)
        self.flow.save_state(RID, state)
        self.advance("tech-design", tech_grade="light")
        files = dict(HAPPY["test-planning"], **{"quality/test-cases.md": "原有用例"})
        self.assertTrue(self.advance("test-planning", files=files)[0])
        self.advance("implementation")
        self.assertNotIn("evidence", self.action())
        self.assertTrue(self.verify("4.1.1 通过\n4.1.2 通过")[0])
        self.flow.test_policy(RID, {"actor": "human", "scope": "性能", "rule": "defer",
                                    "cases": ["TC-01"], "reason": "等待环境"})
        self.assertTrue(self.advance("product-acceptance")[0])
        files = {"quality/volvra-release-gate.md": "准出建议：建议放行\n绑定 {c7}"}
        ok, errors, _ = self.advance("release-gate", files=files)
        self.assertFalse(ok)
        self.assertIn("测试限制", str(errors))
