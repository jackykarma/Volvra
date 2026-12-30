"""本轮在正式测试外追加的诊断不能被重跑、换提交或改写日志抹掉。"""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import engineering_metrics
import engineering_quality
import engineering_stability as stability
import engineering_tdd
import review_cycle
import tdd_records as records
from test_engineering_quality import BLOCKER

HEAD = "a" * 40
FIX = "b" * 40
TEST = "Player.resume"
CMD = ["python", "run.py", TEST]
LOG = "checks/android/warm/listen-2.log"
FAILURE = f"FAILED {TEST} - AssertionError: fast playback"
SUCCESS = f"Device API 37: {TEST} passed=1 skipped=0 failed=0"


class StabilityTest(unittest.TestCase):
    def setUp(self):
        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.req = Path(root.name)
        self.eng = dict(engineering_quality.initial(), stability_version=1, review_evidence_version=1, slice_version=1)
        self.state = dict(stage="implementation", revision=1, requirement_id="REQ-1", engineering=self.eng,
                          entry_clauses=["4.1.1"])
        self.item = dict(test=TEST, kind="regression", behavior="快放保留原始位置", paths=["player.py"])
        self.receipt = dict(commit=HEAD, stage="implementation", tdd=[self.item])
        self.capture("baseline", commit=None)
        self.capture()

    def log(self, text, name=LOG):
        path = self.req / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text + "\n", encoding="utf8")
        return path

    def capture(self, phase="verify", code=0, output=None, commit=HEAD, command=None):
        command = command or CMD
        args = (self.req, self.state, phase, TEST, command, commit)
        reservation = records.reserve(*args)
        raw = (output or (FAILURE if code else SUCCESS)).encode()
        return records.record(*args, raw, code, reservation=reservation)

    def validate(self, git=None):
        return records.validate(self.req, self.state, self.receipt, git=git)

    def environment(self, failed, passed, logs=None):
        self.item["instability"] = dict(failed=failed, logs=logs or [], passed=passed,
                                        category="environment", cause="同一设备上存在另一组负载",
                                        evidence="复验恢复四次且快放耗时分别为 2.41 秒和 2.43 秒",
                                        control="保留原包和数据，去除并发负载后复测")

    def test_external_failure_after_formal_success_requires_two_new_controls(self):
        self.log(FAILURE)
        self.log(SUCCESS, "checks/android/warm/listen-3.log")
        with self.assertRaisesRegex(ValueError, "recheck"):
            self.validate()
        self.capture()
        self.environment([], 3, [LOG])
        with self.assertRaisesRegex(ValueError, "连续"):
            self.validate()
        self.capture()
        self.environment([], 4, [LOG])
        self.assertEqual(self.validate()[TEST][LOG]["failed"], True)
        for fields in ({"logs": []}, {"category": "unknown"}, {"cause": "原因不明"},
                       {"control": "未核查"}, {"passed": True}, {"failed": [3]}):
            with patch.dict(self.item["instability"], fields), self.assertRaises(ValueError):
                self.validate()

    def test_subsequent_failure_invalidates_previous_control_pair(self):
        self.log(FAILURE)
        self.capture()
        self.capture()
        self.environment([], 4, [LOG])
        self.validate()
        self.log(FAILURE, "engineering/diagnostics/new.log")
        with self.assertRaisesRegex(ValueError, "recheck"):
            self.validate()

    def test_witnessed_log_cannot_be_replaced_or_omitted(self):
        path = self.log(FAILURE)
        self.capture()
        self.capture()
        self.environment([], 4, [LOG])
        path.write_text(SUCCESS)
        with self.assertRaisesRegex(ValueError, "原件"):
            self.validate()
        path.unlink()
        with self.assertRaisesRegex(ValueError, "原件"):
            self.validate()

    def test_prior_logs_unrelated_names_and_plain_prose_do_not_trigger(self):
        path = self.log(FAILURE)
        self.eng["slice_registration"] = {"prior_logs": stability.baseline(self.req)}
        self.log(f"FAILED {TEST}Slow", "checks/other.log")
        self.log(f"investigate {TEST}", "engineering/diagnostics/a.log")
        self.log(FAILURE, "notes/old.log")
        self.assertEqual(self.validate(), {})
        path.write_text(f"{TEST} ... FAIL\n{TEST} ... ok")
        self.assertTrue(stability.logs(self.req, self.eng, [TEST])[TEST][LOG]["failed"])

    def test_local_logs_support_spaces_and_reject_out_of_scope_locations(self):
        name = "checks/加速 重播/第 3 次.log"
        self.log(FAILURE, name)
        self.assertTrue(stability.logs(self.req, self.eng, [TEST])[TEST][name]["failed"])
        for bad in ("checks/../private.log", "notes/other.log", "checks/absolute:stream.log"):
            with self.assertRaisesRegex(ValueError, "路径"):
                stability.verify_logs(self.req, {bad: {}})

    def test_previous_stability_finding_still_requires_consecutive_runs(self):
        task = {TEST: {"issues": {"ENG-01": "test"}}}
        runs = self.eng["tdd_runs"]
        with self.assertRaisesRegex(ValueError, "连续复测"):
            stability.validate(self.item, runs, runs[-1], {}, None, task)
        self.capture()
        stability.validate(self.item, runs, runs[-1], {}, None, task)
        self.capture(commit=FIX)
        with self.assertRaisesRegex(ValueError, "连续复测"):
            stability.validate(self.item, runs, runs[-1], {}, None, task)

    def test_added_failure_or_changed_success_blocks_independent_pass(self):
        path = self.log(SUCCESS)
        extra = self.validate()
        self.eng.update(round=1, trend=[dict(round=1, tdd=[self.item], diagnostic_logs=extra)])
        self.state["stage"] = "engineering-review"
        records.recheck(self.req, self.state)
        self.log(FAILURE, "checks/extra.log")
        with self.assertRaisesRegex(ValueError, "交审后"):
            records.recheck(self.req, self.state)
        path.write_text("changed")
        with self.assertRaisesRegex(ValueError, "原件"):
            records.recheck(self.req, self.state)

    def test_extra_command_cannot_replace_formal_run_or_reset_failure(self):
        self.capture("diagnostic", 1, command=["probe"])
        self.capture("diagnostic", command=["another"])
        with self.assertRaisesRegex(ValueError, "recheck"):
            self.validate()
        self.capture()
        self.capture()
        self.environment([3], 6)
        self.validate()
        task = stability.preview(self.req, self.eng, self.eng["tdd_runs"], 1)["recheck"][TEST]
        self.assertEqual(task["consecutive"], [5, 6])
        self.assertEqual(task["failed"], [3])

    def test_classified_repairs_must_change_the_original_candidate(self):
        self.capture(code=1)
        self.capture()
        self.item["instability"] = dict(failed=[3], passed=4, category="product", cause="起播复用上一次记录",
                                        evidence="切句后的起播记录只含新句", base=HEAD, fix_path="player.py")
        git = Mock()
        git.changed_files.return_value = ["player.py"]
        with self.assertRaisesRegex(ValueError, "实际修复"):
            self.validate(git)
        self.capture(commit=FIX)
        self.receipt["commit"] = FIX
        note = self.item["instability"]
        note["passed"] = 5
        self.validate(git)
        git.changed_files.assert_called_with(HEAD, FIX)
        git.changed_files.return_value = ["other.py"]
        with self.assertRaisesRegex(ValueError, "实际修复"):
            self.validate(git)
        self.item["paths"] = git.changed_files.return_value = ["tests/player.py"]
        note["fix_path"] = "tests/player.py"
        with self.assertRaisesRegex(ValueError, "测试文件"):
            self.validate(git)
        note.update(category="test", cause="采样在暂停之前发生")
        with self.assertRaisesRegex(ValueError, "negative_control"):
            self.validate(git)
        note["negative_control"] = "注入倒退一毫秒，原断言仍能捕获"
        self.validate(git)

    def test_prior_protocol_retains_original_check(self):
        del self.eng["stability_version"]
        self.log(FAILURE)
        self.assertIsNone(self.validate())
        self.capture(code=1)
        self.capture()
        with self.assertRaisesRegex(ValueError, "不稳定"):
            self.validate()
        self.item["instability"] = dict(failed=[3], passed=4, cause="播放器准备被中断", evidence="复验只起播一次")
        self.validate()

    def test_specialist_recheck_is_only_for_affected_test_and_stops_on_failure(self):
        workflow = Mock()
        workflow.req_dir.return_value = self.req
        with (patch.object(engineering_tdd, "_ready", return_value=self.state),
              patch.object(engineering_tdd, "checked_head", return_value=HEAD),
              patch.object(engineering_tdd, "capture", return_value=dict(exit_code=1)) as capture):
            with self.assertRaisesRegex(ValueError, "正式复测"):
                engineering_tdd.recheck(workflow, "REQ-1", "other")
            self.assertEqual(len(engineering_tdd.recheck(workflow, "REQ-1", TEST)), 1)
            capture.assert_called_once_with(workflow, "REQ-1", "verify", TEST, CMD, expected=(1, "implementation", 0, HEAD))

    def test_scoped_review_requires_explicit_stability_issue_and_independent_test(self):
        path = "tests/player.py"
        self.eng.update(round=1, trend=[dict(round=1, revision=1, tdd=[dict(self.item, clauses=["4.1.1"])])])
        finding = dict(BLOCKER, stability={"category": "test", "tests": [TEST]})
        review = dict(verdict="fail", commit=HEAD, findings=[finding])
        for data in ({"category": "test", "tests": ["wrong"]}, {"category": "anything", "tests": [TEST]}):
            with patch.dict(finding, stability=data), self.assertRaisesRegex(ValueError, "稳定性"):
                engineering_metrics.review(self.eng, review, "ENG-01")
        engineering_metrics.review(self.eng, review, "ENG-01")
        self.assertIn(TEST, engineering_quality.review_tests(self.eng))
        work = dict(build=FIX, base=HEAD, changed=[path], direct=["player"], modules=["player"], level="local")
        self.state.update(build_commit=FIX, delivery_risk=work,
                          impact_map=dict(modules={"player": dict(paths=["src/"], test_paths=[path])}))
        scope = review_cycle._engineering_scope(self.state, HEAD)
        self.assertEqual(scope["coverage"], "stability")
        self.assertEqual(scope["tests"][TEST]["issues"], {"ENG-01": "test"})
        with patch.dict(work, changed=["src/player.py"]):
            self.assertEqual(review_cycle._engineering_scope(self.state, HEAD)["coverage"], "delta")
        with patch.dict(work, checks=["player"]):
            self.assertEqual(review_cycle._engineering_scope(self.state, HEAD)["coverage"], "requirement")
        with patch.dict(self.eng["issues"], other={"level": "blocker"}):
            self.assertFalse(stability.targeted(self.state, [path]))
        with patch.dict(finding["stability"], category="product"):
            self.assertFalse(stability.targeted(self.state, [path]))
