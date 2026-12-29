"""红线范围、专项交付与独立复核。事实判断由隔离的审查者完成。"""
import re

import change_scope
import red_lines
from qa_evidence import RELEASE, local, run_path
from quality_gates import fields, meaningful


SCOPE = "quality/red-line-scope.md"
REVIEW = "quality/red-line-review.md"
SKILL = "volvra-red-line-review"
GUIDE = "docs/design/red-line-review.md"


def risk_inputs(paths):
    return [p for p in paths if p in ("prd.md", "bug.md", "change.md", "product-intent.json",
                                      "experience/page-contracts.json")
            or p.startswith(("prototype/", "sources/design/"))]


def dispatch(action, state):
    stage = action["stage"]
    if stage not in ("test-planning", "test-case-review", "verification", "quality-review", "release-gate"):
        return
    info = action["design_guards"]
    info["review_guide"] = GUIDE
    if stage in ("test-planning", "test-case-review"):
        info["require_executor"] = True
    if stage == "test-case-review":
        info["assess"] = sorted(red_lines.RULES)
        action["skills"].append(SKILL)
    elif state["flags"].get("red_line_checks"):
        if stage == "quality-review":
            action["skills"].append(SKILL)
            action["risk_inputs"] = risk_inputs(action["inputs"])
        if stage == "release-gate":
            info["independent_review"] = state["quality"]["delivery"]["red_line_review"]


def authors(state):
    engineering = state.get("engineering", {})
    return (set(engineering.get("designers", [])) | set(engineering.get("authors", []))
            | {r["executor"] for r in engineering.get("reviews", [])}
            | set(engineering.get("candidate_reviewers", []))
            | set(state["design_guards"].get("executors", {}).values()))


def independent(receipt, used):
    name = receipt.get("executor")
    if (receipt.get("isolation") != "isolated" or not meaningful(name)
            or name.strip() in used | {"无"}):
        raise ValueError("红线审查须独立执行，不能复用作者或其他评审的 executor")
    if any(item.get("skill") == SKILL for item in receipt["skipped"]):
        raise ValueError("独立红线审查不能跳过")
    return name.strip()


def decisions(req, file, keys, labels, binding, expected):
    text = local(req, file).read_text(encoding="utf-8-sig")
    rows = fields(text, (binding, *keys), file)
    if rows[binding] != expected:
        raise ValueError(f"{file} 的{binding}与当前记录不符")
    if set(re.findall(r"^-?[ \t]*(R[0-9]+)[：:]", text, re.M)) != set(keys):
        raise ValueError(f"{file} 含本轮范围外的红线编号")
    result = {}
    for key in keys:
        parts = re.split("[，,]", rows[key], maxsplit=1)
        if len(parts) != 2 or parts[0] not in labels or not meaningful(parts[1]) or parts[1].strip() == "无":
            raise ValueError(f"{file} 的 {key} 须注明判定和具体依据")
        result[key] = (parts[0], parts[1].strip())
    return result


def scope(req, state, receipt):
    plan = state["evidence"]["plan"]
    name = independent(receipt, authors(state) | {plan["planner"]})
    rows = decisions(req, SCOPE, red_lines.RULES, ("适用", "不适用", "待查"), "用例版本", plan["sha256"])
    rules = red_lines.current(state)["red_lines"]
    if receipt["verdict"] == "pass":
        for key, (label, _) in rows.items():
            if label == "待查" or (label == "适用") != (key in rules):
                raise ValueError(f"{key} 适用性待查或与技术方案不符，请退回用例评审并修订范围")
        plan["scope_reviewer"] = name


def add_tasks(state, tasks, add):
    cases = state["evidence"]["plan"]["cases"]
    for key, decision in sorted(red_lines.current(state)["red_lines"].items()):
        rule = red_lines.RULES[key]
        ids = [case["id"] for case in cases if key in case["red_lines"]]
        add(key, rule["skill"], f"red-lines/{key}.md", rule["trigger"], ids,
            f"逐项核对{rule['name']}的反例、原件、保护决策 {decision} 和修复构建")
        tasks[key].update(red_line=key, decision=decision, guide=GUIDE)


