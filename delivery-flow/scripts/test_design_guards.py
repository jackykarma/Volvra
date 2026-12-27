"""新旧流程、独立评审、风险取舍和准出证据。仅操作临时目录中的合成样本。"""
from copy import deepcopy

from test_flow import (C1, C2, DECISION, ENGINEERING_PLAN, GUARDS, HAPPY, PRD, RID, SPECIALISTS, UPDATE,
                       FlowCase, flow)


SUPPORTED = dict(UPDATE, result="supported", cause="none", summary="回读原件与副本一致",
                 evidence="TC-01 合成照片回读文件")
REFUTED = dict(UPDATE, result="refuted", cause="decision", summary="超出峰值预算",
               evidence="峰值 30 MB，预算 10 MB")
SAFE = dict(GUARDS, red_lines={"R01": "TD-001"}, basis="任务分批写新副本，原件只读",
            excluded_reason="离线合成样本，不传用户数据或操作账户")
STOP = dict(mode="reuse", decision="TD-001", reason="旧设备更新慢", measure="在写入前检查本地开关",
            cost="复用现有配置，维护离线默认值", trigger="原件校验异常", fallback="保留原件，停止入队",
            drill="断网、在途取消并重启后回读")
ADD = dict(mode="add", decision="TD-001", measure="按任务统计有结果的扫描次数和耗时",
           reason="判断是否继续放量", sampling="端上按任务聚合，抽样 10%",
           cost="每日一万次，每次约 300 B，采样后约 300 kB", privacy="只传耗时区间",
           retire="两轮灰度后由产品负责人复核并清理")


