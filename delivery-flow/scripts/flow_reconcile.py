"""在技术方案修订后，由独立 QA 核对旧版未入账的验证失败。"""
import json
import re
from copy import deepcopy

import defect_tracking as defects
import qa_evidence as qa
import quality_tasks
import receipt_protocol
import red_line_review
import red_lines
from quality_gates import meaningful


BINDING = ("step", "revision", "attempt", "build", "receipt_sha256", "report_sha256")
MANIFEST = f"{qa.ROOT}/manifest.json"


def _origin(state):
    ledger = state.get("quality", {})
    if (not ledger or ledger.get("reconciliation", {}).get("result") == "restored"
            or any(ledger.get(k) for k in ("defects", "pending_findings", "verified", "exceptions", "reports",
                                           "red_line_gaps", "delivery"))):
        return None
    # 只认已消费的最后一次验证回执。不能扫描目录选最大编号，可能有尚未提交的文件。
    events = [e for e in state["history"] if e["stage"] == "verification" and e["result"] in
              ("pass", "fail", "gate-fail", "format-error", "needs-human", "revised")]
    if len(events) < 2 or events[-2]["result"] != "gate-fail":
        return None
    event = events[-1]
    attempt = state["runs"].get("verification", 0)
    if (event["result"] != "revised" or event.get("target") != "tech"
            or type(event.get("revision")) is not int or event["revision"] >= state["revision"]
            or not event.get("previous_build") or attempt != sum(e["result"] != "revised" for e in events)):
        return None
    return {"revision": event["revision"], "build": event["previous_build"], "attempt": attempt,
            "source": f"flow/receipts/verification-{attempt}.json"}


def _source(req, job):
    receipt = receipt_protocol.read_receipt(qa.local(req, job["source"]))
    expected = {"stage": "verification", "verdict": "fail", "owner": "volvra-qa-owner",
                "revision": job["revision"], "commit": job["build"], "attempt": job["attempt"],
                "isolation": "isolated"}
    if (not isinstance(receipt, dict) or any(receipt.get(k) != v for k, v in expected.items())
            or type(receipt["revision"]) is not int or type(receipt["attempt"]) is not int
            or not isinstance(receipt.get("blocking_issues"), list) or not receipt["blocking_issues"]
            or not isinstance(receipt.get("artifacts"), list) or defects.REPORT not in receipt["artifacts"]):
        raise ValueError("旧回执与被拒的验证轮次、构建或隔离要求不符")
    for item in receipt["blocking_issues"]:
        if (not isinstance(item, dict) or not isinstance(item.get("id"), str)
                or not re.fullmatch(defects.ID, item["id"]) or defects.classify(item, {}) != "open"):
            raise ValueError("历史核对只允许恢复原回执明确阻塞的缺陷")
    return receipt


def task(req, state):
    """派发只读回执、缺陷单与清单。原始记录和附件留到提交时复核。"""
    job = _origin(state)
    if not job:
        return None
    job.update(step="reconcile", owner="volvra-qa-owner", execution="subagent", isolation=True,
               skill="volvra-defect-reporting", guide="docs/design/paused-work.md",
               inputs=[job["source"], defects.REPORT, qa.PLAN, qa.ACCEPTANCE, MANIFEST],
               issues={}, issue_ids=[], exception_cases=[], case_exception_kinds=list(defects.EXCEPTION_KINDS),
               receipt_sha256=None, report_sha256=None)
    if state["quality"].get("reconciliation", {}).get("result") == "unrecoverable":
        job["retry_only"] = True
    try:
        job["receipt_sha256"] = qa.digest(qa.local(req, job["source"]))
        receipt = _source(req, job)
        job["issues"] = {row["id"]: row["severity"] for row in receipt["blocking_issues"]}
        job["issue_ids"] = sorted(job["issues"])
        job["report_sha256"] = qa.digest(qa.local(req, defects.REPORT))
        reports = defects.sections(req, defects.REPORT, defects.DISCOVERY)
        data = json.loads(qa.local(req, MANIFEST).read_text(encoding="utf-8-sig"))
        if (data["requirement_id"], data["revision"], data["build"]) != (
                state["requirement_id"], job["revision"], job["build"]):
            raise ValueError("旧清单不匹配")
        cases = {case["id"]: case for case in data["cases"]}
        failed = {k for k, c in cases.items() if c["status"] in ("failed", "unstable")}
        linked = {i for k in job["issue_ids"] for i in defects.case_ids(reports[k]["关联用例"], cases, k)}
        job["exception_cases"] = sorted(failed - linked - {x["case"] for x in receipt.get("case_exceptions", [])})
    except (OSError, ValueError, KeyError, TypeError):
        job["error"] = "旧回执、缺陷单或清单缺失或不一致，请核实原件，不能据此判定通过"
    return job


