"""局部受阻时的独立检查。只写专项记录，不接受阶段回执，也不改变正式验收结论。"""
import hashlib
import json
from datetime import datetime

import defect_tracking
import engineering_quality
import entry_spec
import flow_policy
import flow_recovery
import page_fidelity
import qa_evidence
from engineering_metrics import specific


GUIDE = "docs/design/paused-work.md"
CLAIM_TIMEOUT = 1800
SKILLS = {
    "ux-walkthrough": "volvra-usability-walkthrough",
    "ui-fidelity": "volvra-ui-fidelity-testing",
    "qa-regression": "volvra-regression-testing",
    "qa-retest": "volvra-defect-retest",
}


def eligible(state, recovery):
    if (state.get("mode") != "auto" or state["status"] != "paused" or recovery["needs_answer"]
            or "quality" not in state
            or state["quality"].get("pending_findings")):
        return False
    return ((recovery["source"] == "loop" and state["stage"] in ("tech-design", "implementation", "fix"))
            or (recovery["source"] == "dependency" and state["stage"] == "fix"))


def case_plan(req, state):
    # 技术修订已撤销正式计划，只能按历史交付摘要核对旧用例，不能恢复其批准状态。
    plan = state.get("evidence", {}).get("plan")
    if plan:
        return qa_evidence.check_plan(req, state)
    records = state.get("documents", {}).get("records", [])
    checksum = next((row["files"][qa_evidence.PLAN] for row in reversed(records)
                     if row["stage"] == "test-planning" and row["result"] == "pass"
                     and qa_evidence.PLAN in row["files"]), None)
    if not checksum:
        return []
    path = qa_evidence.local(req, qa_evidence.PLAN)
    if not path.is_file() or qa_evidence.digest(path) != checksum:
        raise ValueError("原用例文件与已交付版本不符，暂不派发用例回归")
    return qa_evidence.read_cases(path, pages=state["flags"].get("page_ids"))


def _key(item):
    raw = json.dumps(item, sort_keys=True, ensure_ascii=False).encode()
    return hashlib.sha256(raw).hexdigest()[:24]


def _scopes(req, state, recovery):
    ledger = state["quality"]
    bugs = ledger["defects"]
    held = flow_recovery.held_defects(state)
    batches = ledger.get("candidate_repairs", [])
    if batches and batches[-1]["revision"] == state["revision"]:
        held.update(item["id"] for item in batches[-1].get("blocked_fixes", []))
    for hold in ledger.get("candidate_holds", []):
        if hold["revision"] == state["revision"]:
            held.update(hold["ids"])
    excluded = {case for key in held for case in bugs.get(key, {}).get("cases", [])}
    physical, phones, deferred = set(), set(), set()
    for row in flow_policy.effective(state):
        if row["rule"] == "defer":
            held.update(row["defects"])
            excluded.update(row["cases"])
            deferred.update(row["cases"])
        else:
            physical.update(row["cases"])
            phones.update(row["defects"])
    recovery.update(held_defects=sorted(held), excluded_cases=sorted(excluded))
    try:
        plan = case_plan(req, state)
    except (OSError, ValueError) as exc:
        recovery.setdefault("gaps", []).append(str(exc))
        plan = []
    reuse = state.get("routing", {}).get("ui_scope") == "reuse"
    if state["flags"].get("has_ui") and ("ux-design" in state["completed"] or reuse):
        yield "ux-walkthrough", ["first-use"], [], []
        kind = "requirements" if reuse else "ux"
        design = state.get("baselines", {}).get(kind, {}).get("hashes", {})
        if design:
            pages = state["flags"].get("page_ids")
            inputs = sorted(design)
            if pages and not reuse:
                inputs += sorted(state["baselines"]["requirements"]["hashes"])
                inputs += sorted(state["baselines"]["sources"]["hashes"])
            restricted = {c["page_id"] for c in plan if "page_id" in c and c["id"] in excluded}
            phones_only = {c["page_id"] for c in plan if "page_id" in c and c["id"] in physical}
            scope = [key for key in (pages or ["all-screens"]) if key not in restricted]
            if scope and not (pages and not plan and (excluded or physical)):
                yield "ui-fidelity", scope, inputs, sorted(phones_only.intersection(scope))
    cases = {case["id"] for case in plan}
    if cases - excluded:
        inputs = [entry_spec.path(state), qa_evidence.PLAN]
        yield "qa-regression", sorted(cases - excluded), inputs, sorted(physical & cases - excluded)
    active = defect_tracking.pending(bugs, "open", "reopened", "pending-retest")
    # 混合用例不能整条运行。允许单独复现另一张缺陷的独立反例，用户延期的用例仍整条排除。
    retest = [key for key in active if key not in held and not deferred.intersection(bugs[key]["cases"])]
    if retest:
        inputs = [entry_spec.path(state), defect_tracking.REPORT] + ([qa_evidence.PLAN] if cases else [])
        yield "qa-retest", retest, inputs, [key for key in retest
                                           if key in phones or physical.intersection(bugs[key]["cases"])]


