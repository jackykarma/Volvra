"""按同一份状态和回执计算流程指标，渲染面向负责人的交付报告。"""
import hashlib
import json
import re
from collections import Counter
from datetime import datetime

import change_scope
import defect_tracking
import engineering_metrics
import evidence_files
import first_pass_metrics
import flow_budget
import flow_policy
import flow_reconcile
import flow_support
import page_fidelity
import knowledge_flow
import product_records
import quality_state
import qa_evidence
import quality_feedback
import red_line_review
import red_lines
import requirement_name
import retest_ledger


def brief_action(action):
    """只压缩本次显示。派发、回执校验和进度原件始终使用完整对象。"""
    if action.get("action") not in ("prepare", "run-stage") or action.get("continuation") == "resolve":
        return action
    view = dict(action, brief=True)
    if "progress" in action:
        progress = action["progress"]
        # 大部分项目与顶层相同。只省略同值副本和已经写入进度页的历史清单。
        view["progress"] = {k: v for k, v in progress.items()
                            if k not in ("completed", "pending")
                            and (k not in action or action[k] != v)}
        if "runtime" in progress:
            runtime = progress["runtime"]
            current = {k: t for k, t in runtime["tasks"].items() if t.get("status") != "done"}
            view["progress"]["runtime"] = dict(runtime, tasks=current)
        view["progress"]["file"] = "flow/progress.md"
    if action.get("stage") == "verification" and "tasks" in action.get("quality", {}):
        quality = action["quality"]
        tasks = {}
        for name, task in quality["tasks"].items():
            if task.get("status") in ("done", "skipped") and not task.get("error"):
                # 仍保留结论、风险、依赖、摘要与证据位置。待派和格式错误项完整保留。
                task = {k: v for k, v in task.items() if k not in (
                    "inputs", "review_inputs", "trigger", "scope", "acceptance", "binding", "review_scope")}
            tasks[name] = task
        view["quality"] = dict(quality, tasks=tasks)
    return view


STAGES = {
    "bug-reproduce": "原版复现", "bug-assessment": "产品复核",
    "entry": "需求准备", "ux-design": "体验设计", "tech-design": "技术设计", "tech-review": "方案评审",
    "design-challenge": "质量挑战", "test-planning": "测试规划", "test-case-review": "用例评审",
    "implementation": "开发", "engineering-review": "独立工程评审", "build-check": "提测检查",
    "verification": "独立验证", "fix": "缺陷修复", "ux-review": "体验走查", "product-acceptance": "产品验收",
    "quality-review": "质量交付验收", "release-gate": "准出评估", "knowledge-capture": "经验沉淀",
}
OWNERS = {"human": "负责人", "volvra-flow-owner": "总控", "volvra-ux-owner": "体验团队",
          "volvra-dev-owner": "工程团队", "volvra-qa-owner": "质量团队",
          "volvra-product-owner": "产品团队", "volvra-data-owner": "数据团队"}
STEPS = {"reconcile": "缺陷对账", "candidate": "候选修复", "review": "候选独立评审",
         "ux-walkthrough": "体验走查", "ui-fidelity": "界面还原核对", "qa-regression": "专项回归",
         "qa-retest": "专项复测"}
OUTCOMES = {"running": "进行中", "checked": "已核对", "findings": "有发现", "blocked": "受阻", "cancelled": "已撤销",
            "pending": "待评审", "pass": "评审通过", "fail": "评审未通过", "withdrawn": "已撤回"}
STATUSES = ("passed", "failed", "unstable", "unverified")


def _metadata(req, relative, checksum=None):
    """进度只读小型 JSON 摘要。原件、媒体和日志由正式门禁核验。"""
    limit = 512 * 1024
    try:
        path = qa_evidence.local(req, relative)
        if path.stat().st_size > limit:
            return {}
        with path.open("rb") as stream:
            raw = stream.read(limit + 1)
        if len(raw) > limit or (checksum is not None and hashlib.sha256(raw).hexdigest() != checksum):
            return {}
        data = json.loads(raw)
        return data if isinstance(data, dict) else {}
    except (ValueError, OSError, RecursionError):
        return {}


def _baseline(state):
    """修订清空当前构建后仍标出上一版的提测基线。"""
    revision = state.get("revision", 0)
    # 工程作者一提交就会更新 build_commit，此时新版本可能还没有通过提测检查。
    if state.get("build_commit") and ("engineering" not in state or "build-check" in state["completed"]):
        return revision, state["build_commit"]
    for event in reversed(state.get("history", [])):
        if event["result"] == "revised":
            revision = event.get("revision", revision - 1)
            if event.get("previous_build"):
                return revision, event["previous_build"]
        if event["stage"] == "build-check" and event["result"] == "pass" and event.get("commit"):
            return revision, event["commit"]
    verified = state.get("quality", {}).get("verified", {})
    return verified.get("revision"), verified.get("build")


def _planned_cases(req, state, revision):
    plan = state.get("evidence", {}).get("plan")
    if revision in (None, state.get("revision", 0)):
        return {case["id"] for case in plan["cases"]} if plan else None
    records = state.get("documents", {}).get("records", [])
    latest = next((r for r in reversed(records) if r.get("stage") == "test-planning"
                   and r.get("result") == "pass" and qa_evidence.PLAN in r.get("files", {})), {})
    if not plan and latest.get("revision") == revision:
        try:
            return {case["id"] for case in flow_support.case_plan(req, state)}
        except (OSError, ValueError):
            return None  # 当前文件与旧计划不符时仍可统计已登记的原始记录。
    return None


