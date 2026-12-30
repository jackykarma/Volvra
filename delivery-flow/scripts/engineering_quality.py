"""工程阶段的派发、评审、返工与提测准入。只更新通过所有门禁后才保存的候选状态。"""
import re
from contextlib import contextmanager, nullcontext

import capture_pool
import change_scope
import defect_tracking
import engineering_evidence as evidence
import engineering_metrics as metrics
import engineering_reuse as reuse
import engineering_stability as stability
import tdd_records as tdd
import engineering_trace as trace
import engineering_slices as slices
import slice_plan
import review_cycle
from change_scope import AUTHORS
from evidence_files import local
from quality_gates import checked, fields, specific


GUIDE = "docs/design/engineering-quality.md"
GATES = ("engineering-review", "build-check")
BUILD_GATES = ("verification", "quality-review", "release-gate")
BRANCH_STAGES = (*AUTHORS, *GATES, *BUILD_GATES)
DESIGN = "engineering/code-design.md"
SIMPLIFY = "engineering/simplification.md"
SELF = "engineering/volvra-code-review.md"
REVIEW = "engineering/engineering-review.md"
BUILD = "engineering/build-readiness.md"
QUESTIONS = ("可读性", "职责与依赖", "简化空间", "修改成本", "并发与扩展")
REQUIRED_SKILLS = {"volvra-code-design", "volvra-code-simplification", "volvra-engineering-code-review",
                   "volvra-code-review", "volvra-merge-check", "volvra-build-self-check", "volvra-unit-testing"}


def initial():
    return {"version": 1, "round": 0, "designers": [], "authors": [], "reviews": [], "trend": [], "issues": {},
            "tdd_version": 1, "trace_version": 1}


def dispatch(action, state, cfg, *, req=None):
    stage = action["stage"]
    if stage not in (*AUTHORS, *GATES, "tech-design", "tech-review", "design-challenge", "knowledge-capture"):
        return
    eng = state["engineering"]
    info = {"guide": GUIDE, "round": eng["round"]}
    action["engineering"] = info
    if slice_plan.enabled(state) and stage != "knowledge-capture":
        info["slices"] = slices.context(state)
        if stage == "tech-design":
            action["generated_artifacts"] = [*action.get("generated_artifacts", []), slices.PATH]
    if trace.enabled(state) and stage in ("tech-design", *AUTHORS, "engineering-review"):
        changed = action.get("delivery", {}).get("changed")
        if stage == "engineering-review":
            changed = state["delivery_risk"]["changed"]
        info["trace"] = trace.context(state, changed)
    if stage in (*AUTHORS, "build-check"):
        info["resources"] = capture_pool.capacity()
    if stage == "tech-design":
        action["skills"].extend(cfg["engineering_skills"])
        info.update(require_executor=True, required_checks=evidence.REQUIRED, optional_checks=evidence.OPTIONAL,
                    exemptible_checks=evidence.EXEMPTIBLE)
        return
    info.update(standard=eng["standard"], baseline=eng["baseline"], limits=eng["limits"],
                concurrency=eng["concurrency"], open_items=metrics.open_items(eng))
    if stage in AUTHORS or stage == "engineering-review":
        info["require_executor"] = True
        if "tdd_version" in eng:
            number = eng["round"] + int(stage in AUTHORS)
            info["tdd"] = {"version": eng["tdd_version"], "round": number,
                           "script": "delivery-flow/scripts/engineering_tdd.py",
                           "runs": [r for r in eng.get("tdd_runs", [])
                                    if r["round"] == number and r["revision"] == state["revision"]]}
            if stage == "engineering-review":
                info["tdd"]["slices"] = eng["trend"][-1]["tdd"]
                if reused := eng["trend"][-1].get("reused"):
                    info["tdd"]["reused"] = reused
            elif reuse.enabled(state):
                info["tdd"]["efficiency"] = dict(version=1, batch="batch", inputs=reuse.MANIFEST,
                                                  preview="trace --reuse", layers=[*reuse.LAYERS, "device"])
            if eng.get("review_evidence_version") == 1:
                info["tdd"]["unstable"] = tdd.unstable(info["tdd"]["runs"])
                if stage == "engineering-review":
                    info["evidence_review"] = review_tests(eng)
            if stability.enabled(state) and req is not None:
                info["stability"] = stability.preview(req, eng, info["tdd"]["runs"], state["revision"])
    if stage == "engineering-review":
        info["questions"] = ("复验范围",) if review_cycle.previous_commit(state) else QUESTIONS
        info["measurements"] = eng["trend"][-1]["values"]
        # 独立评审先读规格、设计和实际改动，不继承作者结论及 QA 的测试材料。
        action["inputs"] = [p for p in action["inputs"] if not p.startswith("quality/")
                            and (not p.startswith("engineering/") or p in
                                 (DESIGN, "engineering/volvra-tech-design.md", "engineering/investigation.md", slices.PATH))]
    if stage in ("tech-review", "design-challenge", *AUTHORS, *GATES):
        info.update(commands=eng["commands"], exemptions=eng["exemptions"], measure_from=eng["measure_from"])
    if stage == "build-check":
        info.update(checks=eng["checks"], results=eng.get("results", {}))
    if stage == "knowledge-capture":
        info["trend"] = eng["trend"]