def records(state, task):
    """把本构建所有执行摘要纳入回执，重新取证后原有专项及下游回执自动失效。"""
    runs = state["evidence"]["runs"]
    result = {}
    for case in task["scope"]:
        prefix = run_path(state["revision"], state["build_commit"], case, 1).rsplit("/", 1)[0] + "/"
        result[case] = {p: h for n, (p, h) in enumerate(runs.items())
                        if not change_scope.superseded(state["evidence"], n) and p.startswith(prefix)}
    return result


def check_artifact(path, task, binding):
    text = path.read_text(encoding="utf-8-sig")
    required = {"验证轮次": binding["round"], "红线": task["red_line"], "保护决策": task["decision"]}
    facts = ("风险", "反例", "实际观察")
    rows = fields(text, (*required, *facts, *task["scope"]), task["artifact"])
    for field, value in required.items():
        if rows[field] != value:
            raise ValueError(f"{field} 与本次红线任务不符")
    if any(rows[field] == "无" for field in facts):
        raise ValueError("红线专项须写明风险、反例和实际观察")
    for key, runs in binding["records"].items():
        if not runs or rows[key] != next(reversed(runs)):
            raise ValueError(f"{key} 未引用当前构建最近一次执行记录")


def check_tasks(state, delivery, evidence, receipt):
    plan = state["evidence"]["plan"]
    used = authors(state) | {plan["planner"], plan["scope_reviewer"], delivery["verification_executor"]}
    tasks = delivery["tasks"]
    bugs = state["quality"]["defects"]
    gaps = state["quality"].setdefault("red_line_gaps", {})
    passed = {case["id"] for case in evidence["cases"] if case["status"] == "passed"}
    scope_reviewer = plan["scope_reviewer"]
    if scope_reviewer in authors(state) | {delivery["verification_executor"], tasks["acceptance"]["executor"]}:
        raise ValueError("红线范围评审须独立于实现、工程评审、常规验收和汇总会话")
    for key in red_lines.current(state)["red_lines"]:
        task = tasks[key]
        if task["executor"] in used or any(item.get("skill") in (SKILL, task["skill"]) for item in receipt["skipped"]):
            raise ValueError(f"{key} 必须独立执行，不能复用作者、汇总或前置评审会话，也不能跳过")
        if task["result"] == "failed":
            linked = set()
            for bug_id in task["defects"]:
                bug = bugs[bug_id]
                if (bug["severity"] != "P0" or bug["status"] not in ("open", "reopened")
                        or not set(task["scope"]).intersection(bug["cases"])):
                    raise ValueError(f"{key} 的 {bug_id} 必须是关联专项用例的阻塞 P0")
                linked.update(bug["cases"])
                rules = bug.setdefault("red_lines", [])
                if key not in rules:
                    rules.append(key)
            failed = {c["id"] for c in evidence["cases"] if c["id"] in task["scope"]
                      and c["status"] in ("failed", "unstable")}
            # 综合用例也可能在非红线断言失败。未被专项 P0 解释的部分仍按红线阻塞，
            # 不能因普通缺陷修复或用例争议澄清就视为专项通过。
            remaining = failed - linked
            if remaining:
                gaps[key] = sorted(remaining.union(gaps.get(key, [])))
        elif (key in gaps and task["result"] == "passed"
              and set(gaps[key]) <= passed.intersection(task["scope"])):
            del gaps[key]
    if gaps and receipt["verdict"] == "pass":
        raise ValueError(f"未决红线用例须逐项通过并由专项独立复验 {gaps}")
    # 防止通过在汇总时另报延期单，掩盖已确认的红线违规。
    protected = {case for k in red_lines.current(state)["red_lines"] for case in tasks[k]["scope"]}
    for item in receipt["blocking_issues"]:
        bug = bugs[item["id"]]
        if bug["status"] == "deferred" and protected.intersection(bug["cases"]):
            raise ValueError("红线关联用例存在延期单，须先独立判明并排除红线风险")