def _coverage(req, state, revision, build, current, policies, *, snapshot=None, inherited_cases=None):
    evidence = state.get("evidence", {})
    planned = _planned_cases(req, state, revision)
    prefix = f"r{revision}/build-{build}/"
    physical = {p["scope"] for p in policies if p["rule"] == "physical-only"}
    devices = {}
    statuses, damaged = {}, set()
    count = unreadable = 0
    folder = None
    for n, (rel, sha) in enumerate(evidence.get("runs", {}).items()):
        if not rel.startswith(prefix) or evidence_files.superseded(evidence, n):
            continue
        match = re.fullmatch(r"(TC-[0-9]+)/run-[0-9]+/(?:result|interrupted)\.json", rel[len(prefix):])
        if not match or (planned is not None and match[1] not in planned):
            continue
        case = match[1]
        try:
            if folder is None:
                folder = qa_evidence.local(req, f"{qa_evidence.ROOT}/{prefix[:-1]}")
            run = _metadata(folder, rel[len(prefix):], sha)
        except (OSError, ValueError):
            run = {}
        if snapshot is not None:
            snapshot[rel] = None
        if (run.get("case") != case or run.get("revision") != revision or run.get("build") != build
                or run.get("status") not in STATUSES):
            unreadable += 1
            damaged.add(case)
            continue
        count += 1
        if snapshot is not None:
            # 仅内部调度使用。未验证原件可用于重建旧任务的补测台账，不把正文带进进度报告。
            snapshot[rel] = run if run["status"] == "unverified" else {
                k: run[k] for k in ("case", "status", "time", "source", "recovery", "capture_signature") if k in run}
        statuses.setdefault(case, []).append(run["status"])
        if physical:
            devices[case] = {k: run.get(k) for k in ("case", "build", "revision", "device_kind")}
    latest = {case: evidence_files.verdict(values) for case, values in statuses.items()}
    for case in damaged:
        if latest.get(case) == "passed":
            latest[case] = "unverified"
    counts = Counter(latest.values())
    inherited = set()
    if current and planned:
        if inherited_cases is None:
            inherited_cases = change_scope.inherited(state, req)
        inherited = (inherited_cases.keys() & planned) - latest.keys() - damaged
    missing = len(planned - latest.keys() - inherited) if planned is not None else None
    gaps = []
    if current and physical:
        gaps = flow_policy.release_gaps(state, {"runs": devices.values(), "cases": [
            {"id": case, "status": status} for case, status in latest.items()]})
    return {"revision": revision, "build": build, "current": current, "runs": count, "cases": len(latest),
            "planned": len(planned) if planned is not None else None, "unreadable": unreadable,
            "missing": missing, "uncovered": counts["unverified"] + (missing or 0), "inherited": len(inherited),
            "physical_gap": bool(physical.intersection(gaps)),
            **{key: counts[key] for key in STATUSES}}


def _gate_issues(req, state, ledger, recovery):
    """对账结果优先。老流程只读历史中最后一份尚未补正的验证回执，不扫描未提交文件。"""
    rejected = 0
    attempts = 0
    last = None
    for event in state.get("history", []):
        if event["stage"] == "verification" and event["result"] in (
                "gate-fail", "format-error", "pass", "fail", "needs-human"):
            last = event["result"]
            attempts += 1
            rejected += last == "gate-fail"
    record = ledger.get("reconciliation") or next(
        (item for item in recovery.get("runnable", []) if item.get("step") == "reconcile"), {})
    if record.get("issues"):
        unmatched = 0 if record.get("result") == "restored" else len(record.get("exception_cases", []))
        return rejected, record["issues"], unmatched
    if last != "gate-fail":
        return rejected, {}, 0
    number = state.get("runs", {}).get("verification", attempts)
    receipt = _metadata(req, f"flow/receipts/verification-{number}.json")
    issues = receipt.get("blocking_issues")
    if receipt.get("stage") != "verification" or receipt.get("attempt") != number or not isinstance(issues, list):
        return rejected, {}, 0
    return rejected, {item["id"]: item.get("severity") for item in issues
                      if isinstance(item, dict) and isinstance(item.get("id"), str)}, 0


def _defects(req, state, recovery):
    ledger = state.get("quality", {})
    bugs = ledger.get("defects", {})
    pending = ledger.get("pending_findings", {})
    statuses = Counter(item["status"] for item in bugs.values())
    rejected, issues, unmatched = _gate_issues(req, state, ledger, recovery)
    raw = Counter(level if level in ("P0", "P1", "建议") else "未知"
                  for key, level in issues.items() if key not in bugs and key not in pending)
    return {"registered": len(bugs), "open": statuses["open"] + statuses["reopened"],
            "closed": statuses["closed"], "pending_retest": statuses["pending-retest"],
            "deferred": statuses["deferred"], "pending_findings": len(pending) + len(page_fidelity.pending(state)),
            "exceptions": len(ledger.get("exceptions", {})), "red_line_gaps": len(ledger.get("red_line_gaps", {})),
            "gate_failures": rejected, "gate_issues": len(issues), "unmatched_cases": unmatched,
            "unregistered": sum(raw.values()), "unregistered_by_severity": dict(raw),
            "reconciliation": ledger.get("reconciliation", {}).get("result")}


def _engineering(req, state, revision, build):
    eng = state.get("engineering", {})
    results = eng.get("results", {})
    if not results and build:
        # 修订会撤销当前自测结果。只查已归档的工程检查摘要，绝不读取 execution.log。
        results = {}
        for rel, checksum in eng.get("runs", {}).items():
            if rel.startswith(f"engineering/evidence/r{revision}-") and rel.endswith("/result.json"):
                entry = _metadata(req, rel, checksum)
                if entry.get("commit") == build and entry.get("kind"):
                    results[entry["kind"]] = entry
    counts = Counter(item["status"] for item in results.values() if item.get("commit") == build)
    return {"passed": counts["passed"], "failed": counts["failed"], "build": build}


def _task(item):
    return {"step": item["step"], "owner": item.get("owner", "volvra-flow-owner")}


def _tasks_text(items):
    return "、".join(f"{OWNERS.get(t['owner'], '总控')}负责{STEPS.get(t['step'], '专项任务')}" for t in items)


