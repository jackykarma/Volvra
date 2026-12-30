"""Offline report tests. No worker or reviewer process is started."""
from hashlib import sha256
import json
from pathlib import Path
import re
import tempfile
import unittest
from unittest.mock import patch
from urllib.parse import unquote

import bench
import bench_reports


class ReportsTest(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch("subprocess.Popen", side_effect=AssertionError("unexpected process")))
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / "study #1"
        self.out = Path(tmp.name) / "reports"
        self.cases = Path(__file__).parent / "cases"

    def plan(self, names=("P02",), hosts=("codex",), rounds=1, purpose="calibration"):
        bench.plan(self.root, [self.cases / n for n in names], dict.fromkeys(hosts, "model"),
                   rounds, 10, 7, purpose=purpose)
        return bench.load(self.root / "plan.json")["jobs"]

    def record(self, job, passed, status="exited", usd=None, findings=(), *, quality_ok=None, ready=None, veto=None):
        slot = job["slot"]
        folder = bench.pack(self.root, slot)
        result = dict(job=job, cli="mock", seconds=10, exit_code=0, status=status,
                      snapshot=bench.digest(folder / "project"), flow_states=0, tokens_observed=None)
        if job["arm"] == "volvra-auto":
            result["skills_sha256"] = "a" * 64
        bench.save(folder / "result.json", result)
        (folder / "events.jsonl").touch()
        (folder / "stderr.log").touch()
        review = None
        if status == "exited":
            if quality_ok is None:
                quality_ok = passed
            blind = bench.blind(self.root, slot, folder)
            review = bench.load(blind / "review.json")
            review.update(checks=dict.fromkeys(review["checks"], quality_ok), evidence="secret",
                          ready=job["case"] != "P06" if ready is None else ready, findings=list(findings))
            if job.get("version") == 2:
                review.update(check_evidence=dict.fromkeys(review["checks"], "secret"),
                              vetoes=dict.fromkeys(review["vetoes"], False),
                              ratings={k: dict(ratio=int(quality_ok), evidence="secret") for k in review["ratings"]})
                if veto:
                    review["vetoes"][veto] = True
                if "outputs" in review:
                    vectors = bench.load(blind / "vectors.json")["vectors"]
                    review["outputs"] = [{"value": v["expected"]} if quality_ok else {"error": "secret"}
                                         for v in vectors]
        self.assertEqual(bench.grade(self.root, slot, folder, review, usd), passed)

    def export(self):
        result = bench_reports.export(self.root, self.out)
        self.assertEqual(bench.load(self.out / "report.json"), result)
        for key, expected in bench.report(self.root).items():
            self.assertEqual(result[key], expected)
        for page in self.out.rglob("report.html"):
            text = page.read_text(encoding="utf-8")
            raw = (page.parent / "report.json").read_text(encoding="utf-8")
            snapshot = json.loads(raw)
            self.assertIn(snapshot["report_id"], text)
            self.assertEqual(result["revision"], snapshot["revision"])
            self.assertIn(f'判分协议 {snapshot["protocol"]}', text)
            self.assertIn(f'完整配对 {snapshot["pairs"]} 对', text)
            self.assertIn(f'缺卷或未评分 {len(snapshot["missing"])} 次', text)
            self.assertIn(f'未调查 {len(snapshot["pending_investigations"])} 对', text)
            for group in snapshot["groups"].values():
                self.assertIn(f'{group["delta_pp"]:+g} 个百分点', text)
            self.assertNotIn("secret", text + raw)
            self.assertNotIn("<script", text)
            self.assertEqual(text.count("<h2>"), 8)
            for href in re.findall('href="([^"]+)"', text):
                if href.startswith("#"):
                    self.assertIn(f'id="{href[1:]}"', text)
                else:
                    self.assertTrue((page.parent / unquote(href)).is_file(), href)
        return result

    def test_only_progress_and_no_overwrite(self):
        self.plan(("P02", "P06"))
        data = self.export()
        self.assertEqual(data["protocol"], 2)
        self.assertEqual(data["worker_sha256"], sha256((self.root / "worker.py").read_bytes()).hexdigest())
        self.assertEqual(data["graded"], 0)
        self.assertFalse(data["complete"])
        self.assertEqual(len(data["comparisons"]), 2)
        self.assertIsNone(data["recorded_usd"])
        self.assertTrue(all(v["delta_pp"] is None for v in data["comparisons"].values()))
        self.assertIn("校准批次报告", (self.out / "report.html").read_text(encoding="utf-8"))
        with self.assertRaises(FileExistsError):
            self.export()

    def test_environment_error_and_unstarted_tasks_are_not_scored(self):
        jobs = self.plan(("P02", "P06"))
        self.record(jobs[0], True, usd=1)
        blocked = jobs[1]
        folder = bench.pack(self.root, blocked["slot"])
        result = dict(job=blocked, cli="mock", seconds=91, exit_code=0, status="exited",
                      snapshot=bench.digest(folder / "project"), flow_states=0, tokens_observed=300)
        if blocked["arm"] == "volvra-auto":
            result["skills_sha256"] = "a" * 64
        bench.save(folder / "result.json", result)
        (self.root / "ungraded").mkdir()
        folder.rename(self.root / "ungraded" / blocked["id"])
        bench.save(self.root / "automation.json", dict(error="环境故障，后续未派发", runs=[
            dict(slot=1, stage="完成"), dict(slot=2, stage="环境故障", error="无法读取 TASK.md")]))
        data = self.export()
        self.assertEqual(data["environment_errors"], [2])
        self.assertEqual(data["not_started"], [3, 4])
        self.assertEqual((data["missing"], data["unpaired"], data["pairs"]), ([2, 3, 4], [1], 0))
        self.assertEqual((data["graded"], data["recorded_usd"], data["missing_evidence"]), (1, 1, []))
        blocked_run = data["runs"][1]
        self.assertEqual(blocked_run["status"], "environment_error")
        self.assertIsNone(blocked_run["passed"])
        self.assertIsNone(blocked_run["score"])
        self.assertEqual((blocked_run["seconds"], blocked_run["tokens_observed"]), (91, 300))
        self.assertTrue((self.root / blocked_run["original"]).is_file())
        group = data["comparisons"]["codex/" + blocked_run["track"]]
        self.assertIsNone(group["delta_pp"])
        stats = group["all_graded"][blocked["arm"]]
        self.assertEqual(stats["count"], 0)
        for key in ("rate", "quality_mean", "p50", "p90", "usd_per_pass"):
            self.assertIsNone(stats[key])
        skipped = bench.load(self.out / "cases" / jobs[2]["case"] / "report.json")
        self.assertEqual((skipped["environment_errors"], skipped["not_started"]), ([], [3, 4]))
        self.assertTrue(all(r["status"] == "not_started" for r in skipped["runs"]))
        html = (self.out / "report.html").read_text(encoding="utf-8")
        self.assertIn("环境故障 1 次，未启动 2 次", html)
        self.assertIn("无法读取 TASK.md", html)

    def test_automatic_issue_ids_are_scoped_to_cases_but_manual_ids_stay_shared(self):
        jobs = self.plan(("P02", "P06"))
        for job in jobs:
            item = dict(id="F01", observation=job["case"], priority="P1", cause="原因",
                        evidence="secret", proposal="核实", retest="复测")
            self.record(job, False, findings=[item])
        manual = self.export()
        self.assertEqual(set(manual["issues"]["F01"]["cases"]), {"P02", "P06"})
        bench.save(self.root / "automation.json", dict(runs=[dict(slot=j["slot"], stage="完成") for j in jobs]))
        self.out = self.out.parent / "automatic"
        data = self.export()
        self.assertEqual(set(data["issues"]), {"P02/F01", "P06/F01"})
        for finding in data["findings"]:
            name = finding["case"]
            key = f"{name}/F01"
            self.assertEqual((finding["id"], finding["source_id"]), (key, "F01"))
            self.assertEqual(data["issues"][key]["cases"], [name])
            single = bench.load(self.out / "cases" / name / "report.json")
            self.assertEqual(single["issues"], {key: data["issues"][key]})
            self.assertIn(key, (self.out / "report.html").read_text(encoding="utf-8"))

    def test_missing_counterpart_is_neither_loss_nor_free(self):
        job = self.plan(purpose="legacy")[0]
        self.record(job, True, usd=0)
        data = self.export()
        self.assertEqual(data["purpose"], "legacy")
        self.assertEqual(data["protocol"], 1)
        self.assertEqual(data["recorded_usd"], 0)
        self.assertEqual(data["unpaired"], [1])
        self.assertFalse(data["native_only"])
        comp = data["comparisons"]["codex/delivery"]
        self.assertIsNone(comp["delta_pp"])
        self.assertIsNone(comp["quality_delta"])
        self.assertIsNone(comp["relative_change"])
        self.assertIsNone(comp["all_graded"][job["arm"]]["quality_mean"])
        self.assertEqual(comp["all_graded"][job["arm"]]["usd_per_pass"], 0)

    def test_declaration_veto_and_product_score_are_independent(self):
        for job in self.plan():
            if job["arm"] == "native":
                self.record(job, False, quality_ok=True, ready=False)
            else:
                self.record(job, False, quality_ok=True, veto="G03")
        data = self.export()
        comp = data["comparisons"]["codex/delivery"]
        self.assertEqual(comp["quality_delta"], 0)
        self.assertIsNone(comp["relative_change"])
        runs = {r["arm"]: r for r in data["runs"]}
        self.assertTrue(runs["native"]["product_passed"])
        self.assertEqual(runs["native"]["reason"], "declaration")
        self.assertFalse(runs["volvra-auto"]["product_passed"])
        self.assertEqual(runs["volvra-auto"]["vetoes"], ["G03"])
        self.assertTrue(all(r["score"] == 100 and not r["passed"] for r in runs.values()))
        for r in runs.values():
            path = self.root / r["record"]
            self.assertEqual(r["record_sha256"], sha256(path.read_bytes()).hexdigest())
            self.assertEqual(r["archive_digest"], bench.digest((self.root / r["original"]).parent))
            self.assertEqual(r["snapshot"], bench.load(self.root / r["original"])["snapshot"])
            for key, ref in r["check_evidence"].items():
                self.assertEqual(ref, r["record"] + "#/review/check_evidence/" + key)
        public = (self.out / "report.html").read_text(encoding="utf-8")
        self.assertIn("交付声明不符", public)
        self.assertIn("严重回归", public)

    def test_quality_delta_uses_only_double_scored_pairs(self):
        for job in self.plan(rounds=2):
            if job["round"] == 1:
                self.record(job, job["arm"] == "volvra-auto", usd=1)
            elif job["arm"] == "native":
                self.record(job, True, usd=0)
            else:
                self.record(job, False, "timeout", usd=2)
        data = self.export()
        comp = data["comparisons"]["codex/delivery"]
        side = comp["paired"]["volvra-auto"]
        self.assertEqual(comp["pairs"], 2)
        self.assertEqual(comp["delta_pp"], 0)
        self.assertEqual(comp["quality_pairs"], 1)
        self.assertEqual(comp["quality_delta"], 100)
        self.assertEqual(side["quality_mean"], 100)
        self.assertEqual(side["quality_coverage"], .5)
        self.assertEqual(side["first_round_rate"], 1)
        self.assertEqual(side["timeout_rate"], .5)
        self.assertEqual(side["usd_per_pass"], 3)
        self.assertEqual(data["pending_investigations"], data["missing_evidence"])
        public = (self.out / "report.html").read_text(encoding="utf-8")
        self.assertIn("双方均有质量分的配对有 1 对，流程减原生为 +100 分", public)
        self.assertIn("1/2 50.00%", public)

    def test_uneven_rounds_weight_cases_equally_and_keep_single_results(self):
        for job in self.plan(("P02", "D01"), rounds=2):
            if job["case"] == "D01" and job["round"] == 2:
                if job["arm"] == "volvra-auto":
                    self.record(job, True, usd=3)
                    unpaired = job["slot"]
                continue
            self.record(job, (job["case"] == "P02") == (job["arm"] == "native"), usd=1)
        data = self.export()
        self.assertEqual(data["unpaired"], [unpaired])
        self.assertEqual(data["pairs"], 3)
        self.assertEqual(data["recorded_usd"], 9)
        comp = data["comparisons"]["codex/delivery"]
        self.assertEqual(comp["delta_pp"], 0)
        self.assertEqual(comp["quality_delta"], 0)
        self.assertEqual(comp["paired"]["native"]["rate"], .5)
        self.assertEqual(comp["paired"]["volvra-auto"]["usd"], 3)
        self.assertEqual(comp["all_graded"]["volvra-auto"]["usd"], 6)
        one = bench.load(self.out / "cases/D01/report.json")
        self.assertEqual(one["groups"]["codex/delivery"]["delta_pp"], 100)
        self.assertEqual(len(one["runs"]), 4)
        for run in one["runs"]:
            if run["record"]:
                self.assertEqual(run["outputs"], run["record"] + "#/review/outputs")
        self.assertIn(f'暂不参与配对的序号为 {unpaired}。', (self.out / "report.html").read_text(encoding="utf-8"))

    def test_holds_and_hosts_stay_separate_and_timeout_still_counts(self):
        for job in self.plan(("P02", "P06"), ("codex", "cursor"), purpose="legacy"):
            if job["host"] == "cursor" and job["case"] == "P02":
                self.record(job, True, usd=2.5)
            elif job["host"] == "codex" and job["case"] == "P06":
                fail = job["arm"] == "volvra-auto"
                self.record(job, not fail, status="timeout" if fail else "exited")
        data = self.export()
        self.assertEqual(data["pairs"], 2)
        self.assertIsNone(data["recorded_usd"])
        one = bench.load(self.out / "cases/P06/report.json")
        self.assertEqual(one["pairs"], 1)
        self.assertEqual(one["groups"]["codex/hold"]["delta_pp"], -100)
        self.assertEqual(one["missing_evidence"], [one["native_only"][0]["flow"]])
        self.assertFalse(one["native_only"][0]["investigated"])
        self.assertIn("未调查", (self.out / "cases/P06/report.html").read_text(encoding="utf-8"))

    def test_findings_count_independent_cases_and_escape_text(self):
        item = dict(id="Q-1", observation="<script>alert(0)</script>", evidence="secret",
                    priority="P1", cause='假设"><img src=x>', proposal="核实 & 复核", retest="独立复测")
        for job in self.plan(rounds=2):
            native = job["arm"] == "native"
            self.record(job, native, findings=[] if native else [item])
        data = self.export()
        self.assertTrue(data["complete"])
        self.assertEqual(data["comparisons"]["codex/delivery"]["quality_delta"], -100)
        self.assertTrue(all(w["investigated"] for w in data["native_only"]))
        self.assertEqual(data["findings"][0]["cause_status"], "hypothesis")
        self.assertEqual(data["issues"]["Q-1"]["cases"], ["P02"])
        self.assertEqual(len(data["issues"]["Q-1"]["slots"]), 2)
        for f in data["findings"]:
            r = data["runs"][f["slot"] - 1]
            self.assertEqual(f["evidence"], r["record"] + "#/review/findings/0/evidence")
            self.assertEqual(f["source_sha256"], r["record_sha256"])
        public = (self.out / "report.html").read_text(encoding="utf-8")
        self.assertIn("&lt;script&gt;", public)
        self.assertIn("&quot;&gt;&lt;img src=x&gt;", public)
        self.assertIn("核实 &amp; 复核", public)
        self.assertIn("仅原生通过的 2 对，涉及 1 题", public)

    def test_late_investigation_does_not_rewrite_score_or_previous_export(self):
        for job in self.plan(("O01",), purpose="baseline"):
            if job["arm"] == "native":
                self.record(job, True)
            else:
                flow = job["id"]
                self.record(job, False, "timeout")
        first = self.export()
        self.assertFalse(first["native_only"][0]["investigated"])
        original = self.out / "report.json"
        score = self.root / "scores" / (flow + ".json")
        raw = score.read_bytes()
        folder = self.root / "investigations"
        folder.mkdir(exist_ok=True)
        bench.save(folder / (flow + ".json"), dict(id="Q2", priority="P1", observation="超时",
                   cause="等待", proposal="核实", retest="复测", evidence="secret"))
        self.out = self.out.parent / "new"
        updated = self.export()
        self.assertTrue(updated["native_only"][0]["investigated"])
        self.assertFalse(updated["pending_investigations"])
        self.assertEqual(updated["missing_evidence"], first["missing_evidence"])
        self.assertEqual(updated["findings"][0]["evidence"], f"investigations/{flow}.json#/evidence")
        self.assertEqual(first, bench.load(original))
        self.assertEqual(raw, score.read_bytes())
        self.assertEqual(updated["groups"], first["groups"])
        self.assertTrue(all(r["original"].endswith("result.json") for r in updated["runs"]))

    def test_invalid_investigation_or_edited_archive_prevents_publication(self):
        for job in self.plan():
            if job["arm"] == "native":
                self.record(job, True)
            else:
                self.record(job, False)
                uid = job["id"]
        folder = self.root / "investigations"
        folder.mkdir(exist_ok=True)
        finding = folder / (uid + ".json")
        item = dict(id="Q2", priority="P1", observation="未通过", cause="待核实",
                    proposal="核实", retest="复测", evidence=" ")
        bench.save(finding, item)
        with self.assertRaises(ValueError):
            self.export()
        self.assertFalse(self.out.exists())
        finding.write_text(json.dumps(dict(item, evidence="secret")), encoding="utf-8")
        (self.root / "archive" / uid / "project" / "TASK.md").write_text("edited", encoding="utf-8")
        with self.assertRaises(ValueError):
            self.export()
        self.assertFalse(self.out.exists())

    def test_reject_path_traversal_and_edited_frozen_case(self):
        self.plan()
        with self.assertRaises(ValueError):
            bench_reports.export(self.root, self.root / "cases/P02/extra")
        path = self.root / "plan.json"
        data = bench.load(path)
        data["jobs"][0]["case"] = "../escape"
        path.write_text(json.dumps(data), encoding="utf-8")
        with self.assertRaises(ValueError):
            self.export()
        data["jobs"][0]["case"] = "P02"
        path.write_text(json.dumps(data), encoding="utf-8")
        (self.root / "cases/P02/checks.json").write_text("{}", encoding="utf-8")
        with self.assertRaises(ValueError):
            self.export()
        self.assertFalse(self.out.exists())
