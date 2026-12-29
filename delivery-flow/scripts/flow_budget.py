"""整单派发预算。只拦截新工作，不丢弃在途结果，也不凭超时宣布进程已退出。"""
from datetime import datetime
import hashlib
import json

from flow_git import FlowError
from flow_policy import support_eligible


IDLE = 30 * 60
MINUTES = 90
REWORKS = 4


def begin(state, minutes=None):
    if minutes is not None and (type(minutes) is not int or minutes <= 0):
        raise FlowError("整单预算须为正整数分钟")
    state["dispatch_budget"] = {
        "seconds": 0, "reworks": 0, "limit_seconds": (minutes or MINUTES) * 60,
        "limit_reworks": REWORKS, "custom_minutes": minutes, "extended": False, "checks": [], "generation": 0,
    }


def _gap(budget, now):
    if not budget.get("active"):
        return 0
    delta = datetime.fromisoformat(now) - datetime.fromisoformat(budget["last_activity"])
    return max(0, int(delta.total_seconds()))


def _active(state):
    if state["status"] != "paused":
        return state["status"] in ("preparing", "running")
    # 主阶段暂停时，仍允许推进的自动独立工作也占用预算。
    return support_eligible(state, {"source": state["pause"].get("source"),
                                    "needs_answer": bool(state["pause"].get("needs_answer"))})


def record(state, now):
    """只在持有需求写锁、确实更新状态时计时。等待确认不占预算。"""
    budget = state["dispatch_budget"]
    budget["generation"] += 1
    budget["seconds"] += _gap(budget, now)
    budget.update(last_activity=now, active=_active(state))


def inspect(state, now):
    budget = state.get("dispatch_budget")
    if not budget:
        return None
    idle = _gap(budget, now)
    seconds = budget["seconds"] + idle
    reasons = []
    if _active(state):
        if seconds >= budget["limit_seconds"]:
            reasons.append("time")
        if budget["reworks"] >= budget["limit_reworks"]:
            reasons.append("rework")
        if idle >= IDLE:
            reasons.append("inactive")
    needs_user = bool(set(reasons) & {"time", "rework"}) and (
        budget["extended"] or budget["custom_minutes"] is not None)
    # 同一轮内重复读取 next 不刷新活动时间，也不能拿上次检查覆盖新进展。
    key = [state["requirement_id"], budget["generation"], budget["last_activity"], reasons]
    token = hashlib.sha256(json.dumps(key, sort_keys=True).encode()).hexdigest()[:20]
    return {"token": token, "reasons": reasons, "needs_user": needs_user,
            "active_seconds": seconds, "limit_seconds": budget["limit_seconds"],
            "reworks": budget["reworks"], "limit_reworks": budget["limit_reworks"],
            "last_activity": budget["last_activity"], "idle_seconds": idle,
            "checks": len(budget["checks"]), "guide": "docs/design/paused-work.md"}


def guard(state, now=None):
    if "dispatch_budget" not in state:
        return
    now = now or datetime.now().astimezone().isoformat(timespec="seconds")
    if (view := inspect(state, now)) and view["reasons"]:
        raise FlowError("暂停派发新任务，请先读 next 核对整单预算和最近活动，按 checkpoint 记录处理决定")


def confirm(state, data, now, *, heartbeat=False):
    view = inspect(state, now)
    if not view or not _active(state):
        raise FlowError("仅启用派发预算的在办任务可更新活动或检查点")
    if not isinstance(data, dict) or data.get("token") != view["token"]:
        raise FlowError("检查点已改变，请重读 next 并核对当前进展")
    reasons = view["reasons"]
    if heartbeat:
        if reasons:
            raise FlowError("已到检查点，不能用心跳代替核查")
        return
    if not reasons:
        raise FlowError("当前无需处理检查点")
    actor = data.get("actor")
    if actor not in ("auto", "human") or (view["needs_user"] and actor != "human"):
        raise FlowError("自主续办额度已用完或已有明确预算，须记录用户决定")
    if "inactive" in reasons and data.get("worker") not in ("active", "stopped"):
        raise FlowError("先核实原会话、进程和设备，记录 worker 为 active 或 stopped")
    for field in ("evidence", "next_step"):
        value = data.get(field)
        if not isinstance(value, str) or len(value.strip()) < 4 or len(value) > 500:
            raise FlowError(f"请在 {field} 记录具体依据和下一步，每项 4 至 500 字")
    budget = state["dispatch_budget"]
    extend = bool(set(reasons) & {"time", "rework"})
    if "minutes" in data and (not extend or actor != "human" or type(data["minutes"]) is not int
                              or data["minutes"] <= 0):
        raise FlowError("只有用户明确续办时才可指定正整数 minutes")
    if extend:
        # 不因普通暂停、修订或心跳清零。自主续办一次，且不缩短原有剩余额度。
        extra = data.get("minutes", MINUTES if actor == "human" else 30)
        budget["limit_seconds"] = max(budget["limit_seconds"], view["active_seconds"] + extra * 60)
        budget["limit_reworks"] = max(budget["limit_reworks"], budget["reworks"] + (
            REWORKS if actor == "human" else 2))
        budget["extended"] = True
    budget["checks"].append({
        "at": now, "stage": state["stage"], "revision": state["revision"], "reasons": reasons,
        "actor": actor, "worker": data.get("worker") if "inactive" in reasons else None,
        "evidence": data["evidence"].strip(), "next_step": data["next_step"].strip(),
        "active_seconds": view["active_seconds"], "reworks": view["reworks"],
        "limit_seconds": budget["limit_seconds"], "limit_reworks": budget["limit_reworks"],
    })
