"""验证阶段的专业交接。next 只读任务回执，complete 统一验收并归档。"""
import re

import change_scope
import defect_tracking as defects
import live_quality
import quality_layers
import red_line_review
import red_lines
import routing
from evidence_files import RELEASE, local
from quality_board import CHOICES, board, definitions, executor, review_inputs
from quality_gates import fields, meaningful

REVIEW = "quality/delivery-review.md"
DIMENSIONS = ("完整性", "覆盖性", "正确性", "可信性", "独立性", "一致性", "可追溯性", "风险披露")


def plan(state, receipt):
    if quality_layers.enabled(state) and state["evidence"]["plan"].get("layers"):
        if gaps := quality_layers.summary(state)["gaps"]:
            raise ValueError(f"测试层低于取证和风险要求，请核对 {gaps}")
    choices = receipt.get("specialists")
    if not isinstance(choices, dict) or choices.keys() != CHOICES.keys():
        raise ValueError("specialists 须逐项决定 formal 和 exploration 是否执行")
    for key, item in choices.items():
        if (not isinstance(item, dict) or type(item.get("required")) is not bool
                or not meaningful(item.get("reason")) or item["reason"].strip() == "无"):
            raise ValueError(f"{key} 须填写 required 布尔值和执行范围或跳过理由 reason")
    state["evidence"]["plan"]["specialists"] = choices


def resume_review(state):
    # 仅补测台账能开启沿用。验收打回、重新规划和工程修复均另行评审。
    delivery = state.get("quality", {}).get("delivery", {})
    if delivery.get("review_inputs"):
        delivery["resume_round"] = live_quality.round_id(state)


def review_scope(state, git):
    """QA 按上次正式审查的构建计算累计差异，不能只审工程最后一次返工。"""
    build = state["build_commit"]
    anchor = state.get("qa_anchor", {})
    delivery = state["quality"].get("delivery", {})
    prior = delivery.get("tasks", {}).get("review", {})
    previous = anchor.get("build")
    follow_up = (previous and previous != build and not delivery.get("degraded")
                 and anchor.get("revision") == state["revision"]
                 and anchor.get("plan") == state["evidence"]["plan"]["sha256"]
                 and prior.get("binding", {}).get("build") == previous
                 and prior.get("result") in ("passed", "failed"))
    work = state.get("delivery_risk", {})
    modules = state.get("impact_map", {}).get("modules", {})

    def paths_since(base):
        if base and work.get("build") == build:
            for prefix in ("", "qa_", "requirement_"):
                if work.get(prefix + "base") == base and prefix + "changed" in work:
                    return work[prefix + "changed"]
        return change_scope.changed(git, base, build)

    reason = "本修订首轮，或缺少可沿用的独立审查基线"
    if follow_up:
        paths = paths_since(previous)
        direct, touched, unknown = change_scope.affected(modules, paths or [])
        if (paths and not unknown and not any(modules[name].get("risks") for name in touched)
                and not change_scope.protected_paths(modules, paths)
                and not state["flags"].get("red_line_checks") and not state.get("engineering", {}).get("concurrency")):
            return {"mode": "fix", "base": previous, "build": build, "changed": paths,
                    "direct": sorted(direct), "indirect": sorted(touched - direct),
                    "affected_paths": sorted({path for name in touched for key in ("paths", "test_paths")
                                              for path in modules[name].get(key, [])})}
        reason = "存在高风险或全局影响，或无法核实全部修复路径"
    base = state.get("delivery_base")
    return {"mode": "full", "base": base, "build": build, "changed": paths_since(base), "reason": reason}


