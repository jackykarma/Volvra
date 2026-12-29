"""从通过门禁的阶段回执追加技术决策与证据。两份导出都可从流程状态重建。"""

import json
import re
import tempfile
from copy import deepcopy
from html import escape
from pathlib import Path

import red_lines


UPDATE_STAGES = (
    "tech-review", "design-challenge", "implementation", "verification", "fix", "ux-review",
    "product-acceptance", "knowledge-capture",
)
ACTORS = {"ai": "AI 自主决定", "ai-human": "AI 建议，人工确认", "human": "人工指定"}
RESULTS = {"unverified": "未验证", "supported": "证据支持", "refuted": "证据推翻"}
CAUSES = {
    "none": "无相关问题", "decision": "技术决策", "implementation": "实现",
    "requirement": "需求", "environment": "环境", "other": "其他", "unknown": "待查",
}
TEXT_FIELDS = {
    "category": "分类", "context": "背景", "basis": "依据", "choice": "选择",
    "rationale": "理由", "risks": "风险", "reversibility": "可逆性",
    "reconsider_when": "推翻条件", "validation": "验证方法",
}
DESIGN_FIELDS = (*TEXT_FIELDS, "id", "spec_refs", "actor", "alternatives")
UPDATE_FIELDS = ("id", "result", "cause", "summary", "evidence", "defects", "rework")


def _text(value):
    return isinstance(value, str) and bool(value.strip())


def _strings(value):
    return isinstance(value, list) and all(_text(item) for item in value)


def _check_design(item, current):
    errors = [f"{key} 需填写非空文本" for key in TEXT_FIELDS if not _text(item.get(key))]
    if "revision_reason" in item and (not current or not _text(item["revision_reason"])):
        errors.append("revision_reason 仅用于已有决策，需填写修订原因")
    if item.get("actor") not in tuple(ACTORS):
        errors.append("actor 必须是 ai、ai-human 或 human")
    if not item.get("spec_refs") or not _strings(item["spec_refs"]):
        errors.append("spec_refs 需列出关联的规格条款")
    options = item.get("alternatives")
    if not isinstance(options, list) or not options:
        return errors + ["alternatives 至少需要一个真实备选"]
    seen = {str(item.get("choice")).strip()}
    for i, option in enumerate(options):
        if (not isinstance(option, dict) or set(option) != {"option", "rejected_reason"}
                or not all(_text(value) for value in option.values())):
            errors.append(f"alternatives[{i}] 需填写 option 和 rejected_reason")
        elif option["option"].strip() in seen:
            errors.append(f"alternatives[{i}] 重复了已选方案或其他备选")
        else:
            seen.add(option["option"].strip())
    return errors


def _check_update(item):
    errors = [f"{key} 需填写非空文本" for key in ("summary", "evidence") if not _text(item.get(key))]
    if item.get("result") not in tuple(RESULTS):
        errors.append("result 必须是 unverified、supported 或 refuted")
    if item.get("cause") not in tuple(CAUSES):
        errors.append(f"cause 必须是 {'、'.join(CAUSES)} 之一")
    if (item.get("result") == "refuted") != (item.get("cause") == "decision"):
        errors.append("只有证据推翻决策时才能同时填 result=refuted、cause=decision")
    if not _strings(item.get("defects", [])):
        errors.append("defects 必须是缺陷编号列表")
    if "rework" in item and not _text(item["rework"]):
        errors.append("rework 需填写返工内容")
    return errors