def _report(req, name, labels, commit=None):
    text = local(req, name).read_text(encoding="utf-8-sig")
    # 兼容 Markdown 列表和加粗标签，防止第二个结论藏在不同格式中。
    text = re.sub(r"^[ \t>*+-]*", "", text.replace("**", ""), flags=re.M)
    if commit:
        labels = ("提交号", *labels)
    data = fields(text, labels, name)
    if commit and data["提交号"] != commit:
        raise ValueError(f"{name} 的提交号须与回执完整一致")
    return data, text


def _conclusion(data, key, passed, failed, verdict):
    value = data[key]
    if value != (passed if verdict == "pass" else failed):
        raise ValueError(f"{key}“{value}”与回执 {verdict} 不一致或不属于规定值")


def design(req, state, receipt):
    if slice_plan.enabled(state):
        state["engineering"]["slice_plan"] = slice_plan.build(state, receipt.get("slice_plan"))
    if trace.enabled(state):
        trace.check_design(state, receipt["technical_decisions"])
    plan = receipt.get("engineering_plan")
    if not isinstance(plan, dict) or not specific(plan.get("standard")):
        raise ValueError("engineering_plan.standard 需给出项目编码约定及度量口径")
    evidence.validate_commands(plan.get("commands"))
    commands = plan["commands"]
    excluded = plan.get("exemptions", {})
    if (not isinstance(excluded, dict) or set(excluded) != set(evidence.EXEMPTIBLE) - commands.keys()
            or not all(specific(reason) for reason in excluded.values())):
        raise ValueError("复杂度、重复和架构检查须配置命令，未接入项逐一说明原因和替代检查")
    metrics.check_limits(plan)
    concurrent = plan.get("concurrency")
    if type(concurrent) is not bool or (concurrent and receipt["tech_grade"] == "light"):
        raise ValueError("concurrency 须为布尔值，涉及并发至少定为 standard")
    labels = ("职责边界", "简化备选", "并发与时序", "验证方法")
    if concurrent:
        labels += ("共享状态", "原子边界", "取消与恢复")
    data, _ = _report(req, DESIGN, labels)
    if not all(map(specific, data.values())):
        raise ValueError("代码设计须逐项给出依据，不适用时写明理由")
    scope = receipt["design_guards"]["scope"]
    fresh = {k for k in plan["baseline"] if k.startswith("new.")}
    if scope == "mixed" and (not fresh or fresh == plan["baseline"].keys()):
        raise ValueError("混合工程须分别登记存量指标和带 new. 前缀的新增模块指标")
    if any(v != 0 for k, v in plan["baseline"].items() if scope == "new" or k in fresh):
        raise ValueError("新建部分的度量基线须为零")
    eng = state["engineering"]
    eng.update(scope=scope, commands=commands, checks=list(commands), exemptions=excluded,
               measure_from=plan.get("measure_from", {}),
               standard=plan["standard"], limits=plan["limits"], baseline=plan["baseline"],
               concurrency=concurrent)


