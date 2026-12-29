"""按需求保存未验证项。调度只认当前计划的取证原件，台账导出不参与准出判定。"""
import json
from contextlib import nullcontext
from pathlib import Path
from tempfile import NamedTemporaryFile

import android_ui
import capture_pool
import change_scope
import live_quality
import qa_evidence
import retest_conditions


PATH = "quality/retest-ledger.json"
FOLLOWING = ("ux-review", "product-acceptance", "quality-review", "release-gate", "knowledge-capture")


def _key(state, case):
    evidence = state["evidence"]
    return f"r{state['revision']}/{state['build_commit']}/{evidence.get('replan_after', 0)}/{case}"


def required_device(state, case):
    item = state.get("retest_ledger", {}).get(_key(state, case))
    if item and item["outcome"] == "unverified" and item["plan"] == state["evidence"]["plan"]["sha256"]:
        return item.get("required_device")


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
        item.update(reason=run["summary"], environment=run["environment"], package=run.get("wait_package"),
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
        dest = qa_evidence.local(req, PATH)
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


def _check(req, state, item, case, config, cache):
    key = item["case"]
    if key in live_quality.paused_cases(state):
        return "当前用例已停测"
    if state["stage"] != "verification" and item.get("resumed") == item["latest"]:
        return "已安排过本轮补测，须核实未执行原因"
    number = qa_evidence.next_number(state["evidence"]["runs"], state["revision"], state["build_commit"], key)
    path = qa_evidence.run_path(state["revision"], state["build_commit"], key, number)
    if qa_evidence.local(req, f"{qa_evidence.ROOT}/{path}").exists():
        return "正在取证或有待恢复的原件"
    return retest_conditions.check(req, state, case, item["wait_for"], config, cache, package=item["package"])


def dispatch(req, state, action, snapshot, head):
    """next 每次重新核实条件，不启动应用、重放命令、改变阶段或认可通过。"""
    decision = {"ledger": PATH, "ready": [], "waiting": {}, "conditions": {}, "can_resume": False}
    plan = state.get("evidence", {}).get("plan")
    if not plan or not state.get("build_commit"):
        return decision
    # 复用进度快照，兼容升级前已登记的在途用例。损坏记录和既有失败均不得重排。
    grouped = {}
    for key, rel, _ in change_scope.current_runs(state):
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
        verdict = qa_evidence.verdict([r["status"] for _, r in runs])
        if not previous:
            record(state, gaps[0][1], gaps[0][0], "unverified")
        rel, run = runs[-1]
        record(state, run, rel, verdict)
        item = state["retest_ledger"][_key(state, key)]
        if verdict == "unverified" and item["plan"] == plan["sha256"]:
            decision["conditions"][key] = item["wait_for"]
            pending.append((item, cases[key]))
    if state.get("retest_ledger") and (warning := export(req, state)):
        decision["warning"] = warning
    if not pending:
        return decision
    hold = _hold(state, action, head)
    config, cache = {}, {}
    if not hold:
        try:
            qa_evidence.check_plan(req, state)
            path = qa_evidence.local(req, "flow/capture.json")
            config = capture_pool.load(path) if path.exists() else {}
            if not capture_pool.budget(req.parents[1], config)["workers"]:
                hold = "主机资源不足"
        except (ValueError, OSError):
            hold = "请先核对用例计划和取证配置"
    with android_ui.probe_budget(5):
        for item, case in pending:
            try:
                reason = hold or _check(req, state, item, case, config, cache)
            except (ValueError, OSError, TypeError):
                reason = "测试环境暂不可用"
            if reason:
                decision["waiting"][item["case"]] = reason
            else:
                decision["ready"].append(item["case"])
    if decision["ready"] and state["stage"] in FOLLOWING:
        attempt = state["runs"].get(state["stage"], 0) + 1
        if (req / "flow/receipts" / f"{state['stage']}-{attempt}.json").exists():
            decision["resume_after"] = "交回当前阶段已写好的回执后再核对补测条件"
            return decision
        decision["can_resume"] = True
        decision["command"] = ["retests", state["requirement_id"], "--resume"]
    return decision


def reopen(state, ready):
    for case in ready:
        item = state["retest_ledger"][_key(state, case)]
        item["resumed"] = item["latest"]
    state["completed"] = [stage for stage in state["completed"]
                          if stage != "verification" and stage not in FOLLOWING]
    state["stage"] = "verification"
