"""从体验稿固定动效编号，按同一版清单核对工程、用例和还原走查。"""
import re
import sys

import document_history
import evidence_media
import change_scope
from flow_git import FlowError, GitOps
from quality_gates import fields, meaningful


SPEC = "experience/motion-spec.md"
INTERACTION = "experience/interaction-spec.md"
SKILL = "volvra-motion-design"
GUIDE = "docs/design/motion.md"
SELF = "engineering/volvra-code-review.md"
REVIEW = "experience/volvra-design-fidelity-review.md"
DESIGN = ("编号", "来源", "场景与触发条件", "目的", "起止状态", "时长", "缓动", "打断行为", "减少动态效果")
ID = r"M(?:0[1-9]|[1-9][0-9]+)"


def _prior(state, stage):
    key = "author" if stage in change_scope.AUTHORS else stage
    return state.get("motion_bank", {}).get(key, {}) if change_scope.enabled(state) else {}


def _combine(state, rows, ids, label, build, *, req=None):
    prior = _prior(state, state["stage"])
    coverage(ids, set(prior) | rows.keys(), label)
    if req is not None and rows and state.get("path_checks_version") == 1:
        _check_locations(req, rows, build)
    if change_scope.enabled(state):
        key = "author" if state["stage"] in change_scope.AUTHORS else state["stage"]
        bank = state.setdefault("motion_bank", {}).setdefault(key, {})
        for name, row in rows.items():
            missing_proof = (key == "ux-review" and state.get("visual_checks_version") == 1
                             and "observation" not in row)
            if row["判定"] == "通过" and not missing_proof:
                bank[name] = {"build": build, "row": row}
            else:
                bank.pop(name, None)


def dispatch(action, state):
    if "motion_version" not in state or not state["flags"]["has_ui"]:
        return
    ids = state["flags"].get("motion_ids")
    if action["stage"] == "ux-design":
        action["motion"] = {"guide": GUIDE, "spec": SPEC, "skip_skill": SKILL}
    elif ids:
        action["motion"] = {"guide": GUIDE, "spec": SPEC, "ids": ids}
        if state.get("visual_checks_version") == 1 and action["stage"] == "ux-review":
            action["motion"].update(visual_checks_version=1, receipt_field="motion_checks")
        if state.get("routing", {}).get("ui_scope") == "reuse" and SPEC not in action["inputs"]:
            action["inputs"].append(SPEC)
        if change_scope.enabled(state) and action["stage"] in (*change_scope.AUTHORS, "ux-review"):
            prior = _prior(state, action["stage"])
            action["motion"]["required_ids"] = sorted(set(ids) - prior.keys())
            action["motion"]["inherited"] = {k: v["build"] for k, v in prior.items()}
        if "ux-review" in state["completed"]:
            action["motion"]["ux_unverified"] = state["quality"]["delivery"]["motion_unverified"]


def _read(req, name):
    try:
        return document_history.local(req, name).read_text(encoding="utf-8-sig")
    except (OSError, document_history.HistoryError) as exc:
        raise ValueError(f"无法读取 {name}：{exc}") from exc


def _specific(value):
    return meaningful(value) and value.strip() not in (
        "无", "略", "同上", "不适用", "通过", "未通过", "未验证", "已实现", "已完成", "已验证")


def _rows(text, title, columns, *, allow_empty=False):
    parts = re.split(rf"^##[ \t]+{title}[ \t]*$", text, flags=re.M)
    if len(parts) != 2:
        raise ValueError(f"请填写唯一的「## {title}」")
    section = re.split(r"^#{1,3}[ \t]", parts[1], maxsplit=1, flags=re.M)[0]
    table = [[v.strip() for v in line.strip().removeprefix("|").removesuffix("|").split("|")]
             for line in section.splitlines() if "|" in line]
    if (len(table) < (2 if allow_empty else 3) or tuple(table[0]) != columns or len(table[1]) != len(columns)
            or not all(re.fullmatch(r":?-+:?", v) for v in table[1])):
        raise ValueError(f"{title}须有数据行，表头为 {' | '.join(columns)}")
    rows = {}
    for row in table[2:]:
        key = row[0]
        if len(row) != len(columns) or not re.fullmatch(ID, key) or key in rows:
            raise ValueError(f"{title}列数错误、编号无效或重复：{key}")
        item = dict(zip(columns, row))
        for column, value in item.items():
            if column == "判定":
                if value not in ("通过", "未通过", "未验证"):
                    raise ValueError(f"{title} {key} 判定须为通过、未通过或未验证")
            elif not _specific(value):
                raise ValueError(f"{title} {key} 须填写「{column}」")
        rows[key] = item
    return rows


