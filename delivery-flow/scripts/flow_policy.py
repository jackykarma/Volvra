"""判断暂停期间可开展的独立检查，按范围保存测试限制。延期不授予权限或降低验收要求。"""
import re

from flow_intake import PRIVATE


def effective(state):
    latest = {row["scope"]: row for row in state.get("test_policies", [])}
    bugs = state.get("quality", {}).get("defects", {})
    result = []
    for row in latest.values():
        if row["rule"] == "clear":
            continue
        cases = set(row["cases"])
        for key in row["defects"]:
            cases.update(bugs.get(key, {}).get("cases", []))
        result.append({**row, "cases": sorted(cases)})
    return result


def _text(value):
    if (not isinstance(value, str) or not value.strip() or len(value) > 300
            or len(value.splitlines()) != 1 or PRIVATE.search(value)):
        raise ValueError("范围及原因须为一行非空脱敏文字，最多 300 字")
    return value.strip()


def _ids(values, pattern):
    if not isinstance(values, list) or not all(isinstance(v, str) and re.fullmatch(pattern, v) for v in values):
        raise ValueError("请用 TC、BUG 或 D 编号列表指定测试范围")
    return sorted(set(values))


def record(state, data, now):
    if state.get("status") not in ("preparing", "running", "paused") or "mode" not in state:
        raise ValueError("只可为准备中、执行中或暂停的需求登记测试限制")
    if not isinstance(data, dict):
        raise ValueError("请提交测试范围和决定来源")
    scope = _text(data.get("scope"))
    actor, rule = data.get("actor"), data.get("rule")
    cases = _ids(data.get("cases", []), r"TC-\d+")
    defects = _ids(data.get("defects", []), r"(?:BUG|D)-\d+")
    previous = next((p for p in reversed(state.get("test_policies", [])) if p["scope"] == scope), None)
    plan = state.get("evidence", {}).get("plan")
    if actor == "auto" and rule == "bind":
        if (not previous or previous["rule"] == "clear" or previous["cases"] or previous["defects"]
                or not cases or not plan):
            raise ValueError("自动映射只可为用户已指定且尚未关联编号的范围补充已规划用例")
        rule, reason = previous["rule"], previous["reason"]
    elif actor == "human" and rule in ("physical-only", "defer", "clear"):
        reason = _text(data.get("reason"))
    else:
        raise ValueError("仅可登记用户明确给出的限制或解除决定，自动映射不能改变规则")
    if rule == "clear":
        if not previous or cases or defects:
            raise ValueError("解除时只指定已有范围名称，不另传编号")
    else:
        before_plan = state["stage"] in ("entry", "bug-reproduce", "bug-assessment", "ux-design", "tech-design", "tech-review",
                                         "design-challenge", "test-planning")
        if not cases and not defects and (plan or not before_plan or state.get("runs", {}).get("verification")):
            raise ValueError("须指定受限用例或缺陷编号")
        if plan and set(cases) - {case["id"] for case in plan["cases"]}:
            raise ValueError("测试限制中的用例不在当前计划内")
    entry = dict(scope=scope, rule=rule, reason=reason, cases=cases, defects=defects, actor=actor)
    if previous and all(previous[k] == v for k, v in entry.items()):
        return
    state.setdefault("test_policies", []).append({
        **entry, "at": now, "revision": state["revision"], "stage": state["stage"]})


def restriction(state, case):
    rules = {p["rule"] for p in effective(state) if case in p["cases"]}
    return "defer" if "defer" in rules else "physical-only" if rules else None


def unbound(state):
    return [p["scope"] for p in effective(state) if not p["cases"] and not p["defects"]]


def check_capture(state, case, status, device):
    rule = restriction(state, case)
    if not rule or status == "unverified":
        return
    if rule == "defer":
        raise ValueError(f"{case} 已延期，只能登记未验证，不能执行或导入判定")
    if device is None:
        raise ValueError(f"{case} 限真机，请绑定测试应用与设备，或登记未验证")
    device.physical_only = True


def physical_passes(state, evidence):
    latest = {r["case"]: r for r in evidence["runs"]
              if not r.get("superseded") and (r["revision"], r["build"]) == (state["revision"], state["build_commit"])}
    return {c["id"] for c in evidence["cases"] if c["status"] == "passed"
            and latest.get(c["id"], {}).get("device_kind") == "physical"}


def check_close(state, key, original, retest, evidence):
    cases = set(original) | set(retest)
    for policy in effective(state):
        matched = cases.intersection(policy["cases"])
        if key in policy["defects"]:
            # 改号依据已由 check_retest_cases 校验。按缺陷登记的约束跟随新复验编号。
            matched = set(retest)
        elif not matched:
            continue
        if (policy["rule"] == "defer" or not matched or not retest
                or not matched.issubset(physical_passes(state, evidence))):
            raise ValueError(f"{key} 仍在延期或缺少本构建真机复验证据，不能关单")


def release_gaps(state, evidence):
    """复查最后一次原始证据，避免新限制下沿用旧模拟器结果或遗漏重编号的范围。"""
    passed = physical_passes(state, evidence)
    bugs = state.get("quality", {}).get("defects", {})
    return [p["scope"] for p in effective(state)
            if p["rule"] == "defer" or not p["cases"]
            or any(not bugs.get(key, {}).get("cases") for key in p["defects"])
            or not passed.issuperset(p["cases"])]


def support_eligible(state, recovery):
    if (state.get("mode") != "auto" or state["status"] != "paused" or recovery["needs_answer"]
            or "quality" not in state
            or state["quality"].get("pending_findings")):
        return False
    return ((recovery["source"] == "loop" and state["stage"] in ("tech-design", "implementation", "fix"))
            or (recovery["source"] == "dependency" and state["stage"] == "fix"))
