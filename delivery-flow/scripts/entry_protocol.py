"""入口协议版本、派发范围与修订约束。只有 Flow 持有写锁并保存状态。"""
import change_scope
import routing
import requirement_coverage
from flow_git import FlowError


VERSION = 1
DEFECT_STAGES = ("bug-reproduce", "bug-assessment")
METRICS_GUIDE = "teams/product-design/skills/volvra-prd-writing/references/metrics.md"


def bind(state, route):
    # 只在首次分流时启用，旧任务调整分流或修订时仍按原协议执行。
    initial = {}
    first_route = state.pop("needs_routing", False) or not state.get("history")
    if first_route and state.get("engineering", {}).get("trace_version") == 1:
        state["engineering"]["slice_version"] = 1
        initial["slice_version"] = 1
        state["engineering"]["review_evidence_version"] = 1
        initial["review_evidence_version"] = 1
        state["engineering"]["stability_version"] = 1
        initial["stability_version"] = 1
        state["engineering"]["efficiency_version"] = 1
        initial["efficiency_version"] = 1
    state["entry_version"] = VERSION
    state["routing"] = route
    state["flags"].update(flags(route))
    state.pop("routing_revision", None)
    return {**initial, "entry_version": VERSION, "route_sha256": change_scope.digest(route),
            "kind": route["kind"], "level": route["level"], "ui_scope": route["ui_scope"]}


def flags(route):
    design = route["ui_scope"] == "design"
    visible = route["ui_scope"] != "none"
    return {"bug": route["kind"] == "bug", "needs_ux_design": design,
            "needs_prototype": design, "needs_ux_review": visible,
            "has_ui": visible, "existing_code": route["existing_code"]}


def check(state):
    history = state.get("history") or []
    first = history[0] if history else {}
    if first.get("before_routing"):
        # 新单可在首次分流前暂停。保持原有事件顺序，协议版本仍取首次分流。
        first = next((e for e in history if "entry_version" in e), {})
        if not first and not state.get("needs_routing"):
            raise FlowError("授权暂停后缺少首次分流记录，请恢复原任务")
    if ("entry_version" not in state and "entry_version" not in first and "routing" not in state
            and not any("route_sha256" in e for e in history)):
        return
    route = state.get("routing")
    efficiency = state.get("engineering", {}).get("efficiency_version")
    if ("efficiency_version" in first or efficiency is not None) and (
            type(efficiency) is not int or efficiency != 1 or first.get("efficiency_version") != 1
            or first.get("stability_version") != 1 or first.get("slice_version") != 1):
        raise FlowError("批量测试与证据复用协议与首次分流记录不一致")
    if "stability_version" in first and (
            first["stability_version"] != 1 or state.get("engineering", {}).get("stability_version") != 1):
        raise FlowError("稳定性复验协议与首次分流记录不一致")
    if "review_evidence_version" in first and (
            first["review_evidence_version"] != 1 or state.get("engineering", {}).get("review_evidence_version") != 1):
        raise FlowError("工程风险验证协议与首次分流记录不一致")
    if "slice_version" in first:
        eng = state.get("engineering", {})
        if (first["slice_version"] != 1 or eng.get("slice_version") != 1
                or eng.get("trace_version") != 1 or eng.get("tdd_version") != 1):
            raise FlowError("切片协议与首次分流记录不一致")
    record = next((e for e in reversed(history) if "route_sha256" in e), {})
    if (type(state.get("entry_version")) is not int or state["entry_version"] != VERSION
            or first.get("entry_version") != VERSION or not isinstance(route, dict)
            or route.get("policy_version") != routing.POLICY_VERSION
            or ("coverage_version" in route and not requirement_coverage.supported(route))
            or change_scope.digest(route) != record.get("route_sha256")
            or any(state["flags"].get(k) != v for k, v in flags(route).items())):
        raise FlowError("入口协议、分流依据或派发标志不一致，请恢复原任务或使用兼容版本")
    if (requirement_coverage.enabled(route) and state["status"] in ("running", "paused", "awaiting-decision")
            and not (state["stage"] == "entry" and (state.get("pause") or {}).get("kind") in (
                "authorization", "entry-answer"))):
        criteria = state.get("entry_criteria")
        proof = next((e["criteria_sha256"] for e in reversed(history) if "criteria_sha256" in e), None)
        if (not isinstance(criteria, dict) or not criteria or set(criteria) != set(state.get("entry_clauses", []))
                or change_scope.digest(criteria) != proof):
            raise FlowError("验收标准与启动记录不一致，不能跳过必验条款，请恢复本轮状态")
        if "slice_version" in first:
            original = next((e["dependencies_sha256"] for e in reversed(history) if "dependencies_sha256" in e), None)
            if change_scope.digest(state.get("slice_dependencies")) != original:
                raise FlowError("条款依赖与启动记录不一致，请恢复本轮状态")


