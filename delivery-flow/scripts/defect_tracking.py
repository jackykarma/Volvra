"""逐单追踪发现、修复、复验。待核实的发现与正式缺陷分开保存。"""
import re
from collections import Counter

import change_scope
import flow_policy
import live_quality
from qa_evidence import digest, local
from quality_gates import fields, meaningful, specific

REPORT = "quality/defects.md"
RETEST = "quality/retest.md"
ID = r"(?:BUG|D)-[0-9]+"
DISCOVERY = ("构建", "级别", "定级理由", "关联用例", "版本与环境", "前置条件与数据构造", "复现步骤",
             "实际结果", "期望结果", "证据", "复现率与触发条件", "影响面", "来源")
CHECKS = ("原始反例", "变体", "相邻行为回归", "各来源确认")
RECHECK = ("对照构建", "修复构建", "复验用例", "修复前对照", *CHECKS, "回归保护用例", "证据", "结论")
FIX_FIELDS = ("root_cause", "change", "regression", "before", "after")
EXCEPTION_KINDS = ("test-case", "environment", "evidence", "requirement")
LABELS = {"open": "待修复", "pending-retest": "待复验", "reopened": "重新打开",
          "closed": "已关闭", "deferred": "已延期", "suggestion": "建议"}


def pending(defects, *statuses):
    return sorted(key for key, bug in defects.items() if bug["status"] in statuses)


def metrics(state):
    ledger = state["quality"]
    result = {"defects": dict(Counter(b["status"] for b in ledger["defects"].values()))}
    if "plan" in state["evidence"]:
        result["plan"] = state["evidence"]["plan"]["coverage"]
    verified = ledger.get("verified")
    if verified and verified["build"] == state["build_commit"] and verified["revision"] == state["revision"]:
        result["verified"] = verified
    return result


def dispatch(action, state):
    stage = action["stage"]
    if stage not in ("test-planning", "test-case-review", "implementation", "verification", "fix",
                     "quality-review", "release-gate"):
        return
    ledger = state["quality"]
    bugs = ledger["defects"]
    task = {"guide": "docs/design/quality-gates.md", "version": ledger["version"]}
    action["quality"] = task
    if stage in ("test-planning", "test-case-review", "verification"):
        task["exceptions"] = ledger.get("exceptions", {})
        task["pending_findings"] = ledger.get("pending_findings", {})
        task["red_line_gaps"] = ledger.get("red_line_gaps", {})
    if stage in ("test-planning", "test-case-review"):
        if ledger.get("recheck"):
            field = "case_checks" if stage == "test-case-review" else "case_corrections"
            task[field] = sorted(task["exceptions"])
            if stage == "test-case-review" and state.get("impact_map"):
                task["case_retest"] = "能排除共同原因时填写 affected 全部受影响编号和 basis 依据，否则整批重验"
        return
    if stage in ("implementation", "fix"):
        task["fix_ids"] = pending(bugs, "open", "reopened")
        task["blocked_fixes"] = ledger.get("blocked_fixes", {})
        task["candidate_repairs"] = ledger.get("candidate_repairs", [])
        if "live" in ledger:
            task["early_repairs"] = {key: row for key, row in live_quality.findings(state).items()
                                     if key in task["fix_ids"] and row["status"] in ("working", "candidate")}
    if stage == "verification":
        task["case_exception_kinds"] = EXCEPTION_KINDS
        task["open_ids"] = pending(bugs, "open", "reopened")
        if ledger.get("product_issues"):
            task["product_issues"] = ledger["product_issues"]
        task["retest_ids"] = pending(bugs, "pending-retest")
        if task["retest_ids"]:
            action["artifacts"].append(RETEST)
    for path in ledger.get("reports", {}):
        if path not in action["artifacts"] and path not in action["inputs"]:
            action["inputs"].append(path)
    task["defects"] = {}
    for key, bug in bugs.items():
        if bug["status"] == "closed" and stage not in ("quality-review", "release-gate"):
            continue
        last = dict(bug["history"][-1])
        if stage in ("implementation", "fix"):
            last.pop("runs", None)
        summary = {"status": bug["status"], "severity": bug["severity"], "last": last,
                   "found_build": bug["history"][0]["build"], "cases": bug["cases"]}
        if "waiver" in bug:
            summary["waiver"] = bug["waiver"]
        if "red_lines" in bug:
            summary["red_lines"] = bug["red_lines"]
        task["defects"][key] = summary


