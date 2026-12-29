"""只校验可由回执和归档证据判定的约束。风险识别和证据内容由独立评审复核。"""
import json
import re
from pathlib import Path

import product_records
from quality_gates import meaningful


RULES = json.loads((Path(__file__).resolve().parents[1] / "red-lines.json").read_text(encoding="utf-8"))
GUIDE = "docs/design/design-guards.md"
OPTIONS = ("product", "technical", "resilience")
REVIEWS = ("tech-review", "design-challenge")
MODES = {"add": "新增", "reuse": "复用", "defer": "暂缓", "none": "不需要"}
SCOPES = {"new": "新建", "existing": "存量", "mixed": "混合"}


def active(state):
    return "mode" in state and "quality" in state and "design_guards" in state


def current(state):
    if not active(state) or "tech-design" not in state["completed"]:
        return {}
    return state["technical_decisions"]["assessments"][-1]["design_guards"]


def required_decisions(design):
    ids = set(design["red_lines"].values())
    ids.update(design[k]["decision"] for k in OPTIONS if "decision" in design[k])
    return sorted(ids)


def dispatch(action, state, cfg):
    stage = action["stage"]
    info = {"guide": GUIDE, "rules": "delivery-flow/red-lines.json",
            "existing_code": state["flags"]["existing_code"]}
    action["design_guards"] = info
    if stage in REVIEWS:
        info["require_executor"] = True
    if stage == "tech-design":
        action["skills"].extend(cfg["design_skills"])
        return
    design = current(state)
    if not design or stage == "test-case-review":
        return
    info.update(scope=design["scope"], red_lines=design["red_lines"],
                required_decisions=required_decisions(design))
    if stage == "implementation" and design["scope"] in ("new", "mixed"):
        action["skills"].insert(0, cfg["scaffold_skill"])
    if stage == "verification" and not state["flags"].get("red_line_scope"):
        extra = []
        for skill, rules in cfg["guard_skills"].items():
            if set(rules).intersection(design["red_lines"]):
                action["skills"].append(skill)
                extra.append(skill)
        if extra and "tasks" in action.get("quality", {}):
            action["quality"]["tasks"]["acceptance"]["additional_skills"] = extra


def _fields(item, label, required):
    if not isinstance(item, dict):
        raise ValueError(f"{label} 需填写对象")
    for name in required:
        if not meaningful(item.get(name)) or item[name].strip() == "无":
            raise ValueError(f"{label}.{name} 需填写具体内容")


def _choice(name, item, decisions):
    _fields(item, name, ("mode", "reason"))
    mode = item["mode"]
    if mode not in MODES:
        raise ValueError(f"{name}.mode 应为 add、reuse、defer 或 none")
    fields = {"mode", "reason"}
    if mode == "defer":
        fields.add("revisit")
    if mode in ("reuse", "add"):
        fields.update(("measure", "cost"))
        if name == "resilience":
            fields.update(("trigger", "fallback", "drill", "decision"))
        else:
            fields.update(("sampling", "privacy", "retire"))
            if mode == "add":
                fields.add("decision")
    _fields(item, name, sorted(fields))
    if item.keys() - fields:
        raise ValueError(f"{name} 含不适用于 {mode} 的字段 {sorted(item.keys() - fields)}")
    if "decision" in fields and item["decision"] not in decisions:
        raise ValueError(f"{name} 需关联有效技术决策")


def _ids(text, field, label):
    values = re.findall(rf"^[ \t]*-[ \t]*{field}[：:][ \t]*(.*)$", text, re.M)
    if not values:
        return []
    ids = re.split(r"[,，、\s]+", values[0].strip())
    if len(values) != 1 or not all(ids) or len(ids) != len(set(ids)):
        raise ValueError(f"{label} 的{field}需用一行列出不重复的编号")
    return ids


def _prd_ids(value, label):
    value = value.strip()
    if not value:
        raise ValueError(f"{label}不能为空，无适用项时省略该字段")
    ids = re.split(r"\s*[,，、；;]\s*|\s+", value)
    if not all(ids):
        raise ValueError(f"{label}含空编号，请用顿号分隔编号")
    unique = set(ids)
    if len(ids) != len(unique):
        raise ValueError(f"{label}编号重复，请核对“{value}”")
    return unique


