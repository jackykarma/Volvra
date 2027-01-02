"""
/*********************************************************************************
 ** Copyright (C), 2019-2029, limao
 ** All rights reserved.
 **
 ** File: - flow.py
 ** Description: 需求自动工作流的状态与门禁脚本。决定下一阶段，校验回执和产物，记录流程状态，固定知识库版本并检查上下文包。
 ** Version: 1.4
 ** Date: 2026/12/25
 ** Author: limao
 **
 ** ------------------------------- Revision History: ----------------------------
 ** <author> <date> <version> <desc>
 ** ------------------------------------------------------------------------------
 ** limao 2026/12/25 1.0 INIT
 ** limao 2026/12/25 1.1 接入项目知识库：固定知识库版本、存量项目画像警告、上下文包门禁、经验沉淀阶段
 ** limao 2026/12/25 1.2 入口检查项目知识库、测试环境与工程基线（阻断项与提示项），新增只读命令 preflight
 ** limao 2026/12/25 1.3 有界面的需求在入口检查产品 H5 原型，preflight 支持 --ui
 ** Codex 2026/12/26 1.4 双模式、分阶段确认、版本保护、设计分流和技术决策档案
 *********************************************************************************/
"""

import argparse
import hashlib
import json
import re
import shutil
import subprocess
import sys
from copy import deepcopy
from datetime import datetime
from functools import wraps
from pathlib import Path

import routing
import artifact_store
import artifact_archive
import entry_spec
from entry_spec import product_sources
import bug_reproduction
import entry_protocol
from product_records import prd_clause_ids, section_text, table_column
from evidence_files import temporary_directory
import receipt_protocol
from receipt_protocol import evaluate_conclusion
import defect_tracking
import document_history
import engineering_evidence
import flow_budget
import flow_reporting
import flow_intake
import flow_policy
import flow_reconcile
import flow_recovery
import flow_support
import engineering_quality
import engineering_stability
import engineering_trace
import engineering_reuse
import engineering_slices
import slice_plan
import knowledge_flow
import case_catalog
import change_scope
import live_quality
import motion_checks
import page_fidelity
import ux_design
import performance_gate
import product_records
import requirement_name
import requirement_coverage
import requirement_plan
import qa_evidence
import capture_pool
import android_ui
import quality_gates
import quality_tasks
import quality_feedback
import retest_conditions
import retest_ledger
import technical_decisions
import tdd_records
import red_lines
import red_line_review
import review_cycle
from flow_git import FlowError, GitOps

SCRIPT_DIR = Path(__file__).resolve().parent
DEFAULT_CONFIG = SCRIPT_DIR.parent / "stages.json"
TEAMS_DIR = SCRIPT_DIR.parents[1] / "teams"
DECISIONS_NAME = "decisions.md"
VERDICTS = ("pass", "fail", "needs-human")
ISOLATION_VALUES = ("isolated", "degraded")
TECH_GRADES = ("light", "standard", "full")
VISUAL_SOURCES = ("h5", "external", "skip")
DESIGN_INPUTS = ("none", "both", "interaction", "visual", "partial")
PROJECTS = ("existing", "new")
DEGRADED_NOTE = "未完全隔离上下文，可信度受限"
SEVERITIES = ("P0", "P1", "建议")
COMMIT_PATTERN = re.compile(r"[0-9a-f]{7,40}")
RESULT_PATTERN = re.compile(r"通过|未验证")
EMPTY_CELLS = ("", "-", "—")
KNOWLEDGE_DIR = ".volvra/knowledge"
KB_SCRIPT = TEAMS_DIR / "knowledge-data" / "scripts" / "kb.py"
PROJECT_INIT = "volvra-project-init"
RESTRICTED_OWNER = "volvra-qa-owner"
TEST_ENV_OK = ("已验证", "不适用")
BUILD_OK = ("已验证",)
PROFILE_BUILD_SECTION = "二"
PROFILE_TEST_SECTION = "八"


def owner_skill_path(owner):
    """直接定位团队定义，插件安装后不依赖项目级符号链接。"""
    matches = [path for path in TEAMS_DIR.glob(f"*/skills/{owner}/SKILL.md") if path.is_file()]
    if len(matches) != 1:
        raise FlowError(f"在 teams/*/skills/ 下找到 {len(matches)} 个 {owner} 技能，应有且仅有一个")
    return matches[0]


def now_text():
    return datetime.now().astimezone().isoformat(timespec="seconds")


def read_text(path):
    return path.read_text(encoding="utf-8")


