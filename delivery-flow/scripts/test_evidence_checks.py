"""核对规划阶段的离线统计、授权试采和报告中的逐项判定。"""
import io
import json
import tempfile
import unittest
import zlib
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import Mock, patch

import qa_evidence as qa
from evidence_capture import probe_capture
from test_evidence_media import mp4, png


class ReportCheckTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.report = self.root / qa.ACCEPTANCE
        self.report.parent.mkdir()
        cases = [{"id": f"TC-{number}", "status": status, "clauses": [ref], "attempts": 1,
                  "latest": f"TC-{number}/result.json"}
                 for number, status, ref in (("092", "failed", "4.1.1"), ("093", "unverified", "4.1.1"),
                                             ("094", "passed", "4.1.2"), ("095", "unstable", "4.1.3"))]
        run = {"revision": 0, "build": "abcd1234", "files": [{"path": case["latest"]} for case in cases]}
        self.data = {"revision": 0, "build": "abcd1234", "cases": cases, "runs": [run]}

    def check(self, body):
        self.report.write_text(f"构建 abcd1234\n{qa.table(self.data)}\n{body}", encoding="utf-8")
        qa.check_report(self.root, qa.ACCEPTANCE, self.data)

    def test_totals_other_cases_and_retry_history_do_not_change_the_verdict(self):
        for body in ("176例中通过 0，未验证 165。TC-092 保留失败",
                     "TC-092 通过 0 次，失败 1 次。",
                     "未验证 165 例，TC-092 未通过，TC-093 未验证，TC-094 通过。",
                     "未验证：TC-093，TC-094 已通过验证。失败：TC-092，TC-095。",
                     "TC-094 通过。TC-095 失败后重试通过，仍按未通过处理。",
                     "TC-092、TC-095 均失败，已验证：TC-094。未验证：TC-093。",
                     "4.1.1 未通过，TC-093 未验证，4.1.2 通过。Python 3.14.2 通过自检。",
                     "TC-092 通过独立回读发现异常，TC-093 未验证。",
                     "TC-092 通过 API 回读证实异常。TC-092 通过 ADB 验证失败。"):
            with self.subTest(body=body):
                self.check(body)

    def test_direct_contradictions_and_unknown_subjects_still_block(self):
        for body in ("通过 0，未验证 165。TC-092 保留通过", "TC-094 通过，TC-092 通过",
                     "条款 4.1.1 判定为通过，TC-093 未验证", "TC-093、TC-094 均通过",
                     "| TC-094 | 未通过（不稳定） |", "通过用例：TC-094、TC-095",
                     "TC-092：**执行结果**为已验证", "TC-092 判定为已通过", "失败：TC-999",
                     "TC-093 执行通过了", "[TC-093](#example) 失败",
                     "TC-092 已通过验收。", "TC-092 通过了验收。", "TC-092 已经通过。"):
            with self.subTest(body=body), self.assertRaisesRegex(ValueError, "判定与执行记录不一致"):
                self.check(body)

    def test_link_and_fixed_table_are_still_checked(self):
        self.data["runs"].append({**self.data["runs"][0], "files": [{"path": "old.png"}], "superseded": True})
        with self.assertRaisesRegex(ValueError, "未归档"):
            self.check("[旧计划](evidence/old.png)")
        with self.assertRaisesRegex(ValueError, "未归档"):
            self.check("[TC-094](evidence/other.png) 通过")
        with self.assertRaisesRegex(ValueError, "原样引用"):
            self.check(qa.table(self.data))


