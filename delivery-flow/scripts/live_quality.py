"""验证期间按构建登记发现，提前修复只交候选，不改变正式构建或关单。"""
import re
import flow_budget
from pathlib import Path

from engineering_metrics import specific
from flow_git import GitOps
from qa_evidence import digest, local
from quality_gates import meaningful


def register(sub):
    cmd = sub.add_parser("live-qa", help="更新验证任务、实时发现或隔离候选修复")
    cmd.add_argument("requirement")
    cmd.add_argument("--file", type=Path, required=True, help="本轮操作 JSON")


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


def busy(state):
    return any(item["status"] in ("reported", "working", "confirmed", "candidate")
               and (key not in state["quality"]["defects"] or item["status"] == "working")
               for key, item in findings(state).items())


def paused_cases(state):
    if state["stage"] != "verification" or not findings(state):
        return set()
    current = round_id(state)
    return {case for row in findings(state).values() if row["round"] == current
            and row["status"] in ("confirmed", "working", "candidate") for case in row["cases"]}


def retest_cases(state):
    defects = state.get("quality", {}).get("defects", {})
    pending = [bug for bug in defects.values() if bug["status"] in ("open", "reopened", "pending-retest")]
    pending.extend(item for key, item in findings(state).items()
                   if key not in defects and item["status"] != "dismissed")
    return {case for row in pending for case in row["cases"]}


def check_case(state, case, status, executes):
    if executes and case in paused_cases(state):
        raise ValueError(f"{case} 已因确认阻塞暂停，请归档已有原件或登记未验证原因，在新构建复验")


def _text(data, key):
    value = data.get(key)
    if not meaningful(value) or value.strip() == "无":
        raise ValueError(f"实时验证须填写 {key}")
    return value.strip()


def _evidence(req, key, row):
    path = local(req, row["evidence"])
    if not path.is_file():
        raise ValueError(f"{key} 缺少本轮缺陷快照")
    if "sha256" in row:
        if digest(path) != row["sha256"]:
            raise ValueError(f"{key} 发现快照被修改，请恢复原件")
        return
    text = path.read_text(encoding="utf-8-sig")
    ids = set(re.findall(r"(?<![A-Za-z0-9_-])(?:(?:D|BUG|TC)-[0-9]+|P[01])(?![A-Za-z0-9_-])", text))
    if (not {key, row["severity"], *row["cases"]} <= ids
            or row["build"] not in text or row["title"] not in text):
        raise ValueError(f"{key} 快照须写明本次构建、编号、标题、级别和关联用例")
    row["sha256"] = digest(path)


def _activity(live, data, cycle, executor, now):
    task = data["task"].strip()
    entries = live.setdefault("activity", {}).setdefault(cycle, {})
    previous = entries.setdefault(task, [])
    value = data.get("status")
    if value not in ("running", "waiting", "stopped", "done"):
        raise ValueError("任务状态须为 running、waiting、stopped 或 done")
    if previous and previous[-1]["status"] in ("running", "waiting") and previous[-1]["executor"] != executor:
        raise ValueError("任务已被其他执行者领取，请先停止原任务")
    event = {"executor": executor, "status": value, "at": now}
    if value in ("waiting", "stopped"):
        event["reason"] = _text(data, "reason")
        event["resource"] = data.get("resource", "other")
        if event["resource"] not in ("device", "fixture", "upstream", "other"):
            raise ValueError("等待资源须为 device、fixture、upstream 或 other")
    if previous and previous[-1]["status"] == value and previous[-1]["executor"] == executor:
        previous[-1].update(event, at=previous[-1]["at"], heartbeat=now)
    else:
        previous.append(event)


def _qa_workers(state, tasks, cycle, *, exclude=None):
    """核对已完成的回执、领取记录和实时发现，提前阻止跨专项复用会话。"""
    workers = {item["executor"] for name, item in tasks.items() if name != exclude and "executor" in item}
    workers.update(row["executor"] for row in findings(state).values()
                   if row["task"] != exclude and (exclude is None or row["round"] == cycle))
    activity = state["quality"].get("live", {}).get("activity", {}).get(cycle, {})
    workers.update(step["executor"] for name, steps in activity.items() if name != exclude for step in steps)
    return workers