def load_json(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def write_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    tmp.replace(path)


def design_plan(project, supplied, style, visual_source, auto):
    """正式稿决定补缺范围。风格参考不等同于已有视觉稿。"""
    if project not in PROJECTS or supplied not in DESIGN_INPUTS:
        raise FlowError("项目类型或设计输入无效")
    if style is not None and not style.strip():
        raise FlowError("风格偏好不能为空")
    if visual_source not in (None, *VISUAL_SOURCES):
        raise FlowError(f"visual_source 必须是 {' / '.join(VISUAL_SOURCES)} 之一")
    if visual_source == "skip":
        if supplied != "none" or style:
            raise FlowError("有设计稿或风格偏好时不能跳过视觉设计")
        strategy = "skip"
    elif supplied != "none":
        strategy = "provided"
    elif project == "existing":
        strategy = "existing"
    elif style or not auto:
        strategy = "preference"
    else:
        strategy = "autonomous"
    covered = supplied in ("visual", "both")
    if visual_source == "external" and not covered:
        raise FlowError("缺少完整视觉稿，不能使用 external")
    source = visual_source or ("external" if covered else "h5")
    return {"project": project, "input": supplied, "strategy": strategy, "style": style}, source


def material_paths(req, directory):
    return sorted(p.relative_to(req).as_posix() for p in (req / directory).rglob("*") if p.is_file())


def design_material_error(req, supplied):
    materials = material_paths(req, "sources/design")
    if supplied != "none" and (not materials or any(not (req / p).stat().st_size for p in materials)):
        return "请在 sources/design/ 保存非空正式稿或带版本的来源说明。撤稿时移走正式稿，并在 UX 修订时指定 --design-input none"
    if materials and supplied == "none":
        return "sources/design/ 有正式稿，请指定 --design-input。风格参考请放在 sources/reference/"
    return None


def revise_design(req, state, design_input, visual_source, style):
    flags = state["flags"]
    current = flags["design"]
    supplied = design_input if design_input is not None else current["input"]
    if error := design_material_error(req, supplied):
        raise FlowError(error)
    # 正式稿覆盖范围变化时按新范围重新选择视觉来源，否则保留之前的显式选择。
    if visual_source is None and supplied == current["input"] and not (style and flags["visual_source"] == "skip"):
        visual_source = flags["visual_source"]
    if style is None and visual_source != "skip":
        style = current["style"]
    design, source = design_plan(current["project"], supplied, style, visual_source, state["mode"] == "auto")
    flags.update(design=design, visual_source=source)


def fingerprint(path):
    return qa_evidence.digest(path) if path.is_file() else None


def validate_config(config):
    stages = config["stages"]
    delegates = config.get("subagent_owners", [])
    owners = {cfg["owner"] for cfg in stages.values()}
    if not isinstance(delegates, list) or any(not isinstance(name, str) or name not in owners for name in delegates):
        raise FlowError("stages.json 的 subagent_owners 必须是阶段中使用的 Owner 技能名列表")
    if "entry_version" in config:
        order = config.get("bug_order", [])
        expected = ["bug-reproduce", *("fix" if s == "implementation" else s
                                       for s in config["order"] if s != "ux-design")]
        if (config["entry_version"] != entry_protocol.VERSION or order != expected
                or set(order + ["bug-assessment"]) - stages.keys()):
            raise FlowError("请核对入口协议版本及独立缺陷阶段顺序")
    for name in config["order"]:
        if name not in stages:
            raise FlowError(f"stages.json 的 order 引用了未定义的阶段：{name}")
    for name, cfg in stages.items():
        rules = cfg.get("conclusions", [])
        for rule in rules:
            codes = rule.get("codes", {})
            if (not {"pass", "fail"} <= codes.keys() <= {"pass", "conditional", "fail"}
                    or not rule.get("labels") or len(set(codes.values())) != len(codes)
                    or rule.get("file") not in cfg.get("artifacts", [])):
                raise FlowError(f"阶段 {name} 的结论枚举或报告路径不合法")
        if len(receipt_protocol.options(cfg)) != len(rules):
            raise FlowError(f"阶段 {name} 的结论报告重复")
        for key in ("on_fail", "next"):
            target = cfg.get(key)
            if target is not None and target not in stages:
                raise FlowError(f"阶段 {name} 的 {key} 指向未定义的阶段：{target}")
        if name not in config["order"] and "next" not in cfg:
            raise FlowError(f"阶段 {name} 不在 order 中，必须声明 next")


def serialized(method):
    """测试命令可能长时间运行。同一需求的写操作互斥，进程退出后系统释放锁。"""
    @wraps(method)
    def locked(self, rid, *args, **kwargs):
        self.check_id(rid)
        if method.__name__ in ("prepare", "start") or (
                method.__name__ == "pause" and kwargs.get("approver") is not None):
            self.flow_dir(rid).mkdir(parents=True, exist_ok=True)
        elif not self.state_path(rid).is_file():
            raise FlowError(f"需求 {rid} 尚未启动，先运行 start")
        with (self.flow_dir(rid) / ".writer.lock").open("a+b") as handle:
            try:
                if sys.platform == "win32":
                    import msvcrt
                    handle.seek(0)
                    msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError as exc:
                raise FlowError(f"需求 {rid} 正在采集证据或更新状态，请稍后重试") from exc
            return method(self, rid, *args, **kwargs)
    return locked


class Flow:
    def __init__(self, root, config, git, *, app_names=()):
        validate_config(config)
        self.root = Path(root)
        self.config = config
        self.stages = config["stages"]
        self.order = config["order"]
        self.id_pattern = re.compile(config["id_pattern"])
        self.app_names = app_names
        self.git = git

    def req_dir(self, rid):
        return self.root / "workspace" / rid

    def flow_dir(self, rid):
        return self.req_dir(rid) / "flow"

    def state_path(self, rid):
        return self.flow_dir(rid) / "state.json"

    def check_id(self, rid):
        if not self.id_pattern.fullmatch(rid):
            raise FlowError(f"需求标识 {rid} 不符合 REQ-<yyyyMMdd>-<需求英文名>-<需求ID> 格式")
        if not self.state_path(rid).is_file():
            requirement_name.check(self.root, rid, self.app_names)

    def load_state(self, rid):
        self.check_id(rid)
        if not self.state_path(rid).is_file():
            raise FlowError(f"需求 {rid} 尚未启动，先运行 start")
        state = load_json(self.state_path(rid))
        if not isinstance(state, dict) or state.get("requirement_id") != rid:
            raise FlowError("状态中的需求标识与目录不一致，请在原需求目录继续")
        entry_protocol.check(state)
        return state

    def save_state(self, rid, state):
        if "dispatch_budget" in state:
            flow_budget.record(state, now_text())
        write_json(self.state_path(rid), state)
        if state.get("retest_ledger"):
            retest_ledger.export(self.req_dir(rid), state, locked=True)
        if "technical_decisions" in state or state.get("engineering", {}).get("slice_plan"):
            technical_decisions.export(self.req_dir(rid), state, engineering_slices.render(state))

    @staticmethod
    def append_history(state, entry):
        entry["at"] = now_text()
        state["history"].append(entry)

    def applicable(self, cfg, flags):
        if cfg is self.stages.get("ux-design") and "needs_ux_design" in flags:
            return flags["needs_ux_design"]
        cond = cfg.get("when")
        if not cond:
            return True
        value = flags.get(cond["flag"])
        if "equals" in cond:
            return value == cond["equals"]
        return value in cond["in"]

    def stage_order(self, flags):
        return self.config["bug_order"] if flags.get("bug") else self.order

    def next_stage(self, flags, after):
        order = self.stage_order(flags)
        start = order.index(after) + 1 if after in order else 0
        for name in order[start:]:
            if self.applicable(self.stages[name], flags):
                return name
        return None

    def stage_config(self, name, flags):
        cfg = self.stages[name]
        if "legacy" in cfg and not flags.get("engineering"):
            return {**cfg, **cfg["legacy"]}
        return cfg

    @staticmethod
    def required_artifacts(cfg, flags):
        paths = list(cfg.get("artifacts", []))
        for flag, extra in cfg.get("artifacts_when", {}).items():
            if isinstance(extra, dict):
                paths.extend(extra.get(flags.get(flag), []))
            elif flags.get(flag):
                paths.extend(extra)
        if page_fidelity.CONTRACT in paths:
            paths.extend(flags.get("page_refs", []))
        return paths

    def receipt_rel(self, stage, attempt):
        return f"flow/receipts/{stage}-{attempt}.json"

    def check_entry(self, rid, has_ui=False, auto=False, state=None, *, flags=None, validated=None, details=None):
        entry = self.config["entry"]
        state = state or {}
        revision = state.get("entry_revision", 0)
        legacy = bool(state) and "documents" not in state
        req = self.req_dir(rid)
        errors = []
        if route := state.get("routing"):
            if has_ui != (route["ui_scope"] != "none"):
                return ["界面参数与已登记的 ui_scope 不符"]
            try:
                if state["status"] == "preparing":
                    routing.recheck(self.root, route, req=req, git=self.git)
                errors = entry_spec.check(req, self.git, state, entry, auto, flags if flags is not None else {},
                                          validated=validated, details=details)
            except (OSError, ValueError, document_history.HistoryError) as exc:
                return [f"入口材料核对失败：{exc}"]
            if errors or route["entry_profile"] != "full":
                return errors
            has_ui = route["ui_scope"] == "design"
        if has_ui:
            for rel in entry.get("ui_artifacts", []):
                if not (req / rel).is_file() or not read_text(req / rel).strip():
                    errors.append(f"有界面的需求缺少产品原型 {rel}。处理：由 volvra-product-owner 执行 volvra-h5-prototype（收敛阶段）")
        prd_path = req / "prd.md"
        if not prd_path.is_file():
            return errors + ["缺少 prd.md"]
        prd = read_text(prd_path)
        if not state or red_lines.active(state):
            try:
                red_lines.prd_rules(prd)
            except ValueError as exc:
                errors.append(str(exc))
        allowed = ("已确认", "AI 已确认" if auto else "待确认")
        status = re.search(r"状态\**[ \t]*[：:]\**[ \t]*([^｜|*\r\n]+)", "\n".join(prd.splitlines()[:15]))
        if not status or status.group(1).strip() not in allowed:
            errors.append(f"PRD 头部状态应为{'或'.join(allowed)}")
        ids = (entry_spec.clauses(req, state) if requirement_coverage.enabled(state.get("routing", {}))
               else prd_clause_ids(section_text(prd, "9")))
        if not ids:
            errors.append("PRD 第 9 节“验收要点”没有引用任何条款编号")
        for item, assumption in table_column(section_text(prd, "8"), "当前假设"):
            if assumption in EMPTY_CELLS:
                errors.append(f"待决事项 {item} 没有当前假设")
        review_rule = entry["prd_review"]
        files = product_records.paths(req, entry, legacy)
        name = review_rule["file"]
        path = req / (name if name in files else product_records.ALIASES[name])
        review = path.read_text(encoding="utf-8-sig") if path.is_file() else ""
        if not legacy:
            errors.extend(product_records.check(req, self.git, state, files, prd, review))
        current = product_records.latest_review(review)
        if has_ui and (not state or state.get("fidelity_version")):
            try:
                pages = page_fidelity.entry(req, self.git, state, current, product_sources(req),
                                            ids,
                                            table_column(section_text(prd, "8"), "当前假设"), files)
                if flags is not None:
                    flags["page_ids"] = pages
            except (ValueError, OSError, document_history.HistoryError) as exc:
                errors.append(f"原始需求核对失败：{exc}，见 {page_fidelity.GUIDE}")
        numbers = re.findall(r"(?m)^[ \t*-]*需求修订\**[ \t]*[：:]\**[ \t]*(.*?)[ \t]*$", current)
        if len(re.findall(review_rule["pattern"], current, re.M)) > 1:
            errors.append("本轮评审有多条结论，请用“## 评审记录 N”分隔各轮")
        cls, value, error = evaluate_conclusion(path, review_rule, current)
        if error:
            errors.append(error)
        elif cls != "pass":
            errors.append(f"PRD 评审结论为“{value}”，不能进入流程")
        elif "未隔离作者上下文" in value or re.search(
            r"(?m)^[ \t*-]*隔离情况\**[ \t]*[：:]\**[ \t]*未隔离", current
        ):
            errors.append("PRD 评审标明未隔离作者上下文，请在独立上下文中重新评审")
        elif (revision or numbers) and numbers != [str(revision)]:
            errors.append(f"请对本轮需求独立复核，在评审中注明“需求修订：{revision}”")
        return errors

    def project_checks(self):
        """检查目标项目的知识库、测试环境和工程基线。返回 (阻断项, 提示项)，每条都附带处理办法。"""
        blocks = []
        warnings = []
        profile_path = self.root / KNOWLEDGE_DIR / "profile.md"
        if not profile_path.is_file():
            blocks.append(
                f"知识库：缺少项目画像 {KNOWLEDGE_DIR}/profile.md。请用 {PROJECT_INIT} 初始化或接入项目。"
                "单独运行 kb.py init 只会建立知识库模板"
            )
            return blocks, warnings
        try:
            text = read_text(profile_path)
        except (OSError, UnicodeError) as exc:
            return [f"知识库：无法读取项目画像，请检查 profile.md 的权限和 UTF-8 编码。{exc}"], warnings
        profile = knowledge_flow.run(KB_SCRIPT, self.root, "check-profile", "--fields-only", input_text=text)
        if profile.get("errors"):
            blocks.extend(f"知识库：{error}。请用 {PROJECT_INIT} 继续接入" for error in profile["errors"])
        elif profile.get("ok") is not True:
            blocks.append("知识库：项目画像校验未完成。处理：请检查插件安装，并在项目根目录运行 kb.py check-profile")
        elif not profile.get("base_commit") or not self.git.commit_exists(profile["base_commit"]):
            blocks.append("知识库：项目画像的 base_commit 在仓库中找不到。处理：以骨架提交或接入基线重新登记 base_commit")
        pinned = self.git.last_commit(KNOWLEDGE_DIR)
        if pinned and isinstance(self.git, GitOps):
            result = subprocess.run(["git", "show", f"{pinned}:{KNOWLEDGE_DIR}/profile.md"], cwd=self.root,
                                    capture_output=True, encoding="utf-8-sig", errors="replace")
            if result.returncode or result.stdout != text.lstrip("\ufeff"):
                blocks.append("知识库：项目画像与固定提交不一致，请先提交已确认的画像")
        if not pinned:
            blocks.append(f"知识库：{KNOWLEDGE_DIR}/ 尚未提交，无法固定知识库版本。处理：确认画像后提交该目录")

        test_rows = table_column(section_text(text, PROFILE_TEST_SECTION), "类别")
        if not test_rows:
            blocks.append(
                "测试环境：画像第八节“测试工具与环境”未登记。处理：登记项目约定的测试工具和校验命令，"
                "在基线提交上实测后填入；没有测试工具的，类别填“不适用”并写明理由"
            )
        else:
            unverified = [name for name, category in test_rows if category not in TEST_ENV_OK]
            if unverified:
                blocks.append(
                    f"测试环境：以下工具或环境未实测通过：{'、'.join(unverified)}。请在基线提交上运行对应平台的校验命令，"
                    "把实测结果写入画像第八节。通过后标为“已验证”。移动端优先用测试真机，允许回退时可用已有隔离模拟器。"
                    "仅在仍缺必要资源或确需修改宿主配置时请负责人处理"
                )

        build_rows = table_column(section_text(text, PROFILE_BUILD_SECTION), "类别")
        if not build_rows:
            warnings.append("工程：画像第二节“构建与检查”未登记。处理：在基线提交上运行构建、测试和静态检查，并填入结果")
        else:
            unknown = [name for name, category in build_rows if category not in BUILD_OK]
            if unknown:
                warnings.append(f"工程：以下检查未在基线上验证：{'、'.join(unknown)}。提测结论会受影响")
        return blocks, warnings

    def project_setup(self, rid=None, has_ui=None, auto=False, *, routing_data=None):
        """接入路径取决于目标项目是否已有代码，和设计稿的来源无关。"""
        blocks, _ = self.project_checks()
        if not blocks:
            return {}
        # 单独初始化和产品准备都只登记配置。需求入口材料齐备后才安排工程基线。
        baseline = rid is not None and not self.entry_errors(rid, has_ui, auto, routing_data=routing_data)
        return self._setup_result(blocks, baseline)

    def _setup_result(self, blocks, baseline):
        new = ["volvra-project-bootstrap"]
        if baseline:
            new.extend(["volvra-project-scaffold", "volvra-project-bootstrap"])
        return {"project_setup": {
            "skill": PROJECT_INIT,
            "skill_path": str(SCRIPT_DIR.parent / "skills" / PROJECT_INIT / "SKILL.md"),
            "blocks": blocks, "guide": engineering_quality.GUIDE,
            "new_phase": "baseline" if baseline else "configuration", "new": new,
            "existing": ["volvra-project-onboarding"],
            "init": ["python", str(KB_SCRIPT), "--root", str(self.root), "init"],
        }}

    def entry_errors(self, rid, has_ui, auto, *, routing_data=None, details=None):
        self.check_id(rid)
        state = self.load_state(rid) if self.state_path(rid).exists() else {}
        if state:
            if (state.get("pause") or {}).get("kind") == "authorization":
                return ["入口缺少授权，按 next 核对授权人和操作范围"]
            if (state.get("pause") or {}).get("kind") == "entry-answer":
                return ["入口正在等待答复，请核对 next 并按原问题恢复"]
            if state.get("needs_routing"):
                return ["先用 prepare --routing 补齐入口依据"]
            if routing_data is not None and state.get("routing", {}).get("facts") != routing_data:
                return ["预检依据与当前任务不符，请先复核分流记录"]
            auto = state.get("mode") == "auto"
        elif routing_data is not None:
            state = self.initial_state(rid, auto)
            route = entry_protocol.build(self.root, self.req_dir(rid), self.git, routing_data)
            entry_protocol.bind(state, route)
        if has_ui is None:
            has_ui = bool(state.get("routing") and state["flags"]["has_ui"])
        return self.check_entry(rid, has_ui, auto, state, details=details)

    def preflight(self, rid=None, has_ui=None, auto=False, *, routing_data=None, details=None):
        """只读检查接入条件和适用的入口材料，返回 (阻断项, 提示项)。"""
        if routing_data is not None and rid is None:
            raise FlowError("按分流事实预检须提供任务标识")
        errors = (self.entry_errors(rid, has_ui, auto, routing_data=routing_data, details=details)
                  if rid is not None else [])
        blocks, warnings = self.project_checks()
        if details is not None and blocks:
            details.update(self._setup_result(blocks, rid is not None and not errors))
        return errors + blocks, warnings

    @serialized
    def prepare(self, rid, auto=False, *, routing_data=None, budget_minutes=None):
        """首次写入与重复请求共用同一把锁，禁止重建旧单。"""
        if self.state_path(rid).exists():
            state = self.load_state(rid)
            if state.get("needs_routing") and state["status"] == "preparing":
                if auto and state["mode"] != "auto":
                    raise FlowError("不能用 --auto 修改已固定的半自动模式")
            else:
                self.check_budget_option(state, budget_minutes)
                if (routing_data is not None and state.get("routing", {}).get("facts") == routing_data
                        and state.get("mode") == ("auto" if auto else "semi")):
                    return
                raise FlowError(f"需求 {rid} 已经初始化，请用 next 继续")
        else:
            state = self.initial_state(rid, auto)
        event = {"stage": "entry", "result": "prepared"}
        if "entry_version" in self.config:
            route = entry_protocol.build(self.root, self.req_dir(rid), self.git, routing_data)
            event.update(entry_protocol.bind(state, route))
            flow_budget.begin(state, budget_minutes)
        self.append_history(state, event)
        self.save_state(rid, state)

    @staticmethod
    def initial_state(rid, auto):
        return {
            "requirement_id": rid, "mode": "auto" if auto else "semi",
            "status": "preparing", "stage": "entry", "revision": 0,
            "flags": {}, "confirmations": {}, "baselines": {}, "build_commit": None,
            "receipt_version": receipt_protocol.VERSION, "knowledge_usage": [],
            "documents": {"version": 1, "records": [], "objects": {}},
            "delivery_version": 6,
            "motion_version": 1,
            "fidelity_version": 1,
            "path_checks_version": 1,
            "visual_checks_version": 1,
            "design_review_version": 1,
            "evidence": {"version": 1, "runs": {}},
            "design_guards": {"version": 2},
            "review_cycle": {},
            "engineering": engineering_quality.initial(),
            "quality": {"version": 2, "defects": {}},
            "completed": [], "runs": {}, "attempts": {}, "loops": {},
            "pause": None, "history": [],
        }

    @serialized
    def checkpoint(self, rid, data, *, heartbeat=False):
        state = self.load_state(rid)
        flow_budget.confirm(state, data, now_text(), heartbeat=heartbeat)
        self.save_state(rid, state)
        return flow_budget.inspect(state, now_text())

    @staticmethod
    def check_budget_option(state, minutes):
        if minutes is not None and state.get("dispatch_budget", {}).get("custom_minutes") != minutes:
            raise FlowError("已有任务不能重设整单预算，先读 next 检查原约定")

    @serialized
    def switch_auto(self, rid):
        """仅经用户明确指令启用自动模式。范围、授权、阻塞和手动暂停不变。"""
        state = self.load_state(rid)
        if state.get("mode") not in ("auto", "semi") or state["status"] not in ("preparing", "running", "paused"):
            raise FlowError("只能切换准备中、运行中或暂停的双模式需求")
        if state["mode"] == "auto":
            return
        pause = state.get("pause") or {}
        kind = pause.get("kind")
        if state["status"] == "paused" and kind in ("requirements", "style", "ux") and not (
                pause.get("manual") or pause.get("decisions") or pause.get("needs_answer")):
            self.check_baselines(state)
            state.update(status="running", pause=None)
        design = state["flags"].get("design", {})
        if design.get("strategy") == "preference" and not design.get("style"):
            design["strategy"] = "autonomous"
        state["mode"] = "auto"
        self.append_history(state, {"stage": state["stage"], "result": "mode-changed", "actor": "human",
                                    "from": "semi", "to": "auto", "kind": kind})
        self.save_state(rid, state)

    @serialized
    def live_qa(self, rid, data):
        state = self.load_state(rid)
        if isinstance(data, dict) and data.get("action") in ("claim", "handoff"):
            flow_budget.guard(state, now_text())
        self.check_baselines(state)
        self.check_handoff(state)
        try:
            live_quality.submit(self.req_dir(rid), state, data, self.git, now_text())
        except (OSError, ValueError) as exc:
            raise FlowError(str(exc)) from exc
        self.save_state(rid, state)

    @serialized
    def module_check(self, rid, data):
        state = self.load_state(rid)
        self.check_baselines(state)
        self.check_handoff(state)
        try:
            # 分片审查只读指定的提交，作者可以同时编辑其他模块。
            engineering_quality.check_branch(rid, self.git)
            head = self.git.head_commit()
            change_scope.checkpoint(self.req_dir(rid), state, data, self.git, head)
        except (OSError, ValueError) as exc:
            raise FlowError(str(exc)) from exc
        self.save_state(rid, state)

    @serialized
    def intake(self, rid, key, decision, actor="human"):
        state = self.load_state(rid)
        if "mode" not in state:
            raise FlowError("旧流程未启用授权摘要")
        try:
            flow_intake.record(state, key, decision, actor, now_text())
        except ValueError as exc:
            raise FlowError(str(exc)) from exc
        self.save_state(rid, state)
        return flow_intake.brief(state)

    @serialized
    def start(self, rid, has_ui, existing_code, visual_source=None, *, auto=False,
              project=None, design_input=None, style=None, routing_data=None, budget_minutes=None):
        saved = self.state_path(rid).exists()
        state = self.load_state(rid) if saved else self.initial_state(rid, auto)
        if state.get("needs_routing"):
            raise FlowError("请先取得明确授权，再用 prepare --routing 登记入口依据")
        event = {"stage": "entry", "result": "pass"}
        if not saved and "entry_version" in self.config:
            route = entry_protocol.build(self.root, self.req_dir(rid), self.git, routing_data)
            event.update(entry_protocol.bind(state, route))
            flow_budget.begin(state, budget_minutes)
        elif routing_data is not None and state.get("routing", {}).get("facts") != routing_data:
            raise FlowError("已有任务不能用 start 更换入口依据，请核对后修订")
        route = state.get("routing")
        options = [has_ui, existing_code, visual_source, auto, project, design_input, style]
        self.check_budget_option(state, budget_minutes)
        if saved and route and state.get("start_options") == options and state["status"] != "preparing":
            return []
        if state["status"] != "preparing":
            raise FlowError(f"需求 {rid} 已经启动过")
        if saved and "dispatch_budget" in state:
            flow_budget.guard(state, now_text())
        if auto and state["mode"] != "auto":
            raise FlowError("不能用 --auto 修改已固定的半自动模式")
        auto = state["mode"] == "auto"
        flags = {"has_ui": has_ui, "existing_code": existing_code, "tech_grade": None}
        if route:
            if existing_code != route["existing_code"]:
                return ["--existing-code 与分流时的存量工程判断不符"]
            flags.update(entry_protocol.flags(route))
            if not flags["needs_ux_design"] and any(v is not None for v in (visual_source, design_input, style)):
                return ["无需重新设计的任务不能指定设计输入或风格"]
            if route["ui_scope"] == "reuse":
                flags["visual_source"] = "skip"
        if "engineering" in state:
            flags["engineering"] = True
        if "quality" in state:
            flags["case_review"] = True
            if state["quality"]["version"] >= 2:
                flags["quality_review"] = True
                if state.get("design_guards", {}).get("version", 0) >= 2:
                    flags["red_line_scope"] = True
        if not has_ui and any(v is not None for v in (visual_source, design_input, style)):
            raise FlowError("--visual-source、--design-input 和 --style 仅在 --ui 时有效")
        validated = {}
        errors = self.check_entry(rid, has_ui, auto, state, flags=flags, validated=validated)
        if flags.get("needs_ux_design", has_ui):
            project = project or ("existing" if existing_code else "new")
            supplied = design_input or ("visual" if visual_source == "external" else "none")
            design, source = design_plan(project, supplied, style, visual_source, auto)
            flags.update(design=design, visual_source=source)
            if error := design_material_error(self.req_dir(rid), supplied):
                errors.append(error)
        blocks, warnings = self.project_checks()
        errors = errors + blocks
        if errors:
            return errors
        if route:
            try:
                clauses = entry_spec.clauses(self.req_dir(rid), state)
                rules = entry_spec.rules(self.req_dir(rid), state)
            except (OSError, ValueError) as exc:
                return [f"入口材料无效：{exc}"]
            if not clauses:
                return ["缺少有效验收条款"]
            state.update(start_options=options, entry_clauses=clauses,
                         scope_inputs={"red_lines": sorted(rules), "clauses": len(clauses)})
            if criteria := validated.get("criteria"):
                state["entry_criteria"] = {
                    k: {f: row[f] for f in ("blocking", "performance") if f in row}
                    for k, row in criteria.items()}
                event["criteria_sha256"] = change_scope.digest(state["entry_criteria"])
                if slice_plan.enabled(state):
                    state["slice_dependencies"] = validated["dependencies"]
                    event["dependencies_sha256"] = change_scope.digest(state["slice_dependencies"])
        self.git.ensure_branch(engineering_quality.target_branch(rid))
        if route and route.get("baseline_commit") and self.git.head_commit() != route["baseline_commit"]:
            raise FlowError("目标分支与已核对的提交不符，停止启动并保留原分支内容")
        state.update(status="running", stage=self.next_stage(flags, None), flags=flags, warnings=warnings)
        if change_scope.enabled(state) and not route:
            prd = read_text(self.req_dir(rid) / "prd.md")
            state["scope_inputs"] = {"red_lines": sorted(red_lines.prd_rules(prd)),
                                     "clauses": len(prd_clause_ids(section_text(prd, "9")))}
        state.setdefault("knowledge_commit", self.git.last_commit(KNOWLEDGE_DIR))
        if change_scope.enabled(state):
            state.setdefault("delivery_base", self.git.head_commit())
            knowledge_flow.baseline(KB_SCRIPT, self.root, state)
        if "knowledge_usage" in state and (self.root / ".git").exists():
            graph = knowledge_flow.run(KB_SCRIPT, self.root, "graph", "ensure")
            state["knowledge_graph"] = graph.get("status", "fallback")
            if state["knowledge_graph"] == "fallback":
                warnings.append("图谱不可用，改用源码检索。" + graph.get("reason", ""))
        self.append_history(state, {**event, "warnings": warnings})
        self.capture_baseline(state, "requirements")
        if checked := validated.get("hashes"):
            # 在核对和归档之间可能切换分支或有分析者交回修改。不能把两个版本交给 QA。
            archived = state["baselines"]["requirements"]["hashes"]
            new_sources = [p for p in archived.keys() - checked.keys() if p.startswith("sources/")]
            if new_sources or not checked.items() <= archived.items():
                return ["需求材料在入口核对与归档之间变化，请重读 next 或 preflight，按最新材料复核后再启动"]
        if flags.get("needs_ux_design", has_ui):
            self.capture_baseline(state, "sources")
        self.schedule_confirmation(state)
        self.save_state(rid, state)
        return []

    def confirmation_files(self, state, kind):
        flags = state["flags"]
        if kind == "requirements":
            entry = self.config["entry"]
            req = self.req_dir(state["requirement_id"])
            if "routing" in state:
                return entry_spec.paths(req, state, entry)
            files = product_records.paths(req, entry, "documents" not in state)
            if flags.get("page_ids"):
                files.append(page_fidelity.INTENT)
            if "documents" in state:
                # 新页面需求还需识别后补原件，先修订再使用。旧版只核对当时已确认的原件。
                baseline = state["baselines"].get(kind)
                files.extend([p for p in baseline["hashes"] if p.startswith("sources/")]
                             if baseline and not flags.get("page_ids") else product_sources(req))
            return files + (entry["ui_artifacts"] if flags["has_ui"] else [])
        if kind == "tech":
            paths = self.required_artifacts(self.stages["tech-design"], flags)
            if slice_plan.enabled(state):
                paths.append(engineering_slices.PATH)
            return paths
        if kind == "ux":
            return self.required_artifacts(self.stages["ux-design"], flags)
        if kind == "sources":
            return material_paths(self.req_dir(state["requirement_id"]), "sources/design")
        return []

    def capture_baseline(self, state, kind):
        """两种模式均固定待交付的版本。仅半自动要求用户签认。"""
        req = self.req_dir(state["requirement_id"])
        paths = self.confirmation_files(state, kind)
        if kind == "sources" and bool(paths) != (state["flags"]["design"]["input"] != "none"):
            raise FlowError("正式稿与登记的设计来源不符，请恢复原件或修订需求输入")
        if "documents" in state:
            record = document_history.capture(req, self.git, state, kind, paths, "pass", now_text()) if paths else None
            state["baselines"][kind] = {"record": record["id"] if record else None,
                                         "hashes": record["files"] if record else {}}
            return
        snapshot = f"flow/baselines/{state['revision']}/{kind}"
        hashes = {}
        for rel in paths:
            source, target = req / rel, req / snapshot / rel
            if not source.stat().st_size:
                raise FlowError(f"确认材料为空：{rel}")
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source, target)
            hashes[rel] = fingerprint(target)
        state["baselines"][kind] = {"snapshot": snapshot, "hashes": hashes}

    def schedule_confirmation(self, state):
        """只在正常推进时设置下一个确认点。普通授权暂停结束后仍需检查。"""
        if state.get("mode") != "semi" or state["status"] != "running" or state["flags"].get("bug"):
            return
        design = state["flags"].get("design", {})
        if "requirements" not in state["confirmations"]:
            kind = "requirements"
        elif design.get("strategy") == "preference" and not design["style"]:
            kind = "style"
        elif "ux-design" in state["completed"] and "ux" not in state["confirmations"]:
            kind = "ux"
        else:
            return
        paths = self.confirmation_files(state, kind)
        if kind == "ux":
            paths += self.confirmation_files(state, "sources")
        state["status"] = "paused"
        state["pause"] = {
            "kind": kind, "stage": "entry" if kind == "requirements" else "ux-design",
            "reason": ("请确认变更范围和验收条件" if kind == "requirements" and not
                       state["flags"].get("needs_prototype", True) else self.config["confirmations"][kind]),
            "since": now_text(),
            "artifacts": paths, "decisions": [],
        }
        self.append_history(state, {"stage": state["pause"]["stage"], "result": "waiting", "kind": kind})

    def material_changes(self, state):
        req = self.req_dir(state["requirement_id"])
        changes = {}
        for kind, baseline in state.get("baselines", {}).items():
            hashes = {p: fingerprint(req / p) for p in self.confirmation_files(state, kind)}
            before = baseline["hashes"]
            for path in hashes.keys() | before.keys():
                if hashes.get(path) != before.get(path):
                    changes[path] = "ux" if kind == "sources" else kind
        return changes

    @staticmethod
    def change_target(changes):
        return next((k for k in ("requirements", "ux", "tech") if k in changes.values()), None)

    def changed_material(self, state):
        return self.change_target(self.material_changes(state))

    def affected_stages(self, state, target):
        start = "tech-design" if target == "tech" else "ux-design"
        stages = ["entry"] if target == "requirements" else []
        order = self.stage_order(state["flags"])
        return stages + [s for s in order[order.index(start) if start in order else 0:]
                         if self.applicable(self.stages[s], state["flags"]) or s == "design-challenge"
                         or (s == "tech-review" and red_lines.active(state))]

    def impact(self, state, target, changes):
        return {"target": target, "changed_files": sorted(changes),
                "affected_stages": self.affected_stages(state, target)}

    def check_baselines(self, state):
        changed = self.changed_material(state)
        if changed:
            raise FlowError(f"{changed} 材料已变化，请恢复确认版本或通过 revise 修订")

    def knowledge_task(self, rid, stage, cfg, state):
        """阶段声明了 knowledge_domains 且需求固定了知识库版本时，返回上下文包的组装命令。"""
        commit = state.get("knowledge_commit")
        domains = cfg.get("knowledge_domains")
        if not commit or not domains:
            return None
        include = cfg["owner"] == RESTRICTED_OWNER
        command = [
            "python", str(KB_SCRIPT), "--root", str(self.root), "pack", rid, stage,
            "--commit", commit, "--domains", ",".join(domains),
        ]
        if change_scope.enabled(state):
            command.append("--current-facts")
        if include:
            command.append("--include-restricted")
        if state.get("build_commit") and stage not in ("implementation", "fix"):
            command.extend(["--code-commit", state["build_commit"]])
        return {
            "code_commit": state.get("build_commit") if "--code-commit" in command else None,
            "scope": f"context/{stage}.scope.json",
            "feedback_field": "knowledge_feedback",
            "commit": commit,
            "domains": domains,
            "include_restricted": include,
            "context": f"context/{stage}.md",
            "manifest": f"context/{stage}.json",
            "command": command,
        }

    def next_action(self, rid):
        state = self.load_state(rid)
        action = self.route(rid, state)
        coverage = action.get("coverage", {})
        if key := coverage.get("snapshot_sha256"):
            try:
                requirement_plan.remember(self.req_dir(rid), key, requirement_coverage.MATRIX, requirement_coverage.REVIEW)
            except (OSError, ValueError, document_history.HistoryError) as exc:
                coverage["snapshot_warning"] = f"无法保留本轮对照件，后续按全量复核：{exc}"
        # 只在这一次 next 内共享已核对摘要，下一次派发和正式门禁仍从磁盘读取。
        snapshot = {}
        progress = self.progress(state, action, snapshot=snapshot)
        action["progress"] = progress
        if change_scope.enabled(state) and state.get("evidence", {}).get("runs"):
            queue = retest_ledger.dispatch(self.req_dir(rid), state, action, snapshot, progress["head"])
            quality_tasks.show_page_gaps(state, action, queue)
            if state.get("retest_ledger") or queue["waiting"]:
                action["retests"] = queue
                progress["retests"] = {k: len(queue[k]) for k in ("ready", "waiting")}
        if change_scope.enabled(state) and (state.get("mode") == "auto" or state["stage"] == "verification"):
            change_scope.recovery(self.req_dir(rid), state, action, snapshot=snapshot)
        path = self.flow_dir(rid) / "progress.md"
        with temporary_directory(path.parent) as folder:
            pending = folder / path.name
            pending.write_text(flow_reporting.progress_markdown(progress), encoding="utf-8")
            pending.replace(path)
        return action

    def retests(self, rid, *, resume=False, confirmed=(), supplement=()):
        if (confirmed or supplement) and not resume:
            raise FlowError("--confirm-ready 和 --supplement 只能与 --resume 一起使用")
        state = self.load_state(rid)
        original = deepcopy(state) if resume else None
        action = self.route(rid, state, preview=True)
        snapshot = {}
        progress = self.progress(state, action, snapshot=snapshot)
        queue = retest_ledger.dispatch(self.req_dir(rid), state, action, snapshot, progress["head"],
                                       confirmed=confirmed, supplement=supplement)
        if resume:
            if queue.get("confirmation_error"):
                raise FlowError(queue["confirmation_error"])
            if not queue["can_resume"]:
                raise FlowError("当前阶段没有可恢复的补测，请核对 retests 中的等待原因")
            self._resume_retests(rid, original, state, [*queue["ready"], *queue.get("supplement", [])])
        return {**queue, "items": list(retest_ledger.entries(state))}

    def resume_retests(self, rid, *, confirmed=(), supplement=()):
        self.retests(rid, resume=True, confirmed=confirmed, supplement=supplement)

    @serialized
    def _resume_retests(self, rid, original, state, ready):
        # 探测设备时不占用写锁。锁内复核阶段、策略、构建与原件，实际开测仍须重新分配资源。
        if self.load_state(rid) != original:
            raise FlowError("探测期间流程已变化，请重读 next")
        action = self.route(rid, state, preview=True)
        if (action["action"] != "run-stage" or action.get("knowledge_alert")
                or self.git.head_commit() != state["build_commit"]):
            raise FlowError("当前构建或派发条件已变化，请重读 next")
        req = self.req_dir(rid)
        stage = state["stage"]
        if (req / self.receipt_rel(stage, state["runs"].get(stage, 0) + 1)).exists():
            raise FlowError("请先交回当前阶段已经写好的回执，再按新队列补测")
        self.check_handoff(state)
        try:
            if "engineering" in state:
                engineering_quality.check_current(state, self.git)
                engineering_quality.check_evidence(req, state)
            qa_evidence.manifest(req, state)
        except (ValueError, OSError) as exc:
            raise FlowError(str(exc)) from exc
        retest_ledger.reopen(state, ready)
        quality_tasks.resume_review(state)
        self.append_history(state, {"stage": stage, "result": "retest", "cases": ready,
                                    "commit": state["build_commit"], "revision": state["revision"]})
        self.save_state(rid, state)

    def progress(self, state, action, *, snapshot=None):
        stages = [s for s in self.stage_order(state["flags"]) if self.applicable(self.stages[s], state["flags"])]
        if state["stage"] == "bug-assessment" or "bug-assessment" in state["completed"]:
            stages.insert(1, "bug-assessment")
        if state["status"] == "no-change":
            stages = list(state["completed"])
        head = self.git.head_commit()
        return flow_reporting.progress(self.req_dir(state["requirement_id"]), state, action, head, stages,
                                       snapshot=snapshot, now=now_text())

    def route(self, rid, state, *, preview=False, collecting=False):
        action = self._route(rid, state, preview, collecting)
        if change_scope.enabled(state) and not preview:
            knowledge_flow.dispatch(self.req_dir(rid), state, action, self.git)
            if "parallel_review" in action:
                knowledge_flow.dispatch(self.req_dir(rid), state, action["parallel_review"], self.git)
        running = {t["task_id"] for t in action.get("recovery", {}).get("running", [])}
        stale = [t for t in flow_support.in_flight(state) if t["task_id"] not in running]
        if stale and state["status"] == "paused" and action["action"] != "checkpoint":
            action["cancel_support"] = [{k: t[k] for k in ("task_id", "step", "commit", "executor")} for t in stale]
        if state.get("mode") == "auto":
            recovery = action.get("recovery", {})
            if action.get("cancel_support") or action.get("knowledge_alert") or action["action"] in (
                    "branch-required", "revision-required"):
                follow = "resolve"
            elif action["action"] == "checkpoint":
                follow = "await-decision" if action["budget"]["needs_user"] else "resolve"
            elif recovery.get("needs_answer") or action["action"] == "awaiting-decision":
                follow = "await-decision"
            elif action["action"] in ("prepare", "run-stage") or recovery.get("runnable"):
                follow = "continue"
            elif recovery.get("overdue"):
                follow = "resolve"
            elif recovery.get("running"):
                follow = "wait-for-results"
            else:
                follow = "blocked" if action["action"] == "paused" else "done"
            action["continuation"] = follow
        return action

    def _route(self, rid, state, preview, collecting):
        if not preview and "technical_decisions" in state:
            # 状态先于两份导出落盘。即使某次写入中断，也无需重放回执。
            technical_decisions.export(self.req_dir(rid), state)
        base = {"requirement_id": rid, "status": state["status"], "mode": state.get("mode", "legacy"),
                "revision": state.get("revision", 0)}
        if state.get("authorization"):
            base["authorization"] = {k: v for k, v in state["authorization"].items() if k != "evidence"}
        waiting_for = (state.get("pause") or {}).get("kind")
        if waiting_for in ("authorization", "entry-answer"):
            recovery = flow_recovery.recovery(state)
            if waiting_for == "authorization":
                recovery["resume_when"] = "核对指定授权人对原范围的明确许可，再用 resume --confirm authorization --decision 提交依据。"
            else:
                recovery["resume_when"] = "收到答复后用 resume --confirm entry-answer --decision 恢复准备，专项授权另行核对。"
            if "dispatch_budget" in state:
                base["budget"] = flow_budget.inspect(state, now_text())
            return {**base, "action": "paused", "stage": "entry", "pause": state["pause"], "recovery": recovery}
        if state.get("needs_routing") and state["status"] == "preparing":
            return {**base, "action": "prepare", "stage": "entry", "needs_routing": True,
                    "next_step": "先按授权范围补齐分流事实，执行 prepare --routing，不得跳过入口检查。"}
        if "routing" in state:
            base.update(entry_version=entry_protocol.VERSION, routing=entry_protocol.summary(state))
            if state.get("entry_clauses"):
                base["entry_clauses"] = state["entry_clauses"]
        if withdrawal := flow_recovery.withdrawal(state):
            base["withdraw_candidate"] = withdrawal
        if policies := flow_policy.effective(state):
            base["test_policies"] = policies
            if state.get("evidence", {}).get("plan") and (unbound := flow_policy.unbound(state)):
                base["bind_test_scopes"] = unbound
        if state.get("intake") or (state.get("mode") == "auto" and state["status"] == "preparing"):
            base["intake"] = flow_intake.brief(state)
        if "dispatch_budget" in state:
            base["budget"] = flow_budget.inspect(state, now_text())
            if base["budget"]["reasons"] and not collecting:
                return {**base, "action": "checkpoint", "stage": state["stage"], "pause": state["pause"]}
        pinned = state.get("knowledge_commit")
        if (pinned and state.get("status") in ("running", "paused", "awaiting-decision")
                and (self.root / ".git").exists()
                and (self.git.last_commit(KNOWLEDGE_DIR) != pinned or any(
                    r["delivered"] for r in state.get("knowledge_usage", [])) or
                    (self.req_dir(rid) / "context" / f"{state['stage']}.json").is_file())):
            report = knowledge_flow.run(KB_SCRIPT, self.root, "impact", "--requirement", rid)
            if not report.get("ok") or report.get("affected"):
                base["knowledge_alert"] = {"knowledge_commit": pinned,
                                           "message": "已投递依据有变化或无法复核，请先判断影响。当前需求保留原版本。",
                                           "command": ["python", str(KB_SCRIPT), "--root", str(self.root),
                                                       "impact", "--requirement", rid]}
        if change_scope.enabled(state):
            base["delivery_version"] = 6
        if state.get("revision_reason"):
            base["revision_reason"] = state["revision_reason"]
            if "impact" in state:
                base["impact"] = state["impact"]
        if state.get("decision"):
            base["decision"] = state["decision"]
        if state["status"] == "preparing":
            if state.get("fidelity_version") and state["flags"].get("has_ui", True):
                base["ui_fidelity"] = {"guide": page_fidelity.GUIDE, "intent": page_fidelity.INTENT}
                if state.get("path_checks_version"):
                    base["ui_fidelity"]["path_checks_version"] = state["path_checks_version"]
                if state.get("visual_checks_version"):
                    base["ui_fidelity"]["visual_checks_version"] = state["visual_checks_version"]
            if "engineering" in state:
                base.update(self.project_setup())
            if red_lines.active(state):
                base["design_guards"] = {"guide": red_lines.GUIDE, "rules": "delivery-flow/red-lines.json"}
                if "routing" not in state:
                    base["skills"] = ["volvra-redline-assessment"]
                    base["metrics_guide"] = entry_protocol.METRICS_GUIDE
            task = (entry_protocol.prepare_action(state) if "routing" in state
                    else {"owner": "volvra-product-owner"})
            if requirement_coverage.enabled(state.get("routing", {})):
                task["coverage"], _ = entry_spec.coverage(self.req_dir(rid), state)
                coverage = task["coverage"]
                if (coverage["step"] == "challenge" and coverage.get("parallel")
                        and routing.local_read_only(state["routing"])):
                    # 入口只读一次，核对项仍按 parallel 中的各个 focus 执行。
                    coverage["combine_analysis"] = list(dict.fromkeys(
                        job["skill"] for job in coverage["parallel"] if not job["isolation"]))
            return {**base, **task, "action": "prepare", "stage": "entry",
                    "owner_skill": str(owner_skill_path(task["owner"]))}
        if state["status"] in ("running", "paused"):
            changes = self.material_changes(state)
            changed = self.change_target(changes)
            if changed:
                # 变更上游材料不应锁死旧账核对。仅开放历史核对，不接受候选提交和专项检查。
                if state["status"] == "paused" and "knowledge_alert" not in base:
                    recovery = flow_recovery.recovery(state)
                    if flow_policy.support_eligible(state, recovery):
                        audit = flow_reconcile.task(self.req_dir(rid), state)
                        if audit:
                            audit["owner_skill"] = str(owner_skill_path(audit["owner"]))
                            base["recovery"] = {**recovery, "runnable": [], "release_blocked": True}
                            if audit.get("retry_only"):
                                base["recovery"]["retry"] = audit
                            else:
                                base["recovery"]["runnable"].append(audit)
                if changed == "ux" and any(p.startswith("sources/design/") for p in changes):
                    base["design_hint"] = ("正式稿覆盖范围变化时，用 revise 的 ux 目标及 "
                                           "--design-input both|visual|interaction|partial|none 重新登记")
                return {**base, "action": "revision-required", "pause": state["pause"],
                        **self.impact(state, changed, changes)}
        if state["status"] == "paused":
            recovery = flow_recovery.recovery(state)
            if page_fidelity.pending(state):
                recovery["page_findings"] = page_fidelity.pending(state)
            if "knowledge_alert" in base:
                recovery.update(scope="requirement", runnable=[], resume_when="先核对知识变更影响。")
            elif flow_policy.support_eligible(state, recovery):
                try:
                    self.check_handoff(state)
                    head = engineering_quality.checked_head(state, self.git) if "engineering" in state else None
                    req = self.req_dir(rid)
                    audit = flow_reconcile.task(req, state)
                    if audit and not audit.get("retry_only"):
                        recovery.update(runnable=[audit], release_blocked=True)
                    elif not recovery["runnable"]:
                        if audit:
                            recovery["retry"] = audit
                        if head:
                            flow_support.dispatch(req, state, recovery, head)
                    for task in recovery["runnable"] + recovery.get("running", []):
                        task["owner_skill"] = str(owner_skill_path(task["owner"]))
                except (FlowError, ValueError, OSError) as exc:
                    recovery.update(scope="requirement", runnable=[], running=[], resume_when=str(exc))
            return {**base, "action": "paused", "pause": state["pause"], "recovery": recovery}
        if state["status"] != "running":
            if state["status"] == "no-change":
                base.update(investigation_result=state["investigation_result"])
            return {**base, "action": state["status"]}
        if state.get("routing_revision"):
            return {**base, "action": "revision-required", "reason": state["routing_revision"],
                    **self.impact(state, "requirements", {})}
        stage = state["stage"]
        cfg = page_fidelity.conclusion_config(state, self.stage_config(stage, state["flags"]))
        if "engineering" in state and stage in engineering_quality.BRANCH_STAGES:
            base["target_branch"] = engineering_quality.target_branch(rid)
            try:
                engineering_quality.check_branch(rid, self.git)
            except engineering_quality.BranchError as exc:
                return {**base, "action": "branch-required", "stage": stage, "reason": str(exc)}
        if upgrade := entry_protocol.expansion(state, self.git):
            return {**base, "action": "revision-required", **upgrade,
                    "affected_stages": self.affected_stages(state, upgrade["target"])}
        if preview:
            return {**base, "action": "run-stage", "stage": stage, "owner": cfg["owner"]}
        self.check_handoff(state)
        action = self.stage_action(rid, state, base, cfg)
        if (review_cycle.enabled(state) and stage == "tech-review"
                and len(state["review_cycle"]["design"]["queue"]) == 2):
            other = "design-challenge"
            action["parallel_review"] = self.stage_action(
                rid, {**state, "stage": other}, base, self.stage_config(other, state["flags"]))
        return action

    def stage_action(self, rid, state, base, cfg):
        stage = state["stage"]
        attempt = state["runs"].get(stage, 0) + 1
        inputs = self.inputs(state)
        if stage == "knowledge-capture" and state.get("knowledge_usage"):
            write_json(self.req_dir(rid) / "knowledge/feedback.json", knowledge_flow.capture(state))
            inputs.append("knowledge/feedback.json")
        knowledge = self.knowledge_task(rid, stage, cfg, state)
        if knowledge:
            inputs.append(knowledge["context"])
        owner = cfg["owner"]
        isolation = cfg.get("isolation", False)
        # 委派是执行偏好。只有明确要求隔离的阶段才校验隔离回执。
        delegate = isolation or owner in self.config.get("subagent_owners", [])
        action = {
            **base,
            "action": "run-stage",
            "stage": stage,
            "owner": owner,
            "owner_skill": str(owner_skill_path(owner)),
            "execution": "subagent" if delegate else "inline",
            "skills": [s for s in cfg["skills"] if state["flags"]["has_ui"] or s not in cfg.get("ui_only_skills", [])],
            "isolation": isolation,
            "inputs": inputs,
            "artifacts": self.required_artifacts(cfg, state["flags"]),
            "receipt": self.receipt_rel(stage, attempt),
            "attempt": attempt,
            "build_commit": state["build_commit"],
        }
        if receipt_protocol.structured(state):
            action["receipt_version"] = state["receipt_version"]
            action["conclusion_options"] = receipt_protocol.options(cfg)
        if knowledge:
            action["knowledge"] = knowledge
        if stage == "test-case-review":
            if state.get("routing", {}).get("entry_profile") == "change":
                action["intent_review"] = {"fields": ["scope", "risks", "expected", "sources"],
                                           "sources": sorted({b["source"] for b in state["routing"]["basis"]}),
                                           "guide": "docs/design/entry-materials.md"}
                inputs.extend(p for p in state["baselines"]["requirements"]["hashes"]
                              if p.startswith("sources/") and p not in inputs)
            action["plan_sha256"] = state["evidence"]["plan"]["sha256"]
            action["review_inputs"] = [p for p in inputs if p.startswith(("quality/", "engineering/"))]
            action["inputs"] = [p for p in inputs if p not in action["review_inputs"]]
        if owner != RESTRICTED_OWNER and "quality" in state:
            inputs[:] = [p for p in inputs if p not in (quality_gates.REVIEW, quality_tasks.REVIEW, qa_evidence.PLAN,
                                                         red_line_review.SCOPE, red_line_review.REVIEW)]
        if self.evidence_gate(state, cfg):
            action["evidence"] = {"gate": cfg["evidence_gate"], "guide": "docs/design/test-evidence.md"}
            if stage != "test-planning":
                archive = [f"{qa_evidence.ROOT}/{name}" for name in qa_evidence.OUTPUTS]
                reports = qa_evidence.reports(state)
                action["evidence"]["reports"] = reports
                if stage == "verification":
                    action["evidence"]["report_pending"] = bool(state["evidence"].get("report_pending"))
                    action["artifacts"].extend(reports)
                    action["generated_artifacts"] = archive
                else:
                    inputs.extend(archive + reports)
        if stage == "ux-design" and state["flags"].get("visual_source"):
            action["visual_source"] = state["flags"]["visual_source"]
            if "design" in state["flags"]:
                action["design"] = state["flags"]["design"]
        if stage == "ux-design" and "documents" in state:
            for path in material_paths(self.req_dir(rid), "sources"):
                if path.startswith(entry_spec.UX_SOURCE_PREFIXES):
                    inputs.append(path)
        elif stage == "product-acceptance" and "documents" in state:
            confirmed = state["baselines"]["requirements"]["hashes"]
            inputs.extend(p for p in confirmed if p.startswith("sources/") or p in (
                "flow/review/原意清单.md", product_records.CLARIFICATION,
                product_records.ALIASES[product_records.CLARIFICATION]))
        elif "documents" not in state and stage in ("ux-design", "product-acceptance"):
            inputs.extend(p for p in material_paths(self.req_dir(rid), "sources") if p not in inputs)
        if (owner == "volvra-dev-owner" or stage == "product-acceptance") and (self.flow_dir(rid) / DECISIONS_NAME).is_file():
            inputs.append(f"flow/{DECISIONS_NAME}")
        if "mode" in state:
            if stage == "tech-design":
                action["generated_artifacts"] = cfg["generated_artifacts"]
            if stage == "tech-design" or stage in technical_decisions.UPDATE_STAGES:
                records = state.get("technical_decisions", {}).get("decisions", [])
                action["decision_ids"] = [item["id"] for item in records]
                action["decision_field"] = "technical_decisions" if stage == "tech-design" else "decision_updates"
        if change_scope.enabled(state) and stage in change_scope.AUTHORS:
            state = deepcopy(state)  # 预览增量范围不修改待提交的状态
        change_scope.dispatch(state, action, self.git, self.req_dir(rid))
        motion_checks.dispatch(action, state)
        if stage == "ux-design":
            ux_design.dispatch(action, state)
        page_fidelity.dispatch(action, state, self.req_dir(rid))
        if "quality" in state:
            defect_tracking.dispatch(action, state)
            if stage in ("test-planning", "test-case-review"):
                action["feasibility"] = qa_evidence.feasibility(state)
            if state["flags"].get("quality_review") and "quality" in action:
                quality_tasks.dispatch(self.req_dir(rid), action, state, self.git)
            if stage in ("verification", "quality-review") and state.get("support"):
                action["quality"]["support"] = flow_support.handoff(state)
        if red_lines.active(state):
            red_lines.dispatch(action, state, cfg)
            if state["flags"].get("red_line_scope"):
                red_line_review.dispatch(action, state)
        if "engineering" in state:
            engineering_quality.dispatch(action, state, cfg, req=self.req_dir(rid))
        review_cycle.dispatch(action, state)
        if "routing" in state:
            bug_reproduction.dispatch(self.req_dir(rid), state, action)
            if stage == "tech-design":
                action["delivery"]["recommended_grade"] = action["routing"]["minimum_tech_grade"]
        return action

    def inputs(self, state):
        paths = [entry_spec.path(state)]
        if slice_plan.enabled(state) and "tech-design" in state["completed"]:
            paths.append(engineering_slices.PATH)
        if state.get("entry_criteria") and (state["stage"] in (
                "tech-design", "test-planning", "test-case-review", "verification", "product-acceptance", "release-gate")
                or slice_plan.enabled(state) and state["stage"] in ("tech-review", "design-challenge", "quality-review")
                or engineering_trace.enabled(state) and state["stage"] in (*change_scope.AUTHORS, "engineering-review")):
            paths.append(requirement_coverage.MATRIX)
        if state.get("routing", {}).get("ui_scope") == "reuse":
            paths.extend([page_fidelity.INTENT, page_fidelity.CONTRACT, *state["flags"].get("page_refs", [])])
            if state["flags"].get("motion_ids"):
                paths.append(motion_checks.SPEC)
        if state["flags"].get("needs_prototype", state["flags"]["has_ui"]):
            paths.extend(self.config["entry"]["ui_artifacts"])
            if "ux-design" in state["completed"]:
                paths.extend(material_paths(self.req_dir(state["requirement_id"]), "sources/design"))
        for name in state["completed"]:
            if name == "bug-reproduce" and self.stages[state["stage"]]["owner"] != RESTRICTED_OWNER:
                continue
            paths.extend(self.required_artifacts(self.stage_config(name, state["flags"]), state["flags"]))
        if "technical_decisions" in state and state["stage"] != "ux-design":
            paths.extend(self.stages["tech-design"]["generated_artifacts"])
        for rel in state.get("feedback", []):
            if rel not in paths:
                paths.append(rel)
        outputs = self.required_artifacts(self.stage_config(state["stage"], state["flags"]), state["flags"])
        return [path for path in dict.fromkeys(paths) if path not in outputs]

    @staticmethod
    def stage_versions(state):
        """仅取仍有效的已交付文件。修复和实现共用的提测说明以最后一次交付为准。"""
        completed = set(state["completed"]) - {"ux-design", "tech-design"}
        versions = {}
        for record in reversed(state["documents"]["records"]):
            if record["stage"] in completed and (record["revision"] == state["revision"]
                                                 or record["stage"] in entry_protocol.DEFECT_STAGES):
                completed.remove(record["stage"])
                for path, digest in record["files"].items():
                    # 首单快照只用于规划交接。登记后由台账保护旧单，允许验证追加新单。
                    if (record["stage"] == "test-planning" and path == defect_tracking.REPORT
                            and path in state.get("quality", {}).get("reports", {})):
                        continue
                    versions.setdefault(path, (digest, record["id"]))
        return versions

    def check_handoff(self, state):
        if "quality" in state:
            try:
                defect_tracking.check_handoff(self.req_dir(state["requirement_id"]), state)
            except ValueError as exc:
                raise FlowError(str(exc)) from exc
        if "documents" not in state:
            return
        req = self.req_dir(state["requirement_id"])
        outputs = self.required_artifacts(self.stage_config(state["stage"], state["flags"]), state["flags"])
        versions = self.stage_versions(state)
        # 退回时原阶段不在 completed 中，仍要核对交给下一阶段的评审和验收意见。
        protected = set(state.get("feedback", []))
        if review_cycle.enabled(state):
            # 评审未收齐或只需一方复验时，另一份报告仍是后续交接依据。
            protected.update(review_cycle.protected_reports(state))
        for rel in protected:
            if (rel in ("acceptance.md", engineering_quality.REVIEW, engineering_quality.BUILD)
                    or (review_cycle.enabled(state) and rel in review_cycle.REPORTS.values())):
                record = next((r for r in reversed(state["documents"]["records"]) if rel in r["files"]), None)
                if not record:
                    raise FlowError(f"{rel} 缺少交付记录，请核对文档历史")
                versions[rel] = (record["files"][rel], record["id"])
        for rel, (digest, number) in versions.items():
            if rel not in outputs and fingerprint(req / rel) != digest:
                raise FlowError(f"{rel} 已变化或丢失，请用 restore 导出记录 {number} 后核对，"
                                "恢复原件或按变更原因执行 revise")

    @staticmethod
    def evidence_gate(state, cfg):
        # 没有取证版本的在途需求沿用启动时的门禁。
        return "mode" in state and "evidence" in state and cfg.get("evidence_gate")

    def requires_artemis(self, state):
        """本次需求固定的画像和当前画像均不得被可选工具策略绕过。"""
        relative = f"{KNOWLEDGE_DIR}/profile.md"
        profiles = [read_text(self.root / relative)]
        commit = state.get("knowledge_commit")
        if commit and isinstance(self.git, GitOps):
            pinned = subprocess.run(["git", "show", f"{commit}:{relative}"], cwd=self.root,
                                    capture_output=True, encoding="utf-8-sig")
            if pinned.returncode:
                raise ValueError("无法核实需求固定的测试工具约定")
            profiles.append(pinned.stdout)
        for profile in profiles:
            rows = table_column(section_text(profile, PROFILE_TEST_SECTION), "类别")
            if not rows:
                raise ValueError("缺少画像第八节，无法确认必需测试工具")
            if any("artemis" in name.lower() and category != "不适用" for name, category in rows):
                return True
        return False

    def record_evidence(self, rid, case, **options):
        if self.load_state(rid).get("delivery_version") != 6:
            return self._legacy_evidence(rid, case, **options)
        try:
            with capture_pool.case_lock(self.req_dir(rid), case):
                return self._collect_evidence(rid, case, **options)
        except (ValueError, OSError) as exc:
            raise FlowError(str(exc)) from exc

    @serialized
    def _legacy_evidence(self, rid, case, **options):
        return self._collect_evidence(rid, case, **options)

    def _collect_evidence(self, rid, case, *, ui_plan=None, package=None, artemis=None, artemis_version=None,
                          allow_model=False, **options):
        state = self.load_state(rid)
        req = self.req_dir(rid)
        if "evidence" not in state:
            raise FlowError("旧流程未启用证据归档")
        self.check_baselines(state)
        try:
            if state.get("delivery_version") == 6:
                live_quality.check_case(state, case, options.get("status"), bool(options.get("command") or ui_plan))
            if "engineering" in state and state["stage"] == "verification":
                engineering_quality.check_current(state, self.git)
                engineering_quality.check_evidence(req, state)
            if artemis or artemis_version or allow_model:
                if not ui_plan or not artemis or not allow_model:
                    raise ValueError("启用模型须同时提供 --ui-plan、--artemis 和 --allow-model")
            if ui_plan or package:
                if ui_plan and package:
                    raise ValueError("使用 --ui-plan 时由计划指定应用，无需 --package")
                if options.get("android") is None:
                    options["android"] = "auto"
            elif options.get("android") == "auto":
                raise ValueError("自动选机取证需用 --package 或 --ui-plan 指定测试应用")
            if package:
                options["device"] = android_ui.Device(self.root, options["android"], package)
            if ui_plan:
                options["ui"] = android_ui.Session(
                    self.root, options.get("android"), ui_plan, artemis=artemis, version=artemis_version,
                    allow_model=allow_model, required=self.requires_artemis(state))
            if state.get("delivery_version") == 6:
                return self._parallel_evidence(rid, state, case, options)
            if options.get("android"):
                config = qa_evidence.local(req, "flow/capture.json")
                options["resources"] = capture_pool.load(config) if config.exists() else {}
            result = qa_evidence.collect(req, state, case, **options)
            self.save_state(rid, state)
            data = qa_evidence.manifest(req, state, verify=False)
            qa_evidence.export(req, data)
        except (ValueError, OSError) as exc:
            raise FlowError(str(exc)) from exc
        return {**result, "case_status": next(c["status"] for c in data["cases"] if c["id"] == case)}

    def _parallel_evidence(self, rid, state, case, options):
        req = self.req_dir(rid)
        writer = self.flow_dir(rid) / ".writer.lock"
        config = qa_evidence.local(req, "flow/capture.json")

        def resources():
            return capture_pool.load(config) if config.exists() else {}

        policy = resources()
        if (options.get("command") or options.get("ui")) and retest_ledger.supplement_only(state, case):
            raise FlowError("本轮只允许补交原件，禁止重放操作")
        if (options.get("android") and "devices" not in policy and any(
                i["key"] in ("emulator", "performance-device") for i in state.get("intake", []))):
            raise FlowError("请先按已有设备约定配置 flow/capture.json 的 devices，不要重新询问用户")
        keys = ("stage", "status", "revision", "build_commit", "test_policies", "intake")

        def current():
            latest = self.load_state(rid)
            if (any(state.get(k) != latest.get(k) for k in keys)
                    or live_quality.round_id(state) != live_quality.round_id(latest)
                    or state["evidence"]["plan"] != latest["evidence"].get("plan")
                    or policy != resources()):
                raise FlowError("取证期间阶段、构建、测试计划或授权已变更，拒绝沿用旧判定")
            return latest

        def allocate(directory):
            # 在写锁内建立进行中标记，避免阶段恰好在启动测试前通过。
            with capture_pool.lock(writer, wait=30):
                latest = current()
                if options.get("command") or options.get("ui"):
                    flow_budget.guard(latest, now_text())
                live_quality.check_case(latest, case, options.get("status"),
                                        bool(options.get("command") or options.get("ui")))
                directory.mkdir(parents=True, exist_ok=False)

        def before_execute():
            # 素材预检与设备分配期间可能刚收到停测指令。只锁定启动检查，不锁住长命令。
            with capture_pool.lock(writer, wait=30):
                latest = current()
                live_quality.check_case(latest, case, None, True)
                self.check_baselines(latest)
                if "engineering" in latest:
                    engineering_quality.check_current(latest, self.git)

        result = qa_evidence.collect(req, state, case, allocate=allocate, resources=policy,
                                     required_device=retest_ledger.required_device(state, case),
                                     before_execute=before_execute, **options)
        rel = qa_evidence.run_path(result["revision"], result["build"], case, result["run"]) + "/result.json"
        # 同期完成的其他用例、实时缺陷和任务进度须从最新状态合并。
        self.check_baselines(state)
        if "engineering" in state:
            engineering_quality.check_evidence(req, state)
        with capture_pool.lock(writer, wait=30):
            latest = current()
            if "engineering" in latest:
                engineering_quality.check_current(latest, self.git)
            qa_evidence.check_plan(req, latest)
            runs = latest["evidence"]["runs"]
            if qa_evidence.next_number(runs, result["revision"], result["build"], case) != result["run"]:
                raise FlowError("同一用例执行轮次已改变，请先核对原件")
            runs[rel] = state["evidence"]["runs"][rel]
            verdict, data = qa_evidence.preview(req, latest, result)
            if verdict in ("failed", "unstable"):
                latest.get("quality", {}).get("delivery", {}).pop("resume_round", None)
            retest_ledger.record(latest, result, rel, verdict)
            self.save_state(rid, latest)
            if data is not None:
                qa_evidence.export(req, data)
        return {**result, "case_status": verdict, "report_pending": data is None}

    @serialized
    def evidence_report(self, rid, recover=False, *, archive_loss=None):
        state = self.load_state(rid)
        if "evidence" not in state or not state.get("build_commit"):
            raise FlowError("当前需求还没有可查阅的取证构建")
        req = self.req_dir(rid)
        try:
            if recover:
                qa_evidence.recover(req, state)
            if archive_loss is not None:
                qa_evidence.archive_loss(req, state, archive_loss, now_text())
            data = qa_evidence.manifest(req, state)
            if recover:
                verdicts = {row["id"]: row["status"] for row in data["cases"]}
                if set(verdicts.values()) & {"failed", "unstable"}:
                    state.get("quality", {}).get("delivery", {}).pop("resume_round", None)
                for run in data["runs"]:
                    if (not run.get("superseded") and run["build"] == state["build_commit"]
                            and run["revision"] == state["revision"]):
                        retest_ledger.record(state, run, run["files"][-1]["path"], verdicts[run["case"]])
            if state["evidence"].pop("report_pending", None) or recover or archive_loss is not None:
                self.save_state(rid, state)
            versions = self.stage_versions(state) if "documents" in state else {}
            qa_evidence.export(req, data, versions=versions)
        except (ValueError, OSError) as exc:
            raise FlowError(str(exc)) from exc
        return data["cases"]

    @serialized
    def register_slices(self, rid, draft):
        state = self.load_state(rid)
        if not slice_plan.enabled(state):
            raise FlowError("本单不使用切片登记，请按 next 派发执行")
        flow_budget.guard(state)
        self.check_baselines(state)
        self.check_handoff(state)
        req = self.req_dir(rid)
        result = engineering_quality.preview_trace(req, state, draft)
        engineering_quality.check_branch(rid, self.git)
        tdd_records.check_index(req, state, state["engineering"]["round"] + 1)
        registration = engineering_slices.register(state, draft["tdd"])
        if engineering_stability.enabled(state):
            # 补登测试不能把已经出现的失败重新划进开工前的日志。
            registration["prior_logs"] = (state["engineering"]["slice_registration"]["prior_logs"]
                                          if engineering_slices.registered(state)
                                          else engineering_stability.baseline(req))
        if not engineering_slices.registered(state):
            head = engineering_quality.checked_head(state, self.git)
            base = state.get("build_commit") or state["engineering"].get("slice_base") or state["delivery_base"]
            if head != base:
                raise FlowError("本轮首次登记必须在开工提交上完成，请核对需求分支和已有改动")
        if registration != state["engineering"].get("slice_registration"):
            state["engineering"]["slice_registration"] = registration
            self.append_history(state, {"stage": state["stage"], "result": "slices-registered",
                                        "revision": state["revision"], "round": registration["round"],
                                        "sha256": change_scope.digest(registration)})
            self.save_state(rid, state)
        return {**result, "mode": "register", "round": registration["round"]}

    def engineering_check(self, rid, kind, environment, command):
        if kind not in engineering_evidence.REQUIRED + engineering_evidence.OPTIONAL:
            raise FlowError("工程检查项无效")
        req = self.req_dir(rid)

        def before_execute():
            # 检出副本可能耗时，启动项目命令前再次检查暂停、终止和修订。
            with capture_pool.lock(writer, wait=30):
                engineering_quality.current_execution(self, rid, state)

        try:
            with engineering_quality.execution(self, rid, kind) as writer:
                with capture_pool.lock(writer, wait=30):
                    state = self.load_state(rid)
                    if state["status"] != "running" or state["stage"] != "build-check" or "engineering" not in state:
                        raise FlowError("仅能在独立工程评审通过后的 build-check 阶段执行工程检查")
                    flow_budget.guard(state, now_text())
                    self.check_baselines(state)
                    self.check_handoff(state)
                    engineering_quality.check_current(state, self.git)
                    entry, env = engineering_evidence.reserve(self.root, req, state, kind, environment, command)
                rel, checksum = engineering_evidence.execute(self.root, req, entry, env, before_execute)
                with capture_pool.lock(writer, wait=30):
                    latest = engineering_quality.current_execution(self, rid, state)
                    engineering_quality.check_current(latest, self.git)
                    plan = latest["engineering"]
                    plan.setdefault("runs", {})[rel] = checksum
                    plan["results"][kind] = entry
                    self.save_state(rid, latest)
                    return entry
        except ValueError as exc:
            raise FlowError(str(exc)) from exc

    @serialized
    def complete(self, rid, stage, *, revision=None, attempt=None):
        state = self.load_state(rid)
        if (revision is None) != (attempt is None):
            raise FlowError("请同时提供 --revision 和 --attempt")
        if revision is not None:
            if revision != state.get("revision", 0) or stage not in self.stages:
                raise FlowError("修订号或阶段不符，请读取 next")
            last = state.get("last_completion", {})
            if (last.get("stage"), last.get("revision"), last.get("attempt")) == (stage, revision, attempt):
                path = self.req_dir(rid) / self.receipt_rel(stage, attempt)
                if not path.is_file() or qa_evidence.digest(path) != last["sha256"]:
                    raise FlowError("已处理的回执缺失或已改变，不得覆盖，请核对 next")
                return last["ok"], last["errors"], state
            if attempt != state["runs"].get(stage, 0) + 1:
                raise FlowError("回执轮次已过期或尚未派发，请读取 next")
        if state["status"] != "running":
            raise FlowError(f"当前状态为 {state['status']}，不能完成阶段")
        if stage != state["stage"]:
            raise FlowError(f"当前阶段是 {state['stage']}，不是 {stage}")
        self.check_baselines(state)
        self.check_handoff(state)
        if state.get("routing_revision"):
            raise FlowError(state["routing_revision"])
        if upgrade := entry_protocol.expansion(state, self.git):
            raise FlowError(f"影响扩大，请先 revise {upgrade['target']}。{upgrade['reason']}")
        cfg = page_fidelity.conclusion_config(state, self.stage_config(stage, state["flags"]))
        attempt = state["runs"].get(stage, 0) + 1
        path = self.req_dir(rid) / self.receipt_rel(stage, attempt)
        receipt = None
        candidate = None
        malformed = False
        raw = None
        if not path.is_file():
            errors = [f"缺少回执 {self.receipt_rel(stage, attempt)}"]
            if receipt_protocol.structured(state) or revision is not None:
                return False, errors, state
        else:
            try:
                raw = path.read_bytes()
                receipt = receipt_protocol.parse(raw)
                errors = (receipt_protocol.format_errors(self.req_dir(rid), cfg, receipt)
                          if receipt_protocol.structured(state) else [])
                if not errors:
                    errors = review_cycle.report_errors(self.req_dir(rid), state, stage, receipt)
            except (ValueError, OSError, RecursionError) as exc:
                errors = [f"无法读取回执或报告：{exc}"]
                if raw is None:
                    return False, errors, state
            malformed = bool(errors) and receipt_protocol.structured(state)
            if not errors:
                # 正式变更原子生效。QA 回执被拒时只保留已校验的新发现摘要，不能关单或放行。
                candidate = deepcopy(state)
                candidate["runs"][stage] = attempt
                errors = self.validate_receipt(rid, candidate, stage, cfg, receipt)
                if not errors and "mode" in state:
                    errors = technical_decisions.update(candidate, receipt, now_text(),
                                                        review_ids=review_cycle.decision_ids(candidate, stage))
                    if not errors:
                        try:
                            red_lines.validate(self.req_dir(rid), candidate, receipt)
                        except (OSError, ValueError) as exc:
                            errors = [f"技术方案校验失败：{exc}"]
                if not errors:
                    try:
                        engineering_quality.validate(self.req_dir(rid), candidate, receipt, self.git)
                        review_cycle.validate(self.req_dir(rid), candidate, receipt)
                    except (OSError, ValueError) as exc:
                        errors = [f"工程质量校验失败：{exc}"]
        completion = {"revision": state.get("revision", 0), "stage": stage, "attempt": attempt,
                      "sha256": hashlib.sha256(raw or b"").hexdigest(), "ok": not errors, "errors": errors}
        if errors:
            if "engineering" in state and stage in engineering_quality.BRANCH_STAGES:
                try:
                    engineering_quality.check_branch(rid, self.git)
                except engineering_quality.BranchError:
                    # 切回后仍可使用原回执。即使回执缺失或另有错误，也不消耗重试次数。
                    return False, errors, state
            state["runs"][stage] = attempt
            state["last_completion"] = completion
            if stage == "verification" and candidate:
                findings = candidate.get("quality", {}).get("pending_findings")
                if findings:
                    state["quality"].setdefault("pending_findings", {}).update(findings)
            if malformed:
                # 相同内容连续重交或反复换错法都要停止空转，独立于业务返工和门禁次数。
                previous = state["history"][-1] if state["history"] else {}
                if previous.get("stage") != stage or previous.get("result") != "format-error":
                    previous = {}
                fingerprint = completion["sha256"]
                if isinstance(receipt, dict):
                    fingerprint = change_scope.digest({k: v for k, v in receipt.items() if k != "attempt"})
                same = previous.get("identical", 0) + 1 if previous.get("fingerprint") == fingerprint else 1
                total = previous.get("consecutive", 0) + 1
                self.append_history(state, {"stage": stage, "result": "format-error", "reasons": errors,
                                            "fingerprint": fingerprint, "identical": same, "consecutive": total})
                limit = self.config["max_gate_retries"] + 1
                if same >= limit or total >= 2 * limit:
                    state.update(status="paused", pause={
                        "reason": f"连续 {total} 次回执格式错误，请核对格式与最近错误后恢复",
                        "source": "format", "stage": stage, "needs_answer": False,
                        "decisions": [], "since": now_text()})
                self.save_state(rid, state)
                return False, errors, state
            return self.reject(rid, state, stage, errors)
        if stage == "verification" and receipt["verdict"] != "needs-human" and "quality" in candidate:
            candidate["quality"].pop("pending_findings", None)
        candidate["last_completion"] = completion
        return self.accept(rid, candidate, stage, cfg, receipt)

    def reject(self, rid, state, stage, errors):
        state["attempts"][stage] = state["attempts"].get(stage, 0) + 1
        self.append_history(state, {"stage": stage, "result": "gate-fail", "reasons": errors})
        limit = self.config["max_gate_retries"]
        if state["attempts"][stage] > limit:
            state["status"] = "paused"
            state["pause"] = {
                "reason": f"门禁连续 {state['attempts'][stage]} 次不通过，须先排除错误",
                "source": "gate", "needs_answer": False,
                "stage": stage,
                "decisions": [],
                "since": now_text(),
            }
        self.save_state(rid, state)
        return False, errors, state

    def record_stage_documents(self, rid, state, stage, cfg, verdict):
        if "documents" not in state:
            if "mode" in state and stage == "ux-design" and verdict == "pass":
                self.capture_baseline(state, "ux")
            return
        paths = self.required_artifacts(cfg, state["flags"])
        generated = {}
        if (stage == "test-planning" and verdict == "pass" and state.get("quality", {}).get("reproduction")
                and bug_reproduction.PRIMARY not in state["quality"]["defects"]):
            paths.append(defect_tracking.REPORT)
        if stage == "tech-design" and state.get("technical_decisions"):
            generated = technical_decisions.rendered_files(state["technical_decisions"])
        if stage == "tech-design" and verdict == "pass" and slice_plan.enabled(state):
            generated.update(engineering_slices.render(state))
            paths.append(engineering_slices.PATH)
        if stage == "verification" and self.evidence_gate(state, cfg):
            paths.extend(qa_evidence.reports(state))
            paths.extend(f"{qa_evidence.ROOT}/{name}" for name in qa_evidence.OUTPUTS)
            paths.extend(defect_tracking.current_reports(state))
            paths.extend(quality_tasks.documents(state))
        record = document_history.capture(self.req_dir(rid), self.git, state, stage, paths,
                                          verdict, now_text(), generated)
        if verdict == "pass" and stage in ("ux-design", "tech-design"):
            kind = "ux" if stage == "ux-design" else "tech"
            state["baselines"][kind] = {"record": record["id"],
                                         "hashes": {p: record["files"][p] for p in paths}}

    def accept(self, rid, state, stage, cfg, receipt):
        flags = state["flags"]
        verdict = receipt["verdict"]
        decisions = receipt["human_decisions"]
        if verdict != "needs-human":
            state.pop("decision", None)
            state.pop("feedback", None)
            if stage == "product-acceptance" and verdict == "fail" and "quality" in state:
                state["quality"]["product_issues"] = receipt["blocking_issues"]
            if stage == "ux-review" and verdict == "pass" and receipt["isolation"] == "degraded":
                # 体验走查晚于验证。新的验证轮次会替换整份 delivery。
                if "delivery" in state.get("quality", {}):
                    state["quality"]["delivery"]["degraded"] = True
            # 有效的打回回执也结束了连续门禁错误，打回次数由 loops 独立限制。
            state["attempts"][stage] = 0
            # 开发自审未通过的提交仅进历史，不能成为下次风险检查或继承的基线。
            if cfg.get("commit_required") and not (
                    change_scope.enabled(state) and stage in change_scope.AUTHORS and verdict != "pass"):
                state["build_commit"] = receipt["commit"]
            if stage == "tech-design":
                flags["tech_grade"] = receipt["tech_grade"]
                if red_lines.active(state) and verdict == "pass":
                    flags["tech_review"] = receipt["tech_grade"] in ("standard", "full")
                    if flags.get("red_line_scope"):
                        flags["red_line_checks"] = bool(receipt["design_guards"]["red_lines"])
            self.record_stage_documents(rid, state, stage, cfg, verdict)
        pause_reason = None
        review_return = None
        if verdict == "needs-human":
            pause_reason = "本阶段需要人决定"
        elif review_cycle.enabled(state) and stage in red_lines.REVIEWS:
            pause_reason, review_return = review_cycle.finish_design(state, self.stages["tech-design"]["max_loops"])
        elif verdict == "fail" and not cfg.get("fail_continues"):
            state["loops"][stage] = state["loops"].get(stage, 0) + 1
            exceeded = state["loops"][stage] > cfg.get("max_loops", 2)
            retry_target = (("quality" in state and (stage in ("verification", "test-case-review")
                                                     or cfg.get("on_fail") == "verification"))
                            or (red_lines.active(state) and stage in red_lines.REVIEWS)
                            or stage in engineering_quality.GATES)
            if exceeded and not retry_target:
                pause_reason = f"{stage} 回环超过 {cfg.get('max_loops', 2)} 次"
            else:
                state["stage"] = engineering_quality.return_target(state, stage, cfg)
                if stage == "verification" and "quality" in state:
                    pause_reason = defect_tracking.after_failure(state)
                if cfg.get("on_fail"):
                    if state["stage"] == "test-planning":
                        state["completed"].remove("test-planning")
                        state["evidence"].pop("plan", None)
                    if state["stage"] == "tech-design":
                        state["baselines"].pop("tech", None)
                        state["completed"] = [s for s in state["completed"] if s not in ("tech-design", "tech-review")]
                    if state["stage"] == "fix":
                        state["completed"] = [s for s in state["completed"] if s not in ("verification", "ux-review")]
                    if "engineering" in state and state["stage"] in change_scope.AUTHORS:
                        state["completed"] = [s for s in state["completed"]
                                              if s not in (*engineering_quality.GATES, state["stage"])]
                        if stage in engineering_quality.GATES:
                            defect_tracking.revise(state, f"{stage} 退回，须重新提交修复证据", now_text())
                    if state["stage"] == "verification":
                        state["completed"] = [s for s in state["completed"]
                                              if s not in ("verification", "ux-review", "product-acceptance")]
                    state["feedback"] = self.required_artifacts(cfg, flags)
                    if stage == "verification" and (self.req_dir(rid) / "quality/defects.md").is_file():
                        state["feedback"].append("quality/defects.md")
                if exceeded:
                    # 失败回执已登记，恢复后须交回规划或工程，不能再次验证同一版。
                    pause_reason = f"{stage} 回环超过 {cfg.get('max_loops', 2)} 次"
                    state["loops"][stage] = 0
        else:
            if stage not in state["completed"]:
                state["completed"].append(stage)
            if stage in entry_protocol.DEFECT_STAGES:
                entry_protocol.finish_investigation(state, receipt)
            elif cfg.get("terminal"):
                state["status"] = "awaiting-decision"
            else:
                following = cfg.get("next") or self.next_stage(flags, stage)
                if stage == "test-case-review" and defect_tracking.approve_replan(state):
                    following = "verification"
                if following is None:
                    state["status"] = "awaiting-decision"
                else:
                    state["stage"] = following
                if stage == "tech-design" and flags.get("tech_review") and review_cycle.enabled(state):
                    state["stage"] = state["review_cycle"]["design"]["queue"][0]
                if "mode" not in state and stage == "tech-design" and flags["tech_grade"] == "full":
                    pause_reason = "完整级技术方案需要人确认"
        usage = state.get("knowledge_usage", [])
        if (usage and usage[-1]["stage"] == stage and usage[-1]["attempt"] == receipt["attempt"]
                and usage[-1].get("needs_review")):
            pause_reason = "本阶段反馈必需知识有误，请核实影响并记录决定后再继续"
        if decisions and state["status"] == "running":
            pause_reason = pause_reason or "本阶段有需要人决定的事项"
        if pause_reason and state["status"] == "running":
            state["status"] = "paused"
            source = "loop"
            if usage and usage[-1].get("needs_review"):
                source = "knowledge"
            elif verdict == "needs-human" or decisions:
                source = "decision"
            elif stage == "verification" and state.get("quality", {}).get("blocked_fixes"):
                source = "dependency"
            state["pause"] = {"reason": pause_reason, "stage": stage, "decisions": decisions, "source": source,
                              "needs_answer": source in ("decision", "knowledge"), "since": now_text()}
        event = {"stage": stage, "result": verdict, "commit": receipt.get("commit"), "decisions": decisions}
        if (state.get("pause") or {}).get("needs_answer"):
            event["needs_answer"] = True
        if stage == "ux-design" and verdict == "pass" and ux_design.kind_for(state):
            review = receipt["design_review"]
            event["design_review"] = {k: review[k] for k in ("kind", "isolation")}
            if review["isolation"] == "degraded":
                event["design_review"]["limitation"] = review["limitation"]
            if "exploration" in review:
                event["design_review"]["selected"] = review["exploration"]["selected"]
        if review_return is not None:
            event["review_return"] = review_return
        if "dispatch_budget" in state and (review_return or (
                review_return is None and verdict == "fail" and not cfg.get("fail_continues"))):
            state["dispatch_budget"]["reworks"] += 1
        if receipt_protocol.structured(state) and verdict != "needs-human" and receipt.get("conclusions"):
            event["conclusions"] = receipt["conclusions"]
        self.append_history(state, event)
        if change_scope.enabled(state):
            knowledge_flow.archive(self.req_dir(rid), state, stage, receipt)
        self.schedule_confirmation(state)
        self.save_state(rid, state)
        return True, [], state

    def validate_receipt(self, rid, state, stage, cfg, receipt):
        if not isinstance(receipt, dict):
            return ["回执必须是 JSON 对象"]
        keys = ("stage", "attempt", "owner", "verdict", "artifacts", "skipped", "human_decisions", "blocking_issues")
        missing = [key for key in keys if key not in receipt]
        if missing:
            return [f"回执缺少字段：{', '.join(missing)}"]
        errors = []
        if type(receipt.get("revision", 0)) is not int or receipt.get("revision", 0) != state.get("revision", 0):
            errors.append("回执 revision 与当前修订版本不符")
        if receipt["stage"] != stage:
            errors.append(f"回执的 stage 是 {receipt['stage']}，应为 {stage}")
        if receipt["attempt"] != state["runs"][stage]:
            errors.append(f"回执的 attempt 是 {receipt['attempt']}，应为 {state['runs'][stage]}")
        if receipt["owner"] != cfg["owner"]:
            errors.append(f"回执的 owner 是 {receipt['owner']}，应为 {cfg['owner']}")
        if receipt["verdict"] not in VERDICTS:
            errors.append(f"verdict 必须是 {' / '.join(VERDICTS)} 之一")
        if not isinstance(receipt["skipped"], list) or any(
            not isinstance(item, dict) or not str(item.get("reason", "")).strip() for item in receipt["skipped"]
        ):
            errors.append("跳过的技能必须逐条写明理由")
        if not isinstance(receipt["human_decisions"], list) or not isinstance(receipt["blocking_issues"], list):
            errors.append("human_decisions 和 blocking_issues 必须是列表")
            return errors
        if not isinstance(receipt["artifacts"], list):
            errors.append("artifacts 必须是列表")
        if receipt["verdict"] == "needs-human":
            return errors
        if receipt_protocol.structured(state):
            codes = receipt.get("conclusions", {})
        else:
            codes, legacy_errors = receipt_protocol.legacy_results(self.req_dir(rid), cfg)
            errors.extend(legacy_errors)
        errors.extend(self.check_artifacts(rid, state, cfg, receipt))
        blocking_errors, must_fail = self.check_blocking(receipt["blocking_issues"], guarded=red_lines.active(state))
        errors.extend(blocking_errors)
        errors.extend(self.check_build(rid, state, cfg, receipt))
        errors.extend(self.check_clauses(rid, cfg, state))
        if stage == "test-case-review" and not errors:
            try:
                qa_evidence.check_plan(self.req_dir(rid), state)
                if "routing" in state and receipt["verdict"] == "pass":
                    entry_spec.check_intent(state, receipt)
                if change_scope.enabled(state):
                    case_catalog.validate_review(self.root, state, receipt)
                if receipt["verdict"] == "pass" and flow_policy.unbound(state):
                    raise ValueError("请先按 bind_test_scopes 把用户指定的测试限制关联到已规划的用例")
                quality_gates.check_review(self.req_dir(rid), state, receipt)
                defect_tracking.check_replan(state, receipt, review=True)
                if state["flags"].get("red_line_scope"):
                    red_line_review.scope(self.req_dir(rid), state, receipt)
            except (ValueError, OSError) as exc:
                errors.append(str(exc))
        test_statuses = set()
        evidence = None
        gate = self.evidence_gate(state, cfg)
        if stage == "release-gate" and receipt["verdict"] == "pass" and not gate and flow_policy.effective(state):
            errors.append("旧版流程无法核对测试限制的完成证据，不能放行")
        if gate and not errors:
            req = self.req_dir(rid)
            try:
                if gate == "plan":
                    if receipt["verdict"] == "pass":
                        clauses = (state["entry_clauses"] if "routing" in state else
                                   prd_clause_ids(section_text(read_text(req / "prd.md"), "9")))
                        state["evidence"]["plan"] = qa_evidence.plan(req, state, clauses)
                        change_scope.plan(state, receipt)
                        if change_scope.enabled(state):
                            case_catalog.plan(self.root, state, receipt)
                        if state.get("quality", {}).get("exceptions"):
                            missing = state["quality"]["exceptions"].keys() - {
                                case["id"] for case in state["evidence"]["plan"]["cases"]}
                            if missing:
                                raise ValueError(f"重新规划必须保留待核实用例 {sorted(missing)}")
                            defect_tracking.check_replan(state, receipt)
                        if state["flags"].get("quality_review"):
                            quality_tasks.plan(state, receipt)
                        if state["flags"].get("red_line_scope"):
                            state["evidence"]["plan"]["planner"] = quality_tasks.executor(receipt)
                else:
                    evidence = qa_evidence.validate(req, state, stage)
                    if stage == "verification":
                        change_scope.remember(state, evidence)
                    test_statuses = {case["status"] for case in evidence["cases"]}
                    if gate == "release" and receipt["verdict"] == "pass":
                        flow_reconcile.check_release(state)
                        performance_gate.check_release(req, state, evidence)
                        qa_evidence.check_required_criteria(state, evidence)
                        scopes = flow_policy.release_gaps(state, evidence)
                        if scopes:
                            raise ValueError(f"测试仍在延期或缺少本构建真机通过证据 {scopes}，不能放行")
                        if red_lines.active(state):
                            gaps = red_lines.release_gaps(state, evidence["cases"])
                            if gaps:
                                raise ValueError(f"P0 或必验决策缺少本构建通过证据 {gaps}，不得有条件放行")
            except (ValueError, OSError) as exc:
                errors.append(f"测试取证校验失败：{exc}")
        if "quality" in state and not errors:
            try:
                bugs = state["quality"]["defects"]
                coordinated = state["flags"].get("quality_review")
                if stage == "verification":
                    product_issues = state["quality"].pop("product_issues", [])
                    _, disputed = self.check_blocking(product_issues)
                    if disputed and not must_fail and not state.get("decision"):
                        raise ValueError("产品验收有未关闭的阻塞项，请登记缺陷，意见不一致时提交 needs-human 交负责人裁定")
                    if coordinated:
                        delivery = quality_tasks.board(req, state)
                    defect_tracking.verify(self.req_dir(rid), state, receipt, evidence, now_text(),
                                           delivery=delivery if coordinated else None)
                    if coordinated:
                        quality_tasks.finish(state, receipt, delivery, evidence)
                    must_fail = bool(defect_tracking.pending(bugs, "open", "reopened")
                                     or state["quality"].get("exceptions"))
                elif stage in ("fix", "implementation") and receipt["verdict"] == "pass":
                    defect_tracking.fixes(state, receipt, now_text())
                elif stage == "quality-review":
                    quality_tasks.review(req, state, receipt)
                    if state["flags"].get("red_line_checks"):
                        red_line_review.review(req, state, receipt, evidence)
                elif stage == "release-gate":
                    if (evidence and evidence.get("archive_gaps") and codes.get(qa_evidence.RELEASE) == "pass"):
                        raise ValueError("有已登记的旧计划附件缺失，不能建议无条件放行")
                    if any(state["quality"].get(k) for k in ("exceptions", "pending_findings", "red_line_gaps")):
                        raise ValueError("仍有未核实的失败用例或缺陷发现，不能放行")
                    if state["flags"].get("red_line_checks"):
                        red_line_review.release(req, state, receipt)
                    if coordinated and quality_tasks.check_release(req, state, receipt["verdict"]):
                        test_statuses.add("unverified")
                        if red_lines.current(state).get("red_lines") and receipt["verdict"] == "pass":
                            raise ValueError("红线版本存在未验证专项或隔离降级，不得放行")
                    waiting = defect_tracking.pending(bugs, "pending-retest")
                    disclosed = state["quality"].get("delivery", {}).get("pending_retests", [])
                    if (defect_tracking.pending(bugs, "open", "reopened") or
                            waiting and (receipt["verdict"] != "fail" or set(waiting) != set(disclosed))):
                        raise ValueError("仍有未消解的阻塞缺陷")
                    deferred = defect_tracking.pending(bugs, "deferred")
                    if deferred and receipt["verdict"] == "pass":
                        report = self.req_dir(rid) / qa_evidence.RELEASE
                        if codes.get(qa_evidence.RELEASE) == "pass":
                            raise ValueError("有延期 P1 时不能建议无条件放行")
                        if set(deferred) - set(re.findall(defect_tracking.ID, read_text(report))):
                            raise ValueError(f"准出报告需逐项说明延期 P1 {deferred}")
            except (ValueError, OSError) as exc:
                errors.append(str(exc))
        errors.extend(receipt_protocol.check_results(codes, receipt["verdict"], must_fail, test_statuses,
                                             tracked="quality" in state and stage == "verification"))
        # 规划回执的资产按本次解析的新计划校验，不能拿空计划或上轮用例号来比对。
        if not errors and stage == "test-planning":
            errors.extend(self.check_context(rid, state, cfg, receipt))
        if not errors:
            try:
                if "routing" in state:
                    if stage == "tech-design" and receipt["verdict"] == "pass":
                        entry_protocol.check_grade(state, receipt)
                    bug_reproduction.validate(self.req_dir(rid), state, receipt, self.git, now_text())
                change_scope.validate(state, self.git, receipt)
                motion_checks.validate(self.req_dir(rid), state, receipt)
                page_fidelity.validate(self.req_dir(rid), state, receipt, evidence)
            except (ValueError, OSError) as exc:
                errors.append(str(exc))
        if stage == "tech-design":
            if receipt.get("tech_grade") not in TECH_GRADES:
                errors.append("技术方案回执缺少 tech_grade（light、standard 或 full）")
            elif "mode" not in state and receipt["tech_grade"] == "full" and not receipt["human_decisions"]:
                errors.append("完整级方案必须列出需要人确认的决定")
        return errors

    def check_artifacts(self, rid, state, cfg, receipt):
        errors = []
        req = self.req_dir(rid)
        required = self.required_artifacts(cfg, state["flags"])
        if "documents" in state:
            if state["stage"] == "verification" and self.evidence_gate(state, cfg):
                required.extend(qa_evidence.reports(state))
            declared = receipt["artifacts"]
            if isinstance(declared, list):
                missing = [rel for rel in required if rel not in declared]
                if missing:
                    errors.append(f"本轮回执未列出交付物：{'、'.join(missing)}")
        for rel in required:
            path = req / rel
            if not path.is_file() or path.stat().st_size == 0:
                errors.append(f"缺少或为空：{rel}")
        if state["stage"] != "test-planning":
            errors.extend(self.check_context(rid, state, cfg, receipt))
        if cfg.get("isolation"):
            isolation = receipt.get("isolation")
            if isolation not in ISOLATION_VALUES:
                errors.append("需要隔离的阶段必须填写 isolation（isolated 或 degraded）")
            elif isolation == "degraded" and required:
                first = req / required[0]
                if first.is_file() and DEGRADED_NOTE not in read_text(first):
                    errors.append(f"隔离降级时，{required[0]} 顶部必须注明“{DEGRADED_NOTE}”")
        return errors

    def check_context(self, rid, state, cfg, receipt):
        """需要上下文包的阶段，确认已按固定的知识库版本组装。"""
        knowledge = self.knowledge_task(rid, state["stage"], cfg, state)
        if not knowledge:
            return []
        path = self.req_dir(rid) / knowledge["manifest"]
        if not path.is_file():
            return [f"缺少上下文包清单 {knowledge['manifest']}，派发前要运行 next 输出中的 knowledge.command"]
        try:
            manifest = load_json(path)
        except json.JSONDecodeError:
            return [f"{knowledge['manifest']} 不是合法 JSON"]
        if not isinstance(manifest, dict):
            return ["上下文清单应为 JSON 对象"]
        errors = knowledge_flow.check(self.req_dir(rid), knowledge, manifest, state, receipt)
        if not errors and manifest.get("delivered") and (self.root / ".git").exists():
            report = knowledge_flow.run(KB_SCRIPT, self.root, "impact", "--requirement", rid)
            if not report.get("ok"):
                errors.append("知识投递无法复核，请检查当前项目的来源与知识清单")
            elif any(issue.get("stage") == state["stage"] and issue.get("blocked")
                     for affected in report["affected"] for issue in affected["issues"]):
                errors.append("本阶段依据已到期或来源授权撤回，请重新组装上下文")
        return errors

    @staticmethod
    def check_blocking(issues, *, guarded=False):
        """返回 (错误列表, 是否存在必须判为 fail 的未关闭阻塞问题)。"""
        must_fail = False
        for issue in issues:
            if not isinstance(issue, dict) or issue.get("severity") not in SEVERITIES:
                return ["blocking_issues 的每项需要 severity（P0、P1 或 建议）"], False
            if guarded and issue["severity"] == "P0" and type(issue.get("open")) is not bool:
                return ["P0 必须明确填写布尔值 open，缺失状态不能视为已关闭"], False
            blocking_p1 = issue["severity"] == "P1" and issue.get("blocks_release")
            if issue.get("open") and (issue["severity"] == "P0" or blocking_p1):
                must_fail = True
        return [], must_fail

    def check_build(self, rid, state, cfg, receipt):
        """校验提交号本身，并确认声明的产物绑定了当前构建。"""
        errors = []
        build_ref = state["build_commit"]
        if cfg.get("commit_required"):
            commit = receipt.get("commit")
            if not isinstance(commit, str) or not COMMIT_PATTERN.fullmatch(commit):
                return ["回执缺少有效的小写提交号 commit"]
            if not self.git.commit_exists(commit):
                return [f"提交 {commit} 在仓库中不存在"]
            if cfg.get("commit_must_equal_build") and build_ref and commit != build_ref:
                errors.append(f"验证的提交 {commit} 与构建 {build_ref} 不一致")
            if cfg.get("commit_must_differ_from_build"):
                previous = [build_ref] + [item.get("commit") for item in state["history"]
                                          if item["stage"] in ("implementation", "fix")]
                if any(old and (old.startswith(commit) or commit.startswith(old)) for old in previous):
                    errors.append("修复必须产生新提交，不能复用之前的构建")
            if receipt["stage"] in ("implementation", "fix") and any(
                entry.get("previous_build") and (commit.startswith(entry["previous_build"])
                                                 or entry["previous_build"].startswith(commit))
                for entry in state["history"]
            ):
                errors.append("修订后不能使用已作废的构建，请提交新构建")
            build_ref = commit
        if build_ref:
            req = self.req_dir(rid)
            for rel in cfg.get("mention_build", []):
                path = req / rel
                if path.is_file() and build_ref[:7] not in read_text(path):
                    errors.append(f"{rel} 没有绑定构建 {build_ref[:7]}")
        return errors

    def check_clauses(self, rid, cfg, state=None):
        rule = cfg.get("clause_check")
        if not rule:
            return []
        req = self.req_dir(rid)
        path = req / rule["file"]
        if state and "routing" in state:
            ids = state["entry_clauses"]
            if not path.is_file() or not ids:
                return ["缺少本轮验收条款或核对报告"]
        else:
            prd_path = req / "prd.md"
            if not prd_path.is_file() or not path.is_file():
                return []
            ids = prd_clause_ids(section_text(read_text(prd_path), rule["prd_section"]))
        reported = {ref for line in read_text(path).splitlines() if RESULT_PATTERN.search(line)
                    for ref in quality_gates.CLAUSE_PATTERN.findall(line)}
        missing = [clause for clause in ids if clause not in reported]
        if missing:
            return [f"以下条款在 {rule['file']} 中没有通过、未通过或未验证的结果：{', '.join(missing)}"]
        return []

    @serialized
    def test_policy(self, rid, data):
        state = self.load_state(rid)
        try:
            before = len(state.get("test_policies", []))
            flow_policy.record(state, data, now_text())
            if len(state["test_policies"]) != before:
                for item in flow_support.in_flight(state):
                    flow_support.cancel(state, item, "测试范围已变更，请按新限制重新派发", now_text())
        except ValueError as exc:
            raise FlowError(str(exc)) from exc
        self.save_state(rid, state)

    @serialized
    def support(self, rid, data):
        state = self.load_state(rid)
        if isinstance(data, dict) and data.get("verdict") == "cancelled":
            task = next((item for item in flow_support.in_flight(state)
                         if item["task_id"] == data.get("task_id")), None)
            if state["status"] != "paused" or not task:
                raise FlowError("只能撤销暂停期间已领取的专项任务")
            try:
                flow_support.cancel(state, task, data.get("reason"), now_text(), confirmation=data)
            except ValueError as exc:
                raise FlowError(str(exc)) from exc
            self.save_state(rid, state)
            return state
        if isinstance(data, dict) and data.get("verdict") in ("running", "retry"):
            flow_budget.guard(state, now_text())
        action = self.route(rid, state, collecting=True)
        recovery = action.get("recovery", {})
        if not recovery or action.get("knowledge_alert") or not flow_policy.support_eligible(state, recovery):
            raise FlowError("当前没有可登记的独立检查或历史核对任务")
        if action.get("cancel_support"):
            raise FlowError("请先核对并撤销已失效的专项领取记录")
        try:
            if isinstance(data, dict) and data.get("step") == "reconcile":
                if not recovery.get("retry") and not any(t["step"] == "reconcile" for t in recovery["runnable"]):
                    raise ValueError("未派发历史核对任务")
                flow_reconcile.submit(self.req_dir(rid), state, data, now_text())
            else:
                flow_support.submit(self.req_dir(rid), state, recovery, data, now_text())
        except (ValueError, OSError) as exc:
            raise FlowError(str(exc)) from exc
        self.save_state(rid, state)
        return state

    @serialized
    def repair_batch(self, rid, data):
        state = self.load_state(rid)
        try:
            if isinstance(data, dict) and data.get("step") == "withdraw":
                flow_recovery.withdraw(state, data, now_text())
            else:
                action = self.route(rid, state, collecting=True)
                if action["action"] != "paused":
                    raise FlowError("候选修复要求主流程暂停且基线未变")
                self.check_handoff(state)
                if action.get("knowledge_alert"):
                    raise FlowError("请先核实知识变更")
                if not any(t["step"] in ("candidate", "review") for t in action["recovery"]["runnable"]):
                    raise FlowError("没有可提交的候选修复任务，请先检查 next.recovery")
                flow_recovery.submit(state, data, self.git, now_text())
        except ValueError as exc:
            raise FlowError(str(exc)) from exc
        self.save_state(rid, state)
        return state

    @serialized
    def pause(self, rid, reason, *, interrupted=False, approver=None, scope=None, auto=False, waiting=False):
        if waiting:
            if (interrupted or auto or approver is not None or scope is not None
                    or not quality_gates.specific(reason) or flow_intake.PRIVATE.search(reason)):
                raise FlowError("--waiting 只与脱敏的 --reason 同用，缺少授权须另用 --approver 和 --scope")
            state = self.load_state(rid)
            request = dict(kind="entry-answer", stage="entry", reason=reason.strip())
            if state["status"] == "paused" and all((state["pause"] or {}).get(k) == v for k, v in request.items()):
                return state
            if state["status"] != "preparing" or state["stage"] != "entry" or state.get("needs_routing"):
                raise FlowError("仅在已准备的入口等待答复时使用 --waiting")
            state.update(status="paused", pause=dict(request, source="confirmation", needs_answer=True,
                                                     decisions=[], since=now_text()))
            self.append_history(state, dict(request, result="waiting"))
            self.save_state(rid, state)
            return state
        if approver is not None or scope is not None:
            if interrupted or any(not quality_gates.specific(s) or flow_intake.PRIVATE.search(s)
                                  for s in (approver, scope, reason)):
                raise FlowError("请分别提供脱敏的 --approver、--scope 和 --reason，不能与 --interrupted 同用")
            if self.state_path(rid).exists():
                state = self.load_state(rid)
                if auto and state.get("mode") != "auto":
                    raise FlowError("不能用 --auto 修改已固定的半自动模式")
            else:
                state = self.initial_state(rid, auto)
                if "entry_version" in self.config:
                    state["needs_routing"] = True
            request = dict(kind="authorization", stage="entry", approver=approver.strip(),
                           scope=scope.strip(), reason=reason.strip())
            if state["status"] == "paused" and all((state["pause"] or {}).get(k) == v for k, v in request.items()):
                return state
            if state["status"] != "preparing" or state["stage"] != "entry":
                raise FlowError("只能在入口准备时登记缺少授权，已有暂停请核对 next")
            state.update(status="paused", pause=dict(request, source="authorization", needs_answer=True,
                                                     decisions=[], since=now_text()))
            state.pop("authorization", None)
            self.append_history(state, dict(request, result="paused", before_routing=bool(state.get("needs_routing"))))
            self.save_state(rid, state)
            return state
        if auto:
            raise FlowError("--auto 仅用于登记新单的授权暂停")
        state = self.load_state(rid)
        if state["status"] != "running":
            raise FlowError(f"当前状态为 {state['status']}，不能暂停")
        state["status"] = "paused"
        state["pause"] = {"reason": reason, "stage": state["stage"], "decisions": [], "since": now_text(),
                          "manual": True}
        if interrupted:
            if not reason.strip():
                raise FlowError("请记录原进程已停止的依据")
            state["pause"].update(manual=False, source="interrupted", needs_answer=False)
        self.append_history(state, {"stage": state["stage"], "result": "paused", "reason": reason,
                                    **({"source": "interrupted"} if interrupted else {})})
        self.save_state(rid, state)
        return state

    @serialized
    def resume(self, rid, decision_text, confirm=None):
        state = self.load_state(rid)
        if state["status"] != "paused":
            raise FlowError(f"当前状态为 {state['status']}，没有需要恢复的暂停")
        pause = state["pause"] or {}
        if pause.get("kind") == "entry-answer":
            answer = decision_text.strip()
            if (confirm != "entry-answer" or state["stage"] != "entry" or not quality_gates.specific(answer)
                    or flow_intake.PRIVATE.search(answer)):
                raise FlowError("请用 --confirm entry-answer --decision 提交一行脱敏答复")
            # 仅恢复准备，不写授权、画像生效或阶段确认。
            state.update(status="preparing", pause=None)
            self.append_history(state, dict(stage="entry", result="resumed", kind="entry-answer",
                                            actor="human", has_decision=True, answer=answer))
            self.save_state(rid, state)
            return state
        if pause.get("kind") == "authorization":
            if confirm != "authorization" or state["stage"] != "entry":
                raise FlowError("授权暂停须由原授权人确认原范围，使用 --confirm authorization --decision")
            try:
                grant = receipt_protocol.parse(decision_text.encode("utf-8"))
            except ValueError as exc:
                raise FlowError("请提交包含 approver、scope、approved、evidence 的授权 JSON") from exc
            if (not isinstance(grant, dict) or set(grant) != {"approver", "scope", "approved", "evidence"}
                    or grant["approved"] is not True or grant["approver"] != pause["approver"]
                    or grant["scope"] != pause["scope"] or not quality_gates.specific(grant["evidence"])
                    or flow_intake.PRIVATE.search(grant["evidence"])):
                raise FlowError("授权人、范围须与暂停记录一致，且须有 approved=true 和脱敏的明确授权依据 evidence")
            state.update(status="preparing", pause=None, authorization=dict(grant, revision=state["revision"]))
            self.append_history(state, dict(stage="entry", result="resumed", kind="authorization",
                                            actor="human", has_decision=True, authorization=state["authorization"]))
            self.save_state(rid, state)
            return state
        if flow_support.in_flight(state):
            raise FlowError("仍有专项检查在执行，请收齐结果或说明原因撤销任务后恢复")
        if flow_policy.support_eligible(state, flow_recovery.recovery(state)):
            audit = flow_reconcile.task(self.req_dir(rid), state)
            if audit and not audit.get("retry_only"):
                raise FlowError("请先登记旧版验证失败的核对结果，保留阻塞范围后再恢复")
            record = state["quality"].get("reconciliation", {})
            if audit and (not record.get("issues") or "required_cases" not in record):
                raise FlowError("旧回执尚不能确定阻塞范围，请找回原件并按 recovery.retry 补核后恢复")
        stage = pause.get("stage")
        kind = pause.get("kind")
        human = kind or pause.get("needs_answer") or pause.get("decisions") or pause.get("manual")
        decision_text = decision_text.strip()
        batches = state.get("quality", {}).get("candidate_repairs", [])
        if batches and "review" not in batches[-1]:
            raise FlowError("候选修复尚未独立评审，请提交评审结果或按 next.withdraw_candidate 撤回")
        if flow_recovery.pause_source(state) == "loop" and not decision_text:
            raise FlowError("回环超限，请记录新证据或不同的修法后再恢复")
        if pause.get("source") == "interrupted" and not decision_text:
            raise FlowError("请记录原进程、设备、构建与已归档证据的核对结果和续跑范围")
        if (state["stage"] == "fix" and state.get("quality", {}).get("blocked_fixes") and not decision_text):
            raise FlowError("请记录依赖已解除的证据或新处理范围")
        if kind != confirm or ((kind or pause.get("needs_answer") or pause.get("decisions")) and not decision_text):
            raise FlowError("确认类型不符或缺少决定记录，请核对 pause.kind 并提供非空 --decision")
        if kind:
            self.check_baselines(state)
        if kind == "style":
            state["flags"]["design"]["style"] = decision_text
        elif kind:
            baseline = state["baselines"][kind]
            state["confirmations"][kind] = {
                **{k: baseline[k] for k in ("record", "snapshot") if k in baseline},
                "at": now_text(), "decision": decision_text,
            }
        elif decision_text and human:
            state["decision"] = decision_text
        if stage and pause.get("source") not in ("format", "interrupted"):
            state["attempts"][stage] = 0
            if review_cycle.enabled(state) and state["stage"] == "tech-design" and state["review_cycle"].get("design"):
                # 普通暂停不能重置同一需求修订的返工次数。
                if state["loops"].get("tech-design", 0) > self.stages["tech-design"]["max_loops"]:
                    state["loops"]["tech-design"] = 0
            else:
                state["loops"][stage] = 0
        if decision_text:
            path = self.flow_dir(rid) / DECISIONS_NAME
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("a", encoding="utf-8") as handle:
                label = "" if human else "（自动恢复，不构成授权）"
                handle.write(f"\n## {now_text()} {kind or stage}{label}\n\n{decision_text}\n")
        state["status"] = "running"
        state["pause"] = None
        self.append_history(state, {"stage": stage, "result": "resumed", "kind": kind,
                                    "actor": "human" if human else "auto", "has_decision": bool(decision_text)})
        self.schedule_confirmation(state)
        self.save_state(rid, state)
        return state

    @serialized
    def revise(self, rid, target, reason, *, refresh_knowledge=False, design_input=None, visual_source=None,
               style=None, routing_data=None, expected_revision=None):
        """默认保留知识版本。人明确要求更新时只能从需求确认开始重新走流程。"""
        state = self.load_state(rid)
        if (state.get("pause") or {}).get("kind") == "authorization":
            raise FlowError("缺少授权时不得用修订代替确认")
        if (state.get("pause") or {}).get("kind") == "entry-answer":
            raise FlowError("入口等待答复，先按原问题恢复准备再修订")
        if target == "requirements":
            state.pop("authorization", None)
        if live_quality.busy(state):
            raise FlowError("请先核对实时发现并完成或撤销在办候选修复，再修订")
        if change_scope.enabled(state) and qa_evidence.interrupted(
                self.req_dir(rid) / qa_evidence.ROOT, state.get("evidence", {}).get("runs", {})):
            raise FlowError("有在途或中断的取证，请先收齐或恢复原件再修订")
        route = state.get("routing")
        updated = None
        if routing_data is not None:
            if not route or target != "requirements":
                raise FlowError("只有新入口的 requirements 修订可提交分流依据")
            updated = entry_protocol.build(self.root, self.req_dir(rid), self.git, routing_data)
            entry_protocol.revise(state, updated, expected_revision)
        if route and target == "ux" and not state["flags"]["needs_ux_design"]:
            raise FlowError("原任务未做 UX 设计，请先修订需求并补交界面依据")
        if route and target == "requirements" and updated is None:
            if state["quality"].get("reproduction") or state.get("routing_revision"):
                raise FlowError("已确认的独立缺陷不得清除，产品改判须提供 --routing 和 --revision")
            if state["status"] == "preparing":
                raise FlowError("准备期纠正分流请提供 --routing 和 --revision")
        preparing = updated is not None and state["status"] == "preparing"
        if "mode" not in state or (state["status"] not in ("paused", "running") and not preparing):
            raise FlowError("只能修订未结束的双模式流程")
        if state["pause"] and not state["pause"].get("kind"):
            recovery = flow_recovery.recovery(state)
            if not (target in ("requirements", "ux") and recovery["source"] == "loop"
                    and flow_policy.support_eligible(state, recovery)):
                raise FlowError("请先处理当前异常或授权暂停")
            if flow_support.in_flight(state):
                raise FlowError("请先收齐或撤销在办专项，避免把旧版结果交到新版本")
            if flow_reconcile.task(self.req_dir(rid), state):
                raise FlowError("请先核实旧版失败回执，保留未关闭的缺陷后再修订")
            batches = state["quality"].get("candidate_repairs", [])
            if batches and "review" not in batches[-1]:
                raise FlowError("请先完成候选修复的独立评审或撤回候选")
        if state.get("quality", {}).get("pending_findings"):
            raise FlowError("先补交验证失败回执，将待核实发现登记为正式缺陷。用例歧义填 case_exceptions")
        if target not in ("requirements", "ux", "tech") or not reason.strip():
            raise FlowError("必须指定修订对象和原因")
        changes = self.material_changes(state)
        changed = self.change_target(changes)
        if target == "tech" and ("tech-design" not in state["completed"] or changed in ("requirements", "ux")):
            raise FlowError("请先完成上游确认和首轮技术方案")
        if target == "ux" and (not state["flags"]["has_ui"] or
                               (state["mode"] == "semi" and "requirements" not in state["confirmations"]) or
                               changed == "requirements"):
            raise FlowError("请先完成需求确认，且需求必须包含用户界面")
        if target == "ux":
            revise_design(self.req_dir(rid), state, design_input, visual_source, style)
        elif any(v is not None for v in (design_input, visual_source, style)):
            raise FlowError("修订时只有 ux 目标可以登记设计来源和风格")
        state["impact"] = self.impact(state, target, changes)
        if updated and updated["ui_scope"] == "none" and state.get("ux_conditions", {}).get("items"):
            # 新版不再派发走查，须在切换范围前逐项排除，避免旧条件无处复核或静默丢失。
            review = updated["facts"].get("reassessment", {})
            prior = {row["sha256"] for row in route["basis"]}
            source = next((row for row in updated["basis"] if row["source"] == review.get("source")
                           and row["sha256"] not in prior and row["origin"] == "task"), None)
            items = state["ux_conditions"]["items"]
            if (not source or review.get("revision") != state["revision"]
                    or review.get("owner") != entry_protocol.prepare_action(state)["owner"]
                    or not all(re.search(rf"(?<![\w-]){re.escape(key)}(?![\w-])", source["finding"], re.ASCII)
                               for key in items)):
                raise FlowError(f"移除界面前须在 reassessment 新依据的 finding 逐项说明不再适用的体验条件 {sorted(items)}")
            state["impact"]["excluded_ux"] = {"previous": state.pop("ux_conditions"), "review": source}
        if upgrade := entry_protocol.expansion(state, self.git):
            if target != upgrade["target"] or (target == "requirements" and (not updated or not updated["level"] or
                    routing.LEVELS.index(updated["level"]) < routing.LEVELS.index(upgrade["suggested_level"]))):
                raise FlowError(f"实际影响已扩大，请修订 {upgrade['target']} 并补齐依据。{upgrade['reason']}")
            if target == "tech":
                state["tech_minimum"] = upgrade["minimum_tech_grade"]
            state["impact"].update(upgrade=upgrade)
        if state.get("pause") and not state["pause"].get("kind"):
            state["impact"]["prior_pause"] = state["pause"]
        if refresh_knowledge:
            if target != "requirements":
                raise FlowError("更换知识版本必须从需求修订开始")
            blocks, _ = self.project_checks()
            if blocks:
                raise FlowError("、".join(blocks))
            new = self.git.last_commit(KNOWLEDGE_DIR)
            state["impact"].update(previous_knowledge_commit=state.get("knowledge_commit"), knowledge_commit=new)
            state["knowledge_commit"] = new
        prior = list(state["completed"])
        metadata = {}
        if updated is not None:
            metadata["previous_routing"] = state["routing"]
            metadata.update(entry_protocol.bind(state, updated))
        self.append_history(state, {
            **metadata, "stage": state["stage"], "result": "revised", "reason": reason, **state["impact"],
            "revision": state["revision"], "previous_build": state["build_commit"],
            "confirmations": state["confirmations"].copy(),
        })
        state.pop("feedback", None)
        state.pop("decision", None)
        state.update(revision=state["revision"] + 1, revision_reason=reason, completed=[], attempts={}, loops={},
                     pause=None, build_commit=None)
        if "engineering" in state:
            state["engineering"].pop("results", None)
            state["engineering"].pop("slice_plan", None)
            state["engineering"].pop("slice_registration", None)
            if slice_plan.enabled(state):
                state["engineering"]["slice_base"] = self.git.head_commit()
        if "evidence" in state:
            state["evidence"].pop("plan", None)
        if "quality" in state:
            defect_tracking.revise(state, reason, now_text())
            state["quality"].pop("recheck", None)
            state["quality"].pop("delivery", None)
            state["quality"].pop("product_issues", None)
        state["flags"]["tech_grade"] = None
        state["flags"].pop("tech_review", None)
        state["flags"].pop("red_line_checks", None)
        if red_lines.active(state):
            state["design_guards"].pop("executors", None)
        if review_cycle.enabled(state):
            review_cycle.reset(state)
        state["baselines"].pop("tech", None)
        state.pop("page_reviews", None)
        for key in ("delta", "impact_map", "delivery_risk", "qa_anchor", "page_bank", "motion_bank", "reuse",
                    "regression_cases", "case_change_review", "case_assets"):
            state.pop(key, None)
        if target != "tech":
            state["flags"].pop("motion_ids", None)
            state["flags"].pop("page_refs", None)
        if target == "requirements":
            state["flags"].pop("page_ids", None)
        if target == "tech":
            retained = [s for s in prior if s in (*entry_protocol.DEFECT_STAGES, "ux-design")]
            state.update(status="running", stage="tech-design", completed=retained)
        elif target == "requirements":
            if route:
                state["flags"] = entry_protocol.flags(state["routing"])
                for key in ("entry_clauses", "entry_criteria", "slice_dependencies", "start_options", "scope_inputs"):
                    state.pop(key, None)
                # 同类任务升档仍须核对导致升档的首个提交，不能把它变成新的起点。
                if updated and (route["kind"] != updated["kind"] or updated["kind"] == "bug"):
                    state.pop("delivery_base", None)
            state.update(status="preparing", stage="entry", confirmations={}, baselines={},
                         entry_revision=state["revision"])
        else:
            state["confirmations"].pop("ux", None)
            state["baselines"].pop("ux", None)
            self.capture_baseline(state, "sources")
            state.update(status="running", stage="ux-design")
            self.schedule_confirmation(state)
        self.save_state(rid, state)
        return state

    @serialized
    def abort(self, rid, reason):
        state = self.load_state(rid)
        if state["status"] in ("aborted", "awaiting-decision", "no-change"):
            raise FlowError(f"当前状态为 {state['status']}，不能终止")
        state["status"] = "aborted"
        state["pause"] = {"reason": reason, "stage": state["stage"], "decisions": [], "since": now_text()}
        self.append_history(state, {"stage": state["stage"], "result": "aborted", "reason": reason})
        self.save_state(rid, state)
        return state

    def document_history(self, rid, path=None):
        documents = self.load_state(rid).get("documents")
        if not documents:
            raise FlowError("旧流程请查询 flow/baselines/ 和原有回执")
        return [r for r in documents["records"] if path is None or path in r["files"]]

    def restore(self, rid, number, output, path=None):
        documents = self.load_state(rid).get("documents")
        if not documents:
            raise FlowError("旧流程请从 flow/baselines/ 恢复")
        try:
            return document_history.restore(self.req_dir(rid), self.git, documents, number, output, path)
        except document_history.HistoryError as exc:
            raise FlowError(str(exc)) from exc

    def report_receipts(self, rid):
        """被拒绝的坏回执已在 history 中留痕，不应导致之后的报告不可读。"""
        for path in sorted((self.flow_dir(rid) / "receipts").glob("*.json")):
            try:
                receipt = load_json(path)
            except (json.JSONDecodeError, UnicodeError):
                continue
            if isinstance(receipt, dict) and all(
                isinstance(receipt.get(key), list) and all(isinstance(x, dict) for x in receipt[key])
                for key in ("skipped", "blocking_issues")
            ):
                yield receipt

    @serialized
    def feedback(self, rid, data):
        state = self.load_state(rid)
        if state["status"] != "awaiting-decision" or "delivery" not in state.get("quality", {}):
            raise FlowError("只接受已完成质量交付验收的需求反馈")
        try:
            quality_feedback.append(state, data, state["quality"]["delivery"]["cases"], now_text())
        except ValueError as exc:
            raise FlowError(str(exc)) from exc
        self.save_state(rid, state)
        return quality_feedback.summary(state)

    def metrics(self, rid):
        return flow_reporting.metrics(self.load_state(rid), self.report_receipts(rid), now=now_text())

    def current_documents(self, state):
        """从当前基线和有效阶段选取文件。旧稿仍在磁盘时也不会列入清单。"""
        req = self.req_dir(state["requirement_id"])
        changes = self.material_changes(state)
        if changes:
            return ["需先核对变更：" + "、".join(sorted(changes))]
        files = {}
        for baseline in state["baselines"].values():
            files.update(baseline["hashes"])
        files.update({path: digest for path, (digest, _) in self.stage_versions(state).items()})
        lines = []
        for path, digest in files.items():
            note = "" if fingerprint(req / path) == digest else "（已变化或丢失，需核对）"
            lines.append(f"- {path}{note}")
        return lines or ["尚未登记交付物"]

    def report(self, rid):
        state = self.load_state(rid)
        documents = self.current_documents(state) if "documents" in state else []
        progress = self.progress(state, self.route(rid, state, preview=True))
        summary = flow_reporting.report(state, list(self.report_receipts(rid)), documents,
                                        self.flow_dir(rid) / DECISIONS_NAME, now=now_text(),
                                        include_totals="runtime" not in progress)
        return flow_reporting.progress_markdown(progress) + "\n\n" + summary


