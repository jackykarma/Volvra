"""按同一份状态和回执计算流程指标，渲染面向负责人的交付报告。"""
import json
from datetime import datetime

import defect_tracking
import engineering_metrics
import knowledge_flow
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


def metrics(state, receipts):
    """汇总耗时、门禁与回环、暂停与人工决定、一次通过率等指标。人工等待只计入已恢复的暂停。"""
    rid = state["requirement_id"]
    history = state["history"]
    stage_seconds = {}
    human_wait = 0.0
    for prev, cur in zip(history, history[1:]):
        seconds = (parse_time(cur["at"]) - parse_time(prev["at"])).total_seconds()
        if cur["result"] == "resumed":
            human_wait += seconds
        else:
            stage_seconds[cur["stage"]] = stage_seconds.get(cur["stage"], 0.0) + seconds
    total = 0.0
    if history:
        total = (parse_time(history[-1]["at"]) - parse_time(history[0]["at"])).total_seconds()
    results = [entry["result"] for entry in history]
    resumed = results.count("resumed")
    failed_stages = {entry["stage"] for entry in history if entry["result"] in ("gate-fail", "fail")}
    completed = state["completed"]
    first_pass = [stage for stage in completed if stage not in failed_stages]
    skipped = 0
    blocking = 0
    for receipt in receipts:
        skipped += len(receipt["skipped"])
        blocking += len(receipt["blocking_issues"])
    quality = defect_tracking.metrics(state) if "quality" in state else {}
    if state.get("quality", {}).get("feedback"):
        quality["feedback"] = quality_feedback.summary(state)
    if state["flags"].get("red_line_scope") and red_lines.current(state):
        quality["red_lines"] = red_line_review.metrics(state)
    if state.get("quality", {}).get("delivery") and "verification" in completed:
        delivery = state["quality"]["delivery"]
        quality["tasks"] = {k: t.get("result", "skipped") for k, t in delivery["tasks"].items()}
        quality["review_returns"] = sum(e["stage"] == "quality-review" and e["result"] == "fail" for e in history)
    return {
        "requirement_id": rid,
        "status": state["status"],
        "mode": state.get("mode", "legacy"),
        "total_seconds": round(total),
        "human_wait_seconds": round(human_wait),
        "stage_seconds": {stage: round(seconds) for stage, seconds in stage_seconds.items()},
        "runs": dict(state["runs"]),
        "format_errors": results.count("format-error"),
        "gate_failures": results.count("gate-fail"),
        "loop_backs": sum(e.get("review_return", e["result"] == "fail") for e in history),
        "pauses": resumed + (1 if state["status"] == "paused" else 0),
        "human_decisions": sum(len(entry.get("decisions", [])) for entry in history)
                           + sum(e["result"] == "resumed" and bool(e.get("kind")) for e in history),
        "first_pass_rate": round(len(first_pass) / len(completed) * 100, 1) if completed else None,
        "skipped_skills": skipped,
        "blocking_issues": blocking,
        **({"design_guards": red_lines.summary(state)} if red_lines.current(state) else {}),
        **({"engineering": engineering_metrics.summary(state["engineering"])} if "engineering" in state else {}),
        **({"quality": quality} if quality else {}),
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
    if verified := quality.get("verified"):
        lines.append(f"当前构建验证：通过 {verified.get('passed', 0)}，失败 {verified.get('failed', 0)}，"
                     f"不稳定 {verified.get('unstable', 0)}，未验证 {verified.get('unverified', 0)}")
    bugs = state.get("quality", {}).get("defects", {})
    if bugs:
        lines += ["", "## 缺陷追踪"]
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
    rate = summary["first_pass_rate"]
    lines.extend([
        f"- 格式补交 {summary['format_errors']} 次，门禁不通过 {summary['gate_failures']} 次，打回 {summary['loop_backs']} 次，暂停 {summary['pauses']} 次",
        f"- 人工决定 {summary['human_decisions']} 项，阻塞问题记录 {summary['blocking_issues']} 条，跳过技能 {summary['skipped_skills']} 项",
        f"- 一次通过率：{'无' if rate is None else f'{rate}%'}（按已完成阶段计算）",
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
    lines.extend(["", "## 人工决定"])
    lines.append(decisions.read_text(encoding="utf-8").strip() if decisions.is_file() else "无")
    return "\n".join(lines)