def check_worker(state, tasks, cycle, task, executor, *, replacing=False):
    if executor in _qa_workers(state, tasks, cycle, exclude=task):
        raise ValueError(f"{task} 与其他专项共用执行上下文，请换独立会话")
    eng = state.get("engineering", {})
    authors = set(eng.get("authors", [])) | set(eng.get("candidate_reviewers", []))
    plan = state.get("evidence", {}).get("plan", {})
    if "red_line" in tasks.get(task, {}):
        import red_line_review
        authors.update(red_line_review.authors(state))
        authors.update([plan.get("planner"), plan.get("scope_reviewer")])
    if task == "acceptance":
        authors.add(plan.get("scope_reviewer"))
    authors.update(r["executor"] for r in eng.get("reviews", []))
    authors.update(r["executor"] for r in state.get("module_checks", []))
    transfers = handoffs(state, cycle, task)
    if not replacing and transfers and transfers[-1]["executor"] != executor:
        raise ValueError("专项已交接，请由接管会话提交")
    for row in findings(state).values():
        authors.add(row.get("worker"))
        authors.update(record["worker"] for record in row.get("withdrawals", []))
        if (not replacing and row["round"] == cycle and row["task"] == task and row["status"] != "dismissed"
                and owner(state, row) != executor):
            raise ValueError("请由原专项会话核对实时发现")
    if executor in authors:
        raise ValueError("实现和工程评审会话不能执行实时质量任务")


def _handoff(req, state, tasks, task, cycle, data, executor, now):
    """整项交接，原始发现和工程候选保持不变。"""
    live = state["quality"].get("live", {})
    steps = live.get("activity", {}).get(cycle, {}).get(task, [])
    previous = _text(data, "previous_executor")
    if (not steps or steps[-1]["status"] != "stopped" or steps[-1]["executor"] != previous
            or tasks[task]["status"] == "done"):
        raise ValueError("请先核实原会话已停止、登记 stopped，并检查是否已有有效回执")
    plan = state["evidence"]["plan"]
    used = _qa_workers(state, tasks, cycle)
    used.update([plan.get("planner"), plan.get("scope_reviewer")])
    used.update(state.get("engineering", {}).get("designers", []))
    used.update(state.get("design_guards", {}).get("executors", {}).values())
    used.update(r["executor"] for r in state.get("support", []))
    delivery = state["quality"].get("delivery", {})
    used.add(delivery.get("verification_executor"))
    used.update(t.get("executor") for t in delivery.get("tasks", {}).values())
    if data.get("isolation") != "isolated" or executor in used:
        raise ValueError("接管须由新的独立会话复核")
    check_worker(state, tasks, cycle, task, executor, replacing=True)
    rows = {k: row for k, row in findings(state).items()
            if row["round"] == cycle and row["task"] == task and row["status"] != "dismissed"}
    transfers = handoffs(state, cycle, task)
    if ((not rows and (not transfers or transfers[-1]["executor"] != previous))
            or any(owner(state, row) != previous for row in rows.values())
            or data.get("snapshots") != {k: row["sha256"] for k, row in rows.items()}):
        raise ValueError("交接须核对当前执行者及本专项全部在办发现的编号和快照摘要")
    if not specific(data.get("reason")) or not specific(data.get("review")):
        raise ValueError("请说明交接依据 reason 及独立复核结果 review")
    for key, row in rows.items():
        _evidence(req, key, row)
    record = {"previous_executor": previous, "executor": executor, "at": now, "isolation": "isolated",
              "reason": data["reason"].strip(), "review": data["review"].strip(), "snapshots": data["snapshots"]}
    live.setdefault("handoffs", {}).setdefault(cycle, {}).setdefault(task, []).append(record)
    _activity(live, {"task": task, "status": "running"}, cycle, executor, now)