def dispatch(req, action, state, git=None):
    stage = action["stage"]
    q = action["quality"]
    if stage == "test-planning":
        q["specialists"] = CHOICES
        # Only advise the planner. The reviewed choices still drive the board.
        route = state.get("routing")
        if (route and routing.local_read_only(route) and not state.get("engineering", {}).get("concurrency")
                and set(red_lines.current(state).get("red_lines", {})) <= set(route["red_lines"])):
            q["specialists"] = {
                "formal": "局部只读。核对有无常规用例难以验证的高风险不变量。有则安排阴性对照，否则写明用例和回读依据，不另派。",
                "exploration": "核对现有用例和必做专项之外的盲区。有则写明探索主题和时间预算，否则列出覆盖依据，不另派。保留独立红线审查与实测。",
            }
    elif stage == "test-case-review":
        q["specialists"] = state["evidence"]["plan"]["specialists"]
    elif stage == "verification":
        q.update(board(req, state))
        if state.get("delivery_version") == 6:
            q["live"] = live_quality.dispatch(state, q["tasks"])
            q["ready"] = [key for key in q["ready"]
                          if key not in q["live"]["in_flight"] and key not in q["live"]["handoff_ready"]]
            review = q["tasks"]["review"]
            if "reused_from" in review:
                review["review_scope"] = {"mode": "reuse", "round": review["reused_from"],
                                          "build": state["build_commit"], "changed": []}
                review["scope"] = "同构建补测，沿用已核验的独立审查"
            else:
                review["review_scope"] = scope = review_scope(state, git)
                review["scope"] = ("原反例、累计修复差异、调用方及共享数据读写路径" if scope["mode"] == "fix"
                                   else "本需求相对基线的全部实现变更及其受影响路径")
            for task in q["tasks"].values():
                if isinstance(task["scope"], list):
                    task["paused_cases"] = sorted(set(task["scope"]) & set(q["live"]["paused_cases"]))
        active = []
        for key, task in q["tasks"].items():
            if key == "ui" and "motion" in action:
                task["motion"] = action["motion"]
            if key == "ui" and "fidelity" in action:
                task["fidelity"] = action["fidelity"]
            original = [p for p in action["inputs"] if p != "acceptance.md"
                        and not p.startswith(("quality/", "engineering/"))]
            if key == "review":
                original.append("engineering/volvra-tech-design.md")
            if "red_line" in task:
                task["inputs"] = red_line_review.risk_inputs(original)
                task["review_inputs"] = ["quality/test-cases.md", "engineering/volvra-tech-design.md",
                                         "engineering/technical-decisions.json", "quality/evidence/manifest.json"]
            else:
                task["inputs"] = original if key in ("review", "exploration") else list(action["inputs"])
            task["inputs"].extend(q["tasks"][p]["artifact"] for p in task["depends_on"])
            if not task["skip_reason"]:
                if "reused_from" not in task:
                    active.append(task["skill"])
                if task["artifact"] not in action["artifacts"]:
                    action["artifacts"].append(task["artifact"])
        action["skills"] = list(dict.fromkeys(active)) + ["volvra-defect-reporting"]
    elif stage in ("quality-review", "release-gate"):
        q.update(state["quality"]["delivery"])
        if q.get("unverified_ui") or q.get("pending_retests"):
            q["release_blocked"] = "仅可建议不放行。报告须列出未验证的 ui 用例或待补测的 retest 缺陷编号"
        if stage == "quality-review":
            q["dimensions"] = DIMENSIONS
        action["inputs"].extend(p for p in documents(state) if p not in action["inputs"])


def documents(state):
    return [t[k] for t in state["quality"].get("delivery", {}).get("tasks", {}).values()
            if t["status"] == "done" for k in ("artifact", "receipt")]


def page_gaps(state, statuses):
    """同页只要还有可核对的用例，就必须交实测。无记录不算已登记未验证。"""
    by_page = {}
    for case in state["evidence"]["plan"]["cases"]:
        if page := case.get("page_id"):
            by_page.setdefault(page, []).append(case["id"])
    return {page: ids for page, ids in by_page.items()
            if all(statuses.get(key) == "unverified" for key in ids)}