def executor(receipt):
    value = receipt.get("executor")
    if not specific(value):
        raise ValueError("须填写实际执行会话 executor")
    return value.strip()


def reviewers(eng):
    return {r["executor"] for r in eng["reviews"]} | set(eng.get("candidate_reviewers", []))


def preview_trace(req, state, draft, *, head=None, git=None):
    if state["stage"] not in AUTHORS or state["status"] != "running":
        raise ValueError("只在实现或修复阶段预检切片")
    if not isinstance(draft, dict):
        raise ValueError("请用含 tdd 数组的 JSON 对象预检")
    revision = draft.get("revision", state["revision"])
    if type(revision) is not int or revision != state["revision"]:
        raise ValueError("草稿修订号已过期，请按当前派发重新核对")
    planning = head is None
    if slice_plan.enabled(state):
        number = state["engineering"]["round"] + 1
        if (draft.get("stage", state["stage"]) != state["stage"]
                or type(draft.get("round", number)) is not int or draft.get("round", number) != number):
            raise ValueError("草稿阶段或轮次与当前派发不符")
    fixes = []
    if planning and slice_plan.enabled(state) and state["stage"] == "fix":
        # 计划只需已知的编号和测试名。修复成果与根因在正式交回时才有依据。
        fixes = draft.get("fixes", [])
        pending = defect_tracking.pending(state["quality"]["defects"], "open", "reopened")
        defect_tracking.validate_batch(pending, fixes, draft.get("blocked_fixes", []), planning=True)
    if not planning:
        if draft.get("commit") != head or draft.get("stage", state["stage"]) != state["stage"]:
            raise ValueError("预检须绑定当前阶段和需求分支的完整 HEAD")
        fixes = draft.get("fixes", [])
        pending = defect_tracking.pending(state["quality"]["defects"], "open", "reopened")
        defect_tracking.validate_batch(pending, fixes, draft.get("blocked_fixes", []))
    paths = None if planning else change_scope.changed(git, state.get("build_commit") or state["delivery_base"], head)
    items = draft.get("tdd")
    coverage = trace.validate(state, items, paths, planning=planning, fixes=fixes)
    if not planning:
        reused = {}
        tdd.validate(req, state, {**draft, "stage": state["stage"]}, git=git, reused=reused)
        if reused:
            coverage["reused"] = reused
    return dict(ok=True, mode="plan" if planning else "check", commit=head, tests=len(items), **coverage)


def author(req, state, receipt, *, git=None):
    eng = state["engineering"]
    commit = receipt["commit"]
    name = executor(receipt)
    if name in reviewers(eng):
        raise ValueError("独立工程评审者不能代改实现")
    if any(b["commit"] == commit and b.get("review", {}).get("verdict") != "pass"
           for b in state.get("quality", {}).get("candidate_repairs", [])):
        raise ValueError("候选评审未通过，请修复后提交新版本")
    if any(item["commit"] == commit for item in eng["trend"]):
        raise ValueError("重新实现或修复须产生新提交，不能复用已评审构建")
    simplified, _ = _report(req, SIMPLIFY, ("结论", "改动", "验证"), commit)
    if simplified["结论"] not in ("已简化", "无需简化") or not all(
            specific(simplified[k]) for k in ("改动", "验证")):
        raise ValueError("简化报告须说明改动或保留理由、验证依据及结论")
    labels = ("结论", "并发验证") if eng["concurrency"] else ("结论",)
    data, _ = _report(req, SELF, labels, commit)
    _conclusion(data, "结论", "可合入", "不可合入", receipt["verdict"])
    if eng["concurrency"] and not specific(data["并发验证"]):
        raise ValueError("需提供可复现的并发验证证据")
    if receipt["verdict"] == "pass" and "tdd_version" in eng:
        if trace.enabled(state):
            trace.validate(state, receipt.get("tdd"), state["delivery_risk"]["changed"],
                           fixes=receipt.get("fixes", []))
        reused = {}
        diagnostics = tdd.validate(req, state, receipt, git=git, reused=reused)
    if name not in eng["authors"]:
        eng["authors"].append(name)
    if receipt["verdict"] == "pass":
        eng.update(origin=receipt["stage"], round=eng["round"] + 1, results={})
        metrics.measure(state, receipt)
        if "tdd_version" in eng:
            eng["trend"][-1]["tdd"] = receipt["tdd"]
            if reused:
                eng["trend"][-1]["reused"] = reused
            if diagnostics:
                eng["trend"][-1]["diagnostic_logs"] = diagnostics


