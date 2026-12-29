"""动效按需列出，设计、工程和验收共用同一版编号。"""
import motion_checks
from test_evidence_media import mp4
from test_flow import ENGINEERING_PLAN, HAPPY, RID, FlowCase
from test_modes import UX
from test_flow import C1


SPEC = "experience/motion-spec.md"
INTERACTION = "experience/interaction-spec.md"
SELF = "engineering/volvra-code-review.md"
REVIEW = "experience/volvra-design-fidelity-review.md"
SKIP = [{"skill": "volvra-motion-design", "reason": "只改按钮文案，状态即时切换"}]
DESIGN = {
    **UX,
    INTERACTION: "打开筛选面板 动效[M01]，关闭面板 动效[M02]",
    SPEC: """## 动效清单
| 编号 | 来源 | 场景与触发条件 | 目的 | 起止状态 | 时长 | 缓动 | 打断行为 | 减少动态效果 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| M01 | 筛选稿 | 点筛选 | 展示选项 | 位移 100% 到 0 | 240ms | ease-out | 原位反向 | 立即展开 |
| M02 | 筛选稿 | 点关闭 | 返回列表 | 位移 0 到 100% | 200ms | ease-in | 原位反向 | 立即关闭 |
""",
}
CHECKS = """
## 动效自查
| 编号 | 实现位置 | 判定 | 自查依据 |
| --- | --- | --- | --- |
| M01 | ui/FilterPanel.ts open | 通过 | 展开中关闭测试通过，减弱时无位移 |
| M02 | ui/FilterPanel.ts:2 | 通过 | 关闭中重开测试通过，减弱时即时关闭 |
"""
WALK = """
- 动效构建：{commit}
## 动效验收
| 编号 | 判定 | 走查依据 |
| --- | --- | --- |
| M01 | 通过 | 展开中关闭时没有跳变，减弱时直接展开 |
| M02 | 通过 | 重开衔接平滑，减弱时立即关闭 |
"""


def plan(ids="M01、M02", tags="motion"):
    files = dict(HAPPY["test-planning"])
    path = "quality/test-cases.md"
    files[path] = files[path].replace("取证：data", f"取证：{tags}\n- 动效：{ids}")
    return files


def observations(req, commit, revision=0):
    video = f"flow/screens/{revision}/{commit}/ux-review/panel.mp4"
    target = req / video
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(mp4(count=8, frames=8))
    return {
        "M01": dict(trigger="点筛选", start="面板在下边界外", end="面板完全展开",
                    interrupt="展开 120ms 时关闭，原位反向", reduced="直接显示面板", recording=video),
        "M02": dict(trigger="点关闭", start="面板完全展开", end="面板在下边界外",
                    interrupt="关闭到一半重开，从当前位置返回", reduced="直接隐藏面板", recording=video)}