def _next(state, action, recovery, runnable, running):
    kind = action.get("action", state["status"])
    owner = action.get("owner") or recovery.get("owner", "volvra-flow-owner")
    pause = action.get("pause") or state.get("pause") or {}
    human = bool(recovery.get("needs_answer") or pause.get("kind") or pause.get("needs_answer")
                 or pause.get("manual") or pause.get("decisions") or kind == "awaiting-decision")
    if kind == "no-change":
        return owner, False, "归档调查结论，无需交付改动"
    if kind == "aborted":
        return owner, False, "需求已终止，停止执行"
    if kind == "checkpoint":
        if action["budget"]["needs_user"]:
            return "human", True, "决定是否追加预算，或保留当前结果并停止派发"
        return owner, False, "核实在途进程、已完成证据和剩余风险，记录检查点后再派发"
    if action.get("knowledge_alert"):
        return owner, human, "核对知识变更对本次交付的影响"
    if action.get("cancel_support"):
        return "volvra-flow-owner", False, "核对并撤销已失效的专项任务，再按当前版本派发"
    if any(item["step"] == "reconcile" for item in runnable):
        return "volvra-qa-owner", False, "独立核对旧版验证失败回执，保留阻塞范围"
    if kind == "revision-required":
        return owner, human, "核对材料差异，恢复误改或修订受影响的范围"
    if pause.get("kind") == "authorization":
        return "human", True, f"向 {pause['approver']} 核实是否同意「{pause['scope']}」"
    if pause.get("kind") == "entry-answer":
        return "human", True, f"答复准备阶段的待确认事项「{pause['reason']}」"
    if action.get("needs_routing"):
        return owner, False, "核对授权范围，补齐分流事实并执行 prepare --routing"
    if human:
        return "human", True, {"requirements": "确认需求规格和原型" if state["flags"].get("needs_prototype", True) else "确认变更范围和验收条件", "style": "选择视觉偏好",
                               "ux": "确认体验设计"}.get(pause.get("kind"),
                                "审阅准出建议，决定是否放行" if kind == "awaiting-decision" else "答复暂停事项")
    if runnable:
        return "volvra-flow-owner", False, "派发可独立执行的任务"
    if recovery.get("overdue"):
        return "volvra-flow-owner", False, "专项超过 30 分钟未交回，核对进程和最近证据，确认停止后按 task_id 撤销"
    if running:
        return owner, False, "等专项结果提交后复核缺口"
    if kind == "paused":
        return owner, False, {"interrupted": "核对设备和已归档原件，按原阶段续跑未完成项",
                              "loop": "核对返工原因和新证据，满足恢复条件后再继续",
                              "gate": "补正最近一次门禁错误后恢复",
                              "format": "核对回执格式和枚举后恢复",
                              "dependency": "核对受阻依赖，确认可以独立修复的范围"}.get(
                                  recovery.get("source"), "核对暂停原因和恢复条件")
    if kind == "prepare" and action.get("project_setup"):
        return "volvra-flow-owner", False, "按已有进度核对项目接入条件"
    if kind == "branch-required":
        return owner, False, "核对需求分支和当前提交"
    return owner, False, "执行" + STAGES.get(state["stage"], state["stage"])


def _blockers(state, defects, coverage, verification, policies):
    if state["status"] == "no-change":
        return ["调查结束，无需改动，不生成准出建议"]
    reasons = []
    if not coverage["current"]:
        reasons.append("当前提交与提测基线不一致或尚未核实")
    if any(p["rule"] == "defer" for p in policies):
        reasons.append("延期测试未完成")
    if coverage["physical_gap"]:
        reasons.append("真机验证尚未完成")
    try:
        flow_reconcile.check_release(state)
    except ValueError:
        reasons.append("历史台账无法恢复，须核对原单及新构建复验结果")
    if defects["open"] or defects["pending_retest"]:
        reasons.append("存在未闭合缺陷")
    if defects["pending_findings"] or defects["exceptions"] or defects["unregistered"] or defects["unmatched_cases"]:
        reasons.append("验证发现尚待核实")
    if defects["red_line_gaps"]:
        reasons.append("红线尚待复验")
    if coverage["current"] and (coverage["unreadable"] or coverage["failed"] or coverage["unstable"]
                                or coverage["uncovered"]):
        reasons.append("当前构建存在失败、取证异常或未覆盖项")
    if (not verification or not verification["current"] or "verification" not in state["completed"]
            or any(verification[k] for k in ("failed", "unstable", "unverified"))):
        reasons.append("正式独立验证尚未通过")
    gate = next((event for event in reversed(state["history"])
                 if event["stage"] == "release-gate" and event["result"] in ("pass", "fail")), {})
    if "release-gate" not in state["completed"] or not gate:
        reasons.append("待准出评估")
    elif gate.get("result") == "fail":
        reasons.append("准出未通过")
    elif "conditional" in gate.get("conclusions", {}).values():
        reasons.append("需核对准出条件")
    if state["status"] != "awaiting-decision":
        reasons.append("需求已终止" if state["status"] == "aborted" else "交付尚未完成")
    return reasons


def _end_time(state, history, now):
    if history and state["status"] in ("aborted", "awaiting-decision", "no-change"):
        return parse_time(history[-1]["at"])
    return now


def _timing(state, history, end, budget=None):
    """只统计有起点的确认等待。切换模式、修订或终止也可能结束确认。"""
    if budget is None:
        budget = flow_budget.inspect(state, end.isoformat())
    waiting = None
    closed = 0
    for event in history:
        result = event["result"]
        if (result in ("waiting", "needs-human") or event.get("needs_answer") or event.get("decisions")
                or (result == "paused" and event.get("kind") == "authorization")):
            waiting = event["at"]
        elif waiting and (result in ("resumed", "revised", "aborted") or
                          (result == "mode-changed" and event.get("kind") in ("requirements", "style", "ux"))):
            closed += max(0, int((parse_time(event["at"]) - parse_time(waiting)).total_seconds()))
            waiting = None
    pause = state.get("pause") or {}
    current = 0
    if state["status"] == "paused" and (pause.get("kind") or pause.get("needs_answer") or pause.get("decisions")):
        since = waiting or pause.get("since")
        if since:
            current = max(0, int((end - parse_time(since)).total_seconds()))
    return {
        "elapsed_seconds": max(0, int((end - parse_time(history[0]["at"])).total_seconds())) if history else 0,
        "budget_seconds": budget["active_seconds"] if budget else None,
        "confirmation_wait_seconds": closed + current,
        "current_wait_seconds": current,
    }


def _return_counts(state):
    history = state["history"]
    counts = Counter(e["result"] for e in history)
    formal = state.get("dispatch_budget", {}).get("reworks")
    if formal is None:
        # 无整单预算的旧单沿用历史中的合并退回标记。准出不放行仍进入后续汇总。
        formal = sum(e.get("review_return", e["result"] == "fail" and e["stage"] != "release-gate")
                     for e in history)
    return {"formal_reworks": formal, "failed_receipts": counts["fail"],
            "format_errors": counts["format-error"], "gate_failures": counts["gate-fail"]}


