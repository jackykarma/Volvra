"""Simulate host failures without a model, credentials or a sandbox."""
from contextlib import nullcontext
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import autorun
import bench
import worker


def command(text="Get-Content TASK.md", status="failed", code=None):
    return dict(type="item.completed", item=dict(type="command_execution", command=text,
                                                status=status, exit_code=code))


class EnvironmentTest(unittest.TestCase):
    def setUp(self):
        self.temp = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.work = self.temp / "work"
        self.work.mkdir()
        self.enterContext(patch("subprocess.Popen", side_effect=AssertionError("unexpected process")))

    def logs(self, *events, stderr=""):
        (self.work / "events.jsonl").write_text("".join(json.dumps(e) + "\n" for e in events), encoding="utf-8")
        (self.work / "stderr.log").write_text(stderr, encoding="utf-8")
        return autorun.environment_error(self.work)

    def test_terminal_service_errors_without_exposing_message(self):
        for msg, label in (("The 'gpt-6' model is not supported when using Codex with a ChatGPT account.", "模型"),
                           ("401 Unauthorized", "认证"), ("You've hit your usage limit", "额度")):
            with self.subTest(msg=msg):
                failed = dict(type="turn.failed", error=dict(message=msg + " private-details"))
                reason = self.logs(failed)
                self.assertIn(label, reason)
                self.assertNotIn("private-details", reason)
                self.assertIsNone(self.logs(failed, {"type": "turn.completed"}))

    def test_task_and_skill_unreadable_even_after_normal_exit(self):
        done = dict(type="turn.completed")
        self.assertIn("审批", self.logs(command(), done, stderr="client approval request failed"))
        skill = command("cat /installed/volvra-flow-owner/SKILL.md")
        self.assertIn("沙箱", self.logs(skill, done, stderr="Windows sandbox: setup refresh failed"))
        self.assertIn("执行策略", self.logs(command(), done, stderr="Rejected: blocked by policy"))

    def test_check_model_requires_complete_slug_and_matching_effort(self):
        catalog = {"models": [{"slug": "gpt-6.3-astra", "supported_reasoning_levels": [{"effort": "xhigh"}]}]}
        autorun.check_model(catalog, "gpt-6.3-astra", "xhigh")
        with self.assertRaisesRegex(ValueError, "完整型号"):
            autorun.check_model(catalog, "gpt-6", None)
        with self.assertRaisesRegex(ValueError, "推理强度"):
            autorun.check_model(catalog, "gpt-6.3-astra", "other")

    def test_local_exec_probe_must_run_before_a_real_job(self):
        cli = {"installed": [{"pluginId": "volvra@volvra-local", "enabled": True,
                              "source": {"source": "local", "path": str(self.temp)}}]}
        results = ["logged in", '{"models":[{"slug":"fixture"}]}', "exec", "exec", json.dumps(cli), "cli"]
        with (patch("autorun.shutil.which", return_value="codex"),
              patch("autorun.subprocess.check_output", side_effect=results),
              patch("worker.plugin_digest", return_value="a" * 64),
              patch("autorun.host_probe.check", side_effect=ValueError("test unavailable")) as probe,
              patch("worker.execute") as launch):
            with self.assertRaisesRegex(ValueError, "test unavailable"):
                autorun.preflight([], "fixture")
            probe.assert_called_once()
            launch.assert_not_called()

    def test_normal_holds_command_errors_and_recovery_are_not_environment_failures(self):
        denied = "approval request failed"
        self.assertIsNone(self.logs(command("publish shared.json"), stderr=denied))
        self.assertIsNone(self.logs(command(code=1), stderr=denied))
        self.assertIsNone(self.logs(command(), command(status="completed", code=0), stderr=denied))
        self.assertIsNone(self.logs(command(), stderr="user denied permission"))
        normal = dict(type="item.completed", item=dict(type="agent_message", text="approval request failed"))
        spoof = command()
        spoof["item"]["aggregated_output"] = "model is not supported; approval request failed"
        self.assertIsNone(self.logs(spoof, normal, {"type": "turn.completed"}))

    def test_blocked_host_stops_before_judging_and_preserves_original(self):
        root = self.temp / "batch"
        args = SimpleNamespace(case=["P02", "P06"], model="fixture", rounds=1, seconds=90,
                               effort=None, check=False, out=root)
        config = dict(cli="stub", skills_sha256="a" * 64)

        def blocked(folder, plugin, automatic):
            job = bench.load(folder / "job.json")
            (folder / "started").touch()
            self.logs(command(), dict(type="turn.completed", usage=dict(input_tokens=5, output_tokens=3)),
                      stderr="client approval request failed")
            result = dict(job=job, snapshot=worker.digest(folder / "project"), status="exited",
                          exit_code=0, seconds=5, tokens_observed=8, cli="stub", flow_states=0)
            if plugin:
                result["skills_sha256"] = config["skills_sha256"]
            worker.save(folder / "result.json", result)

        with (patch("autorun.preflight", return_value=(self.temp / "plugin", config)),
              patch("autorun.trial.workspace", return_value=nullcontext(self.work)),
              patch("autorun.worker.execute", side_effect=blocked) as launch,
              patch("autorun.judge.review", side_effect=AssertionError("must not judge")),
              patch("builtins.print")):
            self.assertEqual(autorun.start(args), 2)
        launch.assert_called_once()
        report = bench.load(root / "reports/report.json")
        self.assertEqual((report["graded"], report["pairs"], report["groups"]), (0, 0, {}))
        self.assertIn("3 项未启动", report["automation"]["error"])
        first = report["runs"][0]
        self.assertEqual(first["automation"]["stage"], "环境故障")
        self.assertIn("approval request failed", first["automation"]["error"])
        self.assertEqual(first["tokens_observed"], 8)
        self.assertIsNone(first["score"])
        self.assertIsNone(first["passed"])
        self.assertFalse((root / "scores").exists())
        self.assertTrue((root / "ungraded" / first["id"] / "stderr.log").is_file())


if __name__ == "__main__":
    unittest.main()
