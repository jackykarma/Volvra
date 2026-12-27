"""同一版方案收齐两方意见，再集中修订。复验只交接原阻塞项和受影响的决定。"""
import re

import red_lines
from engineering_metrics import specific


DESIGN = red_lines.REVIEWS
CASES = "test-case-review"
REPORTS = {"tech-review": "engineering/tech-review.md", "design-challenge": "quality/design-challenge.md",
           CASES: "quality/test-cases-review.md"}
AUTHORS = {"tech-design": "design", "test-planning": "cases"}


def enabled(state):
    # 旧需求可能已经派出回执，不能中途改变协议。
    return ("review_cycle" in state and red_lines.active(state) and state.get("receipt_version") == 2
            and state["design_guards"].get("version", 0) >= 2)


def decision_ids(state, stage):
    if enabled(state) and stage in DESIGN:
        return state["review_cycle"]["design"].get("decision_ids")
    return None


def previous_commit(state):
    if enabled(state):
        return next((r["commit"] for r in reversed(state["engineering"]["reviews"])
                     if r.get("revision") == state["revision"]), None)
    return None


def reset(state):
    held = state["review_cycle"].get("design", {}).get("held", {})
    for record in state.get("technical_decisions", {}).get("decisions", []):
        if record["id"] in held:
            record["updates"].append(held[record["id"]])
    state["review_cycle"] = {}


def protected_reports(state):
    batch = state["review_cycle"].get("design", {})
    if state["stage"] in DESIGN:
        return [REPORTS[s] for s in DESIGN if s not in batch["queue"]]
    return []


def _drafts(req, stage):
    """只检查本阶段的评审稿，不扫描其他交付物或历史目录。"""
    folder = (req / REPORTS[stage]).parent
    return {p.name for p in folder.glob(f"{stage}-*.md") if p.is_file()}


def report_errors(req, state, stage, receipt):
    if not enabled(state) or stage not in DESIGN or receipt["verdict"] == "needs-human":
        return []
    report = REPORTS[stage]
    extra = _drafts(req, stage) - set(state["review_cycle"]["design"]["existing"][stage])
    if extra or receipt["artifacts"] != [report]:
        return [f"风险和复验只写入 {report}。请合并本次中间文件 {sorted(extra)}，保留原判断，无需重新评审"]
    return []


def _evidence(values, expected, label):
    if not isinstance(values, dict) or set(values) != expected or not all(specific(v) for v in values.values()):
        raise ValueError(f"{label} 须逐项给出具体依据，编号应为 {sorted(expected)}")


def _prepare_design(state, receipt, batch):
    records = state["technical_decisions"]["decisions"]
    guards = receipt["design_guards"]
    current = {r["id"]: (r["revisions"] or [r])[-1] for r in records}
    boundary = {"scope": guards["scope"], "red_lines": guards["red_lines"], "grade": receipt["tech_grade"],
                "required": red_lines.required_decisions(guards),
                "choices": {key: item["choice"] for key, item in current.items()}}
    if batch["open"]:
        changed = {k for k, item in current.items() if item["attempt"] == receipt["attempt"]}
        impact = receipt.get("review_impact")
        if impact is not None and not specific(impact):
            raise ValueError("review_impact 须说明实质变更及影响范围，无变更时省略")
        if boundary != batch["boundary"]:
            impact = impact or "方案级别、项目范围、关键选择或保护边界有变化"
            changed.update(boundary["required"])
            changed.update(batch["boundary"]["required"])
        batch["impact"] = impact
        batch["decision_ids"] = sorted(changed.union(*batch["linked"].values()))
        batch["queue"] = [s for s in DESIGN if impact or s in batch["open"]]
    else:
        batch["queue"] = list(DESIGN)
    batch.update(boundary=boundary, design_attempt=receipt["attempt"], linked={})


def _author(state, receipt, batch):
    name = receipt["executor"].strip()
    if name in batch.setdefault("reviewers", {}):
        raise ValueError("独立评审者不能代改被评材料")
    if name not in batch.setdefault("authors", []):
        batch["authors"].append(name)
    pending = {key for keys in batch.setdefault("open", {}).values() for key in keys}
    if pending:
        _evidence(receipt.get("repairs"), pending, "repairs")
        batch["repairs"] = receipt["repairs"]
    if receipt["stage"] == "tech-design":
        _prepare_design(state, receipt, batch)