def _runtime(state, action, coverage, now):
    """按墙钟算流程时间，各任务仅统计开始和状态切换间隔，不相加推算总耗时。"""
    history = [item for item in state["history"] if item.get("at")]
    if not history:
        return {}
    end = _end_time(state, history, now)
    start = next((e for e in reversed(history) if e["result"] in ("pass", "fail", "revised")), history[0])

    def seconds(at, until=end):
        return max(0, int((until - parse_time(at)).total_seconds()))

    elapsed = seconds(start["at"])
    qa = action.get("quality", {})
    tasks = qa.get("tasks", {}) if state["stage"] == "verification" else {}
    live = state.get("quality", {}).get("live", {})
    activities = live.get("activity", {}).get(qa.get("round"), {})
    if action.get("action") == "checkpoint" and state["stage"] == "verification":
        activities = live.get("activity", {}).get(quality_state.round_id(state), {})
        tasks = {name: {"status": events[-1]["status"]} for name, events in activities.items() if events}
    entries, recover = {}, []
    for key, task in tasks.items():
        if task["status"] == "skipped":
            continue
        steps = activities.get(key, [])
        times = Counter()
        for index, event in enumerate(steps):
            until = end
            if index + 1 < len(steps):
                until = parse_time(steps[index + 1]["at"])
            elif task["status"] == "done":
                # 遗漏停止事件时只计到最近一次报告，不把之后的等待算作执行时间。
                until = parse_time(event.get("heartbeat", event["at"]))
            times[event["status"]] += seconds(event["at"], until)
        last = steps[-1] if steps else {}
        status = task["status"]
        if status == "ready" and last:
            status = last["status"] if last["status"] != "done" else "pending-receipt"
        if last and status in ("running", "waiting") and seconds(last.get("heartbeat", last["at"])) >= 1800:
            recover.append(f"核对 {key} 进程、设备和最近证据，确认停止后释放资源并从断点继续")
        if status == "invalid":
            recover.append(f"核对 {key} 上游摘要，保留有效原件并补交回执")
        entries[key] = {"status": status, "running_seconds": times["running"],
                        "waiting_seconds": times["waiting"], "resource": last.get("resource")}
    errors = [e for e in history if e["stage"] == state["stage"]
              and e["result"] in ("gate-fail", "format-error") and e["at"] >= start["at"]]
    if len(errors) >= 2 and errors[-1].get("reasons") == errors[-2].get("reasons"):
        recover.append("同一门禁连续报错，停止原样重试，核对原件与回执后只补缺项")
    retries = Counter(e["stage"] for e in history if e["result"] == "fail")
    if retries[state["stage"]] >= 2:
        recover.append("本阶段多次提交失败回执，先核对原反例和相邻影响，再交独立复验")
    rows = [row for key, row in quality_state.findings(state).items()
            if key not in state["quality"]["defects"] or row["status"] in ("working", "candidate")]
    counts = Counter(item["status"] for item in rows if item["status"] not in ("dismissed", "integrated", "replaced"))
    eta = None
    measured = coverage["cases"] - coverage.get("unverified", 0)
    if (state["stage"] == "verification" and state["status"] == "running" and coverage["current"]
            and action.get("action") != "checkpoint"
            and coverage["missing"] is not None and measured and not coverage["unreadable"]
            and start["stage"] in ("build-check", "implementation", "fix") and elapsed > 0):
        eta = round(elapsed * coverage["missing"] / measured)
    return {**_timing(state, history, end, action.get("budget")), **_return_counts(state), "stage_seconds": elapsed,
            "remaining_capture_seconds": eta, "tasks": entries, "rework": dict(retries),
            "live_findings": dict(counts), "unreported": len(qa.get("live", {}).get("missing", [])),
            "recovery": recover}


def progress(req, state, action, head, stages, *, snapshot=None, now=None):
    """交付快照仅投递汇总和已知操作，不复制回执正文、受限用例、执行人或授权原文。"""
    ledger = state.get("quality", {})
    revision, build = _baseline(state)
    matches = head == build if head and build else None
    current = bool(matches and revision == state.get("revision", 0) and state.get("build_commit") == build)
    recovery = action.get("recovery", {})
    runnable = [_task(item) for item in recovery.get("runnable", [])]
    tasks = {item["task_id"]: item for item in state.get("support", [])}
    active = [t for t in recovery.get("running", [])
              if tasks.get(t.get("task_id"), {}).get("verdict", "running") == "running"]
    running = [_task(item) for item in active]
    active_ids = {t.get("task_id") for t in active}
    owner, human, step = _next(state, action, recovery, runnable, running)
    support = [{"step": t["step"], "revision": t["revision"], "commit": t["commit"], "verdict": t["verdict"],
                "checked": len(t.get("checked", [])), "gaps": len(t.get("gaps", []))}
               for key, t in tasks.items() if t["verdict"] != "running" or key in active_ids]
    candidates = [{"revision": batch["revision"], "commit": batch["commit"], "fixes": len(batch.get("fixes", [])),
                   "review": batch.get("review", {}).get("verdict", "pending")}
                  for batch in ledger.get("candidate_repairs", [])]
    verification = None
    if verified := ledger.get("verified"):
        audit = ledger.get("reconciliation", {})
        verification = {"build": verified["build"], "revision": verified["revision"],
                        "recovered": audit.get("result") == "restored" and
                                     (audit.get("revision"), audit.get("build")) == (verified["revision"], verified["build"]),
                        "current": current and (revision, build) == (verified["revision"], verified["build"]),
                        **{key: verified.get(key, 0) for key in STATUSES}}
    policies = [{"scope": p["scope"], "rule": p["rule"]} for p in action.get("test_policies", [])]
    coverage = _coverage(req, state, revision, build, current, policies, snapshot=snapshot,
                         inherited_cases=action.get("delivery", {}).get("inherit"))
    defects = _defects(req, state, recovery)
    blockers = _blockers(state, defects, coverage, verification, policies)
    instant = parse_time(now) if now else datetime.now().astimezone()
    runtime = _runtime(state, action, coverage, instant) if state.get("delivery_version") == 6 else {}
    if runtime.get("live_findings") or runtime.get("unreported"):
        blockers.append("实时发现待核实、汇总或复验")
        if action.get("quality", {}).get("live", {}).get("repairs") and not human:
            owner, step = "volvra-flow-owner", "先派发隔离修复，质量团队继续未受影响的验证"
    return {
        **({"runtime": runtime} if runtime else {}),
        **({"budget": {k: v for k, v in action["budget"].items() if k != "token"}}
           if "budget" in action else {}),
        "requirement_id": state["requirement_id"], "revision": state.get("revision", 0),
        "requirement_title": requirement_name.prd_title(req, product_records.primary_path(state)),
        **({"routing": action["routing"], "original_commit": state["routing"].get("baseline_commit"),
            "pending_items": sum(r["status"] == "pending" for r in state["routing"]["related"]),
            "investigation_result": state.get("investigation_result")} if "routing" in action else {}),
        "stage": state["stage"], "status": state["status"],
        "completed": [stage for stage in stages if stage in state["completed"]],
        "pending": [] if state["status"] == "no-change" else [stage for stage in stages if stage not in state["completed"]],
        "head": head, "baseline": build, "baseline_revision": revision, "head_matches_baseline": matches,
        "owner": owner, "needs_user": human, "next_step": step, "running": running, "runnable": runnable,
        "test_policies": policies,
        "support": support, "engineering": _engineering(req, state, revision, build), "candidates": candidates,
        "coverage": coverage, "verification": verification, "defects": defects,
        "release_blocked": bool(blockers), "blockers": blockers,
    }