def _historical_state(req, state, job):
    """从本轮已通过的规划、评审和提测登记重建临时视图，不恢复旧流程进度。"""
    revision = job["revision"]
    records = {d["stage"]: d for d in state["documents"]["records"]
               if d["revision"] == revision and d["result"] == "pass"}
    stage = "build-check" if "engineering" in state else "implementation"
    if records[stage]["build_commit"] != job["build"]:
        raise ValueError("旧构建与本轮提测登记不符")
    old = deepcopy(state)
    old.update(revision=revision, stage="verification", build_commit=job["build"],
               completed=list(records), quality={"version": state["quality"]["version"], "defects": {}})
    path = qa.local(req, qa.PLAN)
    plan = {"sha256": records["test-planning"]["files"][qa.PLAN],
            "cases": qa.read_cases(path, strict=True, guarded=red_lines.active(old))}
    old["evidence"]["plan"] = plan
    if red_lines.active(old):
        decisions = old["technical_decisions"]
        decisions["assessments"] = [a for a in decisions["assessments"] if a["flow_revision"] == revision]
        rules = red_lines.current(old)["red_lines"]
        old["flags"]["red_line_checks"] = bool(old["flags"].get("red_line_scope") and rules)
    for stage, field in (("test-planning", "planner"), ("test-case-review", "scope_reviewer")):
        attempt = records[stage]["attempt"]
        source = receipt_protocol.read_receipt(qa.local(req, f"flow/receipts/{stage}-{attempt}.json"))
        if (source["stage"], source["attempt"], source["revision"], source["verdict"]) != (
                stage, attempt, revision, "pass"):
            raise ValueError("原用例规划或评审回执不匹配")
        plan[field] = quality_tasks.executor(source)
        if stage == "test-planning":
            quality_tasks.plan(old, source)
        elif source.get("plan_sha256", plan["sha256"]) != plan["sha256"] or source.get("isolation") != "isolated":
            raise ValueError("原用例版本或独立评审不匹配")
    return old


def _checked_cases(old, evidence):
    cases = {row["id"]: row for row in evidence["cases"]}
    definitions = {item["id"]: item for item in old["evidence"]["plan"]["cases"]}
    for run in evidence["runs"]:
        if run["revision"] != old["revision"] or run["build"] != old["build_commit"] or run.get("superseded"):
            continue
        if run["definition"] != definitions[run["case"]]:
            raise ValueError("原执行记录与当时用例不匹配")
    if not cases or any(not case["attempts"] and not case.get("inherited_from") for case in cases.values()):
        raise ValueError("缺少原构建执行记录")
    return cases


def _missing_files(req, old, evidence):
    """执行记录已按状态中的摘要核验。只登记本轮确实不存在的附件，拒绝内容变化。"""
    root = qa.local(req, qa.ROOT)
    missing = {}
    for run in evidence["runs"]:
        result = run["files"][-1]
        folder = qa.run_path(old["revision"], old["build_commit"], run["case"], run["run"])
        for item in run["files"][:-1]:
            path = qa.local(root, item["path"])
            try:
                path.stat()
            except FileNotFoundError:
                if (run.get("superseded") or item["kind"] not in qa.EXTENSIONS
                        or (run["revision"], run["build"]) != (old["revision"], old["build_commit"])
                        or not item["path"].rsplit("/", 1)[0] == result["path"].rsplit("/", 1)[0] == folder):
                    raise ValueError(f"缺失附件不属于本轮核对范围 {item['path']}") from None
                missing[item["path"]] = {"sha256": item["sha256"], "run": result["path"],
                                         "run_sha256": result["sha256"], "case": run["case"]}
                continue
            if not path.is_file() or qa.digest(path) != item["sha256"]:
                raise ValueError(f"旧附件内容不符 {item['path']}")
    return missing


def _coverage(cases, bugs, missing):
    """即使附件无法恢复，也只从可核验的执行摘要和原单确定日后必验范围。"""
    required = {k for k, v in cases.items() if v["status"] in ("failed", "unstable")}
    required.update(case for bug in bugs.values() for case in bug["cases"])
    required.update(item["case"] for item in missing.values())
    originals = {k: {"title": bug["report"]["title"], "cases": bug["cases"]} for k, bug in bugs.items()}
    rules = {rule for k in required for rule in cases[k].get("red_lines", [])}
    return {"required_cases": sorted(required), "red_lines": sorted(rules), "originals": originals,
            "missing_files": missing}