def review_tests(eng):
    """按实际提交的测试合并复核任务。同一测试覆盖多个风险时只需交一次实测判断。"""
    current = eng["trend"][-1]
    tasks = {item["test"]: {k: item[k] for k in ("risk_ids", "instability") if item.get(k)}
             for item in current["tdd"] if item.get("risk_ids") or item.get("instability")}
    for name, task in stability.obligations(eng, current["revision"]).items():
        tasks.setdefault(name, {})["issues"] = task["issues"]
    return tasks


def independent(req, state, receipt):
    eng = state["engineering"]
    if receipt["verdict"] == "pass":
        tdd.recheck(req, state)
    # 即使因其他模块退回，下轮也可能不再改动这些文件。本轮就要核清每份证据。
    supplied = {}
    if eng.get("review_evidence_version") == 1:
        expected = review_tests(eng)
        supplied = receipt.get("evidence_review", {})
        if (not isinstance(supplied, dict) or expected.keys() != supplied.keys()
                or not all(checked(v) for v in supplied.values())):
            raise ValueError(f"须在 evidence_review 逐项复核设计反例和不稳定测试的实测依据 {sorted(expected)}")
    name = executor(receipt)
    used = set(eng["authors"] + eng["designers"]) | reviewers(eng)
    if receipt.get("isolation") != "isolated" or name in used:
        raise ValueError("独立工程代码评审须使用未参与设计、实现或前轮评审的隔离会话")
    questions = ("复验范围",) if review_cycle.previous_commit(state) else QUESTIONS
    data, text = _report(req, REVIEW, ("评审结论", *questions), receipt["commit"])
    _conclusion(data, "评审结论", "通过", "需修改", receipt["verdict"])
    valid = checked if receipt["verdict"] == "pass" else specific
    for key in questions:
        if not valid(data[key]):
            raise ValueError(f"工程评审须写明「{key}」的判断依据，未核查不能通过")
    metrics.review(eng, receipt, text)
    review = {"executor": name, "commit": receipt["commit"], "revision": state["revision"],
              "verdict": receipt["verdict"], "round": eng["round"]}
    if supplied:
        review["evidence_review"] = supplied
    eng["reviews"].append(review)


def check_evidence(req, state):
    eng = state["engineering"]
    tdd.recheck(req, state)
    results = evidence.validate(req, state, state["build_commit"])
    if results != eng.get("results"):
        raise ValueError("工程检查摘要与归档记录不一致")
    metrics.verify_sources(req, eng, results)
    eng["trend"][-1]["checked"] = True


class BranchError(ValueError):
    """工作区不在需求分支，恢复后可沿用原轮次。"""


def target_branch(rid):
    return f"artifact/{rid}"


def check_branch(rid, git):
    return _require_branch(rid, git.current_branch())


def _require_branch(rid, current):
    target = target_branch(rid)
    if current != target:
        raise BranchError(f"当前为 {current or '游离 HEAD'}，请先用 git status 核对并保存改动，"
                          f"执行 git switch {target}，核对实现提交后重跑 next {rid}")
    return target


def checked_head(state, git):
    rid = state["requirement_id"]
    return git.clean_head(target_branch(rid), validate_branch=lambda current: _require_branch(rid, current))


def check_current(state, git):
    if state["build_commit"] != checked_head(state, git):
        raise ValueError("HEAD 已变化，请恢复提测提交或修订后重新实现、评审和提测")


@contextmanager
def execution(workflow, rid, task, *, recover=False):
    """同一工作区的 TDD 串行。独立副本按检查项互斥，写锁仅用于预留和合并。"""
    workflow.check_id(rid)
    req = workflow.req_dir(rid)
    lease = local(req, f"flow/leases/engineering-{task}.lock")
    writer = local(req, "flow/.writer.lock")
    try:
        admission = nullcontext() if recover else capture_pool.host_worker(capture_pool.capacity())
        with capture_pool.lock(lease), admission:
            yield writer
    except capture_pool.Busy as exc:
        raise ValueError(f"工程任务 {task} 暂不可用，请先核对执行中的任务和本轮记录。{exc}") from exc