def prd_rules(text, source="PRD"):
    """项目红线留在 PRD 中供评审核对，只有全局编号要与回执的 red_lines 比对。"""
    rules = set()
    for number, line in enumerate(text.lstrip("\ufeff").splitlines(), 1):
        if "适用红线" not in line:
            continue
        line = re.sub(r"\*\*(适用红线[：:]?)\*\*", r"\1", line)
        field = re.match(r"^\s*(?:[-*+]\s*)?适用红线\s*[：:](.*)$", line)
        label = f"{source} 第 {number} 行的适用红线"
        if not field:
            if re.match(r"^\s*[-*+]\s*适用红线(?:\s|$)", line):
                raise ValueError(f"{label}缺少冒号，请核对“{line.strip()}”")
            continue
        if rules:
            raise ValueError(f"{label}重复声明，请将适用编号合写在一行")
        # 兼容已确认的“R08；项目红线 KB-architecture-0002”，不能截掉分号后的未知内容。
        parts = re.split(r"[；;]\s*项目红线(?:\s*[：:]|\s+|$)", field[1], maxsplit=1)
        rules = _prd_ids(parts[0], label)
        unknown = rules - RULES.keys()
        if unknown:
            raise ValueError(f"{label}含未知编号“{'、'.join(sorted(unknown))}”。"
                             "只填 R01 至 R08，项目红线和说明另写在判断段")
        if len(parts) == 2:
            refs = _prd_ids(parts[1], f"{label}中的项目红线")
            invalid = sorted(ref for ref in refs if not re.fullmatch(r"KB-[a-z]+-[0-9]{4}", ref))
            if invalid:
                raise ValueError(f"{label}中的项目红线编号“{'、'.join(invalid)}”无效，应为 KB-<领域>-<四位序号>")
    return rules


def entry_rules(req, state, *, text=None):
    """入口校验沿用本次读取的原件，技术方案复核时重新读盘。"""
    route = state["routing"]
    name = product_records.primary_path(state)
    if text is None:
        text = product_records.read_material(req, name)
    actual = prd_rules(text, name)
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


def check_design(req, state, receipt):
    if receipt["tech_grade"] == "light" and state["flags"].get("tech_review"):
        raise ValueError("标准或完整方案被打回后须重新独立评审，不可改报 light")
    design = receipt.get("design_guards")
    _fields(design, "design_guards", ("scope", "basis"))
    allowed = {*OPTIONS, "scope", "basis", "red_lines", "excluded_reason", "spike"}
    if design.keys() - allowed:
        raise ValueError(f"design_guards 含未知字段 {sorted(design.keys() - allowed)}")
    scopes = ("existing", "mixed") if state["flags"]["existing_code"] else ("new",)
    if design["scope"] not in scopes:
        raise ValueError(f"scope 须与 --existing-code 一致，可选 {scopes}")
    decisions = {item["id"] for item in receipt["technical_decisions"]}
    for name in OPTIONS:
        _choice(name, design.get(name), decisions)
    rules = design.get("red_lines")
    if not isinstance(rules, dict) or rules.keys() - RULES.keys():
        raise ValueError("red_lines 需要以 R01 至 R08 为键的对象")
    if rules and receipt["tech_grade"] != "full":
        raise ValueError("涉及红线的方案必须定为 full")
    if rules.keys() != RULES.keys() or "excluded_reason" in design:
        _fields(design, "design_guards", ("excluded_reason",))
    for rule, decision in rules.items():
        if not isinstance(decision, str) or decision not in decisions:
            raise ValueError(f"{rule} 缺少有效保护决策")
    if "routing" in state:
        required = set(entry_rules(req, state))
    else:
        required = prd_rules((req / "prd.md").read_text(encoding="utf-8-sig"))
    missing = required - rules.keys()
    if missing:
        label = "入口材料" if "routing" in state else "PRD"
        raise ValueError(f"技术方案未覆盖 {label} 红线 {sorted(missing)}")
    spike = design.get("spike")
    _fields(spike, "spike", ("reason",))
    if type(spike.get("required")) is not bool:
        raise ValueError("spike.required 须明确是否需要技术预研")
    if spike["required"]:
        _fields(spike, "spike", ("criterion", "evidence", "result"))
        if spike.keys() - {"required", "reason", "criterion", "evidence", "result"}:
            raise ValueError("spike 含未知字段")
        if spike["result"] != "supported":
            raise ValueError("关键预研未通过，修订选择再提交")
    elif spike.keys() != {"required", "reason"}:
        raise ValueError("不需要预研时仅填写 required、reason")
    if receipt["tech_grade"] == "light" and (spike["required"] or required_decisions(design)):
        raise ValueError("存在必验技术决定或关键预研，至少需要 standard 方案")
    archive = state["technical_decisions"]
    if receipt["tech_grade"] != "light":
        _fields(receipt, "方案作者", ("executor",))
        state["design_guards"]["executors"] = {"tech-design": receipt["executor"].strip()}
    else:
        state["design_guards"].pop("executors", None)
    archive.setdefault("assessments", []).append({
        "flow_revision": state["revision"], "attempt": receipt["attempt"], "design_guards": design})


