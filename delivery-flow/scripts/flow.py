"""
/*********************************************************************************
 ** Copyright (C), 2019-2029, limao
 ** All rights reserved.
 **
 ** File: - flow.py
 ** Description: 需求自动工作流的状态与门禁脚本。决定下一阶段，校验回执和产物，记录流程状态，固定知识库版本并检查上下文包。
 ** Version: 1.3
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
 *********************************************************************************/
"""

import argparse
import json
import re
import subprocess
import sys
from datetime import datetime
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
DEFAULT_CONFIG = SCRIPT_DIR.parent / "stages.json"
TEAMS_DIR = SCRIPT_DIR.parents[1] / "teams"
DECISIONS_NAME = "decisions.md"
VERDICTS = ("pass", "fail", "needs-human")
ISOLATION_VALUES = ("isolated", "degraded")
TECH_GRADES = ("light", "standard", "full")
VISUAL_SOURCES = ("h5", "external", "skip")
DEGRADED_NOTE = "未完全隔离上下文，可信度受限"
SEVERITIES = ("P0", "P1", "建议")
CLAUSE_PATTERN = re.compile(r"\b\d+\.\d+\.\d+\b")
COMMIT_PATTERN = re.compile(r"[0-9a-f]{7,40}")
RESULT_PATTERN = re.compile(r"通过|未验证")
PLACEHOLDER_SEPARATOR = " / "
EMPTY_CELLS = ("", "-", "—")
KNOWLEDGE_DIR = ".volvra/knowledge"
KB_SCRIPT = TEAMS_DIR / "knowledge-data" / "scripts" / "kb.py"
RESTRICTED_OWNER = "volvra-qa-owner"
TEST_ENV_OK = ("已验证", "不适用")
BUILD_OK = ("已验证",)
PROFILE_BUILD_SECTION = "二"
PROFILE_TEST_SECTION = "八"


class FlowError(Exception):
    """流程命令无法执行时抛出，main 会把它转成失败输出。"""


def owner_skill_path(owner):
    """直接定位团队定义，插件安装后不依赖项目级符号链接。"""
    matches = [path for path in TEAMS_DIR.glob(f"*/skills/{owner}/SKILL.md") if path.is_file()]
    if len(matches) != 1:
        raise FlowError(f"在 teams/*/skills/ 下找到 {len(matches)} 个 {owner} 技能，应有且仅有一个")
    return matches[0]


class GitOps:
    """通过 git 命令检查提交和创建需求分支。"""

    def __init__(self, root):
        self.root = Path(root)

    def _run(self, *args):
        return subprocess.run(["git", *args], cwd=self.root, capture_output=True, text=True)

    def commit_exists(self, sha):
        return self._run("cat-file", "-e", f"{sha}^{{commit}}").returncode == 0

    def last_commit(self, path):
        """返回最近一次改动 path 的提交号，没有提交过时返回 None。"""
        result = self._run("log", "-1", "--format=%H", "--", path)
        sha = result.stdout.strip()
        return sha if result.returncode == 0 and sha else None

    def ensure_branch(self, name):
        if self._run("rev-parse", "--verify", "--quiet", f"refs/heads/{name}").returncode == 0:
            return
        result = self._run("branch", name)
        if result.returncode != 0:
            raise FlowError(f"创建分支 {name} 失败：{result.stderr.strip()}")


def now_text():
    return datetime.now().astimezone().isoformat(timespec="seconds")


def parse_time(text):
    return datetime.fromisoformat(text)


def format_duration(seconds):
    if seconds is None:
        return "无"
    minutes, sec = divmod(int(seconds), 60)
    hours, minutes = divmod(minutes, 60)
    if hours:
        return f"{hours} 时 {minutes} 分"
    return f"{minutes} 分 {sec} 秒"


def read_text(path):
    return path.read_text(encoding="utf-8")