def _validate(receipt, records, design, review_ids=None):
    key = "technical_decisions" if design else "decision_updates"
    items = receipt.get(key, [] if not design and (not records or review_ids == []) else None)
    if not isinstance(items, list):
        return [f"{key} 必须是列表"]
    if design and not items:
        if receipt["tech_grade"] != "light" or records:
            return ["只有没有既有决策的 light 方案可提交空的 technical_decisions"]
        if not _text(receipt.get("no_decision_reason")):
            return ["没有关键技术决策时需填写 no_decision_reason"]
    errors = []
    seen = set()
    allowed = (*DESIGN_FIELDS, "revision_reason") if design else UPDATE_FIELDS
    for index, item in enumerate(items):
        prefix = f"{key}[{index}]"
        ident = item.get("id") if isinstance(item, dict) else None
        if not _text(ident) or not re.fullmatch(r"TD-(?:[0-9]{3}|[1-9][0-9]{3,})", ident) or ident == "TD-000":
            errors.append(f"{prefix} 的 id 需采用 TD-001 这样的正整数编号，至少三位")
            continue
        if ident in seen:
            errors.append(f"{prefix} 重复使用 {ident}")
        seen.add(ident)
        if not design and ident not in records:
            errors.append(f"{prefix} 引用了未知决策 {ident}")
        unknown = item.keys() - allowed
        if unknown:
            errors.append(f"{prefix} 含未知字段 {'、'.join(sorted(unknown))}")
        problems = _check_design(item, records.get(ident)) if design else _check_update(item)
        errors.extend(f"{prefix} {ident} 的 {message}" for message in problems)
    required = records.keys() if review_ids is None else set(review_ids)
    if seen - required and review_ids is not None:
        errors.append(f"decision_updates 超出修复验证范围 {sorted(seen - required)}")
    missing = required - seen
    if missing:
        errors.append(f"{key} 缺少决策 {'、'.join(sorted(missing))}")
    return errors


def _record_design(archive, records, receipt, metadata):
    metadata["tech_grade"] = receipt["tech_grade"]
    if not receipt["technical_decisions"]:
        archive.setdefault("no_decisions", []).append({**metadata, "reason": receipt["no_decision_reason"]})
    errors = []
    for item in receipt["technical_decisions"]:
        record = records.get(item["id"])
        if not record:
            archive["decisions"].append({**deepcopy(item), **metadata, "revisions": [], "updates": []})
            continue
        revisions = record["revisions"]
        current = revisions[-1] if revisions else record
        if all(current[key] == item[key] for key in DESIGN_FIELDS):
            continue
        if "revision_reason" not in item:
            errors.append(f"修改 {item['id']} 时需填写 revision_reason")
        else:
            revisions.append({**deepcopy(item), **metadata})
    return errors


def update(state, receipt, now, *, review_ids=None):
    """普通回执门禁通过后调用。全部校验成功才替换状态中的档案。"""
    stage = receipt["stage"]
    design = stage == "tech-design"
    optional_update = stage in ("test-planning", "release-gate") and "decision_updates" in receipt
    if receipt["verdict"] == "needs-human" or (not design and stage not in UPDATE_STAGES and not optional_update):
        return []
    archive = deepcopy(state.get("technical_decisions") or {
        "requirement_id": state["requirement_id"], "mode": state["mode"], "decisions": [],
    })
    records = {record["id"]: record for record in archive["decisions"]}
    errors = _validate(receipt, records, design, review_ids)
    if errors or (not design and not records):
        return errors

    build = state.get("build_commit")
    if stage in ("implementation", "verification", "fix"):
        build = receipt.get("commit", build)
    metadata = {
        "stage": stage, "attempt": receipt["attempt"], "verdict": receipt["verdict"],
        "recorded_at": now, "build_commit": build, "flow_revision": state.get("revision", 0),
    }
    if design:
        errors = _record_design(archive, records, receipt, metadata)
    else:
        for item in receipt.get("decision_updates", []):
            record = records[item["id"]]
            record["updates"].append({**deepcopy(item), **metadata, "revision": len(record["revisions"])})
    if not errors:
        state["technical_decisions"] = archive
    return errors


def _inline(text):
    """保留原始换行并防止回执文本改变 Markdown 结构。"""
    return "<br>".join(re.sub(r"([\\*_\x60\[\]])", r"\\\1", escape(line)) for line in text.splitlines())


def _stamp(entry):
    build = entry["build_commit"] or "无"
    return (f"{entry['recorded_at']} · {entry['stage']} 第 {entry['attempt']} 轮"
            f" · 需求版本 {entry['flow_revision']} · 阶段结论 {entry['verdict']} · 构建 {build}")


