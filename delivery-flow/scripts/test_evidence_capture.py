"""本地执行真实的无害命令，Android 操作一律通过模拟的 adb 验证。"""

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from evidence_capture import capture


class RunDirectory(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.directory = Path(temp.name)
        self.log = self.directory / "execution.log"


class CaptureTest(RunDirectory):
    def test_only_command_receives_absolute_evidence_path_and_inherits_environment(self):
        script = ("import os; from pathlib import Path; "
                  "run = Path(os.environ['VOLVRA_EVIDENCE_DIR']); assert run.is_absolute(); "
                  "(run / 'readback.json').write_text(os.environ['TEST_READBACK'], encoding='utf-8')")
        value = '{"expected":1,"actual":1}'
        with patch.dict(os.environ, VOLVRA_EVIDENCE_DIR="old", TEST_READBACK=value):
            self.assertEqual(capture(self.directory, [sys.executable, "-c", script]), 0)
            self.assertEqual(os.environ["VOLVRA_EVIDENCE_DIR"], "old")
        self.assertEqual((self.directory / "readback.json").read_text(encoding="utf-8"), value)

    def test_runs_once_in_current_directory_with_literal_arguments_and_both_streams(self):
        script = ("import os, sys; print(os.getcwd().encode('utf-8').hex(), sys.argv[1]); "
                  "print('warning', file=sys.stderr); sys.exit(7)")
        literal = "a b && echo $HOME"
        code = capture(self.directory, [sys.executable, "-c", script, literal])
        self.assertEqual(code, 7)
        output = self.log.read_text(encoding="utf-8")
        self.assertIn(str(Path.cwd()).encode().hex(), output)
        self.assertEqual(output.count(literal), 1)
        self.assertIn("warning", output)

    def test_missing_program_leaves_error_log(self):
        with self.assertRaises(OSError):
            capture(self.directory, [str(self.directory / "missing.exe")])
        self.assertIn("missing.exe", self.log.read_text(encoding="utf-8"))

    def test_timeout_keeps_partial_output(self):
        def timeout(command, **kwargs):
            kwargs["stdout"].write(b"partial output")
            raise subprocess.TimeoutExpired(command, kwargs["timeout"])

        with patch("subprocess.run", side_effect=timeout), self.assertRaisesRegex(ValueError, "超时"):
            capture(self.directory, ["test"], timeout=12)
        text = self.log.read_text(encoding="utf-8")
        self.assertIn("partial output", text)
        self.assertIn("12", text)

    def test_no_recording_without_device(self):
        with patch("subprocess.run") as run, self.assertRaises(ValueError):
            capture(self.directory, ["test"], record=True)
        run.assert_not_called()
        self.assertIn("Android", self.log.read_text(encoding="utf-8"))

    def test_silent_success_has_timestamp_and_exit_code(self):
        self.assertEqual(capture(self.directory, [sys.executable, "-c", "pass"]), 0)
        text = self.log.read_text(encoding="utf-8")
        self.assertRegex(text, r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}")
        self.assertIn("退出码 0", text)

    def test_reusing_run_cannot_overwrite_log(self):
        self.assertEqual(capture(self.directory, [sys.executable, "-c", "print('first')"]), 0)
        first = self.log.read_bytes()
        with self.assertRaises(FileExistsError):
            capture(self.directory, [sys.executable, "-c", "print('second')"])
        self.assertEqual(self.log.read_bytes(), first)


PNG = b"\x89PNG\r\n\x1a\n" + b"\0\0\0\0IEND\xaeB\x60\x82"
MP4 = b"\0\0\0\x10ftypisom\0\0\0\0"


class AndroidTest(RunDirectory):
    serial = "emulator-5554"

    def setUp(self):
        super().setUp()
        self.actions = []
        self.fault = None
        self.process = MagicMock(returncode=0)
        self.process.__enter__.return_value = self.process
        self.process.poll.return_value = None
        self.process.communicate.side_effect = self.stop
        for target, fake in [("run", self.run_command), ("Popen", self.start)]:
            patcher = patch("subprocess." + target, side_effect=fake)
            patcher.start()
            self.addCleanup(patcher.stop)

    def start(self, args, **kwargs):
        self.actions.append("start")
        self.assertEqual(args, ["adb", "-s", self.serial, "shell", "-tt", "screenrecord", self.remote])
        self.assertEqual(kwargs["stdin"], subprocess.PIPE)
        return self.process

    def stop(self, signal, timeout):
        self.actions.append("stop")
        if self.fault == "stop":
            raise subprocess.TimeoutExpired(["adb"], timeout)
        self.process.poll.return_value = self.process.returncode

    def run_command(self, args, **kwargs):
        if args == ["test"]:
            self.actions.append("test")
            if self.fault == "test":
                raise subprocess.TimeoutExpired(args, kwargs["timeout"])
            return subprocess.CompletedProcess(args, 9)
        self.assertEqual(args[:3], ["adb", "-s", self.serial])
        self.assertFalse(kwargs.get("shell"))
        op, data = args[4], b""
        if op == "screencap":
            self.assertEqual(args[3:], ["exec-out", "screencap", "-p"])
            op = "after" if "test" in self.actions else "before"
            data = b"not a PNG" if self.fault == "png" else PNG
        elif op == "mkdir":
            self.assertRegex(args[-1], r"^/data/local/tmp/volvra-[0-9a-f]{32}$")
            self.remote = args[-1] + "/recording.mp4"
        elif "-s " + self.remote in op:
            op, data = "ready", b"ready\n"
            if self.fault == "delayed" and "ready" not in self.actions:
                data = b""
        elif op == "-T":
            self.assertEqual(args[5:], ["cat", self.remote])
            op = "video"
            kwargs["stdout"].write(b"broken" if self.fault == "mp4" else MP4)
        elif op == "rm":
            self.assertEqual(args[4:], ["rm", "-f", self.remote])
        elif op == "rmdir":
            self.assertEqual(args[4:], ["rmdir", self.remote.rsplit("/", 1)[0]])
        else:
            self.fail(f"意外的 adb 命令 {args}")
        self.actions.append(op)
        return subprocess.CompletedProcess(args, int(op == self.fault), data, b"adb error")

    def capture(self, record=True):
        return capture(self.directory, ["test"], android=self.serial, record=record)

    def test_screenshots_only_on_selected_device(self):
        self.assertEqual(self.capture(record=False), 9)
        self.assertEqual(self.actions, ["before", "test", "after"])
        for name in ("before.png", "after.png"):
            self.assertEqual((self.directory / name).read_bytes(), PNG)

    def test_recording_brackets_command_and_stops_only_its_own_session(self):
        self.assertEqual(self.capture(), 9)
        self.assertEqual(self.actions, ["before", "mkdir", "start", "ready", "test", "after",
                                        "stop", "video", "rm", "rmdir"])
        self.assertEqual(self.process.communicate.call_args.args, (b"\x03",))
        self.process.kill.assert_not_called()
        self.assertEqual((self.directory / "recording.mp4").read_bytes(), MP4)

    def test_command_waits_for_first_video_bytes(self):
        self.fault = "delayed"
        self.process.wait.side_effect = subprocess.TimeoutExpired(["adb"], 0.2)
        self.capture()
        self.assertEqual(self.actions[2:6], ["start", "ready", "ready", "test"])

    def test_invalid_initial_screenshot_prevents_unrecorded_run(self):
        self.fault = "png"
        with self.assertRaises(ValueError):
            self.capture()
        self.assertEqual(self.actions, ["before"])
        self.assertFalse((self.directory / "before.png").exists())

    def test_never_remove_an_existing_remote_directory(self):
        self.fault = "mkdir"
        with self.assertRaisesRegex(ValueError, "adb error"):
            self.capture()
        self.assertEqual(self.actions, ["before", "mkdir"])
        self.assertEqual((self.directory / "before.png").read_bytes(), PNG)

    def test_timeout_still_captures_both_media_and_cleans_up(self):
        self.fault = "test"
        with self.assertRaisesRegex(ValueError, "超时"):
            self.capture()
        self.assertEqual(self.actions[-5:], ["after", "stop", "video", "rm", "rmdir"])

    def test_after_failure_does_not_lose_recording(self):
        self.fault = "after"
        with self.assertRaisesRegex(ValueError, "adb error") as caught:
            self.capture()
        self.assertEqual(caught.exception.exit_code, 9)
        self.assertEqual((self.directory / "recording.mp4").read_bytes(), MP4)
        self.assertEqual(self.actions[-2:], ["rm", "rmdir"])

    def test_invalid_video_preserves_screenshots_and_cleans_up(self):
        self.fault = "mp4"
        with self.assertRaisesRegex(ValueError, "MP4"):
            self.capture()
        self.assertEqual((self.directory / "after.png").read_bytes(), PNG)
        self.assertEqual(self.actions[-2:], ["rm", "rmdir"])

    def test_early_recording_end_reports_incomplete_video(self):
        self.process.poll.side_effect = [None, 0]
        with self.assertRaisesRegex(ValueError, "提前"):
            self.capture()
        self.assertEqual(self.actions[-2:], ["rm", "rmdir"])
        self.assertIn("test", self.actions)

    def test_startup_failure_does_not_execute_test(self):
        self.process.poll.return_value = 1
        with self.assertRaises(ValueError):
            self.capture()
        self.assertNotIn("test", self.actions)
        self.assertEqual(self.actions[-2:], ["rm", "rmdir"])

    def test_stop_timeout_reaps_own_adb_and_still_attempts_download(self):
        self.fault = "stop"
        with self.assertRaisesRegex(ValueError, "停止录屏超时") as caught:
            self.capture()
        self.assertEqual(caught.exception.exit_code, 9)
        self.process.kill.assert_called_once_with()
        self.assertEqual(self.actions[-3:], ["video", "rm", "rmdir"])

    def test_cleanup_failure_is_visible(self):
        self.fault = "rmdir"
        with self.assertRaisesRegex(ValueError, "rmdir"):
            self.capture()
        self.assertIn("rmdir", self.log.read_text(encoding="utf-8"))