def load_json(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def write_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    tmp.replace(path)


def section_text(text, number):
    """取出 `## <number>.` 或 `## <number>、` 开头的章节正文，直到下一个二级标题。"""
    match = re.search(rf"^## {number}[.、][^\n]*\n", text, re.M)
    if not match:
        return ""
    rest = text[match.end():]
    following = re.search(r"^## ", rest, re.M)
    return rest[: following.start()] if following else rest


def prd_clause_ids(section):
    ids = []
    for line in section.splitlines():
        if "已删除" in line:
            continue
        for found in CLAUSE_PATTERN.findall(line):
            if found not in ids:
                ids.append(found)
    return ids


def split_row(line):
    return [cell.strip() for cell in line.strip().strip("|").split("|")]


def table_column(section, column):
    lines = [line.strip() for line in section.splitlines() if line.strip().startswith("|")]
    header_index = next((i for i, line in enumerate(lines) if column in split_row(line)), None)
    if header_index is None:
        return []
    col = split_row(lines[header_index]).index(column)
    rows = []
    for line in lines[header_index + 1:]:
        if re.match(r"^\|\s*:?-{3,}", line):
            continue
        cells = split_row(line)
        if col < len(cells):
            rows.append((cells[0], cells[col]))
    return rows


def evaluate_conclusion(path, rule):
    """返回 (pass 或 fail 或 None, 原始取值, 错误信息)。"""
    if not path.is_file():
        return None, None, f"缺少 {path.name}"
    match = re.search(rule["pattern"], read_text(path), re.M)
    if not match:
        return None, None, f"{path.name} 中找不到结论行"
    value = match.group(1).strip().strip("*").strip()
    if PLACEHOLDER_SEPARATOR in value:
        return None, value, f"{path.name} 的结论仍是模板选项：{value}"
    for word in rule["pass"]:
        if value.startswith(word):
            return "pass", value, None
    for word in rule["fail"]:
        if value.startswith(word):
            return "fail", value, None
    return None, value, f"{path.name} 的结论“{value}”不在允许的取值中"


def validate_config(config):
    stages = config["stages"]
    delegates = config.get("subagent_owners", [])
    owners = {cfg["owner"] for cfg in stages.values()}
    if not isinstance(delegates, list) or any(not isinstance(name, str) or name not in owners for name in delegates):
        raise FlowError("stages.json 的 subagent_owners 必须是阶段中使用的 Owner 技能名列表")
    for name in config["order"]:
        if name not in stages:
            raise FlowError(f"stages.json 的 order 引用了未定义的阶段：{name}")
    for name, cfg in stages.items():
        for key in ("on_fail", "next"):
            target = cfg.get(key)
            if target is not None and target not in stages:
                raise FlowError(f"阶段 {name} 的 {key} 指向未定义的阶段：{target}")
        if name not in config["order"] and "next" not in cfg:
            raise FlowError(f"阶段 {name} 不在 order 中，必须声明 next")


class Flow:
    def __init__(self, root, config, git):
        validate_config(config)
        self.root = Path(root)
        self.config = config
        self.stages = config["stages"]
        self.order = config["order"]
        self.id_pattern = re.compile(config["id_pattern"])
        self.git = git

    def req_dir(self, rid):
        return self.root / "workspace" / rid

    def flow_dir(self, rid):
        return self.req_dir(rid) / "flow"

    def state_path(self, rid):
        return self.flow_dir(rid) / "state.json"

    def check_id(self, rid):
        if not self.id_pattern.fullmatch(rid):
            raise FlowError(f"需求标识 {rid} 不符合 REQ-<yyyyMMdd>-<英文名>-<需求ID> 格式")

    def load_state(self, rid):
        self.check_id(rid)
        if not self.state_path(rid).is_file():
            raise FlowError(f"需求 {rid} 尚未启动，先运行 start")
        return load_json(self.state_path(rid))

    def save_state(self, rid, state):
        write_json(self.state_path(rid), state)

    @staticmethod
    def append_history(state, entry):
        entry["at"] = now_text()
        state["history"].append(entry)

    def applicable(self, cfg, flags):
        cond = cfg.get("when")
        if not cond:
            return True
        value = flags.get(cond["flag"])
        if "equals" in cond:
            return value == cond["equals"]
        return value in cond["in"]

    def next_stage(self, flags, after):
        start = self.order.index(after) + 1 if after in self.order else 0
        for name in self.order[start:]:
            if self.applicable(self.stages[name], flags):
                return name
        return None

    @staticmethod
    def required_artifacts(cfg, flags):
        paths = list(cfg.get("artifacts", []))
        for flag, extra in cfg.get("artifacts_when", {}).items():
            if isinstance(extra, dict):
                paths.extend(extra.get(flags.get(flag), []))
            elif flags.get(flag):
                paths.extend(extra)
        return paths

    def receipt_rel(self, stage, attempt):
        return f"flow/receipts/{stage}-{attempt}.json"

    def check_entry(self, rid, has_ui=False):
        entry = self.config["entry"]
        req = self.req_dir(rid)
        errors = []
        if has_ui:
            for rel in entry.get("ui_artifacts", []):
                if not (req / rel).is_file():
                    errors.append(f"有界面的需求缺少产品原型 {rel}。处理：由 volvra-product-owner 执行 volvra-h5-prototype（收敛阶段）")
        prd_path = req / "prd.md"
        if not prd_path.is_file():
            return errors + ["缺少 prd.md"]
        prd = read_text(prd_path)
        if not re.search(r"状态\**\s*[：:]\**\s*已确认", "\n".join(prd.splitlines()[:15])):
            errors.append("PRD 头部状态不是“已确认”")
        if not prd_clause_ids(section_text(prd, "9")):
            errors.append("PRD 第 9 节“验收要点”没有引用任何条款编号")
        for item, assumption in table_column(section_text(prd, "8"), "当前假设"):
            if assumption in EMPTY_CELLS:
                errors.append(f"待决事项 {item} 没有当前假设")
        review_rule = entry["prd_review"]
        cls, value, error = evaluate_conclusion(req / review_rule["file"], review_rule)
        if error:
            errors.append(error)
        elif cls != "pass":
            errors.append(f"PRD 评审结论为“{value}”，不能进入流程")
        elif "未隔离作者上下文" in value or re.search(
            r"(?m)^[ \t*-]*隔离情况\**[ \t]*[：:]\**[ \t]*未隔离", read_text(req / review_rule["file"])
        ):
            errors.append("PRD 评审标明未隔离作者上下文，请在独立上下文中重新评审")
        return errors

    def project_checks(self):
        """检查目标项目的知识库、测试环境和工程基线。返回 (阻断项, 提示项)，每条都附带处理办法。"""
        blocks = []
        warnings = []
        profile_path = self.root / KNOWLEDGE_DIR / "profile.md"
        if not profile_path.is_file():
            blocks.append(
                f"知识库：缺少项目画像 {KNOWLEDGE_DIR}/profile.md。处理：运行 "
                "python teams/knowledge-data/scripts/kb.py --root <项目根目录> init，"
                "再请 volvra-data-owner 完成新项目初始化或存量项目接入"
            )
            return blocks, warnings
        text = read_text(profile_path)
        status = re.search(r"^status:\s*(\S+)", text, re.M)
        base = re.search(r"^base_commit:\s*(\S+)", text, re.M)
        if not status or status.group(1) != "active":
            blocks.append(
                "知识库：项目画像尚未经负责人确认生效。处理：负责人确认后，由 volvra-data-owner "
                "把 status 改为 active，profile_version 记为 1"
            )
        if not base or not self.git.commit_exists(base.group(1)):
            blocks.append("知识库：项目画像的 base_commit 在仓库中找不到。处理：以骨架提交或接入基线重新登记 base_commit")
        if not self.git.last_commit(KNOWLEDGE_DIR):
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
                    f"测试环境：以下工具或环境未实测通过：{'、'.join(unverified)}。处理：在基线提交上运行校验命令"
                    "（如 uv run artemis doctor），结果写入第八节并把类别改为“已验证”；缺设备、账号或需要宿主机变更的，交负责人确认"
                )

        build_rows = table_column(section_text(text, PROFILE_BUILD_SECTION), "类别")
        if not build_rows:
            warnings.append("工程：画像第二节“构建与检查”未登记。处理：在基线提交上运行构建、测试和静态检查，并填入结果")
        else:
            unknown = [name for name, category in build_rows if category not in BUILD_OK]
            if unknown:
                warnings.append(f"工程：以下检查未在基线上验证：{'、'.join(unknown)}。提测结论会受影响")
        return blocks, warnings

    def preflight(self, rid=None, has_ui=False):
        """只读检查启动前的条件。给出需求标识时同时检查 PRD 与评审，has_ui 时还检查产品原型。返回 (阻断项, 提示项)。"""
        errors = []
        if rid is not None:
            self.check_id(rid)
            errors = self.check_entry(rid, has_ui)
        blocks, warnings = self.project_checks()
        return errors + blocks, warnings

    def start(self, rid, has_ui, existing_code, visual_source=None):
        self.check_id(rid)
        if self.state_path(rid).exists():
            raise FlowError(f"需求 {rid} 已经启动过")
        if not has_ui and visual_source is not None:
            raise FlowError("--visual-source 仅在 --ui 时有效")
        if has_ui:
            visual_source = visual_source or "h5"
            if visual_source not in VISUAL_SOURCES:
                raise FlowError(f"visual_source 必须是 {' / '.join(VISUAL_SOURCES)} 之一")
        errors = self.check_entry(rid, has_ui)
        blocks, warnings = self.project_checks()
        errors = errors + blocks
        if errors:
            return errors
        self.git.ensure_branch(f"artifact/{rid}")
        flags = {"has_ui": has_ui, "existing_code": existing_code, "tech_grade": None}
        if has_ui:
            flags["visual_source"] = visual_source
        state = {
            "requirement_id": rid,
            "status": "running",
            "stage": self.next_stage(flags, None),
            "flags": flags,
            "build_commit": None,
            "knowledge_commit": self.git.last_commit(KNOWLEDGE_DIR),
            "warnings": warnings,
            "completed": [],
            "runs": {},
            "attempts": {},
            "loops": {},
            "pause": None,
            "history": [],
        }
        self.append_history(state, {"stage": "entry", "result": "pass", "warnings": warnings})
        self.save_state(rid, state)
        return []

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
        if include:
            command.append("--include-restricted")
        return {
            "commit": commit,
            "domains": domains,
            "include_restricted": include,
            "context": f"context/{stage}.md",
            "manifest": f"context/{stage}.json",
            "command": command,
        }

    def next_action(self, rid):
        state = self.load_state(rid)
        base = {"requirement_id": rid, "status": state["status"]}
        if state["status"] == "paused":
            return {**base, "action": "paused", "pause": state["pause"]}
        if state["status"] != "running":
            return {**base, "action": state["status"]}
        stage = state["stage"]
        cfg = self.stages[stage]
        attempt = state["runs"].get(stage, 0) + 1
        inputs = self.inputs(state)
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
            "skills": cfg["skills"],
            "isolation": isolation,
            "inputs": inputs,
            "artifacts": self.required_artifacts(cfg, state["flags"]),
            "receipt": self.receipt_rel(stage, attempt),
            "attempt": attempt,
            "build_commit": state["build_commit"],
        }
        if knowledge:
            action["knowledge"] = knowledge
        if stage == "ux-design" and state["flags"].get("visual_source"):
            action["visual_source"] = state["flags"]["visual_source"]
        return action

    def inputs(self, state):
        paths = ["prd.md"]
        for name in state["completed"]:
            paths.extend(self.required_artifacts(self.stages[name], state["flags"]))
        return paths

    def complete(self, rid, stage):
        state = self.load_state(rid)
        if state["status"] != "running":
            raise FlowError(f"当前状态为 {state['status']}，不能完成阶段")
        if stage != state["stage"]:
            raise FlowError(f"当前阶段是 {state['stage']}，不是 {stage}")
        cfg = self.stages[stage]
        attempt = state["runs"].get(stage, 0) + 1
        state["runs"][stage] = attempt
        path = self.req_dir(rid) / self.receipt_rel(stage, attempt)
        receipt = None
        if not path.is_file():
            errors = [f"缺少回执 {self.receipt_rel(stage, attempt)}"]
        else:
            try:
                receipt = load_json(path)
            except json.JSONDecodeError as exc:
                errors = [f"回执不是合法 JSON：{exc}"]
            else:
                errors = self.validate_receipt(rid, state, stage, cfg, receipt)
        if errors:
            return self.reject(rid, state, stage, errors)
        return self.accept(rid, state, stage, cfg, receipt)

    def reject(self, rid, state, stage, errors):
        state["attempts"][stage] = state["attempts"].get(stage, 0) + 1
        self.append_history(state, {"stage": stage, "result": "gate-fail", "reasons": errors})
        limit = self.config["max_gate_retries"]
        if state["attempts"][stage] > limit:
            state["status"] = "paused"
            state["pause"] = {
                "reason": f"门禁连续 {state['attempts'][stage]} 次不通过，需要人介入",
                "stage": stage,
                "decisions": [],
                "since": now_text(),
            }
        self.save_state(rid, state)
        return False, errors, state

    def accept(self, rid, state, stage, cfg, receipt):
        flags = state["flags"]
        verdict = receipt["verdict"]
        decisions = receipt["human_decisions"]
        if verdict != "needs-human":
            if cfg.get("commit_required"):
                state["build_commit"] = receipt["commit"]
            if stage == "tech-design":
                flags["tech_grade"] = receipt["tech_grade"]
        pause_reason = None
        if verdict == "needs-human":
            pause_reason = "本阶段需要人决定"
        elif verdict == "fail" and not cfg.get("fail_continues"):
            state["loops"][stage] = state["loops"].get(stage, 0) + 1
            if cfg.get("terminal"):
                state["status"] = "awaiting-decision"
            elif state["loops"][stage] > cfg.get("max_loops", 2):
                pause_reason = f"{stage} 回环超过 {cfg.get('max_loops', 2)} 次"
            else:
                state["stage"] = cfg.get("on_fail", stage)
        else:
            state["attempts"][stage] = 0
            if stage not in state["completed"]:
                state["completed"].append(stage)
            if cfg.get("terminal"):
                state["status"] = "awaiting-decision"
            else:
                following = cfg.get("next") or self.next_stage(flags, stage)
                if following is None:
                    state["status"] = "awaiting-decision"
                else:
                    state["stage"] = following
                if stage == "tech-design" and flags["tech_grade"] == "full":
                    pause_reason = "完整级技术方案需要人确认"
        if decisions and state["status"] == "running":
            pause_reason = pause_reason or "本阶段有需要人决定的事项"
        if pause_reason and state["status"] == "running":
            state["status"] = "paused"
            state["pause"] = {"reason": pause_reason, "stage": stage, "decisions": decisions, "since": now_text()}
        self.append_history(state, {"stage": stage, "result": verdict, "commit": receipt.get("commit"), "decisions": decisions})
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
        errors.extend(self.check_artifacts(rid, state, cfg, receipt))
        blocking_errors, must_fail = self.check_blocking(receipt)
        errors.extend(blocking_errors)
        errors.extend(self.check_conclusions(rid, cfg, receipt, must_fail))
        errors.extend(self.check_build(rid, state, cfg, receipt))
        errors.extend(self.check_clauses(rid, cfg))
        if stage == "tech-design":
            if receipt.get("tech_grade") not in TECH_GRADES:
                errors.append("技术方案回执缺少 tech_grade（light、standard 或 full）")
            elif receipt["tech_grade"] == "full" and not receipt["human_decisions"]:
                errors.append("完整级方案必须列出需要人确认的决定")
        return errors

    def check_artifacts(self, rid, state, cfg, receipt):
        errors = []
        req = self.req_dir(rid)
        required = self.required_artifacts(cfg, state["flags"])
        for rel in required:
            path = req / rel
            if not path.is_file() or path.stat().st_size == 0:
                errors.append(f"缺少或为空：{rel}")
        errors.extend(self.check_context(rid, state, cfg))
        if cfg.get("isolation"):
            isolation = receipt.get("isolation")
            if isolation not in ISOLATION_VALUES:
                errors.append("需要隔离的阶段必须填写 isolation（isolated 或 degraded）")
            elif isolation == "degraded" and required:
                first = req / required[0]
                if first.is_file() and DEGRADED_NOTE not in read_text(first):
                    errors.append(f"隔离降级时，{required[0]} 顶部必须注明“{DEGRADED_NOTE}”")
        return errors

    def check_context(self, rid, state, cfg):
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
        if manifest.get("knowledge_commit") != knowledge["commit"]:
            return [f"上下文包的知识库版本与需求固定的版本 {knowledge['commit'][:7]} 不一致"]
        return []

    @staticmethod
    def check_blocking(receipt):
        """返回 (错误列表, 是否存在必须判为 fail 的未关闭阻塞问题)。"""
        must_fail = False
        for issue in receipt["blocking_issues"]:
            if not isinstance(issue, dict) or issue.get("severity") not in SEVERITIES:
                return ["blocking_issues 的每项需要 severity（P0、P1 或 建议）"], False
            blocking_p1 = issue["severity"] == "P1" and issue.get("blocks_release")
            if issue.get("open") and (issue["severity"] == "P0" or blocking_p1):
                must_fail = True
        return [], must_fail

    def check_conclusions(self, rid, cfg, receipt, must_fail):
        errors = []
        classes = []
        for rule in cfg.get("conclusions", []):
            cls, _, error = evaluate_conclusion(self.req_dir(rid) / rule["file"], rule)
            if error:
                errors.append(error)
            else:
                classes.append(cls)
        verdict = receipt["verdict"]
        if classes and verdict != "needs-human":
            derived = "fail" if "fail" in classes else "pass"
            if verdict != derived:
                errors.append(f"回执 verdict 为 {verdict}，但产物结论推出 {derived}")
        if must_fail and verdict == "pass":
            errors.append("存在未关闭的阻塞问题，verdict 不能为 pass")
        return errors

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
            if cfg.get("commit_must_differ_from_build") and commit == build_ref:
                errors.append("修复必须产生新提交，当前提交与失败的构建相同")
            build_ref = commit
        if build_ref:
            req = self.req_dir(rid)
            for rel in cfg.get("mention_build", []):
                path = req / rel
                if path.is_file() and build_ref[:7] not in read_text(path):
                    errors.append(f"{rel} 没有绑定构建 {build_ref[:7]}")
        return errors

    def check_clauses(self, rid, cfg):
        rule = cfg.get("clause_check")
        if not rule:
            return []
        req = self.req_dir(rid)
        prd_path = req / "prd.md"
        path = req / rule["file"]
        if not prd_path.is_file() or not path.is_file():
            return []
        ids = prd_clause_ids(section_text(read_text(prd_path), rule["prd_section"]))
        lines = read_text(path).splitlines()
        missing = [
            clause for clause in ids
            if not any(clause in line and RESULT_PATTERN.search(line) for line in lines)
        ]
        if missing:
            return [f"以下条款在 {rule['file']} 中没有通过、未通过或未验证的结果：{', '.join(missing)}"]
        return []

    def pause(self, rid, reason):
        state = self.load_state(rid)
        if state["status"] != "running":
            raise FlowError(f"当前状态为 {state['status']}，不能暂停")
        state["status"] = "paused"
        state["pause"] = {"reason": reason, "stage": state["stage"], "decisions": [], "since": now_text()}
        self.append_history(state, {"stage": state["stage"], "result": "paused", "reason": reason})
        self.save_state(rid, state)
        return state

    def resume(self, rid, decision_text):
        state = self.load_state(rid)
        if state["status"] != "paused":
            raise FlowError(f"当前状态为 {state['status']}，没有需要恢复的暂停")
        pause = state["pause"] or {}
        stage = pause.get("stage")
        if stage:
            state["attempts"][stage] = 0
            state["loops"][stage] = 0
        if decision_text:
            path = self.flow_dir(rid) / DECISIONS_NAME
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("a", encoding="utf-8") as handle:
                handle.write(f"\n## {now_text()}\n\n{decision_text.strip()}\n")
        state["status"] = "running"
        state["pause"] = None
        self.append_history(state, {"stage": stage, "result": "resumed"})
        self.save_state(rid, state)
        return state

    def abort(self, rid, reason):
        state = self.load_state(rid)
        if state["status"] in ("aborted", "awaiting-decision"):
            raise FlowError(f"当前状态为 {state['status']}，不能终止")
        state["status"] = "aborted"
        state["pause"] = {"reason": reason, "stage": state["stage"], "decisions": [], "since": now_text()}
        self.append_history(state, {"stage": state["stage"], "result": "aborted", "reason": reason})
        self.save_state(rid, state)
        return state

    def metrics(self, rid):
        """汇总耗时、门禁与回环、暂停与人工决定、一次通过率等指标。人工等待只计入已恢复的暂停。"""
        state = self.load_state(rid)
        history = state["history"]
        stage_seconds = {}
        human_wait = 0.0
        for prev, cur in zip(history, history[1:]):
            seconds = (parse_time(cur["at"]) - parse_time(prev["at"])).total_seconds()
            if cur["result"] == "resumed":
                human_wait += seconds
            else:
                stage_seconds[cur["stage"]] = stage_seconds.get(cur["stage"], 0.0) + seconds
        total = 0.0
        if history:
            total = (parse_time(history[-1]["at"]) - parse_time(history[0]["at"])).total_seconds()
        results = [entry["result"] for entry in history]
        resumed = results.count("resumed")
        failed_stages = {entry["stage"] for entry in history if entry["result"] in ("gate-fail", "fail")}
        completed = state["completed"]
        first_pass = [stage for stage in completed if stage not in failed_stages]
        skipped = 0
        blocking = 0
        receipts_dir = self.flow_dir(rid) / "receipts"
        if receipts_dir.is_dir():
            for path in receipts_dir.glob("*.json"):
                receipt = load_json(path)
                skipped += len(receipt.get("skipped", []))
                blocking += len(receipt.get("blocking_issues", []))
        return {
            "requirement_id": rid,
            "status": state["status"],
            "total_seconds": round(total),
            "human_wait_seconds": round(human_wait),
            "stage_seconds": {stage: round(seconds) for stage, seconds in stage_seconds.items()},
            "runs": dict(state["runs"]),
            "gate_failures": results.count("gate-fail"),
            "loop_backs": results.count("fail"),
            "pauses": resumed + (1 if state["status"] == "paused" else 0),
            "human_decisions": sum(len(entry.get("decisions", [])) for entry in history),
            "first_pass_rate": round(len(first_pass) / len(completed) * 100, 1) if completed else None,
            "skipped_skills": skipped,
            "blocking_issues": blocking,
        }

    def report(self, rid):
        state = self.load_state(rid)
        metrics = self.metrics(rid)
        lines = [
            f"需求：{rid}",
            f"状态：{state['status']}，当前阶段：{state['stage']}",
            f"标志：{json.dumps(state['flags'], ensure_ascii=False)}",
            f"当前构建：{state['build_commit'] or '无'}",
            f"知识库版本：{state.get('knowledge_commit') or '无'}",
        ]
        lines.extend(f"- 警告：{warning}" for warning in state.get("warnings", []))
        lines += [
            "",
            "## 指标",
            f"- 总耗时：{format_duration(metrics['total_seconds'])}，其中人工等待 {format_duration(metrics['human_wait_seconds'])}（不含当前暂停）",
        ]
        for stage, seconds in metrics["stage_seconds"].items():
            lines.append(f"- 阶段耗时 {stage}：{format_duration(seconds)}")
        rate = metrics["first_pass_rate"]
        lines.extend([
            f"- 门禁不通过 {metrics['gate_failures']} 次，打回 {metrics['loop_backs']} 次，暂停 {metrics['pauses']} 次",
            f"- 人工决定 {metrics['human_decisions']} 项，阻塞问题记录 {metrics['blocking_issues']} 条，跳过技能 {metrics['skipped_skills']} 项",
            f"- 一次通过率：{'无' if rate is None else f'{rate}%'}（按已完成阶段计算）",
            "",
            "## 历史",
        ])
        for entry in state["history"]:
            lines.append(f"- {entry['at']} {entry.get('stage')} {entry['result']}")
            for reason in entry.get("reasons", []):
                lines.append(f"    - {reason}")
        receipts_dir = self.flow_dir(rid) / "receipts"
        skipped = []
        if receipts_dir.is_dir():
            for path in sorted(receipts_dir.glob("*.json")):
                receipt = load_json(path)
                for item in receipt.get("skipped", []):
                    skipped.append(f"{receipt.get('stage')}: {item.get('skill')}（{item.get('reason')}）")
        lines.extend(["", "## 跳过的技能"])
        lines.extend(f"- {item}" for item in skipped or ["无"])
        decisions = self.flow_dir(rid) / DECISIONS_NAME
        lines.extend(["", "## 人工决定"])
        lines.append(read_text(decisions).strip() if decisions.is_file() else "无")
        return "\n".join(lines)


