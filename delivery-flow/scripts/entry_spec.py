"""按本次入口材料解析验收依据。读原件与已登记路由，不写入流程状态。"""
import re

import document_history
import motion_checks
import page_fidelity
import product_records
import quality_gates
import receipt_protocol
import red_lines
import requirement_coverage
import requirement_plan


PRIMARY = {"change": "change.md", "brief": "prd.md", "full": "prd.md", "defect": "bug.md"}
FIELDS = {
    "change": ("来源", "旧值", "新值", "范围", "不变项", "风险排除", "撤回方法"),
    "brief": ("状态", "目标", "范围", "规则", "异常", "不变项", "风险"),
    "defect": ("来源", "版本", "实际结果", "期望结果", "期望依据", "初始条件", "恢复边界"),
}


def path(state):
    if "routing" not in state:
        return "prd.md"
    profile = state["routing"]["entry_profile"]
    if profile not in PRIMARY:
        raise ValueError(f"未知入口格式 {profile}")
    return PRIMARY[profile]


def _sources(req, ui):
    """正式稿由新设计单独封存。复用界面则在需求快照中保留旧稿。"""
    sources = []
    for file in (req / "sources").rglob("*"):
        rel = file.relative_to(req).as_posix()
        if (not file.is_file() or any(part.startswith(".") for part in rel.split("/"))
                or rel.startswith(("sources/reference/", "sources/reference."))
                or (ui != "reuse" and rel.startswith("sources/design/"))):
            continue
        if document_history.local(req, rel).stat().st_size:
            sources.append(rel)
    return sorted(sources)


def paths(req, state, entry):
    route = state["routing"]
    ui = route["ui_scope"]
    files = (product_records.paths(req, entry) if route["entry_profile"] in ("brief", "full")
             else [path(state)])
    files.extend(_sources(req, ui))
    if requirement_coverage.enabled(route):
        files.extend(requirement_coverage.FILES)
        if base := state.get("flags", {}).get("coverage_base"):
            files.append(requirement_plan.base_path(base))
    if ui != "none":
        files.append(page_fidelity.INTENT)
    if ui == "design":
        files.extend(entry["ui_artifacts"])
    if ui == "reuse":
        files.append(page_fidelity.CONTRACT)
        flags = state.get("flags", {})
        files.extend(flags.get("page_refs", []))
        if flags.get("motion_ids"):
            files.append(motion_checks.SPEC)
    return list(dict.fromkeys(files))


def _read(req, name):
    try:
        text = document_history.local(req, name).read_text(encoding="utf-8-sig")
    except (OSError, document_history.HistoryError) as exc:
        raise ValueError(f"缺少或无法读取 {name}，请检查文件及路径") from exc
    if not text.strip():
        raise ValueError(f"{name} 为空")
    return text


def _clauses(text, profile, *, covered=False):
    if covered:
        return list(requirement_coverage.assertions(text, profile))
    if profile == "full":
        ids = product_records.prd_clause_ids(product_records.section_text(text, "9"))
        if not ids:
            raise ValueError("PRD 第 9 节缺少有效验收条款")
        return ids
    parts = re.split(r"^##[ \t]+验收要点[ \t]*$", text, flags=re.M)
    if len(parts) != 2:
        raise ValueError("请填写唯一的「## 验收要点」")
    body = re.split(r"^#{1,2}[ \t]", parts[1], maxsplit=1, flags=re.M)[0]
    ids = []
    for line in body.splitlines():
        row = re.match(r"^[ \t]*-[ \t]+(\d+\.\d+\.\d+)(?:[ \t]+|[：:])(.*)$", line)
        if not row:
            if re.match(r"^[ \t]*-?[ \t]*\d+\.", line):
                raise ValueError(f"验收要点须写三段条款号和断言：{line}")
            continue
        number, assertion = row.groups()
        if product_records.RETIRED_CLAUSE.match(line, row.end(1)):
            continue
        if number in ids or not quality_gates.meaningful(assertion) or assertion.strip() in ("无", "通过"):
            raise ValueError(f"验收条款 {number} 重复或缺少具体断言")
        ids.append(number)
    if not ids:
        raise ValueError("验收要点缺少有效条款，如「- 4.1.1 点击后打开帮助页」")
    return ids


def clauses(req, state):
    route = state["routing"]
    return _clauses(_read(req, path(state)), route["entry_profile"], covered=requirement_coverage.enabled(route))


def _rules(text, route):
    actual = red_lines.prd_rules(text, PRIMARY[route["entry_profile"]])
    expected = set(route["red_lines"])
    if actual != expected:
        raise ValueError(f"入口材料适用红线 {sorted(actual)} 与分流 {sorted(expected)} 不一致，请复核并修订")
    # 单独声明和“适用红线”行末附注都沿用存量写法。其他段落引用知识库不代表适用。
    notes = re.findall(r"(?:^[ \t]*(?:[-*+][ \t]*)?|[；;][ \t]*)项目红线(?:[：:]|[ \t]+)(.*)$",
                       text.replace("**", ""), re.M)
    project = set(re.findall(r"KB-[a-z]+-\d{4}(?!\d)", "\n".join(notes)))
    if project != set(route["project_red_lines"]):
        raise ValueError("入口材料的项目红线与分流不一致，请在「项目红线」逐项注明知识库编号并复核分流")
    return sorted(actual)


def rules(req, state):
    return _rules(_read(req, path(state)), state["routing"])


