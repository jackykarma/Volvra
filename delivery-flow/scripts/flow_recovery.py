"""主流程暂停时只接收独立修复的候选提交。不会更新提测构建、关单或替代正式评审。"""
import re

import defect_tracking
import engineering_quality
from quality_gates import meaningful


GUIDE = "docs/design/quality-gates.md"


def pause_source(state):
    pause = state["pause"]
    if pause.get("source"):
        return pause["source"]
    if pause.get("manual"):
        return "manual"
    if pause.get("kind") or pause.get("needs_answer") or pause.get("decisions"):
        return "confirmation"
    # 旧版没有 source。只认脚本产生的暂停，不能把手动停止识别为可继续的任务。
    stage = state["stage"]
    last = state["history"][-1] if state.get("history") else {}
    loop = re.fullmatch(r"tech-design 回环超过 (\d+) 次", pause.get("reason", ""))
    if (loop and stage == pause.get("stage") == last.get("stage") == "tech-design"
            and pause.get("needs_answer") is False and last.get("result") == "fail"
            and state.get("loops", {}).get(stage, 0) > int(loop[1])):
        return "loop"
    return "unknown"


def held_defects(state):
    ledger = state["quality"]
    blocked = set(ledger.get("blocked_fixes", {}))
    blocked.update(ledger.get("reconciliation", {}).get("refuted_defects", []))
    for record in state.get("technical_decisions", {}).get("decisions", []):
        for item in record["updates"]:
            if item["result"] == "refuted":
                blocked.update(item.get("defects", []))
    return blocked


def recovery(state):
    pause = state["pause"]
    stage = state["stage"]
    needs = bool(pause.get("manual") or pause.get("kind") or pause.get("needs_answer") or pause.get("decisions"))
    source = pause_source(state)
    conditions = {
        "loop": "先核对未决项。只有取得新证据或可执行的新修法才恢复，不重跑原方案。",
        "gate": "按最后一次门禁错误补正后恢复，沿用同一阶段。",
        "format": "按回执模板核对格式和枚举，恢复后提交新一轮回执。",
        "dependency": "依赖解除或有新的独立修复范围后，记录依据再恢复。",
        "knowledge": "由负责人核实必需知识并记录处理决定。",
        "manual": "遵循暂停指令，确认恢复范围后继续。",
        "interrupted": "核实原进程已停、设备已释放，核对构建、回执和中断原件，只续跑未完成项。",
    }
    result = {"scope": "requirement", "owner": "human" if needs else "volvra-flow-owner",
              "needs_answer": needs, "source": source, "stage": stage, "runnable": [],
              "resume_when": conditions.get(source, "等负责人明确答复。" if needs else "核对原暂停原因后恢复。")}
    ledger = state.get("quality", {})
    if ledger.get("blocked_fixes"):
        result["blocked_fixes"] = ledger["blocked_fixes"]
    if source in ("gate", "format"):
        result["errors"] = state["history"][-1].get("reasons", [])
    if source == "loop" and stage in ("implementation", "fix"):
        result["owner"] = "volvra-dev-owner"
    # 人工停止、授权待答、必需知识和材料异常不能当作可继续写代码的信号。
    if (source != "loop" or needs or stage != "tech-design" or "engineering" not in state
            or state.get("mode") != "auto" or ledger.get("pending_findings")):
        return result
    active = defect_tracking.pending(ledger.get("defects", {}), "open", "reopened")
    batches = ledger.get("candidate_repairs", [])
    latest = batches[-1] if batches else {}
    if not active:
        return result
    # 技术决定已被反例推翻的关联缺陷须先重审。其余仍由工程核对代码依赖与授权。
    blocked = held_defects(state)
    if latest and latest["revision"] == state["revision"]:
        blocked.update(item["id"] for item in latest.get("blocked_fixes", []))
    if ledger.get("reconciliation", {}).get("result") == "unrecoverable":
        return result
    holds = ledger.get("candidate_holds", [])
    if holds and holds[-1]["revision"] == state["revision"]:
        blocked.update(holds[-1]["ids"])
    eligible = sorted(set(active) - blocked)
    result.update(scope="tech-design", owner="volvra-dev-owner", release_blocked=True)
    common = {"guide": GUIDE, "owner": "volvra-dev-owner", "execution": "subagent", "inputs": [defect_tracking.REPORT],
              "revision": state["revision"], "branch": engineering_quality.target_branch(state["requirement_id"])}
    if latest and "review" not in latest:
        result["runnable"].append({**common, "step": "review", "base": latest["base"], "commit": latest["commit"],
                                    "fix_ids": [item["id"] for item in latest["fixes"]],
                                    "must_hold": [item["id"] for item in latest["blocked_fixes"]],
                                    "skill": "volvra-engineering-code-review", "isolation": True})
    elif eligible and (not latest or latest["revision"] != state["revision"]
                       or (latest["review"]["verdict"] == "fail" and
                           sum(b["revision"] == state["revision"] for b in batches) < 3)):
        previous = ledger.get("verified", {}).get("build")
        if previous:
            result["runnable"].append({**common, "step": "candidate", "base": previous,
                                        "skill": "volvra-bug-fixing",
                                        "eligible": eligible, "must_hold": sorted(set(active) - set(eligible))})
            if latest and latest["revision"] == state["revision"]:
                result["runnable"][-1]["previous_review"] = latest["review"]
    return result