class FeasibilityTest(unittest.TestCase):
    def test_qa_reuses_existing_devices_even_without_a_device_preference(self):
        for intake in ([], [{"key": "emulator", "decision": "仅用模拟器"}]):
            with self.subTest(intake=intake):
                result = qa.feasibility({"flags": {"has_ui": True}, "intake": intake})
                actions = "".join(result["actions"])
                self.assertIn("已有隔离模拟器", actions)
                self.assertIn("质量团队不得新建、复制或重建模拟器", actions)

    def test_before_planning_no_prior_entry_grants_access(self):
        legacy = qa.feasibility({})
        self.assertFalse(legacy["planned"])
        self.assertEqual(legacy["requires"]["recording"], 0)
        ui = {"flags": {"has_ui": True}, "intake": [{"key": "emulator", "decision": "不允许试采"}]}
        result = qa.feasibility(ui)
        self.assertEqual(result["scope_keys"], ["emulator"])
        self.assertEqual(result["checks"]["device"], "review-scope")
        self.assertEqual(result["checks"]["screenshot"], "probe")
        self.assertEqual(result["checks"]["recording"], "pending-plan")
        self.assertNotIn("不允许试采", json.dumps(result, ensure_ascii=False))

    def test_offline_plan_deduplicates_files_and_preserves_formal_gate(self):
        with tempfile.TemporaryDirectory() as tmp, patch("android_device.Device") as device:
            path = Path(tmp) / "cases.md"
            tags = ("data,interaction,motion", "ui,api", "device", "data")
            path.write_text("".join(f"### TC-{i} 用例\n- 追溯：4.1.1\n- 取证：{tag}\n"
                                    for i, tag in enumerate(tags)), encoding="utf-8")
            with redirect_stdout(io.StringIO()) as out:
                self.assertEqual(qa.main(["--plan", str(path)]), 0)
            result = json.loads(out.getvalue())
            self.assertEqual(result["cases"], 4)
            self.assertEqual(result["requires"], {"log": 4, "screenshot": 3, "recording": 1, "readback": 4})
            self.assertEqual(result["by_tag"]["data"], 2)
            self.assertEqual(result["mixed_cases"], ["TC-0", "TC-1"])
            self.assertEqual(result["checks"]["recording"], "probe")
            self.assertEqual(result["checks"]["device"], "physical-first")
            with self.assertRaisesRegex(ValueError, "4.1.2"):
                qa.parse_cases(path, ["4.1.1", "4.1.2"], True)
            with self.assertRaisesRegex(ValueError, "有效条款"):
                qa.parse_cases(path, ["4.1.2"], True)
            device.assert_not_called()

    def test_warns_about_all_recordings_without_changing_the_requirements(self):
        cases = [{"id": "TC-01", "tags": ["interaction", "data"]}]
        result = qa.feasibility({"evidence": {"plan": {"cases": cases}}})
        self.assertIn("全部用例要求录屏", "".join(result["actions"]))
        self.assertEqual(cases, [{"id": "TC-01", "tags": ["interaction", "data"]}])

    def test_probe_uses_target_package_without_device_questions(self):
        with patch("capture_pool.probe"), patch("android_device.Device") as device, \
                patch("qa_evidence.probe_capture", return_value={}) as probe, \
                redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            with self.assertRaises(SystemExit):
                qa.main(["--android", "auto"])
            device.assert_not_called()
            self.assertEqual(qa.main(["--package", "example.test"]), 0)
            self.assertEqual(device.call_args.args[1:], ("auto", "example.test"))
            self.assertFalse(probe.call_args.args[1])
            self.assertEqual(qa.main(["--package", "example.test", "--record"]), 0)
            self.assertTrue(probe.call_args.args[1])

    def test_screenshot_only_never_starts_recording(self):
        with patch("capture_pool.probe"), patch("android_device.Device"), \
                patch("qa_evidence.probe_capture", return_value={}) as probe:
            with redirect_stdout(io.StringIO()):
                self.assertEqual(qa.main(["--android", "test", "--package", "example.test",
                                          "--confirm-device", "--confirm-screenshot"]), 0)
            self.assertFalse(probe.call_args.args[1])

    def test_probe_checks_media_and_cleans_up_success_and_failure(self):
        def screenshot(adb, image, guard):
            image.write_bytes(png(zlib.compress(b"\0\1\2\3")))

        for sample, expected in ((mp4(count=2, frames=2), "available"),
                                 (mp4(), "unverified"), (b"truncated", "unverified")):
            with self.subTest(expected=expected), patch("evidence_capture.sleep"), \
                    patch("evidence_capture._screenshot", side_effect=screenshot), \
                    patch("evidence_capture._record") as record:
                record.side_effect = lambda stack, adb, video, log: video.write_bytes(sample)
                result = probe_capture(Mock(), True)
                self.assertEqual(result["screenshot"], "available")
                self.assertEqual(result["recording"], expected)
                self.assertEqual("error" in result, expected == "unverified")
                self.assertFalse(record.call_args.args[2].parent.exists())

    def test_device_failure_stops_before_capturing_and_redacts_output(self):
        device = Mock()
        device.connect.side_effect = ValueError("private test serial")
        with patch("evidence_capture._screenshot") as screenshot:
            result = probe_capture(device)
            self.assertIn("error", result)
            self.assertNotIn("private", str(result))
            self.assertEqual(result["screenshot"], "unverified")
            screenshot.assert_not_called()
