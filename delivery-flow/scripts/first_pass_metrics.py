"""按候选提交复算工程首评和返工。只读已接受的记录，不读取回执草稿。"""
from collections import Counter, defaultdict


def _qa_events(state):
    """仅统计正式验证登记的缺陷和复验。原版复现、建议和修订时自动重开均不计。"""
    defects = state.get("quality", {}).get("defects")
    if defects is None:
        return None
    counts = defaultdict(Counter)
    for bug in defects.values():
        history = bug.get("history")
        if not history or any(not {"stage", "status", "revision"} <= event.keys() for event in history):
            return None
        for event in history:
            if event["stage"] == "verification":
                counts[event["revision"]][event["status"]] += 1
    return counts


def summary(state):
    eng = state["engineering"]
    revisions = defaultdict(list)
    for row in eng["trend"]:
        if not {"revision", "round", "commit"} <= row.keys():
            # 缺失的候选可能就是某次修订的首版，不能拿后来的提交顶替。
            return {"first_revision": None, "first_review": None, "by_revision": {}}
        revisions[row["revision"]].append(row)
    # 轮次跨修订递增。按提交和轮次归属新发现，后续已解决的原问题仍计入发现轮。
    reviews = {(r.get("revision"), r.get("round"), r["commit"]): r["verdict"] for r in eng["reviews"]}
    found = [i for i in eng["issues"].values() if i["level"] == "blocker"]
    traceable = all("round" in i and "commit" in i for i in found)
    blockers = Counter((i["round"], i["commit"]) for i in found) if traceable else None
    stages = defaultdict(Counter)
    for event in state["history"]:
        if event["stage"] in ("build-check", "verification") and event["result"] in ("pass", "fail"):
            stages[event.get("commit")][event["stage"], event["result"]] += 1
    qa = _qa_events(state)
    by_revision = {}
    for revision, candidates in revisions.items():
        decisions = {}
        issues = {}
        checks = Counter()
        for candidate in candidates:
            number, commit = candidate["round"], candidate["commit"]
            verdict = reviews.get((revision, number, commit))
            if verdict in ("pass", "fail"):
                decisions[commit] = verdict
                if blockers is not None:
                    issues[commit] = blockers[number, commit]
            checks.update(stages[commit])
        built = checks["build-check", "pass"] + checks["build-check", "fail"]
        verified = checks["verification", "pass"] + checks["verification", "fail"]
        counts = qa[revision] if verified and qa is not None else None
        first_commit = candidates[0]["commit"]
        first_blockers = issues.pop(first_commit, None)
        by_revision[str(revision)] = {
            "first_commit": first_commit, "first_review": decisions.get(first_commit),
            "reviews": len(decisions), "first_blockers": first_blockers,
            "later_blockers": sum(issues.values()) if issues else None,
            "review_returns": sum(v == "fail" for v in decisions.values()) if decisions else None,
            "build_returns": checks["build-check", "fail"] if built else None,
            "qa_new": counts["open"] + counts["deferred"] if counts is not None else None,
            "qa_reopens": counts["reopened"] if counts is not None else None,
            "qa_retests": counts["reopened"] + counts["closed"] if counts is not None else None,
        }
    first = next(iter(revisions), None)
    return {"first_revision": first, "first_review": by_revision.get(str(first), {}).get("first_review"),
            "by_revision": by_revision}


def aggregate(reports):
    """输入同一项目的 metrics 结果，每个需求只取首次送审的候选提交。"""
    seen = set()
    outcomes = Counter()
    for report in reports:
        rid = report["requirement_id"]
        if rid in seen:
            raise ValueError(f"重复需求 {rid}，请仅保留一份指标")
        seen.add(rid)
        outcomes[report.get("engineering", {}).get("first_pass", {}).get("first_review")] += 1
    passed = outcomes["pass"]
    total = passed + outcomes["fail"]
    return {"numerator": passed, "denominator": total, "unknown": len(seen) - total,
            "rate_percent": round(passed / total * 100, 1) if total else None}


def report(stats):
    lines = []
    for revision, row in stats["by_revision"].items():
        label = "需求首版" if revision == str(stats["first_revision"]) else "修订首版"
        result = {"pass": "通过", "fail": "退回"}.get(row["first_review"], "未知")
        parts = [f"R{revision} {label} {row['first_commit'][:7]} 首评{result}"]
        if row["first_blockers"] is not None:
            parts.append(f"首评新增阻塞 {row['first_blockers']} 项")
        if row["later_blockers"] is not None:
            parts.append(f"后续评审新增 {row['later_blockers']} 项")
        if row["review_returns"] is not None:
            parts.append(f"工程评审退回 {row['review_returns']} 次")
        if row["build_returns"] is not None:
            parts.append(f"提测退回 {row['build_returns']} 次")
        if row["qa_new"] is None:
            parts.append("QA 结果未知")
        else:
            parts.append(f"QA 新增缺陷 {row['qa_new']} 单，复验 {row['qa_retests']} 次，其中重开 {row['qa_reopens']} 次")
        lines.append("- " + "，".join(parts) + "。")
    return lines
