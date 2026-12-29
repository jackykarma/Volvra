"""独立 Bug 的原版取证和建单。只在 flow.py 的候选状态中更新台账。"""
import json
import re

import defect_tracking as defects
import flow_intake
import flow_policy
import flow_support
import live_quality
import evidence_files
import red_lines
from quality_gates import CLAUSE_PATTERN, meaningful
from quality_board import executor


REPORT = "quality/reproduction.md"
ASSESSMENT = "bug-assessment.md"
PRIMARY = "BUG-1"
TERMINAL = ("no-product-defect", "already-fixed")
PASS = ("confirmed", "expected-behavior", *TERMINAL)
DETAILS = ("environment", "source", "steps", "actual", "expected")


def dispatch(req, state, action):
    if state.get("routing", {}).get("kind") != "bug":
        return
    stage = action["stage"]
    qa = state["quality"]
    info = action["reproduction"] = {
        "guide": "docs/design/bug-reproduction.md", "baseline_commit": state["delivery_base"],
        "clause_ids": state["entry_clauses"], "red_lines": state["routing"]["red_lines"],
    }
    if stage == "bug-reproduce":
        info.update(outcomes=[*PASS, "inconclusive"], fields=list(DETAILS),
                    evidence_dir="quality/reproduction/", restrictions=flow_policy.effective(state))
        if len(state["entry_clauses"]) > 1:
            info["terminal_check"] = "结束调查须核实全部断言。回读用 clause_ids、日志用完整条款号标明所核实的断言。"
        if qa.get("assessment") == "no-change":
            info["outcomes"].remove("expected-behavior")
            info["recheck"] = "产品已复核无需改动。独立核实偏差或终局结论，仍有分歧用 needs-human。"
    elif stage == "bug-assessment":
        latest = qa["reproduction_history"][-1]
        info.update(assessment=["requirement", "no-change"], clause_ids=latest["clause_ids"],
                    observed={key: latest[key] for key in ("source", "actual", "expected")})
    elif "reproduction" in qa:
        original = qa["reproduction"]
        info.update(id=PRIMARY, severity=original["severity"], clause_ids=original["clause_ids"],
                    red_lines=original["red_lines"])
        if stage == "fix" and (base := _followup_base(state)):
            info.update(followup_base=base, fixes=[])
        if stage == "test-planning" and PRIMARY not in qa["defects"]:
            action["artifacts"].append(defects.REPORT)
        if stage == "test-case-review":
            action["review_inputs"].append(defects.REPORT)
        if stage in ("test-planning", "test-case-review", "verification"):
            info["evidence"] = original["evidence"]
            info["cases"] = ["原始反例", "同源变体", "相邻行为"]
            if "signature" in original:
                info["signature"] = original["signature"]
                info["supplements"] = original.get("supplements", [])


def _required(data, names):
    for field in names:
        value = data.get(field)
        if (not meaningful(value) or value.strip() == "无"
                or field != "baseline_commit" and flow_intake.PRIVATE.search(value)):
            raise ValueError(f"复现回执须填写脱敏的 {field}")


def _list(data, key):
    values = data.get(key)
    if (not isinstance(values, list) or any(not isinstance(v, str) or not v for v in values)
            or len(values) != len(set(values))):
        raise ValueError(f"复现回执 {key} 须为不重复的列表")
    return values