def check_handoff(req, state):
    """退回的阶段不在 completed 中，仍要保护它交给工程和质量的原始单据。"""
    for path, sha in state["quality"].get("reports", {}).items():
        if state["stage"] == "verification" and (
                path == REPORT or pending(state["quality"]["defects"], "pending-retest")):
            # 允许追加新单和重写本轮复验报告。旧单在提交时逐张比对。
            continue
        file = local(req, path)
        if not file.is_file() or digest(file) != sha:
            raise ValueError(f"{path} 缺失或已改变，请从文档历史恢复")


def sections(req, path, names):
    text = local(req, path).read_text(encoding="utf-8-sig")
    result = {}
    for part in re.split(r"^##[ \t]+", text, flags=re.M)[1:]:
        header, _, body = part.partition("\n")
        match = re.fullmatch(rf"({ID})[ \t]+(.+)", header.strip())
        if not match:
            if header.startswith(("BUG-", "D-")):
                raise ValueError(f"{path} 缺陷编号或标题无效：{header}")
            continue
        key, title = match.groups()
        if key in result:
            raise ValueError(f"{path} 重复缺陷 {key}")
        result[key] = {"title": title, **fields(body, names, key)}
        if path == RETEST and "用例变更依据" in body:
            result[key].update(fields(body, ("用例变更依据",), key))
    return result


def case_ids(value, cases, key):
    ids = [] if value == "无" else re.split(r"[,，、\s]+", value)
    if set(ids) - cases.keys() or len(ids) != len(set(ids)):
        raise ValueError(f"{key} 关联用例未登记或重复：{value}")
    return ids


def matches(value, commit):
    return len(value) >= 7 and commit.startswith(value)


def event(state, receipt, status, now, **detail):
    return {"stage": state["stage"], "attempt": receipt["attempt"], "revision": state["revision"],
            "build": receipt["commit"], "status": status, "at": now, **detail}


def record(bug, change):
    bug["status"] = change["status"]
    bug["history"].append(change)


def waiting_for_evidence(state, bug):
    last = bug["history"][-1]
    return (last["status"] == "pending-retest" and last["stage"] == "verification"
            and last["revision"] == state["revision"] and last["report"]["结论"] == "待补测")


def revise(state, reason, now):
    """修订废止待验构建，保留原始单据和最后一次确认失败的版本。"""
    for bug in state["quality"]["defects"].values():
        # 其他单的修复被工程退回，不影响同一修订已交付、仅缺复验证据的单。
        if bug["status"] == "pending-retest" and not waiting_for_evidence(state, bug):
            record(bug, {"status": "reopened", "stage": "revise", "revision": state["revision"],
                         "at": now, "build": bug["history"][-1]["build"], "reason": reason})


def after_failure(state):
    """有实现缺陷先修可修项。只剩用例争议时保留提测提交，重新评审用例再取证。"""
    ledger = state["quality"]
    active = pending(ledger["defects"], "open", "reopened")
    if active:
        if set(active) <= ledger.get("blocked_fixes", {}).keys():
            return "剩余缺陷均有未解除的依赖，请核对 blocked_fixes 的解除条件"
    elif ledger.get("exceptions"):
        state["stage"] = "test-planning"
        plan = state["evidence"]["plan"]
        ledger["recheck"] = {"build": state["build_commit"], "previous_plan": plan["sha256"],
                             "signatures": plan.get("signatures", {}),
                             "definitions": {c["id"]: change_scope.digest(c) for c in plan["cases"]},
                             "impact_sha256": change_scope.digest(state.get("impact_map")),
                             "anchor": state.get("qa_anchor", {})}
        ledger.pop("delivery", None)
        ledger.pop("verified", None)
        state["completed"] = [s for s in state["completed"] if s not in ("test-case-review", "verification", "ux-review")]
        state.get("review_cycle", {}).pop("cases", None)
    return None