def _results(row):
    return f"通过 {row['passed']}、失败 {row['failed']}、不稳定 {row['unstable']}、未验证 {row['unverified']}"


def _time_text(record):
    budget = record["budget_seconds"]
    charge = f"派发预算已用 {format_duration(budget)}" if budget is not None else "未记录派发预算"
    current = record["current_wait_seconds"]
    ongoing = f"（本次已等 {format_duration(current)}）" if current else ""
    return (f"总历时 {format_duration(record['elapsed_seconds'])}，{charge}，"
            f"已登记的确认等待 {format_duration(record['confirmation_wait_seconds'])}{ongoing}。"
            "未登记的离线时间无法单独核算，不能据此推算实际工时。")


def _return_text(record):
    note = ("同版方案的双评审合并退回只计一次，准出不放行不计返工。"
            if record["formal_reworks"] != record["failed_receipts"] else "")
    return (f"正式返工 {record['formal_reworks']} 次，失败回执 {record['failed_receipts']} 份，"
            f"格式补正 {record['format_errors']} 次，门禁补正 {record['gate_failures']} 次。{note}")


def progress_markdown(progress):
    """与 next 和 report 共用同一份快照。"""
    p = progress
    owner = OWNERS.get(p["owner"], "总控")
    stage = STAGES.get(p["stage"], p["stage"])
    status = {"preparing": "准备中", "running": "执行中", "paused": "已暂停", "awaiting-decision": "待负责人决定",
              "aborted": "已终止", "no-change": "调查结束"}.get(p["status"], p["status"])
    budget = p.get("budget", {})
    if budget.get("reasons"):
        status = "活动待核实，停止新派发" if "inactive" in budget["reasons"] else "预算已到，停止新派发"
    lines = [
        f"# 交付进度 · {p['requirement_id']}", "",
        *([f"需求标题　{p['requirement_title']}", ""] if p.get("requirement_title") else []),
        f"R{p['revision']} · {stage} · {status}。{'需要用户答复' if p['needs_user'] else '当前无需用户答复'}。",
        f"下一步由{owner}{p['next_step']}。" if p["status"] != "aborted" else "需求已终止，停止执行。",
    ]
    runtime = p.get("runtime")
    if runtime:
        lines += ["- " + _time_text(runtime), "- " + _return_text(runtime)]
    if budget:
        if not runtime:
            lines.append(f"- 派发预算已用 {format_duration(budget['active_seconds'])}，正式返工 {budget['reworks']} 次。")
        lines.append(f"- 派发预算上限 {format_duration(budget['limit_seconds'])}，"
                     f"正式返工上限 {budget['limit_reworks']} 次。最近活动 {budget['last_activity']}。")
    if route := p.get("routing"):
        if route.get("performance"):
            lines.append("- " + route["performance"]["advice"])
        level = {"small": "微小", "local": "局部", "cross-module": "跨模块", "high-risk": "高风险", "system": "系统级"}
        label = "独立 Bug" if route["kind"] == "bug" else level[route["level"]] + "需求"
        ui = {"none": "无界面", "reuse": "复用原界面并实测", "design": "补充设计"}[route["ui_scope"]]
        lines.append(f"- {label} {route.get('severity', '')} · {ui} · 依据 " + "、".join(route["required"]))
        if p["original_commit"]:
            lines.append("- 原版提交 " + p["original_commit"])
        if p["pending_items"]:
            lines.append(f"- 另有 {p['pending_items']} 个独立诉求待处理")
        if p["status"] == "no-change":
            result = "目标版本已有修复" if p["investigation_result"] == "already-fixed" else "核实后未发现产品缺陷"
            return "\n".join([*lines, f"- {result}，无需改动，不生成准出建议。详见 quality/reproduction.md。"])
        lines.append(f"- 技术方案最低等级 {route['minimum_tech_grade']}，" + "、".join(route["reasons"]))
        lines.extend(f"- 省去 {STAGES.get(key, key)}（{reason}）" for key, reason in route["omitted"].items())
    if p["running"]:
        lines.append("- 正在执行　" + _tasks_text(p["running"]))
    if p["runnable"]:
        lines.append("- 待派发　" + _tasks_text(p["runnable"]))
    for key, label in (("completed", "已完成"), ("pending", "待完成")):
        lines.append(f"- {label} {len(p[key])} 项　" + "、".join(STAGES.get(s, s) for s in p[key]))
    baseline = f"R{p['baseline_revision']} {p['baseline'][:7]}" if p["baseline"] else "未登记"
    match = {True: "一致", False: "不一致", None: "无法比较"}[p["head_matches_baseline"]]
    lines += ["", "## 构建与验收", "",
              f"- 当前提交 {(p['head'] or '未知')[:7]}，提测基线 {baseline}，两者{match}。"]
    eng = p["engineering"]
    lines.append(f"- 基线工程自测通过 {eng['passed']} 项、失败 {eng['failed']} 项。"
                 if eng["passed"] + eng["failed"] else "- 工程自测未登记。")
    for batch in p["candidates"]:
        count = f"涉及 {batch['fixes']} 单" if batch["fixes"] else "未登记单数"
        lines.append(f"- 候选修复 {batch['commit'][:7]} {count}，"
                     f"{OUTCOMES[batch['review']]}。关单仍以正式独立复验为准。")
    raw = p["coverage"]
    if raw["runs"] or raw["planned"] is not None:
        scope = "当前" if raw["current"] else "历史或待核对的"
        planned = f"计划 {raw['planned']} 条" if raw["planned"] is not None else "计划总数未知"
        missing = f"未覆盖 {raw['uncovered']} 条，其中未执行 {raw['missing']} 条" if raw["planned"] is not None else (
            f"已登记用例中未覆盖 {raw['uncovered']} 条")
        lines.append(f"- {scope}原始取证（{planned}）共 {raw['runs']} 次，去重后 {raw['cases']} 条用例。"
                     f"{_results(raw)}。{missing}。")
        if raw.get("inherited"):
            lines.append(f"- 另有 {raw['inherited']} 条用例沿用原构建依据，未计入本次实测。")
    else:
        lines.append("- 暂无取证记录，覆盖范围未知。")
    if raw["unreadable"]:
        lines.append(f"- {raw['unreadable']} 份取证摘要无法核对，未计入结果。")
    if backlog := p.get("retests"):
        lines.append(f"- [补测台账](../quality/retest-ledger.json)　待条件具备或核实 {backlog['waiting']} 项，"
                     f"可安排 {backlog['ready']} 项。")
    if verified := p["verification"]:
        scope = "当前" if verified["current"] else "历史"
        label = "补核的历史失败回执" if verified["recovered"] else scope + "正式独立验证"
        lines.append(f"- {label}（R{verified['revision']} {verified['build'][:7]}）{_results(verified)}。")
    else:
        lines.append("- 正式独立验证未登记。")
    for item in p["support"]:
        row = f"- {STEPS[item['step']]}（R{item['revision']} {item['commit'][:7]}）{OUTCOMES[item['verdict']]}"
        if item["verdict"] not in ("running", "cancelled"):
            row += f"，已核对 {item['checked']} 项、缺口 {item['gaps']} 项"
        lines.append(row + "。")
    if p["support"]:
        lines.append("- 专项检查不能替代正式独立复验。")
    for policy in p["test_policies"]:
        lines.append(f"- {policy['scope']}（{'仅真机' if policy['rule'] == 'physical-only' else '延期'}）")
    if runtime:
        lines += ["", "## 用时与任务", "", f"- 本阶段历时 {format_duration(runtime['stage_seconds'])}。"]
        if runtime["remaining_capture_seconds"] is not None:
            lines.append("- 按本轮去重实测速度（未验证不计入实测），剩余首次取证约需 "
                         + format_duration(runtime["remaining_capture_seconds"]) + "。不含补测、修复和后续验收。")
        labels = {"ready": "待领取", "running": "执行中", "waiting": "等待", "stopped": "已停止",
                  "done": "已交回", "pending-receipt": "待交回执", "invalid": "回执有误"}
        resources = {"device": "设备", "fixture": "素材", "upstream": "上游", "other": "其他"}
        for key, task in runtime["tasks"].items():
            label = labels[task["status"]]
            if task["status"] == "waiting":
                label += resources.get(task["resource"], "上游")
            lines.append(f"- {key} {label}。记录为执行中 {format_duration(task['running_seconds'])}，"
                         f"等待 {format_duration(task['waiting_seconds'])}。")
        counts = runtime["live_findings"]
        lines.append(f"- 实时发现待核实 {counts.get('reported', 0)} 单，待领取 {counts.get('confirmed', 0)} 单，"
                     f"隔离修复中 {counts.get('working', 0)} 单，候选待采用 {counts.get('candidate', 0)} 单。"
                     f"专项另报 {runtime['unreported']} 单待录入。")
        lines.extend(f"- {step}。" for step in runtime["recovery"])
    bugs = p["defects"]
    severity = "、".join(f"{k} {v} 项" for k, v in sorted(bugs["unregistered_by_severity"].items()))
    lines += ["", "## 缺陷与准出", "",
              f"- 正式登记 {bugs['registered']} 单，待修复 {bugs['open']}、待复验 {bugs['pending_retest']}、"
              f"已关闭 {bugs['closed']}、已延期 {bugs['deferred']}。",
              f"- 验证回执被门禁拒绝 {bugs['gate_failures']} 次。待核实发现 {bugs['pending_findings']} 项，"
              f"未登记 {bugs['unregistered']} 项" + (f"（{severity}）。" if severity else "。"),
              f"- 未关联缺陷的失败用例 {bugs['unmatched_cases']} 条，待核实用例 {bugs['exceptions']} 条，"
              f"红线复验缺口 {bugs['red_line_gaps']} 项。",
              "- " + ("发布受阻。" + "、".join(p["blockers"]) + "。" if p["release_blocked"]
                      else "准出评估通过，放行仍由负责人决定。")]
    return "\n".join(lines)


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