def _evidence(req, data, state, *, signature=None):
    """原版未有测试计划。单独导入原件，不加入提测构建的运行记录或继承池。"""
    rules = {item["rule"] for item in flow_policy.effective(state)}
    if "defer" in rules:
        raise ValueError("原版涉及延期测试范围，停止取证并登记缺口")
    files, matched, physical = {}, False, False
    terminal = data["outcome"] in TERMINAL
    covered = set()
    for name in _list(data, "evidence"):
        path = evidence_files.local(req, name)
        kind = next((k for k, ext in evidence_files.EXTENSIONS.items() if path.suffix.lower() in ext), None)
        if not name.startswith("quality/reproduction/") or not kind or not path.is_file():
            raise ValueError("请提供 quality/reproduction/ 下可核验的原件")
        same = evidence_files.check_file(path, kind)
        if kind == "readback":
            row = json.loads(path.read_text(encoding="utf-8-sig"))
            if (same == (data["outcome"] == "confirmed") or signature and row.get("signature") != signature
                    or any(row.get(k) != data[k] for k in ("baseline_commit", "environment", "actual", "expected"))):
                raise ValueError("原版回读与复现回执中的提交、环境或结果不一致")
            matched = True
            physical |= row.get("device_kind") == "physical"
            if terminal and ("physical-only" not in rules or row.get("device_kind") == "physical"):
                if "clause_ids" in row:
                    refs = _list(row, "clause_ids")
                    if set(refs) - set(data["clause_ids"]):
                        raise ValueError(f"{name} 中的 clause_ids 与复现回执不一致")
                    covered.update(refs)
                elif len(data["clause_ids"]) == 1:
                    covered.update(data["clause_ids"])
        elif kind == "log" and "R01" not in data["red_lines"]:
            text = path.read_text(encoding="utf-8-sig")
            if (all(data[k] in text for k in ("baseline_commit", "environment", "actual", "expected"))
                    and (signature is None or signature in text)):
                matched = True
                if terminal and "physical-only" not in rules:
                    covered.update(data["clause_ids"] if len(data["clause_ids"]) == 1 else CLAUSE_PATTERN.findall(text))
        files[name] = evidence_files.digest(path)
    if "physical-only" in rules and not physical:
        raise ValueError("原版测试限真机，须有同一构建的真机回读")
    if not matched:
        raise ValueError("原版缺少与提交、环境及实际和期望结果对应的日志或回读，R01 必须有回读")
    if terminal and (missing := set(data["clause_ids"]) - covered):
        raise ValueError(f"结束调查前须补查以下断言，并在回读 clause_ids 或日志中标明编号 {sorted(missing)}")
    return files


def _unchanged(req, files):
    for name, checksum in files.items():
        path = evidence_files.local(req, name)
        if not path.is_file() or evidence_files.digest(path) != checksum:
            raise ValueError(f"原版记录缺失或已改变，请恢复原件 {name}")


def _investigate(req, state, receipt, git, now):
    data = receipt.get("reproduction")
    qa = state["quality"]
    if (not isinstance(data, dict) or receipt.get("isolation") != "isolated"
            or receipt.get("commit") or receipt["blocking_issues"]):
        raise ValueError("原版复现须独立执行并提交 reproduction，不能当作修复构建或正式缺陷")
    who = executor(receipt)
    outcome = data.get("outcome")
    if outcome == "expected-behavior" and qa.get("assessment") == "no-change":
        raise ValueError("产品已复核 no-change，不得再次退回同一调查。请核实终局结论或用 needs-human 说明分歧")
    if "reproduction" in qa:
        raise ValueError("已有确认缺陷，不得覆盖原版失败")
    entry = dict(outcome=outcome, executor=who, revision=state["revision"], attempt=receipt["attempt"], at=now)
    if receipt["verdict"] == "fail" and outcome == "inconclusive":
        _required(data, ("reason", "next_step"))
        entry.update(reason=data["reason"], next_step=data["next_step"])
    else:
        if receipt["verdict"] != "pass" or outcome not in PASS:
            raise ValueError("复现结论与回执 verdict 不符")
        _required(data, ("baseline_commit", *DETAILS))
        base = data["baseline_commit"]
        if (not re.fullmatch("[0-9a-f]{40}", base) or base != state["delivery_base"]
                or not git.commit_exists(base)):
            raise ValueError("baseline_commit 须为可核验的原版完整提交，与本单维护基线一致")
        clauses = _list(data, "clause_ids")
        if not clauses or set(clauses) - set(state["entry_clauses"]):
            raise ValueError("原始反例须绑定 bug.md 中有效的验收断言")
        if outcome in TERMINAL and (missing := set(state["entry_clauses"]) - set(clauses)):
            raise ValueError(f"结束调查前须补查 bug.md 中遗漏的断言 {sorted(missing)}，保留已核实的原件")
        risks = _list(data, "red_lines")
        if set(risks) - red_lines.RULES.keys() or set(state["routing"].get("red_lines", [])) - set(risks):
            raise ValueError("红线编号无效或遗漏入口红线")
        report = evidence_files.local(req, REPORT)
        text = report.read_text(encoding="utf-8-sig")
        if base not in text or outcome not in text or set(clauses) - set(CLAUSE_PATTERN.findall(text)):
            raise ValueError("原版复现报告须引用当前提交、调查结论和验收断言")
        if outcome == "confirmed":
            if (data.get("severity") not in ("P0", "P1") or data["actual"].strip() == data["expected"].strip()
                    or risks and data["severity"] != "P0"):
                raise ValueError("确认缺陷须有实际偏差和 P0/P1 级别，确认红线违规须为 P0")
            entry["severity"] = data["severity"]
        elif data.get("severity") or data["actual"].strip() != data["expected"].strip():
            raise ValueError("未确认产品缺陷时，实际结果须符合现行约定且不能附带缺陷等级")
        entry.update({key: data[key] for key in DETAILS})
        entry.update(baseline_commit=base, clause_ids=clauses, red_lines=risks,
                     evidence=_evidence(req, data, state), report_sha256=evidence_files.digest(report))
        if outcome in TERMINAL:
            usage = state.get("knowledge_usage", [])
            if receipt.get("human_decisions") or (
                    usage and usage[-1]["stage"] == receipt["stage"] and usage[-1]["attempt"] == receipt["attempt"]
                    and usage[-1].get("needs_review")):
                raise ValueError("仍有待决定事项或必需知识待复核，请用 needs-human 暂停，核实后再结束调查")
            if (any(qa.get(key) for key in ("defects", "pending_findings", "exceptions", "red_line_gaps",
                                            "candidate_repairs", "product_issues"))
                    or live_quality.busy(state) or flow_support.in_flight(state)
                    or state["routing"].get("facts", {}).get("risk_review", {}).get("unknown")
                    or state.get("build_commit")):
                raise ValueError("仍有未决缺陷、风险、在办任务或交付提交，不能按无需改动结束")
        if outcome == "confirmed":
            qa["reproduction"] = entry.copy()
    qa.setdefault("reproduction_history", []).append(entry)