def current_execution(workflow, rid, state):
    """重新读取并保留并行任务的写入。暂停后立即恢复也要拒绝原任务的结果。"""
    latest = workflow.load_state(rid)
    eng = latest.get("engineering", {})
    changes = latest.get("history", [])[len(state.get("history", [])):]
    if (any(latest.get(k) != state.get(k) for k in ("revision", "stage", "status", "build_commit"))
            or any(eng.get(k) != state["engineering"].get(k)
                   for k in ("round", "tdd_version", "tdd_runs", "commands", "checks", "slice_registration", "batches"))
            or any(event.get("result") in ("paused", "resumed", "aborted") for event in changes)):
        raise ValueError("工程任务执行期间流程状态、提交或计划已变更，请核对原件")
    workflow.check_baselines(latest)
    workflow.check_handoff(latest)
    return latest


def validate(req, state, receipt, git):
    stage = receipt["stage"]
    if "engineering" not in state or receipt["verdict"] == "needs-human":
        return
    eng = state["engineering"]
    if stage in (*AUTHORS, "engineering-review") and state.get("flags", {}).get("red_line_scope"):
        if executor(receipt) == state["evidence"]["plan"]["scope_reviewer"]:
            raise ValueError("红线范围评审会话不能复用为实现者或工程评审者")
    if stage in ("tech-design", *AUTHORS, *GATES):
        if any(not isinstance(item.get("skill"), str) or item["skill"] in REQUIRED_SKILLS
               for item in receipt["skipped"]):
            raise ValueError("必需的工程技能不可跳过")
        if receipt["verdict"] == "pass" and any(
                item["severity"] in ("P0", "P1") and item.get("open") is not False
                for item in receipt["blocking_issues"]):
            raise ValueError("工程回执有未关闭或状态不明的阻塞问题")
    if stage in ("tech-design", "tech-review", "design-challenge"):
        name = executor(receipt)
        if name not in eng["designers"]:
            eng["designers"].append(name)
    if stage == "tech-design" and receipt["verdict"] == "pass":
        design(req, state, receipt)
    if stage == "tech-review" and receipt["verdict"] == "pass" and slice_plan.enabled(state):
        slices.review(state, receipt, checked)
    # 评审或构建中发现工作区有变化时，仍可打回原提交。不得在新树上确认旧结果。
    if (stage in (*AUTHORS, *GATES) and receipt["verdict"] == "pass"
            and receipt["commit"] != checked_head(state, git)):
        raise ValueError("工程回执必须绑定当前需求分支干净工作区的完整 HEAD，请核对提交与回执")
    if stage in AUTHORS:
        author(req, state, receipt, git=git)
    elif stage == "engineering-review":
        independent(req, state, receipt)
    elif stage == "build-check":
        data, _ = _report(req, BUILD, ("结论", "合入检查", "工程自测"), receipt["commit"])
        _conclusion(data, "结论", "可提测", "不可提测", receipt["verdict"])
        if receipt["verdict"] == "pass":
            for key in ("合入检查", "工程自测"):
                match = re.fullmatch(r"通过[，,]\s*(.+)", data[key])
                if not match or not checked(match[1]):
                    raise ValueError(f"提测报告须明确 {key} 通过并附依据")
            check_evidence(req, state)
    elif stage in BUILD_GATES:
        if receipt["verdict"] == "pass":
            check_current(state, git)
            check_evidence(req, state)
        if stage in ("verification", "quality-review"):
            workers = set(eng["authors"]) | reviewers(eng)
            workers.update(r["executor"] for r in state.get("module_checks", []))
            tasks = state["quality"]["delivery"]["tasks"].values()
            if executor(receipt) in workers or any(t.get("executor") in workers for t in tasks):
                raise ValueError("QA 验证、复验及独立审查不能复用代码作者或工程评审上下文")


def return_target(state, stage, cfg):
    if stage in GATES:
        return state["engineering"]["origin"]
    return cfg.get("on_fail", stage)