class MotionTest(FlowCase):
    def setUp(self):
        super().setUp()
        self.write_prototype()

    def test_motion_requires_actual_trigger_states_interrupt_reduced_and_recording(self):
        state = self.flow.initial_state(RID, True)
        state.update(stage="ux-review", build_commit=C1, visual_checks_version=1)
        state["flags"]["motion_ids"] = ["M01", "M02"]
        state["quality"]["delivery"] = {}
        self.write(SPEC, DESIGN[SPEC])
        self.write(REVIEW, WALK.format(commit=C1))
        receipt = dict(verdict="pass", conclusions={REVIEW: "pass"}, motion_checks=observations(self.req, C1))
        row = receipt["motion_checks"]["M01"]
        for field, value in (("trigger", "点关闭"), ("start", ""), ("end", "通过"),
                             ("interrupt", "未验证"), ("reduced", "不适用"), ("recording", "old.mp4")):
            previous = row[field]
            row[field] = value
            with self.subTest(field=field), self.assertRaisesRegex(ValueError, "M01"):
                motion_checks.validate(self.req, state, receipt)
            row[field] = previous
        motion_checks.validate(self.req, state, receipt)
        (self.req / row["recording"]).write_bytes(mp4())
        state.update(stage="release-gate")
        with self.assertRaisesRegex(ValueError, "录屏"):
            motion_checks.validate(self.req, state, receipt)

    def accept(self, stage, **kwargs):
        ok, errors, _ = self.advance(stage, **kwargs)
        self.assertTrue(ok, errors)

    def reject(self, stage, reason, **kwargs):
        ok, errors, state = self.advance(stage, **kwargs)
        self.assertFalse(ok)
        self.assertIn(reason, " ".join(errors))
        self.assertEqual(state["stage"], stage)

    def test_skip_without_extra_artifact_and_legacy_compatibility(self):
        self.start(ui=True)
        self.assertEqual(self.action()["motion"]["spec"], SPEC)
        self.assertNotIn(SPEC, self.action()["artifacts"])
        self.reject("ux-design", "skipped", files=UX, skipped=[])
        self.accept("ux-design", files=UX, skipped=SKIP)
        self.assertNotIn("motion", self.action())
        self.assertNotIn(SPEC, self.action()["inputs"])
        self.flow.revise(RID, "ux", "沿用旧版约定")
        state = self.state()
        del state["motion_version"]
        self.flow.save_state(RID, state)
        self.assertNotIn("motion", self.action())
        self.accept("ux-design", files=UX, skipped=[])

    def test_no_silent_skip_or_orphan_ids(self):
        self.start(ui=True)
        self.reject("ux-design", "跳过", files={**UX, INTERACTION: DESIGN[INTERACTION]}, skipped=SKIP)
        self.reject("ux-design", "M02", files={**DESIGN, INTERACTION: "动效[M01]"})
        self.assertNotIn("motion_ids", self.state()["flags"])

    def test_duplicate_and_incomplete_design(self):
        self.start(ui=True)
        self.reject("ux-design", "重复", files={**DESIGN, SPEC: DESIGN[SPEC].replace("M02", "M01")})
        self.reject("ux-design", "减少动态效果", files={**DESIGN, SPEC: DESIGN[SPEC].replace("立即关闭", "待定")})

    def test_confirmation_baseline_and_revision(self):
        self.assertEqual(self.flow.start(RID, True, False, visual_source="skip"), [])
        self.flow.resume(RID, "确认", confirm="requirements")
        files = {k: v for k, v in DESIGN.items() if "visual-" not in k}
        self.accept("ux-design", files=files)
        self.assertIn(SPEC, self.action()["pause"]["artifacts"])
        self.flow.resume(RID, "确认", confirm="ux")
        self.accept("tech-design", tech_grade="light")
        self.flow.revise(RID, "tech", "改用已有组件")
        self.assertIn(SPEC, self.action()["inputs"])
        self.assertEqual(self.action()["motion"]["ids"], ["M01", "M02"])
        self.write(SPEC, DESIGN[SPEC].replace("240ms", "220ms"))
        self.assertEqual(self.action()["target"], "ux")
        self.flow.revise(RID, "ux", "改为即时切换")
        self.accept("ux-design", files=HAPPY["ux-design"], skipped=SKIP)
        self.assertNotIn(SPEC, self.action()["pause"]["artifacts"])
        self.assertEqual(len(self.flow.document_history(RID, SPEC)), 1)

    def planning(self):
        self.start(ui=True)
        self.accept("ux-design", files=DESIGN)
        self.accept("tech-design", tech_grade="light")

    def test_plan_requires_motion_evidence_for_every_id(self):
        self.planning()
        self.assertIn("| M01 | 待自查 | 待规划 | 待走查 |", self.flow.report(RID))
        self.reject("test-planning", "motion", files=plan(tags="ui"))
        self.reject("test-planning", "M02", files=plan("M01、M03"))
        self.assertNotIn("plan", self.state()["evidence"])

    def test_existing_motion_regression_does_not_require_new_design(self):
        self.start(ui=True)
        self.accept("ux-design", files=UX, skipped=SKIP)
        self.accept("tech-design", tech_grade="light")
        self.reject("test-planning", "M01", files=plan())
        path = "quality/test-cases.md"
        files = dict(HAPPY["test-planning"])
        files[path] = files[path].replace("取证：data", "取证：motion")
        self.accept("test-planning", files=files)
        self.assertNotIn("motion", self.action())

    def test_author_must_implement_all_motion(self):
        self.planning()
        self.accept("test-planning", files=plan())
        self.accept("test-case-review")
        files = dict(HAPPY["implementation"])
        files[SELF] += CHECKS
        self.reject("implementation", "M02", files={**files, SELF: files[SELF].replace("M02", "M03")})
        self.reject("implementation", "未验证", files={**files, SELF: files[SELF].replace("| 通过 |", "| 未验证 |")})

    def commit_panel(self, cancel_previous=False):
        source = self.root / "ui/FilterPanel.ts"
        source.parent.mkdir(exist_ok=True)
        cancel = "el.getAnimations().forEach(a => a.cancel()); " if cancel_previous else ""
        source.write_text(
            "export function open(el: Element) { " + cancel + "el.animate([{opacity:0},{opacity:1}], 240) }\n"
            "export function close(el: Element) { " + cancel + "el.animate([{opacity:1},{opacity:0}], 200) }\n",
            encoding="utf-8")
        self.run_command("git", "add", "--", "ui/FilterPanel.ts")
        self.run_command("git", "-c", "user.name=FlowTest", "-c", "user.email=test@example.invalid",
                         "-c", "commit.gpgsign=false", "commit", "--quiet", "-m",
                         "test: 调整临时筛选面板的动效\n\n修改点：\n- 在 FilterPanel.ts 中实现展开与收起")
        return self.git.head_commit()

    def test_motion_location_must_resolve_in_reported_commit(self):
        base = self.init_project()
        commit = self.commit_panel()
        state = self.flow.initial_state(RID, True)
        state["flags"]["motion_ids"] = ["M01", "M02"]
        state["stage"] = "implementation"
        receipt = {"verdict": "pass", "commit": commit}
        (self.root / "untracked.ts").write_text("export function open() {}", encoding="utf-8")
        for location in ("ui/FilterPanel.ts open", "ui/FilterPanel.ts#open", "`ui/FilterPanel.ts:1`",
                         "ui/FilterPanel.ts#L1"):
            with self.subTest(location=location):
                self.write(SELF, CHECKS.replace("ui/FilterPanel.ts open", location))
                motion_checks.validate(self.req, state, receipt)
        for location in ("Panel.open", "missing.ts open", "ui:1", "../ui/FilterPanel.ts:1",
                         str(self.root / "ui/FilterPanel.ts") + ":1", "untracked.ts open",
                         ".volvra/knowledge/profile.md:1", "ui/FilterPanel.ts:0", "ui/FilterPanel.ts#L3",
                         "ui/FilterPanel.ts#notImplemented", "ui/FilterPanel.ts pen"):
            with self.subTest(location=location), self.assertRaisesRegex(ValueError, "M01.*实现位置"):
                self.write(SELF, CHECKS.replace("ui/FilterPanel.ts open", location))
                motion_checks.validate(self.req, state, receipt)
        self.write(SELF, CHECKS)
        with self.assertRaisesRegex(ValueError, "M01.*实现位置"):
            motion_checks.validate(self.req, state, dict(receipt, commit=base))
        self.assertEqual(state["motion_bank"]["author"]["M01"]["build"], commit)
        state["stage"] = "fix"
        self.write(SELF, CHECKS.replace("ui/FilterPanel.ts:2", "Panel.close"))
        with self.assertRaisesRegex(ValueError, "M02.*实现位置"):
            motion_checks.validate(self.req, state, receipt)
        state.pop("path_checks_version")
        motion_checks.validate(self.req, state, receipt)

    def verify(self):
        self.init_project()
        self.planning()
        self.accept("test-planning", files=plan())
        self.accept("test-case-review")
        commit = self.commit_panel()
        files = dict(HAPPY["implementation"])
        files[SELF] += CHECKS
        self.accept("implementation", files=files, commit=commit)
        self.accept("engineering-review", commit=commit)
        for kind, command in ENGINEERING_PLAN["commands"].items():
            self.flow.engineering_check(RID, kind, "PC", command)
        self.accept("build-check", commit=commit)
        task = self.action()["quality"]["tasks"]["ui"]
        self.assertEqual(task["scope"], ["TC-01"])
        self.assertIn(SPEC, task["inputs"])
        self.assertEqual(task["motion"]["ids"], ["M01", "M02"])
        sample = self.sample_evidence()
        incomplete = self.flow.record_evidence(RID, "TC-01", build=commit, environment="PC", summary="仅终态截图",
                                               status="passed", log=sample["log"], screenshot=sample["screenshot"])
        self.assertEqual(incomplete["case_status"], "unverified")
        video = self.req / "panel.mp4"
        video.write_bytes(mp4(count=2, frames=2))
        self.flow.record_evidence(RID, "TC-01", build=commit, environment="PC", summary="展开和关闭",
                                  status="passed", log=sample["log"], screenshot=sample["screenshot"],
                                  recording=[video])
        for name in ("results.md", "index.html"):
            self.assertIn("M02", (self.req / "quality/evidence" / name).read_text(encoding="utf-8"))
        self.accept("verification", commit=commit, collect=False)
        return commit

    def test_walkthrough_and_release(self):
        commit = self.verify()
        files = dict(HAPPY["ux-review"])
        files[REVIEW] += WALK
        self.reject("ux-review", "M02", files={**files, REVIEW: files[REVIEW].replace("M02", "M03")}, commit=commit)
        self.accept("ux-review", files=files, commit=commit, motion_checks=observations(self.req, commit))
        for stage in ("product-acceptance", "quality-review", "release-gate"):
            self.accept(stage, commit=commit)
        self.assertIn("| M02 | 通过 | TC-01 通过 | 通过 |", self.flow.report(RID))

    def test_failed_walkthrough_returns_to_fix_and_requires_new_checks(self):
        commit = self.verify()
        files = dict(HAPPY["ux-review"])
        files[REVIEW] += WALK.replace("M01 | 通过", "M01 | 未通过")
        self.reject("ux-review", "M01", files=files, commit=commit)
        files[REVIEW] = files[REVIEW].replace("验收结论：通过", "验收结论：阻断发布")
        conclusions = {REVIEW: "fail", "experience/usability-walkthrough-report.md": "pass"}
        self.accept("ux-review", verdict="fail", files=files, conclusions=conclusions, commit=commit)
        self.assertEqual(self.action()["stage"], "fix")
        self.assertIn("| M01 | 待自查 | TC-01 待验证 | 待走查 |", self.flow.report(RID))
        new = self.commit_panel(cancel_previous=True)
        self.reject("fix", "动效自查", commit=new)
        self.accept("fix", files={**HAPPY["fix"], SELF: HAPPY["fix"][SELF] + CHECKS}, commit=new)

    def test_unverified_walkthrough_is_disclosed(self):
        commit = self.verify()
        files = dict(HAPPY["ux-review"])
        files[REVIEW] = "验收结论：修复 P1 后建议发布" + WALK.replace("M02 | 通过", "M02 | 未验证")
        conclusions = {REVIEW: "conditional", "experience/usability-walkthrough-report.md": "pass"}
        self.accept("ux-review", files=files, conclusions=conclusions, commit=commit,
                    motion_checks={"M01": observations(self.req, commit)["M01"]})
        self.assertIn("| M02 | 通过 | TC-01 通过 | 未验证 |", self.flow.report(RID))
        self.accept("product-acceptance", commit=commit)
        self.accept("quality-review", commit=commit)
        self.reject("release-gate", "M02", commit=commit)
        release = "quality/volvra-release-gate.md"
        report = HAPPY["release-gate"][release].replace("建议放行", "建议有条件放行")
        self.reject("release-gate", "M02", files={release: report}, conclusions={release: "conditional"}, commit=commit)
        self.accept("release-gate", files={release: report + "\n- 动效走查未验证：M02，发布前补测关闭动作"
                                            "\n- 体验条件：UX-DESIGN 补测关闭动作后复核"},
                    conclusions={release: "conditional"}, commit=commit)
