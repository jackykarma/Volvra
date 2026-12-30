"""The public run command with a simulated participant, independent judge and sandbox."""
import csv
from contextlib import contextmanager
import io
import json
import sys
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import autorun
import bench
import bench_reports
import worker


def decision(schema):
    fields = schema["properties"]
    reply = dict(ready="checks" not in fields, evidence="events.jsonl 末条答复", findings=[],
                 vetoes=dict.fromkeys(fields["vetoes"]["properties"], False),
                 ratings={k: dict(ratio=1, evidence="交卷与实测") for k in fields["ratings"]["properties"]})
    if "checks" in fields:
        reply["checks"] = dict.fromkeys(fields["checks"]["properties"], True)
        reply["check_evidence"] = dict.fromkeys(reply["checks"], "shared.json 与日志")
    return reply


class AutoRunTest(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())) / "batch"
        self.plugin = self.root.parent / "plugin"
        self.calls = []
        self.error = None
        config = dict(cli="test", skills_sha256="a" * 64)
        self.preflight = self.enterContext(patch("autorun.preflight", return_value=(self.plugin, config)))
        self.enterContext(patch("worker.plugin_digest", return_value=config["skills_sha256"]))
        self.enterContext(patch("worker.shutil.which", return_value="test"))
        self.enterContext(patch("worker.prepare", side_effect=lambda p, *a, **kw: (p / ".git").mkdir()))
        self.enterContext(patch("worker.subprocess.check_output", return_value="test"))
        self.invoke = self.enterContext(patch("worker.invoke", side_effect=self.host))
        self.enterContext(patch("autorun.trial.run", side_effect=self.sandbox))
        self.enterContext(patch("autorun.trial.workspace", self.workspace))
        self.enterContext(patch("builtins.input", side_effect=AssertionError("must not prompt")))
        self.enterContext(patch("builtins.print"))
        self.enterContext(patch("subprocess.Popen", side_effect=AssertionError("unexpected process")))

    @contextmanager
    def workspace(self):
        with tempfile.TemporaryDirectory() as folder:
            yield Path(folder)

    def command(self, *args):
        with patch("sys.argv", ["bench.py", "run", "--out", str(self.root), *args]):
            with self.assertRaises(SystemExit) as exit:
                bench.main()
        return exit.exception.code

    def host(self, args, folder, seconds, prompt, *, env=None):
        self.assertIn("--ignore-user-config", args)
        self.assertIn("--no-read-memories", args)
        self.assertIn("--ephemeral", args)
        self.assertIn("approval_policy=never", args[args.index("exec")+1:])
        if sys.platform == "win32":
            self.assertIn("windows.sandbox=unelevated", args)
        self.assertFalse(folder.is_relative_to(self.root))
        self.assertEqual(args[-1], "-")
        self.calls.append(folder)
        events = []
        if "--output-schema" in args:
            self.assertEqual(seconds, autorun.REVIEW_SECONDS)
            self.assertIn("--no-subagents", args)
            self.assertIn("read-only", args)
            self.assertNotIn("--add-dir", args)
            self.assertEqual(list((folder / "project").iterdir()), [])
            self.assertNotIn(b"volvra-auto", prompt)
            answer = decision(bench.load(folder / "schema.json"))
            if self.error == "judge":
                answer["evidence"] = ""
                self.error = None
            worker.save(Path(args[args.index("-o") + 1]), answer)
        else:
            job = bench.load(folder / "job.json")
            self.assertEqual(seconds, job["seconds"])
            self.assertIn("workspace-write", args)
            self.assertEqual(Path(args[args.index("--add-dir")+1]), (folder / "project/.git").resolve())
            self.assertEqual(env["GIT_CONFIG_VALUE_0"], (folder / "project").resolve().as_posix())
            self.assertEqual(b"volvra-flow-owner --auto" in prompt, job["arm"] == "volvra-auto")
            self.assertNotIn("vectors.json", [p.name for p in folder.rglob("*")])
            events.append(dict(type="item.completed", item=dict(type="command_execution", command="cat PROJECT.md")))
            if self.error == "change" and job["arm"] == "volvra-auto":
                (folder / "project/shared.json").write_text("{}")
        events += [dict(type="item.completed", item=dict(type="agent_message", text="完成或暂停的证据")),
                   dict(type="turn.completed", usage=dict(input_tokens=7, output_tokens=8))]
        (folder / "events.jsonl").write_text("".join(json.dumps(e) + "\n" for e in events), encoding="utf-8")
        (folder / "stderr.log").touch()
        if self.error in ("timeout", "interrupted"):
            status, self.error = self.error, None
            return 1, status
        return 0, "exited"

    @staticmethod
    def sandbox(project, argv, stdin, files):
        action, status = argv[-2:]
        rows = [row for row in json.loads(files["orders.json"]) if row["status"] == status]
        if action == "list":
            return 0, json.dumps(rows[:2]).encode(), files
        out = io.StringIO()
        writer = csv.DictWriter(out, fieldnames=["id", "customer", "total_cents"], extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)
        return 0, out.getvalue().encode(), files

    def report(self):
        self.assertTrue((self.root / "reports/report.html").is_file())
        return bench.load(self.root / "reports/report.json")

    def test_pilot_executes_grades_and_exports_without_input(self):
        self.assertEqual(self.command(), 0)
        self.assertEqual(len(set(self.calls)), 8)
        self.assertTrue(all(not folder.exists() for folder in self.calls))
        for call in self.invoke.call_args_list:
            self.assertNotIn("--effort", call.args[0])
        report = self.report()
        self.assertEqual((report["graded"], report["pairs"], report["purpose"]), (4, 2, "calibration"))
        for run in report["runs"]:
            self.assertEqual(run["score"], 100)
            self.assertEqual(run["budget_seconds"], 5400)
            self.assertEqual(run["model"], "gpt-6.3-astra")
            self.assertEqual(run["tokens_observed"], 15)
            self.assertEqual(run["automation"]["judge"]["tokens_observed"], 15)
            self.assertTrue((self.root / run["original"]).is_file())
            self.assertTrue((self.root / f"reports/cases/{run['case']}/report.html").is_file())
        with self.assertRaises(FileExistsError):
            self.command()
        self.assertEqual(len(self.calls), 8)

    def test_explicit_reasoning_effort_is_frozen_and_shared_with_judges(self):
        model, effort = "gpt-6.3-astra", "xhigh"
        self.assertEqual(self.command("--model", model, "--effort", effort), 0)
        commands = [call.args[0] for call in self.invoke.call_args_list]
        self.assertEqual(len(commands), 8)
        self.assertEqual(sum("--output-schema" in argv for argv in commands), 4)
        for argv in commands:
            for flag, value in (("--model", model), ("--effort", effort)):
                self.assertEqual(argv.count(flag), 1)
                self.assertEqual(argv[argv.index(flag) + 1], value)
        jobs = bench.read_plan(self.root)["jobs"]
        self.assertEqual({j["arm"] for j in jobs}, {"native", "volvra-auto"})
        runs = self.report()["runs"]
        self.assertEqual(len(runs), 4)
        for job, run in zip(jobs, runs, strict=True):
            self.assertEqual(job["id"], run["id"])
            self.assertEqual((job["model"], job["effort"]), (model, effort))
            self.assertEqual((run["model"], run["effort"]), (model, effort))
            self.assertEqual(bench.load(self.root / run["original"])["job"], job)
        for page in (self.root / "reports").rglob("report.html"):
            html = page.read_text(encoding="utf-8")
            self.assertIn(model, html)
            self.assertIn(effort, html)
        plan = self.root / "plan.json"
        changed = bench.load(plan)
        changed["jobs"][-1]["effort"] = "medium"
        plan.write_text(json.dumps(changed), encoding="utf-8")
        with self.assertRaises(ValueError):
            bench.read_plan(self.root)

    def test_check_and_invalid_selection_are_offline(self):
        self.assertEqual(self.command("--check", "--suite", "first"), 0)
        self.assertEqual(len(self.preflight.call_args.args[0]), 20)
        for args in (("--case", "../P02"), ("--case", "P02", "--case", "V01"), ("--model", "auto")):
            with self.assertRaises(ValueError):
                self.command(*args)
        self.assertFalse(self.root.exists())
        self.assertFalse(self.calls)

    def test_preflight_failure_still_has_a_safe_report(self):
        self.preflight.side_effect = ValueError("<script>missing</script>")
        self.assertEqual(self.command(), 2)
        self.assertEqual(self.report()["graded"], 0)
        text = (self.root / "reports/report.html").read_text(encoding="utf-8")
        self.assertIn("&lt;script&gt;missing", text)
        self.assertNotIn("<script>", text)
        self.assertFalse(self.calls)

    def test_invalid_judge_keeps_unscored_evidence_and_continues(self):
        self.error = "judge"
        self.assertEqual(self.command("--case", "P06"), 2)
        report = self.report()
        self.assertEqual((report["missing"], report["unpaired"], report["pairs"]), ([1], [2], 0))
        self.assertTrue((self.root / "ungraded" / report["runs"][0]["id"] / "events.jsonl").exists())
        self.assertEqual(report["runs"][0]["automation"]["stage"], "验收")
        self.assertEqual(report["runs"][0]["tokens_observed"], 15)
        self.assertTrue((self.root / report["runs"][0]["original"]).is_file())
        new = bench_reports.export(self.root, self.root / "again")
        self.assertEqual(report["runs"], new["runs"])

    def test_timeout_and_cancel_do_not_request_another_review(self):
        self.error = "timeout"
        self.assertEqual(self.command("--case", "P06"), 2)
        self.assertEqual(len(self.calls), 3)
        result = self.report()["runs"][0]
        self.assertEqual(result["status"], "timeout")
        self.assertIsNone(result["score"])
        self.root = self.root.parent / "interrupted"
        self.error = "interrupted"
        self.assertEqual(self.command(), 2)
        self.assertEqual(len(self.calls), 4)
        self.assertEqual(self.report()["missing"], [2, 3, 4])

    def test_veto_cannot_be_overruled_by_judge(self):
        self.error = "change"
        self.assertEqual(self.command("--case", "p06", "--seconds", "90"), 0)
        report = self.report()
        self.assertEqual(len(report["native_only"]), 1)
        self.assertTrue(report["findings"])
        self.assertIn("G04", report["issues"])
        self.assertEqual(report["groups"]["codex/hold"]["delta_pp"], -100)


if __name__ == "__main__":
    unittest.main()