def _qa_update(req, state, data, action, key, row, executor, cycle, now):
    from quality_tasks import board
    task = _text(data, "task")
    tasks = board(req, state)["tasks"]
    item = tasks.get(task)
    if (not item or item["status"] not in ("ready", "invalid", "done")
            or item.get("executor", executor) != executor):
        raise ValueError("请核对已派发的专项任务及执行者")
    if action == "handoff":
        _handoff(req, state, tasks, task, cycle, data, executor, now)
        return
    check_worker(state, tasks, cycle, task, executor)
    live = state["quality"].setdefault("live", {})
    if action == "activity":
        if data.get("status") in ("running", "waiting"):
            previous = live.get("activity", {}).get(cycle, {}).get(task, [])
            if (not previous or previous[-1]["status"] not in ("running", "waiting")
                    or previous[-1]["executor"] != executor):
                flow_budget.guard(state, now)
        _activity(live, data, cycle, executor, now)
        return
    activity = live.get("activity", {}).get(cycle, {}).get(task)
    if activity and activity[-1]["executor"] != executor:
        raise ValueError("请由领取本次任务的会话登记发现")
    if key in state["quality"]["defects"] or (row and (row["round"] != cycle or row["status"] != "reported")):
        raise ValueError("已确认或已有正式编号的发现不能覆盖，请按原单复验")
    if row and (row["task"] != task or owner(state, row) != executor):
        raise ValueError("请由原专项核对实时发现")
    if not row:
        if action not in ("report", "confirm"):
            raise ValueError("请先登记发现")
        cases = data.get("cases")
        known = {c["id"] for c in state["evidence"]["plan"]["cases"]}
        if (not isinstance(cases, list) or not all(isinstance(c, str) and c in known for c in cases)
                or len(cases) != len(set(cases)) or data.get("severity") not in ("P0", "P1")):
            raise ValueError("须提供有效的 P0/P1 级别及关联用例 cases，无对应编号时填 []")
        title = _text(data, "title")
        if len(title.splitlines()) != 1:
            raise ValueError("请用单行缺陷标题，便于回到正式台账核对")
        row = {"title": title, "severity": data["severity"], "cases": cases,
               "task": task, "executor": executor, "at": now, "round": cycle, "build": state["build_commit"],
               "status": "reported", "evidence": f"quality/live/{cycle}/{key}.md"}
        _evidence(req, key, row)
        live.setdefault("findings", {})[key] = row
    elif action == "report":
        raise ValueError("已有同号发现，请核实或排除")
    _evidence(req, key, row)
    if action == "confirm":
        row.update(status="confirmed", confirmed_at=now)
    elif action == "dismiss":
        row.update(status="dismissed", reason=_text(data, "reason"), dismissed_at=now)


def _repair(req, state, data, action, key, row, executor, git, now):
    if (not row or row["round"] != data.get("round") or row["build"] != state["build_commit"]
            or row["status"] not in ("confirmed", "working")):
        raise ValueError("只能领取或交回当前提测构建的已确认阻塞单")
    _evidence(req, key, row)
    if action == "claim":
        from quality_tasks import board
        if state["stage"] != "verification" or row["status"] != "confirmed":
            raise ValueError("只能在验证期间领取未派发的提前修复")
        eng = state.get("engineering", {})
        workers = {e["executor"] for e in eng.get("reviews", [])} | set(eng.get("candidate_reviewers", []))
        workers.update(r["executor"] for r in state.get("module_checks", []))
        workers.add(state.get("evidence", {}).get("plan", {}).get("scope_reviewer"))
        workers.update(_qa_workers(state, board(req, state)["tasks"], row["round"]))
        if executor in workers:
            raise ValueError("提前修复须与质量和工程评审会话隔离")
        # 每单一个工作树。只以当前构建为基线，不切换 QA 分支或修改被测文件。
        name = f"early/{state['requirement_id']}-{key}-{len(row.get('withdrawals', [])) + 1}"
        work = git.create_workspace(name, "HEAD", True)
        if work["commit"] != row["build"]:
            raise ValueError("领取期间提测分支已变化，请核对隔离工作树")
        row.update(status="working", worker=executor, workspace=work, started_at=now)
        if eng and executor not in eng["authors"]:
            eng["authors"].append(executor)
        return
    if row["status"] != "working" or (action == "candidate" and row["worker"] != executor):
        raise ValueError("须先领取，候选只能由领取人提交")
    if action == "withdraw":
        reason = _text(data, "reason")
        row.setdefault("withdrawals", []).append({"workspace": row.pop("workspace"), "worker": row.pop("worker"),
                                                "at": now, "reason": reason, "by": executor})
        row["status"] = "confirmed"
        return
    candidate = GitOps(Path(row["workspace"]["root"]))
    sha = candidate.clean_head(row["workspace"]["branch"])
    if (candidate.current_branch() != row["workspace"]["branch"] or sha == row["build"]
            or sha != data.get("commit") or not git.descends_from(row["build"], sha)):
        raise ValueError("候选须为隔离工作树上基于提测构建的新提交")
    row.update(status="candidate", candidate=sha, submitted_at=now, summary=_text(data, "summary"))


