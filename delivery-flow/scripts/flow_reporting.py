"""按同一份状态和回执计算流程指标，渲染面向负责人的交付报告。"""
import json
from collections import Counter
from datetime import datetime

import defect_tracking
import engineering_metrics
import knowledge_flow
import qa_evidence
import quality_feedback
import red_line_review
import red_lines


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


def metrics(state, receipts):
    """汇总耗时、门禁与回环、暂停与人工决定、一次通过率等指标。"""
    history = state["history"]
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
                       pending_findings=len(ledger.get("pending_findings", {})),
                       exceptions=len(ledger.get("exceptions", {})),
                       blocked_fixes=sorted(ledger.get("blocked_fixes", {})),
                       red_line_gaps=ledger.get("red_line_gaps", {}),
                       candidate_batches=[{"commit": batch["commit"], "revision": batch["revision"],
                                           "ids": [item["id"] for item in batch["fixes"]],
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
        **first_attempts(history),
        "runs": dict(state["runs"]),
        "format_errors": sum(e["result"] == "format-error" for e in history),
        "gate_failures": sum(gates.values()),
        "gate_failures_by_stage": dict(gates),
        "loop_backs": sum(e.get("review_return", e["result"] == "fail") for e in history),
        "skipped_skills": skipped,
        "blocking_issues": blocking,
        **({"design_guards": red_lines.summary(state)} if red_lines.current(state) else {}),
        **({"engineering": engineering_metrics.summary(state["engineering"])} if "engineering" in state else {}),
        **({"quality": quality} if quality else {}),
        **({"feasibility": feasibility} if feasibility else {}),
        **({"knowledge": knowledge_flow.summary(state)} if "knowledge_usage" in state else {}),
    }


def report(state, receipts, documents, decisions):
    rid = state["requirement_id"]
    summary = metrics(state, receipts)
    lines = [
        f"需求：{rid}",
        f"模式：{summary['mode']}，修订轮次：{state.get('revision', 0)}",
        f"状态：{state['status']}，当前阶段：{state['stage']}",
        f"标志：{json.dumps(state['flags'], ensure_ascii=False)}",
        f"当前构建：{state['build_commit'] or '无'}",
        f"知识库版本：{state.get('knowledge_commit') or '无'}",
    ]
    lines.extend(f"- 警告：{warning}" for warning in state.get("warnings", []))
    if stats := summary.get("knowledge"):
        lines.append(f"知识投递 {stats['delivered']} 条次，预算未容纳 {stats['omitted']} 条次。"
                     f"反馈采纳 {stats['used']}，有误 {stats['error']}，漏检 {stats['missed']}，未用 {stats['unused']}")
    if state.get("engineering", {}).get("trend"):
        lines.extend(engineering_metrics.report(state["engineering"]))
    if state.get("evidence", {}).get("runs"):
        lines.append("测试证据：quality/evidence/index.html（历史记录见 manifest.json）")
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
    lines += [
        "",
        "## 指标",
        f"- 总耗时：{format_duration(summary['total_seconds'])}，其中人工等待 {format_duration(summary['human_wait_seconds'])}（不含当前暂停）",
    ]
    for stage, seconds in summary["stage_seconds"].items():
        lines.append(f"- 阶段耗时 {stage}：{format_duration(seconds)}")
    human = summary["human_decisions_recorded"]
    decision_summary = f"已记录人工决定 {human} 项" if human else "人工决定未登记"
    rate = summary["first_pass_rate"]
    share = f"{summary['first_pass_numerator']}/{summary['first_pass_denominator']}"
    gates = "、".join(f"{stage} {count} 次" for stage, count in summary["gate_failures_by_stage"].items())
    if gates:
        lines.append(f"- 门禁不通过的阶段包括 {gates}")
    lines.extend([
        f"- 格式补交 {summary['format_errors']} 次，门禁不通过 {summary['gate_failures']} 次，打回 {summary['loop_backs']} 次，暂停 {summary['pauses']} 次",
        f"- 人工恢复 {summary['human_resumes']} 次，自动恢复 {summary['auto_resumes']} 次"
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
