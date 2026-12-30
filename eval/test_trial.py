"""No Codex installation, model calls or submitted code needed."""
import os
from pathlib import Path
import tempfile
import tomllib
import unittest
from unittest.mock import patch

import trial


class TrialTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.project = Path(tmp.name)
        (self.project / "orders.json").write_bytes(b"original")
        (self.project / ".codex").mkdir()
        (self.project / ".codex/config.toml").write_text("unused")

    def test_sandbox_has_its_own_copy_config_and_stdin(self):
        def invoke(cmd, folder, seconds, data, *, env, cwd):
            self.assertEqual(cmd[1:5], ["sandbox", "-P", "trial", "-C"])
            self.assertEqual(data, b"one case")
            self.assertNotIn("MODEL_TOKEN", env)
            self.assertEqual(Path(env["CODEX_HOME"]), cwd)
            policy = tomllib.loads((cwd / "config.toml").read_text("utf-8"))["permissions"]["trial"]
            work = Path(cmd[5])
            self.assertEqual(policy["filesystem"], {":root": "read", str(work): "write"})
            self.assertFalse(policy["network"]["enabled"])
            self.assertFalse((work / ".codex").exists())
            self.assertEqual((work / "orders.json").read_bytes(), b"input")
            (work / "orders.json").write_bytes(b"changed input")
            (folder / "events.jsonl").write_bytes(b"real output")
            (folder / "stderr.log").touch()
            return 0, "exited"

        with (patch.dict(os.environ, MODEL_TOKEN="private"),
              patch("trial.shutil.which", return_value="codex"),
              patch("trial.worker.invoke", side_effect=invoke) as runner):
            result = trial.run(self.project, ["python", "orders.py"], b"one case", {"orders.json": b"input"})
        self.assertEqual(result, (0, b"real output", {"orders.json": b"changed input"}))
        self.assertEqual((self.project / "orders.json").read_bytes(), b"original")
        self.assertFalse(runner.call_args.args[1].exists())

    def test_unavailable_sandbox_never_falls_back_to_local_execution(self):
        with patch("trial.shutil.which", return_value=None), patch("trial.worker.invoke") as runner:
            with self.assertRaises(ValueError):
                trial.preflight()
            runner.assert_not_called()

    def test_reject_path_escape_and_unexpected_commands_before_launch(self):
        with patch("trial.worker.invoke") as runner:
            for cmd, files in ((["python", "../main.py"], {}), (["cmd"], {}),
                               (["node", "main.js"], {"../output": b""})):
                with self.assertRaises(ValueError):
                    trial.run(self.project, cmd, b"", files)
            runner.assert_not_called()

    def test_handle_timeout_and_interrupt_without_retry(self):
        with (patch("trial.shutil.which", return_value="codex"),
              patch("trial.worker.invoke", side_effect=[(1, "timeout"), (1, "interrupted")]) as runner):
            self.assertEqual(trial.run(self.project, ["node", "main.js"], b"", {}), (124, b"", {}))
            with self.assertRaises(KeyboardInterrupt):
                trial.run(self.project, ["node", "main.js"], b"", {})
            self.assertEqual(runner.call_count, 2)


if __name__ == "__main__":
    unittest.main()