def check_replan(state, receipt, *, review=False):
    ledger = state.get("quality", {})
    recheck = ledger.get("recheck")
    if not recheck or receipt["verdict"] != "pass":
        return
    field = "case_checks" if review else "case_corrections"
    notes = receipt.get(field)
    cases = ledger["exceptions"]
    if (not isinstance(notes, dict) or notes.keys() != cases.keys()
            or any(not meaningful(value) or value.strip() == "无" for value in notes.values())):
        raise ValueError(f"{field} 须逐项说明待核实用例的处理或复核依据 {sorted(cases)}")
    plan = state["evidence"]["plan"]
    if review:
        if receipt.get("isolation") != "isolated" or recheck["build"] != state["build_commit"]:
            raise ValueError("原构建重验须独立复核用例修正")
        if "case_retest" in receipt:
            scope = receipt["case_retest"]
            affected = scope.get("affected") if isinstance(scope, dict) else None
            if (not isinstance(affected, list) or not all(isinstance(k, str) for k in affected)
                    or not cases.keys() <= set(affected) <= {c["id"] for c in plan["cases"]}
                    or not meaningful(scope.get("basis")) or scope["basis"].strip() == "无"):
                raise ValueError("case_retest 须列全争议和受影响用例 affected，并以 basis 说明排除共因的依据")
            recheck["case_retest"] = scope
    else:
        for key, item in cases.items():
            if item["kind"] in ("test-case", "requirement") and (
                    recheck["previous_plan"] == plan["sha256"]
                    or recheck["signatures"].get(key) == plan["signatures"][key]):
                raise ValueError(f"{key} 须修正前置条件、操作或断言后再独立评审")
    recheck[field] = notes


def approve_replan(state):
    ledger = state.get("quality", {})
    recheck = ledger.pop("recheck", None)
    if not recheck:
        return False
    evidence = state["evidence"]
    reuse = change_scope.replan_candidates(state, recheck)
    if reuse:
        state["reuse"] = reuse
    recheck["eligible"] = sorted(reuse.get("proofs", {}))
    # 仅通过独立评审后切换计划，旧原件仍逐份校验并保留在交付页。
    evidence["replan_after"] = len(evidence["runs"])
    evidence["retained_runs"] = {rel: case for case, rel in reuse.get("proofs", {}).items()}
    ledger.setdefault("case_reviews", []).append({**recheck, "plan": evidence["plan"]["sha256"],
                                                   "revision": state["revision"]})
    return True


def current_reports(state):
    bugs = state.get("quality", {}).get("defects", {})
    if not bugs:
        return []
    paths = [REPORT]
    for bug in bugs.values():
        last = bug["history"][-1]
        if (last["stage"] == "verification" and last["attempt"] == state["runs"]["verification"]
                and "report" in last):
            paths.append(RETEST)
            break
    return paths


def validate_batch(expected, changes, blocked, *, planning=False):
    if not isinstance(changes, list) or not all(
            isinstance(c, dict) and isinstance(c.get("id"), str) for c in changes):
        raise ValueError("fixes 应为带缺陷编号 id 的列表")
    if not isinstance(blocked, list) or not all(
            isinstance(c, dict) and isinstance(c.get("id"), str) and all(
                meaningful(c.get(k)) and c[k].strip() != "无" for k in ("reason", "unblock")) for c in blocked):
        raise ValueError("blocked_fixes 须逐单提供 id、依赖原因 reason 和解除条件 unblock")
    if sorted(c["id"] for c in changes + blocked) != sorted(expected) or (blocked and not changes):
        raise ValueError(f"fixes 至少修复一单，与 blocked_fixes 须逐单对应本轮任务 {expected}，不能遗漏、重复或新增")
    for item in changes:
        key = item["id"]
        if planning:
            if not meaningful(item.get("regression")):
                raise ValueError(f"{key} 须在切片计划中填写 regression 测试标识")
            continue
        if not all(meaningful(item.get(name)) and item[name].strip() != "无" for name in FIX_FIELDS):
            raise ValueError(f"{key} 缺少根因、修复内容、回归用例或修复前后自测证据 {FIX_FIELDS}")


def last_failure(bug):
    """工程退回和规格修订可重开缺陷，但都不能证明候选版本仍有问题。"""
    for row in reversed(bug["history"]):
        if row["stage"] in ("bug-reproduce", "verification") and row["status"] in ("open", "reopened"):
            return row
    raise ValueError("缺陷没有经质量团队确认的失败对照")


def fixes(state, receipt, now):
    ledger = state["quality"]
    bugs = ledger["defects"]
    changes = receipt.get("fixes", [])
    blocked = receipt.get("blocked_fixes", [])
    validate_batch(pending(bugs, "open", "reopened"), changes, blocked)
    live_quality.integrate(state, changes)
    ledger["blocked_fixes"] = {item["id"]: item for item in blocked}
    for item in changes:
        key = item["id"]
        bug = bugs[key]
        failed = last_failure(bug)
        if failed["build"].startswith(receipt["commit"]) or receipt["commit"].startswith(failed["build"]):
            raise ValueError(f"{key} 不能使用确认失败的构建作为修复提交")
        change = event(state, receipt, "pending-retest", now, compare_build=failed["build"],
                       **{name: item[name] for name in FIX_FIELDS})
        record(bug, change)


