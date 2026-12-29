"""按需求保存未验证项。调度只认当前计划的取证原件，台账导出不参与准出判定。"""
import json
from contextlib import nullcontext
from pathlib import Path
from tempfile import NamedTemporaryFile

import android_device
import capture_pool
import evidence_files
import flow_policy
import quality_state
import retest_conditions


PATH = "quality/retest-ledger.json"
FOLLOWING = ("ux-review", "product-acceptance", "quality-review", "release-gate", "knowledge-capture")
MAX_AUTO_RETESTS = 2


def _key(state, case):
    evidence = state["evidence"]
    return f"r{state['revision']}/{state['build_commit']}/{evidence.get('replan_after', 0)}/{case}"


def required_device(state, case):
    item = state.get("retest_ledger", {}).get(_key(state, case))
    if item and item["outcome"] == "unverified" and item["plan"] == state["evidence"]["plan"]["sha256"]:
        return item.get("required_device")


def supplement_only(state, case):
    item = state.get("retest_ledger", {}).get(_key(state, case))
    return bool(item and item["plan"] == state["evidence"]["plan"]["sha256"]
                and item.get("supplement_round") == quality_state.round_id(state))


def record(state, run, rel, verdict):
    """和本次取证在同一把写锁内合并。重复缺测只更新一项，原始经过仍由 runs 保存。"""
    case = run["case"]
    key = _key(state, case)
    item = state.get("retest_ledger", {}).get(key)
    if item is None:
        if run["status"] != "unverified":
            return
        definition = run["definition"]
        item = {"case": case, "owner": "volvra-qa-owner", "revision": run["revision"], "build": run["build"],
                "plan": state["evidence"]["plan"]["sha256"], "clauses": definition["clauses"],
                "priority": definition.get("priority"), "first": rel, "created": run["time"]}
        state.setdefault("retest_ledger", {})[key] = item
    if run["status"] == "unverified":
        item.update(reason=run["summary"], environment=run["environment"],
                    package=run.get("wait_package") or item.get("package"),
                    required_device=run.get("required_device"),
                    wait_for=retest_conditions.condition(state, run["definition"], run))
    item.update(latest=rel, updated=run["time"], outcome=verdict)


def entries(state):
    plan = state.get("evidence", {}).get("plan") or {}
    for key, item in state.get("retest_ledger", {}).items():
        current = key == _key(state, item["case"]) and item["plan"] == plan.get("sha256")
        status = "pending" if item["outcome"] == "unverified" else item["outcome"]
        yield {"id": key, **item, "current": current, "status": status if current else "superseded"}


def _content(state):
    data = {"requirement_id": state["requirement_id"], "items": list(entries(state))}
    return (json.dumps(data, ensure_ascii=False, indent=2) + "\n").encode("utf-8")


def export(req, state, *, locked=False):
    """仅导出可重建的索引。缺少导出文件不影响原件和其他测试，下一次调度自动重建。"""
    try:
        dest = evidence_files.local(req, PATH)
        content = _content(state)
        if dest.is_file() and dest.stat().st_size == len(content) and dest.read_bytes() == content:
            return ""
        with nullcontext() if locked else capture_pool.lock(req / "flow/.writer.lock"):
            if not locked:
                stored = json.loads((req / "flow/state.json").read_text(encoding="utf-8-sig"))
                if any(stored.get(k) != state.get(k) for k in ("revision", "build_commit", "evidence", "history")):
                    return "取证或流程已更新，请重读 next"
            dest.parent.mkdir(parents=True, exist_ok=True)
            with NamedTemporaryFile(dir=dest.parent, delete=False) as stream:
                temp = Path(stream.name)
                stream.write(content)
            try:
                temp.replace(dest)
            finally:
                temp.unlink(missing_ok=True)
    except (ValueError, OSError):
        return "台账导出暂不可用，待下次调度重建。已登记的取证不必重做"
    return ""


