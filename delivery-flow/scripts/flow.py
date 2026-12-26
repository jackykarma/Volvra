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
import json
import re
import shutil
import subprocess
import sys
from copy import deepcopy
from datetime import datetime
from functools import wraps
from pathlib import Path

import defect_tracking
import document_history
import engineering_evidence
import engineering_metrics
import engineering_quality
import knowledge_flow
import product_records
import qa_evidence
import quality_gates
import quality_tasks
import quality_feedback
import technical_decisions
import red_lines
import red_line_review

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
RETIRED_CLAUSE = re.compile(
    r"[\s*`：:|]*(?:（已删除）|\(已删除\)|【已删除】|\[已删除\]|已删除(?=[*`\s]*(?:\||$)))"
)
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
        return subprocess.run(["git", *args], cwd=self.root, capture_output=True, encoding="utf-8", errors="replace")

    def commit_exists(self, sha):
        return self._run("cat-file", "-e", f"{sha}^{{commit}}").returncode == 0

    def current_branch(self):
        ref = self._run("symbolic-ref", "--quiet", "HEAD")
        if ref.returncode == 1:
            return None
        if ref.returncode or not ref.stdout.startswith("refs/heads/"):
            raise FlowError("无法确定当前分支，请运行 git status 核对仓库状态")
        return ref.stdout.strip().removeprefix("refs/heads/")

    def clean_head(self, branch=None, *, tracked_only=False):
        """工作流只会在 workspace 下写入材料。其他代码、配置和测试必须已提交。"""
        refs = ["HEAD^{commit}"]
        if branch:
            refs.append(f"refs/heads/{branch}^{{commit}}")
        head = self._run("rev-parse", *refs)
        untracked = "no" if tracked_only else "normal"
        status = subprocess.run(["git", "status", "--porcelain", "-z", f"--untracked-files={untracked}",
                                 "--", ".", ":(exclude)workspace"], cwd=self.root, capture_output=True)
        commits = head.stdout.splitlines()
        if head.returncode or len(commits) != len(refs) or status.returncode or status.stdout:
            raise ValueError("无法确定当前提交或工作区在 workspace/ 外有未提交改动")
        if branch and commits[0] != commits[1]:
            raise ValueError(f"HEAD 与 {branch} 指向不同，请运行 git status 核对提交")
        return commits[0]

    def document_blobs(self, req):
        """只索引当前提交中该需求的普通文件。读取二进制输出，保留中文路径和换行。"""
        directory = req.relative_to(self.root).as_posix() + "/"
        tree = subprocess.run(["git", "ls-tree", "-rz", "HEAD", "--", directory],
                              cwd=self.root, capture_output=True)
        if tree.returncode:
            return {}
        blobs = {}
        for item in tree.stdout.split(b"\0"):
            if item.startswith(b"100"):
                meta, name = item.split(b"\t", 1)
                rel = name.decode("utf-8", errors="surrogateescape").removeprefix(directory)
                blobs[rel] = meta.split()[-1].decode("ascii")
        return blobs

    def read_blob(self, oid):
        result = subprocess.run(["git", "cat-file", "blob", oid], cwd=self.root, capture_output=True)
        return result.stdout if result.returncode == 0 else None

    def last_commit(self, path):
        """返回最近一次改动 path 的提交号，没有提交过时返回 None。"""
        result = self._run("log", "-1", "--format=%H", "--", path)
        sha = result.stdout.strip()
        return sha if result.returncode == 0 and sha else None

    def ensure_branch(self, name):
        current = self.current_branch()
        if current == name:
            return
        if not current:
            raise FlowError(f"HEAD 游离，未切换到 {name}。请先保存当前提交，再用 git switch 切回基准分支，重试 start")
        try:
            head = self.clean_head(tracked_only=True)
        except ValueError as exc:
            raise FlowError(f"{exc}。请用 git status 核对，保存改动后重试 start") from exc
        target = self._run("rev-parse", "--verify", "--quiet", f"refs/heads/{name}")
        if not target.returncode and target.stdout.strip() != head:
            raise FlowError(f"{name} 与当前 HEAD 不同，请先用 git log --oneline --left-right HEAD...{name} "
                            f"核对差异，确认后自行 git switch {name}，重试 start")
        # 只切到同一提交。新建失败时不覆盖已有引用，也不允许 Git 猜测远端分支。
        args = ("-c", name, head) if target.returncode else (name,)
        result = self._run("switch", "--no-guess", "--no-overwrite-ignore", *args)
        if result.returncode or self.current_branch() != name:
            raise FlowError(f"无法切换到 {name}，请用 git status 和 git worktree list 核对后重试 start。"
                            f"{result.stderr.strip()}")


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


def product_sources(req):
    """原始需求随规格封存。正式稿单独管理，风格参考只交体验设计。"""
    return [p for p in material_paths(req, "sources")
            if not p.startswith(("sources/design/", "sources/reference/", "sources/reference."))
            and not any(part.startswith(".") for part in p.split("/"))
            and document_history.local(req, p).stat().st_size]


def fingerprint(path):
    return qa_evidence.digest(path) if path.is_file() else None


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
        for match in quality_gates.CLAUSE_PATTERN.finditer(line):
            # 仅剔除编号后的明确状态，保留“已删除的照片”等业务描述及同行的其他条款。
            if RETIRED_CLAUSE.match(line, match.end()):
                continue
            found = match.group()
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


