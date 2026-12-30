"""Exercise production gates on synthetic projects, with no host or model."""
from contextlib import redirect_stderr, redirect_stdout
from copy import deepcopy
from hashlib import sha256
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch
from zipfile import ZipFile

import replay


class StageReplayTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        cls.out = Path(temp.name) / "all"
        # The only child process allowed for the offline run is git rev-parse.
        with patch.object(replay.subprocess, "check_output", return_value="a" * 40) as git, \
                patch("subprocess.Popen", side_effect=AssertionError("unexpected subprocess")):
            cls.report = replay.run(cls.out)
        git.assert_called_once_with(["git", "rev-parse", "HEAD"], cwd=replay.ROOT,
                                    stderr=replay.subprocess.DEVNULL, text=True, timeout=5)
        cls.rows = {row["id"]: row for row in cls.report["results"]}

    def test_gates_and_controls(self):
        self.assertEqual(len(self.rows), 11)
        self.assertEqual(self.report["counts"]["passed"], 5)
        for key, row in self.rows.items():
            with self.subTest(key=key):
                if row["expected"] == row["baseline"]:
                    self.assertEqual(row["status"], "passed", row)
                else:
                    # A future production fix should improve the result without a test rewrite.
                    self.assertIn(row["status"], {"reproduced", "fixed"}, row)
        self.assertEqual(self.report["exit_code"], int(bool(self.report["counts"].get("reproduced"))))

    def test_product_issue_history_and_disposition(self):
        for key in ("maintenance", "partial", "file-defect"):
            row = self.rows[key]
            before = row["trace"][2]
            self.assertEqual(before["stage"], "verification")
            self.assertFalse(before["accepted"])
            self.assertEqual([issue["id"] for issue in before["product_issues"]], row["issues"])
            self.assertEqual(row["trace"][-2]["note"], row["resume"])
            end = row["trace"][-1]
            if key == "file-defect":
                self.assertEqual(end["next_stage"], "fix")
            elif row["actual"] == "cleared":
                self.assertTrue(end["accepted"])
                self.assertEqual(end["product_issues"], [])
            else:
                self.assertFalse(end["accepted"])
                self.assertIn(row["issues"][-1], [i["id"] for i in end["product_issues"]])

    def test_archive_binds_actual_receipts_and_reports(self):
        saved = json.loads((self.out / "report.json").read_text(encoding="utf-8"))
        self.assertEqual(saved, self.report)
        archive = self.out / saved["archive"]["file"]
        self.assertEqual(saved["archive"]["sha256"], replay.sha(archive))
        script = "delivery-flow/scripts/flow.py"
        self.assertEqual(saved["source"]["sha256"][script], replay.sha(replay.ROOT / script))
        with ZipFile(archive) as z:
            for name, digest in saved["inputs"].items():
                self.assertEqual(sha256(z.read("inputs/" + name)).hexdigest(), digest)
            for row in saved["results"]:
                prefix = row["snapshot"]
                before = json.loads(z.read(prefix + "/before/flow/state.json"))
                after = json.loads(z.read(prefix + "/after/flow/state.json"))
                self.assertEqual(before["stage"], "verification")
                self.assertEqual(before["history"], [])
                self.assertEqual(before["build_commit"], after["build_commit"])
                self.assertEqual(after["stage"], row["trace"][-1]["next_stage"])
                for event in row["trace"]:
                    if event["stage"] == "resume":
                        continue
                    receipt = json.loads(z.read(prefix + "/after/" + event["receipt"]))
                    self.assertEqual(receipt["stage"], event["stage"])
                    if row["case"] == "release-conflict" and event["stage"] == "product-acceptance":
                        self.assertEqual((receipt["verdict"], receipt["blocking_issues"]), ("pass", []))
                        self.assertIn(row["report"], z.read(prefix + "/after/acceptance.md").decode().replace("\r", ""))
                if row["case"] == "release-conflict" and row["actual"] == "pass":
                    self.assertEqual(after["history"][-1]["conclusions"][replay.RELEASE], "pass")

    def test_wrong_build_is_real_and_missing_file_is_removed_only_in_its_copy(self):
        with ZipFile(self.out / "snapshots.zip") as z:
            for key in ("current", "missing", "wrong-build"):
                row = self.rows[key]
                target = "quality/" + row["trace"][-1]["link"]
                self.assertIn(replay.C2 if key == "wrong-build" else replay.C1, target)
                self.assertIn(row["snapshot"] + "/before/" + target, z.namelist())
                self.assertEqual(row["snapshot"] + "/after/" + target in z.namelist(), key != "missing")
            self.assertEqual(self.rows["wrong-build"]["actual"], "rejected")
            self.assertEqual(self.rows["current"]["actual"], "accepted")

    def test_html_uses_archived_results_and_escapes_raw_gate_output(self):
        saved = json.loads((self.out / "report.json").read_text(encoding="utf-8"))
        page = (self.out / "report.html").read_text(encoding="utf-8")
        self.assertEqual(page, replay.render(saved))
        self.assertEqual(page.count("<table>"), 3)
        for value in ('lang="zh-CN"', 'name="viewport"', 'href="snapshots.zip"', 'href="report.json"',
                      self.report["archive"]["sha256"], "共 11 条", "5 条对照符合预期"):
            self.assertIn(value, page)
        altered = deepcopy(saved)
        altered["results"][0]["trace"][-1]["errors"] = ["<script>alert(1)</script>"]
        altered["results"][0]["condition"] = "<img src=x>"
        rendered = replay.render(altered)
        self.assertIn("&lt;script&gt;alert(1)&lt;/script&gt;", rendered)
        self.assertNotIn("<script>", rendered)
        self.assertNotIn("<img", rendered)

    def test_repeated_cli_run_and_overwrite_refusal(self):
        out = self.out.parent / "one"
        with redirect_stdout(io.StringIO()) as stdout:
            code = replay.main(["--case", "release-conflict", "--out", str(out)])
        summary = json.loads(stdout.getvalue())
        self.assertEqual(summary["exit_code"], code)
        repeated = json.loads(Path(summary["report"]).read_text(encoding="utf-8"))
        self.assertEqual(set(repeated["cases"]), {"release-conflict"})
        self.assertNotEqual(repeated["run_id"], self.report["run_id"])
        self.assertEqual(repeated["inputs"], self.report["inputs"])
        for row in repeated["results"]:
            self.assertEqual(row["actual"], self.rows[row["id"]]["actual"])
        digest = replay.sha(out / "report.json")
        with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as exit_status:
            replay.main(["--out", str(out)])
        self.assertEqual(exit_status.exception.code, 2)
        self.assertEqual(replay.sha(out / "report.json"), digest)

    def test_mixed_statuses_never_hide_a_regression_or_error(self):
        for name, outcomes, status, code in (
                ("fixed", ["blocked", "blocked", "pass"], "fixed", 0),
                ("regression", ["blocked", "blocked", "blocked"], "regression", 2),
                ("error", [ValueError("fixture changed"), "pass", "pass"], "error", 2)):
            with self.subTest(name=name), patch.dict(replay.CASES, {"release-conflict": Mock(side_effect=outcomes)}):
                report = replay.run(self.out.parent / name, "release-conflict")
                self.assertEqual(report["cases"]["release-conflict"]["status"], status)
                self.assertEqual(report["exit_code"], code)
                self.assertEqual(report["results"][-1]["status"], "regression" if status == "regression" else "passed")

    def test_unrelated_rejection_does_not_count_as_a_fix(self):
        driver = replay.Replay(None, [])
        with patch.object(driver, "complete", side_effect=[
                {"accepted": True}, {"accepted": False, "errors": ["缺少或为空：acceptance.md"]}]):
            self.assertEqual(driver.conflict(self.rows["no-go"]), "unrelated-rejection")


if __name__ == "__main__":
    unittest.main()