def print_json(data):
    print(json.dumps(data, ensure_ascii=False, indent=2))


def build_parser():
    parser = argparse.ArgumentParser(prog="flow.py", description="需求自动工作流的状态与门禁")
    parser.add_argument("--root", type=Path, default=None, help="业务工程根目录（默认当前工作目录）")
    sub = parser.add_subparsers(dest="command", required=True)

    live_quality.register(sub)
    triage = sub.add_parser("triage", help="只读核对在途任务、缺陷或需求等级，不写状态")
    triage.add_argument("--file", type=Path, required=True)
    triage.add_argument("--requirement", help="已选定工作目录时核对 sources/ 中的依据")
    cases = sub.add_parser("cases", help="检查或同步本项目的测试资产")
    cases.add_argument("operation", choices=("status", "sync"))
    cases.add_argument("--dry-run", action="store_true", help="只预览，不写入用例库")
    to_auto = sub.add_parser("switch-auto", help="按用户本次明确指令将原需求切换为全自动")
    to_auto.add_argument("requirement")
    module = sub.add_parser("module-check", help="提交高风险模块的隔离反例检查")
    module.add_argument("requirement")
    module.add_argument("--file", type=Path, required=True)
    preflight = sub.add_parser("preflight", help="只读检查知识库、测试环境和工程基线，列出阻断项与提示项")
    preflight.add_argument("requirement", nargs="?", help="任务标识，给出时同时检查对应的入口材料")
    preflight.add_argument("--ui", action="store_true", default=None, help="核对有界面任务，新单默认沿用已登记界面范围")
    preflight.add_argument("--auto", action="store_true", help="已有状态时沿用原模式")

    workspace = sub.add_parser("workspace", help="在 prepare 前按指定基准新建需求分支或独立工作树")
    workspace.add_argument("requirement")
    workspace.add_argument("--base", default="HEAD", help="本地基准分支，默认 HEAD")
    workspace.add_argument("--worktree", action="store_true", help="在仓库旁创建独立工作树")

    check = sub.add_parser("engineering-check", help="从待提测提交的独立副本执行并归档一项工程检查")
    check.add_argument("requirement")
    check.add_argument("--kind", required=True, choices=engineering_evidence.REQUIRED + engineering_evidence.OPTIONAL)
    check.add_argument("--environment", required=True)
    check.add_argument("argv", nargs="+", help="用 -- 分隔后显式传入与设计一致的命令和参数")

    prepare = sub.add_parser("prepare", help="核实单项分流依据，保存入口路径和模式")
    prepare.add_argument("requirement")
    prepare.add_argument("--auto", action="store_true", help="启用全自动模式，默认半自动")
    checkpoint = sub.add_parser("checkpoint", help="核对整单预算或失联任务，保存脱敏依据和续办范围")
    checkpoint.add_argument("requirement")
    checkpoint.add_argument("--file", required=True, type=Path, help="含 next.budget.token 的 JSON 决定")
    heartbeat = sub.add_parser("heartbeat", help="仅在确认当前阶段仍在工作时更新最近活动")
    heartbeat.add_argument("requirement")
    heartbeat.add_argument("--token", required=True, help="最近一次 next.budget.token")

    intake = sub.add_parser("intake", help="记录本需求的范围或授权摘要，不代替流程确认")
    intake.add_argument("requirement")
    intake.add_argument("--key", required=True, choices=flow_intake.KEYS)
    intake.add_argument("--decision", type=Path, required=True, help="一行脱敏 UTF-8 决定摘要")
    intake.add_argument("--actor", choices=("human", "auto"), default="human")

    batch = sub.add_parser("repair-batch", help="技术阻塞期间记录独立候选修复或评审，不放行或关单")
    batch.add_argument("requirement")
    batch.add_argument("--file", required=True, type=Path, help="按 next.recovery.runnable 提交 JSON")

    for name, description in (("support", "登记历史 QA 核对或暂停期间的独立检查"),
                              ("test-policy", "保存按范围生效的测试延期、真机限制或解除决定")):
        command = sub.add_parser(name, help=description)
        command.add_argument("requirement")
        command.add_argument("--file", required=True, type=Path, help="UTF-8 JSON，见 docs/design/paused-work.md")

    start = sub.add_parser("start", help="执行入口门禁并创建流程状态")
    for entry in (prepare, start):
        entry.add_argument("--budget-minutes", type=int, help="按用户明确约定设置新任务的派发预算，单位为分钟")
    for entry in (workspace, prepare, preflight, start):
        entry.add_argument("--app-name", action="append", default=[], help="核对新需求名时排除的应用名，可重复指定")
    start.add_argument("requirement")
    ui = start.add_mutually_exclusive_group(required=True)
    ui.add_argument("--ui", action="store_true", help="需求有用户可见界面")
    ui.add_argument("--no-ui", action="store_true", help="需求没有用户可见界面")
    start.add_argument("--existing-code", action="store_true", help="改动已有代码")
    start.add_argument("--auto", action="store_true", help="启用全自动模式，默认沿用 prepare 或半自动")
    start.add_argument("--project", choices=PROJECTS, help="设计依据使用新项目或存量项目，省略时根据 --existing-code 推断")
    start.add_argument("--design-input", choices=DESIGN_INPUTS, help="正式稿覆盖范围，参考图不算正式稿")
    start.add_argument("--style", help="已有的风格偏好或自由发挥授权")
    start.add_argument(
        "--visual-source",
        choices=VISUAL_SOURCES,
        default=None,
        help="视觉来源（仅 --ui 时有效）：h5（AI 出 H5 视觉稿与规格，默认）、external（设计师已有稿件或用外部工具，仅出规格）、skip（纯文案等无需视觉设计）",
    )

    for name, help_text in (("next", "输出下一阶段"), ("status", "输出当前状态"), ("report", "输出流程汇总"), ("metrics", "输出需求指标（JSON）")):
        sub.add_parser(name, help=help_text).add_argument("requirement")

    history = sub.add_parser("history", help="查看文档历史及记录编号")
    history.add_argument("requirement")
    history.add_argument("--path", help="按需求内的文件路径筛选")
    artifacts = sub.add_parser("artifacts", help="只读盘点需求产物，按需保护 Git 原始字节或导出本机去重存档")
    artifacts.add_argument("requirement")
    action = artifacts.add_mutually_exclusive_group()
    action.add_argument("--protect", action="store_true", help="仅在本需求目录创建 Git 规则，不改索引")
    action.add_argument("--archive", type=Path, help="另存为项目目录外的新归档文件")
    action.add_argument("--restore", type=Path, help="从本机归档校验并还原原始文件")
    artifacts.add_argument("--output", type=Path, help="还原到项目目录外的新目录")
    restore = sub.add_parser("restore", help="校验并导出历史文件到需求目录外的新目录")
    restore.add_argument("requirement")
    restore.add_argument("record", type=int, help="history 中的记录编号")
    restore.add_argument("--output", type=Path, required=True, help="尚不存在的目录")
    restore.add_argument("--path", help="只导出记录中的一个文件")

    complete = sub.add_parser("complete", help="校验当前阶段的回执和产物并推进")
    complete.add_argument("requirement")
    complete.add_argument("stage")
    complete.add_argument("--revision", type=int, help="与 --attempt 一起指定派发修订号，支持安全重试")
    complete.add_argument("--attempt", type=int, help="next 返回的本阶段轮次")

    trace = sub.add_parser("trace", help="按条款与文件查询工程证据，或在交回前预检行为切片")
    trace.add_argument("requirement")
    mode = trace.add_mutually_exclusive_group()
    mode.add_argument("--plan", type=Path, help="编码前预检预计条款、路径与反例")
    mode.add_argument("--register", type=Path, help="校验并登记本轮切片和测试，取证前执行")
    mode.add_argument("--reuse", action="store_true", help="按当前提交查看实测、可复用记录和重跑原因")
    mode.add_argument("--check", type=Path, help="提交后按 Git 差异和 TDD 日志预检回执")
    page = sub.add_parser("page-check", help="预检当前工程提交的单页实测记录，不推进流程")
    page.add_argument("requirement")
    page.add_argument("page")
    page.add_argument("--file", type=Path, required=True, help="该页 page_checks 内的单个实测对象")

    collect = sub.add_parser("evidence", help="执行单条测试或导入本次执行的原始证据")
    collect.add_argument("requirement")
    collect.add_argument("case", help="规划中的用例编号，如 TC-01")
    collect.add_argument("--build", required=True, help="被测构建对应的提交号")
    collect.add_argument("--environment", required=True, help="设备、系统、配置和数据条件")
    collect.add_argument("--summary", required=True, help="检查内容、实际观察或未验证的原因")
    collect.add_argument("--wait-for", choices=retest_conditions.CHOICES,
                         help="仅未执行时登记补测条件，限 --status unverified 且无附件")
    collect.add_argument("--readback", type=Path, help="回读结果 JSON，含 expected 和 actual")
    collect.add_argument("--screenshot", type=Path, action="append", help="PNG/JPEG 截图，可多次指定")
    collect.add_argument("--recording", type=Path, action="append", help="MP4/WebM 录屏，可多次指定")
    collect.add_argument("--log", type=Path, help="手动导入的原始执行日志")
    collect.add_argument("--android", help="指定设备序列号或 auto。搭配 --ui-plan 或 --package 时默认真机优先")
    collect.add_argument("--package", help="Android 命令测试的前台应用包名，默认自动选机")
    collect.add_argument("--ui-plan", type=Path, help="获准的 Android 操作计划 JSON，先选工具再执行，--exec 只作回读")
    collect.add_argument("--artemis", type=Path, help="本次批准使用的 Artemis CLI 绝对路径")
    collect.add_argument("--artemis-version", help="获准的 Artemis 源码提交号")
    collect.add_argument("--allow-model", action="store_true", help="已批准 Artemis 处理本次任务和设备画面")
    collect.add_argument("--record", action="store_true", help="为 Android 测试录屏")
    collect.add_argument("--timeout", type=int, default=300, help="命令超时秒数")
    source = collect.add_mutually_exclusive_group()
    source.add_argument("--status", choices=("passed", "failed", "unverified"), help="导入执行判定")
    source.add_argument("--exec", dest="test_command", nargs=argparse.REMAINDER,
                        help="末尾指定测试程序和参数，自动采集日志与退出码")
    retests = sub.add_parser("retests", help="查询补测台账并核对当前环境")
    retests.add_argument("requirement")
    retests.add_argument("--resume", action="store_true", help="在阶段交接时返回同构建验证，重新验收与准出")
    retests.add_argument("--confirm-ready", action="append", default=[], metavar="TC-ID",
                         help="确认指定用例的等待条件已恢复，须与 --resume 同用，可重复")
    retests.add_argument("--supplement", action="append", default=[], metavar="TC-ID",
                         help="只补交已执行用例的原件，须与 --resume 同用，可重复")
    report = sub.add_parser("evidence-report", help="校验原件并重建证据清单、判定表和离线报告")
    report.add_argument("requirement")
    report.add_argument("--recover", action="store_true", help="保留中断的原件并登记为未验证或失败")
    report.add_argument("--archive-loss", type=Path, help="按独立重验记录登记已作废轮次的附件缺失")

    feedback = sub.add_parser("quality-feedback", help="登记已核实的上线反馈快照，保留历史，不改变放行决定")
    feedback.add_argument("requirement")
    feedback.add_argument("--file", type=Path, required=True)

    pause = sub.add_parser("pause", help="暂停流程")
    pause.add_argument("requirement")
    pause.add_argument("--reason", required=True)
    pause.add_argument("--approver", help="入口缺少许可时指定必须确认的授权人")
    pause.add_argument("--scope", help="须与 --approver 同用，记录待授权的具体操作和范围")
    pause.add_argument("--auto", action="store_true", help="新单在入口等待授权，获准后按自动模式准备")
    pause.add_argument("--interrupted", action="store_true", help="已核实执行中断，按原阶段保留证据")
    pause.add_argument("--waiting", action="store_true", help="准备期暂停等待答复，不能代替专项授权")

    resume = sub.add_parser("resume", help="人确认后恢复流程")
    resume.add_argument("requirement")
    resume.add_argument("--decision", type=Path, help="非空 UTF-8 决定记录文件")
    resume.add_argument("--confirm", choices=("requirements", "style", "ux", "authorization", "entry-answer"),
                        help="按 pause.kind 答复。authorization 提交 approver、scope、approved、evidence 四项 JSON")

    revise = sub.add_parser("revise", help="修订需求、体验设计或技术方案，撤销受影响的确认")
    for command in (prepare, preflight, start, revise):
        command.add_argument("--routing", type=Path, help="入口事实 JSON。首次建单必填，旧单不补录")
    revise.add_argument("--revision", type=int, help="重新分流时指定当前修订号")
    revise.add_argument("requirement")
    revise.add_argument("target", choices=("requirements", "ux", "tech"))
    revise.add_argument("--reason", required=True)
    revise.add_argument("--refresh-knowledge", action="store_true", help="经负责人决定更换知识版本，仅限 requirements")
    revise.add_argument("--design-input", choices=DESIGN_INPUTS, help="仅 ux，更新正式稿覆盖范围，none 表示撤回")
    revise.add_argument("--visual-source", choices=VISUAL_SOURCES, help="仅 ux，更新视觉来源")
    revise.add_argument("--style", help="仅 ux，更新风格偏好")

    abort = sub.add_parser("abort", help="人工终止流程")
    abort.add_argument("requirement")
    abort.add_argument("--reason", required=True)
    for command in ("prepare", "start", "next", "complete", "live-qa", "module-check"):
        sub.choices[command].add_argument("--brief", action="store_true", help="精简派发显示，保留门禁和待办")
    return parser