def classify(issue, state):
    key = issue["id"]
    severity = issue["severity"]
    blocking = issue.get("blocks_release", severity != "建议")
    if issue.get("open") is not True or issue.get("source") != REPORT or type(blocking) is not bool:
        raise ValueError(f"{key} 需标为 open=true，source 指向 {REPORT}，blocks_release 为布尔值")
    if blocking and severity in ("P0", "P1"):
        return "open"
    if severity == "建议" and not blocking:
        return "suggestion"
    if severity != "P1" or blocking:
        raise ValueError(f"{key} P0 必须阻塞，建议不阻塞")
    waiver = issue.get("waiver")
    if (not isinstance(waiver, dict) or not all(meaningful(waiver.get(k))
            for k in ("impact", "reason", "accepted_by", "deadline"))
            or f"同意延期 {key}" not in state.get("decision", "").splitlines()):
        raise ValueError(f"{key} 延期需要负责人明确决定，填写 waiver 的影响、理由、接受人和期限")
    return "deferred"


def check_retest_cases(bug, key, result, cases, revision):
    ids = case_ids(result["复验用例"], cases, key)
    missing = set(bug["cases"]) - set(ids)
    if missing:
        previous = last_failure(bug)
        mapped = set(re.findall(r"TC-[0-9]+", result.get("用例变更依据", "")))
        if (revision == previous["revision"] or missing & cases.keys() or not ids
                or missing - mapped or not mapped.intersection(ids)):
            raise ValueError(f"{key} 未复验原始用例 {sorted(missing)}，跨修订改号须说明用例变更依据")
    return ids


def discover(req, state, receipt, cases, runs, now):
    bugs = state["quality"]["defects"]
    linked = set()
    issues = receipt["blocking_issues"]
    found = sections(req, REPORT, DISCOVERY)
    for key, bug in bugs.items():
        if found.get(key) != bug["report"]:
            raise ValueError(f"{REPORT} 原始缺陷 {key} 被删除或修改，请保留原单")
    for issue in issues:
        key = issue.get("id")
        if not isinstance(key, str) or key not in found or key in bugs:
            raise ValueError(f"{REPORT} 未找到新单或编号重复 {key}，复验请写 {RETEST}")
        info = found[key]
        status = classify(issue, state)
        if info["级别"] != issue["severity"] or not matches(info["构建"], receipt["commit"]):
            raise ValueError(f"{key} 严重度或发现构建与回执不一致")
        if any(info[name] == "无" for name in ("实际结果", "期望结果", "证据", "复现步骤", "定级理由")):
            raise ValueError(f"{key} 请补全复现信息、定级理由和证据")
        ids = case_ids(info["关联用例"], cases, key)
        bug = {"severity": issue["severity"], "cases": ids, "report": info, "history": []}
        if status == "open":
            linked.update(ids)
        if status == "deferred":
            bug["waiver"] = issue["waiver"]
            bug["decision"] = state["decision"]
        record(bug, event(state, receipt, status, now, runs=runs(ids)))
        bugs[key] = bug
    if set(found) != set(bugs):
        raise ValueError(f"{REPORT} 有未在 blocking_issues 登记的缺陷 {sorted(found.keys() - bugs.keys())}")
    return linked


def failure_evidence(value):
    return specific(value) and value.strip() not in ("未验证", "未执行", "待补测", "无证据", "无设备")


def independent_failure(state, receipt, key, result, statuses, delivery):
    """没有失败用例时，核对独立复验者写明的实际偏差及本轮专项回执。"""
    if receipt.get("isolation") != "isolated" or not any(
            (match := re.fullmatch(r"(?:失败|不稳定|未通过)[，,：: ]+(.+)", result.get(name, "")))
            and failure_evidence(match[1]) for name in CHECKS):
        return False
    if state.get("delivery_version") != 6 and "unverified" not in statuses:
        return True
    # board 已按轮次、原件摘要和执行隔离校验专项。验收汇总不能自证重开依据。
    return any(name != "acceptance" and task["status"] == "done" and task["result"] == "failed"
               and key in task["defects"] and task["binding"]["build"] == receipt["commit"]
               and task["executor"] != str(receipt.get("executor", "")).strip()
               for name, task in (delivery or {}).get("tasks", {}).items())


