"""从当前验证计划、缺陷和专项回执还原任务看板，不推进流程。"""
import json
import re

import change_scope
import quality_layers
import quality_state
import red_line_review
from evidence_files import digest, local
from quality_gates import meaningful, reports

CHOICES = {"formal": "高风险不变量及阴性对照", "exploration": "探索主题和时间预算"}


def definitions(state):
    """按依赖顺序生成任务，未触发的任务仍保留决策依据。"""
    frozen = state["evidence"]["plan"]
    flags = state["flags"]
    retest = quality_state.pending(state["quality"]["defects"], "pending-retest")
    tasks = {}

    def add(key, skill, artifact, trigger, scope, check, skip=None, after=()):
        tasks[key] = {
            "skill": "volvra-" + skill, "artifact": "quality/" + artifact, "trigger": trigger,
            "scope": scope, "acceptance": check, "isolation": "isolated",
            "skip_reason": skip, "status": "skipped" if skip else "waiting",
            "depends_on": [p for p in after if not tasks[p]["skip_reason"]], "downstream": [],
        }

    cases = frozen["cases"]
    add("review", "independent-code-review", "volvra-code-review.md", "收到提测构建",
        "当前构建的代码变更", "从规格独立推导风险，给出代码位置和反例")
    for key, skill, path, check in (
        ("formal", "formal-verification", "formal-verification.md", "列出不变量、阴性对照和反例"),
        ("exploration", "exploratory-testing", "exploratory-sessions.md", "记录章程、实际耗时、发现和盲区"),
    ):
        choice = frozen["specialists"][key]
        add(key, skill, path, CHOICES[key], choice["reason"] if choice["required"] else [],
            check, None if choice["required"] else choice["reason"])
    active = reports(state)
    for key, skill, path, trigger, check in (
        ("ui", "ui-fidelity-testing", "ui-fidelity-test.md", "有界面", "对照设计、条件矩阵和截图"),
        ("api", "integration-api-testing", "integration-test.md", "入口含 api 改动或用例含 api", "核对契约、异常与持久化结果"),
        ("device", "device-testing", "device-test.md", "用例含 device", "核对机型、系统条件和回读"),
    ):
        ids = [c["id"] for c in cases if key in c["tags"]
               or (key == "ui" and "motion_version" in state and "motion" in c["tags"])]
        if key == "ui" and flags.get("motion_ids"):
            check += "，按动效编号核对触发、打断、减弱效果及本构建录屏"
        if key == "api" and not ids and "quality/" + path in active:
            check = "旧计划缺少 api 用例，只能报未验证。须补充 api 用例并重新规划、评审"
        add(key, skill, path, trigger, ids, check,
            None if "quality/" + path in active else "未触发：" + trigger)
    add("retest", "defect-retest", "retest.md", "有待复验缺陷", retest, "逐单核对原反例、变体及相邻行为",
        None if retest else "没有待复验缺陷")
    add("regression", "regression-testing", "regression-plan.md", "已有产品或修复构建",
        "变更及相邻行为", "从实际变更选取回归范围并记录执行结果",
        None if flags["existing_code"] or retest or "fix" in state["completed"] else "新产品且无修复",
        ("review", "retest"))
    if flags.get("red_line_checks"):
        red_line_review.add_tasks(state, tasks, add)
    add("acceptance", "acceptance-testing", "acceptance-test.md", "每次验证", [c["id"] for c in cases],
        "核对全部验收条款、专项结果、缺陷和缺口", after=list(tasks))
    for key, task in tasks.items():
        if not task["skip_reason"]:
            for parent in task["depends_on"]:
                tasks[parent]["downstream"].append(key)
    tasks["acceptance"]["downstream"] = ["quality-review", "release-gate"]
    return tasks


def executor(data):
    identity = data.get("executor")
    if not meaningful(identity) or identity.strip() == "无":
        raise ValueError("请用 executor 登记本次派发的执行会话标识")
    return identity.strip()


def read_task(req, key, task, binding, required_defects=None, pending=None, *, state=None, offers=None):
    path = local(req, task["receipt"])
    task["status"] = "ready"
    artifact = local(req, task["artifact"])
    if artifact.is_file() and artifact.stat().st_size:
        task["binding"] = dict(binding, sha256=digest(artifact))
    if not path.exists():
        return
    if pending:
        raise ValueError(f"仍有待核实的实时发现 {sorted(pending)}，须先确认或排除，再核对本专项回执")
    data = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(data, dict) or "binding" not in task or any(
            data.get(k) != v for k, v in task["binding"].items()):
        raise ValueError("报告缺失或回执与任务、轮次、报告、上游摘要不一致")
    if (data.get("isolation") != "isolated" or not meaningful(data.get("summary"))
            or data["summary"].strip() == "无"):
        raise ValueError("须独立执行并写明结果或未验证原因")
    result, ids = data.get("result"), data.get("defects", [])
    exceptions = data.get("exception_cases", [])
    if (not isinstance(exceptions, list) or any(not isinstance(i, str) or i not in task["scope"] for i in exceptions)
            or (exceptions and (result != "failed" or not isinstance(task["scope"], list)))
            or result not in ("passed", "failed", "unverified") or not isinstance(ids, list)
            or any(not isinstance(i, str) or not re.fullmatch(quality_state.DEFECT_ID, i) for i in ids)
            or (result == "failed" and not ids and not exceptions)):
        raise ValueError("须填写有效 result，失败须关联缺陷编号或未决用例 exception_cases")
    if required_defects and (result != "failed" or not required_defects.issubset(ids)):
        raise ValueError("本专项的在办发现须逐项核实，并按原编号交失败回执")
    if key in ("formal", "regression", "exploration"):
        if binding["build"][:7] not in artifact.read_text(encoding="utf-8-sig"):
            raise ValueError("专项报告缺少当前构建号")
    if "red_line" in task:
        red_line_review.check_artifact(artifact, task, binding)
    worker = executor(data)
    if state and quality_layers.enabled(state) and "engineering_refs" in data:
        if not offers:
            raise ValueError("本专项没有可引用的工程原件，不能提交 engineering_refs")
        quality_layers.check_refs(req, state, worker, data["engineering_refs"], offers)
        task["engineering_refs"] = data["engineering_refs"]
    task.update(status="done", digest=digest(path), result=result, summary=data["summary"],
                defects=ids, exception_cases=exceptions, executor=worker)
    if key == "ui" and "page_checks" in data:
        task["page_checks"] = data["page_checks"]