def dispatch(flow, args):
    def show_next(**result):
        action = flow.next_action(args.requirement)
        if getattr(args, "brief", False):
            action = flow_reporting.brief_action(action)
            data = dict(result, next=action) if result else action
            print(json.dumps(data, ensure_ascii=False, separators=(",", ":")))
        else:
            print_json(dict(result, next=action) if result else action)

    if args.command == "triage":
        if args.requirement:
            flow.check_id(args.requirement)
        req = flow.req_dir(args.requirement) if args.requirement else None
        print_json(routing.triage(flow.root, receipt_protocol.read_receipt(args.file), req=req, git=flow.git))
        return 0
    routing_data = receipt_protocol.read_receipt(args.routing) if getattr(args, "routing", None) else None
    if getattr(args, "routing", None) and not isinstance(routing_data, dict):
        raise FlowError("请用 JSON 对象提交单项入口事实")
    if args.command == "cases":
        try:
            print_json(case_catalog.status(flow.root, args.operation, args.dry_run))
        except (TypeError, KeyError, ValueError, AttributeError, subprocess.TimeoutExpired) as exc:
            raise FlowError(f"无法核对项目用例库，保留现有文件。{exc}") from exc
        return 0
    rid = args.requirement
    if args.command in ("heartbeat", "checkpoint"):
        heartbeat = args.command == "heartbeat"
        data = {"token": args.token} if heartbeat else receipt_protocol.read_receipt(args.file)
        print_json({"budget": flow.checkpoint(rid, data, heartbeat=heartbeat)})
        return 0
    if args.command in ("switch-auto", "live-qa", "module-check"):
        if args.command == "switch-auto":
            flow.switch_auto(rid)
        elif args.command == "module-check":
            flow.module_check(rid, load_json(args.file))
        else:
            flow.live_qa(rid, load_json(args.file))
        show_next()
        return 0
    if args.command == "trace":
        state = flow.load_state(rid)
        if not engineering_trace.enabled(state):
            raise FlowError("本单尚未启用工程条款追溯，请核对启动状态和 next 派发")
        req = flow.req_dir(rid)
        if args.register:
            print_json(flow.register_slices(rid, receipt_protocol.read_receipt(args.register)))
        elif args.reuse:
            if (state["status"] != "running" or state["stage"] not in change_scope.AUTHORS
                    or not engineering_reuse.enabled(state)):
                raise FlowError("仅在启用切片复用的实现或修复阶段预览复测范围")
            flow.check_baselines(state)
            flow.check_handoff(state)
            head = engineering_quality.checked_head(state, flow.git)
            tests = engineering_slices._registered(state)["tests"]
            print_json(tdd_records.reuse_plan(req, state, flow.git, head, tests))
        elif args.plan or args.check:
            flow.check_baselines(state)
            flow.check_handoff(state)
            draft = receipt_protocol.read_receipt(args.plan or args.check)
            head = engineering_quality.checked_head(state, flow.git) if args.check else None
            print_json(engineering_quality.preview_trace(req, state, draft, head=head, git=flow.git))
        else:
            cases = []
            if (state["stage"] in engineering_trace.QA_STAGES and state.get("build_commit")
                    and state["evidence"].get("plan")):
                cases = qa_evidence.manifest(req, state)["cases"]
            print_json(engineering_trace.report(state, cases))
        return 0
    if args.command == "page-check":
        state = flow.load_state(rid)
        flow.check_baselines(state)
        flow.check_handoff(state)
        try:
            row = receipt_protocol.read_receipt(args.file)
            build = engineering_quality.checked_head(state, flow.git)
            print_json(page_fidelity.check_page(flow.req_dir(rid), state, args.page, row, build))
        except ValueError as exc:
            raise FlowError(str(exc)) from exc
        return 0
    if args.command == "workspace":
        flow.check_id(rid)
        if flow.state_path(rid).exists() or (args.worktree and flow.req_dir(rid).exists()):
            raise FlowError("已有需求状态或材料，请在原目录继续，避免重复建单")
        print_json(flow.git.create_workspace(
            engineering_quality.target_branch(rid), args.base, args.worktree,
            validate_base=lambda commit: requirement_name.check_base(flow.git, commit, rid)))
        return 0
    if args.command == "preflight":
        details = {}
        errors, warnings = flow.preflight(rid, args.ui, args.auto, routing_data=routing_data, details=details)
        print_json({"ok": not errors, "errors": errors, "warnings": warnings, **details})
        return 0 if not errors else 1
    if args.command == "prepare":
        flow.prepare(rid, args.auto, routing_data=routing_data, budget_minutes=args.budget_minutes)
        show_next()
        return 0
    if args.command == "intake":
        print_json(flow.intake(rid, args.key, args.decision.read_text(encoding="utf-8-sig"), args.actor))
        return 0
    if args.command == "repair-batch":
        flow.repair_batch(rid, load_json(args.file))
        print_json(flow.next_action(rid))
        return 0
    if args.command in ("support", "test-policy"):
        submit = flow.support if args.command == "support" else flow.test_policy
        submit(rid, load_json(args.file))
        print_json(flow.next_action(rid))
        return 0
    if args.command == "start":
        errors = flow.start(rid, args.ui, args.existing_code, args.visual_source, auto=args.auto,
                            project=args.project, design_input=args.design_input, style=args.style,
                            routing_data=routing_data, budget_minutes=args.budget_minutes)
        if errors:
            print_json({"ok": False, "errors": errors, **flow.project_setup(rid, args.ui, args.auto, routing_data=routing_data)})
            return 1
        show_next(ok=True, warnings=flow.load_state(rid)["warnings"])
        return 0
    if args.command == "next":
        show_next()
        return 0
    if args.command == "engineering-check":
        result = flow.engineering_check(rid, args.kind, args.environment, args.argv)
        print_json(result)
        return 0 if result["status"] == "passed" else 1
    if args.command == "history":
        print_json(flow.document_history(rid, args.path))
        return 0
    if args.command == "artifacts":
        if not flow.id_pattern.fullmatch(rid):
            raise FlowError("需求标识格式无效")
        if args.restore is not None:
            print_json(artifact_archive.restore(flow.root, rid, args.restore, args.output))
        else:
            if args.output is not None:
                raise FlowError("--output 仅与 --restore 一起使用")
            req = artifact_store.requirement_directory(flow.root, rid)
            print_json(artifact_store.audit(req, flow.load_state(rid), flow.git,
                                            protect=args.protect, archive=args.archive))
        return 0
    if args.command == "restore":
        print_json(flow.restore(rid, args.record, args.output, args.path))
        return 0
    if args.command == "evidence":
        result = flow.record_evidence(
            rid, args.case, build=args.build, environment=args.environment, summary=args.summary,
            status=args.status, wait_for=args.wait_for, command=args.test_command, android=args.android, record=args.record,
            ui_plan=args.ui_plan, package=args.package, artemis=args.artemis,
            artemis_version=args.artemis_version, allow_model=args.allow_model,
            timeout=args.timeout, log=args.log, readback=args.readback,
            screenshot=args.screenshot, recording=args.recording)
        print_json(result)
        return 0 if result["case_status"] == "passed" else 1
    if args.command == "retests":
        if args.resume:
            flow.resume_retests(rid, confirmed=args.confirm_ready, supplement=args.supplement)
            print_json(flow.next_action(rid))
        else:
            print_json(flow.retests(rid, confirmed=args.confirm_ready, supplement=args.supplement))
        return 0
    if args.command == "evidence-report":
        review = receipt_protocol.read_receipt(args.archive_loss) if args.archive_loss else None
        print_json({"cases": flow.evidence_report(rid, args.recover, archive_loss=review),
                    "report": "quality/evidence/index.html"})
        return 0
    if args.command == "quality-feedback":
        print_json(flow.feedback(rid, load_json(args.file)))
        return 0
    if args.command == "complete":
        ok, errors, state = flow.complete(rid, args.stage, revision=args.revision, attempt=args.attempt)
        show_next(ok=ok, errors=errors)
        return 0 if ok else 1
    if args.command == "pause":
        flow.pause(rid, args.reason, interrupted=args.interrupted, approver=args.approver,
                   scope=args.scope, auto=args.auto, waiting=args.waiting)
        print_json(flow.next_action(rid))
        return 0
    if args.command == "resume":
        decision = args.decision.read_text(encoding="utf-8-sig") if args.decision else ""
        flow.resume(rid, decision, args.confirm)
        print_json(flow.next_action(rid))
        return 0
    if args.command == "revise":
        flow.revise(rid, args.target, args.reason, refresh_knowledge=args.refresh_knowledge,
                    design_input=args.design_input, visual_source=args.visual_source, style=args.style,
                    routing_data=routing_data, expected_revision=args.revision)
        print_json(flow.next_action(rid))
        return 0
    if args.command == "abort":
        flow.abort(rid, args.reason)
        print_json(flow.next_action(rid))
        return 0
    if args.command == "status":
        state = flow.load_state(rid)
        if "dispatch_budget" in state:
            state["budget"] = flow_budget.inspect(state, now_text())
        print_json(state)
        return 0
    if args.command == "report":
        print(flow.report(rid))
        return 0
    if args.command == "metrics":
        print_json(flow.metrics(rid))
        return 0
    raise FlowError(f"未知命令：{args.command}")


def main(argv=None):
    sys.stdout.reconfigure(encoding="utf-8")
    args = build_parser().parse_args(argv)
    try:
        root = args.root if args.root is not None else Path.cwd()
        flow = Flow(root, load_json(DEFAULT_CONFIG), GitOps(root), app_names=getattr(args, "app_name", ()))
        return dispatch(flow, args)
    except (FlowError, document_history.HistoryError, OSError, ValueError) as exc:
        print_json({"ok": False, "errors": [str(exc)]})
        return 2


if __name__ == "__main__":
    sys.exit(main())
