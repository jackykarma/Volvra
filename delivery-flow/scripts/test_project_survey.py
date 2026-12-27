"""首批范围、取证、运行覆盖与知识起草联测。"""
import sys
import zlib
from unittest.mock import patch

from project_init import wizard
import project_survey as survey
from test_flow import FlowCase, flow
from test_evidence_media import png


class SurveyTest(FlowCase):
    def setUp(self):
        super().setUp()
        self.init_project()
        self.run_command(sys.executable, flow.KB_SCRIPT, "init")
        (self.root / "theme.css").write_text("p {color: red}", encoding="utf-8")
        self.run_command("git", "add", "--", "theme.css")
        self.run_command("git", "-c", "user.name=Test", "-c", "user.email=test@example.invalid", "-c",
                         "commit.gpgsign=false", "commit", "-m", "test: 添加样式样本\n\n修改点：\n- 新增主题测试数据")
        self.sha = self.run_command("git", "rev-parse", "HEAD")
        self.run_dir = self.root / "workspace/project-init/demo"
        self.run_dir.mkdir(parents=True)
        self.media = self.root / "test.png"
        self.media.write_bytes(png(zlib.compress(b"\0\0\0\0")))
        self.inventory = {
            "scope": "只查首页", "baseline": self.sha, "environment": "Android 模拟器", "build": "demo-1",
            "items": [
                {"id": "P1", "kind": "product", "name": "相册"},
                {"id": "U1", "kind": "page", "name": "首页 <script>"},
                {"id": "U2", "kind": "page", "name": "详情"},
                {"id": "C1", "kind": "token", "name": "标题颜色"},
            ],
        }
        self.findings = {"U1": {"observation": "首页可见", "media": ["home"]},
                         "P1": {"question": "是否对外开放？", "owner": "产品组"},
                         "C1": {"observation": "标题是红色", "refs": ["theme.css#L1"], "value": "#ff0000"}}
        self.save()

    def save(self):
        flow.write_json(self.run_dir / "inventory.json", self.inventory)
        flow.write_json(self.run_dir / "findings.json", self.findings)

    def record(self, origin="live"):
        survey.record(self.run_dir, "home", self.media, origin, "启动应用后进入首页", "U1")

    def test_report_includes_gaps_and_safe_html_and_importable_source(self):
        self.record()
        result = survey.report(self.root, self.run_dir, export=True)
        self.assertEqual(result["counts"]["page"], {"verified": 1, "pending": 0, "uncovered": 1})
        self.assertEqual(result["counts"]["product"]["pending"], 1)
        self.assertEqual(result["runtime"], ["U1"])
        html = (self.run_dir / "index.html").read_text(encoding="utf-8")
        self.assertNotIn("<script>", html)
        self.assertIn("home.png", html)
        self.assertIn("#ff0000", html)
        snapshot = result["sources"]["C1"].split("#")[0]
        raw = (self.root / flow.KNOWLEDGE_DIR / snapshot).read_text(encoding="utf-8")
        self.assertIn("#ff0000", raw)
        self.assertNotIn("是否对外开放", raw)
        self.assertEqual(survey.report(self.root, self.run_dir, export=True), result)
        self.assertNotIn("P1", result["sources"])
        batch = self.root / "batch.json"
        flow.write_json(batch, {"modes": {"ui": {"owner": "体验", "mode": "共建"}}})
        self.run_command(sys.executable, flow.KB_SCRIPT, "source-sync", "--input", batch)
        flow.write_json(batch, {"entries": [{
            "id": "KB-ui-0001", "applies_when": "首页", "sources": [result["sources"]["U1"]],
            "conclusion": "当前实现显示首页", "verification": "打开应用",
        }]})
        self.run_command(sys.executable, flow.KB_SCRIPT, "intake", "--input", batch)
        self.run_command(sys.executable, flow.KB_SCRIPT, "check")
        item = self.root / flow.KNOWLEDGE_DIR / "entries/ui/KB-ui-0001.md"
        self.assertIn("status: candidate", item.read_text(encoding="utf-8"))

    def test_provided_is_not_runtime_and_tamper_fails(self):
        self.record("provided")
        self.assertFalse(survey.report(self.root, self.run_dir)["runtime"])
        self.assertEqual(survey.report(self.root, self.run_dir)["counts"]["page"]["verified"], 0)
        with self.assertRaises(ValueError):
            self.record()
        (self.run_dir / "media/home.png").write_bytes(png(zlib.compress(b"\0\1\2\3")))
        with self.assertRaises(ValueError):
            survey.report(self.root, self.run_dir)

    def test_inventory_binding_and_baseline_mismatch(self):
        self.record()
        self.inventory["build"] = "demo-2"
        self.save()
        with self.assertRaises(ValueError):
            survey.report(self.root, self.run_dir)

    def test_new_discoveries_keep_previous_scope(self):
        self.record()
        survey.report(self.root, self.run_dir)
        self.inventory["items"].append({"id": "C2", "kind": "token", "name": "字号"})
        self.save()
        self.assertEqual(survey.report(self.root, self.run_dir)["counts"]["token"]["uncovered"], 1)
        self.inventory["items"].pop(2)
        self.save()
        with self.assertRaisesRegex(ValueError, "不能删除"):
            survey.report(self.root, self.run_dir)

    def test_survey_checks_choices_before_accessing_device(self):
        args = ["survey", "--root", str(self.root), "demo", "record", "home", "--item", "U1",
                "--steps", "进入首页", "--isolated", "--origin", "live", "--android", "test", "org.demo"]
        selection = dict(kind="existing", goal="查看相册", platforms=["android"], baseline=self.sha,
                         scope=self.inventory["scope"], method="code", decision="survey")
        self.assertEqual(wizard(self.root, patch=selection)["next"], "survey-only")
        with patch.object(survey.sys, "argv", args), patch.object(survey, "android") as adb, \
                patch.object(survey.sys, "stdout"):
            self.assertEqual(survey.main(), 1)
            wizard(self.root, patch={**selection, "platforms": ["web"], "method": "full"})
            self.assertEqual(survey.main(), 1)
            adb.assert_not_called()
        wizard(self.root, patch=selection)
        wizard(self.root, patch=dict(method="provided", decision="survey"))
        with self.assertRaises(ValueError):
            self.record()
        self.record("provided")
        wizard(self.root, patch=dict(method="capture", scope="其他页面", decision="survey"))
        with self.assertRaises(ValueError):
            survey.record(self.run_dir, "next", self.media, "live", "打开详情", "U2")
        wizard(self.root, patch=dict(scope=self.inventory["scope"], decision="survey"))
        survey.record(self.run_dir, "next", self.media, "live", "打开详情", "U2")

    def test_static_or_one_frame_does_not_prove_a_journey(self):
        self.inventory["items"][2]["kind"] = "ux"
        self.findings["U2"] = {"observation": "按返回键退出多选", "refs": ["theme.css#L1"]}
        self.save()
        self.record()
        self.assertEqual(survey.report(self.root, self.run_dir)["counts"]["ux"]["pending"], 1)
        survey.record(self.run_dir, "before", self.media, "live", "多选", "U2")
        self.findings["U2"]["media"] = ["before"]
        self.save()
        self.assertEqual(survey.report(self.root, self.run_dir)["counts"]["ux"]["pending"], 1)
        self.media.write_bytes(png(zlib.compress(b"\0\1\2\3")))
        survey.record(self.run_dir, "after", self.media, "live", "退出多选", "U2")
        self.findings["U2"]["media"].append("after")
        self.save()
        self.assertEqual(survey.report(self.root, self.run_dir)["counts"]["ux"]["verified"], 1)
        self.assertFalse(list((self.root / flow.KNOWLEDGE_DIR / "raw").glob("survey-*")))

    def test_no_false_coverage(self):
        self.record()
        for value in [{"refs": ["theme.css#L2"], "observation": "X"}, {"observation": "X"},
                      {"media": ["../home"], "observation": "X"}, {"refs": ["../README#L1"], "observation": "X"},
                      {"media": ["home"], "observation": "其他页面"}]:
            self.findings["U2"] = value
            self.save()
            with self.subTest(value=value), self.assertRaises(ValueError):
                survey.report(self.root, self.run_dir)
        self.inventory["items"].append(self.inventory["items"][0])
        self.save()
        with self.assertRaises(ValueError):
            survey.report(self.root, self.run_dir)

    def test_android_capture_only_selected_foreground_app(self):
        with patch.object(survey.subprocess, "check_output", return_value=b"mCurrentFocus=Window{u0 org.other/.Main}"):
            with self.assertRaises(ValueError):
                survey.android("emulator-5554", "com.example.demo")
        current = b"mCurrentFocus=Window{ab u0 com.example.demo/.Main}"
        with patch.object(survey.subprocess, "check_output", side_effect=[current, b"img", current]):
            self.assertEqual(survey.android("emulator-5554", "com.example.demo"), b"img")