def coverage(expected, actual, label):
    missing = set(expected) - set(actual)
    extra = set(actual) - set(expected)
    if missing or extra:
        raise ValueError(f"{label}与动效清单不符，缺少 {sorted(missing)}，多出 {sorted(extra)}")


def _location(root, key, value):
    label = f"动效 {key} 实现位置"
    value = value.replace("`", "").replace("\\", "/").removeprefix("./")
    match = re.fullmatch(r"(.+?)(?:(?::|#L)([0-9]+)|(?:#|\s+)([^\s/#:]+))", value)
    if not match:
        raise ValueError(f"{label} 请写项目相对路径和符号或行号，如 ui/FilterPanel.ts open")
    path, line, symbol = match.groups()
    try:
        file = document_history.local(root, path)
    except (document_history.HistoryError, OSError, ValueError) as exc:
        raise ValueError(f"{label} 须指向项目内的普通源码文件") from exc
    if (path.split("/")[0].lower() in (".git", ".volvra", "workspace") or not file.is_file()
            or file.suffix.lower() in (".md", ".rst", ".txt", ".log")):
        raise ValueError(f"{label} 须指向实际项目源码，找不到可用文件 {path}")
    return path, line, symbol


def _check_locations(req, rows, commit):
    root = req.parents[1]
    locations = {key: _location(root, key, row["实现位置"]) for key, row in rows.items()}
    # 同一文件的多个动作共用一次读取。只采信回执提交中的普通文件，忽略未提交或被 Git 忽略的内容。
    paths = {path for path, _, _ in locations.values()}
    try:
        sources = dict(GitOps(root).small_text_files(commit, paths, sys.maxsize))
    except FlowError as exc:
        raise ValueError("无法核对动效实现位置，请检查提交号及项目仓库") from exc
    for key, (path, line, symbol) in locations.items():
        label = f"动效 {key} 实现位置 {path}"
        text = sources.get(path, "")
        if not text.strip() or "\0" in text:
            raise ValueError(f"{label} 在本次提交中缺少可读的 UTF-8 源码")
        if line is not None:
            number = int(line)
            lines = text.splitlines()
            if not 1 <= number <= len(lines) or not lines[number - 1].strip():
                raise ValueError(f"{label} 的第 {line} 行越界或为空")
        elif not re.search(r"(?<!\w)" + re.escape(symbol) + r"(?!\w)", text):
            raise ValueError(f"{label} 找不到符号 {symbol}")


def _design(req, state, receipt):
    interaction = _read(req, INTERACTION)
    refs = re.findall(r"动效\[([^\]\n]*)\]", interaction)
    skips = [x for x in receipt["skipped"] if x.get("skill") == SKILL]
    if skips:
        if SPEC in receipt["artifacts"] or refs or "motion-spec.md" in interaction:
            raise ValueError("已引用或交付动效清单，不能同时跳过动效设计")
        if len(skips) != 1 or not _specific(skips[0].get("reason")):
            raise ValueError("请在 skipped 中说明一次跳过动效设计的具体理由")
        return
    if SPEC not in receipt["artifacts"]:
        raise ValueError(f"有动效请交付 {SPEC}，无动效在 skipped 中说明跳过 {SKILL} 的理由")
    rows = _rows(_read(req, SPEC), "动效清单", DESIGN)
    coverage(rows, refs, f"{INTERACTION} 中的动效引用")
    state["flags"]["motion_ids"] = list(rows)


def reuse(req, ids):
    rows = _rows(_read(req, SPEC), "动效清单", DESIGN)
    coverage(ids, rows, "页面契约中的动效引用")
    return list(rows)


def case_ids(case, body, tags, *, has_design):
    lines = re.findall(r"^-[ \t]*动效[：:][ \t]*(.*)$", body, re.M)
    # 纯回归可以对原有动效取证，不要求为本次改动新增设计清单。
    if not lines and (not has_design or "motion" not in tags):
        return []
    if len(lines) != 1 or "motion" not in tags:
        raise ValueError(f"{case} 动效用例须同时填写 motion 取证标签和一行「- 动效：M01、M02」")
    ids = re.split(r"[,，、\s]+", lines[0].strip())
    if len(ids) != len(set(ids)) or not all(re.fullmatch(ID, key) for key in ids):
        raise ValueError(f"{case} 动效编号无效或重复")
    return ids