def _plan(req, state, receipt, original):
    qa = state["quality"]
    bugs = qa["defects"]
    plan = state["evidence"]["plan"]
    cases = {c["id"]: c for c in plan["cases"]}
    if PRIMARY not in bugs and defects.REPORT not in receipt["artifacts"]:
        raise ValueError(f"测试规划须交 {defects.REPORT}")
    reports = defects.sections(req, defects.REPORT, defects.DISCOVERY)
    if set(reports) != set(bugs) | {PRIMARY} or any(reports[k] != bug["report"] for k, bug in bugs.items()):
        raise ValueError("须保留原缺陷，不能新增或覆盖正式单据")
    row = reports[PRIMARY]
    ids = defects.case_ids(row["关联用例"], cases, PRIMARY)
    covered = {key for tc in ids for key in cases[tc].get("red_lines", [])}
    if (len(ids) < 3 or set(original["clause_ids"]) - set(cases[ids[0]]["clauses"])
            or set(original["red_lines"]) - covered
            or original["severity"] == "P0" and cases[ids[0]].get("priority") != "P0"
            or len({plan["signatures"][tc] for tc in ids[:3]}) != 3):
        raise ValueError("BUG-1 须依次关联原始反例、同源变体与相邻行为，覆盖红线，原反例保留原断言及 P0 等级")
    if (not defects.matches(row["构建"], original["baseline_commit"]) or row["级别"] != original["severity"]
            or not any(path in row["证据"] for path in original["evidence"])
            or any(original[key] not in row[field] for key, field in (
                ("source", "来源"), ("environment", "版本与环境"), ("steps", "复现步骤"),
                ("actual", "实际结果"), ("expected", "期望结果")))):
        raise ValueError("BUG-1 的构建、严重度、来源、环境、步骤、结果或证据与原版复现不一致")
    signature = plan["signatures"][ids[0]]
    if original.get("signature", signature) != signature:
        # 用例更改后重新在原版执行。不能把旧原件重新指派给一条不同的反例。
        update = receipt.get("reproduction_update")
        if not isinstance(update, dict) or update.get("signature") != signature:
            raise ValueError(f"原始反例已改变，须补 reproduction_update 及原版新证据，signature 为 {signature}")
        files = _evidence(req, {**original, "evidence": update.get("evidence")}, state, signature=signature)
        if any(path in original["evidence"] or any(path in s["evidence"] for s in original.get("supplements", []))
               for path in files):
            raise ValueError("原始反例改变后不得复用旧证据")
        original.setdefault("supplements", []).append(dict(signature=signature, evidence=files))
    original["signature"] = signature
    qa["reproduction_plan"] = dict(planner=executor(receipt), revision=state["revision"], cases=ids,
                                   plan=plan["sha256"], report=evidence_files.digest(req / defects.REPORT))