def _hold(state, action, head):
    if (action["action"] != "run-stage" or action.get("knowledge_alert")
            or action.get("bind_test_scopes") or state["status"] != "running"):
        return "当前流程不允许新派发"
    if state["stage"] != "verification" and (
            state["stage"] not in FOLLOWING or "verification" not in state["completed"]):
        return "等待正式验证"
    if not state.get("build_commit") or head != state["build_commit"]:
        return "当前提交与提测构建不符"
    return ""


def _check(req, state, item):
    key = item["case"]
    if key in quality_state.paused_cases(state):
        return "当前用例已停测"
    if flow_policy.restriction(state, key) == "defer":
        return "用户已延期，待解除后再测"
    number = evidence_files.next_number(state["evidence"]["runs"], state["revision"], state["build_commit"], key)
    path = evidence_files.run_path(state["revision"], state["build_commit"], key, number)
    if evidence_files.local(req, f"{evidence_files.ROOT}/{path}").exists():
        return "正在取证或有待恢复的原件"
    return ""


def _cause(state, case, run):
    kind = (run.get("recovery") or {}).get("kind")
    return retest_conditions.condition(state, case, run), kind if kind in ("script", "fixture") else None


def _pending(state, item, case, runs, decision):
    """只数当前计划的不同原件。重读 next、恢复归档或重建台账都不累计次数。"""
    key = item["case"]
    reason = _cause(state, case, runs[-1][1])
    decision["unstarted"][key] = sum(
        evidence_files.unstarted(run) and _cause(state, case, run) == reason
        and (not run.get("wait_package") or run["wait_package"] == item["package"])
        for _, run in runs)
    # 新的无附件登记不能抹掉既有操作、部分证据或中断现场。
    prior = next(((rel, run) for rel, run in reversed(runs) if not evidence_files.unstarted(run)), None)
    decision["conditions"][key] = "manual" if prior else item["wait_for"]
    if prior:
        rel, run = prior
        if rel != item["latest"] and run["status"] == "unverified":
            decision.setdefault("prior_operations", {})[key] = rel
    return bool(prior)


def _assign(req, state, item, case, prior, decision, confirmed, supplement, config, cache):
    key = item["case"]
    following = state["stage"] in FOLLOWING
    if prior:
        decision["supplementable"].append(key)
        if following and key in supplement:
            decision["supplement"].append(key)
            return ""
        return ("核对已执行的操作和原件，禁止重放。"
                + (f"仅补交原件可用 --resume --supplement {key}" if following else "用 evidence 补交原件"))

    resumed = item.get("resumed") == item["latest"]
    active = resumed and not following and item.get("resumed_round") == quality_state.round_id(state)
    manual = item["wait_for"] == "manual"
    exhausted = decision["unstarted"][key] > MAX_AUTO_RETESTS
    if not active and (manual or exhausted or resumed):
        if following:
            decision["confirmable"].append(key)
        if key not in confirmed:
            reason = "同一条件多次未执行，停止自动补测" if exhausted else "须核实未执行原因"
            return reason + (f"，确认条件恢复后用 --resume --confirm-ready {key}" if following
                             else "，确认现场和授权后用 evidence 取证")
    condition = item.get("required_device") or item["wait_for"]
    issue = retest_conditions.check(req, state, case, condition, config, cache, package=item["package"],
                                    confirmed=active or key in confirmed)
    if not issue:
        decision["conditions"][key] = condition
        decision["ready"].append(key)
    return issue


