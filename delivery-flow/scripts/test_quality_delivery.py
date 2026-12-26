"""验证专业交接、独立验收与准出的一致性。"""
from test_flow import C1, HAPPY, RID, SPECIALISTS, FlowCase, flow


class DeliveryTest(FlowCase):
    def setUp(self):
        super().setUp()
        self.start_legacy()
        self.advance("tech-design", tech_grade="light")

    def ready(self, **options):
        for stage in ("test-planning", "test-case-review", "implementation"):
            ok, errors, _ = self.advance(stage, **(options if stage == "test-planning" else {}))
            self.assertTrue(ok, errors)

    def review(self, **options):
        self.assertTrue(self.advance("verification", **options)[0])
        self.assertTrue(self.advance("product-acceptance")[0])
        self.assertEqual(self.action()["stage"], "quality-review")

    def test_legacy_stage_order(self):
        state = self.state()
        state["flags"].pop("quality_review", None)
        state["quality"]["version"] = 1
        self.flow.save_state(RID, state)
        self.ready(specialists={})
        self.assertNotIn("tasks", self.action()["quality"])
        self.assertTrue(self.advance("verification")[0])
        self.assertTrue(self.advance("product-acceptance")[0])
        self.assertEqual(self.action()["stage"], "release-gate")

    def test_task_inputs_triggers_and_stale_dependencies(self):
        self.assertFalse(self.advance("test-planning", specialists={})[0])
        files = dict(HAPPY["test-planning"])
        files["quality/test-cases.md"] = files["quality/test-cases.md"].replace("data", "api,device")
        self.ready(files=files, specialists=dict(SPECIALISTS, exploration={"required": True, "reason": "中断恢复"}))
        q = self.action()["quality"]
        self.assertTrue({"exploration", "review", "device", "api"} <= set(q["ready"]))
        self.assertNotIn("engineering/volvra-code-review.md", q["tasks"]["review"]["inputs"])
        self.assertTrue(q["tasks"]["formal"]["skip_reason"])
        self.assertEqual(q["tasks"]["acceptance"]["status"], "waiting")
        self.assertFalse(self.advance("verification", submit=False)[0])
        self.submit_tasks("verification", {"verdict": "pass"})
        tasks = self.action()["quality"]["tasks"]
        self.assertEqual(tasks["acceptance"]["status"], "done")
        path = self.req / tasks["review"]["receipt"]
        flow.write_json(path, dict(flow.load_json(path), summary="已按新范围补查"))
        self.assertEqual(self.action()["quality"]["tasks"]["acceptance"]["status"], "invalid")
        self.write(tasks["api"]["artifact"], "已改写原交付物")
        self.assertEqual(self.action()["quality"]["tasks"]["api"]["status"], "invalid")

    def test_review_veto_reopens_verification_only_then_rechecks_same_build(self):
        self.ready()
        self.review()
        action = self.action()
        old = action["quality"]["round"]
        self.assertIn("quality/evidence/manifest.json", action["inputs"])
        name = "quality/delivery-review.md"
        text = HAPPY["quality-review"][name].replace("可信性：通过", "可信性：阻塞")
        self.assertFalse(self.advance("quality-review", files={name: text})[0])
        rejected = text.replace("交付结论：通过", "交付结论：需补正\n- 补正要求：重新回读原始记录")
        ok, errors, state = self.advance("quality-review", "fail", files={name: rejected})
        self.assertTrue(ok, errors)
        self.assertEqual(state["stage"], "verification")
        self.assertNotIn("product-acceptance", state["completed"])
        self.assertIn(name, self.action()["inputs"])
        self.assertNotEqual(self.action()["quality"]["round"], old)
        self.review(collect=False)
        self.assertFalse(self.advance("quality-review", files={name: HAPPY["quality-review"][name].replace("{round}", old)})[0])
        self.assertTrue(self.advance("quality-review")[0])
        self.assertIn(name, self.action()["inputs"])
        self.assertEqual(self.action()["build_commit"], C1)

    def test_review_isolation_and_all_dimensions_required(self):
        self.ready()
        self.review()
        name = "quality/delivery-review.md"
        self.assertFalse(self.advance("quality-review", files={name: HAPPY["quality-review"][name].replace("覆盖性", "其它")})[0])
        files = {name: flow.DEGRADED_NOTE + "\n" + HAPPY["quality-review"][name]}
        self.assertFalse(self.advance("quality-review", isolation="degraded", files=files)[0])
        self.assertFalse(self.advance("quality-review", executor="review-session")[0])

    def test_reviewer_must_sample_current_cases_and_cannot_be_the_coordinator(self):
        self.ready()
        self.review()
        name = "quality/delivery-review.md"
        files = {name: HAPPY["quality-review"][name].replace("抽查 TC-01", "抽查 TC-99")}
        self.assertFalse(self.advance("quality-review", files=files)[0])
        self.assertFalse(self.advance("quality-review", executor="verification-session")[0])
        self.assertTrue(self.advance("quality-review")[0])

    def test_unverified_specialist_blocks_direct_release(self):
        self.ready(specialists=dict(SPECIALISTS, formal={"required": True, "reason": "删除仅执行一次"}))
        self.review(outcomes={"formal": "unverified"})
        self.assertTrue(self.advance("quality-review")[0])
        self.assertFalse(self.advance("release-gate")[0])
        files = {"quality/volvra-release-gate.md": "- 建议：建议有条件放行 formal 未验证 {c7}\n{results}"}
        self.assertTrue(self.advance("release-gate", files=files)[0])

    def test_legacy_release_label_anchored_unique(self):
        self.ready()
        self.review()
        self.assertTrue(self.advance("quality-review")[0])
        path = "quality/volvra-release-gate.md"
        for prefix in ("讨论建议：建议放行", "- 建议：建议放行\n- 准出建议：建议不放行"):
            self.assertFalse(self.advance("release-gate", files={path: prefix + " {c7}\n{results}"})[0])
        files = {path: "- **建议**：建议不放行 {c7}\n{results}"}
        self.assertTrue(self.advance("release-gate", "fail", files=files)[0])
