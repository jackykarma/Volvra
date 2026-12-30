"""在独立项目中验证共享准备、单例取证、部分失败和中断恢复。"""
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import change_scope
import engineering_quality
import engineering_slices
import engineering_stability
import engineering_tdd as tdd
import flow
import tdd_records as records
from test_fixtures import HEAD, isolate_host, isolated_cli

RID = "REQ-20261230-batch-check-1"
PY = [sys.executable, "-B", "-c"]
PREPARE = [*PY, """import os, pathlib
base = pathlib.Path(os.environ['VOLVRA_BATCH_DIR'])
(base / 'app').write_bytes(b'ready')
with open('workspace/prepared', 'a') as f: f.write('x')
print('setup completed')
"""]


def case(name, action=""):
    code = f"""import json, os, pathlib
if 'VOLVRA_BATCH_DIR' in os.environ:
    base = pathlib.Path(os.environ['VOLVRA_BATCH_DIR'])
    assert (base / 'app').read_bytes() == b'ready'
    box = pathlib.Path(os.environ['VOLVRA_CASE_DIR'])
    (box / 'isolated').touch(exist_ok=False)
    print(json.dumps([str(base), str(box)]))
print({name!r}, '... ok')
{action}
"""
    return {"test": name, "command": [*PY, code]}


class BatchTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        isolate_host(self, self.root)
        git = flow.GitOps(self.root)
        self.flow = flow.Flow(self.root, flow.load_json(flow.DEFAULT_CONFIG), git)
        self.req = self.flow.req_dir(RID)
        self.tests = [case("test_keep"), case("test_expire")]
        eng = engineering_quality.initial()
        eng.update(efficiency_version=1, stability_version=1, slice_version=1,
                   slice_plan={"revision": 1, "slices": [{"id": "S1"}], "integrations": []})
        self.data = dict(requirement_id=RID, revision=1, stage="implementation", status="running", delivery_version=6,
                         engineering=eng, history=[], entry_clauses=["4.1.1"])
        self.items = [dict(test=t["test"], behavior="保留近期记录", counterexample="删除日期提前",
                           slice="S1", paths=["src/retention.py"], kind="regression",
                           points={"4.1.1": ["then"]}) for t in self.tests]
        registration = eng["slice_registration"] = engineering_slices.register(self.data, self.items)
        self.data["history"].append(dict(result="slices-registered", sha256=change_scope.digest(registration)))
        self.flow.save_state(RID, self.data)
        head = patch.object(git, "clean_head", return_value=HEAD)
        self.head = head.start()
        self.addCleanup(head.stop)

    def batch(self, phase="baseline", tests=None, setup=PREPARE):
        return tdd.batch(self.flow, RID, dict(phase=phase, setup=setup, tests=self.tests if tests is None else tests))

    def state(self):
        return self.flow.load_state(RID)

    def check(self, commit=HEAD):
        receipt = dict(stage="implementation", commit=commit, tdd=self.items)
        records.validate(self.req, self.state(), receipt, git=self.flow.git)

    def test_cli_prepares_once_per_phase_and_keeps_separate_originals(self):
        branch = engineering_quality.target_branch(RID)
        subprocess.run(["git", "init", "--quiet", "-b", branch], cwd=self.root, check=True)
        subprocess.run(["git", "-c", "user.name=Test", "-c", "user.email=test@example.invalid",
                        "-c", "commit.gpgsign=false", "commit", "--quiet", "--allow-empty", "-m", "test"],
                       cwd=self.root, check=True)
        head = self.flow.git.head_commit()
        for phase in ("baseline", "verify"):
            plan = self.req / "batch.json"
            plan.write_text(json.dumps(dict(phase=phase, setup=PREPARE, tests=self.tests)), encoding="utf8")
            proc = subprocess.run([*isolated_cli(tdd.__file__), RID, "batch", plan], cwd=self.root,
                                  capture_output=True, timeout=30)
            self.assertEqual(proc.returncode, 0, (proc.stdout, proc.stderr))
            result = json.loads(proc.stdout)
            self.assertTrue(result["ok"])
            self.assertEqual(result["retry"], [])
            a, b = result["runs"]
            self.assertEqual(a["batch"], b["batch"])
            self.assertEqual(a["batch"]["commit"], head)
            self.assertNotEqual(a["log"], b["log"])
            self.assertEqual([a["command"], b["command"]], [t["command"] for t in self.tests])
            one, two = [json.loads(records.read(self.req, item).splitlines()[0]) for item in (a, b)]
            self.assertEqual(one[0], two[0])
            self.assertNotEqual(one[1], two[1])
            self.assertFalse(any(Path(folder).exists() for folder in one + two))
        self.assertEqual((self.root / "workspace/prepared").read_text(), "xx")
        self.check(head)
        (self.req / a["batch"]["log"]).write_bytes(b"changed")
        with self.assertRaisesRegex(ValueError, "准备"):
            self.check(head)

    def test_legacy_wrong_command_and_invalid_plan_never_start_setup(self):
        with patch.object(tdd, "_execute") as run:
            for data in (None, [], {}, dict(phase="verify", tests=[], setup=PREPARE)):
                with self.assertRaises(ValueError):
                    tdd.batch(self.flow, RID, data)
            for args in (dict(phase="red"), dict(phase="verify"), dict(setup="sh"),
                         dict(tests=[self.tests[0]] * 2), dict(tests=[self.tests[0], case("other")]),
                         dict(tests=[dict(test="test_keep", command=[""])])):
                with self.assertRaises(ValueError):
                    self.batch(**args)
            self.data["engineering"].pop("efficiency_version")
            self.flow.save_state(RID, self.data)
            with self.assertRaises(ValueError):
                self.batch()
            run.assert_not_called()

    def test_setup_failure_invalidates_prior_pass_without_inventing_test_failures(self):
        self.batch()
        self.batch("verify")
        self.check()
        result = self.batch("verify", self.tests[1:], setup=[*PY, "raise SystemExit(5)"])
        self.assertFalse(result["ok"])
        self.assertEqual(result["runs"], [])
        self.assertEqual(result["retry"], ["test_expire"])
        self.assertEqual(result["setup"]["exit_code"], 5)
        with self.assertRaisesRegex(ValueError, "test_expire"):
            self.check()
        self.batch("verify", self.tests[1:])
        self.check()
        eng = self.state()["engineering"]
        self.assertEqual(len(eng["tdd_runs"]), 5)
        self.assertFalse(engineering_stability.preview(self.req, eng, eng["tdd_runs"], 1)["recheck"])

    def test_recheck_restores_the_setup_once_and_runs_twice_on_the_same_artifact(self):
        # 准备每次产出不同字节。复验只准备一次，每次实跑仍须使用新的临时目录。
        setup = [*PY, PREPARE[-1] + "(base / 'build-id').write_bytes(pathlib.Path('workspace/prepared').read_bytes())"]
        test = case("test_keep", "assert os.environ['VOLVRA_CASE_DIR'] and os.environ['VOLVRA_BATCH_DIR']")
        self.batch(tests=[test], setup=setup)
        original = self.batch("verify", [test], setup=setup)["runs"][0]
        runs = tdd.recheck(self.flow, RID, "test_keep")
        self.assertEqual(len(runs), 2)
        self.assertEqual([r["exit_code"] for r in runs], [0, 0])
        self.assertEqual((self.root / "workspace/prepared").read_text(), "xxx")
        self.assertEqual(runs[0]["batch"], runs[1]["batch"])
        self.assertEqual(runs[0]["batch"]["command"], setup)
        self.assertNotEqual(runs[0]["batch"]["artifacts_sha256"], original["batch"]["artifacts_sha256"])
        self.assertEqual(engineering_stability._attempts([original, *runs], {})["consecutive"], [3, 4])
        for mode in (None, dict(runs[0]["batch"], command=["other"])):
            other = dict(runs[0])
            other.pop("batch")
            if mode:
                other["batch"] = mode
            self.assertEqual(engineering_stability._attempts([other, runs[1]], {})["consecutive"], [4])

    def test_recheck_of_a_batch_stops_if_the_first_case_fails_or_setup_fails(self):
        fails = case("test_keep", "assert len(pathlib.Path('workspace/prepared').read_text()) < 3")
        self.batch(tests=[fails])
        self.batch("verify", [fails])
        runs = tdd.recheck(self.flow, RID, "test_keep")
        self.assertEqual([r["exit_code"] for r in runs], [1])
        with patch.object(tdd, "_execute", return_value=(b"no build", 1, False)) as execute:
            with self.assertRaisesRegex(ValueError, "准备"):
                tdd.recheck(self.flow, RID, "test_keep")
            self.assertEqual(execute.call_count, 1)
        self.assertEqual(records.pending_tests(self.state(), 1), {"test_keep"})

    def test_verify_preflight_checks_every_command_before_starting_setup(self):
        self.batch()
        with patch.object(tdd, "_execute") as run, self.assertRaisesRegex(ValueError, "相同命令"):
            self.batch("verify", [self.tests[0], case("test_expire", "print('different')")])
        run.assert_not_called()

    def test_setup_failure_is_not_erased_by_altering_its_position_in_the_run_history(self):
        self.batch()
        self.batch("verify")
        self.batch("verify", setup=[*PY, "raise SystemExit(3)"])
        state = self.state()
        state["engineering"]["batches"][-1]["after"] = 0
        self.flow.save_state(RID, state)
        with self.assertRaisesRegex(ValueError, "准备"):
            self.check()

    def test_shared_setup_is_read_once_per_gate_but_bound_to_each_case(self):
        self.batch()
        result = self.batch("verify")
        setup = result["setup"]
        path = self.req / setup["log"]
        opened, original = [], Path.open

        def counted(target, *args, **kwargs):
            if target == path:
                opened.append(target)
            return original(target, *args, **kwargs)

        with patch.object(Path, "open", counted):
            self.check()
        self.assertEqual(opened, [path])
        cache = {}
        first, second = result["runs"]
        records.read(self.req, first, setups=cache)
        with self.assertRaisesRegex(ValueError, "不一致"):
            records.engineering_batch.check_log(self.req, second["batch"], entry=dict(second, test="other"), cache=cache)
        path.write_bytes(b"stale")
        with self.assertRaisesRegex(ValueError, "准备"):
            self.check()

    def test_modified_input_stops_before_next_case_and_recovery_does_not_run_it(self):
        dirty = case("test_keep", "(base / 'app').write_bytes(b'changed')")
        with self.assertRaisesRegex(ValueError, "准备文件"):
            self.batch(tests=[dirty, self.tests[1]])
        with patch("engineering_tdd.check_branch"):
            recovered = tdd.recover(self.flow, RID)["recovered"]
        self.assertTrue(recovered["interrupted"])
        self.assertEqual(recovered["test"], "test_keep")
        self.assertEqual(records.pending_tests(self.state(), 1), {"test_expire"})

    def test_pausing_and_resuming_during_setup_blocks_cases(self):
        def pause(*args, **kwargs):
            state = self.state()
            state["history"].extend([{"result": "paused"}, {"result": "resumed"}])
            self.flow.save_state(RID, state)
            return b"ready", 0, False

        with patch.object(tdd, "_execute", side_effect=pause) as run, self.assertRaisesRegex(ValueError, "变更"):
            self.batch()
        self.assertEqual(run.call_count, 1)
        self.assertTrue(self.state()["engineering"]["batches"][0]["interrupted"])

    def test_failed_case_does_not_mask_success_or_contaminate_next_case(self):
        for action in ("raise SystemExit(4)", "print('test_keep ... skipped')"):
            result = self.batch(tests=[case("test_keep", action), self.tests[1]])
            self.assertFalse(result["ok"])
            self.assertEqual(result["retry"], ["test_keep"])
            self.assertEqual(len(result["runs"]), 2)
            self.assertEqual(result["runs"][-1]["exit_code"], 0)
        self.assertTrue(result["runs"][0]["unverified"])

    def test_timeout_stops_dispatch_and_retains_attempt_and_remaining_names(self):
        with patch.object(tdd, "_execute", side_effect=[(b"ready", 0, False), (b"timeout", None, True)]):
            result = self.batch()
        self.assertFalse(result["ok"])
        self.assertTrue(result["runs"][0]["timed_out"])
        self.assertEqual(result["retry"], ["test_keep", "test_expire"])

    def test_partial_timeout_bytes_remain_verbatim_and_never_count_as_a_pass(self):
        raw = b"test_keep ... ok\r\n\xff"
        for content in (raw, None):
            error = subprocess.TimeoutExpired(["runner"], tdd.TIMEOUT, output=content)
            with patch.object(subprocess, "run", side_effect=error):
                captured = tdd._execute(self.flow, ["runner"])
            self.assertEqual(captured, (content or str(error).encode(), None, True))

    def test_change_of_head_or_budget_after_setup_cannot_dispatch_any_case(self):
        self.head.side_effect = [HEAD, "b" * 40]
        with self.assertRaisesRegex(ValueError, "提交"):
            self.batch()
        self.assertFalse(self.state()["engineering"].get("tdd_runs"))
        self.head.side_effect = None
        with patch("flow_budget.guard", side_effect=[None, flow.FlowError("budget")]), self.assertRaises(flow.FlowError):
            self.batch()
        self.assertFalse(self.state()["engineering"].get("tdd_runs"))

    def test_interrupted_setup_is_not_a_pass_and_never_replayed_by_recovery(self):
        self.batch()
        self.batch("verify")
        with patch.object(tdd, "_execute", side_effect=KeyboardInterrupt), self.assertRaises(KeyboardInterrupt):
            self.batch("verify")
        with self.assertRaisesRegex(ValueError, "test_expire"):
            self.check()
        with patch("engineering_tdd.check_branch"), patch.object(tdd, "_execute") as run:
            self.assertIsNone(tdd.recover(self.flow, RID)["recovered"])
            run.assert_not_called()
        self.batch("verify")
        self.check()