def build(root, req, git, data):
    if data is None:
        raise FlowError("新任务须先分流，使用 --routing <事实文件>。已有任务请用 next 继续")
    try:
        return routing.build(root, data, req=req, git=git)
    except (ValueError, OSError) as exc:
        raise FlowError(f"入口分流失败：{exc}") from exc


def summary(state):
    route = state["routing"]
    # 不向下游传递原始事实文件、QA 证据或未办事项的全文。
    result = {key: route[key] for key in ("kind", "level", "entry_profile", "ui_scope", "minimum_tech_grade",
                                          "required", "omitted", "reasons", "policy_version", "red_lines",
                                          "project_red_lines", "impact_level", "existing_code", "modules", "pages")}
    result["guide"] = "docs/design/flow-routing.md"
    if requirement_coverage.enabled(route):
        result["coverage_version"] = route["coverage_version"]
    if "performance" in route:
        result["performance"] = route["performance"].copy()
    info = state["quality"].get("reproduction", {})
    if info.get("severity"):
        result["severity"] = info["severity"]
    result["red_lines"] = sorted(set(route["red_lines"]).union(info.get("red_lines", [])))
    if result["red_lines"]:
        result["minimum_tech_grade"] = "full"
    elif info.get("severity") == "P0" and result["minimum_tech_grade"] == "light":
        result["minimum_tech_grade"] = "standard"
    result["minimum_tech_grade"] = max(result["minimum_tech_grade"], state.get("tech_minimum", "light"),
                                       key=routing.GRADES.index)
    return result


def revise(state, route, expected_revision):
    if type(expected_revision) is not int or expected_revision != state["revision"]:
        raise FlowError("修订分流依据须用 --revision 指定当前修订号，请重读 next")
    original = state["routing"]
    if "coverage_version" not in original:
        # 在途单重新分流也不追补新产物。
        route.pop("coverage_version", None)
        route["required"] = [p for p in route["required"] if p not in requirement_coverage.FILES]
    else:
        route["coverage_version"] = original["coverage_version"]
    if state["quality"].get("reproduction"):
        raise FlowError("已确认的原版问题须保留，不能改判。技术变化用 revise tech，新增需求另建关联单")
    if original["kind"] != route["kind"] and (
            state["quality"].get("defects") or state.get("build_commit") or state["engineering"].get("authors")):
        raise FlowError("已有交付提交或正式缺陷，不能改变任务类型，请另建关联单")
    if state.get("routing_revision") and route["kind"] != "requirement":
        raise FlowError("现有行为符合承诺，请按需求重新评估")
    if (not set(original["red_lines"]).issubset(route["red_lines"])
            or not set(original["project_red_lines"]).issubset(route["project_red_lines"])):
        raise FlowError("已有红线不能通过重新分流删除")
    if (("performance" in original and "performance" not in route)
            or (original["kind"] == route["kind"]
                and routing.LEVELS.index(route["impact_level"]) < routing.LEVELS.index(original["impact_level"]))):
        review = route["facts"].get("reassessment", {})
        prior = {item["sha256"] for item in original["basis"]}
        if (review.get("revision") != expected_revision or review.get("owner") != prepare_action(state)["owner"]
                or not any(row["source"] == review.get("source") and row["sha256"] not in prior
                           for row in route["basis"])
                or state["quality"].get("defects") or any(e.get("result") == "fail" and
                    e["stage"] not in state["completed"] for e in state["history"])):
            raise FlowError("缩小检查范围须由原团队复核，补交本轮排除依据并先解决打回项")
    for item in original["related"]:
        linked = any(new["status"] == "linked" and new["source"] == item["source"]
                     and new["goal"] == item["goal"] and new.get("depends_on") == item.get("depends_on")
                     for new in route["related"])
        if item not in route["related"] and not (item["status"] == "pending" and linked):
            raise FlowError("重判不能遗漏关联事项")


