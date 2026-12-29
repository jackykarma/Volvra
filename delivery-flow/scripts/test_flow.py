"""
/*********************************************************************************
 ** Copyright (C), 2019-2029, limao
 ** All rights reserved.
 **
 ** File: - test_flow.py
 ** Description: flow.py 的门禁与状态流转测试，覆盖入口门禁、回执校验、结论一致性、构建绑定、条款覆盖、回环上限、暂停恢复和知识库接入。
 ** Version: 1.3
 ** Date: 2026/12/25
 ** Author: limao
 **
 ** ------------------------------- Revision History: ----------------------------
 ** <author> <date> <version> <desc>
 ** ------------------------------------------------------------------------------
 ** limao 2026/12/25 1.0 INIT
 ** limao 2026/12/25 1.1 新增知识库版本固定、画像警告、上下文包门禁和经验沉淀阶段的测试
 ** limao 2026/12/25 1.2 新增知识库、测试环境、工程基线入口检查及 preflight 的测试
 ** limao 2026/12/25 1.3 新增有界面需求的产品原型入口检查与 ux-design 交互原型产物的测试
 *********************************************************************************/
"""

import base64
import subprocess
import sys
import tempfile
import unittest
from functools import cache
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))

import flow  # noqa: E402
import test_page_samples  # noqa: E402
from test_technical_decisions import DECISION, UPDATE  # noqa: E402

RID = "REQ-20261225-trash-auto-cleanup-1024"
C1 = "3f2a9c1" + "0" * 33
C2 = "9b8e7d6" + "1" * 33

PRD = """# 垃圾箱自动清理 PRD

> 版本：v1.0 ｜ 状态：已确认 ｜ 日期：2026/12/25

## 1. 背景与目标

## 8. 待决事项与假设
| 编号 | 问题 | 可选方案 | 当前假设 | 建议负责人 | 决定时点 | 选错的代价 |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| Q1 | 保留天数 | 7 天 / 30 天 | 30 天 | 产品 | 评审前 | 误删 |

## 9. 验收要点
- 4.1.1 超过保留期的照片进入清理
- 4.1.2 未超期的照片保留

## 附录：原意核对
"""

REVIEW_OK = "# 评审\n\n- 结论：可交付\n"

GUARDS = {
    "scope": "new", "basis": "本次只显示静态帮助文本，沿用平台控件",
    "red_lines": {}, "excluded_reason": "不读写用户内容，不接入外部服务，不改变权限",
    "spike": {"required": False, "reason": "平台现有控件已有验证"},
    "product": {"mode": "none", "reason": "只做文案纠错，无新增转化假设"},
    "technical": {"mode": "none", "reason": "不引入新故障路径"},
    "resilience": {"mode": "none", "reason": "静态文案可随版本回退"},
}

ENGINEERING_PLAN = {
    "commands": {kind: [sys.executable, "-c", f"print('{kind}')"]
                 for kind in ("build", "static", "unit", "regression")},
    "exemptions": {"complexity": "临时项目未配置复杂度工具", "duplication": "仅有一个清理函数",
                   "architecture": "单文件项目没有跨模块依赖"},
    "standard": "项目约定按删除时间检查保留期，嵌套不超过四层",
    "baseline": {"nesting": 0}, "limits": {"nesting": 4}, "concurrency": False,
}

IMPLEMENTATION = {
    "engineering/simplification.md": """结论：无需简化
提交号：{commit}
改动：清理条件只判断删除时间，不再读取拍摄时间
验证：覆盖满 30 天和未满 30 天两组记录
""",
    "engineering/volvra-code-review.md": "结论：可合入\n提交号：{commit}",
}

HAPPY = {
    "ux-design": {
        "experience/interaction-prototype.html": "<html>交互稿</html>",
        "experience/interaction-spec.md": "交互规格",
        "experience/ux-copy.md": "文案表",
        "experience/a11y-adaptation-report.md": "无障碍报告",
    },
    "tech-design": {
        "engineering/volvra-tech-design.md": "技术方案",
        "engineering/code-design.md": """职责边界：由清理任务筛选到期记录，存储层执行删除
简化备选：直接比较删除时间，无需添加缓存
并发与时序：单线程按删除时间顺序处理
验证方法：回读保留期边界两侧的记录与原件
""",
    },
    "tech-review": {"engineering/tech-review.md": "评审结论：通过"},
    "design-challenge": {"quality/design-challenge.md": "方案结论：通过"},
    "test-planning": {
        "quality/volvra-test-strategy.md": "结论：可交出",
        "quality/test-cases.md": """## 二、错误实现对照
| 规则 | 可能的错误实现 | 区分用例 |
| --- | --- | --- |
| 到期清理 | 按拍摄时间删除 | TC-01 |
| 到期清理 | 提前一天清理 | TC-01 |

### TC-01 到期清理
- 追溯：4.1.1、4.1.2
- 取证：data
- 优先级：P0
- 前置条件与数据构造：写入两张一年前拍摄、分别删除了 30 天和 29 天的照片
- 步骤：清理后重启并查询文件和媒体索引
- 预期结果（应发生）：30 天的文件及记录消失
- 预期结果（不应发生）：29 天的文件与索引均保留
""",
    },
    "test-case-review": {
        "quality/test-cases-review.md": """- 用例版本：{plan}
- 独立风险：误删未到期的照片
- 条款与异常分支：TC-01 覆盖 4.1.1 和 4.1.2
- 错误实现：TC-01 可区分时间字段和提前清理
- 边界与时序：对照 29 天和 30 天
- 数据与断言：查询文件和媒体索引
- 副作用：TC-01 验证未到期记录
- 重复与缺口：无遗漏
- 评审结论：通过
""",
    },
    "implementation": IMPLEMENTATION,
    "fix": IMPLEMENTATION,
    "engineering-review": {"engineering/engineering-review.md": """评审结论：通过
提交号：{commit}
可读性：筛选条件直接使用删除时间
职责与依赖：清理任务只依赖存储接口
简化空间：没有重复判断或额外缓存
修改成本：可独立调整保留期阈值
并发与扩展：单线程处理，不共享可变状态
"""},
    "build-check": {"engineering/build-readiness.md": """结论：可提测
提交号：{commit}
合入检查：通过，已核对主干与清理任务的查询条件
工程自测：通过，本地核对满 30 天与未满 30 天的文件
"""},
    "verification": {
        "quality/volvra-code-review.md": "审查结论：通过",
        "quality/acceptance-test.md": "结论：可交出\n构建 {c7}\n{results}",
    },
    "ux-review": {
        "experience/volvra-design-fidelity-review.md": "验收结论：通过",
        "experience/usability-walkthrough-report.md": "发布结论：可发布",
    },
    "product-acceptance": {"acceptance.md": "验收绑定 {c7}"},
    "quality-review": {"quality/delivery-review.md": """- 验证轮次：{round}
- 完整性：通过，专项清单与报告逐项对应
- 覆盖性：通过，TC-01 对照到期与未到期
- 正确性：通过，按 4.1.2 核对保留条件
- 可信性：通过，抽查 TC-01 的原始执行记录或受阻原因
- 独立性：通过，审查与实现分开派发
- 一致性：通过，判定表和交付报告一致
- 可追溯性：通过，4.1.1 可追到 TC-01
- 风险披露：通过，逐项核对不测范围和延期单
- 交付结论：通过
"""},
    "release-gate": {"quality/volvra-release-gate.md": "准出建议：建议放行\n绑定 {c7}\n{results}"},
    "knowledge-capture": {"knowledge/candidates.md": "候选条目"},
}