def _brief_review(req, git, state, entry, files, text):
    rule = entry["prd_review"]
    file = rule["file"] if rule["file"] in files else product_records.ALIASES[rule["file"]]
    review = _read(req, file)
    errors = product_records.check(req, git, state, files, text, review)
    if errors:
        raise ValueError("、".join(errors))
    current = product_records.latest_review(review)
    result, value, error = receipt_protocol.evaluate_conclusion(
        req / file, dict(rule, unique=True, label="结论"), current)
    if result != "pass":
        raise ValueError(error or f"简版规格评审未通过：{value}")
    if "未隔离作者上下文" in value or re.search(r"^[ \t*-]*隔离情况\**[ \t]*[：:]\**[ \t]*未隔离", current, re.M):
        raise ValueError("简版规格须由独立评审者核对")
    revision = quality_gates.fields(current, ("需求修订",), file)["需求修订"]
    if revision != str(state.get("entry_revision", 0)):
        raise ValueError("简版规格评审与本轮需求修订号不符")
    return current


def _pages(req, git, state, entry, flags, text, ids, review, files):
    route = state["routing"]
    ui = route["ui_scope"]
    if ui == "none":
        return
    profile = route["entry_profile"]
    if profile == "full" and ui == "design":
        # 完整 PRD 在原入口执行原意核对、假设及评审校验。
        pages = page_fidelity.intent_ids(req)
    else:
        if ui == "design":
            for name in entry["ui_artifacts"]:
                _read(req, name)
        assumptions = []
        if profile == "full":
            name = product_records.REVIEW
            review = product_records.latest_review(_read(req, name if name in files else product_records.ALIASES[name]))
            assumptions = product_records.table_column(product_records.section_text(text, "8"), "当前假设")
        sources = [name for name in files if name.startswith("sources/") and not name.startswith("sources/design/")]
        if not sources and profile in ("change", "defect"):
            sources.append(path(state))
        pages = page_fidelity.entry(req, git, state, review, sources, ids, assumptions, files)
        flags["page_ids"] = pages
        if ui == "reuse":
            refs, motions = page_fidelity.reuse(req, state, files)
            flags.update(page_refs=refs, visual_source="skip")
            if motions:
                flags["motion_ids"] = motion_checks.reuse(req, motions)
    if set(pages) != set(route["pages"]):
        raise ValueError("原意清单的页面与分流范围不一致，请复核并修订")


def coverage(req, state, *, verified=None):
    route = state["routing"]
    return requirement_coverage.inspect(req, route, state.get("entry_revision", 0),
                                        _sources(req, route["ui_scope"]), verified=verified)


def check(req, git, state, entry, auto, flags, *, validated=None, details=None):
    route = state["routing"]
    profile = route["entry_profile"]
    try:
        if requirement_coverage.enabled(route):
            hashes = {} if validated is not None else None
            task, checked = coverage(req, state, verified=hashes)
            if details is not None:
                details["coverage"] = task
            if checked is None:
                raise ValueError(f"需求澄清 {task['step']}：{task['reason']}，见 {task['guide']}")
            if task.get("review_scope", {}).get("mode") == "incremental":
                flags["coverage_base"] = task["review_scope"]["base_sha256"]
            if validated is not None:
                validated.update(criteria=checked, hashes=hashes, dependencies=task.get("dependencies", {}))
        name = path(state)
        text = _read(req, name)
        ids = _clauses(text, profile, covered=requirement_coverage.enabled(route))
        _rules(text, route)
        files = paths(req, state, entry)
        review = None
        if profile != "full":
            title = re.match(r"^#[ \t]+(.+)$", text.lstrip(), re.M)
            if not title or not quality_gates.meaningful(title[1]):
                raise ValueError(f"{name} 首行须写「# 标题」")
            fields = quality_gates.fields(text, FIELDS[profile], name)
            if any(value in ("无", "同上", "略") for value in fields.values()):
                raise ValueError(f"{name} 需逐项说明实际情况")
            if profile == "change" and fields["旧值"] == fields["新值"]:
                raise ValueError("变更单的旧值和新值相同，请核实实际改动")
            if profile == "brief":
                if fields["状态"] not in ("已确认", "AI 已确认" if auto else "待确认"):
                    raise ValueError("简版规格头部状态与交付模式不符")
                review = _brief_review(req, git, state, entry, files, text)
        _pages(req, git, state, entry, flags if flags is not None else {}, text, ids, review, files)
    except (ValueError, OSError, document_history.HistoryError) as exc:
        return [str(exc)]
    return []


def check_intent(state, receipt):
    """变更单省去单独 PRD 评审，由独立用例评审者同时核对原意。"""
    route = state.get("routing", {})
    if route.get("entry_profile") != "change" or receipt.get("verdict") != "pass":
        return
    item = receipt.get("intent_review")
    if receipt.get("isolation") != "isolated" or not isinstance(item, dict):
        raise ValueError("请隔离作者上下文，在 intent_review 中复核变更单与用户原意")
    for key in ("scope", "risks", "expected"):
        if not quality_gates.meaningful(item.get(key)) or item[key].strip() in ("无", "通过", "同上"):
            raise ValueError(f"intent_review.{key} 须说明本次核对结果")
    sources = item.get("sources")
    if not isinstance(sources, list) or not all(isinstance(s, str) for s in sources) or (
            len(set(sources)) != len(sources) or set(sources) != {item["source"] for item in route["basis"]}):
        raise ValueError("intent_review.sources 须逐一列出分流依据中的来源")