def review_inputs(state):
    decisions = state.get("technical_decisions", {}).get("decisions", [])
    return change_scope.digest({
        "inputs": {k: state.get(k) for k in (
            "revision", "build_commit", "delivery_base", "baselines", "impact_map", "flags",
            "routing", "knowledge_commit", "delivery_risk", "test_policies", "entry_criteria")},
        "design": [{k: v for k, v in row.items() if k != "updates"} for row in decisions],
        "refuted": [item for row in decisions for item in row.get("updates", []) if item["result"] == "refuted"],
        "plan": state["evidence"]["plan"]["sha256"],
    })


def _prior_review(req, state, cycle, task):
    qa = state["quality"]
    delivery = qa.get("delivery", {})
    if (delivery.get("resume_round") != cycle or delivery.get("degraded")
            or state.get("ux_conditions", {}).get("items") or state["flags"].get("red_line_checks")
            or state.get("engineering", {}).get("concurrency")
            or any(qa.get(key) for key in ("exceptions", "pending_findings", "product_issues", "red_line_gaps"))
            or any(row["status"] != "dismissed" for row in quality_state.findings(state).values()
                   if row["round"] == cycle)
            or delivery.get("review_inputs") != review_inputs(state) or local(req, task["receipt"]).exists()):
        return None
    old = delivery["tasks"]["review"]
    binding = old["binding"]
    if (binding["build"] != state["build_commit"] or old["status"] != "done"
            or old["result"] != "passed" or old["defects"] or old["exception_cases"]):
        return None
    # 不伪造新回执。下游仍绑定原报告、原执行人和原回执的摘要。
    prior = dict(task, receipt=old["receipt"])
    try:
        read_task(req, "review", prior, {k: v for k, v in binding.items() if k != "sha256"})
    except (ValueError, OSError):
        return None
    if prior.get("digest") == old["digest"] and prior.get("binding") == binding:
        return dict(prior, reused_from=binding["round"])


def board(req, state):
    cycle = quality_state.round_id(state)
    tasks = definitions(state)
    offers = None
    required, owners, pending = {}, {}, {}
    for bug, row in quality_state.findings(state).items():
        if row["round"] == cycle and row["status"] != "dismissed":
            required.setdefault(row["task"], set()).add(bug)
            if row["status"] == "reported":
                pending.setdefault(row["task"], set()).add(bug)
            owners[row["task"]] = quality_state.owner(state, row)
    for key, task in tasks.items():
        if task["skip_reason"]:
            continue
        transfers = quality_state.handoffs(state, cycle, key)
        suffix = f".handoff-{len(transfers)}" if transfers else ""
        task["receipt"] = f"flow/tasks/{cycle}/{key}{suffix}.json"
        if key == "review" and not transfers and (prior := _prior_review(req, state, cycle, task)):
            tasks[key] = prior
            continue
        parents = [tasks[p] for p in task["depends_on"]]
        if any(p["status"] != "done" for p in parents):
            continue
        binding = {"task": key, "round": cycle, "build": state["build_commit"],
                   "upstream": {p: tasks[p]["digest"] for p in task["depends_on"]}}
        if transfers:
            binding["executor"] = transfers[-1]["executor"]
        elif key in owners:
            binding["executor"] = owners[key]
        if "red_line" in task:
            binding["records"] = red_line_review.records(state, task)
        # 仅在独审已提交后提供给回归和验收人员。不把作者材料交给盲审或探索专项。
        eligible = key in ("regression", "acceptance") and quality_layers.enabled(state)
        if eligible and offers is None:
            offers = quality_layers.candidates(state, tasks["review"])
        try:
            read_task(req, key, task, binding, required.get(key), pending.get(key),
                      state=state, offers=offers if eligible else None)
        except (ValueError, OSError) as exc:
            task.update(status="invalid", error=str(exc))
        if eligible and offers and task["status"] != "done":
            task["engineering_evidence"] = offers
    return {"round": cycle, "tasks": tasks,
            "ready": [k for k, t in tasks.items() if t["status"] in ("ready", "invalid")]}
