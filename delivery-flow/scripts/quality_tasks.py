"""验证阶段的专业交接。next 只读任务回执，complete 统一验收并归档。"""
import json
import re

import defect_tracking as defects
import live_quality
import red_line_review
from qa_evidence import RELEASE, digest, local, reports
from quality_gates import fields, meaningful

REVIEW = "quality/delivery-review.md"
DIMENSIONS = ("完整性", "覆盖性", "正确性", "可信性", "独立性", "一致性", "可追溯性", "风险披露")
CHOICES = {"formal": "高风险不变量及阴性对照", "exploration": "探索主题和时间预算"}


def plan(state, receipt):
    choices = receipt.get("specialists")
    if not isinstance(choices, dict) or choices.keys() != CHOICES.keys():
        raise ValueError("specialists 须逐项决定 formal 和 exploration 是否执行")
    for key, item in choices.items():
        if (not isinstance(item, dict) or type(item.get("required")) is not bool
                or not meaningful(item.get("reason")) or item["reason"].strip() == "无"):
            raise ValueError(f"{key} 须填写 required 布尔值和执行范围或跳过理由 reason")
    state["evidence"]["plan"]["specialists"] = choices


def definitions(state):
    """按依赖顺序生成任务，未触发的任务仍保留决策依据。"""
    frozen = state["evidence"]["plan"]
    flags = state["flags"]
    retest = defects.pending(state["quality"]["defects"], "pending-retest")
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
        ("api", "integration-api-testing", "integration-test.md", "用例含 api", "核对契约、异常与持久化结果"),
        ("device", "device-testing", "device-test.md", "用例含 device", "核对机型、系统条件和回读"),
    ):
        ids = [c["id"] for c in cases if key in c["tags"]
               or (key == "ui" and "motion_version" in state and "motion" in c["tags"])]
        if key == "ui" and flags.get("motion_ids"):
            check += "，按动效编号核对触发、打断、减弱效果及本构建录屏"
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


def read_task(req, key, task, binding):
    path = local(req, task["receipt"])
    task["status"] = "ready"
    artifact = local(req, task["artifact"])
    if artifact.is_file() and artifact.stat().st_size:
        task["binding"] = dict(binding, sha256=digest(artifact))
    if not path.exists():
        return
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
            or any(not isinstance(i, str) or not re.fullmatch(defects.ID, i) for i in ids)
            or (result == "failed" and not ids and not exceptions)):
        raise ValueError("须填写有效 result，失败须关联缺陷编号或未决用例 exception_cases")
    if key in ("formal", "regression", "exploration"):
        if binding["build"][:7] not in artifact.read_text(encoding="utf-8-sig"):
            raise ValueError("专项报告缺少当前构建号")
    if "red_line" in task:
        red_line_review.check_artifact(artifact, task, binding)
    task.update(status="done", digest=digest(path), result=result, summary=data["summary"],
                defects=ids, exception_cases=exceptions, executor=executor(data))
    if key == "ui" and "page_checks" in data:
        task["page_checks"] = data["page_checks"]


def board(req, state):
    cycle = live_quality.round_id(state)
    tasks = definitions(state)
    for key, task in tasks.items():
        if task["skip_reason"]:
            continue
        task["receipt"] = f"flow/tasks/{cycle}/{key}.json"
        parents = [tasks[p] for p in task["depends_on"]]
        if any(p["status"] != "done" for p in parents):
            continue
        binding = {"task": key, "round": cycle, "build": state["build_commit"],
                   "upstream": {p: tasks[p]["digest"] for p in task["depends_on"]}}
        if "red_line" in task:
            binding["records"] = red_line_review.records(state, task)
        try:
            read_task(req, key, task, binding)
        except (ValueError, OSError) as exc:
            task.update(status="invalid", error=str(exc))
    return {"round": cycle, "tasks": tasks,
            "ready": [k for k, t in tasks.items() if t["status"] in ("ready", "invalid")]}


def dispatch(req, action, state):
    stage = action["stage"]
    q = action["quality"]
    if stage == "test-planning":
        q["specialists"] = CHOICES
    elif stage == "test-case-review":
        q["specialists"] = state["evidence"]["plan"]["specialists"]
    elif stage == "verification":
        q.update(board(req, state))
        if state.get("delivery_version") == 6:
            q["live"] = live_quality.dispatch(state, q["tasks"])
            q["ready"] = [key for key in q["ready"] if key not in q["live"]["in_flight"]]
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
                active.append(task["skill"])
                if task["artifact"] not in action["artifacts"]:
                    action["artifacts"].append(task["artifact"])
        action["skills"] = list(dict.fromkeys(active)) + ["volvra-defect-reporting"]
    elif stage in ("quality-review", "release-gate"):
        q.update(state["quality"]["delivery"])
        if stage == "quality-review":
            q["dimensions"] = DIMENSIONS
        action["inputs"].extend(p for p in documents(state) if p not in action["inputs"])


def documents(state):
    return [t[k] for t in state["quality"].get("delivery", {}).get("tasks", {}).values()
            if t["status"] == "done" for k in ("artifact", "receipt")]


def finish(state, receipt, delivery, evidence):
    bugs = state["quality"]["defects"]
    for key, row in live_quality.findings(state).items():
        if row["round"] != delivery["round"] or row["status"] == "dismissed":
            continue
        task = delivery["tasks"][row["task"]]
        if (task.get("executor") != row["executor"] or key not in task.get("defects", [])
                or task.get("result") != "failed"):
            raise ValueError(f"{key} 须由原专项在失败回执中确认")
    delivery["verification_executor"] = executor(receipt)
    delivery["cases"] = {c["id"]: c["status"] for c in evidence["cases"]}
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
        if key == "ui" and state["flags"].get("page_ids") and receipt["verdict"] == "pass":
            if task["result"] != "passed" or task.get("page_checks") != receipt.get("page_checks"):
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
    state["quality"]["delivery"] = delivery


def review(req, state, receipt):
    delivery = state["quality"]["delivery"]
    authors = {t.get("executor") for t in delivery["tasks"].values()} | {delivery["verification_executor"]}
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


def check_release(req, state):
    delivery = state["quality"]["delivery"]
    gaps = [k for k, t in delivery["tasks"].items() if t.get("result") == "unverified"
            and not (k == "acceptance" and "unverified" in delivery["cases"].values())]
    if delivery.get("degraded"):
        gaps.append("隔离降级")
    text = local(req, RELEASE).read_text(encoding="utf-8-sig")
    if any(not re.search(rf"(?<![a-zA-Z0-9_]){g}(?![a-zA-Z0-9_])", text) for g in gaps):
        raise ValueError(f"准出报告须披露未验证专项或隔离降级：{gaps}")
    return bool(gaps)