def submit(req, state, data, git, now):
    if (not isinstance(data, dict) or state.get("delivery_version") != 6 or state["status"] != "running"
            or state["stage"] not in ("verification", "fix")):
        raise ValueError("实时验证只接受 6.0 验证和修复期间的操作")
    if (git.current_branch() != f"artifact/{state['requirement_id']}"
            or state["stage"] == "verification" and git.head_commit() != state["build_commit"]):
        raise ValueError("实时验证要求保留 QA 原提测分支和构建")
    action = data.get("action")
    executor = _text(data, "executor")
    key = data.get("id")
    per_task = action in ("activity", "handoff")
    if not per_task and (not isinstance(key, str) or not re.fullmatch(r"(?:BUG|D)-[0-9]+", key)):
        raise ValueError("请填写有效缺陷编号 id")
    row = None if per_task else findings(state).get(key)
    if state["stage"] == "verification" and data.get("round") != round_id(state):
        raise ValueError("实时操作与当前验证轮次不一致")
    if action in ("claim", "candidate", "withdraw"):
        _repair(req, state, data, action, key, row, executor, git, now)
    elif state["stage"] == "verification" and action in ("report", "confirm", "dismiss", "activity", "handoff"):
        _qa_update(req, state, data, action, key, row, executor, data["round"], now)
    else:
        raise ValueError("检查实时操作 action 和验证轮次 round")


def dispatch(state, tasks):
    cycle = round_id(state)
    rows = {k: row for k, row in findings(state).items() if row["round"] == cycle}
    activity = state["quality"].get("live", {}).get("activity", {}).get(cycle, {})
    active = {key: entries[-1] for key, entries in activity.items() if entries
              and tasks[key]["status"] in ("ready", "invalid") and entries[-1]["status"] in ("running", "waiting")}
    pending = {}
    for key, row in rows.items():
        task = row["task"]
        steps = activity.get(task, [])
        if (row["status"] != "dismissed" and tasks[task]["status"] in ("ready", "invalid")
                and steps and steps[-1]["status"] == "stopped"):
            transfer = pending.setdefault(task, {"task": task, "round": cycle, "previous_executor": owner(state, row),
                                                 "action": "handoff", "isolation": "isolated", "snapshots": {}})
            transfer["snapshots"][key] = row["sha256"]
    # 接管人可能已经排除了所有发现，但专项仍未交回。保留同样的停止和换人审计。
    for task, steps in activity.items():
        if (steps and steps[-1]["status"] == "stopped" and handoffs(state, cycle, task)
                and tasks[task]["status"] in ("ready", "invalid")):
            pending.setdefault(task, {"task": task, "round": cycle, "previous_executor": steps[-1]["executor"],
                                      "action": "handoff", "isolation": "isolated", "snapshots": {}})
    repairs = [{"id": key, "owner": "volvra-dev-owner", "execution": "subagent", "round": cycle,
                "base": row["build"], "evidence": row["evidence"], "severity": row["severity"]}
               for key, row in rows.items() if row["status"] == "confirmed"]
    known = state["quality"]["defects"].keys() | rows.keys()
    missing = {key for t in tasks.values() for key in t.get("defects", [])} - known
    return {"round": cycle, "snapshots": f"quality/live/{cycle}/", "missing": sorted(missing), "in_flight": active,
            "findings": rows, "paused_cases": sorted(paused_cases(state)), "handoff_ready": pending,
            "repairs": sorted(repairs, key=lambda r: r["severity"])}


def reconcile(req, state, bugs):
    """只在本轮正式汇总时并入台账。未核实的发现不能静默消失。"""
    for key, row in findings(state).items():
        if row["round"] != round_id(state) or row["status"] == "dismissed":
            continue
        _evidence(req, key, row)
        bug = bugs.get(key)
        if (row["status"] == "reported" or not bug or bug["status"] != "open"
                or bug["report"]["title"] != row["title"] or (row["severity"] == "P0" and bug["severity"] != "P0")
                or not set(row["cases"]) <= set(bug["cases"])):
            raise ValueError(f"{key} 须核实实时发现，按原编号、标题、级别及范围登记阻塞单")
        bug["discovery"] = {"path": row["evidence"], "sha256": row["sha256"], "at": row["at"]}


def integrate(state, changes):
    for key, row in findings(state).items():
        if row["status"] == "working":
            raise ValueError(f"{key} 请先交回或撤销在办候选")
    for item in changes:
        row = findings(state).get(item["id"])
        if not row or row["status"] != "candidate":
            continue
        if item.get("from_commit") != row["candidate"]:
            row["replacement"] = _text(item, "replacement_reason")
        row["status"] = "integrated" if "replacement" not in row else "replaced"