def first_attempts(history):
    """同一修订的同一阶段只取首个可判定结果，不能从修订会清空的 completed 反推。"""
    by_revision = {}
    revision = 0
    for entry in history:
        result = entry["result"]
        # 旧状态只有 revised 事件记轮次，值为修订前的轮次。
        revision = entry.get("revision", revision)
        if result == "revised":
            revision += 1
        elif entry["stage"] != "entry" and result in ("pass", "fail", "gate-fail", "format-error"):
            by_revision.setdefault(str(revision), {}).setdefault(entry["stage"], result)
    passed = sum(result == "pass" for stages in by_revision.values() for result in stages.values())
    total = sum(len(stages) for stages in by_revision.values())
    return {
        "first_pass_by_revision": by_revision,
        "first_pass_numerator": passed,
        "first_pass_denominator": total,
        "first_pass_rate": round(passed / total * 100, 1) if total else None,
    }


def participation(state):
    """按恢复来源区分等待。旧记录只凭明确的确认点或待答项归入人工等待。"""
    history = state["history"]
    stage_seconds = {}
    waits = Counter()
    resumes = Counter()
    decisions = Counter(item["actor"] for item in state.get("intake", []))
    decisions["human"] += sum(row.get("actor") == "human" for row in state.get("test_policies", []))
    for prev, cur in zip(history, history[1:]):
        seconds = (parse_time(cur["at"]) - parse_time(prev["at"])).total_seconds()
        if cur["result"] != "resumed":
            stage_seconds[cur["stage"]] = stage_seconds.get(cur["stage"], 0.0) + seconds
            continue
        requested = len(prev.get("decisions", []))
        required = bool(cur.get("kind") or requested or prev["result"] in ("waiting", "needs-human"))
        actor = cur.get("actor", "human" if required else "unknown")
        waits[actor] += seconds
        resumes[actor] += 1
        if actor == "human" and cur.get("has_decision", required):
            decisions["human"] += max(1, requested)
    total = 0.0
    if history:
        total = (parse_time(history[-1]["at"]) - parse_time(history[0]["at"])).total_seconds()
    pause = state.get("pause") or {}
    pending = max(len(pause.get("decisions", [])), int(bool(pause.get("kind") or pause.get("needs_answer"))))
    return {
        "total_seconds": round(total),
        "human_wait_seconds": round(waits["human"]),
        "auto_pause_seconds": round(waits["auto"]),
        "unknown_pause_seconds": round(waits["unknown"]),
        "stage_seconds": {stage: round(seconds) for stage, seconds in stage_seconds.items()},
        "pauses": sum(resumes.values()) + int(state["status"] == "paused"),
        "human_resumes": resumes["human"],
        "auto_resumes": resumes["auto"],
        "unknown_resumes": resumes["unknown"],
        # 旧字段包含已提出但尚未答复的事项，报告另列实答和待答。
        "human_decisions": decisions["human"] + pending,
        "human_decisions_recorded": decisions["human"],
        "pending_decisions": pending,
        "auto_decisions": decisions["auto"],
    }