def _replay(req, state, record, extra, used):
    receipt = _source(req, record)
    used.add(quality_tasks.executor(receipt))
    old = _historical_state(req, state, record)
    plan = old["evidence"]["plan"]
    board = quality_tasks.board(req, old)
    used.update([plan["planner"], plan["scope_reviewer"]])
    used.update(task.get("executor") for task in board["tasks"].values())
    ledger = old["quality"]
    if record["result"] == "unrecoverable":
        evidence = qa.manifest(req, old, verify=False)
        cases = _checked_cases(old, evidence)
        # 只在临时台账校验原单和关联范围，不恢复缺陷或生成复验记录。
        defects.discover(req, old, receipt, cases, lambda ids: [], record["at"])
        record.update(_coverage(cases, ledger["defects"], _missing_files(req, old, evidence)))
        return {}
    evidence = qa.validate(req, old, "verification")
    _checked_cases(old, evidence)
    if not isinstance(extra, list):
        raise ValueError("case_exceptions 应为补正列表")
    receipt["case_exceptions"] = receipt.get("case_exceptions", []) + extra
    defects.verify(req, old, receipt, evidence, record["at"])
    quality_tasks.finish(old, receipt, board, evidence)
    record["refuted_defects"] = sorted({key for item in receipt.get("decision_updates", [])
                                         if item["result"] == "refuted" for key in item.get("defects", [])})
    if set(record["refuted_defects"]) - ledger["defects"].keys():
        raise ValueError("原回执反证引用的缺陷未登记")
    return {key: ledger[key] for key in ("verified", "defects", "exceptions", "red_line_gaps", "reports")
            if key in ledger}


def submit(req, state, data, now):
    job = task(req, state)
    if (not job or not isinstance(data, dict) or any(k not in data or data[k] != job[k] for k in BINDING)
            or type(data["revision"]) is not int or type(data["attempt"]) is not int):
        raise ValueError("核对回执与历史任务、版本或原件摘要不符")
    ledger = state["quality"]
    previous = ledger.get("reconciliation", {})
    if "required_cases" in previous and any(previous[k] != job[k] for k in BINDING):
        raise ValueError("须恢复首次核对的原件，不能用其他回执或缺陷单替换")
    name = quality_tasks.executor(data)
    if data.get("isolation") != "isolated" or data.get("result") not in ("restored", "unrecoverable"):
        raise ValueError("须由独立 QA 说明已恢复或无法恢复")
    record = {k: job[k] for k in (*BINDING, "source", "issues", "issue_ids", "exception_cases")}
    record.update(result=data["result"], executor=name, at=now, reason=data.get("reason", "已核对原始失败记录"))
    if data["result"] == "unrecoverable":
        if (any(not meaningful(data.get(k)) or data[k].strip() == "无" for k in ("reason", "next_step"))
                or data.get("case_exceptions")):
            raise ValueError("无法恢复时须写明 reason 和 next_step，不能登记未经核实的例外")
        record["next_step"] = data["next_step"]
    used = red_line_review.authors({"design_guards": {}, **state})
    used.update(item["executor"] for item in state.get("support", []))
    try:
        updates = _replay(req, state, record, data.get("case_exceptions", []), used)
    except (OSError, ValueError, TypeError, KeyError, IndexError, AttributeError) as exc:
        if data["result"] == "restored":
            raise ValueError(f"无法核对原始回执、用例或证据：{exc}") from exc
        updates = {}
    if name in used:
        raise ValueError("核对者须独立于工程、原规划、评审和验证会话")
    if "missing_files" in previous and record["result"] == "unrecoverable" and (
            previous["missing_files"] != record.get("missing_files")):
        raise ValueError("旧附件缺口已登记，不能用新缺口替换")
    if previous:
        ledger.setdefault("reconciliation_history", []).append(previous)
    ledger.update(updates, reconciliation=record)


def check_release(state):
    """无法补回旧账时，只有新构建的正式独立验证和逐单关单可以解除阻塞。"""
    ledger = state.get("quality", {})
    record = ledger.get("reconciliation", {})
    if record.get("result") != "unrecoverable":
        return
    verified = ledger.get("verified", {})
    delivery = ledger.get("delivery", {})
    tasks = delivery.get("tasks", {})
    if (not record.get("issues") or "required_cases" not in record or "verification" not in state["completed"]
            or not state.get("build_commit") or verified.get("build") != state["build_commit"]
            or verified["build"] == record["build"]
            or verified.get("revision") != state["revision"] or verified["revision"] <= record["revision"]
            or delivery.get("degraded") or ledger.get("exceptions") or ledger.get("red_line_gaps")
            or any(tasks.get(k, {}).get("result") != "passed" for k in ("acceptance", *record["red_lines"]))
            or any(delivery.get("cases", {}).get(k) != "passed" for k in record["required_cases"])):
        raise ValueError("历史台账无法恢复，须核实全部原单及关联用例并通过新构建独立验收")
    for key, severity in record["issues"].items():
        original = record["originals"][key]
        bug = ledger["defects"].get(key, {})
        last = bug["history"][-1] if bug.get("history") else {}
        if (bug.get("status") != "closed" or (severity == "P0" and bug.get("severity") != "P0")
                or bug.get("report", {}).get("title") != original["title"]
                or set(original["cases"]) - set(bug.get("cases", []))
                or last.get("stage") != "verification" or last.get("status") != "closed"
                or last.get("revision", -1) <= record["revision"] or not last.get("build")
                or last["build"] == record["build"]):
            raise ValueError(f"历史阻塞单 {key} 须独立复验关单")