def in_flight(state):
    last = {r["task_id"]: r for r in state.get("support", [])}
    return [item for item in last.values() if item["verdict"] == "running"]


def _overdue(item, now):
    try:
        return (now - datetime.fromisoformat(item["at"])).total_seconds() >= CLAIM_TIMEOUT
    except (TypeError, ValueError, KeyError):
        return True  # 无法确定领取时间，要求先核实进程。


def cancel(state, item, reason, now, *, confirmation=None):
    if not specific(reason):
        raise ValueError("撤销任务须说明原因")
    record = {**item, "verdict": "cancelled", "reason": reason, "at": now}
    if confirmation is not None:
        if any(k in confirmation and confirmation[k] != item[k] for k in ("executor", "step", "revision", "commit")):
            raise ValueError("撤销信息与原专项领取记录不符")
        if _overdue(item, datetime.fromisoformat(now)):
            if confirmation.get("stopped") is not True or confirmation.get("executor") != item["executor"]:
                raise ValueError("请核对超时任务的原 executor，确认停止后填写 stopped=true 和撤销依据")
            record["stopped"] = True
    state["support"].append(record)


def dispatch(req, state, recovery, head):
    ledger = state["quality"]
    baseline = ledger.get("verified", {}).get("build") or state.get("build_commit")
    if not baseline:
        baseline = next((h["previous_build"] for h in reversed(state["history"]) if h.get("previous_build")), None)
    if not baseline:
        return
    for batch in ledger.get("candidate_repairs", []):
        if batch["commit"] == head and batch.get("review", {}).get("verdict") != "pass":
            recovery.setdefault("gaps", []).append("候选提交尚未通过独立评审，不能作为专项检查构建")
            return
    recovery.update(scope=state["stage"], release_blocked=True, running=[])
    now = datetime.now().astimezone()
    last = {r["task_id"]: r for r in state.get("support", [])}
    for step, scope, inputs, physical in _scopes(req, state, recovery):
        task = {"step": step, "revision": state["revision"], "commit": head, "baseline": baseline,
                "scope": scope, "inputs": inputs, "physical_only": physical}
        if step == "ui-fidelity" and state["flags"].get("page_ids"):
            task["fidelity"] = {"guide": page_fidelity.GUIDE, "intent": page_fidelity.INTENT,
                                "contract": page_fidelity.CONTRACT, "findings_field": "findings"}
        if step in ("qa-regression", "qa-retest"):
            task.update(excluded_cases=recovery["excluded_cases"], held_defects=recovery["held_defects"])
        # 约束改变、重新修订或换提交立即使旧任务失效。盲测任务不传设计稿、用例或缺陷细节。
        key = _key([state["requirement_id"], task, len(state.get("test_policies", [])),
                    recovery["held_defects"], recovery["excluded_cases"]])
        for retry in state.get("support_retries", []):
            if retry["task_id"] == key:
                key = _key([key, retry["at"]])
        prior = last.get(key)
        if prior and prior["verdict"] != "running":
            if prior.get("report"):
                path = qa_evidence.local(req, prior["report"])
                if not path.is_file() or qa_evidence.digest(path) != prior["sha256"]:
                    recovery.setdefault("gaps", []).append(f"{step} 专项报告缺失或已更改，请恢复原件")
            if prior["verdict"] in ("blocked", "cancelled") or prior.get("gaps"):
                recovery.setdefault("blocked_tasks", []).append({"step": step, "task_id": key,
                                                                  "report": prior.get("report")})
            continue
        task.update(task_id=key, owner="volvra-ux-owner" if step == "ux-walkthrough" else "volvra-qa-owner",
                    skill=SKILLS[step], guide=GUIDE, execution="subagent", isolation=True,
                    report=f"flow/support/{key}/report.md", branch=engineering_quality.target_branch(state["requirement_id"]))
        if prior:
            recovery["running"].append({**task, "executor": prior["executor"]})
            if _overdue(prior, now):
                recovery.setdefault("overdue", []).append({
                    "task_id": key, "step": step, "executor": prior["executor"], "claimed_at": prior.get("at"),
                    "timeout_seconds": CLAIM_TIMEOUT,
                    "action": "核对领取时间、进程和原件。确认已停止后凭原 executor、stopped=true 和原因撤销，"
                              "有新依据再按 blocked_tasks 重派。禁止自动重跑。"})
        else:
            recovery["runnable"].append(task)


