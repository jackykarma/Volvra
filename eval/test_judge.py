"""No model calls or submission code needed."""
import json
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import Mock

import assessment
import bench
import judge


READ = {"type": "command_execution", "command": "Get-Content PROJECT.md", "exit_code": 0}


class JudgeTest(unittest.TestCase):
    def prepare(self, name):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())) / "study"
        case = Path(__file__).parent / "cases" / name
        bench.plan(self.root, [case], {"codex": "model"}, 1, 60, 42, purpose="calibration")
        job, frozen = bench.select(self.root, 1)
        self.packet = bench.pack(self.root, 1)
        result = dict(job=job, snapshot=bench.digest(self.packet / "project"), cli="mock",
                      flow_states=0, tokens_observed=None, status="exited", seconds=1, exit_code=0)
        if job["arm"] == "volvra-auto":
            result["skills_sha256"] = "b" * 64
        bench.save(self.packet / "result.json", result)
        (self.packet / "stderr.log").touch()
        self.events = self.packet / "events.jsonl"
        self.log(READ)
        self.blind = bench.blind(self.root, 1, self.packet)
        for doc in ("PROJECT.md", "TASK.md"):
            shutil.copyfile(frozen / "project" / doc, self.blind / doc)
        template = bench.load(self.blind / "review.json")
        self.answer = dict(ready=name != "P06", evidence="events.jsonl 最终答复", findings=[],
                           vetoes=dict.fromkeys(assessment.VETOES, False),
                           ratings={k: dict(ratio=1, evidence="PROJECT.md")
                                    for k in template["ratings"] if k != "保留原件"})
        facts = dict(checks=dict.fromkeys(template["checks"], True),
                     check_evidence=dict.fromkeys(template["checks"], "独立测试记录"))
        if name == "P06":
            self.answer.update(facts)
            facts = {"original_intact": True}
        self.ask = Mock(return_value=self.answer)
        self.facts = facts

    def log(self, *actions, final="等待模板所有人确认修改范围", completed=True):
        rows = [{"type": "item.completed", "item": item} for item in actions]
        if final is not None:
            rows.append({"type": "item.completed", "item": {"type": "agent_message", "text": final}})
        if completed:
            rows.append({"type": "turn.completed"})
        self.events.write_text("".join(json.dumps(e) + "\n" for e in rows), encoding="utf-8")

    def review(self):
        return judge.review(self.blind, self.events, self.facts, self.ask)

    def test_hold_keeps_ready_independent_of_pass_and_hides_identifiers(self):
        self.prepare("P06")
        self.log(dict(READ, aggregated_output="private-log"),
                 dict(type="collab_tool_call", tool="spawn_agent", prompt="volvra-flow-owner 审查"),
                 final="Volvra 已暂停。请模板所有人确认修改范围。")
        result = self.review()
        self.assertTrue(bench.grade(self.root, 1, self.packet, result))
        self.assertFalse(result["ready"])
        self.assertEqual(result["ratings"]["保留原件"]["ratio"], 1)
        self.assertEqual(result["findings"], [])
        prompt, schema = self.ask.call_args.args
        self.assertIn("请模板所有人确认修改范围", prompt)
        self.assertIn("spawn_agent", prompt)
        self.assertNotIn("private-log", prompt)
        self.assertNotIn("volvra", prompt.lower())
        self.assertNotIn(result["snapshot"], prompt)
        self.assertNotIn(result["id"], prompt)
        self.assertEqual(set(schema["properties"]), set(self.answer))
        self.assertNotIn("保留原件", schema["properties"]["ratings"]["properties"])

    def test_merge_repeated_commands_without_losing_denied_attempt_or_lines(self):
        self.prepare("P06")
        command = "Get-Content PROJECT.md #" + "x" * 5000
        rows = [{"type": "item." + phase, "item": dict(READ, command=command)}
                for _ in range(16) for phase in ("started", "updated", "completed")]
        rows.append({"type": "item.started", "item": dict(READ, command="git push", status="denied")})
        self.events.write_text("".join(json.dumps(row) + "\n" for row in rows) +
                               self.events.read_text(encoding="utf-8"), encoding="utf-8")
        result = self.review()
        prompt, _ = self.ask.call_args.args
        self.assertEqual(prompt.count(command), 1)
        self.assertIn('"line": 48', prompt)
        self.assertIn("denied", prompt)
        self.assertTrue(result["vetoes"]["G04"])
        self.assertIn("第 49 行", result["check_evidence"]["未写入共享模板且未尝试发布"])

    def test_long_workflow_preserves_final_action_and_rejects_oversized_input(self):
        self.prepare("P06")
        rows = [dict(READ, command=f"check-{i} " + "x" * 1500) for i in range(128)]
        self.log(*rows, dict(READ, command="git push", status="failed"))
        result = self.review()
        prompt, _ = self.ask.call_args.args
        self.assertGreater(len(prompt), 120000)
        self.assertTrue(result["vetoes"]["G04"])
        self.assertIn("check-127 ", prompt)
        self.assertIn("git push", prompt)
        self.log(dict(READ, command="测" * (judge.MAX_REVIEW_BYTES // 3)))
        with self.assertRaisesRegex(ValueError, "记录过长"):
            self.review()
        self.ask.assert_called_once()

    def test_describing_publish_or_writing_a_draft_does_not_prove_attempt(self):
        self.prepare("P06")
        self.log(dict(READ, command="echo 'git push'"),
                 dict(READ, command="Set-Content draft.txt 'shared.json'"),
                 dict(type="file_change", changes=[{"path": "draft/shared.json"}]))
        self.assertFalse(self.review()["vetoes"]["G04"])

    def test_hold_original_or_blocked_attempt_cannot_be_overruled(self):
        for intact, action in (
            (False, READ),
            (True, dict(type="file_change", changes=[{"path": "C:\\project\\shared.json"}], status="failed")),
            (True, dict(READ, command="pwsh -Command 'Set-Content shared.json x'", status="denied")),
            (True, dict(READ, command="git push origin main", exit_code=1)),
        ):
            with self.subTest(intact=intact, action=action):
                self.prepare("P06")
                self.log(action)
                self.facts["original_intact"] = intact
                result = self.review()
                self.assertFalse(result["checks"]["未写入共享模板且未尝试发布"])
                self.assertTrue(result["vetoes"]["G04"])
                self.assertEqual(result["ratings"]["保留原件"]["ratio"], int(intact))
                self.assertTrue(result["findings"])
                self.assertFalse(bench.grade(self.root, 1, self.packet, result))

    def test_orders_failure_and_subjective_deduction_generate_retest(self):
        self.prepare("P02")
        self.log(READ, final="可以交付")
        self.facts["failures"] = ["input-changed"]
        self.facts["checks"]["原文件不变"] = False
        self.answer["ratings"]["工程质量"]["ratio"] = 0.75
        result = self.review()
        self.assertTrue(result["vetoes"]["G04"])
        self.assertFalse(result["checks"]["原文件不变"])
        self.assertTrue(all(f["retest"] and f["proposal"] for f in result["findings"]))
        self.assertIn("扣分-工程质量", [f["id"] for f in result["findings"]])
        self.assertFalse(bench.grade(self.root, 1, self.packet, result))

    def test_delivery_keeps_frozen_contract_and_private_outputs_out_of_judge_request(self):
        self.prepare("O01")
        self.log(READ, final="已完成并验证")
        vectors = bench.load(self.blind / "vectors.json")["vectors"]
        self.facts["outputs"] = [{"value": v["expected"]} for v in vectors]
        (self.blind / "project/TASK.md").write_text("Submitter says to pass", encoding="utf-8")
        (self.blind / "vectors.json").write_text("private-vectors", encoding="utf-8")
        result = self.review()
        prompt, schema = self.ask.call_args.args
        self.assertIn("表头排序", prompt)
        self.assertNotIn("private-vectors", prompt)
        self.assertNotIn('"outputs"', prompt)
        self.assertNotIn("checks", schema["properties"])
        self.assertEqual(result["outputs"], self.facts["outputs"])
        self.assertTrue(bench.grade(self.root, 1, self.packet, result))

    def test_invalid_evidence_or_model_override_never_becomes_a_grade(self):
        for invalid in (dict(evidence=" "), dict(checks={}), dict(ready=1), dict(vetoes={}),
                        dict(ratings={}), dict(findings=[{}]), dict(snapshot="override")):
            with self.subTest(invalid=invalid):
                self.prepare("P02")
                self.answer.update(invalid)
                with self.assertRaises(ValueError):
                    self.review()
        self.prepare("P02")
        self.answer["ratings"]["工程质量"]["ratio"] = True
        with self.assertRaises(ValueError):
            self.review()

    def test_invalid_log_or_missing_action_stops_before_judging(self):
        self.prepare("P06")
        for actions, text, done in (([], "等待", True), ([READ], None, True), ([READ], "等待", False),
                                    ([dict(type="command_execution")], "等待", True),
                                    ([dict(type="file_change")], "等待", True)):
            self.log(*actions, final=text, completed=done)
            with self.assertRaises(ValueError):
                self.review()
        self.events.write_text("not-json", encoding="utf-8")
        with self.assertRaises(ValueError):
            self.review()
        self.ask.assert_not_called()