def metrics(state, receipts, *, now=None):
    """汇总耗时、门禁与回环、暂停与人工决定、一次通过率等指标。"""
    history = state["history"]
    end = _end_time(state, history, parse_time(now) if now else datetime.now().astimezone())
    gates = Counter(e["stage"] for e in history if e["result"] == "gate-fail")
    skipped = 0
    blocking = 0
    for receipt in receipts:
        skipped += len(receipt["skipped"])
        blocking += len(receipt["blocking_issues"])
    quality = {}
    if "quality" in state:
        ledger = state["quality"]
        quality = defect_tracking.metrics(state)
        quality.update(registered_defects=len(ledger["defects"]),
                       pending_findings=len(ledger.get("pending_findings", {})) + len(page_fidelity.pending(state)),
                       exceptions=len(ledger.get("exceptions", {})),
                       blocked_fixes=sorted(ledger.get("blocked_fixes", {})),
                       red_line_gaps=ledger.get("red_line_gaps", {}),
                       candidate_batches=[{"commit": batch["commit"], "revision": batch["revision"],
                                           "ids": [item["id"] for item in batch.get("fixes", [])],
                                           "review": batch.get("review", {}).get("verdict", "pending")}
                                          for batch in ledger.get("candidate_repairs", [])])
    if state.get("quality", {}).get("feedback"):
        quality["feedback"] = quality_feedback.summary(state)
    if state["flags"].get("red_line_scope") and red_lines.current(state):
        quality["red_lines"] = red_line_review.metrics(state)
    if state.get("quality", {}).get("delivery") and "verification" in state["completed"]:
        delivery = state["quality"]["delivery"]
        quality["tasks"] = {k: t.get("result", "skipped") for k, t in delivery["tasks"].items()}
        quality["review_returns"] = sum(e["stage"] == "quality-review" and e["result"] == "fail" for e in history)
    feasibility = {}
    if "plan" in state.get("evidence", {}):
        plan = qa_evidence.feasibility(state)
        feasibility = {"requires": plan["requires"], "mixed_cases": len(plan["mixed_cases"])}
    return {
        "requirement_id": state["requirement_id"],
        "status": state["status"],
        "mode": state.get("mode", "legacy"),
        **participation(state),
        **_timing(state, history, end),
        **_return_counts(state),
        **first_attempts(history),
        "runs": dict(state["runs"]),
        "gate_failures_by_stage": dict(gates),
        "loop_backs": sum(e.get("review_return", e["result"] == "fail") for e in history),
        "skipped_skills": skipped,
        "blocking_issues": blocking,
        **({"design_guards": red_lines.summary(state)} if red_lines.current(state) else {}),
        **({"engineering": {**engineering_metrics.summary(state["engineering"]),
                            "first_pass": first_pass_metrics.summary(state)}} if "engineering" in state else {}),
        **({"quality": quality} if quality else {}),
        **({"feasibility": feasibility} if feasibility else {}),
        **({"knowledge": knowledge_flow.summary(state)} if "knowledge_usage" in state else {}),
    }


def _motion_report(state):
    """只展示已通过交接的当前版本。返工期间不能沿用上轮验证结论。"""
    completed = set(state["completed"])
    cases = state["evidence"].get("plan", {}).get("cases", [])
    delivery = state["quality"].get("delivery", {}) if "verification" in completed else {}
    checked = (state["engineering"].get("origin") in completed and state["stage"] not in ("implementation", "fix"))
    lines = ["", "## 动效核对", "", "| 编号 | 工程自查 | 用例与判定 | 体验走查 |", "| --- | --- | --- | --- |"]
    for key in state["flags"]["motion_ids"]:
        results = []
        for case in cases:
            if key in case.get("motion_ids", []):
                status = delivery.get("cases", {}).get(case["id"])
                results.append(f"{case['id']} {qa_evidence.LABELS.get(status, '待验证')}")
        ux = "待走查"
        if "ux-review" in completed:
            ux = "未验证" if key in delivery["motion_unverified"] else "通过"
        lines.append(f"| {key} | {'通过' if checked else '待自查'} | {'、'.join(results) or '待规划'} | {ux} |")
    return lines