def _register(req, state, receipt, original):
    qa = state["quality"]
    plan = qa.get("reproduction_plan")
    if (not plan or plan["revision"] != state["revision"] or plan["plan"] != state["evidence"]["plan"]["sha256"]
            or plan["report"] != evidence_files.digest(evidence_files.local(req, defects.REPORT))
            or receipt.get("isolation") != "isolated" or executor(receipt) == plan["planner"]):
        raise ValueError("请由独立评审者核对本轮原版反例、用例和缺陷单摘要")
    if PRIMARY in qa["defects"]:
        return
    row = defects.sections(req, defects.REPORT, defects.DISCOVERY)[PRIMARY]
    event = dict(stage="bug-reproduce", status="open", build=original["baseline_commit"],
                 revision=original["revision"], attempt=original["attempt"], at=original["at"],
                 runs=list(original["evidence"]))
    qa["defects"][PRIMARY] = dict(status="open", severity=original["severity"], cases=plan["cases"],
                                  report=row, history=[event], red_lines=original["red_lines"])
    qa.setdefault("reports", {})[defects.REPORT] = plan["report"]


def _followup_base(state):
    """关单后的体验打回或技术修订，沿用原单历史，不重复登记修复。"""
    bugs = state["quality"]["defects"]
    original = bugs.get(PRIMARY)
    if not original or defects.pending(bugs, "open", "reopened", "pending-retest"):
        return None
    last = original["history"][-1]
    if original["status"] == last["status"] == "closed" and last["stage"] == "verification":
        return state.get("build_commit") or last["build"]
    return None


def validate(req, state, receipt, git, now):
    if state.get("routing", {}).get("kind") != "bug" or receipt["verdict"] == "needs-human":
        return
    stage = receipt["stage"]
    qa = state["quality"]
    for item in qa.get("reproduction_history", []):
        _unchanged(req, item.get("evidence", {}))
    if stage == "bug-reproduce":
        return _investigate(req, state, receipt, git, now)
    if stage == "bug-assessment":
        if receipt["verdict"] == "pass":
            decision = receipt.get("assessment")
            text = evidence_files.local(req, ASSESSMENT).read_text(encoding="utf-8-sig")
            if (not qa.get("reproduction_history") or qa["reproduction_history"][-1]["outcome"] != "expected-behavior"
                    or decision not in ("requirement", "no-change") or decision not in text
                    or "expected-behavior" not in text):
                raise ValueError("产品须对照 expected-behavior 写明 assessment 和独立依据")
            qa["assessment"] = decision
        return
    original = qa.get("reproduction")
    if not original or original["outcome"] != "confirmed" or stage == "implementation":
        raise ValueError("独立 Bug 必须先证实原版失败，并按缺陷编号进入 fix")
    _unchanged(req, {REPORT: original["report_sha256"]})
    for event in original.get("supplements", []):
        _unchanged(req, event["evidence"])
    if (stage in ("fix", "engineering-review", "tech-design", "tech-review")
            and executor(receipt) == original["executor"]):
        raise ValueError("原版复现人员不能兼任工程作者或评审")
    if receipt["verdict"] != "pass":
        return
    if stage == "tech-design" and original["red_lines"]:
        guards = receipt.get("design_guards")
        rules = guards.get("red_lines") if isinstance(guards, dict) else None
        if not isinstance(rules, dict) or set(original["red_lines"]) - rules.keys():
            raise ValueError("技术方案漏掉复现时确认的红线")
    if stage == "test-planning":
        _plan(req, state, receipt, original)
    if stage == "test-case-review":
        _register(req, state, receipt, original)
    if stage == "fix":
        commit = receipt["commit"]
        if receipt.get("fixes") == [] and (base := _followup_base(state)):
            closed = qa["defects"][PRIMARY]["history"][-1]["build"]
            paths = git.changed_files(base, commit)
            if (not git.descends_from(closed, commit)
                    or not any(not p.startswith(("workspace/", ".volvra/")) for p in paths or [])):
                raise ValueError("关单后修改须沿用已验收的修复，并提交可核验的新代码差异")
            return
        if not receipt.get("fixes") or PRIMARY not in qa["defects"]:
            raise ValueError("须先评审原版反例并登记缺陷，至少修复一项")
        for item in receipt["fixes"]:
            bug = qa["defects"][item["id"]]
            base = defects.last_failure(bug)["build"]
            if (commit == base or commit == original["baseline_commit"] or not git.descends_from(base, commit)
                    or not git.descends_from(original["baseline_commit"], commit)):
                raise ValueError("修复提交必须可追溯到原版与最近一次失败对照，不能复用失败构建")
    if stage in ("verification", "product-acceptance", "quality-review", "release-gate"):
        status = qa["defects"].get(PRIMARY, {}).get("status")
        if (stage != "release-gate" and status == "pending-retest"
                and PRIMARY in qa.get("delivery", {}).get("pending_retests", [])):
            return
        if status != "closed":
            raise ValueError("独立 Bug 未经本轮验证并关单")