def _markdown(archive):
    lines = [f"# {archive['requirement_id']} 技术决策", "", f"交付模式 {archive['mode']}"]
    for entry in archive.get("assessments", []):
        design = entry["design_guards"]
        lines += ["", f"## 方案评估 · 需求版本 {entry['flow_revision']} · 第 {entry['attempt']} 轮",
                  "", f"- {red_lines.SCOPES[design['scope']]} · {_inline(design['basis'])}"]
        for rule, decision in design["red_lines"].items():
            lines.append(f"- {rule} {red_lines.RULES[rule]['name']} · {decision}")
        if design.get("excluded_reason"):
            lines.append(f"- 其他红线不适用依据 · {_inline(design['excluded_reason'])}")
        labels = {"reason": "依据", "criterion": "判据", "evidence": "证据", "measure": "措施",
                  "cost": "成本", "decision": "关联决定", "sampling": "采样", "privacy": "隐私边界",
                  "retire": "退出条件", "revisit": "复评条件", "trigger": "触发条件",
                  "fallback": "降级与恢复", "drill": "演练"}
        for key, label in (("spike", "技术预研"), ("product", "产品埋点"),
                           ("technical", "技术观测"), ("resilience", "故障应对")):
            item = design[key]
            mode = ("已验证" if item["required"] else "不需要") if key == "spike" else red_lines.MODES[item["mode"]]
            lines.extend(["", f"### {label} · {mode}", ""])
            lines.extend(f"- {title} · {_inline(item[k])}" for k, title in labels.items() if k in item)
    for entry in archive.get("no_decisions", []):
        lines.extend(["", f"{_stamp(entry)} · light", "", f"无关键决策。{_inline(entry['reason'])}"])
    for record in archive["decisions"]:
        lines.extend(["", f"## {record['id']}"])
        for version, item in enumerate([record, *record["revisions"]]):
            title = f"修订 {version}" if version else "首次决定"
            lines.extend(["", f"### {title}", "", f"{_stamp(item)} · {item['tech_grade']}", "",
                          f"- **决策主体** {ACTORS[item['actor']]}",
                          f"- **关联规格** {_inline('、'.join(item['spec_refs']))}"])
            if version:
                lines.append(f"- **修订原因** {_inline(item['revision_reason'])}")
            for key, label in TEXT_FIELDS.items():
                lines.append(f"- **{label}** {_inline(item[key])}")
            for option in item["alternatives"]:
                lines.append(f"- **备选** {_inline(option['option'])}。**放弃原因** {_inline(option['rejected_reason'])}")
        if record["updates"]:
            lines.extend(["", "### 阶段证据"])
        for event in record["updates"]:
            version = f"修订 {event['revision']}" if event["revision"] else "首次决定"
            lines.extend(["", f"{_stamp(event)} · {version}", "",
                          f"- **{RESULTS[event['result']]}** {_inline(event['summary'])}",
                          f"- **归因** {CAUSES[event['cause']]}",
                          f"- **证据** {_inline(event['evidence'])}"])
            if event.get("defects"):
                lines.append(f"- **关联缺陷** {_inline('、'.join(event['defects']))}")
            if "rework" in event:
                lines.append(f"- **返工** {_inline(event['rework'])}")
    return "\n".join(lines) + "\n"


def rendered_files(archive):
    data = json.dumps(archive, ensure_ascii=False, indent=2) + "\n"
    return {"engineering/technical-decisions.json": data.encode("utf-8"),
            "engineering/technical-decisions.md": _markdown(archive).encode("utf-8")}


def export(req_dir, state, extra=None):
    """先写好两份临时文件，再分别原子替换。中断后可从同一状态重新导出。"""
    archive = state.get("technical_decisions")
    if not archive and not extra:
        return
    directory = req_dir / "engineering"
    directory.mkdir(parents=True, exist_ok=True)
    pending = {}
    try:
        files = rendered_files(archive) if archive else {}
        for rel, content in {**files, **(extra or {})}.items():
            path = req_dir / rel
            if path.is_file() and path.read_bytes() == content:
                continue
            with tempfile.NamedTemporaryFile(dir=directory, delete=False) as tmp:
                pending[path] = Path(tmp.name)
                tmp.write(content)
        for path, tmp_path in pending.items():
            tmp_path.replace(path)
    finally:
        for tmp_path in pending.values():
            tmp_path.unlink(missing_ok=True)