def retest(state, receipt, key, bug, result, cases, runs, now, delivery=None):
    fix = bug["history"][-1]
    # 等待期间若合入了其他单的修复，复验当前提测构建，保留本单原修复记录。
    build = state["build_commit"] if waiting_for_evidence(state, bug) else fix["build"]
    if (not matches(result["对照构建"], fix["compare_build"])
            or not matches(result["修复构建"], receipt["commit"]) or build != receipt["commit"]):
        raise ValueError(f"{key} 复验须绑定本轮修复前后构建")
    ids = check_retest_cases(bug, key, result, cases, state["revision"])
    statuses = {cases[c]["status"] for c in ids}
    failed = statuses & {"failed", "unstable"}
    details = {}
    if result["结论"] == "关单":
        if receipt.get("isolation") != "isolated":
            raise ValueError(f"{key} 关单需要独立复验")
        if result["回归保护用例"] != fix["regression"] or result["证据"] == "无":
            raise ValueError(f"{key} 请核对修复提交的回归保护用例和本轮复验证据")
        if not re.match(r"^可复现[，,：: ]+.+", result["修复前对照"]):
            raise ValueError(f"{key} 关单需要修复前可复现的对照证据")
        for name in CHECKS:
            if not re.match(r"^通过[，,：: ]+.+", result[name]):
                raise ValueError(f"{key} 关单需写明「{name}」通过的依据")
        for case in ids:
            if cases[case]["status"] != "passed":
                raise ValueError(f"{key} 复验用例 {case} 未通过，不能关单")
        status = "closed"
    elif result["结论"] in ("部分修复，重开", "未修复，重开"):
        if not failure_evidence(result.get("证据")) or not (
                failed or independent_failure(state, receipt, key, result, statuses, delivery)):
            raise ValueError(f"{key} 重开须有本构建关联用例或独立复验的失败证据，不能以未验证代替")
        status = "reopened"
    elif result["结论"] == "待补测":
        if state.get("delivery_version") != 6 or state["quality"].get("version") != 2:
            raise ValueError(f"{key} 此流程不支持待补测，无法验证时请提交 needs-human")
        if ("unverified" not in statuses or failed or result["回归保护用例"] != fix["regression"]
                or independent_failure(state, receipt, key, result, statuses, delivery)):
            raise ValueError(f"{key} 待补测须有未验证用例、无失败或不稳定证据，并保留原回归保护用例")
        status = "pending-retest"
        details = {name: fix[name] for name in ("compare_build", *FIX_FIELDS)}
    else:
        raise ValueError(f"{key} 请明确关单、重开或待补测，无法判断时提交 needs-human")
    paths = runs(ids)
    bug["cases"] = ids
    record(bug, event(state, receipt, status, now, report=result, runs=paths, **details))


def reconcile_cases(state, receipt, cases, missing, linked, runs, now):
    """用例争议不等于免责。原失败在案，重新取证通过或转正式阻塞单后才移出清单。"""
    ledger = state["quality"]
    rows = receipt.get("case_exceptions", [])
    if not isinstance(rows, list):
        raise ValueError("case_exceptions 必须为列表")
    new = {}
    for row in rows:
        if (not isinstance(row, dict) or not isinstance(row.get("case"), str)
                or row["case"] not in missing or row["case"] in new
                or row.get("kind") not in EXCEPTION_KINDS or receipt["verdict"] != "fail"
                or receipt.get("isolation") != "isolated"
                or any(not meaningful(row.get(k)) or row[k].strip() == "无" for k in ("owner", "reason", "next_step"))):
            raise ValueError("case_exceptions 仅限独立验证中未关联的失败用例，逐项写 case、kind、owner、reason、next_step")
        key = row["case"]
        new[key] = {**row, "revision": state["revision"], "build": receipt["commit"],
                    "runs": runs([key]), "at": now}
    if missing - new.keys():
        raise ValueError(f"失败或不稳定用例未关联阻塞缺陷 {sorted(missing - new.keys())}，"
                         "用例歧义、环境、取证或需求问题须提交 case_exceptions")
    current = ledger.get("exceptions", {})
    for key, previous in list(current.items()):
        if key in new:
            result = "unresolved"
        elif key in linked:
            result = "linked"
        elif (cases.get(key, {}).get("status") == "passed" and receipt.get("isolation") == "isolated"
              and runs([key]) and not set(runs([key])).issubset(previous["runs"])):
            result = "passed"
        else:
            continue
        ledger.setdefault("exception_history", []).append(
            {**previous, "result": result, "checked_at": now, "checked_build": receipt["commit"],
             "checked_runs": runs([key])})
        del current[key]
    current.update(new)
    ledger["exceptions"] = current