def print_json(data):
    print(json.dumps(data, ensure_ascii=False, indent=2))


def build_parser():
    parser = argparse.ArgumentParser(prog="flow.py", description="需求自动工作流的状态与门禁")
    parser.add_argument("--root", type=Path, default=None, help="业务工程根目录（默认当前工作目录）")
    sub = parser.add_subparsers(dest="command", required=True)

    preflight = sub.add_parser("preflight", help="只读检查知识库、测试环境和工程基线，列出阻断项与提示项")
    preflight.add_argument("requirement", nargs="?", help="需求标识，给出时同时检查 PRD 与评审")
    preflight.add_argument("--ui", action="store_true", help="需求有用户可见界面，同时检查产品原型")

    start = sub.add_parser("start", help="执行入口门禁并创建流程状态")
    start.add_argument("requirement")
    ui = start.add_mutually_exclusive_group(required=True)
    ui.add_argument("--ui", action="store_true", help="需求有用户可见界面")
    ui.add_argument("--no-ui", action="store_true", help="需求没有用户可见界面")
    start.add_argument("--existing-code", action="store_true", help="改动已有代码")
    start.add_argument(
        "--visual-source",
        choices=VISUAL_SOURCES,
        default=None,
        help="视觉来源（仅 --ui 时有效）：h5（AI 出 H5 视觉稿与规格，默认）、external（设计师已有稿件或用外部工具，仅出规格）、skip（纯文案等无需视觉设计）",
    )

    for name, help_text in (("next", "输出下一阶段"), ("status", "输出当前状态"), ("report", "输出流程汇总"), ("metrics", "输出需求指标（JSON）")):
        sub.add_parser(name, help=help_text).add_argument("requirement")

    complete = sub.add_parser("complete", help="校验当前阶段的回执和产物并推进")
    complete.add_argument("requirement")
    complete.add_argument("stage")

    pause = sub.add_parser("pause", help="暂停流程")
    pause.add_argument("requirement")
    pause.add_argument("--reason", required=True)

    resume = sub.add_parser("resume", help="人确认后恢复流程")
    resume.add_argument("requirement")
    resume.add_argument("--decision", type=Path, help="决定记录文件")

    abort = sub.add_parser("abort", help="人工终止流程")
    abort.add_argument("requirement")
    abort.add_argument("--reason", required=True)
    return parser