def withdrawal(state):
    batches = state.get("quality", {}).get("candidate_repairs", [])
    if state["status"] == "paused" and batches and "review" not in batches[-1]:
        return {"step": "withdraw", "revision": batches[-1]["revision"], "commit": batches[-1]["commit"]}
    return None


def withdraw(state, data, now):
    # 基线、知识或 HEAD 改变后仍允许撤回。只追加记录，不改代码、不接受候选结果。
    expected = withdrawal(state)
    if (not expected or type(data.get("revision")) is not int or expected["revision"] != state["revision"]
            or any(data.get(key) != value for key, value in expected.items())):
        raise ValueError("只能撤回本轮尚未评审的候选提交")
    if not meaningful(data.get("reason")) or data["reason"].strip() == "无":
        raise ValueError("请在 reason 写明撤回依据")
    state["quality"]["candidate_repairs"][-1]["review"] = {
        "verdict": "withdrawn", "commit": expected["commit"], "at": now, "evidence": data["reason"]}


def submit(state, data, git, now):
    if state["status"] != "paused" or not isinstance(data, dict):
        raise ValueError("候选修复仅用于技术返工上限暂停，须提交 JSON 对象")
    tasks = recovery(state)["runnable"]
    if (not tasks or data.get("step") != tasks[0]["step"] or type(data.get("revision")) is not int
            or data["revision"] != state["revision"]):
        raise ValueError("没有匹配当前修订的候选修复任务，请先检查 next.recovery.runnable")
    task = tasks[0]
    commit = data.get("commit")
    if (not isinstance(commit, str) or not re.fullmatch(r"[0-9a-f]{40}", commit)
            or commit != engineering_quality.checked_head(state, git)):
        raise ValueError("候选提交必须是当前需求分支干净工作区的完整 HEAD")
    name = engineering_quality.executor(data)
    if (any(item["executor"] == name for item in state.get("support", []))
            or state["quality"].get("reconciliation", {}).get("executor") == name):
        raise ValueError("专项检查者不能兼任工程修复或候选评审")
    eng = state["engineering"]
    ledger = state["quality"]
    batches = ledger.setdefault("candidate_repairs", [])
    if task["step"] == "candidate":
        base = task["base"]
        if data.get("verdict") == "blocked":
            reason = data.get("reason")
            if (data.get("base") != base or not meaningful(reason) or reason.strip() == "无"
                    or data.get("fixes") or not meaningful(data.get("unblock"))):
                raise ValueError("无法独立修复时须给出原基线、受阻原因和解除条件")
            ledger.setdefault("candidate_holds", []).append({
                "revision": state["revision"], "commit": commit, "executor": name, "at": now,
                "ids": task["eligible"], "reason": reason, "unblock": data["unblock"]})
            return
        if (data.get("base") != base or commit == base or not git.descends_from(base, commit)
                or any(batch["commit"] == commit for batch in batches)):
            raise ValueError("须提交基于原验收构建的新候选版本")
        if not meaningful(data.get("independence")) or data["independence"].strip() == "无":
            raise ValueError("须在 independence 说明授权和改动不依赖阻塞设计的依据")
        fixes, held = data.get("fixes"), data.get("blocked_fixes", [])
        defect_tracking.validate_batch(task["eligible"] + task["must_hold"], fixes, held)
        if any(item["id"] not in task["eligible"] for item in fixes):
            raise ValueError("不得修复依赖被推翻方案的缺陷")
        if name in engineering_quality.reviewers(eng):
            raise ValueError("评审者不能代改实现")
        batches.append({"revision": state["revision"], "base": base, "commit": commit, "executor": name,
                        "at": now, "fixes": fixes, "blocked_fixes": held, "independence": data["independence"]})
        if name not in eng["authors"]:
            eng["authors"].append(name)
    else:
        used = set(eng["authors"] + eng["designers"]) | engineering_quality.reviewers(eng)
        if name in used or data.get("isolation") != "isolated" or task["commit"] != commit:
            raise ValueError("须用新的独立上下文复核同一候选提交")
        if (data.get("verdict") not in ("pass", "fail") or not meaningful(data.get("evidence"))
                or data["evidence"].strip() == "无"):
            raise ValueError("候选评审须给出 pass 或 fail 和复核依据 evidence")
        eng.setdefault("candidate_reviewers", []).append(name)
        batches[-1]["review"] = {"executor": name, "at": now, "verdict": data["verdict"],
                                 "evidence": data["evidence"], "commit": commit}