def review(req, state, receipt, evidence):
    delivery = state["quality"]["delivery"]
    plan = state["evidence"]["plan"]
    reviewer = independent(receipt, authors(state) | {plan["planner"], plan["scope_reviewer"]})
    rules = red_lines.current(state)["red_lines"]
    rows = decisions(req, REVIEW, rules, ("通过", "阻塞"), "验证轮次", delivery["round"])
    statuses = {c["id"]: c["status"] for c in evidence["cases"]}
    gaps = set(red_lines.release_gaps(state, evidence["cases"]))
    conclusions = {}
    for key, (label, reason) in rows.items():
        task = delivery["tasks"][key]
        if set(re.findall(r"TC-\d+", reason)) != set(task["scope"]):
            raise ValueError(f"{key} 须复核全部关联用例 {task['scope']}")
        if label == "通过" and (task["result"] != "passed" or delivery.get("degraded")
                              or rules[key] in gaps
                              or any(statuses[i] != "passed" for i in task["scope"])):
            raise ValueError(f"{key} 专项或证据未通过，独立复核必须阻塞")
        conclusions[key] = label
    delivery["red_line_review"] = {"round": delivery["round"], "executor": reviewer, "results": conclusions}


def release(req, state, receipt):
    delivery = state["quality"]["delivery"]
    final = delivery.get("red_line_review", {})
    rules = red_lines.current(state)["red_lines"]
    if ("quality-review" not in state["completed"] or final.get("round") != delivery["round"]
            or final.get("results", {}).keys() != rules.keys()):
        raise ValueError("缺少当前验证轮次的独立红线复核")
    blocked = [k for k, label in final["results"].items() if label != "通过"]
    if blocked:
        text = local(req, RELEASE).read_text(encoding="utf-8-sig")
        if receipt["verdict"] != "fail" or set(blocked) - set(re.findall(r"R\d+", text)):
            raise ValueError(f"独立红线复核阻塞 {blocked}，须逐项说明且只能建议不放行")


def fraction(n, total):
    return {"numerator": n, "denominator": total, "rate": round(n / total, 6) if total else None}


def metrics(state):
    rules = red_lines.current(state)["red_lines"]
    ledger = state["quality"]
    delivery = ledger.get("delivery", {}) if "verification" in state["completed"] else {}
    results = delivery.get("red_line_review", {}).get("results", {}) if "quality-review" in state["completed"] else {}
    tasks = delivery.get("tasks", {})
    complete = sum(tasks.get(k, {}).get("result") in ("passed", "failed") for k in rules)
    snapshots = ledger.get("feedback", [])
    records = [r for r in snapshots[-1]["records"] if "red_line" in r] if snapshots else []
    injections = [r for r in records if r["kind"] == "injection"]
    defects = [r for r in records if r["kind"] == "defect" and r["confirmed"]]
    return {"coverage": fraction(len(results), len(rules)), "evidence": fraction(complete, len(rules)),
            "results": results, "detection": fraction(sum(r["detected"] for r in injections), len(injections)),
            "false_clearances": int(any(r["false_clearance"] for r in defects)) if defects else None,
            "escapes": sum(r["discovery"] == "post" for r in defects) if defects else None}


def report(data):
    lines = ["", "## 红线独立审查"]
    for field, label in (("coverage", "复核覆盖"), ("evidence", "专项证据完整"), ("detection", "注入检出")):
        item = data[field]
        value = f"{item['numerator']}/{item['denominator']}" if item["denominator"] else "无样本"
        lines.append(f"- {label} {value}")
    for field, label in (("false_clearances", "错误放行版本数"), ("escapes", "线上逃逸缺陷数")):
        lines.append(f"- {label} {data[field] if data[field] is not None else '未登记'}")
    lines.extend(f"- {key} {red_lines.RULES[key]['name']} {verdict}" for key, verdict in data["results"].items())
    return lines