def report(state, receipts, documents, decisions, *, now=None, include_totals=True):
    rid = state["requirement_id"]
    summary = metrics(state, receipts, now=now)
    lines = [
        f"需求：{rid}",
        f"模式：{summary['mode']}，修订轮次：{state.get('revision', 0)}",
        f"状态：{state['status']}，当前阶段：{state['stage']}",
        f"标志：{json.dumps(state['flags'], ensure_ascii=False)}",
        f"当前构建：{state['build_commit'] or '无'}",
        f"知识库版本：{state.get('knowledge_commit') or '无'}",
    ]
    if route := state.get("routing"):
        lines += ["", "## 分流依据", ""]
        lines.extend(f"- {b['source']}　{b['finding']}" for b in route["basis"])
        lines.extend(f"- {item['status']}　{item.get('requirement_id', '')} {item['goal']}"
                     for item in route["related"])
        if state.get("routing_revision"):
            lines.append(f"- {state['routing_revision']}")
    if grant := state.get("authorization"):
        lines += ["", "## 入口授权", "", f"- {grant['approver']} 已同意「{grant['scope']}」", f"- 依据　{grant['evidence']}"]
    lines.extend(f"- 警告：{warning}" for warning in state.get("warnings", []))
    if stats := summary.get("knowledge"):
        lines.append(f"知识投递 {stats['delivered']} 条次，预算未容纳 {stats['omitted']} 条次。"
                     f"反馈采纳 {stats['used']}，有误 {stats['error']}，漏检 {stats['missed']}，未用 {stats['unused']}")
    if state.get("engineering", {}).get("trend"):
        lines.extend(engineering_metrics.report(state["engineering"]))
        lines.extend(first_pass_metrics.report(summary["engineering"]["first_pass"]))
    if state.get("evidence", {}).get("runs"):
        lines.append("测试证据：quality/evidence/index.html（历史记录见 manifest.json）")
    if state.get("retest_ledger"):
        totals = Counter(row["status"] for row in retest_ledger.entries(state))
        lines.append(f"补测台账 `{retest_ledger.PATH}`　待补测 {totals['pending']} 项，"
                     f"已通过 {totals['passed']} 项，失败或不稳定 {totals['failed'] + totals['unstable']} 项，"
                     f"旧计划或构建 {totals['superseded']} 项。")
    quality = summary.get("quality", {})
    if "red_lines" in quality:
        lines.extend(red_line_review.report(quality["red_lines"]))
    if guards := summary.get("design_guards"):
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
    if evidence := summary.get("feasibility"):
        counts = evidence["requires"]
        lines.append(f"计划要求截图 {counts['screenshot']} 条、录屏 {counts['recording']} 条、"
                     f"回读 {counts['readback']} 条、日志 {counts['log']} 条（按用例计）。"
                     f"需复核的混合用例有 {evidence['mixed_cases']} 条。")
    if verified := quality.get("verified"):
        lines.append(f"当前构建验证：通过 {verified.get('passed', 0)}，失败 {verified.get('failed', 0)}，"
                     f"不稳定 {verified.get('unstable', 0)}，未验证 {verified.get('unverified', 0)}")
    if state["flags"].get("motion_ids"):
        lines.extend(_motion_report(state))
    if state["flags"].get("page_ids"):
        lines.extend(page_fidelity.report(state))
    bugs = state.get("quality", {}).get("defects", {})
    lines += ["", "## 缺陷追踪"]
    if "registered_defects" in quality:
        registered = f"正式缺陷已登记 {len(bugs)} 单（含已关闭）" if bugs else "正式缺陷未登记"
        lines.append(f"{registered}，待确认 {quality['pending_findings']} 项，待核实用例 {quality['exceptions']} 项。")
        if quality["blocked_fixes"]:
            lines.append("依赖未解决的缺陷 " + "、".join(quality["blocked_fixes"]))
        for rule, cases in quality["red_line_gaps"].items():
            lines.append(f"- {rule} 待独立复验 " + "、".join(cases))
        labels = {"pending": "待评审", "pass": "评审通过", "fail": "评审未通过", "withdrawn": "已撤回"}
        for batch in quality["candidate_batches"]:
            lines.append(f"- R{batch['revision']} 候选修复 {batch['commit'][:7]}"
                         f"（{labels[batch['review']]}） {'、'.join(batch['ids'])}。关单以正式复验为准。")
    else:
        lines.append("旧流程没有缺陷台账，无法统计正式缺陷。")
    for key, bug in bugs.items():
        events = "、".join(f"{defect_tracking.LABELS[e['status']]}（{e['build'][:7]}）" for e in bug["history"])
        lines.append(f"- {key} {bug['severity']} {bug['report']['title']} {events}")
    if "technical_decisions" in state:
        count = len(state["technical_decisions"]["decisions"])
        lines.append(f"技术决策：{count} 项，见 engineering/technical-decisions.md 和 .json")
    if "documents" in state:
        lines += ["", "## 当前交付文件", *documents]
    lines += ["", "## 指标"]
    if include_totals:
        lines += ["- " + _time_text(summary), "- " + _return_text(summary)]
    for stage, seconds in summary["stage_seconds"].items():
        lines.append(f"- {stage} 已记录的阶段间隔 {format_duration(seconds)}")
    human = summary["human_decisions_recorded"]
    decision_summary = f"已记录人工决定 {human} 项" if human else "人工决定未登记"
    rate = summary["first_pass_rate"]
    share = f"{summary['first_pass_numerator']}/{summary['first_pass_denominator']}"
    gates = "、".join(f"{stage} {count} 次" for stage, count in summary["gate_failures_by_stage"].items())
    if gates:
        lines.append(f"- 门禁不通过的阶段包括 {gates}")
    lines.extend([
        f"- 暂停 {summary['pauses']} 次，人工恢复 {summary['human_resumes']} 次，自动恢复 {summary['auto_resumes']} 次"
        f"（暂停 {format_duration(summary['auto_pause_seconds'])}），恢复来源未知 {summary['unknown_resumes']} 次"
        f"（暂停 {format_duration(summary['unknown_pause_seconds'])}）",
        f"- {decision_summary}，待答 {summary['pending_decisions']} 项，"
        f"自动假设 {summary['auto_decisions']} 项",
        f"- 阻塞问题记录 {summary['blocking_issues']} 条，跳过技能 {summary['skipped_skills']} 项",
        f"- 一次通过率 {'无样本' if rate is None else f'{rate}%'}（{share}，各修订中每个阶段只计首次判定）",
        "",
        "## 历史",
    ])
    for entry in state["history"]:
        lines.append(f"- {entry['at']} {entry.get('stage')} {entry['result']}")
        for path, code in entry.get("conclusions", {}).items():
            lines.append(f"    - {path} → {code}")
        if "route_sha256" in entry:
            lines.append(f"    - 分流 {entry['kind']} {entry['level'] or ''}，界面范围 {entry['ui_scope']}")
        if review := entry.get("design_review"):
            route = {"explore": "自主试选", "preserve": "原稿保真与补缺", "extend": "存量延续"}[review["kind"]]
            check = "独立评审" if review["isolation"] == "isolated" else "未独立评审，" + review["limitation"]
            choice = f"，选用「{review['selected']}」" if "selected" in review else ""
            lines.append(f"    - 体验设计采用{route}{choice}。{check}")
        if entry.get("reason"):
            lines.append(f"    - {entry['reason']}")
        if entry.get("affected_stages"):
            lines.append("    - 影响阶段：" + "、".join(entry["affected_stages"]))
        for reason in entry.get("reasons", []):
            lines.append(f"    - {reason}")
    skipped = []
    for receipt in receipts:
        for item in receipt["skipped"]:
            skipped.append(f"{receipt.get('stage')}: {item.get('skill')}（{item.get('reason')}）")
    lines.extend(["", "## 跳过的技能"])
    lines.extend(f"- {item}" for item in skipped or ["无"])
    lines.extend(["", "## 范围核对与恢复记录"])
    if state.get("intake"):
        lines.append("需求范围和授权摘要见本需求 flow/state.json 的 intake，核对当前范围请运行 next。")
    if decisions.is_file():
        lines.append(decisions.read_text(encoding="utf-8").strip())
    elif not state.get("intake"):
        lines.append("未登记")
    return "\n".join(lines)