def _used(state):
    eng = state["engineering"]
    used = set(eng.get("authors", []) + eng.get("designers", []) + eng.get("candidate_reviewers", []))
    used.update(r["executor"] for r in eng.get("reviews", []))
    used.update(r["executor"] for r in state.get("support", []))
    used.update(state.get("design_guards", {}).get("executors", {}).values())
    used.add(state["quality"].get("reconciliation", {}).get("executor"))
    return used


def submit(req, state, recovery, data, now):
    if not isinstance(data, dict) or not isinstance(data.get("step"), str) or data["step"] not in SKILLS:
        raise ValueError("请提交已派发的独立检查任务")
    verdict = data.get("verdict")
    if verdict == "retry":
        if (not specific(data.get("reason")) or not any(item["task_id"] == data.get("task_id")
                and item["step"] == data["step"] for item in recovery.get("blocked_tasks", []))):
            raise ValueError("只能凭新增依据重派当前版本受阻或有缺口的专项")
        state.setdefault("support_retries", []).append({
            "task_id": data["task_id"], "reason": data["reason"], "at": now})
        return
    starting = verdict == "running"
    choices = recovery.get("runnable" if starting else "running", [])
    task = next((t for t in choices if t.get("task_id") == data.get("task_id") and t["step"] == data["step"]), None)
    if (not task or type(data.get("revision")) is not int or task["revision"] != data["revision"]
            or data.get("commit") != task["commit"]):
        raise ValueError("专项未派发、重复登记或版本已变化，请重读 next")
    name = engineering_quality.executor(data)
    if data.get("isolation") != "isolated" or (name in _used(state) if starting else name != task["executor"]):
        raise ValueError("须由新的独立会话领取并由同一会话交回专项检查")
    record = {k: task[k] for k in ("task_id", "revision", "commit", "step")}
    record.update(at=now, executor=name, verdict=verdict)
    if not starting:
        if verdict not in ("checked", "findings", "blocked") or not specific(data.get("summary")):
            raise ValueError("请给出专项检查结论、发现或受阻原因")
        checked, gaps = data.get("checked"), data.get("gaps")
        if (not all(isinstance(ids, list) and all(isinstance(i, str) for i in ids) for ids in (checked, gaps))
                or sorted(checked + gaps) != sorted(task["scope"]) or (verdict == "blocked" and not gaps)
                or (verdict != "blocked" and not checked)):
            raise ValueError("checked 与 gaps 须无重复地覆盖专项范围，受阻时须列出缺口")
        if set(task["physical_only"]).intersection(checked) and data.get("device_kind") != "physical":
            raise ValueError("受限项只能在真机检查，否则列入 gaps")
        path = qa_evidence.local(req, task["report"])
        if not path.is_file() or not specific(path.read_text(encoding="utf-8-sig")):
            raise ValueError("缺少指定路径的专项报告")
        record.update(report=task["report"], sha256=qa_evidence.digest(path), summary=data["summary"],
                      checked=checked, gaps=gaps, device_kind=data.get("device_kind"))
        if task["step"] == "ui-fidelity" and state["flags"].get("page_ids") and verdict == "findings":
            page_fidelity.register(state, data, record)
    state.setdefault("support", []).append(record)


def handoff(state):
    """后续正式质量汇总者核查发现与缺口，独立审查和盲测均不接收专项结论。"""
    return [{key: row[key] for key in ("step", "commit", "report", "sha256", "verdict", "gaps")}
            for row in state.get("support", []) if row.get("report")]