def dispatch(req, state, action, snapshot, head, *, confirmed=(), supplement=()):
    """next 每次重新核实条件，不启动应用、重放命令、改变阶段或认可通过。"""
    decision = {"ledger": PATH, "ready": [], "waiting": {}, "conditions": {}, "can_resume": False,
                "unstarted": {}, "confirmable": [], "supplementable": [], "supplement": []}
    plan = state.get("evidence", {}).get("plan")
    if not plan or not state.get("build_commit"):
        return decision
    # 复用进度快照，兼容升级前已登记的在途用例。损坏记录和既有失败均不得重排。
    grouped = {}
    for key, rel, _ in evidence_files.current_runs(state):
        grouped.setdefault(key, []).append((rel, snapshot.get(rel)))
    pending = []
    cases = {c["id"]: c for c in plan["cases"]}
    for key, runs in grouped.items():
        if key not in cases:
            continue
        previous = state.get("retest_ledger", {}).get(_key(state, key))
        if not all(r for _, r in runs):
            if previous or any(r and r["status"] == "unverified" for _, r in runs):
                decision["waiting"][key] = "原始记录待核对"
            continue
        gaps = [(rel, r) for rel, r in runs if r["status"] == "unverified"]
        if not gaps:
            continue
        if any(r.get("definition") != cases[key] or not all(k in r for k in ("summary", "environment", "time"))
               for _, r in gaps) or "time" not in runs[-1][1]:
            decision["waiting"][key] = "用例定义已变化"
            continue
        verdict = evidence_files.verdict([r["status"] for _, r in runs])
        if not previous:
            for rel, gap in gaps:
                record(state, gap, rel, "unverified")
        rel, run = runs[-1]
        record(state, run, rel, verdict)
        item = state["retest_ledger"][_key(state, key)]
        if verdict == "unverified" and item["plan"] == plan["sha256"]:
            prior = _pending(state, item, cases[key], runs, decision)
            pending.append((item, cases[key], prior))
    if state.get("retest_ledger") and (warning := export(req, state)):
        decision["warning"] = warning
    if not pending:
        return decision
    hold = _hold(state, action, head)
    config, cache = {}, {}
    if not hold:
        try:
            evidence_files.check_plan(req, state)
            path = evidence_files.local(req, "flow/capture.json")
            config = capture_pool.load(path) if path.exists() else {}
            if not capture_pool.budget(req.parents[1], config)["workers"]:
                hold = "主机资源不足"
        except (ValueError, OSError):
            hold = "请先核对用例计划和取证配置"
    with android_device.probe_budget(5):
        for item, case, prior in pending:
            try:
                reason = (hold or _check(req, state, item)
                          or _assign(req, state, item, case, prior, decision, confirmed, supplement, config, cache))
            except (ValueError, OSError, TypeError):
                reason = "测试环境暂不可用"
            if reason:
                decision["waiting"][item["case"]] = reason
    requested = [*confirmed, *supplement]
    invalid = set(confirmed) - set(decision["confirmable"]).intersection(decision["ready"])
    invalid.update(set(supplement) - set(decision["supplement"]))
    if len(set(requested)) != len(requested):
        decision["confirmation_error"] = "同一补测编号只能指定一次"
        return decision
    if invalid:
        decision["confirmation_error"] = "，".join(
            f"{key} {decision['waiting'].get(key, '不在对应的待确认范围，请核对 retests')}" for key in sorted(invalid))
        return decision
    if (decision["ready"] or decision["supplement"]) and state["stage"] in FOLLOWING:
        attempt = state["runs"].get(state["stage"], 0) + 1
        if (req / "flow/receipts" / f"{state['stage']}-{attempt}.json").exists():
            decision["resume_after"] = "交回当前阶段已写好的回执后再核对补测条件"
            return decision
        decision["can_resume"] = True
        decision["command"] = ["retests", state["requirement_id"], "--resume"]
        for option, cases in (("--confirm-ready", confirmed), ("--supplement", supplement)):
            for key in cases:
                decision["command"].extend((option, key))
        # 其他用例恢复也会进入新一轮验证，不能因此放开有操作历史的缺口。
        for key in decision["supplementable"]:
            state["retest_ledger"][_key(state, key)]["supplement_round"] = quality_state.round_id(state)
    return decision


def reopen(state, ready):
    for case in ready:
        item = state["retest_ledger"][_key(state, case)]
        item["resumed"] = item["latest"]
        item["resumed_round"] = quality_state.round_id(state)
    state["completed"] = [stage for stage in state["completed"]
                          if stage != "verification" and stage not in FOLLOWING]
    state["stage"] = "verification"