def _observations(req, state, receipt, rows):
    # qa_evidence 在解析用例时导入本模块，延迟到走查时取通用摘要函数。
    from qa_evidence import digest
    checks = receipt.get("motion_checks", {})
    if not isinstance(checks, dict):
        raise ValueError("motion_checks 须按动效编号填写")
    expected = {key for key, row in rows.items() if row["判定"] == "通过"}
    coverage(expected, checks, "走查实测 motion_checks")
    design = _rows(_read(req, SPEC), "动效清单", DESIGN)
    folder = f"flow/screens/{state['revision']}/{state['build_commit']}/ux-review/"
    recordings = {}
    for key, item in checks.items():
        if key not in design or not isinstance(item, dict) or item.get("trigger") != design[key]["场景与触发条件"]:
            raise ValueError(f"动效 {key} trigger 与动效清单不符")
        for field in ("start", "end", "interrupt", "reduced", "recording"):
            if not _specific(item.get(field)):
                raise ValueError(f"动效 {key} 须具体记录 {field}")
        name = item["recording"]
        if not name.startswith(folder):
            raise ValueError(f"动效 {key} 录屏须在 {folder}")
        if name not in recordings:
            try:
                path = document_history.local(req, name)
                evidence_media.check_media(path, min_frames=2)
                recordings[name] = digest(path)
            except (document_history.HistoryError, ValueError, OSError) as exc:
                raise ValueError(f"动效 {key} 录屏不可用：{exc}") from exc
        rows[key]["observation"] = dict(item, sha256=recordings[name])
    for key, prior in _prior(state, "ux-review").items():
        if key not in rows:
            observed = prior.get("row", {}).get("observation")
            if not observed:
                raise ValueError(f"动效 {key} 缺少原录屏，须重新走查")
            recordings[observed["recording"]] = observed["sha256"]
    state["quality"]["delivery"]["motion_recordings"] = recordings


def validate(req, state, receipt):
    if "motion_version" not in state or receipt["verdict"] == "needs-human":
        return
    stage = state["stage"]
    passed = receipt["verdict"] == "pass"
    ids = state["flags"].get("motion_ids")
    if stage == "ux-design" and passed:
        _design(req, state, receipt)
    elif not ids:
        return
    elif stage in ("implementation", "fix") and passed:
        rows = _rows(_read(req, SELF), "动效自查", ("编号", "实现位置", "判定", "自查依据"),
                     allow_empty=set(ids) == _prior(state, stage).keys())
        for key, row in rows.items():
            if row["判定"] != "通过":
                raise ValueError(f"动效 {key} 工程自查{row['判定']}，不能交付")
        _combine(state, rows, ids, SELF, receipt.get("commit"), req=req)
    elif stage == "ux-review":
        text = _read(req, REVIEW)
        if fields(text, ("动效构建",), REVIEW)["动效构建"] != state["build_commit"]:
            raise ValueError("动效验收须绑定当前完整构建号")
        rows = _rows(text, "动效验收", ("编号", "判定", "走查依据"),
                     allow_empty=set(ids) == _prior(state, stage).keys())
        if passed and state.get("visual_checks_version") == 1:
            coverage(ids, set(_prior(state, stage)) | rows.keys(), REVIEW)
        gaps = [key for key, row in rows.items() if row["判定"] == "未验证"]
        failed = [key for key, row in rows.items() if row["判定"] == "未通过"]
        code = receipt["conclusions"][REVIEW]
        if failed and code != "fail":
            raise ValueError(f"动效 {failed} 未通过，须打回修复")
        if gaps and code == "pass":
            raise ValueError(f"动效 {gaps} 未验证，不能报走查通过")
        if passed and state.get("visual_checks_version") == 1:
            _observations(req, state, receipt, rows)
        _combine(state, rows, ids, REVIEW, state["build_commit"])
        if passed:
            state["quality"]["delivery"]["motion_unverified"] = gaps
    elif stage == "release-gate":
        from qa_evidence import digest
        for path, checksum in state["quality"]["delivery"].get("motion_recordings", {}).items():
            try:
                if digest(document_history.local(req, path)) != checksum:
                    raise ValueError(f"动效录屏已变化，请重新走查 {path}")
            except (document_history.HistoryError, OSError) as exc:
                raise ValueError(f"动效录屏缺失 {path}") from exc
        gaps = state["quality"]["delivery"]["motion_unverified"]
        if gaps:
            name = "quality/volvra-release-gate.md"
            # 自动生成的 QA 判定表也含动效编号，不能据此认定已披露体验走查缺口。
            notes = re.findall(r"^-[ \t]*动效走查未验证[：:][ \t]*(.+)$", _read(req, name), re.M)
            mentioned = re.findall(rf"(?<![A-Za-z0-9_]){ID}(?![A-Za-z0-9_])", " ".join(notes))
            if receipt["conclusions"][name] == "pass" or set(gaps) != set(mentioned):
                raise ValueError(f"准出报告须披露体验未验证的动效 {gaps}，不能建议无条件放行")