def verify(req, state, receipt, evidence, now, delivery=None):
    ledger = state["quality"]
    bugs = ledger["defects"]
    expected = pending(bugs, "pending-retest")
    issues = receipt["blocking_issues"]
    cases = {item["id"]: item for item in evidence["cases"]}
    failed = {key for key, item in cases.items() if item["status"] in ("failed", "unstable")}
    linked = {case for key in pending(bugs, "open", "reopened") for case in bugs[key]["cases"]}
    by_case = {}
    for run in evidence["runs"]:
        if run["build"] == receipt["commit"] and run["revision"] == state["revision"] and not run.get("superseded"):
            by_case.setdefault(run["case"], []).append(run["files"][-1]["path"])

    def runs(ids):
        missing = set(ids) - by_case.keys()
        if missing:
            raise ValueError(f"关联缺陷须补录当前构建证据，无法执行时登记未验证：{sorted(missing)}")
        return [path for case in ids for path in by_case[case]]

    if (issues or (receipt["verdict"] == "fail" and not receipt.get("case_exceptions") and not ledger.get("exceptions"))
            or bugs or REPORT in receipt["artifacts"] or local(req, REPORT).is_file()):
        if (issues or not bugs) and REPORT not in receipt["artifacts"]:
            raise ValueError(f"验证失败或发现缺陷时须提交 {REPORT} 并在 blocking_issues 登记")
        linked.update(discover(req, state, receipt, cases, runs, now))
    live_quality.reconcile(req, state, bugs)
    staged = ledger.get("pending_findings", {})
    if any(key not in bugs or bugs[key]["status"] != "open"
           or (item["severity"] == "P0" and bugs[key]["severity"] != "P0")
           or bugs[key]["report"]["title"] != item["title"] or set(item["cases"]) - set(bugs[key]["cases"])
           for key, item in staged.items()):
        raise ValueError("待核实发现须按原编号和标题补交，不可丢弃关联用例或降级")
    # 此时新单的构建、证据、级别和编号都已检查。后面的校验失败时只允许保存待核实摘要。
    ledger["pending_findings"] = {
        item["id"]: {"severity": item["severity"], "build": receipt["commit"], "revision": state["revision"],
                     "title": bugs[item["id"]]["report"]["title"], "cases": bugs[item["id"]]["cases"],
                     "attempt": receipt["attempt"]}
        for item in issues if bugs[item["id"]]["status"] == "open"}
    if expected:
        if RETEST not in receipt["artifacts"]:
            raise ValueError(f"本轮须提交 {RETEST}，逐单复验 {expected}")
        retests = sections(req, RETEST, RECHECK)
        if sorted(retests) != expected:
            raise ValueError(f"{RETEST} 复验编号应为 {expected}，不能遗漏或混用历史记录")
        for key in expected:
            bug = bugs[key]
            original = bug["cases"]
            retest(state, receipt, key, bug, retests[key], cases, runs, now, delivery)
            if bug["status"] == "closed":
                flow_policy.check_close(state, key, original, bug["cases"], evidence)
            if bug["status"] == "reopened":
                linked.update(bug["cases"])
    elif RETEST in receipt["artifacts"]:
        raise ValueError(f"本轮没有待复验单，不能提交 {RETEST}")
    reconcile_cases(state, receipt, cases, failed - linked, linked, runs, now)
    # 待补测仍阻止放行，单独存在时不派发工程修复。
    blocking = pending(bugs, "open", "reopened")
    if bool(blocking or ledger["exceptions"]) != (receipt["verdict"] == "fail"):
        raise ValueError(f"验证失败须有阻塞缺陷，未消解的缺陷不能通过：{blocking}")
    ledger["verified"] = {"build": receipt["commit"], "revision": state["revision"],
                          **Counter(case["status"] for case in cases.values())}
    for path in current_reports(state):
        ledger.setdefault("reports", {})[path] = digest(local(req, path))