def check_grade(state, receipt):
    route = state["routing"]
    grade = receipt.get("tech_grade")
    if grade not in routing.GRADES:
        return  # 阶段的通用校验会拒收
    floor = summary(state)["minimum_tech_grade"]
    if routing.GRADES.index(grade) < routing.GRADES.index(floor):
        raise ValueError(f"本轮技术方案至少需要 {floor}，不得低于入口与缺陷风险要求")
    guards = receipt.get("design_guards")
    if not isinstance(guards, dict):
        return
    rules = guards.get("red_lines")
    if not isinstance(rules, dict):
        return
    if set(rules) - set(route["red_lines"]) and not state["flags"]["bug"]:
        raise ValueError("工程发现入口未覆盖的红线，请 revise requirements 并更新 --routing")


def expansion(state, git):
    """同一份影响证据用于下一步提示和正式回执，禁止只在界面提示后照常通过。"""
    route = state.get("routing")
    if not route or state["stage"] not in (*change_scope.AUTHORS, "test-case-review"):
        return None
    modules = state.get("impact_map", {}).get("modules", {})
    paths = []
    unknown = False
    # 依赖表可覆盖整个项目。只从本次模块及其调用方、共享读写方传播。
    roots = set(route["modules"]) & modules.keys()
    _, affected, _ = change_scope.affected(modules, [], roots=roots)
    if state["stage"] in change_scope.AUTHORS:
        head = git.head_commit()
        base = state.get("delivery_base")
        if head and head != base and hasattr(git, "changed_files"):
            changes = git.changed_files(base, head)
            paths = [p for p in changes or [] if not p.startswith(("workspace/", ".volvra/"))]
            _, affected, missing = change_scope.affected(modules, paths, roots=roots)
            known = {row["source"] for row in route["basis"] if row["origin"] == "project"}
            unknown = changes is None or bool(set(missing) - known)
    risks = {risk for name in affected for risk in modules[name].get("risks", [])}
    suggestion = routing.escalate(route, modules=sorted(affected), paths=paths, impact_modules=modules,
                                  unknown=unknown or "global" in risks,
                                  concurrency=bool(risks or state["engineering"].get("concurrency")))
    if suggestion["level"] != route["level"]:
        return {"target": "requirements", "suggested_level": suggestion["level"],
                "reason": suggestion["reasons"][-1], "changed_files": paths}
    grade = state["flags"].get("tech_grade")
    floor = suggestion["minimum_tech_grade"]
    if grade and routing.GRADES.index(grade) < routing.GRADES.index(floor):
        return {"target": "tech", "minimum_tech_grade": floor,
                "reason": suggestion["reasons"][-1], "changed_files": paths}
    return None


def prepare_action(state):
    bug = state["flags"]["bug"]
    owner = "volvra-qa-owner" if bug else "volvra-product-owner"
    skills = ["volvra-redline-assessment"]
    if bug:
        skills.append("volvra-defect-reporting")
    elif requirement_coverage.enabled(state["routing"]):
        if state["routing"]["existing_code"]:
            skills.append("volvra-impact-analysis")
        skills.extend(["volvra-requirement-analysis", "volvra-requirement-challenge",
                       "volvra-acceptance-criteria", "volvra-requirement-completeness-review",
                       "volvra-prd-writing", "volvra-prd-review"])
    task = {"owner": owner, "skills": skills, "artifacts": state["routing"]["required"],
            "execution": "subagent" if bug else "inline"}
    if not bug:
        task["metrics_guide"] = METRICS_GUIDE
    return task


def finish_investigation(state, receipt):
    """复现通过只代表调查可信，只有已证实的偏差可以继续技术设计。"""
    stage = state["stage"]
    if stage == "bug-assessment":
        if receipt["assessment"] == "requirement":
            state["routing_revision"] = "产品复核为新增行为，请按需求重新分流"
        else:
            state["stage"] = "bug-reproduce"
    else:
        outcome = receipt["reproduction"]["outcome"]
        if outcome == "confirmed":
            state["stage"] = "tech-design"
        elif outcome == "expected-behavior":
            state["stage"] = "bug-assessment"
        elif outcome in ("already-fixed", "no-product-defect"):
            state.update(status="no-change", investigation_result=outcome)
        else:
            raise FlowError("调查结果不能进入技术设计")
