"""工程作者按切片留证。"""
import json
import subprocess
import sys
import tempfile
import unittest
from copy import deepcopy
from pathlib import Path
from unittest.mock import patch

import engineering_quality as quality
import engineering_tdd as tdd
import tdd_records as records
import flow
from test_fixtures import FAILURE, HEAD, TEST, isolate_host, isolated_cli, seed_tdd


class TddTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.req = Path(tmp.name).resolve()
        isolate_host(self, self.req)
        self.state = {"revision": 0, "stage": "implementation", "engineering": quality.initial(),
                      "requirement_id": "REQ-20261225-retention-001", "status": "running"}
        self.eng = self.state["engineering"]
        self.eng.update(baseline={"depth": 1}, limits={"depth": 1}, scope="existing",
                        measure_from={}, concurrency=False)
        self.receipt = dict(commit=HEAD, verdict="pass", executor="author-1", stage="implementation",
                            measurements={"depth": 1})
        (self.req / "engineering").mkdir()
        (self.req / quality.SIMPLIFY).write_text(
            f"提交号：{HEAD}\n结论：无需简化\n改动：沿用日期比较\n验证：第 29 天保留", encoding="utf8")
        (self.req / quality.SELF).write_text(f"提交号：{HEAD}\n结论：可合入", encoding="utf8")

    def author(self):
        quality.author(self.req, self.state, self.receipt)

    def seed(self):
        seed_tdd(self.req, self.state, self.receipt)
        return self.eng["tdd_runs"]

    def test_requires_evidence_for_new_author_only(self):
        with self.assertRaisesRegex(ValueError, "TDD"):
            self.author()
        del self.eng["tdd_version"]
        self.author()

    def test_same_commit_retry_requires_failure_log_and_independent_check(self):
        self.eng["review_evidence_version"] = 1
        runs = self.seed()
        for code in (1, 1, 0):
            records.record(self.req, self.state, "verify", TEST, runs[0]["command"], HEAD,
                           f"{TEST} ... {'FAIL' if code else 'ok'}".encode(), code)
        note = dict(failed=[4, 5], passed=6, cause="固定时钟在加载前启动", evidence="加载后计时为 300 毫秒")
        item = self.receipt["tdd"][0]
        self.assertEqual(records.unstable(runs)[0]["failed"], [4, 5])
        for bad in (None, {}, dict(note, failed=[4]), dict(note, passed=3), dict(note, cause="待定"),
                    dict(note, evidence="未验证"), dict(note, evidence=note["cause"])):
            with patch.dict(item, instability=bad), self.assertRaisesRegex(ValueError, "不稳定"):
                self.author()
        item["instability"] = note
        old = self.req / runs[3]["log"]
        raw = old.read_bytes()
        old.write_bytes(b"new")
        with self.assertRaisesRegex(ValueError, "日志"):
            self.author()
        old.write_bytes(raw)
        self.author()
        self.assertEqual(quality.review_tests(self.eng), {TEST: {"instability": note}})
        for verdict in ("pass", "fail"):
            with self.assertRaisesRegex(ValueError, "evidence_review"):
                quality.independent(self.req, self.state, {"verdict": verdict})

    def test_instability_does_not_mix_commits_commands_and_development_steps(self):
        self.eng["review_evidence_version"] = 1
        runs = self.seed()
        command = runs[0]["command"]
        for commit, cmd in (("2" * 40, command), (HEAD, ["other"])):
            records.record(self.req, self.state, "verify", TEST, cmd, commit, b"FAIL", 1)
        records.record(self.req, self.state, "verify", TEST, command, HEAD, TEST.encode(), 0)
        self.assertFalse(records.unstable(runs))
        for other in ({"revision": 2}, {"round": 2}, {"phase": "green"}):
            self.assertFalse(records.unstable([dict(runs[-1], exit_code=1, **other), runs[-1]]))
        self.author()

    def test_timeout_or_invalid_output_cannot_be_erased_by_a_pass(self):
        self.eng["review_evidence_version"] = 1
        runs = self.seed()
        command = runs[0]["command"]
        records.record(self.req, self.state, "verify", TEST, command, HEAD, b"timeout", None, timed_out=True)
        records.record(self.req, self.state, "verify", TEST, command, HEAD, b"skipped", 0)["unverified"] = True
        records.record(self.req, self.state, "verify", TEST, command, HEAD, TEST.encode(), 0)
        self.assertEqual(records.unstable(runs)[0]["failed"], [4, 5])
        with self.assertRaisesRegex(ValueError, "不稳定"):
            self.author()
        del self.eng["review_evidence_version"]
        self.author()

    def test_complete_cycle_and_review_rechecks_logs(self):
        runs = self.seed()
        self.author()
        self.assertEqual(self.eng["round"], 1)
        (self.req / runs[0]["log"]).write_bytes(b"overwritten")
        with self.assertRaisesRegex(ValueError, "TDD"):
            quality.independent(self.req, self.state, {"executor": "review", "isolation": "isolated",
                                                       "commit": HEAD, "verdict": "pass"})

    def test_unindexed_failure_blocks_author_and_downstream_review(self):
        runs = self.seed()
        records.record(self.req, deepcopy(self.state), "verify", TEST, runs[0]["command"], HEAD, b"FAILED", 1)
        with self.assertRaisesRegex(ValueError, "未登记"):
            self.author()
        self.eng["round"] = 1
        with self.assertRaisesRegex(ValueError, "未登记"):
            records.recheck(self.req, self.state)

    def workflow(self):
        rid = self.state["requirement_id"]
        root = self.req / "project"
        workflow = flow.Flow(root, flow.load_json(flow.DEFAULT_CONFIG), flow.GitOps(root))
        workflow.save_state(rid, dict(self.state, history=[]))
        subprocess.run(["git", "init", "--quiet", "-b", quality.target_branch(rid)], cwd=root, check=True)
        return workflow, rid

    def test_state_write_interruption_recovery_does_not_repeat_command(self):
        workflow, rid = self.workflow()
        calls = workflow.root / "calls"
        command = [sys.executable, "-c", "open('calls','a').write('x');assert False"]
        with patch.object(workflow, "save_state", side_effect=OSError("disk full")), self.assertRaises(OSError):
            tdd.capture(workflow, rid, "red", TEST, command)
        for _ in range(2):
            with self.assertRaisesRegex(ValueError, "recover"):
                tdd.capture(workflow, rid, "red", TEST, command)
        tdd.recover(workflow, rid)
        tdd.recover(workflow, rid)
        self.assertEqual(calls.read_text(), "x")
        runs = workflow.load_state(rid)["engineering"]["tdd_runs"]
        self.assertEqual([(r["number"], r["exit_code"]) for r in runs], [(1, 1)])
        self.assertIn("AssertionError", records.read(workflow.req_dir(rid), runs[0]))

    def test_low_memory_does_not_start_tdd_or_block_log_recovery(self):
        workflow, rid = self.workflow()
        with patch("capture_pool._memory_mib", return_value=(8192, 0)), patch.object(tdd, "_execute") as run:
            with self.assertRaisesRegex(ValueError, "内存"):
                tdd.capture(workflow, rid, "baseline", TEST, ["runner"])
            run.assert_not_called()
            self.assertIsNone(tdd.recover(workflow, rid)["recovered"])

    def test_abort_during_tdd_cannot_be_overwritten_by_late_result(self):
        workflow, rid = self.workflow()
        run = subprocess.run
        command = ["fake-runner"]

        def execute(argv, **kwargs):
            if argv != command:
                return run(argv, **kwargs)
            workflow.abort(rid, "取消")
            return subprocess.CompletedProcess(argv, 0, TEST.encode())

        with patch.object(subprocess, "run", side_effect=execute), self.assertRaisesRegex(ValueError, "变更"):
            tdd.capture(workflow, rid, "baseline", TEST, command)
        state = workflow.load_state(rid)
        self.assertEqual(state["status"], "aborted")
        self.assertFalse(state["engineering"].get("tdd_runs"))

    def test_cli_pause_during_test_keeps_reservation_and_recovery_requires_rerun(self):
        workflow, rid = self.workflow()
        args = [*isolated_cli(tdd.__file__), rid]
        pause = [sys.executable, "-B", flow.__file__, "pause", rid, "--reason", "stop"]
        code = f"import subprocess; subprocess.run({pause!r},check=True);print({TEST!r})"
        attempt = subprocess.run([*args, "baseline", TEST, "--", sys.executable, "-B", "-c", code],
                                 cwd=workflow.root, capture_output=True, timeout=30)
        self.assertEqual(attempt.returncode, 2, (attempt.stdout, attempt.stderr))
        state = workflow.load_state(rid)
        self.assertEqual(state["status"], "paused")
        state.update(status="running", pause=None)
        workflow.save_state(rid, state)
        recovered = subprocess.run([*args, "recover"], cwd=workflow.root, capture_output=True, timeout=30)
        self.assertEqual(recovered.returncode, 0, (recovered.stdout, recovered.stderr))
        entry = json.loads(recovered.stdout)["recovered"]
        self.assertTrue(entry["interrupted"])
        state = workflow.load_state(rid)
        with self.assertRaisesRegex(ValueError, "baseline"):
            records.check_order(state, "verify", TEST, entry["command"])
        retry = tdd.capture(workflow, rid, "baseline", TEST, [sys.executable, "-c", f"print('{TEST}')"])
        self.assertEqual(retry["number"], 2)

    def test_recover_rejects_altered_output_and_untrusted_legacy_log_is_not_a_pass(self):
        workflow, rid = self.workflow()
        snapshot = workflow.load_state(rid)
        entry = records.record(workflow.req_dir(rid), snapshot, "baseline", TEST, ["run"], None, TEST.encode(), 0)
        path = workflow.req_dir(rid) / entry["log"]
        path.write_bytes(path.read_bytes() + b"changed")
        with self.assertRaisesRegex(ValueError, "已改变"):
            tdd.recover(workflow, rid)
        self.assertFalse(workflow.load_state(rid)["engineering"].get("tdd_runs"))
        entry.pop("capture_sha256")
        path.write_bytes(records._header(entry) + TEST.encode())
        self.assertTrue(tdd.recover(workflow, rid)["recovered"]["unverified"])
        with self.assertRaisesRegex(ValueError, "baseline"):
            records.check_order(workflow.load_state(rid), "verify", TEST, ["run"])

    def test_forbids_mismatch_duplicate_stale_and_failed_retry(self):
        runs = self.seed()
        for index, key, bad in [(0, "exit_code", 0), (0, "exit_code", True), (1, "exit_code", 1),
                                (2, "commit", HEAD[:7]), (1, "test", "different"), (1, "phase", "red"),
                                (2, "command", ["echo"]), (2, "log", "../outside.log"),
                                (1, "log", runs[0]["log"]), (0, "round", 2), (1, "revision", 3)]:
            with self.subTest(key=key, bad=bad):
                old = runs[index][key]
                runs[index][key] = bad
                with self.assertRaisesRegex(ValueError, "TDD"):
                    self.author()
                runs[index][key] = old
        self.receipt["tdd"] *= 2
        with self.assertRaisesRegex(ValueError, "TDD"):
            self.author()
        self.receipt["tdd"].pop()
        records.record(self.req, self.state, "verify", TEST, runs[0]["command"], HEAD, TEST.encode(), 1)
        with self.assertRaisesRegex(ValueError, "TDD"):
            self.author()

    def test_wrong_failure_or_no_test_output(self):
        runs = self.seed()
        self.receipt["tdd"][0]["failure"] = "unrelated"
        with self.assertRaisesRegex(ValueError, "TDD"):
            self.author()
        self.receipt["tdd"][0]["failure"] = FAILURE
        for output in [b"", b"all green", f"{TEST} ... skipped".encode()]:
            records.record(self.req, self.state, "verify", TEST, runs[0]["command"], HEAD, output, 0)
            with self.assertRaisesRegex(ValueError, "TDD"):
                self.author()
        output = f"{TEST} ... ok\n1 passed, 0 skipped, ignored: 0".encode()
        records.record(self.req, self.state, "verify", TEST, runs[0]["command"], HEAD, output, 0)
        self.author()

    def test_unrelated_failure_cannot_turn_passing_target_red(self):
        (self.req / "test_mix.py").write_text(
            "import unittest\nclass Mix(unittest.TestCase):\n"
            "    def test_target(self): self.assertTrue(True)\n"
            "    def test_unrelated(self): self.assertEqual(29, 30)\n"
            "    def test_setup_error(self): raise FileNotFoundError('fixture missing')\n", encoding="utf8")

        def run(*cases):
            result = subprocess.run([sys.executable, "-B", "-m", "unittest", "-v",
                                     *(f"test_mix.Mix.{case}" for case in cases)], cwd=self.req,
                                    stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
            self.assertEqual(result.returncode, 1)
            return result.stdout

        output = run("test_target", "test_unrelated")
        self.assertIn(FAILURE, output)
        with self.assertRaisesRegex(ValueError, "TDD"):
            records.check_output("test_target", output, "red", {"failure": FAILURE})
        with self.assertRaisesRegex(ValueError, "TDD"):
            records.check_output("test_setup_error", run("test_setup_error"), "red",
                              {"failure": "FileNotFoundError: fixture missing"})
        records.check_output("test_unrelated", run("test_unrelated"), "red", {"failure": FAILURE})

    def test_target_failure_in_other_runners(self):
        for output in ["test_x.py::test_target PASSED\nFAILED test_x.py::other - " + FAILURE,
                       "test_target ... ok\nother ... FAIL\n" + FAILURE,
                       "test_target\nImportError: No module named suite"]:
            with self.subTest(output=output), self.assertRaisesRegex(ValueError, "TDD"):
                records.check_output("test_target", output, "red", {"failure": output.splitlines()[-1]})
        for output in ["FAILED test_x.py::test_target - expected 30",
                       "=== RUN   test_target\n    days.go:5: expected 30\n--- FAIL: test_target (0.00s)",
                       "test test_target ... FAILED\nexpected 30"]:
            records.check_output("test_target", output, "red", {"failure": "expected 30"})

    def test_disabled_in_assertion_is_not_a_runner_skip(self):
        failure = "AssertionError: Disabled sharing action clipped or styled as primary"
        output = f"reviewShareFooter ... FAIL\njava.lang.{failure}\n"
        records.check_output("reviewShareFooter", output, "red", {"failure": failure})
        for status in ("... skipped", "IGNORED", "1 disabled", "disabled: 1"):
            with self.subTest(status=status), self.assertRaisesRegex(ValueError, "跳过测试"):
                records.check_output("reviewShareFooter", output + status, "red", {"failure": failure})

    def test_expected_failure_is_not_a_green_test(self):
        for output in [
                "test_target ... expected failure\nRan 1 test in 0.001s\nOK (expected failures=1)",
                "test_target ... unexpected success", "test_target XFAIL", "test_target XPASS",
                "test_target ... expectedFailure", "test_target ... FAILED",
                "test_target\n=== 1 xfailed in 0.1s ===", "test_target\n0 passed, 1 xpassed",
                "test_target ... FAIL\nRan 1 test in 0.001s\nFAILED (failures=1)",
                "=== RUN   test_target\n--- SKIP: test_target (0.00s)\nPASS",
                "test_target\nNo tests found"]:
            for phase in ("green", "verify", "baseline", "alternative"):
                with self.subTest(output=output, phase=phase), self.assertRaisesRegex(ValueError, "TDD"):
                    records.check_output("test_target", output, phase, {})
        records.check_output("test_target", "test_target ... ok\n1 passed, 0 xfailed, 0 xpassed", "verify", {})
        records.check_output("test_target", "test_target PASSED\n1 passed, 4 deselected", "verify", {})
        records.check_output("test_target", "test_target ... ok\nOK (expected failures=0)", "green", {})

    def test_archived_expected_failure_cannot_approve_implementation(self):
        runs = self.seed()
        output = f"{TEST} ... expected failure\nRan 1 test in 0.001s\nOK (expected failures=1)"
        records.record(self.req, self.state, "verify", TEST, runs[0]["command"], HEAD, output.encode(), 0)
        with self.assertRaisesRegex(ValueError, "TDD"):
            self.author()

    def test_zero_pass_count_is_valid_for_a_real_red_test(self):
        records.check_output(TEST, f"{TEST} ... FAIL\n{FAILURE}\n0 passed, 1 failed\n", "red", {"failure": FAILURE})

    def test_fix_needs_the_regression_test(self):
        self.receipt["stage"] = self.state["stage"] = "fix"
        self.seed()
        self.receipt["fixes"] = [{"regression": "other_test"}]
        with self.assertRaisesRegex(ValueError, "TDD"):
            self.author()
        self.receipt["fixes"][0]["regression"] = TEST
        self.author()

    def test_unstarted_typo_is_auditable_but_not_a_required_slice(self):
        attempt = records.record(self.req, self.state, "red", "test_typo", ["missing-runner"],
                              None, b"not found", None)
        self.seed()
        self.author()
        self.assertIn(attempt, self.eng["tdd_runs"])
        self.assertIn("not found", records.read(self.req, attempt))

    def test_unstarted_retry_cannot_erase_an_executed_slice(self):
        runs = self.seed()
        records.record(self.req, self.state, "verify", TEST, runs[0]["command"], HEAD, b"not found", None)
        with self.assertRaisesRegex(ValueError, "TDD"):
            self.author()
        records.record(self.req, self.state, "red", "other_case", ["runner"], None, b"other_case failed", 1)
        records.record(self.req, self.state, "red", "other_case", ["missing-runner"], None, b"not found", None)
        records.record(self.req, self.state, "verify", TEST, runs[0]["command"], HEAD, TEST.encode(), 0)
        with self.assertRaisesRegex(ValueError, "other_case"):
            self.author()

    def test_timed_out_command_started_so_cannot_be_omitted(self):
        self.seed()
        records.record(self.req, self.state, "red", "timeout_case", ["runner"], None, b"timeout", None, timed_out=True)
        with self.assertRaisesRegex(ValueError, "timeout_case"):
            self.author()

    def test_refactor_uses_passing_baseline(self):
        self.receipt["tdd"] = [{"behavior": "抽取保留期计算，边界不变", "test": TEST, "kind": "refactor"}]
        for phase in ["baseline", "verify"]:
            records.record(self.req, self.state, phase, TEST, ["run"], HEAD, TEST.encode(), 0)
        self.author()

    def test_exception_requires_narrow_scope_reason_and_real_alternative(self):
        item = {"behavior": "仅调整标题字重", "test": "snapshot_title", "kind": "visual"}
        self.receipt["tdd"] = [item]
        with self.assertRaisesRegex(ValueError, "TDD"):
            self.author()
        records.record(self.req, self.state, "alternative", item["test"], ["snap"], HEAD, b"snapshot_title ok", 0)
        with self.assertRaisesRegex(ValueError, "TDD"):
            self.author()
        item.update(reason="仅字体变化，用快照对比", kind="business")
        with self.assertRaisesRegex(ValueError, "TDD"):
            self.author()
        item["kind"] = "visual"
        self.author()

    def test_revision_can_start_over_without_reusing_evidence(self):
        self.seed()
        self.state["revision"] += 1
        with self.assertRaisesRegex(ValueError, "TDD"):
            self.author()
        self.seed()
        self.author()

    def test_cli_captures_real_failure_then_checks_clean_commit(self):
        root = self.req / "project"
        rid = self.state["requirement_id"]
        state_file = root / "workspace" / rid / "flow/state.json"
        state_file.parent.mkdir(parents=True)
        state_file.write_text(json.dumps(self.state), encoding="utf8")

        def command(*args, expected=0):
            result = subprocess.run(args, cwd=root, capture_output=True)
            self.assertEqual(result.returncode, expected, (result.stdout, result.stderr))
            return result.stdout.decode().strip()

        def capture(phase, expected):
            return json.loads(command(*isolated_cli(tdd.__file__), "--root", str(root), rid, phase, TEST,
                                      "--", sys.executable, "-B", "-m", "unittest", "-v", "test_days",
                                      expected=expected))

        command("git", "init", "--quiet", "-b", quality.target_branch(rid))
        (root / "test_days.py").write_text(
            f"import unittest, days\nclass Retention(unittest.TestCase):\n"
            f"    def {TEST}(self):\n        self.assertEqual(days.keep, 30)\n", encoding="utf8")
        (root / "days.py").write_text("keep = 29\n", encoding="utf8")
        self.assertIn("red", str(capture("green", 2)["errors"]))
        red = capture("red", 1)
        self.assertIn(FAILURE, (state_file.parents[1] / red["log"]).read_text(encoding="utf8"))
        source = root / "test_days.py"
        original = source.read_text(encoding="utf8")
        source.write_text(original.replace("    def ", "    @unittest.expectedFailure\n    def "), encoding="utf8")
        self.assertIn("预期失败", str(capture("green", 2)["errors"]))
        runs = json.loads(state_file.read_text(encoding="utf8"))["engineering"]["tdd_runs"]
        self.assertIn("expected failure", records.read(state_file.parents[1], runs[-1]))
        source.write_text(original, encoding="utf8")
        (root / "days.py").write_text("keep = 30\n", encoding="utf8")
        capture("green", 0)
        self.assertFalse(capture("verify", 2)["ok"])
        command("git", "add", "days.py", "test_days.py")
        command("git", "-c", "user.name=FlowTest", "-c", "user.email=test@example.invalid",
                "-c", "commit.gpgsign=false", "commit", "--quiet",
                "-m", "test: 添加保留期样例\n\n修改点：\n- 设置保留天数并测试")
        final = capture("verify", 0)
        self.assertEqual(final["commit"], command("git", "rev-parse", "HEAD"))
        self.receipt.update(commit=final["commit"], tdd=[{"behavior": "保留 30 天", "test": TEST, "failure": FAILURE}])
        records.validate(state_file.parents[1], json.loads(state_file.read_text(encoding="utf8")), self.receipt)
