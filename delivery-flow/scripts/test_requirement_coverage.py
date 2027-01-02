"""从独立提问到 PRD、基线与修订。测试夹具与真实 CLI 共用同一套派发。"""
from copy import deepcopy
import json
import re
import subprocess
import sys

import change_scope
import entry_spec
import requirement_coverage as coverage
import routing
from test_flow import FlowCase, PRD, REVIEW_OK, RID, flow
from test_routed_flow import facts


CLARIFIED = """# 到期清理
> 状态：可进入 PRD
## 1. 澄清清单
| 编号 | 维度 | 澄清项 | 状态 | 结论 | 依据 |
| --- | --- | --- | --- | --- | --- |
| C-01 | 规则 | 到期处理 | 已明确 | 超过保留期的照片进入清理 | sources/request.md |
| C-02 | 范围 | 到期之前 | 已明确 | 未超期的照片保留 | Q-01 |
## 2. 问答记录
| 编号 | 问题 | 选项 | 回答 | 回答人 | 时间 |
| Q-01 | 未超期如何处理 | 保留或清理 | 保留 | 需求方 | 12:00 |
"""


def write_coverage(req, route, revision=0, *, brief=False):
    def task():
        return entry_spec.coverage(req, {"routing": route, "entry_revision": revision})[0]

    def write(name, text):
        (req / name).write_text(text, encoding="utf-8")

    def save(name, data):
        flow.write_json(req / name, data)

    (req / "flow/review").mkdir(parents=True, exist_ok=True)
    start = task()
    intents = {f"I-{n:02}": {"source": p, "text": "核实从删除时间起算保留期"}
               for n, p in enumerate(start["inputs"], 1)}
    challenge = dict(revision=revision, isolation="isolated", reviewer="challenge",
                     source_sha256=start["source_sha256"], intents=intents,
                     questions={"D-01": dict(intent="I-01", scenario="保留期前一天执行",
                                             question="未满保留期的照片是否保留？", risk="提前清除照片")})
    save(coverage.CHALLENGE, challenge)
    write(coverage.product_records.CLARIFICATION, CLARIFIED)
    checks = {k: {"excluded": "本例只判断本地记录日期，不改变其他行为"} for k in coverage.CHECKS}
    for k in ("目标", "范围", "前提", "规则", "异常", "空数据", "数据安全与完整性"):
        checks[k] = ["C-01", "C-02"]
    criteria = {}
    for i, expected in enumerate(("超过保留期的照片进入清理", "未超期的照片保留"), 1):
        criteria[f"4.1.{i}"] = dict(items=[f"C-0{i}"], given="有到期与未到期记录", when="触发清理",
                                   then=expected, forbidden="提前删除", boundary="到期前一天保留",
                                   exception="空列表不修改", method="核对原件与媒体索引",
                                   environment="隔离图库", blocking=True)
    matrix = dict(revision=revision, author="author", intents={k: ["C-01"] for k in intents},
                  questions={"D-01": ["C-02"]}, checks=checks, assumptions={}, criteria=criteria)
    save(coverage.MATRIX, matrix)
    review = task()
    assert review["step"] == "review", review
    save(coverage.REVIEW, dict(revision=revision, isolation="isolated", reviewer="reviewer",
                               coverage_sha256=review["coverage_sha256"], checked=review["checks_required"],
                               counterexample="拍摄时间很早、删除不足一天时必须保留", issues=[], verdict="pass"))
    if brief:
        prd = """# 清理范围
- 状态：待确认
- 目标：只清理到期照片
- 范围：隔离图库
- 规则：按删除时间判断
- 异常：空列表不修改
- 不变项：未到期保留
- 风险：提前清理
## 验收要点
""" + PRD.split("## 9. 验收要点\n")[1]
    else:
        prd = (req / "prd.md").read_text(encoding="utf-8")
    for row in criteria.values():
        prd = prd.replace(row["then"] + "\n", row["then"] + " 〔澄清 " + row["items"][0] + "〕\n")
    write("prd.md", prd)
    write(coverage.INTENT, "按删除时间判断到期，未到期的照片保留")
    digest = task()["prd_sha256"]
    path = "volvra-prd-review.md" if (req / "volvra-prd-review.md").exists() else "prd-review.md"
    old = (req / path).read_text(encoding="utf-8") if (req / path).exists() else REVIEW_OK
    if revision:
        old += f"\n## 评审记录 {revision + 1}\n- 结论：可交付\n"
    write(path, old + f"- 需求修订：{revision}\n- 评审者：prd-{revision}\n- 隔离情况：已隔离\n- 覆盖核对：{digest}\n")
    return matrix


