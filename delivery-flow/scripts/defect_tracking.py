"""逐单追踪验证、修复、复验。只有通过整份回执校验的变更才随流程状态保存。"""
import re
from collections import Counter

from qa_evidence import digest, local
from quality_gates import fields, meaningful

REPORT = "quality/defects.md"
RETEST = "quality/retest.md"
ID = r"(?:BUG|D)-[0-9]+"
DISCOVERY = ("构建", "级别", "定级理由", "关联用例", "版本与环境", "前置条件与数据构造", "复现步骤",
             "实际结果", "期望结果", "证据", "复现率与触发条件", "影响面", "来源")
CHECKS = ("原始反例", "变体", "相邻行为回归", "各来源确认")
RECHECK = ("对照构建", "修复构建", "复验用例", "修复前对照", *CHECKS, "回归保护用例", "证据", "结论")
FIX_FIELDS = ("root_cause", "change", "regression", "before", "after")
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
    if stage in ("test-planning", "test-case-review"):
        return
    if stage in ("implementation", "fix"):
        task["fix_ids"] = pending(bugs, "open", "reopened")
    if stage == "verification":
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


def revise(state, reason, now):
    """修订废止待验构建，保留原始单据和最后一次确认失败的版本。"""
    for bug in state["quality"]["defects"].values():
        if bug["status"] == "pending-retest":
            record(bug, {"status": "reopened", "stage": "revise", "revision": state["revision"],
                         "at": now, "build": bug["history"][-1]["build"], "reason": reason})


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


def fixes(state, receipt, now):
    bugs = state["quality"]["defects"]
    expected = pending(bugs, "open", "reopened")
    changes = receipt.get("fixes", [])
    if not isinstance(changes, list) or not all(
            isinstance(c, dict) and isinstance(c.get("id"), str) for c in changes):
        raise ValueError("fixes 应为带缺陷编号 id 的列表")
    if sorted(c["id"] for c in changes) != expected:
        raise ValueError(f"fixes 须逐单对应本轮修复任务 {expected}，不能遗漏、重复或新增")
    for item in changes:
        key = item["id"]
        if not all(meaningful(item.get(name)) and item[name].strip() != "无" for name in FIX_FIELDS):
            raise ValueError(f"{key} 缺少根因、修复内容、回归用例或修复前后自测证据 {FIX_FIELDS}")
        bug = bugs[key]
        failed = next(e for e in reversed(bug["history"]) if e["stage"] == "verification")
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
        previous = next(e for e in reversed(bug["history"]) if e["stage"] == "verification")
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


def retest(state, receipt, key, bug, result, cases, runs, now):
    fix = bug["history"][-1]
    if (not matches(result["对照构建"], fix["compare_build"])
            or not matches(result["修复构建"], receipt["commit"]) or fix["build"] != receipt["commit"]):
        raise ValueError(f"{key} 复验须绑定本轮修复前后构建")
    ids = check_retest_cases(bug, key, result, cases, state["revision"])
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
        status = "reopened"
    else:
        raise ValueError(f"{key} 请明确关单或重开，无法判断时提交 needs-human")
    bug["cases"] = ids
    record(bug, event(state, receipt, status, now, report=result, runs=runs(ids)))


def verify(req, state, receipt, evidence, now):
    ledger = state["quality"]
    bugs = ledger["defects"]
    expected = pending(bugs, "pending-retest")
    issues = receipt["blocking_issues"]
    cases = {item["id"]: item for item in evidence["cases"]}
    failed = {key for key, item in cases.items() if item["status"] in ("failed", "unstable")}
    linked = set()
    by_case = {}
    for run in evidence["runs"]:
        if run["build"] == receipt["commit"] and run["revision"] == state["revision"]:
            by_case.setdefault(run["case"], []).append(run["files"][-1]["path"])

    def runs(ids):
        return [path for case in ids for path in by_case[case]]

    if issues or receipt["verdict"] == "fail" or bugs or REPORT in receipt["artifacts"] or local(req, REPORT).is_file():
        if (issues or not bugs) and REPORT not in receipt["artifacts"]:
            raise ValueError(f"验证失败或发现缺陷时须提交 {REPORT} 并在 blocking_issues 登记")
        linked.update(discover(req, state, receipt, cases, runs, now))
    if expected:
        if RETEST not in receipt["artifacts"]:
            raise ValueError(f"本轮须提交 {RETEST}，逐单复验 {expected}")
        retests = sections(req, RETEST, RECHECK)
        if sorted(retests) != expected:
            raise ValueError(f"{RETEST} 复验编号应为 {expected}，不能遗漏或混用历史记录")
        for key in expected:
            bug = bugs[key]
            retest(state, receipt, key, bug, retests[key], cases, runs, now)
            if bug["status"] == "reopened":
                linked.update(bug["cases"])
    elif RETEST in receipt["artifacts"]:
        raise ValueError(f"本轮没有待复验单，不能提交 {RETEST}")
    if failed - linked:
        raise ValueError(f"失败或不稳定用例未关联阻塞缺陷 {sorted(failed - linked)}")
    blocking = pending(bugs, "open", "reopened", "pending-retest")
    if bool(blocking) != (receipt["verdict"] == "fail"):
        raise ValueError(f"验证失败须有阻塞缺陷，未消解的缺陷不能通过：{blocking}")
    ledger["verified"] = {"build": receipt["commit"], "revision": state["revision"],
                          **Counter(case["status"] for case in cases.values())}
    for path in current_reports(state):
        ledger.setdefault("reports", {})[path] = digest(local(req, path))