class GuardsTest(FlowCase):
    def accept(self, *args, **kwargs):
        ok, errors, _ = self.advance(*args, **kwargs)
        self.assertTrue(ok, errors)

    def reject(self, stage, error, **kwargs):
        ok, errors, _ = self.advance(stage, **kwargs)
        self.assertFalse(ok)
        self.assertIn(error, str(errors))

    def test_guarded_and_pre_upgrade_workflows(self):
        self.start_legacy()
        self.assertIn("volvra-resilience-design", self.action()["skills"])
        self.reject("tech-design", "design_guards", tech_grade="standard", design_guards=None)
        self.assertNotIn("technical_decisions", self.state())
        state = self.state()
        del state["design_guards"]
        self.flow.save_state(RID, state)
        self.assertNotIn("design_guards", self.action())
        self.accept("tech-design", tech_grade="standard")
        self.assertEqual(self.action()["stage"], "design-challenge")
        self.accept("design-challenge")
        self.accept("test-planning")
        self.assertNotIn("priority", self.state()["evidence"]["plan"]["cases"][0])

    def test_mixed_design_and_approval_cannot_discard_prd_risks(self):
        self.write("prd.md", PRD + "\n- 适用红线：R01、R02\n")
        self.start(existing=True)
        files = dict(HAPPY["tech-design"])
        files["engineering/investigation.md"] = "调查入口、后台写入点和已有用户。"
        self.reject("tech-design", "scope", tech_grade="full", files=files, design_guards=SAFE)
        design = dict(SAFE, scope="mixed")
        plan = dict(ENGINEERING_PLAN, baseline={"nesting": 3, "new.nesting": 0},
                    limits={"nesting": 4, "new.nesting": 4})
        self.reject("tech-design", "R02", tech_grade="full", files=files, design_guards=design, engineering_plan=plan)
        design["red_lines"] = dict(design["red_lines"], R02="TD-001")
        self.accept("tech-design", tech_grade="full", files=files, design_guards=design, engineering_plan=plan)
        self.assertEqual(self.action()["design_guards"]["scope"], "mixed")
        self.assertIn("engineering/investigation.md", self.action()["review_inputs"])
        self.assertEqual(self.flow.metrics(RID)["design_guards"]["red_lines"], design["red_lines"])

    def test_prd_project_references_do_not_mask_the_last_global_rule(self):
        prd = PRD + ("\n- 适用红线：R01、R02、R03、R04、R05、R07、R08；项目红线 "
                     "KB-architecture-0002、KB-architecture-0003\n- 判断：R06 不适用。\n")
        self.write("prd.md", prd)
        self.assertEqual(self.flow.start(RID, False, False), [])
        self.flow.resume(RID, "确认", "requirements")
        confirmed = self.state()["confirmations"]
        rules = dict.fromkeys(("R01", "R02", "R03", "R04", "R05", "R07"), "TD-001")
        self.reject("tech-design", "技术方案未覆盖 PRD 红线 ['R08']", tech_grade="full",
                    design_guards=dict(SAFE, red_lines=rules))
        rules["R08"] = "TD-001"
        self.accept("tech-design", tech_grade="full", design_guards=dict(SAFE, red_lines=rules))
        self.assertEqual(self.action()["design_guards"]["red_lines"], rules)
        self.assertEqual(self.state()["confirmations"], confirmed)
        self.assertEqual(flow.read_text(self.req / "prd.md"), prd)

    def test_prd_red_line_errors_block_preflight_and_start_before_confirmation(self):
        self.write("prd.md", PRD + "\n- 适用红线：R01、R09\n")
        errors, _ = self.flow.preflight(RID)
        self.assertEqual(len(errors), 1, errors)
        self.assertIn("R09", errors[0])
        self.assertIn("R01 至 R08", errors[0])
        self.assertEqual(self.flow.start(RID, False, False), errors)
        self.assertFalse(self.flow.state_path(RID).exists())
        self.assertEqual(self.git.branches, [])

    def test_prd_red_line_errors_identify_the_field_and_bad_value(self):
        for value, detail in (
            ("R1", "R1"), ("R01、R01", "重复"), ("", "空"),
            ("R01\n- 适用红线：R02", "一行"), ("R01；不含 R02", "不含"),
            ("R01、、R02", "空"), ("R01；项目红线：", "空"),
            ("R01、KB-architecture-0002", "判断段"),
            ("R01；项目红线 KB-architecture-0002、KB-architecture-0002", "重复"),
            ("R01；项目红线 KB-architecture-002", "KB-architecture-002"),
            ("R01；项目红线 KB-architecture-0002、R08", "R08"),
        ):
            with self.subTest(value=value):
                self.write("prd.md", PRD + "\n- 适用红线：" + value + "\n")
                errors = self.flow.check_entry(RID)
                self.assertEqual(len(errors), 1, errors)
                self.assertIn("适用红线", errors[0])
                self.assertIn(detail, errors[0])

    def test_prd_field_format_cannot_hide_an_unknown_rule(self):
        for line in ("- **适用红线**：R09", "- **适用红线：** R09", "- 适用红线 R09", "适用红线：R09"):
            with self.subTest(line=line):
                self.write("prd.md", PRD + "\n" + line + "\n")
                errors = self.flow.check_entry(RID)
                self.assertEqual(len(errors), 1, errors)
                self.assertIn("适用红线", errors[0])
                self.assertIn("R09", errors[0])

    def test_prd_separate_project_constraints_and_judgments_are_not_global_rules(self):
        self.write("prd.md", PRD + "\n- 适用红线：R01\n- 判断：R08 不适用。\n"
                   "- 项目红线：不得修改原件（KB-architecture-0002）。\n")
        self.start()
        self.accept("tech-design", tech_grade="full", design_guards=SAFE)
        self.assertEqual(self.action()["design_guards"]["red_lines"], {"R01": "TD-001"})

    def test_prd_rule_separators_and_project_notes_are_not_case_syntax(self):
        self.write("prd.md", PRD + "\n- 适用红线: R01, R02，R03 R04; 项目红线: KB-architecture-0002\n")
        self.start()
        rules = dict.fromkeys(("R01", "R02", "R03", "R04"), "TD-001")
        self.reject("tech-design", "R01 至 R08", tech_grade="full",
                    design_guards=dict(SAFE, red_lines={**rules, "KB-architecture-0002": "TD-001"}))
        self.accept("tech-design", tech_grade="full", design_guards=dict(SAFE, red_lines=rules))
        with self.assertRaisesRegex(ValueError, "红线编号"):
            flow.red_lines.case_fields("TC-01", "- 红线：R01；项目红线 KB-architecture-0002", {"data"}, "P0")

    def test_refuted_choice_requires_revision_and_targeted_checks(self):
        self.start()
        self.accept("tech-design", tech_grade="standard")
        name = "engineering/tech-review.md"
        self.reject("tech-review", "隔离", isolation="degraded",
                    files={name: flow.DEGRADED_NOTE + "\n评审结论：通过"})
        self.reject("tech-review", "只能有一行", files={name: "评审结论：通过\n评审结论：需修改"})
        issue = {"id": "TR-01", "severity": "P0", "open": True}
        self.accept("tech-review", "fail", files={name: "评审结论：需修改\nTR-01 内存超限"},
                    decision_updates=[REFUTED], blocking_issues=[issue])
        self.accept("design-challenge")
        self.assertIn(name, self.action()["inputs"])
        self.reject("tech-design", "已被推翻", tech_grade="standard")
        changed = dict(DECISION, choice="分页释放", revision_reason="依据试验结果限制并发解码")
        self.reject("tech-design", "重新独立评审", tech_grade="light", technical_decisions=[changed])
        self.accept("tech-design", tech_grade="standard", technical_decisions=[changed],
                    repairs={"TR-01": "改为分页释放"})
        self.assertEqual(self.action()["stage"], "tech-review")
        self.assertEqual(self.action()["parallel_review"]["review"]["mode"], "verify")
        self.reject("tech-review", "已被推翻", decision_updates=[REFUTED])
        self.accept("tech-review", files={name: "评审结论：通过\nTR-01 已修正"}, resolved={"TR-01": "分页释放后峰值符合预算"})
        self.reject("design-challenge", "已被推翻", decision_updates=[REFUTED])
        self.accept("design-challenge", "fail", files={"quality/design-challenge.md": "方案结论：需修改后重新挑战\nDC-01 分页时序"},
                    blocking_issues=[dict(issue, id="DC-01", change="新分页方案导致跨页结果重复")])
        self.assertNotIn("tech-review", self.state()["completed"])
        self.assertEqual(len(self.state()["technical_decisions"]["assessments"]), 2)

    def test_author_and_both_reviewers_are_distinct(self):
        self.start()
        self.reject("tech-design", "executor", tech_grade="standard", executor=None)
        self.accept("tech-design", tech_grade="standard", executor="author")
        self.reject("tech-review", "executor", executor="author")
        self.accept("tech-review", executor="reviewer")
        self.reject("design-challenge", "executor", executor="reviewer")
        self.accept("design-challenge", executor="challenger")

    def test_budget_privacy_and_cost_of_stopping(self):
        self.start()
        for key, field, choice in (("product", "cost", ADD), ("technical", "privacy", ADD)):
            item = dict(choice)
            del item[field]
            self.reject("tech-design", field, tech_grade="standard", design_guards=dict(GUARDS, **{key: item}))
        self.accept("tech-design", tech_grade="standard",
                    design_guards=dict(GUARDS, product=ADD, technical=ADD, resilience=STOP))
        self.assertEqual(self.action()["design_guards"]["required_decisions"], ["TD-001"])
        self.assertIn("原件校验异常", (self.req / "engineering/technical-decisions.md").read_text(encoding="utf8"))
        self.assertIn("技术观测 新增", self.flow.report(RID))
        self.flow.revise(RID, "tech", "取消非必要上报")
        self.assertNotIn("design_guards", self.flow.metrics(RID))
        self.accept("tech-design", tech_grade="light")
        self.assertEqual(self.action()["stage"], "test-planning")

    def test_risk_based_choices_allow_deferral_without_new_controls(self):
        self.start()
        self.reject("tech-design", "drill", tech_grade="standard",
                    design_guards=dict(GUARDS, resilience=dict(STOP, drill="待定")))
        defer = {"mode": "defer", "reason": "客户端已有本地批次上限，暂不接入远程服务"}
        self.reject("tech-design", "revisit", tech_grade="standard", design_guards=dict(GUARDS, resilience=defer))
        self.accept("tech-design", tech_grade="light",
                    design_guards=dict(GUARDS, resilience=dict(defer, revisit="增加自动清理时复评")))

    def test_spike_needs_a_result_and_red_lines_force_full(self):
        self.start()
        self.reject("tech-design", "full", tech_grade="standard", design_guards=SAFE)
        spike = dict(required=True, criterion="重启后原件未变化", reason="验证低端设备写入中断",
                     evidence="工程预研第 2 节", result="unverified")
        self.reject("tech-design", "预研未通过", tech_grade="full", design_guards=dict(SAFE, spike=spike))
        self.accept("tech-design", tech_grade="full", design_guards=dict(SAFE, spike=dict(spike, result="supported")))

    def design(self):
        self.start_legacy()
        self.accept("tech-design", tech_grade="full", design_guards=SAFE)
        self.accept("tech-review")
        self.accept("design-challenge")

    def plan(self):
        files = dict(HAPPY["test-planning"])
        path = "quality/test-cases.md"
        files[path] = files[path].replace("- 优先级：P0", "- 优先级：P0\n- 红线：R01\n- 验证决策：TD-001")
        return files

    def test_guard_requires_critical_case_and_readback(self):
        self.design()
        self.reject("test-planning", "R01")
        self.reject("test-planning", "data", files={k: v.replace("data", "ui") for k, v in self.plan().items()})
        self.accept("test-planning", files=self.plan())
        self.accept("test-case-review")
        self.assertIn("volvra-project-scaffold", self.action()["skills"])
        self.accept("implementation")
        self.assertIn("volvra-data-integrity-testing", self.action()["skills"])
        self.accept("verification", decision_updates=[SUPPORTED])
        self.accept("product-acceptance")
        self.accept("quality-review")
        self.reject("release-gate", "open", blocking_issues=[{"severity": "P0", "blocks_release": True}])
        self.reject("release-gate", "open", blocking_issues=[{"severity": "P0", "open": 0}])
        self.accept("release-gate")
        self.reject("knowledge-capture", "已被推翻", decision_updates=[REFUTED])
        state = deepcopy(self.state())
        state["build_commit"] = C2
        self.assertEqual(flow.red_lines.release_gaps(state, []), ["TD-001"])

    def test_red_line_requires_p0_and_link_to_correct_decision(self):
        self.design()
        for old, new, message in (("P0", "P1", "P0"), ("TD-001", "TD-099", "R01")):
            self.reject("test-planning", message, files={k: v.replace(old, new) for k, v in self.plan().items()})
        self.accept("test-planning", files=self.plan())

    def test_privacy_review_dispatch_and_unverified_specialist(self):
        self.start_legacy()
        self.accept("tech-design", tech_grade="full", design_guards=dict(SAFE, red_lines={"R02": "TD-001"}))
        self.accept("tech-review")
        self.accept("design-challenge")
        files = {k: v.replace("R01", "R02") for k, v in self.plan().items()}
        self.accept("test-planning", files=files,
                    specialists=dict(SPECIALISTS, formal={"required": True, "reason": "账号隔离"}))
        self.accept("test-case-review")
        self.accept("implementation")
        self.assertEqual(self.action()["quality"]["tasks"]["acceptance"]["additional_skills"],
                         ["volvra-privacy-security-review"])
        self.accept("verification", decision_updates=[SUPPORTED], outcomes={"formal": "unverified"})
        self.accept("product-acceptance")
        self.accept("quality-review")
        report = "quality/volvra-release-gate.md"
        self.reject("release-gate", "未验证专项",
                    files={report: "准出建议：建议有条件放行 formal 未验证 绑定 {c7}\n{results}"})

    def test_no_release_on_unsupported_guard_even_if_all_cases_pass(self):
        self.design()
        self.accept("test-planning", files=self.plan())
        for stage in ("test-case-review", "implementation", "verification", "product-acceptance", "quality-review"):
            self.accept(stage)
        self.reject("release-gate", "TD-001", decision_updates=[SUPPORTED])

    def test_partial_progress_cannot_waive_p0(self):
        self.start_legacy()
        self.accept("tech-design", tech_grade="light")
        files = dict(HAPPY["test-planning"])
        path = "quality/test-cases.md"
        head, body = files[path].split("### TC-01")
        files[path] = (head + "### TC-01" + body.replace("P0", "P1").replace("、4.1.2", "") +
                       "\n### TC-02" + body.replace("4.1.1、", "").replace("到期清理", "未到期原图保护"))
        self.accept("test-planning", files=files)
        self.accept("test-case-review")
        self.accept("implementation")
        self.flow.record_evidence(RID, "TC-02", build=C1, environment="模拟设备", status="unverified",
                                  summary="未能回读原图")
        for stage in ("verification", "product-acceptance", "quality-review"):
            self.accept(stage)
        report = "quality/volvra-release-gate.md"
        self.reject("release-gate", "TC-02", files={report: "准出建议：建议有条件放行 绑定 {c7}\n{results}"})
        self.accept("release-gate", "fail", files={report: "准出建议：建议不放行 绑定 {c7}\n{results}"})
        self.accept("knowledge-capture", decision_updates=[REFUTED])

    def test_interrupted_readback_mismatch_survives_retry(self):
        self.design()
        self.accept("test-planning", files=self.plan())
        self.accept("test-case-review")
        self.accept("implementation")
        for i, name in enumerate(("readback.json", "readback-1.json"), 1):
            path = f"quality/evidence/r0/build-{C1}/TC-01/run-{i:03d}"
            self.write(f"{path}/{name}", '{"expected":[2],"actual":[]}')
            cases = self.flow.evidence_report(RID, recover=True)
            self.assertEqual(cases[0]["status"], "failed")
        result = self.flow.record_evidence(RID, "TC-01", build=C1, environment="隔离样本", status="passed",
                                           summary="重跑正常", **self.sample_evidence())
        self.assertEqual(result["case_status"], "unstable")
        self.assertFalse(self.advance("verification", collect=False, decision_updates=[SUPPORTED])[0])
