"""使用临时 Git 仓库、真实的 flow.py 与 kb.py 进程，验证跨会话交付。"""
import json
import subprocess
import sys
from pathlib import Path

from test_flow import (C1, DECISION, DEFECT, ENGINEERING_PLAN, FIX, GUARDS, HAPPY, ISSUE, NO_MOTION, PRD, RETEST, RID,
                       UPDATE, FlowCase, flow, profile_text)
from test_modes import UX
from test_fixtures import isolated_cli
from test_routed_flow import facts
from test_requirement_coverage import write_coverage
import test_page_samples


class FlowCliTest(FlowCase):
    def write_prototype(self):
        super().write_prototype()
        page = dict(test_page_samples.PAGE, source="sources/request.md")
        flow.write_json(self.req / "product-intent.json", dict(test_page_samples.INTENT, pages={"P01": page}))

    def cli(self, command, *args):
        if command in ("prepare", "start") and not self.flow.state_path(RID).exists():
            self.write("sources/request.md", test_page_samples.PAGE["quote"])
            flow.write_json(self.req / "routing.json", facts(ui="design", existing=False))
            args = (*args, "--routing", str(self.req / "routing.json"))
        output = self.run_command(*isolated_cli(flow.SCRIPT_DIR / "flow.py"), command, RID, *args)
        return json.loads(output)

    def check_build(self, commit):
        for kind, command in ENGINEERING_PLAN["commands"].items():
            result = self.cli("engineering-check", "--kind", kind, "--environment", "local", "--", *command)
            self.assertEqual((result["kind"], result["commit"], result["status"]), (kind, commit, "passed"))
            self.assertIn(kind.encode(), (self.req / result["log"]).read_bytes().splitlines())

    def test_project_setup_from_empty_directory_to_ready_without_requirement(self):
        self.check_initialization(with_requirement=False)

    def test_project_setup_defers_the_baseline_until_first_requirement(self):
        self.check_initialization(with_requirement=True)

    def check_initialization(self, with_requirement):
        project = self.root / "空项目 demo"
        project.mkdir()
        script = flow.SCRIPT_DIR / "flow.py"

        def preflight(expected_code):
            result = subprocess.run([sys.executable, script, "--root", project, "preflight"],
                                    cwd=self.root, capture_output=True)
            self.assertEqual(result.returncode, expected_code, result.stdout)
            return json.loads(result.stdout)

        setup = preflight(1)["project_setup"]
        self.assertEqual(setup["skill"], "volvra-project-init")
        self.assertEqual(setup["new_phase"], "configuration")
        self.assertEqual(setup["new"], ["volvra-project-bootstrap"])
        entry = Path(setup["skill_path"])
        self.assertEqual(entry, flow.SCRIPT_DIR.parent / "skills" / setup["skill"] / "SKILL.md")
        self.assertTrue(entry.is_file())
        self.assertEqual(list(project.iterdir()), [])

        git = ("git", "-C", project)
        self.run_command(*git, "init", "--quiet", "--template=")
        branch = self.run_command(*git, "branch", "--show-current")
        self.run_command(sys.executable, *setup["init"][1:])
        profile = project / flow.KNOWLEDGE_DIR / "profile.md"
        draft = profile.read_bytes()
        self.assertEqual(preflight(1)["project_setup"]["skill_path"], str(entry))
        self.assertEqual(profile.read_bytes(), draft)
        self.run_command(sys.executable, flow.KB_SCRIPT, "--root", project, "check")

        def request(command, *args, code=0):
            result = subprocess.run([sys.executable, script, "--root", project, command, RID, *args],
                                    cwd=self.root, capture_output=True)
            self.assertEqual(result.returncode, code, result.stdout)
            return json.loads(result.stdout)

        if with_requirement:
            folder = project / "workspace" / RID
            (folder / "sources").mkdir(parents=True)
            (folder / "sources/request.md").write_text("首个流程", encoding="utf-8")
            flow.write_json(folder / "routing.json", facts(existing=False))
            self.assertEqual(request("prepare", "--routing", folder / "routing.json")["project_setup"]["new_phase"],
                             "configuration")
            self.assertEqual(request("next")["action"], "prepare")
            self.assertEqual(request("start", "--no-ui", code=1)["project_setup"]["new_phase"], "configuration")
            prepared = project / "workspace" / RID
            for name in ("prd.md", "volvra-prd-review.md"):
                (prepared / name).write_bytes((self.req / name).read_bytes())
            write_coverage(prepared, flow.load_json(prepared / "flow/state.json")["routing"])
            self.assertEqual(request("preflight", "--ui", code=1)["project_setup"]["new_phase"], "configuration")
            self.assertEqual(request("preflight", code=1)["project_setup"]["new_phase"], "baseline")
            blocked = request("start", "--no-ui", code=1)
            self.assertFalse(blocked["ok"])
            self.assertEqual(blocked["project_setup"]["new"][1], "volvra-project-scaffold")
            self.assertEqual(profile.read_bytes(), draft)
            self.assertEqual(self.run_command(*git, "branch", "--show-current"), branch)

        def commit(path, title):
            self.run_command(*git, "add", "--", path)
            self.run_command(*git, "-c", "user.name=FlowTest", "-c", "user.email=test@example.invalid",
                             "-c", "commit.gpgsign=false", "commit", "--quiet", "-m",
                             f"test: {title}\n\n修改点：\n- 在测试项目中添加 {path}")

        (project / "main.py").write_text("print('demo')\n", encoding="utf-8")
        commit("main.py", "模拟工程骨架")
        base = self.run_command(*git, "rev-parse", "HEAD")
        self.assertIn("project_setup", preflight(1))
        profile.write_text(profile_text(base=base), encoding="utf-8")
        for command in ("check", "check-profile"):
            self.run_command(sys.executable, flow.KB_SCRIPT, "--root", project, command)
        self.assertIn("project_setup", preflight(1))
        commit(flow.KNOWLEDGE_DIR, "模拟负责人确认后的知识库")
        self.assertNotIn("project_setup", preflight(0))
        self.assertTrue(preflight(0)["ok"])
        self.assertEqual(self.run_command(*git, "branch", "--show-current"), branch)
        if with_requirement:
            self.assertEqual(request("next")["action"], "prepare")
            self.assertTrue(request("start", "--no-ui")["ok"])
        else:
            self.assertFalse((project / "workspace").exists())
            self.assertEqual(self.run_command(*git, "status", "--porcelain"), "")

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
        self.write("sources/request.md", test_page_samples.PAGE["quote"])
        write_coverage(self.req, flow.routing.build(self.root, facts(ui="design", existing=False), req=self.req))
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
        base = commit = self.init_project()
        self.cli("prepare", "--auto")
        self.write_prototype()
        self.write("prd.md", PRD.replace("已确认", "AI 已确认"))
        write_coverage(self.req, self.state()["routing"])
        action = self.cli("start", "--ui")["next"]
        for stage in self.flow.order:
            self.assertEqual((action["mode"], action["stage"]), ("auto", stage))
            if "knowledge" in action:
                self.run_command(sys.executable, *action["knowledge"]["command"][1:])
            files = UX if stage == "ux-design" else HAPPY[stage]
            if stage == "implementation":
                self.register_sample("retention.py", "清理任务在第 29 天误删")
                commit = self.commit_implementation()
            if stage == "build-check":
                self.check_build(commit)
            if stage == "verification":
                self.assertIn("TC-01", action["delivery"]["capture"]["ready"])
                self.assertEqual(action["delivery"]["capture"]["emulator_limit"], 1)
                sample = self.sample_evidence()
                script = ("import os, shutil, pathlib, sys\n"
                          "dest = pathlib.Path(os.environ['VOLVRA_EVIDENCE_DIR'])\n"
                          "shutil.copyfile(sys.argv[1], dest / 'state-1.png')\n"
                          "shutil.copyfile(sys.argv[2], dest / 'state-2.png')\n"
                          "shutil.copyfile(sys.argv[3], dest / 'readback.json')\n")
                result = self.cli("evidence", "TC-01", "--build", commit, "--environment", "PC",
                                  "--summary", "对比清理结果", "--exec", sys.executable, "-c", script,
                                  *map(str, sample["screenshot"]), str(sample["readback"]))
                self.assertEqual(result["status"], "passed")
                self.assertEqual(self.cli("evidence-report")["cases"][0]["attempts"], 1)
            artifacts = self.write_stage_files(stage, action, files, commit)
            receipt = {
                "stage": stage, "attempt": action["attempt"], "revision": action["revision"],
                "owner": action["owner"], "verdict": "pass", "artifacts": artifacts,
                "skipped": NO_MOTION if stage == "ux-design" else [],
                "human_decisions": [], "blocking_issues": [],
            }
            if action["isolation"]:
                receipt["isolation"] = "isolated"
            if stage == "ux-design":
                self.assertEqual(action["design_review"]["kind"], "explore")
                receipt["design_review"] = test_page_samples.design_review("explore")
            if action.get("fidelity", {}).get("receipt_field"):
                receipt["page_checks"] = test_page_samples.checks(self.req, stage, commit, action)
                if stage == "implementation":
                    page = self.req / "flow/page.json"
                    flow.write_json(page, receipt["page_checks"]["P01"])
                    checked = self.cli("page-check", "P01", "--file", page)
                    self.assertEqual(checked["build"], commit)
            if self.flow.stages[stage].get("commit_required"):
                receipt["commit"] = commit
            if stage == "tech-design":
                receipt.update(tech_grade="full", technical_decisions=[DECISION], design_guards=GUARDS,
                               slice_plan=self.single_slice("只清理保留期已满的照片"))
            elif action.get("decision_ids"):
                receipt["decision_updates"] = [UPDATE]
            if stage in ("tech-review", "design-challenge"):
                receipt["design_attempt"] = action["review"]["design_attempt"]
            if stage == "tech-review":
                receipt["slice_review"] = {"S1": "同时验证 29 和 30 天到期边界和清理回退"}
            self.submit_tasks(stage, receipt)
            flow.write_json(self.req / action["receipt"], receipt)
            action = self.cli("complete", stage)["next"]
        self.assertEqual(action["action"], "awaiting-decision")
        self.assertEqual(self.cli("metrics")["pauses"], 0)
        self.assertEqual(self.cli("status")["knowledge_commit"], base)
        path = self.root / "反馈.json"
        flow.write_json(path, {"build": commit, "version": "v1", "released_on": "2026-12-25",
                               "through": "2026-12-26", "records": [
                                   {"id": "A-01", "kind": "audit", "case": "TC-01", "passed": True,
                                    "severity": "P1", "skill": "acceptance-testing", "evidence": "抽查第 1 条"}]})
        feedback = self.cli("quality-feedback", "--file", path)
        self.assertEqual(feedback["rates"]["audit_failure"]["rate"], 0)
        self.assertEqual(feedback, self.cli("metrics")["quality"]["feedback"])

    def test_default_collects_style_between_requirements_and_ux(self):
        self.init_project()
        self.write_prototype()
        self.cli("prepare")
        write_coverage(self.req, self.state()["routing"])
        self.assertEqual(self.cli("start", "--ui")["next"]["pause"]["kind"], "requirements")
        answer = self.root / "答复.txt"
        for kind, text in (("requirements", "确认需求"), ("style", "自由发挥")):
            answer.write_text(text, encoding="utf-8-sig")
            action = self.cli("resume", "--confirm", kind, "--decision", str(answer))
        self.assertEqual(action["design"]["style"], "自由发挥")
        self.assertEqual(action["mode"], "semi")
        self.assertEqual(self.cli("revise", "requirements", "--reason", "调整范围")["action"], "prepare")

    def test_cli_tracks_bug_between_real_builds_and_independent_sessions(self):
        old = self.init_project()
        # 模拟升级前已准备好的轻量任务，后续用当前 CLI 完整执行。
        self.flow.prepare(RID, auto=True)
        action = self.cli("start", "--auto", "--no-ui")["next"]

        def complete(stage, build, verdict="pass", extra_files=None, **changes):
            nonlocal action
            self.assertEqual(action["stage"], stage)
            self.run_command(sys.executable, *action["knowledge"]["command"][1:])
            if stage == "build-check":
                self.check_build(build)
            artifacts = self.write_stage_files(stage, action, {**HAPPY[stage], **(extra_files or {})}, build)
            receipt = {"stage": stage, "attempt": action["attempt"], "owner": action["owner"],
                       "verdict": verdict, "artifacts": artifacts, "skipped": [], "human_decisions": [],
                       "blocking_issues": [], **changes}
            if self.flow.stages[stage].get("commit_required"):
                receipt["commit"] = build
            if action["isolation"]:
                receipt["isolation"] = "isolated"
            if action.get("decision_ids"):
                receipt["decision_updates"] = [UPDATE]
            self.submit_tasks(stage, receipt)
            flow.write_json(self.req / action["receipt"], receipt)
            action = self.cli("complete", stage)["next"]

        complete("tech-design", old, tech_grade="light", technical_decisions=[DECISION], design_guards=GUARDS)
        for stage in ("test-planning", "test-case-review", "implementation", "engineering-review", "build-check"):
            if stage == "implementation":
                old = self.commit_implementation()
            complete(stage, old)
        # 导入失败记录的退出码是 1，执行记录仍须留在本次构建。
        sample = self.sample_evidence(failed=True)
        result = subprocess.run([*isolated_cli(flow.SCRIPT_DIR / "flow.py"), "evidence", RID,
                                 "TC-01", "--build", old, "--environment", "PC", "--summary", "回读不符",
                                 "--status", "failed", "--log", sample["log"], "--readback", sample["readback"]],
                                cwd=self.root, capture_output=True)
        self.assertEqual(result.returncode, 1, result.stdout)
        complete("verification", old, "fail", {"quality/defects.md": DEFECT}, blocking_issues=[ISSUE])
        self.assertEqual(action["quality"]["fix_ids"], [ISSUE["id"]])
        self.run_command("git", "-c", "user.name=FlowTest", "-c", "user.email=test@example.invalid",
                         "-c", "commit.gpgsign=false", "commit", "--allow-empty", "--quiet",
                         "-m", "test: 模拟缺陷修复构建\n\n修改点：\n- 生成复验用的新提交号")
        new = self.run_command("git", "rev-parse", "HEAD")
        complete("fix", new, fixes=[FIX])
        complete("engineering-review", new)
        complete("build-check", new)
        self.assertEqual(action["stage"], "verification")
        self.assertEqual(action["build_commit"], new)
        self.assertIn("quality/defects.md", action["inputs"])
        sample = self.sample_evidence()
        self.cli("evidence", "TC-01", "--build", new, "--environment", "PC", "--summary", "回读一致",
                 "--status", "passed", "--log", sample["log"], "--readback", sample["readback"])
        complete("verification", new, extra_files={"quality/retest.md": RETEST.replace(C1[:7], old)})
        self.assertEqual(action["stage"], "product-acceptance")
        complete("product-acceptance", new)
        complete("quality-review", new)
        complete("release-gate", new)
        self.assertEqual(self.cli("metrics")["quality"]["defects"], {"closed": 1})
        status = self.cli("status")
        events = status["quality"]["defects"][ISSUE["id"]]["history"]
        self.assertEqual([e["build"] for e in events], [old, new, new])
        engineering = status["engineering"]
        self.assertEqual([r["commit"] for r in engineering["reviews"]], [old, new])
        self.assertEqual(len({r["executor"] for r in engineering["reviews"]}), 2)
        runs = [flow.load_json(self.req / path) for path in engineering["runs"]]
        self.assertCountEqual([(r["commit"], r["kind"]) for r in runs],
                              [(sha, kind) for sha in (old, new) for kind in ENGINEERING_PLAN["commands"]])
