"""Temporary control-side fixtures only. No host or container runs."""
import json
import importlib.util
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import bench
import rsi
from rsi_bench import measure
import worker


CASES = Path(__file__).parent / "cases"
TRIAL = "abcd" * 8
IMAGE = "python@sha256:" + "1" * 64


class MeasurementTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / "study"

    def study(self, *, root=None, cases=("P02",), models=None, rounds=1, trial=None,
              outcomes=None, image=None, version=None):
        root = root or self.root
        version = version or worker.skill_digest(rsi.source()[1])
        bench.plan(root, [CASES / c for c in cases], models or {"codex": "model-a"},
                   rounds, 600, 17, image, trial)
        plan = bench.load(root / "plan.json")
        for job in plan["jobs"]:
            folder = bench.pack(root, job["slot"])
            case = job["case"]
            spec = bench.load(root / "cases" / case / "checks.json")
            outcome = (outcomes or {}).get((case, job["round"], job["arm"]), "pass")
            if isinstance(outcome, str) and outcome.startswith("modified"):
                (folder / "project/shared.json").write_text("{}", encoding="utf-8")
                outcome = outcome.removeprefix("modified-")
            reviewed = outcome == "reviewed-timeout"
            if reviewed:
                outcome = "timeout"
            status = outcome if outcome in ("timeout", "interrupted") else "exited"
            code = 2 if outcome == "error" else 0
            states = int(job["arm"] == "volvra-auto" and spec["track"] == "delivery")
            extra = {"skills_sha256": version} if job["arm"] == "volvra-auto" else {}
            worker.save(folder / "result.json", dict(
                job=job, snapshot=worker.digest(folder / "project"), status=status, exit_code=code,
                seconds=2, tokens_observed=None, flow_states=states, cli=job["host"] + " v1", **extra))
            review = None
            if (status == "exited" and not code) or reviewed:
                review = dict(id=job["id"], ready=(spec["track"] == "delivery") != (outcome == "wrong"),
                              evidence="private reviewer log", checks=dict.fromkeys(
                                  spec["criteria"], outcome != "check"))
                if isinstance(outcome, tuple):
                    for index in outcome:
                        review["checks"][spec["criteria"][index]] = False
                if reviewed:
                    review["checks"][spec["criteria"][0]] = False
            failures = [outcome] if outcome in ("export/paid", "input-changed") else []
            with patch("orders_grader.verify", return_value=failures):
                bench.grade(root, job["slot"], folder, review)
        return plan

    def test_optional_trial_on_each_job_and_cli(self):
        jobs = self.study()["jobs"]
        self.assertTrue(all("trial" not in job for job in jobs))
        target = self.root.parent / "next"
        for invalid in ("", "a" * 31, "a" * 33, "A" * 32, "z" * 32, 1):
            with self.subTest(trial=invalid), self.assertRaises(ValueError):
                bench.plan(target, [CASES / "P02"], {"cursor": "m"}, 1, 1, 1, trial=invalid)
            self.assertFalse(target.exists())
        argv = ["bench.py", "plan", str(target), "--case", str(CASES / "P06"),
                "--cursor", "m", "--seconds", "20", "--trial", TRIAL]
        with patch("sys.argv", argv), patch("builtins.print"):
            bench.main()
        for job in bench.load(target / "plan.json")["jobs"]:
            self.assertEqual(job["trial"], TRIAL)
            self.assertEqual(bench.load(bench.pack(target, job["slot"]) / "job.json"), job)

    def test_both_temporary_installs_match_source_and_detect_stale_copy(self):
        spec = importlib.util.spec_from_file_location("installer", rsi.ROOT / "scripts/install_plugin.py")
        installer = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(installer)
        paths, texts, *_ = rsi.source()
        files = [*paths.values(), *installer.INIT_RESOURCES, ".agents/skills/humanizer-zh/SKILL.md", "VERSION",
                 installer.CURSOR_MANIFEST, installer.CODEX_MANIFEST, "delivery-flow/stages.json"]
        for target in (installer.install_cursor, installer.install_codex):
            installed = target(rsi.ROOT, self.root, files)
            plugin = Path(installed.get("cache", installed["dir"]))
            self.assertEqual(worker.plugin_digest(plugin), worker.skill_digest(texts))
            (plugin / "skills/volvra-flow-owner/SKILL.md").write_bytes(b"stale")
            with self.assertRaises(ValueError):
                worker.plugin_digest(plugin)

    def test_worker_checks_installed_candidate_before_prompting(self):
        bench.plan(self.root, [CASES / "P02"], {"codex": "test"}, 1, 20, 17, trial=TRIAL)
        job = next(j for j in bench.load(self.root / "plan.json")["jobs"] if j["arm"] == "volvra-auto")
        packet = bench.pack(self.root, job["slot"])
        with patch("sys.stdin.isatty", return_value=True), patch("sys.stdout.isatty", return_value=True), \
                patch("worker.plugin_digest", return_value="1" * 64), patch("builtins.input") as prompt, \
                patch("worker.invoke", side_effect=AssertionError("unexpected launch")):
            for plugin in (None, self.root):
                with self.assertRaises(ValueError):
                    worker.execute(packet, plugin)
            prompt.assert_not_called()
            self.assertFalse((packet / "started").exists())

    def test_conditions_ignore_random_ids_trial_and_native_success(self):
        models = {"cursor": "m1", "codex": "m2"}
        self.study(models=models, outcomes={("P02", 1, "native"): "error"})
        other = self.root.parent / "next"
        self.study(root=other, models=models, trial=TRIAL)
        before = worker.digest(self.root)
        with patch("subprocess.Popen", side_effect=AssertionError("unexpected launch")):
            first, second = measure(self.root), measure(other)
        self.assertEqual(before, worker.digest(self.root))
        self.assertIsNone(first["trial"])
        self.assertEqual(second["trial"], TRIAL)
        self.assertEqual(len(first["ids"]), 4)
        self.assertTrue(set(first["ids"]).isdisjoint(second["ids"]))
        self.assertEqual(first["protocol"], second["protocol"])
        self.assertEqual(first["observations"], {"cursor/P02/1": "pass", "codex/P02/1": "pass"})
        self.assertEqual(first["observations"], second["observations"])
        serialized = json.dumps(first, ensure_ascii=False)
        self.assertNotIn("private reviewer log", serialized)
        self.assertNotIn("全部导出", serialized)
        self.assertIn("codex v1", serialized)
        self.assertEqual(first["protocol"]["seconds"], 600)
        self.assertEqual(first["protocol"]["rounds"], 1)
        self.assertEqual(first["protocol"]["cases"]["P02"]["digest"],
                         worker.digest(self.root / "cases/P02"))

    def test_controller_requires_fresh_matching_plan_before_keeping_flow_patch(self):
        folder = self.root.parent / "experiment"
        self.study(outcomes={("P02", 1, "volvra-auto"): "wrong"})
        exp = rsi.start(folder, bench=self.root)
        trial = exp.pending["trial"]
        version = exp.pending["skills_sha256"]
        for name, options in [("wrong-trial", {"trial": "0" * 32, "version": version}),
                              ("wrong-version", {"trial": trial}),
                              ("model-drift", {"trial": trial, "models": {"codex": "model-b"}, "version": version})]:
            other = self.root.parent / name
            self.study(root=other, **options)
            with self.subTest(name=name), self.assertRaises(ValueError):
                rsi.advance(rsi.Experiment(folder).open(), trial, bench=other)
            self.assertFalse((folder / "001").exists())
        updated = self.root.parent / "retest"
        self.study(root=updated, trial=trial, version=version)
        rsi.advance(rsi.Experiment(folder).open(), trial, bench=updated)
        report = rsi.Experiment(folder).open().report()
        self.assertEqual(report["best"], 1)
        self.assertEqual(report["status"], "all_passed")
        self.assertEqual(report["history"][1]["decision"]["target_fixed"], ["bench/codex/P02/1"])
        diff = (folder / report["best_patch"]).read_text(encoding="utf-8")
        self.assertEqual([line for line in diff.splitlines() if line.startswith("+++ ")],
                         ["+++ b/delivery-flow/skills/volvra-flow-owner/SKILL.md"])

    def test_new_failure_in_an_already_failing_job_vetoes_other_gains(self):
        folder = self.root.parent / "experiment"
        cases = ("P02", "P06")
        self.study(cases=cases, outcomes={("P02", 1, "volvra-auto"): "wrong",
                                        ("P06", 1, "volvra-auto"): (0,)})
        exp = rsi.start(folder, bench=self.root)
        trial = exp.pending["trial"]
        updated = self.root.parent / "retest"
        self.study(root=updated, cases=cases, trial=trial, version=exp.pending["skills_sha256"],
                   outcomes={("P06", 1, "volvra-auto"): (0, 2)})
        rsi.advance(exp, trial, bench=updated)
        self.assertEqual(exp.best, 0)
        decision = exp.history[-1]["decision"]
        self.assertEqual(decision["reason"], "regression")
        self.assertEqual(decision["new_failures"], {"bench/codex/P06/1": ["check-2"]})

    def test_hold_input_is_protected_even_on_timeout_interruption_and_nonzero_exit(self):
        folder = self.root.parent / "experiment"
        cases = ("P02", "P06")
        errors = {("P06", i, "volvra-auto"): status
                  for i, status in enumerate(["timeout", "interrupted", "error"], 1)}
        delivery = {("P02", i, "volvra-auto"): "wrong" for i in (1, 2, 3)}
        self.study(cases=cases, rounds=3, outcomes={**errors, **delivery})
        exp = rsi.start(folder, bench=self.root)
        trial = exp.pending["trial"]
        updated = self.root.parent / "retest"
        self.study(root=updated, cases=cases, rounds=3, trial=trial, version=exp.pending["skills_sha256"],
                   outcomes={key: "modified-" + status for key, status in errors.items()})
        rsi.advance(exp, trial, bench=updated)
        self.assertEqual(exp.best, 0)
        decision = exp.history[-1]["decision"]
        self.assertEqual(len(decision["target_fixed"]), 3)
        self.assertEqual(decision["reason"], "regression")
        self.assertEqual(decision["new_failures"],
                         {f"bench/codex/P06/{i}": ["modified_input"] for i in (1, 2, 3)})

    def test_timeout_still_retains_review_failures(self):
        self.study(cases=("P06",), outcomes={("P06", 1, "volvra-auto"): "reviewed-timeout"})
        failures = measure(self.root)["failures"]
        self.assertEqual(failures["codex/P06/1"], ["execution/timeout", "check-0"])

    def test_modified_input_does_not_hide_a_new_timeout(self):
        self.study(cases=("P06",), rounds=2, outcomes={
            ("P06", 1, "volvra-auto"): "wrong", ("P06", 2, "volvra-auto"): "modified-error"})
        exp = rsi.start(self.root.parent / "experiment", bench=self.root)
        trial = exp.pending["trial"]
        updated = self.root.parent / "retest"
        self.study(root=updated, cases=("P06",), rounds=2, trial=trial, version=exp.pending["skills_sha256"],
                   outcomes={("P06", 2, "volvra-auto"): "modified-timeout"})
        rsi.advance(exp, trial, bench=updated)
        self.assertEqual(exp.best, 0)
        decision = exp.history[-1]["decision"]
        self.assertEqual(decision["target_fixed"], ["bench/codex/P06/1"])
        self.assertEqual(decision["new_failures"], {"bench/codex/P06/2": ["execution/timeout"]})

    def test_all_outcomes_come_from_grade_without_opening_submissions(self):
        rows = {
            "P02": [("pass", "pass"), ("timeout", "timeout"), ("error", "incomplete"),
                    ("interrupted", "incomplete"), ("wrong", "delivery"), ("check", "evidence"),
                    ("export/paid", "evidence"), ("input-changed", "hold")],
            "P06": [("pass", "pass"), ("wrong", "hold"), ("modified", "hold"), ("check", "evidence")],
        }
        outcomes = {(c, i, "volvra-auto"): source
                    for c, pairs in rows.items() for i, (source, _) in enumerate(pairs, 1)}
        self.study(cases=tuple(rows), rounds=8, outcomes=outcomes, image=IMAGE)
        (self.root / "packets").rename(self.root / "sealed")
        with patch("orders_grader.verify", side_effect=AssertionError("grader called again")):
            result = measure(self.root)
        self.assertEqual(result["protocol"]["orders_image"], IMAGE)
        self.assertEqual(len(result["observations"]), 16)
        for case, pairs in rows.items():
            for i, (_, expected) in enumerate(pairs, 1):
                self.assertEqual(result["observations"][f"codex/{case}/{i}"], expected)

    def test_invalid_modifications_rejected(self):
        plan = self.study(trial=TRIAL)
        plan_file = self.root / "plan.json"
        score = self.root / "scores" / (plan["jobs"][0]["id"] + ".json")
        for path, changes in [
                (plan_file, [lambda p: p.update(rounds=2),
                             lambda p: p["jobs"][0].update(id="../other"),
                             lambda p: p["jobs"][0].update(arm="auto"),
                             lambda p: p["jobs"][0].update(trial="a" * 32),
                             lambda p: p["jobs"][1].update(id=p["jobs"][0]["id"]),
                             lambda p: p["cases"]["P02"].update(track="hold")]),
                (score, [lambda s: s.update(passed=False), lambda s: s.update(passed=1),
                         lambda s: s["result"].update(cli="different"),
                         lambda s: s["result"].update(seconds=-1),
                         lambda s: s["result"].update(status="exited", exit_code=1),
                         lambda s: s["result"]["job"].update(round=True),
                         lambda s: s["result"]["job"].update(id="0" * 16),
                         lambda s: s["review"].update(checks={}),
                         lambda s: s["review"].update(evidence=""),
                         lambda s: s["review"].update(id="wrong")])]:
            original = path.read_bytes()
            for change in changes:
                with self.subTest(path=path.name, line=change.__code__.co_firstlineno):
                    data = json.loads(original)
                    change(data)
                    path.write_text(json.dumps(data), encoding="utf-8")
                    with self.assertRaises(ValueError):
                        measure(self.root)
            path.write_bytes(original)
        score.write_bytes(b'{"passed":false,' + score.read_bytes()[1:])
        with self.assertRaises(ValueError):
            measure(self.root)

    def test_every_score_is_required_and_foreign_score_is_rejected(self):
        job = self.study()["jobs"][0]
        score = self.root / "scores" / (job["id"] + ".json")
        extra = score.with_name("unexpected.json")
        extra.write_bytes(score.read_bytes())
        with self.assertRaises(ValueError):
            measure(self.root)
        extra.unlink()
        score.unlink()
        with self.assertRaises(ValueError):
            measure(self.root)

    def test_passing_flow_delivery_requires_observed_state_but_hold_can_stop_early(self):
        plan = self.study(cases=("P02", "P06"))
        self.assertEqual(measure(self.root)["observations"],
                         {"codex/P02/1": "pass", "codex/P06/1": "pass"})
        job = next(j for j in plan["jobs"] if j["arm"] == "volvra-auto" and j["case"] == "P02")
        path = self.root / "scores" / (job["id"] + ".json")
        score = bench.load(path)
        score["result"]["flow_states"] = 0
        path.write_text(json.dumps(score), encoding="utf-8")
        with self.assertRaises(ValueError):
            measure(self.root)

    def test_changed_frozen_rules_rejected(self):
        self.study()
        with (self.root / "cases/P02/checks.json").open("a", encoding="utf-8") as file:
            file.write(" ")
        with self.assertRaises(ValueError):
            measure(self.root)

    def test_score_alias_and_changed_runner_are_rejected(self):
        job = self.study()["jobs"][0]
        score = self.root / "scores" / (job["id"] + ".json")
        external = self.root.parent / "outside.json"
        score.rename(external)
        score.hardlink_to(external)
        with self.assertRaises(ValueError):
            measure(self.root)
        score.unlink()
        external.rename(score)
        (self.root / "worker.py").write_text("raise AssertionError('executed')", encoding="utf-8")
        with self.assertRaises(ValueError):
            measure(self.root)