def dispatch(flow, args):
    rid = args.requirement
    if args.command == "preflight":
        errors, warnings = flow.preflight(rid, args.ui)
        print_json({"ok": not errors, "errors": errors, "warnings": warnings})
        return 0 if not errors else 1
    if args.command == "start":
        errors = flow.start(rid, args.ui, args.existing_code, args.visual_source)
        if errors:
            print_json({"ok": False, "errors": errors})
            return 1
        print_json({"ok": True, "warnings": flow.load_state(rid)["warnings"], "next": flow.next_action(rid)})
        return 0
    if args.command == "next":
        print_json(flow.next_action(rid))
        return 0
    if args.command == "complete":
        ok, errors, state = flow.complete(rid, args.stage)
        print_json({"ok": ok, "errors": errors, "next": flow.next_action(rid)})
        return 0 if ok else 1
    if args.command == "pause":
        flow.pause(rid, args.reason)
        print_json(flow.next_action(rid))
        return 0
    if args.command == "resume":
        decision = read_text(args.decision) if args.decision else ""
        flow.resume(rid, decision)
        print_json(flow.next_action(rid))
        return 0
    if args.command == "abort":
        flow.abort(rid, args.reason)
        print_json(flow.next_action(rid))
        return 0
    if args.command == "status":
        print_json(flow.load_state(rid))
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
        flow = Flow(root, load_json(DEFAULT_CONFIG), GitOps(root))
        return dispatch(flow, args)
    except FlowError as exc:
        print_json({"ok": False, "errors": [str(exc)]})
        return 2


if __name__ == "__main__":
    sys.exit(main())