class CoverageTest(FlowCase):
    def setUp(self):
        super().setUp()
        self.flow = flow.Flow(self.root, flow.load_json(flow.DEFAULT_CONFIG), self.git)
        self.write("sources/request.md", "清理到期照片，不清理未到期照片")
        self.data = facts(existing=False)

    def prepare_covered(self):
        self.flow.prepare(RID, auto=True, routing_data=self.data)
        return write_coverage(self.req, self.state()["routing"])

    def test_guide_example_reaches_start_with_measurable_target(self):
        guide = (flow.SCRIPT_DIR.parents[1] / coverage.GUIDE).read_text(encoding="utf-8")
        challenge, matrix, report = map(json.loads, re.findall(r"```json\n(.*?)\n```", guide, re.S))
        clarification, acceptance = re.findall(r"```markdown\n(.*?)\n```", guide, re.S)
        self.write("sources/request.md", "离线计数，1 至 1000 条，空或超限整批拒绝，三次各不超过 500 毫秒")
        self.data.update(changes=["performance"], goal="离线计数", expected="返回条数或错误码")
        self.data["basis"][0]["finding"] = "数量边界和计时要求"
        self.flow.prepare(RID, auto=True, routing_data=self.data)
        challenge["source_sha256"] = self.action()["coverage"]["source_sha256"]
        flow.write_json(self.req / coverage.CHALLENGE, challenge)
        self.write("requirement-clarification.md", clarification)
        flow.write_json(self.req / coverage.MATRIX, matrix)
        report["coverage_sha256"] = self.action()["coverage"]["coverage_sha256"]
        flow.write_json(self.req / coverage.REVIEW, report)
        self.write("prd.md", "# 离线计数\n状态：AI 已确认\n" + acceptance)
        self.write(coverage.INTENT, "离线计数，空或超限拒绝整批，三次计时均不得超限")
        digest = self.action()["coverage"]["prd_sha256"]
        self.write("volvra-prd-review.md", REVIEW_OK + "- 需求修订：0\n- 评审者：独立评审乙\n"
                   f"- 隔离情况：已隔离作者上下文\n- 覆盖核对：{digest}\n")
        self.assertEqual(self.flow.start(RID, False, False), [])
        rule = self.state()["entry_criteria"]["4.1.3"]
        self.assertTrue(rule["blocking"])
        self.assertEqual(rule["performance"]["target"], 500)

    def test_prd_rejection_routes_back_to_author_until_edited(self):
        self.prepare_covered()
        name = "volvra-prd-review.md"
        review = (self.req / name).read_text(encoding="utf-8")
        self.write(name, review.replace("已隔离", "已隔离 / 未隔离"))
        self.assertTrue(self.flow.preflight(RID)[0])
        self.write(name, review.replace("可交付", "不可交付"))
        task = self.action()["coverage"]
        self.assertEqual((task["skill"], task["isolation"]), ("volvra-prd-writing", False))
        self.assertIn(name, task["inputs"])
        self.assertIn("评审打回", str(self.flow.start(RID, False, False)))
        self.write("prd.md", (self.req / "prd.md").read_text(encoding="utf-8") + "补充范围说明")
        self.assertEqual(self.action()["coverage"]["skill"], "volvra-prd-review")

    def test_challenge_to_ready_and_revise(self):
        self.flow.prepare(RID, auto=True, routing_data=self.data)
        action = self.action()
        first = action["coverage"]
        self.assertEqual((first["step"], first["inputs"]), ("challenge", ["sources/request.md"]))
        self.assertTrue(first["isolation"])
        self.assertTrue(set(coverage.FILES) <= set(action["artifacts"]))
        self.assertIn(coverage.CHALLENGE, str(self.flow.start(RID, False, False)))
        self.assertEqual(self.git.branches, [])
        matrix = write_coverage(self.req, self.state()["routing"])
        self.assertEqual(self.action()["coverage"]["step"], "ready")
        self.assertEqual(self.flow.preflight(RID)[0], [])
        self.assertEqual(self.flow.start(RID, False, False), [])
        self.assertEqual(set(self.state()["entry_criteria"]), set(matrix["criteria"]))
        self.assertIn(coverage.MATRIX, self.action()["inputs"])
        self.assertTrue(set(coverage.FILES) <= self.state()["baselines"]["requirements"]["hashes"].keys())
        self.write(coverage.REVIEW, "{}")
        self.assertEqual(self.action()["action"], "revision-required")
        self.flow.revise(RID, "requirements", "澄清边界")
        self.assertNotIn("entry_criteria", self.state())
        self.assertEqual(self.action()["coverage"]["step"], "challenge")
        write_coverage(self.req, self.state()["routing"], 1)
        self.assertEqual(self.flow.start(RID, False, False), [])

    def test_direct_brief_no_prepare_and_sources(self):
        (self.root / "settings.py").write_text("keep = 30", encoding="utf-8")
        data = dict(facts(), changes=["rule"])
        route = routing.build(self.root, data, req=self.req, git=self.git)
        self.assertIn("challenge", str(self.flow.preflight(RID, routing_data=data)[0]))
        write_coverage(self.req, route, brief=True)
        self.assertEqual(self.flow.preflight(RID, routing_data=data)[0], [])
        self.assertFalse(self.flow.state_path(RID).exists())
        self.write("sources/extra.md", "补充保留期规则")
        self.assertIn("source_sha256", str(self.flow.start(RID, False, True, routing_data=data)))
        (self.req / "sources/extra.md").unlink()
        self.assertEqual(self.flow.start(RID, False, True, routing_data=data), [])
        self.assertEqual(self.action()["pause"]["kind"], "requirements")

    def test_old_routed_task_keeps_old_contract(self):
        self.flow.prepare(RID, routing_data=self.data)
        state = self.state()
        route = state["routing"]
        route.pop("coverage_version")
        route["required"] = ["prd.md", "prd-review.md"]
        state["history"][0]["route_sha256"] = change_scope.digest(route)
        self.flow.save_state(RID, state)
        self.assertNotIn("coverage", self.action())
        self.flow.revise(RID, "requirements", "旧版修订", routing_data=self.data, expected_revision=0)
        self.assertNotIn("coverage", self.action())
        self.write("volvra-prd-review.md", REVIEW_OK + "需求修订：1\n")
        self.assertEqual(self.flow.start(RID, False, False), [])

    def test_public_read_only_preflight_provides_the_same_challenge(self):
        path = self.req / "facts.json"
        flow.write_json(path, self.data)
        result = subprocess.run([sys.executable, flow.SCRIPT_DIR / "flow.py", "preflight", RID, "--routing", path],
                                cwd=self.root, capture_output=True)
        self.assertEqual(result.returncode, 1, result.stderr)
        first = json.loads(result.stdout)["coverage"]
        self.assertFalse(self.flow.state_path(RID).exists())
        self.flow.prepare(RID, routing_data=self.data)
        self.assertEqual(first, self.action()["coverage"])

    def test_product_review_handoff_and_working_materials_are_bound(self):
        self.data["pages"], self.data["ui_scope"] = ["P01"], "design"
        self.write_prototype()
        self.prepare_covered()
        intent = self.req / coverage.INTENT
        original = intent.read_bytes()
        intent.unlink()
        stage = self.action()["coverage"]
        self.assertEqual((stage["skill"], stage["isolation"]), ("volvra-prd-review", True))
        self.assertEqual(stage["inputs"], ["sources/request.md"])
        self.assertNotIn("review_inputs", stage)
        intent.write_bytes(original)
        self.assertEqual(self.action()["coverage"]["step"], "ready")
        for rel in (coverage.INTENT, "product-intent.json", "prototype/index.html", "prototype/prototype-brief.md"):
            path = self.req / rel
            original = path.read_bytes()
            path.write_bytes(original + b" ")
            task = self.action()["coverage"]
            self.assertIn("覆盖核对", task["reason"])
            self.assertIn(rel, task["review_inputs"])
            path.write_bytes(original)

    def test_new_contract_does_not_parse_version_numbers_or_deleted_items(self):
        doc = "## 9. 验收要点\n- 4.1.1 兼容 1.2.3 版 〔澄清 C-01〕\n- 4.1.2（已删除）\n"
        self.assertEqual(entry_spec._clauses(doc, "full", covered=True), ["4.1.1"])
        self.assertEqual(entry_spec._clauses(doc, "full"), ["4.1.1", "1.2.3"])

    def test_rejected_review_returns_to_owner_and_broken_evidence_cannot_be_used(self):
        matrix = self.prepare_covered()
        path = self.req / coverage.REVIEW
        report = flow.load_json(path)
        flow.write_json(path, dict(report, verdict="fail", issues=["检查时区"]))
        task = self.action()["coverage"]
        self.assertEqual((task["step"], task["isolation"]), ("clarify", False))
        self.assertEqual(task["skill"], "volvra-requirement-analysis")
        self.assertIn(coverage.REVIEW, task["inputs"])
        flow.write_json(path, report)
        flow.write_json(self.req / coverage.MATRIX, dict(matrix, questions={"D-01": ["C-01"]}))
        self.assertIn("缺少原意", str(self.flow.preflight(RID)[0]))
        flow.write_json(self.req / coverage.MATRIX, matrix)
        self.assertEqual(self.flow.start(RID, False, False), [])
        state = self.state()
        del state["entry_criteria"]
        self.flow.save_state(RID, state)
        with self.assertRaisesRegex(flow.FlowError, "必验条款"):
            self.action()

    def test_rejects_missing_coverage_and_dangling_links(self):
        matrix = self.prepare_covered()
        for key in coverage.CHECKS:
            with self.subTest(key=key):
                bad = deepcopy(matrix)
                del bad["checks"][key]
                flow.write_json(self.req / coverage.MATRIX, bad)
                self.assertIn(key, str(self.flow.preflight(RID)[0]))
        for key, values in (("questions", {}), ("intents", {"I-01": ["C-00"]}),
                            ("author", "challenge"), ("revision", False),
                            ("criteria", {"4.1.1": matrix["criteria"]["4.1.1"]})):
            with self.subTest(key=key):
                flow.write_json(self.req / coverage.MATRIX, {**matrix, key: values})
                self.assertEqual(self.action()["coverage"]["step"], "clarify")
                self.assertEqual(self.action()["coverage"]["skill"], "volvra-requirement-analysis")
        for key in (*coverage.SCENARIO, "blocking"):
            bad = deepcopy(matrix)
            del bad["criteria"]["4.1.2"][key]
            flow.write_json(self.req / coverage.MATRIX, bad)
            self.assertIn(key, str(self.flow.start(RID, False, False)))

    def test_unresolved_and_unreviewed_answers(self):
        self.prepare_covered()
        for old, new, reason in [("已明确", "待问", "待问"), ("已明确", "AI 假设", "AI 假设"),
                                 ("已明确", "挂起", "挂起"), ("保留 | 需求方", "再议 | 需求方", "过期")]:
            self.write("requirement-clarification.md", CLARIFIED.replace(old, new))
            self.assertIn(reason, str(self.flow.preflight(RID)[0]))

    def test_independent_review_and_stale_digest(self):
        matrix = self.prepare_covered()
        source = self.req / coverage.CHALLENGE
        challenge = flow.load_json(source)
        incomplete = deepcopy(challenge)
        del incomplete["questions"]["D-01"]["question"]
        flow.write_json(source, incomplete)
        self.assertEqual(self.action()["coverage"]["step"], "challenge")
        flow.write_json(source, challenge)
        path = self.req / coverage.REVIEW
        report = flow.load_json(path)
        self.assertIn("C-01", report["checked"])
        for change in (dict(reviewer="author"), dict(reviewer="challenge"), dict(isolation="degraded"),
                       dict(checked=[k for k in report["checked"] if k != "C-01"]),
                       dict(issues=["遗漏例子"]), dict(checked=["D-01"]), dict(revision=1),
                       dict(verdict="fail"), dict(coverage_sha256="上一版")):
            flow.write_json(path, {**report, **change})
            self.assertTrue(self.flow.preflight(RID)[0])
        flow.write_json(path, report)
        matrix["criteria"]["4.1.1"]["blocking"] = False
        flow.write_json(self.req / coverage.MATRIX, matrix)
        self.assertIn("过期", str(self.flow.preflight(RID)[0]))

    def test_prd_cannot_drop_or_rewrite_reviewed_criteria(self):
        self.prepare_covered()
        original = (self.req / "prd.md").read_text(encoding="utf-8")
        for bad, reason in [(original.replace("未超期的照片保留", "删除全部照片"), "预期结果"),
                            (original.replace("C-01", "C-02"), "澄清引用"),
                            (original.replace("## 8.", "- **4.1.3** 限时清理\n## 8."), "4.1.3"),
                            (original.replace("- 4.1.2", "- 4.1.2（已删除）"), "4.1.2"),
                            (original + "新增一段说明", "覆盖核对")]:
            self.write("prd.md", bad)
            self.assertIn(reason, str(self.flow.preflight(RID)[0]))

    def test_performance_and_red_line_requirements(self):
        matrix = self.prepare_covered()
        route = dict(self.state()["routing"], performance={})
        challenge = flow.load_json(self.req / coverage.CHALLENGE)
        def verify():
            coverage._matrix(matrix, challenge, CLARIFIED, route)
        with self.assertRaisesRegex(ValueError, "性能"):
            verify()
        matrix["checks"]["性能"] = ["C-01"]
        with self.assertRaisesRegex(ValueError, "量化"):
            verify()
        row = matrix["criteria"]["4.1.1"]
        row["performance"] = dict(metric="清理耗时", unit="ms", op="<=", target=100, samples=2, environment="host")
        verify()
        route["red_lines"] = ["R02"]
        with self.assertRaisesRegex(ValueError, "隐私保护"):
            verify()
        route["red_lines"] = []
        del route["performance"]
        with self.assertRaisesRegex(ValueError, "分流"):
            verify()