def validate(req, state, receipt):
    """在候选状态完成决策编号和字段校验后执行。"""
    stage = receipt["stage"]
    if not active(state) or receipt["verdict"] == "needs-human" or stage == "ux-design":
        return
    if stage in REVIEWS:
        _fields(receipt, "独立评审", ("executor",))
        reviewers = state["design_guards"]["executors"]
        name = receipt["executor"].strip()
        if receipt.get("isolation") != "isolated" or name in reviewers.values():
            raise ValueError("独立工程评审和方案挑战须隔离作者上下文，三者 executor 不能重复")
        reviewers[stage] = name
    if stage == "knowledge-capture":
        release = next(e for e in reversed(state["history"]) if e["stage"] == "release-gate"
                       and e["result"] in ("pass", "fail"))
        if release["result"] == "fail":
            return  # 记录已经建议不放行的原因。
    elif receipt["verdict"] != "pass":
        return
    if stage == "tech-design":
        check_design(req, state, receipt)
    for record in state.get("technical_decisions", {}).get("decisions", []):
        if any(u["revision"] == len(record["revisions"]) and u["result"] == "refuted"
               for u in record["updates"]):
            raise ValueError(f"{record['id']} 已被推翻，不能通过，请打回或修订技术方案")


def summary(state):
    design = current(state)
    if not design:
        return {}
    return {"scope": design["scope"], "red_lines": design["red_lines"],
            "required_decisions": required_decisions(design),
            "modes": {name: design[name]["mode"] for name in OPTIONS},
            "spike": design["spike"]["required"]}


def case_fields(case, body, tags, priority):
    rules = _ids(body, "红线", case)
    decisions = _ids(body, "验证决策", case)
    if rules and priority != "P0":
        raise ValueError(f"{case} 红线用例必须为 P0")
    for rule in rules:
        if rule not in RULES or set(RULES[rule].get("tags", [])) - tags:
            raise ValueError(f"{case} 红线编号或取证方式错误，R01 必须含 data 回读")
    return {"priority": priority, "red_lines": rules, "decisions": decisions}


def check_plan(state, cases):
    design = current(state)
    rules = design["red_lines"]
    known = {d["id"] for d in state["technical_decisions"]["decisions"]}
    covered, verified = set(), set()
    for key, pending in state.get("quality", {}).get("red_line_gaps", {}).items():
        if set(pending) - {c["id"] for c in cases if key in c["red_lines"]}:
            raise ValueError(f"未决红线 {key} 必须保留原用例并独立复验 {pending}")
    for case in cases:
        for rule in case["red_lines"]:
            if rules.get(rule) not in case["decisions"]:
                raise ValueError(f"{case['id']} 未关联 {rule} 的保护决策或方案遗漏该红线")
            covered.add(rule)
        if set(case["decisions"]) - known:
            raise ValueError(f"{case['id']} 引用了未知技术决策")
        verified.update(case["decisions"])
    missing = (rules.keys() - covered) | (set(required_decisions(design)) - verified)
    if missing:
        raise ValueError(f"缺少红线或关键决策验证用例 {sorted(missing)}")


def release_gaps(state, cases):
    required = set(required_decisions(current(state)))
    gaps = [c["id"] for c in cases if c["status"] != "passed" and
            (c["priority"] == "P0" or required.intersection(c["decisions"]))]
    for record in state["technical_decisions"]["decisions"]:
        if record["id"] in required:
            latest = next((u for u in reversed(record["updates"]) if u["stage"] == "verification"
                           and u["revision"] == len(record["revisions"])
                           and u["flow_revision"] == state["revision"]
                           and u["build_commit"] == state["build_commit"]), None)
            if not latest or latest["result"] != "supported":
                gaps.append(record["id"])
    return gaps