def show_page_gaps(state, action, queue):
    # next 用已核验的台账提示缺口，complete 再从原件判定，不能以派发结果代替交付。
    if action.get("stage") != "verification" or "fidelity" not in action:
        return
    gaps = page_gaps(state, dict.fromkeys(queue["conditions"], "unverified"))
    if gaps:
        info = action["fidelity"]
        info["unverified_pages"] = gaps
        info["required_pages"] = [k for k in info["required_pages"] if k not in gaps]
        info["inherited_pages"] = {k: v for k, v in info["inherited_pages"].items() if k not in gaps}


def finish(state, receipt, delivery, evidence):
    bugs = state["quality"]["defects"]
    for key, row in live_quality.findings(state).items():
        if row["round"] != delivery["round"] or row["status"] == "dismissed":
            continue
        task = delivery["tasks"][row["task"]]
        if (task.get("executor") != live_quality.owner(state, row) or key not in task.get("defects", [])
                or task.get("result") != "failed"):
            raise ValueError(f"{key} 须由原专项或已接管的独立会话在失败回执中确认")
    delivery["verification_executor"] = executor(receipt)
    delivery["cases"] = {c["id"]: c["status"] for c in evidence["cases"]}
    waiting = defects.pending(bugs, "pending-retest")
    if waiting:
        if not all(defects.waiting_for_evidence(state, bugs[key]) for key in waiting):
            raise ValueError("仍有待复验缺陷未交付")
        delivery["pending_retests"] = waiting
    auditors = {r["executor"] for r in state["evidence"].get("archive_losses", [])
                if (r["revision"], r["build"]) == (state["revision"], state["build_commit"])}
    if delivery["verification_executor"] in auditors or any(
            task.get("executor") in auditors for task in delivery["tasks"].values()):
        raise ValueError("旧附件缺失复核者须独立于本构建的验证和专项执行会话")
    workers = set()
    for key, task in delivery["tasks"].items():
        if task["status"] == "skipped":
            continue
        if task["status"] != "done" or task["artifact"] not in receipt["artifacts"]:
            raise ValueError(f"专项任务 {key} 未交齐：{task.get('error', task['receipt'])}")
        if task["executor"] in workers:
            raise ValueError(f"{key} 与其他专项共用执行上下文")
        if state["quality"].get("live"):
            live_quality.check_worker(state, delivery["tasks"], delivery["round"], key, task["executor"])
        workers.add(task["executor"])
        if key == "api" and not task["scope"] and task["result"] != "unverified":
            raise ValueError("缺少 api 用例时专项只能报未验证，须补充用例并重新规划、评审")
        if key == "retest" and waiting:
            reopened = set(task["scope"]).intersection(defects.pending(bugs, "reopened"))
            expected = "failed" if reopened else "unverified"
            if task["result"] != expected:
                raise ValueError(f"仍有待补测缺陷 {waiting}，复验专项应为 {expected}")
        if key == "ui" and state["flags"].get("page_ids") and receipt["verdict"] == "pass":
            missing = [key for key in task["scope"] if delivery["cases"][key] == "unverified"]
            if missing and state.get("delivery_version") == 6:
                delivery["unverified_ui"] = missing
                if gaps := page_gaps(state, delivery["cases"]):
                    delivery["unverified_pages"] = gaps
            expected = "unverified" if delivery.get("unverified_ui") else "passed"
            if task["result"] != expected or task.get("page_checks") != receipt.get("page_checks"):
                raise ValueError("页面核对须来自本轮独立 UI 专项，汇总者不能补写或改写实测结果")
        if key in ("acceptance", "ui", "api", "device") or "red_line" in task:
            statuses = {delivery["cases"][case] for case in task["scope"]}
            if (statuses & {"failed", "unstable"} and task["result"] != "failed"
                    or "unverified" in statuses and task["result"] == "passed"):
                raise ValueError(f"{key} 结果与范围内的失败、不稳定或未验证用例不符")
        if key == "acceptance" and receipt["verdict"] == "fail" and task["result"] != "failed":
            raise ValueError("验收汇总须关联本轮阻塞缺陷")
        if set(task["defects"]) - bugs.keys():
            raise ValueError(f"{key} 引用了未登记的缺陷")
        unresolved = task.get("exception_cases", [])
        if set(unresolved) - state["quality"].get("exceptions", {}).keys():
            raise ValueError(f"{key} 引用了未登记的用例争议")
        if task["result"] == "failed" and not unresolved and not any(
                bugs[i]["status"] in ("open", "reopened") for i in task["defects"]):
            raise ValueError(f"{key} 失败须关联本轮阻塞缺陷")
    if receipt["isolation"] == "degraded":
        delivery["degraded"] = True
    if state["flags"].get("red_line_checks"):
        red_line_review.check_tasks(state, delivery, evidence, receipt)
    if (state.get("delivery_version") == 6 and receipt["verdict"] == "pass" and not delivery.get("degraded")
            and delivery["tasks"]["review"]["result"] == "passed"
            and not defects.pending(bugs, "open", "reopened", "deferred")
            and not state.get("delivery_risk", {}).get("sensitive")
            and not state.get("delivery_risk", {}).get("risk_modules")):
        delivery["review_inputs"] = review_inputs(state)
    state["quality"]["delivery"] = delivery