LEGACY_HAPPY = {
    **HAPPY,
    "tech-design": {"engineering/volvra-tech-design.md": "技术方案"},
    "implementation": {
        "engineering/build-readiness.md": "提测构建 {c7}",
        "engineering/volvra-code-review.md": "自审",
    },
    "fix": {"engineering/build-readiness.md": "修复构建 {c7}"},
}

K1 = "7c1d2e3" + "2" * 33
SPECIALISTS = {"formal": {"required": False, "reason": "无跨进程共享状态"},
               "exploration": {"required": False, "reason": "本轮无探索预算"}}
NO_MOTION = [{"skill": "volvra-motion-design", "reason": "只修改静态文案"}]

ISSUE = {"id": "BUG-01", "severity": "P0", "open": True, "blocks_release": True, "source": "quality/defects.md"}
CHALLENGE = {"id": "DC-01", "severity": "P1", "open": True, "blocks_release": True}
DEFECT = """## BUG-01 提前清理照片
- 构建：{c7}
- 级别：P0
- 定级理由：丢失原件
- 关联用例：TC-01
- 版本与环境：Android 15
- 前置条件与数据构造：写入删除 29 天的旧照片
- 复现步骤：执行清理，重启后查询文件
- 实际结果：原件消失
- 期望结果：按 4.1.2 保留原件
- 证据：清理日志及前后快照
- 复现率与触发条件：旧照片 2/2
- 影响面：本地未备份的用户
- 来源：验收测试
"""
FIX = {"id": "BUG-01", "root_cause": "使用了拍摄时间", "change": "按删除时间清理",
       "regression": "test_keeping_recently_deleted", "before": "旧版断言失败", "after": "新版断言通过"}
RETEST = """## BUG-01 提前清理照片
- 对照构建：{old}
- 修复构建：{c7}
- 复验用例：TC-01
- 修复前对照：可复现，旧版重启后文件已消失
- 原始反例：通过，29 天的照片保留
- 变体：通过，切换时区后仍保留
- 相邻行为回归：通过，到期的文件已清理
- 各来源确认：通过，原机型核对
- 回归保护用例：test_keeping_recently_deleted
- 证据：重启后文件列表与媒体索引
- 结论：关单
""".replace("{old}", C1[:7])


def profile_text(status="active", base=C1, test="已验证", build="已验证"):
    """生成项目画像，test 和 build 分别是测试环境与构建检查行的类别。"""
    return f"""---
status: {status}
base_commit: {base}
profile_version: 1
confirmed_by: 负责人
confirmed_at: 2026-12-25
---

# 项目画像

## 二、构建与检查
| 用途 | 命令 | 在基线提交上的结果 | 类别 |
| :--- | :--- | :--- | :--- |
| 构建 | ./gradlew assembleDebug | 通过 | {build} |

## 八、测试工具与环境
| 工具或环境 | 用途 | 版本与安装方式 | 校验命令 | 前置条件（账号、网络、设备、密钥） | 在基线提交上的结果 | 类别 |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| Artemis | Android 真机测试 | 1.0 / uv | uv run artemis doctor | ADB 设备 | 通过 | {test} |
"""


@cache
def _project_template():
    """每个测试进程只建一次基线仓库。缓存只含路径和字节，临时仓库随即删除。"""
    with tempfile.TemporaryDirectory() as folder:
        root = Path(folder)

        def git(*args):
            return subprocess.run(["git", *args], cwd=root, capture_output=True, check=True,
                                  encoding="utf-8").stdout.strip()

        git("init", "--quiet", "--template=")
        commit = ("-c", "user.name=FlowTest", "-c", "user.email=test@example.invalid",
                  "-c", "commit.gpgsign=false", "commit", "--allow-empty", "--quiet",
                  "-m", "test: 建立临时流程测试基线\n\n修改点：\n- 初始化测试项目")
        git(*commit)
        profile = root / flow.KNOWLEDGE_DIR / "profile.md"
        profile.parent.mkdir(parents=True)
        profile.write_text(profile_text(base=git("rev-parse", "HEAD")), encoding="utf-8")
        git("add", flow.KNOWLEDGE_DIR)
        git(*commit)
        head = git("rev-parse", "HEAD")
        files = tuple((path.relative_to(root), None if path.is_dir() else path.read_bytes())
                      for path in sorted(root.rglob("*")))
        return head, files


class FakeGit:
    def document_blobs(self, req):
        return {}

    def __init__(self, commits, knowledge_commit=None):
        self.commits = set(commits)
        self.head = C1
        self.branches = []
        self.knowledge_commit = knowledge_commit

    def current_branch(self):
        return self.branches[-1] if self.branches else "main"

    def head_commit(self):
        return self.head

    def clean_head(self, branch=None, *, validate_branch=None):
        if validate_branch:
            validate_branch(self.current_branch())
        return self.head

    def commit_exists(self, sha):
        return sha in self.commits

    def last_commit(self, path):
        return self.knowledge_commit

    def ensure_branch(self, name):
        self.branches.append(name)


def isolate_host(test, folder):
    """每个临时项目独占模拟资源，避免并行测试读取用户登记表或占用实际任务名额。"""
    for patcher in (mock.patch("emulator_pool.REGISTRY", folder / "registry.json"),
                    mock.patch("capture_pool._memory_mib", return_value=(8192, None))):
        patcher.start()
        test.addCleanup(patcher.stop)


class FlowCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.git = FakeGit([C1, C2], knowledge_commit=C1)
        # 这些夹具从旧版入口创建快照，验证 7.0 对原有状态和阶段的兼容。
        config = flow.load_json(flow.DEFAULT_CONFIG)
        config.pop("entry_version", None)
        self.flow = flow.Flow(self.root, config, self.git)
        self.req = self.root / "workspace" / RID
        self.req.mkdir(parents=True)
        isolate_host(self, self.req)
        self.write("prd.md", PRD)
        self.write("volvra-prd-review.md", REVIEW_OK)
        self.write_profile(profile_text())

    def tearDown(self):
        self.tmp.cleanup()

    def run_command(self, *args):
        result = subprocess.run(args, cwd=self.root, capture_output=True, encoding="utf-8")
        self.assertEqual(result.returncode, 0, (args, result.stderr, result.stdout))
        return result.stdout.strip()

    def init_project(self):
        """每个用例独享 Git 对象、分支、暂存区和工作区。"""
        head, files = _project_template()
        for rel, data in files:
            path = self.root / rel
            if data is None:
                path.mkdir(exist_ok=True)
            else:
                path.write_bytes(data)
        self.flow.git = self.git = flow.GitOps(self.root)
        return head

    def commit_implementation(self):
        (self.root / "retention.py").write_text("def expired(days):\n    return days >= 30\n", encoding="utf-8")
        self.run_command("git", "add", "--", "retention.py")
        self.run_command("git", "-c", "user.name=FlowTest", "-c", "user.email=test@example.invalid",
                         "-c", "commit.gpgsign=false", "commit", "--quiet", "-m",
                         "test: 在临时项目实现保留期判断\n\n修改点：\n- 在 retention.py 判断是否已满三十天")
        return self.git.head_commit()

    def review_retention(self, head):
        self.flow.module_check(RID, {"commit": head, "module": "@unmapped", "executor": "observer",
                                     "author": "implementation-session", "test": "expiry_boundary",
                                     "isolation": "isolated", "counterexample": "保留第 29 天的照片",
                                     "observation": "仅第 30 天的照片被选中", "verdict": "pass"})

    def write_profile(self, text):
        path = self.root / flow.KNOWLEDGE_DIR / "profile.md"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")

    def write(self, rel, text):
        path = self.req / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")

    def start(self, ui=False, existing=False):
        errors = self.flow.start(RID, ui, existing, auto=True)
        self.assertEqual(errors, [])

    def start_legacy(self, ui=False, existing=False, *, auto=True):
        """模拟工程门禁升级前已准备好的需求，沿用原来的提测和修复回执。"""
        self.flow.prepare(RID, auto=auto)
        state = self.state()
        state.pop("receipt_version", None)
        state.pop("delivery_version", None)
        state.pop("motion_version", None)
        state.pop("fidelity_version", None)
        del state["engineering"]
        state["design_guards"]["version"] = 1
        self.flow.save_state(RID, state)
        self.assertEqual(self.flow.start(RID, ui, existing), [])

    def action(self):
        return self.flow.next_action(RID)

    def sample_evidence(self, failed=False):
        self.write("output.log", "执行到期清理")
        self.write("query.json", '{"expected":[2],"actual":' + ("[1,2]" if failed else "[2]") + "}")
        png = self.req / "image.png"
        png.write_bytes(base64.b64decode(
            "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="))
        screens = [png]
        if self.flow.state_path(RID).is_file():
            state = self.state()
            if state.get("path_checks_version") and state.get("flags", {}).get("page_ids"):
                screens = test_page_samples.qa_screens(self.req)
        return dict(log=self.req / "output.log", readback=self.req / "query.json", screenshot=screens)

    def write_stage_files(self, stage, action, files, commit):
        files = dict(files)
        extra = test_page_samples.stage_files(self.req, stage, action, files) if action.get("fidelity") else []
        if stage == "test-case-review":
            files = {p: text.replace("{plan}", action["plan_sha256"]) for p, text in files.items()}
            if "quality/red-line-scope.md" in action["artifacts"]:
                rules = flow.red_lines.current(self.state())["red_lines"]
                lines = [f"- 用例版本：{action['plan_sha256']}"]
                for key in flow.red_lines.RULES:
                    result = "适用，检查写入和中断恢复" if key in rules else "不适用，已核实无相关数据流"
                    lines.append(f"- {key}：{result}")
                files.setdefault("quality/red-line-scope.md", "\n".join(lines))
        if stage == "engineering-review" and action.get("review", {}).get("mode") == "verify":
            path = "engineering/engineering-review.md"
            if path in files and "复验范围" not in files[path]:
                files[path] += "\n复验范围：核对恢复和清理的提交差异与时序"
        if stage == "test-planning" and self.state()["flags"]["has_ui"] and "quality/test-cases.md" in files:
            files["quality/test-cases.md"] = files["quality/test-cases.md"].replace("取证：data\n", "取证：data,ui\n")
        if stage == "verification":
            for task in action.get("quality", {}).get("tasks", {}).values():
                if "red_line" in task:
                    data = flow.load_json(self.req / "quality/evidence/manifest.json")
                    refs = [f"- {c['id']}：{c['latest']}" for c in data["cases"] if c["id"] in task["scope"]]
                    files.setdefault(task["artifact"], "\n".join([
                        f"- 验证轮次：{action['quality']['round']}", f"- 红线：{task['red_line']}",
                        f"- 保护决策：{task['decision']}", "- 风险：丢失用户原件", "- 反例：写入中断后重启",
                        "- 实际观察：逐项回读原件和索引，见记录", *refs]))
            for path in action.get("evidence", {}).get("reports", []):
                files.setdefault(path, "专项测试 {c7}\n{results}")
            for path in ("quality/regression-plan.md", "quality/formal-verification.md",
                         "quality/exploratory-sessions.md"):
                if path in action["artifacts"]:
                    files.setdefault(path, "当前构建 {c7} 已核对保留期边界与重启行为")
        if stage == "quality-review":
            files = {p: text.replace("{round}", action["quality"]["round"]) for p, text in files.items()}
        for path, text in files.items():
            if "{results}" in text:
                table = (self.req / "quality/evidence/results.md").read_text(encoding="utf-8")
                text = text.replace("{results}", table)
            self.write(path, text.replace("{c7}", commit[:7]).replace("{commit}", commit))
        return list(files) + extra

    def single_slice(self, goal):
        return dict(slices=[dict(id="S1", goal=goal, owns=self.state()["entry_clauses"],
                                 depends_on=[], protects=[], shared=[], verify="从原入口核实" + goal,
                                 rollback="撤回本片提交并复测旧入口")], integrations=[])

    def register_sample(self, path, counterexample, fixes=()):
        from test_engineering_tdd import TEST
        state = self.state()
        refs = state["entry_clauses"]
        points = {ref: sorted(flow.slice_plan.required_points(state, ref)) for ref in refs}
        goal = state["engineering"]["slice_plan"]["slices"][0]["goal"]
        row = dict(test=fixes[0]["regression"] if fixes else TEST, slice="S1", clauses=refs, points=points,
                   behavior=goal, paths=[path], counterexample=counterexample)
        self.flow.register_slices(RID, dict(tdd=[row], fixes=list(fixes)))

    def submit_tasks(self, stage, receipt, outcomes=None):
        state = self.state()
        if state.get("receipt_version") == 2 and self.flow.stages[stage].get("conclusions"):
            choices = self.flow.stages[stage]["conclusions"]
            default = "fail" if len(choices) == 1 and receipt["verdict"] == "fail" else "pass"
            receipt.setdefault("conclusions", {r["file"]: default for r in choices})
        if (state.get("engineering", {}).get("tdd_version") and stage in ("implementation", "fix")
                and receipt["verdict"] == "pass" and "tdd" not in receipt):
            from test_engineering_tdd import seed_tdd
            seed_tdd(self.req, state, receipt)
            if state.get("entry_clauses"):
                base = state.get("build_commit") or state["delivery_base"]
                paths = self.git.changed_files(base, receipt["commit"])
                for item in receipt["tdd"]:
                    item.update(clauses=state["entry_clauses"], paths=paths,
                                counterexample="清理任务在第 29 天误删" if "retention.py" in paths
                                else "入口返回旧值或访问空列表的首项")
                    if flow.slice_plan.enabled(state):
                        item.update(state["engineering"]["slice_registration"]["tests"][item["test"]])
            self.flow.save_state(RID, state)
        if stage in ("tech-design", "tech-review", "design-challenge", "test-planning", "test-case-review",
                     "verification", "quality-review"):
            receipt.setdefault("executor", stage + "-session")
        if stage == "tech-design" and "engineering" in self.state():
            receipt.setdefault("engineering_plan", ENGINEERING_PLAN)
        if stage in ("implementation", "fix", "engineering-review") and "engineering" in self.state():
            if stage == "engineering-review":
                receipt.setdefault("executor", f"engineering-review-{receipt['attempt']}")
                receipt.setdefault("findings", [])
            else:
                receipt.setdefault("executor", stage + "-session")
                receipt.setdefault("measurements", {"nesting": 1})
        if stage == "test-planning":
            receipt.setdefault("specialists", SPECIALISTS)
        if stage != "verification":
            return
        archive = self.req / "quality/evidence/manifest.json"
        records = flow.load_json(archive).get("cases", []) if archive.is_file() else []
        cases = {c["id"]: c["status"] for c in records}
        for _ in range(5):
            quality = self.action().get("quality", {})
            tasks = quality.get("tasks", {})
            changed = False
            for key, task in tasks.items():
                scoped = key in ("ui", "api", "device", "acceptance") or "red_line" in task
                statuses = {cases.get(c) for c in task["scope"]} if scoped else set()
                result = "unverified" if "unverified" in statuses else "passed"
                if statuses & {"failed", "unstable"}:
                    result = "failed"
                outcome = (outcomes or {}).get(key, result)
                if key == "acceptance" and receipt["verdict"] == "fail":
                    outcome = "failed"
                if not task.get("binding") or task.get("result") == outcome:
                    continue
                ids = [i["id"] for i in receipt.get("blocking_issues", []) if isinstance(i, dict) and "id" in i]
                ids = ids or quality.get("open_ids", []) or quality.get("retest_ids", [])
                exceptions = [r["case"] for r in receipt.get("case_exceptions", [])
                              if scoped and r["case"] in task["scope"]]
                flow.write_json(self.req / task["receipt"], {
                    **task["binding"], "result": outcome, "isolation": "isolated",
                    **({"page_checks": receipt["page_checks"]} if key == "ui" and "page_checks" in receipt else {}),
                    "executor": key + "-session",
                    "summary": "核对到期清理的正反例及结果", "defects": ids if outcome == "failed" else [],
                    "exception_cases": exceptions if outcome == "failed" else []})
                changed = True
            if not changed:
                break

    def advance(self, stage, verdict="pass", files=None, commit=None, pack=True, collect=True, **extra):
        action = self.action()
        self.assertEqual(action["stage"], stage)
        cfg = self.flow.stages[stage]
        knowledge = action.get("knowledge")
        if knowledge and pack:
            import hashlib
            self.write(knowledge["context"], "阶段知识")
            flow.write_json(self.req / knowledge["manifest"], {
                "schema": 2, "knowledge_commit": knowledge["commit"], "stage": stage, "requirement_id": RID,
                "code_commit": knowledge["code_commit"],
                "domains": knowledge["domains"], "include_restricted": knowledge["include_restricted"],
                "sha256": hashlib.sha256((self.req / knowledge["context"]).read_bytes()).hexdigest(),
                "delivered": [], "omitted": [], "missing_required": []})
        if commit is None and cfg.get("commit_required"):
            commit = C1
        if commit:
            extra["commit"] = commit
        if cfg.get("isolation") and "isolation" not in extra:
            extra["isolation"] = "isolated"
        if files is None:
            templates = HAPPY if "engineering" in self.state() else LEGACY_HAPPY
            files = templates[stage]
        if collect and stage == "verification" and "evidence" in action:
            self.flow.record_evidence(RID, "TC-01", build=action["build_commit"], environment="临时测试环境",
                                      summary="核实保留记录", status="passed", **self.sample_evidence())
        artifacts = self.write_stage_files(stage, action, files, commit or C1)
        receipt = {
            "stage": stage,
            "revision": action.get("revision", 0),
            "attempt": action["attempt"],
            "owner": cfg["owner"],
            "verdict": verdict,
            "artifacts": artifacts,
            "skipped": NO_MOTION if stage == "ux-design" and "experience/motion-spec.md" not in artifacts else [],
            "human_decisions": [],
            "blocking_issues": [],
        }
        if stage == "tech-design":
            receipt["technical_decisions"] = [DECISION]
            if "design_guards" in action:
                scope = "existing" if action["design_guards"]["existing_code"] else "new"
                receipt["design_guards"] = dict(GUARDS, scope=scope)
        elif "decision_ids" in action:
            receipt["decision_updates"] = [dict(UPDATE, id=key) for key in action["decision_ids"]]
        if "design_attempt" in action.get("review", {}):
            receipt["design_attempt"] = action["review"]["design_attempt"]
        if "design_review" in action and verdict == "pass":
            receipt["design_review"] = test_page_samples.design_review(action["design_review"]["kind"])
        submit = extra.pop("submit", True)
        outcomes = extra.pop("outcomes", None)
        if action.get("fidelity", {}).get("receipt_field") and verdict == "pass" and "page_checks" not in extra:
            receipt["page_checks"] = test_page_samples.checks(self.req, stage, commit or action["build_commit"], action)
        receipt.update(extra)
        if submit:
            self.submit_tasks(stage, receipt, outcomes)
        path = self.req / action["receipt"]
        path.parent.mkdir(parents=True, exist_ok=True)
        flow.write_json(path, receipt)
        return self.flow.complete(RID, stage)

    def state(self):
        return self.flow.load_state(RID)

    def write_prototype(self):
        self.write("product-intent.json", flow.json.dumps(test_page_samples.INTENT))
        review = "prd-review.md" if (self.req / "prd-review.md").is_file() else "volvra-prd-review.md"
        self.write(review, REVIEW_OK + "- 原意核对：P01\n")
        self.write("prototype/index.html", "<html>原型</html>")
        self.write("prototype/prototype-brief.md", "原型说明")


