"""读取验证轮次、任务交接和缺陷状态，不改写台账或读取回执。"""

DEFECT_ID = r"(?:BUG|D)-[0-9]+"


def pending(defects, *statuses):
    return sorted(key for key, bug in defects.items() if bug["status"] in statuses)


def round_id(state):
    number = 1 + sum(e["stage"] == "verification" and e["result"] in ("pass", "fail") for e in state["history"])
    return f"r{state['revision']}-{state['build_commit']}-{number}"


def findings(state):
    return state.get("quality", {}).get("live", {}).get("findings", {})


def handoffs(state, cycle, task):
    return state["quality"].get("live", {}).get("handoffs", {}).get(cycle, {}).get(task, [])


def owner(state, row):
    transfers = handoffs(state, row["round"], row["task"])
    return transfers[-1]["executor"] if transfers else row["executor"]


def paused_cases(state):
    if state["stage"] != "verification" or not findings(state):
        return set()
    current = round_id(state)
    return {case for row in findings(state).values() if row["round"] == current
            and row["status"] in ("confirmed", "working", "candidate") for case in row["cases"]}


def retest_cases(state):
    defects = state.get("quality", {}).get("defects", {})
    unresolved = [bug for bug in defects.values() if bug["status"] in ("open", "reopened", "pending-retest")]
    unresolved.extend(item for key, item in findings(state).items()
                      if key not in defects and item["status"] != "dismissed")
    return {case for row in unresolved for case in row["cases"]}