def _review(req, receipt, batch):
    stage = receipt["stage"]
    name = receipt["executor"].strip()
    if name in batch["authors"] or batch["reviewers"].get(name, stage) != stage:
        raise ValueError("独立评审 executor 不能复用作者或另一评审的会话")
    batch["reviewers"][name] = stage
    if stage in DESIGN and (type(receipt.get("design_attempt")) is not int
                            or receipt["design_attempt"] != batch["design_attempt"]):
        raise ValueError("design_attempt 必须绑定本次派发的方案版本")
    report = REPORTS[stage]
    text = (req / report).read_text(encoding="utf-8-sig")
    previous = set(batch["open"].get(stage, []))
    pending = set()
    for issue in receipt["blocking_issues"]:
        if issue["severity"] == "建议" or issue.get("open") is False:
            continue
        if issue["severity"] == "P1" and issue.get("blocks_release") is False:
            continue
        key = issue.get("id")
        if (issue.get("open") is not True or not isinstance(key, str)
                or not re.fullmatch(r"[A-Za-z][A-Za-z0-9_-]*-[0-9]+", key) or key in pending):
            raise ValueError("阻塞项须明确 open=true 并使用唯一编号，如 TR-01")
        if any(key in ids for other, ids in batch["open"].items() if other != stage):
            raise ValueError(f"阻塞编号 {key} 与另一评审重复，请分别编号")
        if "repairs" in batch and key not in previous and not specific(issue.get("change")):
            raise ValueError(f"{key} 超出原阻塞项，须在 change 说明本次修改引入的阻塞风险")
        pending.add(key)
    if bool(pending) != (receipt["verdict"] == "fail"):
        raise ValueError("评审退回须列出未关闭阻塞项，建议不阻塞通过")
    references = set(re.findall(r"(?<![\w-])[A-Za-z][A-Za-z0-9_-]*-[0-9]+(?![A-Za-z0-9_-])", text, re.ASCII))
    if (previous | pending) - references:
        raise ValueError(f"{report} 缺少阻塞项编号 {sorted((previous | pending) - references)}")
    _evidence(receipt.get("resolved", {}), previous - pending, "resolved")
    if pending:
        batch["open"][stage] = sorted(pending)
        if stage in DESIGN:
            batch["linked"][stage] = [u["id"] for u in receipt.get("decision_updates", [])
                                      if u["result"] == "refuted" or u.get("rework")
                                      or pending.intersection(u.get("defects", []))]
    else:
        batch["open"].pop(stage, None)


def _collect_updates(state, batch):
    # 首份回执已通过校验，但在同轮另一方完成前不把意见写入共享的决策档案。
    records = state["technical_decisions"]["decisions"]
    ids = set(batch.get("decision_ids", [r["id"] for r in records]))
    if len(batch["queue"]) > 1:
        batch["held"] = {r["id"]: r["updates"].pop() for r in records if r["id"] in ids}
    elif "held" in batch:
        held = batch.pop("held")
        for record in records:
            if record["id"] in held:
                record["updates"].insert(-1, held[record["id"]])


def validate(req, state, receipt):
    """仅在候选状态上登记，任何回执错误均由总控整体回滚。"""
    if not enabled(state) or receipt["verdict"] == "needs-human":
        return
    stage = receipt["stage"]
    cycle = state["review_cycle"]
    if stage in AUTHORS and receipt["verdict"] == "pass":
        if stage == "tech-design" and receipt["tech_grade"] == "light":
            return
        batch = cycle.setdefault(AUTHORS[stage], {})
        if stage == "tech-design" and "existing" not in batch:
            batch["existing"] = {s: sorted(_drafts(req, s)) for s in DESIGN}
        _author(state, receipt, batch)
    elif stage in REPORTS:
        batch = cycle["cases" if stage == CASES else "design"]
        _review(req, receipt, batch)
        if stage in DESIGN:
            _collect_updates(state, batch)


def dispatch(action, state):
    if not enabled(state):
        return
    stage = action["stage"]
    cycle = state["review_cycle"]
    if stage in AUTHORS:
        batch = cycle.get(AUTHORS[stage], {})
        if batch.get("open"):
            action["review"] = {"mode": "repair", "issues": batch["open"]}
    elif stage in REPORTS:
        batch = cycle["cases" if stage == CASES else "design"]
        info = {"mode": "full", "report": REPORTS[stage]}
        action["review"] = info
        if stage in DESIGN:
            info["design_attempt"] = batch["design_attempt"]
            action["inputs"] = [p for p in action["inputs"] if p not in REPORTS.values()]
            if "repairs" not in batch:
                action["review_inputs"] = [p for p in action["inputs"] if p.startswith("engineering/")]
                action["inputs"] = [p for p in action["inputs"] if p not in action["review_inputs"]]
            else:
                action["decision_ids"] = batch["decision_ids"]
                if batch["impact"]:
                    info["impact"] = batch["impact"]
        if "repairs" in batch:
            keys = batch["open"].get(stage, [])
            info.update(mode="verify", repairs={k: batch["repairs"][k] for k in keys})
            action["inputs"].extend(action.pop("review_inputs", []))
            action["inputs"].append(REPORTS[stage])
    elif stage == "engineering-review":
        previous = previous_commit(state)
        action["review"] = {"mode": "full"}
        if previous:
            action["review"].update(mode="verify", previous_commit=previous)
            action["inputs"].append("engineering/engineering-review.md")


def finish_design(state, limit):
    """两个独立结论只触发一次返工。返回暂停原因和是否计入回环。"""
    batch = state["review_cycle"]["design"]
    batch["queue"].pop(0)
    if batch["queue"]:
        state["stage"] = batch["queue"][0]
        return None, False
    if not batch["open"]:
        state["completed"].extend(DESIGN)
        state["stage"] = "test-planning"
        return None, False
    state["stage"] = "tech-design"
    state["baselines"].pop("tech", None)
    state["completed"].remove("tech-design")
    state["feedback"] = [REPORTS[s] for s in DESIGN]
    count = state["loops"].get("tech-design", 0) + 1
    state["loops"]["tech-design"] = count
    if count > limit:
        return f"技术方案回环超过 {limit} 次，请集中处理未解决的阻塞项", True
    return None, True