def evaluate_conclusion(path, rule, text=None):
    """返回 (pass 或 fail 或 None, 原始取值, 错误信息)。"""
    if not path.is_file():
        return None, None, f"缺少 {path.name}"
    matches = re.finditer(rule["pattern"], read_text(path) if text is None else text, re.M)
    match = next(matches, None)
    if rule.get("unique") and next(matches, None):
        return None, None, f"{path.name} 中只能有一行{rule.get('label', '准出建议')}"
    if not match:
        return None, None, f"{path.name} 中找不到结论行"
    value = match.group(1).strip().strip("*").strip()
    if rule.get("exact") and value not in rule["pass"] + rule["fail"]:
        return None, value, f"{path.name} 的结论不属于规定值"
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


def serialized(method):
    """测试命令可能长时间运行。同一需求的写操作互斥，进程退出后系统释放锁。"""
    @wraps(method)
    def locked(self, rid, *args, **kwargs):
        self.check_id(rid)
        if not self.state_path(rid).is_file():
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
        if "technical_decisions" in state:
            technical_decisions.export(self.req_dir(rid), state)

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
        return paths

    def receipt_rel(self, stage, attempt):
        return f"flow/receipts/{stage}-{attempt}.json"

    def check_entry(self, rid, has_ui=False, auto=False, state=None):
        entry = self.config["entry"]
        state = state or {}
        revision = state.get("entry_revision", 0)
        legacy = bool(state) and "documents" not in state
        req = self.req_dir(rid)
        errors = []
        if has_ui:
            for rel in entry.get("ui_artifacts", []):
                if not (req / rel).is_file() or not read_text(req / rel).strip():
                    errors.append(f"有界面的需求缺少产品原型 {rel}。处理：由 volvra-product-owner 执行 volvra-h5-prototype（收敛阶段）")
        prd_path = req / "prd.md"
        if not prd_path.is_file():
            return errors + ["缺少 prd.md"]
        prd = read_text(prd_path)
        allowed = ("已确认", "AI 已确认" if auto else "待确认")
        status = re.search(r"状态\**[ \t]*[：:]\**[ \t]*([^｜|*\r\n]+)", "\n".join(prd.splitlines()[:15]))
        if not status or status.group(1).strip() not in allowed:
            errors.append(f"PRD 头部状态应为{'或'.join(allowed)}")
        if not prd_clause_ids(section_text(prd, "9")):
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
                f"知识库：缺少项目画像 {KNOWLEDGE_DIR}/profile.md。处理：运行 "
                "python teams/knowledge-data/scripts/kb.py --root <项目根目录> init，"
                "再请 volvra-data-owner 完成新项目初始化或存量项目接入"
            )
            return blocks, warnings
        try:
            text = read_text(profile_path)
        except (OSError, UnicodeError) as exc:
            return [f"知识库：无法读取项目画像，请检查 profile.md 的权限和 UTF-8 编码。{exc}"], warnings
        profile = knowledge_flow.run(KB_SCRIPT, self.root, "check-profile", "--fields-only", input_text=text)
        if profile.get("errors"):
            blocks.extend(f"知识库：{error}。处理：请由 volvra-data-owner 核对画像并重新确认" for error in profile["errors"])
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

    def project_setup(self):
        """接入路径取决于目标项目是否已有代码，和设计稿的来源无关。"""
        blocks, _ = self.project_checks()
        if not blocks:
            return {}
        return {"project_setup": {
            "blocks": blocks, "guide": engineering_quality.GUIDE,
            "new": ["volvra-project-bootstrap", "volvra-project-scaffold", "volvra-project-bootstrap"],
            "existing": ["volvra-project-onboarding"],
            "init": ["python", str(KB_SCRIPT), "--root", str(self.root), "init"],
        }}

    def preflight(self, rid=None, has_ui=False, auto=False):
        """只读检查启动前的条件。给出需求标识时同时检查 PRD 与评审，has_ui 时还检查产品原型。返回 (阻断项, 提示项)。"""
        errors = []
        if rid is not None:
            self.check_id(rid)
            state = self.load_state(rid) if self.state_path(rid).exists() else {}
            if state:
                auto = state.get("mode") == "auto"
            errors = self.check_entry(rid, has_ui, auto, state)
        blocks, warnings = self.project_checks()
        return errors + blocks, warnings

    def prepare(self, rid, auto=False):
        """澄清开始就固定模式，不要求 PRD 已存在。"""
        self.check_id(rid)
        if self.state_path(rid).exists():
            raise FlowError(f"需求 {rid} 已经初始化，请用 next 继续")
        state = self.initial_state(rid, auto)
        self.append_history(state, {"stage": "entry", "result": "prepared"})
        self.save_state(rid, state)

    @staticmethod
    def initial_state(rid, auto):
        return {
            "requirement_id": rid, "mode": "auto" if auto else "semi",
            "status": "preparing", "stage": "entry", "revision": 0,
            "flags": {}, "confirmations": {}, "baselines": {}, "build_commit": None,
            "knowledge_usage": [],
            "documents": {"version": 1, "records": [], "objects": {}},
            "evidence": {"version": 1, "runs": {}},
            "design_guards": {"version": 2},
            "engineering": engineering_quality.initial(),
            "quality": {"version": 2, "defects": {}},
            "completed": [], "runs": {}, "attempts": {}, "loops": {},
            "pause": None, "history": [],
        }

    def start(self, rid, has_ui, existing_code, visual_source=None, *, auto=False,
              project=None, design_input=None, style=None):
        self.check_id(rid)
        state = self.load_state(rid) if self.state_path(rid).exists() else self.initial_state(rid, auto)
        if state["status"] != "preparing":
            raise FlowError(f"需求 {rid} 已经启动过")
        if auto and state["mode"] != "auto":
            raise FlowError("不能用 --auto 修改已固定的半自动模式")
        auto = state["mode"] == "auto"
        flags = {"has_ui": has_ui, "existing_code": existing_code, "tech_grade": None}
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
        errors = self.check_entry(rid, has_ui, auto, state)
        if has_ui:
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
        self.git.ensure_branch(engineering_quality.target_branch(rid))
        state.update(status="running", stage=self.next_stage(flags, None), flags=flags, warnings=warnings)
        state.setdefault("knowledge_commit", self.git.last_commit(KNOWLEDGE_DIR))
        if "knowledge_usage" in state and (self.root / ".git").exists():
            graph = knowledge_flow.run(KB_SCRIPT, self.root, "graph", "ensure")
            state["knowledge_graph"] = graph.get("status", "fallback")
            if state["knowledge_graph"] == "fallback":
                warnings.append("图谱不可用，改用源码检索。" + graph.get("reason", ""))
        self.append_history(state, {"stage": "entry", "result": "pass", "warnings": warnings})
        self.capture_baseline(state, "requirements")
        if has_ui:
            self.capture_baseline(state, "sources")
        self.schedule_confirmation(state)
        self.save_state(rid, state)
        return []

    def confirmation_files(self, state, kind):
        flags = state["flags"]
        if kind == "requirements":
            entry = self.config["entry"]
            req = self.req_dir(state["requirement_id"])
            files = product_records.paths(req, entry, "documents" not in state)
            if "documents" in state:
                # 启动后只核对已确认的原件，避免把后来补入或旧流程未封存的文件当成验收依据。
                baseline = state["baselines"].get(kind)
                files.extend([p for p in baseline["hashes"] if p.startswith("sources/")]
                             if baseline else product_sources(req))
            return files + (entry["ui_artifacts"] if flags["has_ui"] else [])
        if kind == "tech":
            return self.required_artifacts(self.stages["tech-design"], flags)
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
        if state.get("mode") != "semi" or state["status"] != "running":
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
            "reason": self.config["confirmations"][kind], "since": now_text(),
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
        return stages + [s for s in self.order[self.order.index(start):]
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
        if "technical_decisions" in state:
            # 状态先于两份导出落盘。即使某次写入中断，也无需重放回执。
            technical_decisions.export(self.req_dir(rid), state)
        base = {"requirement_id": rid, "status": state["status"], "mode": state.get("mode", "legacy"),
                "revision": state.get("revision", 0)}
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
        if state.get("revision_reason"):
            base["revision_reason"] = state["revision_reason"]
            if "impact" in state:
                base["impact"] = state["impact"]
        if state.get("decision"):
            base["decision"] = state["decision"]
        if state["status"] == "preparing":
            if "engineering" in state:
                base.update(self.project_setup())
            if red_lines.active(state):
                base["design_guards"] = {"guide": red_lines.GUIDE, "rules": "delivery-flow/red-lines.json"}
                base["skills"] = ["volvra-redline-assessment", "volvra-product-analytics-design"]
            return {**base, "action": "prepare", "stage": "entry", "owner": "volvra-product-owner",
                    "owner_skill": str(owner_skill_path("volvra-product-owner"))}
        if state["status"] in ("running", "paused"):
            changes = self.material_changes(state)
            changed = self.change_target(changes)
            if changed:
                if changed == "ux" and any(p.startswith("sources/design/") for p in changes):
                    base["design_hint"] = ("正式稿覆盖范围变化时，用 revise 的 ux 目标及 "
                                           "--design-input both|visual|interaction|partial|none 重新登记")
                return {**base, "action": "revision-required", "pause": state["pause"],
                        **self.impact(state, changed, changes)}
        if state["status"] == "paused":
            return {**base, "action": "paused", "pause": state["pause"]}
        if state["status"] != "running":
            return {**base, "action": state["status"]}
        stage = state["stage"]
        cfg = self.stage_config(stage, state["flags"])
        if "engineering" in state and stage in engineering_quality.BRANCH_STAGES:
            base["target_branch"] = engineering_quality.target_branch(rid)
            try:
                engineering_quality.check_branch(rid, self.git)
            except engineering_quality.BranchError as exc:
                return {**base, "action": "branch-required", "stage": stage, "reason": str(exc)}
        attempt = state["runs"].get(stage, 0) + 1
        self.check_handoff(state)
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
        if knowledge:
            action["knowledge"] = knowledge
        if stage == "test-case-review":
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
                if path.startswith(("sources/design/", "sources/reference/", "sources/reference.")):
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
        if "quality" in state:
            defect_tracking.dispatch(action, state)
            if state["flags"].get("quality_review") and "quality" in action:
                quality_tasks.dispatch(self.req_dir(rid), action, state)
        if red_lines.active(state):
            red_lines.dispatch(action, state, cfg)
            if state["flags"].get("red_line_scope"):
                red_line_review.dispatch(action, state)
        if "engineering" in state:
            engineering_quality.dispatch(action, state, cfg)
        return action

    def inputs(self, state):
        paths = ["prd.md"]
        if state["flags"]["has_ui"]:
            paths.extend(self.config["entry"]["ui_artifacts"])
            if "ux-design" in state["completed"]:
                paths.extend(material_paths(self.req_dir(state["requirement_id"]), "sources/design"))
        for name in state["completed"]:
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
            if record["stage"] in completed and record["revision"] == state["revision"]:
                completed.remove(record["stage"])
                for path, digest in record["files"].items():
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
        for rel in state.get("feedback", []):
            if rel in ("acceptance.md", engineering_quality.REVIEW, engineering_quality.BUILD):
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

    @serialized
    def record_evidence(self, rid, case, **options):
        state = self.load_state(rid)
        req = self.req_dir(rid)
        if "evidence" not in state:
            raise FlowError("旧流程未启用证据归档")
        self.check_baselines(state)
        try:
            if "engineering" in state and state["stage"] == "verification":
                engineering_quality.check_current(state, self.git)
                engineering_quality.check_evidence(req, state)
            result = qa_evidence.collect(req, state, case, **options)
            self.save_state(rid, state)
            data = qa_evidence.manifest(req, state, verify=False)
            qa_evidence.export(req, data)
        except (ValueError, OSError) as exc:
            raise FlowError(str(exc)) from exc
        return {**result, "case_status": next(c["status"] for c in data["cases"] if c["id"] == case)}

    @serialized
    def evidence_report(self, rid, recover=False):
        state = self.load_state(rid)
        if "evidence" not in state or not state.get("build_commit"):
            raise FlowError("当前需求还没有可查阅的取证构建")
        req = self.req_dir(rid)
        try:
            if recover:
                qa_evidence.recover(req, state)
            data = qa_evidence.manifest(req, state)
            if recover:
                self.save_state(rid, state)
            qa_evidence.export(req, data)
        except (ValueError, OSError) as exc:
            raise FlowError(str(exc)) from exc
        return data["cases"]

    @serialized
    def engineering_check(self, rid, kind, environment, command):
        state = self.load_state(rid)
        if state["status"] != "running" or state["stage"] != "build-check" or "engineering" not in state:
            raise FlowError("仅能在独立工程评审通过后的 build-check 阶段执行工程检查")
        self.check_baselines(state)
        self.check_handoff(state)
        try:
            engineering_quality.check_current(state, self.git)
            result = engineering_evidence.run(self.root, self.req_dir(rid), state, kind, environment, command)
        except ValueError as exc:
            raise FlowError(str(exc)) from exc
        state["engineering"]["results"][kind] = result
        self.save_state(rid, state)
        return result

    @serialized
    def complete(self, rid, stage):
        state = self.load_state(rid)
        if state["status"] != "running":
            raise FlowError(f"当前状态为 {state['status']}，不能完成阶段")
        if stage != state["stage"]:
            raise FlowError(f"当前阶段是 {state['stage']}，不是 {stage}")
        self.check_baselines(state)
        self.check_handoff(state)
        cfg = self.stage_config(stage, state["flags"])
        attempt = state["runs"].get(stage, 0) + 1
        path = self.req_dir(rid) / self.receipt_rel(stage, attempt)
        receipt = None
        if not path.is_file():
            errors = [f"缺少回执 {self.receipt_rel(stage, attempt)}"]
        else:
            try:
                receipt = load_json(path)
            except (json.JSONDecodeError, UnicodeError) as exc:
                errors = [f"回执不是合法 JSON：{exc}"]
            else:
                # 规划、缺陷和技术决策必须一起生效。被拒回执只保留本轮错误和尝试编号。
                candidate = deepcopy(state)
                candidate["runs"][stage] = attempt
                errors = self.validate_receipt(rid, candidate, stage, cfg, receipt)
                if not errors and "mode" in state:
                    errors = technical_decisions.update(candidate, receipt, now_text())
                    if not errors:
                        try:
                            red_lines.validate(self.req_dir(rid), candidate, receipt)
                        except (OSError, ValueError) as exc:
                            errors = [f"技术方案校验失败：{exc}"]
                if not errors:
                    try:
                        engineering_quality.validate(self.req_dir(rid), candidate, receipt, self.git)
                    except (OSError, ValueError) as exc:
                        errors = [f"工程质量校验失败：{exc}"]
        if errors:
            if "engineering" in state and stage in engineering_quality.BRANCH_STAGES:
                try:
                    engineering_quality.check_branch(rid, self.git)
                except engineering_quality.BranchError:
                    # 切回后仍可使用原回执。即使回执缺失或另有错误，也不消耗重试次数。
                    return False, errors, state
            state["runs"][stage] = attempt
            return self.reject(rid, state, stage, errors)
        return self.accept(rid, candidate, stage, cfg, receipt)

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

    def record_stage_documents(self, rid, state, stage, cfg, verdict):
        if "documents" not in state:
            if "mode" in state and stage == "ux-design" and verdict == "pass":
                self.capture_baseline(state, "ux")
            return
        paths = self.required_artifacts(cfg, state["flags"])
        generated = {}
        if stage == "tech-design" and state.get("technical_decisions"):
            generated = technical_decisions.rendered_files(state["technical_decisions"])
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
            if cfg.get("commit_required"):
                state["build_commit"] = receipt["commit"]
            if stage == "tech-design":
                flags["tech_grade"] = receipt["tech_grade"]
                if red_lines.active(state) and verdict == "pass":
                    flags["tech_review"] = receipt["tech_grade"] in ("standard", "full")
                    if flags.get("red_line_scope"):
                        flags["red_line_checks"] = bool(receipt["design_guards"]["red_lines"])
            self.record_stage_documents(rid, state, stage, cfg, verdict)
        pause_reason = None
        if verdict == "needs-human":
            pause_reason = "本阶段需要人决定"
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
                if cfg.get("on_fail"):
                    if state["stage"] == "test-planning":
                        state["completed"].remove("test-planning")
                        state["evidence"].pop("plan", None)
                    if state["stage"] == "tech-design":
                        state["baselines"].pop("tech", None)
                        state["completed"] = [s for s in state["completed"] if s not in ("tech-design", "tech-review")]
                    if state["stage"] == "fix":
                        state["completed"] = [s for s in state["completed"] if s not in ("verification", "ux-review")]
                    if "engineering" in state and state["stage"] in engineering_quality.AUTHORS:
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
            if cfg.get("terminal"):
                state["status"] = "awaiting-decision"
            else:
                following = cfg.get("next") or self.next_stage(flags, stage)
                if following is None:
                    state["status"] = "awaiting-decision"
                else:
                    state["stage"] = following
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
            state["pause"] = {"reason": pause_reason, "stage": stage, "decisions": decisions,
                              "needs_answer": verdict == "needs-human" or bool(decisions)
                                              or bool(usage and usage[-1].get("needs_review")), "since": now_text()}
        self.append_history(state, {"stage": stage, "result": verdict, "commit": receipt.get("commit"), "decisions": decisions})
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
        errors.extend(self.check_artifacts(rid, state, cfg, receipt))
        blocking_errors, must_fail = self.check_blocking(receipt["blocking_issues"], guarded=red_lines.active(state))
        errors.extend(blocking_errors)
        errors.extend(self.check_build(rid, state, cfg, receipt))
        errors.extend(self.check_clauses(rid, cfg))
        if stage == "test-case-review" and not errors:
            try:
                qa_evidence.check_plan(self.req_dir(rid), state)
                quality_gates.check_review(self.req_dir(rid), state, receipt)
                if state["flags"].get("red_line_scope"):
                    red_line_review.scope(self.req_dir(rid), state, receipt)
            except (ValueError, OSError) as exc:
                errors.append(str(exc))
        test_statuses = set()
        evidence = None
        gate = self.evidence_gate(state, cfg)
        if gate and not errors:
            req = self.req_dir(rid)
            try:
                if gate == "plan":
                    if receipt["verdict"] == "pass":
                        clauses = prd_clause_ids(section_text(read_text(req / "prd.md"), "9"))
                        state["evidence"]["plan"] = qa_evidence.plan(req, state, clauses)
                        if state["flags"].get("quality_review"):
                            quality_tasks.plan(state, receipt)
                        if state["flags"].get("red_line_scope"):
                            state["evidence"]["plan"]["planner"] = quality_tasks.executor(receipt)
                else:
                    evidence = qa_evidence.validate(req, state, stage)
                    test_statuses = {case["status"] for case in evidence["cases"]}
                    if gate == "release" and red_lines.active(state) and receipt["verdict"] == "pass":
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
                    if receipt["verdict"] == "pass" and disputed and not state.get("decision"):
                        raise ValueError("产品验收有未关闭的阻塞项，请登记缺陷，意见不一致时提交 needs-human 交负责人裁定")
                    if coordinated:
                        delivery = quality_tasks.board(req, state)
                    defect_tracking.verify(self.req_dir(rid), state, receipt, evidence, now_text())
                    if coordinated:
                        quality_tasks.finish(state, receipt, delivery, evidence)
                    must_fail = bool(defect_tracking.pending(bugs, "open", "reopened"))
                elif stage in ("fix", "implementation") and receipt["verdict"] == "pass":
                    defect_tracking.fixes(state, receipt, now_text())
                elif stage == "quality-review":
                    quality_tasks.review(req, state, receipt)
                    if state["flags"].get("red_line_checks"):
                        red_line_review.review(req, state, receipt, evidence)
                elif stage == "release-gate":
                    if state["flags"].get("red_line_checks"):
                        red_line_review.release(req, state, receipt)
                    if coordinated and quality_tasks.check_release(req, state):
                        test_statuses.add("unverified")
                        if red_lines.current(state).get("red_lines") and receipt["verdict"] == "pass":
                            raise ValueError("红线版本存在未验证专项或隔离降级，不得放行")
                    if defect_tracking.pending(bugs, "open", "reopened", "pending-retest"):
                        raise ValueError("仍有未消解的阻塞缺陷")
                    deferred = defect_tracking.pending(bugs, "deferred")
                    if deferred and receipt["verdict"] == "pass":
                        report = self.req_dir(rid) / qa_evidence.RELEASE
                        _, value, _ = evaluate_conclusion(report, cfg["conclusions"][0])
                        if value and value.startswith("建议放行"):
                            raise ValueError("有延期 P1 时不能建议无条件放行")
                        if set(deferred) - set(re.findall(defect_tracking.ID, read_text(report))):
                            raise ValueError(f"准出报告需逐项说明延期 P1 {deferred}")
            except (ValueError, OSError) as exc:
                errors.append(str(exc))
        errors.extend(self.check_conclusions(rid, cfg, receipt, must_fail, test_statuses,
                                             tracked="quality" in state and stage == "verification"))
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

    def check_conclusions(self, rid, cfg, receipt, must_fail, test_statuses, *, tracked=False):
        errors = []
        classes = []
        for rule in cfg.get("conclusions", []):
            cls, value, error = evaluate_conclusion(self.req_dir(rid) / rule["file"], rule)
            if error:
                errors.append(error)
            else:
                classes.append(cls)
                if rule["file"] == qa_evidence.RELEASE and "unverified" in test_statuses:
                    if value.startswith("建议放行") or (test_statuses == {"unverified"} and cls == "pass"):
                        errors.append("有未验证项不能直接建议放行，全部未验证时只能建议不放行")
        verdict = receipt["verdict"]
        if classes and verdict != "needs-human":
            failed = "fail" in classes or {"failed", "unstable"} & test_statuses or (tracked and must_fail)
            derived = "fail" if failed else "pass"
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
        reported = {ref for line in read_text(path).splitlines() if RESULT_PATTERN.search(line)
                    for ref in quality_gates.CLAUSE_PATTERN.findall(line)}
        missing = [clause for clause in ids if clause not in reported]
        if missing:
            return [f"以下条款在 {rule['file']} 中没有通过、未通过或未验证的结果：{', '.join(missing)}"]
        return []

    @serialized
    def pause(self, rid, reason):
        state = self.load_state(rid)
        if state["status"] != "running":
            raise FlowError(f"当前状态为 {state['status']}，不能暂停")
        state["status"] = "paused"
        state["pause"] = {"reason": reason, "stage": state["stage"], "decisions": [], "since": now_text()}
        self.append_history(state, {"stage": state["stage"], "result": "paused", "reason": reason})
        self.save_state(rid, state)
        return state

    @serialized
    def resume(self, rid, decision_text, confirm=None):
        state = self.load_state(rid)
        if state["status"] != "paused":
            raise FlowError(f"当前状态为 {state['status']}，没有需要恢复的暂停")
        pause = state["pause"] or {}
        stage = pause.get("stage")
        kind = pause.get("kind")
        decision_text = decision_text.strip()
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
        elif decision_text:
            state["decision"] = decision_text
        if stage:
            state["attempts"][stage] = 0
            state["loops"][stage] = 0
        if decision_text:
            path = self.flow_dir(rid) / DECISIONS_NAME
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("a", encoding="utf-8") as handle:
                handle.write(f"\n## {now_text()} {kind or stage}\n\n{decision_text}\n")
        state["status"] = "running"
        state["pause"] = None
        self.append_history(state, {"stage": stage, "result": "resumed", "kind": kind})
        self.schedule_confirmation(state)
        self.save_state(rid, state)
        return state

    @serialized
    def revise(self, rid, target, reason, *, refresh_knowledge=False, design_input=None, visual_source=None, style=None):
        """默认保留知识版本。人明确要求更新时只能从需求确认开始重新走流程。"""
        state = self.load_state(rid)
        if "mode" not in state or state["status"] not in ("paused", "running"):
            raise FlowError("只能修订已启动且尚未结束的双模式流程")
        if state["pause"] and not state["pause"].get("kind"):
            raise FlowError("请先处理当前异常或授权暂停")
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
        if refresh_knowledge:
            if target != "requirements":
                raise FlowError("更换知识版本必须从需求修订开始")
            blocks, _ = self.project_checks()
            if blocks:
                raise FlowError("、".join(blocks))
            new = self.git.last_commit(KNOWLEDGE_DIR)
            state["impact"].update(previous_knowledge_commit=state.get("knowledge_commit"), knowledge_commit=new)
            state["knowledge_commit"] = new
        self.append_history(state, {
            "stage": state["stage"], "result": "revised", "reason": reason, **state["impact"],
            "revision": state["revision"], "previous_build": state["build_commit"],
            "confirmations": state["confirmations"].copy(),
        })
        state.pop("feedback", None)
        state.pop("decision", None)
        state.update(revision=state["revision"] + 1, revision_reason=reason, completed=[], attempts={}, loops={},
                     pause=None, build_commit=None)
        if "engineering" in state:
            state["engineering"].pop("results", None)
        if "evidence" in state:
            state["evidence"].pop("plan", None)
        if "quality" in state:
            defect_tracking.revise(state, reason, now_text())
            state["quality"].pop("delivery", None)
            state["quality"].pop("product_issues", None)
        state["flags"]["tech_grade"] = None
        state["flags"].pop("tech_review", None)
        state["flags"].pop("red_line_checks", None)
        if red_lines.active(state):
            state["design_guards"].pop("executors", None)
        state["baselines"].pop("tech", None)
        if target == "tech":
            state.update(status="running", stage="tech-design",
                         completed=["ux-design"] if state["flags"]["has_ui"] else [])
        elif target == "requirements":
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
        if state["status"] in ("aborted", "awaiting-decision"):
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
        for receipt in self.report_receipts(rid):
            skipped += len(receipt["skipped"])
            blocking += len(receipt["blocking_issues"])
        quality = defect_tracking.metrics(state) if "quality" in state else {}
        if state.get("quality", {}).get("feedback"):
            quality["feedback"] = quality_feedback.summary(state)
        if state["flags"].get("red_line_scope") and red_lines.current(state):
            quality["red_lines"] = red_line_review.metrics(state)
        if state.get("quality", {}).get("delivery") and "verification" in completed:
            delivery = state["quality"]["delivery"]
            quality["tasks"] = {k: t.get("result", "skipped") for k, t in delivery["tasks"].items()}
            quality["review_returns"] = sum(e["stage"] == "quality-review" and e["result"] == "fail" for e in history)
        return {
            "requirement_id": rid,
            "status": state["status"],
            "mode": state.get("mode", "legacy"),
            "total_seconds": round(total),
            "human_wait_seconds": round(human_wait),
            "stage_seconds": {stage: round(seconds) for stage, seconds in stage_seconds.items()},
            "runs": dict(state["runs"]),
            "gate_failures": results.count("gate-fail"),
            "loop_backs": results.count("fail"),
            "pauses": resumed + (1 if state["status"] == "paused" else 0),
            "human_decisions": sum(len(entry.get("decisions", [])) for entry in history)
                               + sum(e["result"] == "resumed" and bool(e.get("kind")) for e in history),
            "first_pass_rate": round(len(first_pass) / len(completed) * 100, 1) if completed else None,
            "skipped_skills": skipped,
            "blocking_issues": blocking,
            **({"design_guards": red_lines.summary(state)} if red_lines.current(state) else {}),
            **({"engineering": engineering_metrics.summary(state["engineering"])} if "engineering" in state else {}),
            **({"quality": quality} if quality else {}),
            **({"knowledge": knowledge_flow.summary(state)} if "knowledge_usage" in state else {}),
        }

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
        metrics = self.metrics(rid)
        lines = [
            f"需求：{rid}",
            f"模式：{metrics['mode']}，修订轮次：{state.get('revision', 0)}",
            f"状态：{state['status']}，当前阶段：{state['stage']}",
            f"标志：{json.dumps(state['flags'], ensure_ascii=False)}",
            f"当前构建：{state['build_commit'] or '无'}",
            f"知识库版本：{state.get('knowledge_commit') or '无'}",
        ]
        lines.extend(f"- 警告：{warning}" for warning in state.get("warnings", []))
        if stats := metrics.get("knowledge"):
            lines.append(f"知识投递 {stats['delivered']} 条次，预算未容纳 {stats['omitted']} 条次。"
                         f"反馈采纳 {stats['used']}，有误 {stats['error']}，漏检 {stats['missed']}，未用 {stats['unused']}")
        if state.get("engineering", {}).get("trend"):
            lines.extend(engineering_metrics.report(state["engineering"]))
        if state.get("evidence", {}).get("runs"):
            lines.append("测试证据：quality/evidence/index.html（历史记录见 manifest.json）")
        quality = metrics.get("quality", {})
        if "red_lines" in quality:
            lines.extend(red_line_review.report(quality["red_lines"]))
        if guards := metrics.get("design_guards"):
            modes = {key: red_lines.MODES[value] for key, value in guards["modes"].items()}
            lines.append(f"工程范围 {red_lines.SCOPES[guards['scope']]}，适用红线 {'、'.join(guards['red_lines']) or '无'}，"
                         f"必验决定 {'、'.join(guards['required_decisions']) or '无'}")
            lines.append(f"产品埋点 {modes['product']}，技术观测 {modes['technical']}，故障应对 {modes['resilience']}")
        if tasks := quality.get("tasks"):
            lines.append("专项任务：" + "、".join(f"{k} {v}" for k, v in tasks.items()))
            lines.append(f"质量交付退回补正 {quality['review_returns']} 次")
        if feedback := quality.get("feedback"):
            lines += ["", f"## 上线反馈 {feedback['version']}（{feedback['released_on']} 至 {feedback['through']}）"]
            for key, item in feedback["rates"].items():
                value = "无样本" if item["rate"] is None else f"{item['rate']:.1%}"
                lines.append(f"- {quality_feedback.LABELS[key]} {value}（{item['numerator']}/{item['denominator']}）")
            for item in feedback["actions"]:
                lines.append(f"- {item['id']} {item.get('owner', '')} {item['action']}")
        if plan := quality.get("plan"):
            lines.append(f"用例规划：{plan['clauses']} 条验收条款，{plan['cases']} 条用例，"
                         f"{plan['rules']} 条关键规则，{plan['faults']} 种错误实现")
        if verified := quality.get("verified"):
            lines.append(f"当前构建验证：通过 {verified.get('passed', 0)}，失败 {verified.get('failed', 0)}，"
                         f"不稳定 {verified.get('unstable', 0)}，未验证 {verified.get('unverified', 0)}")
        bugs = state.get("quality", {}).get("defects", {})
        if bugs:
            lines += ["", "## 缺陷追踪"]
            for key, bug in bugs.items():
                events = "、".join(f"{defect_tracking.LABELS[e['status']]}（{e['build'][:7]}）" for e in bug["history"])
                lines.append(f"- {key} {bug['severity']} {bug['report']['title']} {events}")
        if "technical_decisions" in state:
            count = len(state["technical_decisions"]["decisions"])
            lines.append(f"技术决策：{count} 项，见 engineering/technical-decisions.md 和 .json")
        if "documents" in state:
            lines += ["", "## 当前交付文件", *self.current_documents(state)]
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
            if entry.get("reason"):
                lines.append(f"    - {entry['reason']}")
            if entry.get("affected_stages"):
                lines.append("    - 影响阶段：" + "、".join(entry["affected_stages"]))
            for reason in entry.get("reasons", []):
                lines.append(f"    - {reason}")
        skipped = []
        for receipt in self.report_receipts(rid):
            for item in receipt["skipped"]:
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
    preflight.add_argument("--auto", action="store_true", help="已有状态时沿用原模式")

    check = sub.add_parser("engineering-check", help="从待提测提交的独立副本执行并归档一项工程检查")
    check.add_argument("requirement")
    check.add_argument("--kind", required=True, choices=engineering_evidence.REQUIRED + engineering_evidence.OPTIONAL)
    check.add_argument("--environment", required=True)
    check.add_argument("argv", nargs="+", help="用 -- 分隔后显式传入与设计一致的命令和参数")

    prepare = sub.add_parser("prepare", help="产品分析前保存运行模式")
    prepare.add_argument("requirement")
    prepare.add_argument("--auto", action="store_true", help="启用全自动模式，默认半自动")

    start = sub.add_parser("start", help="执行入口门禁并创建流程状态")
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
    restore = sub.add_parser("restore", help="校验并导出历史文件到需求目录外的新目录")
    restore.add_argument("requirement")
    restore.add_argument("record", type=int, help="history 中的记录编号")
    restore.add_argument("--output", type=Path, required=True, help="尚不存在的目录")
    restore.add_argument("--path", help="只导出记录中的一个文件")

    complete = sub.add_parser("complete", help="校验当前阶段的回执和产物并推进")
    complete.add_argument("requirement")
    complete.add_argument("stage")

    collect = sub.add_parser("evidence", help="执行单条测试或导入本次执行的原始证据")
    collect.add_argument("requirement")
    collect.add_argument("case", help="规划中的用例编号，如 TC-01")
    collect.add_argument("--build", required=True, help="被测构建对应的提交号")
    collect.add_argument("--environment", required=True, help="设备、系统、配置和数据条件")
    collect.add_argument("--summary", required=True, help="检查内容、实际观察或未验证的原因")
    collect.add_argument("--readback", type=Path, help="回读结果 JSON，含 expected 和 actual")
    collect.add_argument("--screenshot", type=Path, action="append", help="PNG/JPEG 截图，可多次指定")
    collect.add_argument("--recording", type=Path, action="append", help="MP4/WebM 录屏，可多次指定")
    collect.add_argument("--log", type=Path, help="手动导入的原始执行日志")
    collect.add_argument("--android", help="使用 adb 在指定序列号的设备上截取前后画面")
    collect.add_argument("--record", action="store_true", help="为 Android 测试录屏")
    collect.add_argument("--timeout", type=int, default=300, help="命令超时秒数")
    source = collect.add_mutually_exclusive_group(required=True)
    source.add_argument("--status", choices=("passed", "failed", "unverified"), help="导入执行判定")
    source.add_argument("--exec", dest="test_command", nargs=argparse.REMAINDER,
                        help="末尾指定测试程序和参数，自动采集日志与退出码")
    report = sub.add_parser("evidence-report", help="校验原件并重建证据清单、判定表和离线报告")
    report.add_argument("requirement")
    report.add_argument("--recover", action="store_true", help="保留中断的原件并登记为未验证或失败")

    feedback = sub.add_parser("quality-feedback", help="登记已核实的上线反馈快照，保留历史，不改变放行决定")
    feedback.add_argument("requirement")
    feedback.add_argument("--file", type=Path, required=True)

    pause = sub.add_parser("pause", help="暂停流程")
    pause.add_argument("requirement")
    pause.add_argument("--reason", required=True)

    resume = sub.add_parser("resume", help="人确认后恢复流程")
    resume.add_argument("requirement")
    resume.add_argument("--decision", type=Path, help="非空 UTF-8 决定记录文件")
    resume.add_argument("--confirm", choices=("requirements", "style", "ux"), help="按 pause.kind 显式答复")

    revise = sub.add_parser("revise", help="修订需求、体验设计或技术方案，撤销受影响的确认")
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
    return parser


def dispatch(flow, args):
    rid = args.requirement
    if args.command == "preflight":
        errors, warnings = flow.preflight(rid, args.ui, args.auto)
        print_json({"ok": not errors, "errors": errors, "warnings": warnings,
                    **(flow.project_setup() if errors else {})})
        return 0 if not errors else 1
    if args.command == "prepare":
        flow.prepare(rid, args.auto)
        print_json(flow.next_action(rid))
        return 0
    if args.command == "start":
        errors = flow.start(rid, args.ui, args.existing_code, args.visual_source, auto=args.auto,
                            project=args.project, design_input=args.design_input, style=args.style)
        if errors:
            print_json({"ok": False, "errors": errors, **flow.project_setup()})
            return 1
        print_json({"ok": True, "warnings": flow.load_state(rid)["warnings"], "next": flow.next_action(rid)})
        return 0
    if args.command == "next":
        print_json(flow.next_action(rid))
        return 0
    if args.command == "engineering-check":
        result = flow.engineering_check(rid, args.kind, args.environment, args.argv)
        print_json(result)
        return 0 if result["status"] == "passed" else 1
    if args.command == "history":
        print_json(flow.document_history(rid, args.path))
        return 0
    if args.command == "restore":
        print_json(flow.restore(rid, args.record, args.output, args.path))
        return 0
    if args.command == "evidence":
        result = flow.record_evidence(
            rid, args.case, build=args.build, environment=args.environment, summary=args.summary,
            status=args.status, command=args.test_command, android=args.android, record=args.record,
            timeout=args.timeout, log=args.log, readback=args.readback,
            screenshot=args.screenshot, recording=args.recording)
        print_json(result)
        return 0 if result["case_status"] == "passed" else 1
    if args.command == "evidence-report":
        print_json({"cases": flow.evidence_report(rid, args.recover), "report": "quality/evidence/index.html"})
        return 0
    if args.command == "quality-feedback":
        print_json(flow.feedback(rid, load_json(args.file)))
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
        decision = args.decision.read_text(encoding="utf-8-sig") if args.decision else ""
        flow.resume(rid, decision, args.confirm)
        print_json(flow.next_action(rid))
        return 0
    if args.command == "revise":
        flow.revise(rid, args.target, args.reason, refresh_knowledge=args.refresh_knowledge,
                    design_input=args.design_input, visual_source=args.visual_source, style=args.style)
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
    except (FlowError, document_history.HistoryError, OSError, UnicodeError, json.JSONDecodeError) as exc:
        print_json({"ok": False, "errors": [str(exc)]})
        return 2


if __name__ == "__main__":
    sys.exit(main())