def review(req, state, receipt):
    delivery = state["quality"]["delivery"]
    authors = {t.get("executor") for t in delivery["tasks"].values()} | {delivery["verification_executor"]}
    authors.update(r["previous_executor"] for key in delivery["tasks"]
                   for r in live_quality.handoffs(state, delivery["round"], key))
    if receipt.get("isolation") != "isolated" or executor(receipt) in authors:
        raise ValueError("质量交付验收须独立执行")
    text = local(req, REVIEW).read_text(encoding="utf-8-sig")
    rows = fields(text, ("验证轮次", *DIMENSIONS, "交付结论"), REVIEW)
    if rows["验证轮次"] != delivery["round"]:
        raise ValueError("交付验收未绑定当前验证轮次")
    sampled = set(re.findall(r"TC-[0-9]+", rows["可信性"]))
    if not sampled or sampled - delivery["cases"].keys():
        raise ValueError("可信性须引用本轮抽查的有效用例编号")
    blocked = []
    for key in DIMENSIONS:
        match = re.fullmatch(r"(通过|阻塞)[，,]\s*(.+)", rows[key])
        if not match or not meaningful(match[2]) or match[2].strip() == "无":
            raise ValueError(f"{key} 须写通过或阻塞及具体依据")
        if match[1] == "阻塞":
            blocked.append(key)
    if blocked:
        if fields(text, ("补正要求",), REVIEW)["补正要求"] == "无":
            raise ValueError("请说明阻塞项的补正要求")
    if (rows["交付结论"], receipt["verdict"]) != (("需补正", "fail") if blocked else ("通过", "pass")):
        raise ValueError(f"交付结论、回执与阻塞维度不符：{blocked}")


def check_release(req, state, verdict=None):
    delivery = state["quality"]["delivery"]
    gaps = [k for k, t in delivery["tasks"].items() if t.get("result") == "unverified"
            and not (k == "acceptance" and "unverified" in delivery["cases"].values())]
    if delivery.get("degraded"):
        gaps.append("隔离降级")
    text = local(req, RELEASE).read_text(encoding="utf-8-sig")
    missing = [*delivery.get("unverified_ui", []), *delivery.get("pending_retests", [])]
    if missing:
        if verdict != "fail":
            raise ValueError(f"有未验证界面或待补测缺陷 {missing}，只能建议不放行")
        if set(missing) - set(re.findall(rf"(?<![\w-])(?:TC-[0-9]+|{defects.ID})(?![\w-])", text, re.ASCII)):
            raise ValueError(f"准出报告须披露未验证界面和待补测缺陷编号 {missing}")
    if any(not re.search(rf"(?<![a-zA-Z0-9_]){g}(?![a-zA-Z0-9_])", text) for g in gaps):
        raise ValueError(f"准出报告须披露未验证专项或隔离降级：{gaps}")
    return bool(gaps)
