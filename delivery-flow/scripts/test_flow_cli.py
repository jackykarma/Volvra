"""使用临时 Git 仓库、真实的 flow.py 与 kb.py 进程，验证跨会话交付。"""
import json
import subprocess
import sys

from test_flow import DECISION, HAPPY, PRD, RID, UPDATE, FlowCase, flow, profile_text
from test_modes import UX


class FlowCliTest(FlowCase):
    def run_command(self, *args):
        result = subprocess.run(args, cwd=self.root, capture_output=True, encoding="utf-8")
        self.assertEqual(result.returncode, 0, (args, result.stderr, result.stdout))
        return result.stdout.strip()

    def cli(self, command, *args):
        output = self.run_command(sys.executable, str(flow.SCRIPT_DIR / "flow.py"), command, RID, *args)
        return json.loads(output)

    def init_project(self):
        self.run_command("git", "init", "--quiet")
        for index in (0, 1):
            if index:
                base = self.run_command("git", "rev-parse", "HEAD")
                self.write_profile(profile_text(base=base))
                self.run_command("git", "add", flow.KNOWLEDGE_DIR)
            self.run_command("git", "-c", "user.name=FlowTest", "-c", "user.email=test@example.invalid",
                             "-c", "commit.gpgsign=false", "commit", "--allow-empty", "--quiet",
                             "-m", "test: 建立临时流程测试基线\n\n修改点：\n- 初始化测试项目")
        return self.run_command("git", "rev-parse", "HEAD")

    def test_restore_git_blob_after_head_moves_preserves_bytes_and_index(self):
        self.init_project()
        self.write_prototype()
        original = b"\x89PNG\r\n\x00\x80\xff"
        rel = "sources/design/稿件.png"
        self.write(rel, "")
        file = self.req / rel
        file.write_bytes(original)
        relative = file.relative_to(self.root).as_posix()
        self.run_command("git", "add", "--", relative)
        commit = ("git", "-c", "user.name=FlowTest", "-c", "user.email=test@example.invalid",
                  "-c", "commit.gpgsign=false", "commit", "--quiet", "-m",
                  "test: 更新测试稿件\n\n修改点：\n- 保存测试用正式稿")
        self.run_command(*commit)
        oid = self.run_command("git", "rev-parse", "HEAD:" + relative)
        self.cli("start", "--auto", "--ui", "--design-input", "visual")
        record, = self.cli("history", "--path", rel)
        self.assertEqual(self.state()["documents"]["objects"][record["files"][rel]], oid)
        file.write_bytes(b"replacement")
        self.run_command("git", "add", "--", relative)
        self.run_command(*commit)
        head = self.run_command("git", "rev-parse", "HEAD")
        self.run_command("git", "add", "--", str(self.req / "prd.md"))
        index = self.run_command("git", "write-tree")
        out = self.root / "旧稿"
        self.cli("restore", str(record["id"]), "--output", str(out), "--path", rel)
        self.assertEqual((out / rel).read_bytes(), original)
        self.assertEqual(file.read_bytes(), b"replacement")
        self.assertEqual(head, self.run_command("git", "rev-parse", "HEAD"))
        self.assertEqual(index, self.run_command("git", "write-tree"))

    def test_auto_runs_to_decision_through_real_context_packs(self):
        commit = self.init_project()
        self.cli("prepare", "--auto")
        self.write_prototype()
        self.write("prd.md", PRD.replace("已确认", "AI 已确认"))
        action = self.cli("start", "--ui")["next"]
        for stage in self.flow.order:
            self.assertEqual((action["mode"], action["stage"]), ("auto", stage))
            if "knowledge" in action:
                self.run_command(sys.executable, *action["knowledge"]["command"][1:])
            files = UX if stage == "ux-design" else HAPPY[stage]
            if stage == "verification":
                sample = self.sample_evidence()
                script = ("import os, shutil, pathlib, sys\n"
                          "dest = pathlib.Path(os.environ['VOLVRA_EVIDENCE_DIR'])\n"
                          "shutil.copyfile(sys.argv[1], dest / 'state.png')\n"
                          "shutil.copyfile(sys.argv[2], dest / 'readback.json')\n")
                result = self.cli("evidence", "TC-01", "--build", commit, "--environment", "PC",
                                  "--summary", "对比清理结果", "--exec", sys.executable, "-c", script,
                                  str(sample["screenshot"][0]), str(sample["readback"]))
                self.assertEqual(result["status"], "passed")
                self.assertEqual(self.cli("evidence-report")["cases"][0]["attempts"], 1)
            files = self.stage_files(stage, action, files)
            for path, content in files.items():
                self.write(path, content.replace("{c7}", commit[:7]))
            receipt = {
                "stage": stage, "attempt": action["attempt"], "revision": action["revision"],
                "owner": action["owner"], "verdict": "pass", "artifacts": list(files),
                "skipped": [], "human_decisions": [], "blocking_issues": [],
            }
            if action["isolation"]:
                receipt["isolation"] = "isolated"
            if self.flow.stages[stage].get("commit_required"):
                receipt["commit"] = commit
            if stage == "tech-design":
                receipt.update(tech_grade="full", technical_decisions=[DECISION])
            elif action.get("decision_ids"):
                receipt["decision_updates"] = [UPDATE]
            flow.write_json(self.req / action["receipt"], receipt)
            action = self.cli("complete", stage)["next"]
        self.assertEqual(action["action"], "awaiting-decision")
        self.assertEqual(self.cli("metrics")["pauses"], 0)
        self.assertEqual(self.cli("status")["knowledge_commit"], commit)

    def test_default_collects_style_between_requirements_and_ux(self):
        self.init_project()
        self.write_prototype()
        self.cli("prepare")
        self.assertEqual(self.cli("start", "--ui")["next"]["pause"]["kind"], "requirements")
        answer = self.root / "答复.txt"
        for kind, text in (("requirements", "确认需求"), ("style", "自由发挥")):
            answer.write_text(text, encoding="utf-8-sig")
            action = self.cli("resume", "--confirm", kind, "--decision", str(answer))
        self.assertEqual(action["design"]["style"], "自由发挥")
        self.assertEqual(action["mode"], "semi")
        self.assertEqual(self.cli("revise", "requirements", "--reason", "调整范围")["action"], "prepare")