class FlowTest(FlowCase):
    def test_complete_resend_binds_revision_attempt_and_original_bytes(self):
        self.start()
        initial = self.action()
        stage = initial["stage"]
        ticket = dict(revision=initial["revision"], attempt=initial["attempt"])
        ok, errors, state = self.advance(stage, tech_grade="light")
        self.assertTrue(ok, errors)
        self.assertEqual(self.flow.complete(RID, stage, **ticket), (ok, errors, state))
        for invalid in (dict(revision=0), dict(ticket, revision=1), dict(ticket, attempt=3)):
            with self.assertRaises(flow.FlowError):
                self.flow.complete(RID, stage, **invalid)
        self.write(initial["receipt"], "{}")
        with self.assertRaisesRegex(flow.FlowError, "已改变"):
            self.flow.complete(RID, stage, **ticket)
        self.assertEqual(self.state(), state)

    def test_same_bad_json_stops_but_missing_and_retransmit_have_no_side_effects(self):
        self.start()
        for attempt in range(1, 4):
            action = self.action()
            stage = action["stage"]
            before = self.state()
            for _ in range(3):
                self.assertFalse(self.flow.complete(RID, stage)[0])
            self.assertEqual(self.state(), before)
            self.write(action["receipt"], "{")
            result = self.flow.complete(RID, stage, revision=0, attempt=attempt)
            self.assertFalse(result[0])
            self.assertEqual(self.flow.complete(RID, stage, revision=0, attempt=attempt), result)
        state = self.state()
        self.assertEqual((state["status"], state["pause"]["source"]), ("paused", "format"))
        self.assertEqual(state["attempts"], {})
        self.assertEqual(state["runs"][stage], 3)
        self.flow.resume(RID, "")
        self.assertTrue(self.advance(stage, tech_grade="light")[0])

    def test_format_pause_cannot_reset_gate_or_business_budgets(self):
        self.start()
        stage = "tech-design"
        state = self.state()
        state["loops"][stage] = 1
        self.flow.save_state(RID, state)
        for _ in range(2):
            self.assertFalse(self.advance(stage, tech_grade="light", owner="wrong")[0])
        for _ in range(3):
            self.write(self.action()["receipt"], "{")
            self.assertFalse(self.flow.complete(RID, stage)[0])
        self.assertEqual(self.action()["pause"]["source"], "format")
        resumed = self.flow.resume(RID, "")
        self.assertEqual((resumed["attempts"][stage], resumed["loops"][stage]), (2, 1))
        self.assertFalse(self.advance(stage, tech_grade="light", owner="wrong")[0])
        self.assertEqual(self.action()["pause"]["source"], "gate")

    def test_start_rejects_bad_requirement_id(self):
        with self.assertRaises(flow.FlowError):
            self.flow.start("trash-auto-cleanup", False, False)

    def test_start_blocked_by_unconfirmed_prd_or_failed_review(self):
        self.write("prd.md", PRD.replace("状态：已确认", "状态：草稿"))
        errors = self.flow.start(RID, False, False)
        self.assertTrue(any("已确认" in e for e in errors))
        self.assertFalse(self.flow.state_path(RID).exists())

        self.write("prd.md", PRD)
        self.write("volvra-prd-review.md", "- 结论：不可交付\n")
        errors = self.flow.start(RID, False, False)
        self.assertTrue(any("不能进入流程" in e for e in errors))

    def test_entry_rejects_prd_self_review(self):
        for review in ("- 结论：可交付（未隔离作者上下文）", "- **隔离情况**：未隔离\n" + REVIEW_OK):
            with self.subTest(review=review):
                self.write("volvra-prd-review.md", review)
                errors, _ = self.flow.preflight(RID)
                self.assertTrue(any("独立上下文" in error for error in errors))
        self.write("volvra-prd-review.md", "- 隔离情况：已隔离\n" + REVIEW_OK)
        self.start()

    def test_subagent_owners_must_reference_team_skills(self):
        for invalid in ("volvra-dev-owner", ["unknown"]):
            with self.subTest(invalid=invalid), self.assertRaisesRegex(flow.FlowError, "subagent_owners"):
                flow.validate_config({**self.flow.config, "subagent_owners": invalid})

    def test_start_creates_branch_and_first_stage(self):
        self.write_prototype()
        self.start(ui=True)
        self.assertEqual(self.git.branches, [f"artifact/{RID}"])
        self.assertEqual(self.action()["stage"], "ux-design")

    def test_ui_start_blocked_without_prototype(self):
        errors = self.flow.start(RID, True, False)
        self.assertTrue(any("prototype/index.html" in e for e in errors))
        self.assertTrue(any("prototype/prototype-brief.md" in e for e in errors))
        self.assertFalse(self.flow.state_path(RID).exists())
        errors, _ = self.flow.preflight(RID, True)
        self.assertTrue(any("产品原型" in e for e in errors))

    def test_no_ui_start_does_not_require_prototype(self):
        self.start(ui=False)

    def test_ux_design_requires_interaction_prototype(self):
        self.write_prototype()
        self.start(ui=True)
        files = dict(HAPPY["ux-design"])
        del files["experience/interaction-prototype.html"]
        ok, errors, _ = self.advance("ux-design", files=files)
        self.assertFalse(ok)
        self.assertTrue(any("interaction-prototype.html" in e for e in errors))

    def test_no_ui_skips_ux_stages(self):
        self.start(ui=False)
        self.assertEqual(self.action()["stage"], "tech-design")

    def test_execution_and_isolation_by_stage(self):
        commit = self.init_project()
        self.write_prototype()
        self.assertEqual(self.flow.start(RID, True, False, visual_source="skip", auto=True), [])
        inline = {"ux-design", "product-acceptance", "knowledge-capture"}
        isolated = {"tech-review", "design-challenge", "test-case-review", "engineering-review",
                    "verification", "ux-review", "quality-review"}
        for stage in self.flow.order:
            with self.subTest(stage=stage):
                action = self.action()
                self.assertEqual(action["stage"], stage)
                self.assertEqual(action["execution"], "inline" if stage in inline else "subagent")
                self.assertEqual(action["isolation"], stage in isolated)
                skill = Path(action["owner_skill"])
                self.assertTrue(skill.is_absolute() and skill.is_file())
                self.assertEqual(skill.parents[3], flow.TEAMS_DIR)
                self.assertEqual(skill.parts[-3:], ("skills", action["owner"], "SKILL.md"))
                if stage == "ux-review":
                    self.assertEqual(action["skills"][0], "volvra-usability-walkthrough")
                if stage == "implementation":
                    commit = self.commit_implementation()
                if stage == "build-check":
                    for kind, command in ENGINEERING_PLAN["commands"].items():
                        self.flow.engineering_check(RID, kind, "local", command)
                extra = {"tech_grade": "standard"} if stage == "tech-design" else {}
                ok, errors, _ = self.advance(stage, commit=commit, **extra)
                self.assertTrue(ok, errors)
        self.assertEqual(self.action()["action"], "awaiting-decision")

    def test_owner_lookup_rejects_missing_or_ambiguous_skill(self):
        with mock.patch.object(flow, "TEAMS_DIR", self.root):
            with self.assertRaisesRegex(flow.FlowError, "0 个 volvra-dev-owner"):
                flow.owner_skill_path("volvra-dev-owner")
            for team in ("one", "two"):
                path = self.root / team / "skills/volvra-dev-owner/SKILL.md"
                path.parent.mkdir(parents=True)
                path.touch()
            with self.assertRaisesRegex(flow.FlowError, "2 个 volvra-dev-owner"):
                flow.owner_skill_path("volvra-dev-owner")

    def test_isolation_overrides_default_execution_on_retry(self):
        self.start()
        self.advance("tech-design", tech_grade="standard")
        self.assertTrue(self.advance("tech-review")[0])
        self.flow.config["subagent_owners"] = []
        ok, errors, _ = self.advance("design-challenge", isolation=None)
        self.assertFalse(ok)
        self.assertTrue(any("isolation" in error for error in errors))
        retry = self.action()
        self.assertEqual(retry["attempt"], 2)
        self.assertEqual(retry["execution"], "subagent")
        self.assertTrue(retry["isolation"])
        self.assertTrue(self.advance("design-challenge")[0])
        self.assertEqual(self.action()["execution"], "inline")
        self.assertTrue(self.action()["knowledge"]["include_restricted"])

    def test_legacy_happy_path_ends_awaiting_decision(self):
        self.start_legacy()
        self.assertNotIn("engineering/code-design.md", self.action()["artifacts"])
        self.assertTrue(self.advance("tech-design", tech_grade="standard")[0])
        self.assertEqual(self.action()["stage"], "tech-review")
        for stage in ("tech-review", "design-challenge", "test-planning", "test-case-review", "implementation", "verification", "product-acceptance", "quality-review"):
            if stage == "implementation":
                self.assertEqual(set(self.action()["artifacts"]), set(LEGACY_HAPPY[stage]))
                self.assertIn("volvra-build-self-check", self.action()["skills"])
            ok, errors, _ = self.advance(stage)
            self.assertTrue(ok, (stage, errors))
        ok, errors, state = self.advance("release-gate")
        self.assertTrue(ok, errors)
        self.assertEqual(state["status"], "running")
        self.assertEqual(state["stage"], "knowledge-capture")
        ok, errors, state = self.advance("knowledge-capture")
        self.assertTrue(ok, errors)
        self.assertEqual(state["status"], "awaiting-decision")
        self.assertEqual(state["build_commit"], C1)

    def run_to_release_gate(self):
        self.advance("tech-design", tech_grade="light")
        for stage in ("test-planning", "test-case-review", "implementation", "verification", "product-acceptance", "quality-review"):
            ok, errors, _ = self.advance(stage)
            self.assertTrue(ok, (stage, errors))

    def test_release_rejection_still_captures_knowledge(self):
        self.start_legacy()
        self.run_to_release_gate()
        files = {"quality/volvra-release-gate.md": "准出建议：建议不放行 绑定 {c7}\n{results}"}
        ok, errors, state = self.advance("release-gate", verdict="fail", files=files)
        self.assertTrue(ok, errors)
        self.assertEqual(state["stage"], "knowledge-capture")
        ok, errors, state = self.advance("knowledge-capture")
        self.assertTrue(ok, errors)
        self.assertEqual(state["status"], "awaiting-decision")

    def test_missing_profile_blocks_start(self):
        (self.root / flow.KNOWLEDGE_DIR / "profile.md").unlink()
        errors = self.flow.start(RID, False, False)
        self.assertTrue(any("缺少项目画像" in e and "kb.py" in e for e in errors))
        self.assertFalse(self.flow.state_path(RID).exists())
        self.assertEqual(self.git.branches, [])

    def test_candidate_profile_blocks_start(self):
        self.write_profile(profile_text(status="candidate", base="none"))
        errors = self.flow.start(RID, False, True)
        self.assertTrue(any("尚未经负责人确认" in e for e in errors))
        self.assertTrue(any("base_commit" in e for e in errors))

    def test_uncommitted_knowledge_blocks_start(self):
        self.git.knowledge_commit = None
        errors = self.flow.start(RID, False, False)
        self.assertTrue(any("尚未提交" in e for e in errors))

    def test_unverified_test_env_blocks_start(self):
        self.write_profile(profile_text(test="未知"))
        errors = self.flow.start(RID, False, False)
        self.assertTrue(any("测试环境" in e and "Artemis" in e for e in errors))
        self.assertFalse(self.flow.state_path(RID).exists())

    def test_not_applicable_test_env_passes(self):
        self.write_profile(profile_text(test="不适用"))
        self.start()

    def test_unverified_build_only_warns(self):
        self.write_profile(profile_text(build="推断"))
        errors = self.flow.start(RID, False, False)
        self.assertEqual(errors, [])
        self.assertTrue(any("工程" in w for w in self.state()["warnings"]))

    def test_preflight_is_read_only_and_reports_all_blocks(self):
        (self.root / flow.KNOWLEDGE_DIR / "profile.md").unlink()
        errors, warnings = self.flow.preflight(RID)
        self.assertTrue(any("缺少项目画像" in e for e in errors))
        self.assertFalse(self.flow.state_path(RID).exists())
        self.assertEqual(self.git.branches, [])

    def test_preflight_passes_when_ready(self):
        self.assertEqual(self.flow.preflight(RID), ([], []))
        self.assertEqual(self.flow.preflight(None), ([], []))

    def test_knowledge_commit_pins_context_pack(self):
        self.git.knowledge_commit = K1
        self.start()
        self.assertEqual(self.state()["knowledge_commit"], K1)
        action = self.action()
        knowledge = action["knowledge"]
        self.assertEqual(knowledge["domains"], ["architecture", "code", "domain", "experience"])
        self.assertFalse(knowledge["include_restricted"])
        self.assertIn("context/tech-design.md", action["inputs"])
        self.assertIn(K1, knowledge["command"])
        kb = Path(knowledge["command"][1])
        self.assertEqual(kb, flow.TEAMS_DIR / "knowledge-data/scripts/kb.py")
        self.assertTrue(kb.is_file())
        self.assertIn("--domains", knowledge["command"])

        ok, errors, _ = self.advance("tech-design", tech_grade="light", pack=False)
        self.assertFalse(ok)
        self.assertTrue(any("缺少上下文包清单" in e for e in errors))

        flow.write_json(self.req / "context/tech-design.json", {"knowledge_commit": C2})
        ok, errors, _ = self.advance("tech-design", tech_grade="light", pack=False)
        self.assertFalse(ok)
        self.assertTrue(any("不一致" in e for e in errors))

        ok, errors, _ = self.advance("tech-design", tech_grade="light")
        self.assertTrue(ok, errors)
        qa = self.action()["knowledge"]
        self.assertTrue(qa["include_restricted"])
        self.assertIn("--include-restricted", qa["command"])

    def test_light_grade_skips_design_challenge(self):
        self.start()
        self.advance("tech-design", tech_grade="light")
        self.assertEqual(self.action()["stage"], "test-planning")

    def test_missing_receipt_does_not_consume_an_attempt(self):
        self.start()
        ok, errors, state = self.flow.complete(RID, "tech-design")
        self.assertFalse(ok)
        self.assertTrue(any("缺少回执" in e for e in errors))
        self.assertNotIn("tech-design", state["attempts"])
        self.assertEqual(self.action()["attempt"], 1)

    def test_repeated_gate_failure_pauses_flow(self):
        self.start()
        for _ in range(3):
            self.assertFalse(self.advance("tech-design", tech_grade="light", owner="wrong")[0])
        self.assertEqual(self.state()["status"], "paused")

    def test_conclusion_must_match_verdict(self):
        self.start()
        self.advance("tech-design", tech_grade="standard")
        self.assertTrue(self.advance("tech-review")[0])
        ok, errors, _ = self.advance(
            "design-challenge",
            verdict="pass",
            files={"quality/design-challenge.md": "方案结论：需修改后重新挑战"},
            conclusions={"quality/design-challenge.md": "fail"},
        )
        self.assertFalse(ok)
        self.assertTrue(any("推出 fail" in e for e in errors))

    def test_failed_challenge_routes_back_to_tech_design(self):
        self.start()
        self.advance("tech-design", tech_grade="standard")
        self.assertTrue(self.advance("tech-review")[0])
        ok, _, _ = self.advance(
            "design-challenge",
            verdict="fail",
            files={"quality/design-challenge.md": "方案结论：需修改后重新挑战\nDC-01 内存超限"},
            blocking_issues=[CHALLENGE],
            conclusions={"quality/design-challenge.md": "fail"},
        )
        self.assertTrue(ok)
        self.assertEqual(self.action()["stage"], "tech-design")

    def test_template_placeholder_conclusion_is_rejected(self):
        self.start()
        self.advance("tech-design", tech_grade="standard")
        self.assertTrue(self.advance("tech-review")[0])
        ok, errors, _ = self.advance(
            "design-challenge",
            files={"quality/design-challenge.md": "方案结论：通过 / 有条件通过 / 需修改后重新挑战"},
        )
        self.assertFalse(ok)
        self.assertTrue(any("模板选项" in e for e in errors))

    def test_verification_requires_every_clause_result(self):
        self.start_legacy()
        self.advance("tech-design", tech_grade="light")
        self.advance("test-planning")
        self.assertTrue(self.advance("test-case-review")[0])
        self.advance("implementation")
        files = dict(HAPPY["verification"])
        files["quality/acceptance-test.md"] = "结论：可交出\n- 4.1.1 通过 回读 {c7}\n"
        ok, errors, _ = self.advance("verification", files=files)
        self.assertFalse(ok)
        self.assertTrue(any("4.1.2" in e for e in errors))

    def test_open_p0_forces_non_pass_verdict(self):
        self.start_legacy()
        self.advance("tech-design", tech_grade="light")
        self.advance("test-planning")
        self.assertTrue(self.advance("test-case-review")[0])
        self.advance("implementation")
        blocking = [{"id": "D-003", "severity": "P0", "source": "quality/defects.md", "open": True}]
        ok, errors, _ = self.advance("verification", blocking_issues=blocking)
        self.assertFalse(ok)
        self.assertTrue(any("不能为 pass" in e for e in errors))

    def test_commit_must_exist_in_repository(self):
        self.start()
        self.advance("tech-design", tech_grade="light")
        self.advance("test-planning")
        self.assertTrue(self.advance("test-case-review")[0])
        ok, errors, _ = self.advance("implementation", commit="deadbeef" + "0" * 32)
        self.assertFalse(ok)
        self.assertTrue(any("不存在" in e for e in errors))

    def test_legacy_fix_must_produce_new_commit_then_returns_to_verification(self):
        self.start_legacy()
        self.advance("tech-design", tech_grade="light")
        self.advance("test-planning")
        self.assertTrue(self.advance("test-case-review")[0])
        self.advance("implementation")
        failing = {
            "quality/defects.md": DEFECT,
            "quality/volvra-code-review.md": "审查结论：通过",
            "quality/acceptance-test.md": "结论：不可交出\n构建 {c7}\n{results}",
        }
        self.flow.record_evidence(RID, "TC-01", build=C1, environment="临时项目", summary="超期仍保留",
                                  status="failed", **self.sample_evidence(failed=True))
        ok, _, _ = self.advance("verification", verdict="fail", files=failing, collect=False, blocking_issues=[ISSUE])
        self.assertTrue(ok)
        self.assertEqual(self.action()["stage"], "fix")
        self.assertEqual(self.action()["artifacts"], ["engineering/build-readiness.md"])
        self.assertEqual(self.action()["execution"], "subagent")
        self.assertFalse(self.action()["isolation"])

        ok, errors, _ = self.advance("fix", commit=C1)
        self.assertFalse(ok)
        self.assertTrue(any("新提交" in e for e in errors))

        ok, errors, state = self.advance("fix", commit=C2, fixes=[FIX])
        self.assertTrue(ok, errors)
        self.assertEqual(state["build_commit"], C2)
        self.assertEqual(self.action()["stage"], "verification")

    def test_verification_must_test_the_current_build(self):
        self.start_legacy()
        self.advance("tech-design", tech_grade="light")
        self.advance("test-planning")
        self.assertTrue(self.advance("test-case-review")[0])
        self.advance("implementation", commit=C1)
        ok, errors, _ = self.advance("verification", commit=C2)
        self.assertFalse(ok)
        self.assertTrue(any("不一致" in e for e in errors))

    def test_degraded_isolation_needs_visible_note(self):
        self.start_legacy()
        self.advance("tech-design", tech_grade="light")
        self.advance("test-planning")
        self.assertTrue(self.advance("test-case-review")[0])
        self.advance("implementation")
        ok, errors, _ = self.advance("verification", isolation="degraded")
        self.assertFalse(ok)
        self.assertTrue(any(flow.DEGRADED_NOTE in e for e in errors))

        files = dict(HAPPY["verification"])
        files["quality/volvra-code-review.md"] = f"{flow.DEGRADED_NOTE}\n审查结论：通过"
        ok, errors, _ = self.advance("verification", files=files, isolation="degraded")
        self.assertTrue(ok, errors)

    def test_human_decision_pauses_after_advancing(self):
        self.start()
        self.advance("tech-design", tech_grade="light")
        self.advance("test-planning")
        self.assertTrue(self.advance("test-case-review")[0])
        decisions = [{"summary": "新增第三方依赖 X", "brief": "brief.md"}]
        ok, _, state = self.advance("implementation", human_decisions=decisions)
        self.assertTrue(ok)
        self.assertEqual(state["status"], "paused")
        self.assertEqual(state["stage"], "engineering-review")

        decision_file = self.root / "decision.txt"
        decision_file.write_text("同意依赖 X", encoding="utf-8")
        resumed = self.flow.resume(RID, decision_file.read_text(encoding="utf-8"))
        self.assertEqual(resumed["status"], "running")
        self.assertTrue((self.flow.flow_dir(RID) / "decisions.md").is_file())

    def test_needs_human_pauses_without_advancing(self):
        self.start()
        self.advance("tech-design", tech_grade="light")
        ok, _, state = self.advance("test-planning", verdict="needs-human", files={})
        self.assertTrue(ok)
        self.assertEqual(state["status"], "paused")
        self.assertEqual(state["stage"], "test-planning")
        with self.assertRaises(flow.FlowError):
            self.flow.resume(RID, "")
        self.flow.resume(RID, "已解决请求")
        self.assertEqual(self.action()["stage"], "test-planning")

    def test_engineering_can_pause_before_grade_or_commit(self):
        self.start()
        for stage in ("tech-design", "implementation"):
            with self.subTest(stage=stage):
                ok, errors, state = self.advance(stage, verdict="needs-human", files={}, commit="")
                self.assertTrue(ok, errors)
                self.assertEqual(self.action()["action"], "paused")
                self.assertIsNone(state["build_commit"])
                self.flow.resume(RID, "已确认")
                self.assertEqual(self.action()["stage"], stage)
                self.assertEqual(self.action()["execution"], "subagent")
                if stage == "tech-design":
                    self.advance(stage, tech_grade="light")
                    self.advance("test-planning")
                    self.assertTrue(self.advance("test-case-review")[0])

    def test_full_grade_pauses_for_human(self):
        self.start()
        decisions = [{"summary": "选择新存储格式"}]
        ok, _, state = self.advance("tech-design", tech_grade="full", human_decisions=decisions)
        self.assertTrue(ok)
        self.assertEqual(state["status"], "paused")
        self.assertEqual(state["stage"], "tech-review")

    def test_full_grade_with_no_pending_authorization_goes_to_challenge(self):
        self.start()
        ok, errors, _ = self.advance("tech-design", tech_grade="full")
        self.assertTrue(ok, errors)
        self.assertEqual(self.action()["stage"], "tech-review")

    def test_loop_limit_pauses_flow(self):
        self.start()
        failing = {"quality/design-challenge.md": "方案结论：需修改后重新挑战\nDC-01 内存超限"}
        self.advance("tech-design", tech_grade="standard")
        self.assertTrue(self.advance("tech-review")[0])
        for _ in range(2):
            self.assertTrue(self.advance("design-challenge", "fail", files=failing, blocking_issues=[CHALLENGE])[0])
            self.assertTrue(self.advance("tech-design", tech_grade="standard", repairs={"DC-01": "缩小窗口"})[0])
            self.assertEqual(self.action()["review"]["mode"], "verify")
        ok, _, state = self.advance("design-challenge", "fail", files=failing, blocking_issues=[CHALLENGE])
        self.assertTrue(ok)
        self.assertEqual(state["status"], "paused")
        self.assertIn("回环超过", state["pause"]["reason"])
        self.flow.resume(RID, "允许按原编号继续处理")
        self.assertEqual(self.action()["review"]["issues"], {"design-challenge": ["DC-01"]})
        self.assertEqual(self.state()["loops"]["tech-design"], 0)

    def test_metrics_on_clean_run(self):
        self.start()
        self.advance("tech-design", tech_grade="light")
        self.advance("test-planning")
        metrics = self.flow.metrics(RID)
        self.assertEqual(metrics["gate_failures"], 0)
        self.assertEqual(metrics["loop_backs"], 0)
        self.assertEqual(metrics["pauses"], 0)
        self.assertEqual(metrics["first_pass_rate"], 100.0)
        self.assertEqual(metrics["runs"], {"tech-design": 1, "test-planning": 1})
        self.assertEqual(metrics["human_wait_seconds"], 0)

    def test_metrics_count_gate_failures_and_first_pass_rate(self):
        self.start()
        self.assertFalse(self.advance("tech-design", tech_grade="light", owner="wrong")[0])
        self.advance("tech-design", tech_grade="light")
        self.advance("test-planning")
        metrics = self.flow.metrics(RID)
        self.assertEqual(metrics["gate_failures"], 1)
        self.assertEqual(metrics["first_pass_rate"], 50.0)
        self.assertEqual(metrics["runs"]["tech-design"], 2)

    def test_metrics_human_wait_only_counts_resumed_pauses(self):
        times = iter(f"2026-12-25T10:00:{i:02d}+08:00" for i in range(60))
        with mock.patch.object(flow, "now_text", side_effect=lambda: next(times)):
            self.start()
            self.advance("tech-design", tech_grade="light")
            self.flow.pause(RID, "等待人工确认")
            self.flow.resume(RID, "")
            metrics = self.flow.metrics(RID)
        self.assertEqual(metrics["pauses"], 1)
        self.assertGreater(metrics["human_wait_seconds"], 0)
        self.assertGreaterEqual(metrics["total_seconds"], metrics["human_wait_seconds"])

    def test_metrics_counts_human_decisions(self):
        self.start()
        decisions = [{"summary": "新增第三方依赖 X", "brief": "brief.md"}]
        self.advance("tech-design", tech_grade="light", human_decisions=decisions)
        self.assertEqual(self.flow.metrics(RID)["human_decisions"], 1)

    def test_product_acceptance_must_bind_current_build(self):
        self.start_legacy()
        self.advance("tech-design", tech_grade="light")
        self.advance("test-planning")
        self.assertTrue(self.advance("test-case-review")[0])
        self.advance("implementation", commit=C1)
        self.advance("verification", commit=C1)
        ok, errors, _ = self.advance("product-acceptance", files={"acceptance.md": "没有构建号"})
        self.assertFalse(ok)
        self.assertTrue(any("没有绑定构建" in e for e in errors))

    def test_ui_default_visual_source_requires_h5_and_spec(self):
        self.write_prototype()
        self.assertEqual(self.flow.start(RID, True, False, auto=True), [])
        action = self.flow.next_action(RID)
        self.assertEqual(action["stage"], "ux-design")
        self.assertEqual(action["visual_source"], "h5")
        self.assertIn("experience/visual-design.html", action["artifacts"])
        self.assertIn("experience/visual-spec.md", action["artifacts"])
        for rel in (
            "experience/interaction-prototype.html",
            "experience/interaction-spec.md",
            "experience/ux-copy.md",
            "experience/a11y-adaptation-report.md",
        ):
            self.write(rel, "内容")
        self.write(
            "flow/receipts/ux-design-1.json",
            flow.json.dumps({
                "stage": "ux-design",
                "attempt": 1,
                "owner": "volvra-ux-owner",
                "verdict": "pass",
                "artifacts": ["experience/interaction-prototype.html"],
                "skipped": [],
                "human_decisions": [],
                "blocking_issues": [],
            }),
        )
        ok, errors, _ = self.flow.complete(RID, "ux-design")
        self.assertFalse(ok)
        self.assertTrue(any("visual-design.html" in e for e in errors))
        self.assertTrue(any("visual-spec.md" in e for e in errors))

    def test_ui_external_visual_source_only_requires_spec(self):
        self.write_prototype()
        self.write("sources/design/source.md", "外部稿件链接及版本")
        self.assertEqual(self.flow.start(RID, True, False, visual_source="external", auto=True), [])
        action = self.flow.next_action(RID)
        self.assertEqual(action["visual_source"], "external")
        self.assertNotIn("experience/visual-design.html", action["artifacts"])
        self.assertIn("experience/visual-spec.md", action["artifacts"])

    def test_ui_skip_visual_source_requires_no_visual_artifacts(self):
        self.write_prototype()
        self.assertEqual(self.flow.start(RID, True, False, visual_source="skip", auto=True), [])
        action = self.flow.next_action(RID)
        self.assertEqual(action["visual_source"], "skip")
        self.assertNotIn("experience/visual-design.html", action["artifacts"])
        self.assertNotIn("experience/visual-spec.md", action["artifacts"])

    def test_no_ui_rejects_visual_source(self):
        with self.assertRaises(flow.FlowError):
            self.flow.start(RID, False, False, visual_source="h5")


if __name__ == "__main__":
    unittest.main()
