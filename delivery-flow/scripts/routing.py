"""总控提供可核实的事实，由脚本决定入口材料与最低检查范围。这里不写流程状态。"""
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import re

import change_scope
import document_history
import flow_intake
from flow_git import GitOps
from quality_gates import meaningful
import red_lines
import requirement_coverage
import requirement_plan


POLICY_VERSION = 1
LEVELS = change_scope.LEVELS
GRADES = ("light", "standard", "full")
PROFILE = {"small": "change", "local": "brief", "cross-module": "full", "high-risk": "full", "system": "full"}
FLOOR = {"small": "light", "local": "standard", "cross-module": "standard", "high-risk": "full", "system": "full"}
DESIGN = {"interaction", "layout", "state", "visual", "entry"}
HIGH = {"migration", "protocol", "consistency", "irreversible"}
MINOR = {"copy", "resource"}
CHANGES = DESIGN | HIGH | MINOR | {
    "rule", "feature", "api", "data", "read", "write", "dependency", "performance", "concurrency",
    "analytics", "mitigation", "spike", "shared", "global", "fix",
}
BUG_FIELDS = {"observed", "expected_basis", "reported_version", "repro_steps"}
FIELDS = BUG_FIELDS | {
    "kind", "goal", "expected", "basis", "existing_code", "ui_scope", "modules", "pages",
    "changes", "shared", "reversible", "risk_review", "unknowns", "related", "relation", "reassessment",
    "performance",
}
RID = re.compile(json.loads((Path(__file__).resolve().parents[1] / "stages.json").read_text(
    encoding="utf-8"))["id_pattern"])


def _text(value, name):
    if not meaningful(value) or value.strip() != value or flow_intake.PRIVATE.search(value):
        raise ValueError(f"{name} 需要非空、单行的脱敏摘要")
    return value


def _strings(record, name):
    values = record.get(name)
    if not isinstance(values, list):
        raise ValueError(f"{name} 需要列表")
    if len({_text(v, name) for v in values}) != len(values):
        raise ValueError(f"{name} 不应重复")
    return values


def _kind(data):
    relation = data.get("relation")
    inferred = {"deviation": "bug", "harm": "bug", "change": "requirement"}
    if "relation" in data and (not isinstance(relation, str) or relation not in inferred):
        raise ValueError("请先核对原承诺、实际行为和目标版本")
    kind = data.get("kind", inferred.get(relation))
    if kind not in ("requirement", "bug") or kind != inferred.get(relation, kind):
        raise ValueError("kind 需与实际偏差或新增行为一致")
    return kind


def _validate(data):
    if not isinstance(data, dict) or data.keys() - FIELDS:
        raise ValueError("请提交单一事项的分流事实，不能附带等级、跳过指令或其他字段")
    kind = _kind(data)
    for key in ("goal", "expected"):
        _text(data.get(key), key)
    for key in ("existing_code", "reversible", "shared"):
        if type(data.get(key)) is not bool:
            raise ValueError(f"{key} 必须明确为布尔值")
    pages = _strings(data, "pages")
    _strings(data, "modules")
    _strings(data, "unknowns")
    ui = data.get("ui_scope")
    if (ui not in ("none", "reuse", "design") or bool(pages) != (ui != "none")
            or any(not re.fullmatch(r"P(?:0[1-9]|[1-9]\d+)", page) for page in pages)):
        raise ValueError("ui_scope 应为 none、reuse 或 design，pages 应按 P01 起编号，只有无界面时留空")
    changes = set(_strings(data, "changes"))
    if not changes or changes - CHANGES:
        raise ValueError("changes 需要至少一个已定义的变化类型，见 docs/design/routing-facts.md")
    if (changes & DESIGN and ui != "design") or (ui == "reuse" and not data["existing_code"]):
        raise ValueError("新增或改变界面时须用 design，不能跳过设计")
    if kind == "bug":
        if not data["existing_code"] or ui == "design" or "feature" in changes:
            raise ValueError("修复需有存量基线，新增功能或设计应单列需求")
        for key in ("observed", "expected_basis"):
            _text(data.get(key), key)
        if "reported_version" in data:
            _text(data["reported_version"], "reported_version")
        if "repro_steps" in data:
            _strings(data, "repro_steps")
    elif BUG_FIELDS & data.keys() or "fix" in changes:
        raise ValueError("请区分原版偏差和新需求，混合请求分开处理")
    if "reassessment" in data:
        review = data["reassessment"]
        if (not isinstance(review, dict) or set(review) != {"revision", "owner", "source"}
                or type(review["revision"]) is not int or review["revision"] < 0
                or review["owner"] not in ("volvra-product-owner", "volvra-qa-owner")
                or not _text(review["source"], "source").startswith("sources/")):
            raise ValueError("降级复核须给出原修订号、负责团队和复核材料路径")
    risk = data.get("risk_review")
    if not isinstance(risk, dict) or risk.keys() - {"applicable", "unknown", "basis", "project"}:
        raise ValueError("请在 risk_review 核对适用红线、未决风险和依据")
    _text(risk.get("basis"), "risk_review.basis")
    if set(_strings(risk, "applicable")) - red_lines.RULES.keys():
        raise ValueError("适用红线仅接受 R01 至 R08")
    if _strings(risk, "unknown"):
        raise ValueError("红线尚未排除，先查证并补齐风险判断")
    if "project" in risk and any(not re.fullmatch(r"KB-[a-z]+-\d{4}", key)
                                 for key in _strings(risk, "project")):
        raise ValueError("项目红线需要有效的知识库编号")
    return kind


def _performance(data):
    """这里只记录入口时核实的测量条件，不能据此授权、跳过测试或判为达标。"""
    check = data.get("performance", {"readiness": "unknown", "reason": "尚未核对目标环境和样本"})
    if (not isinstance(check, dict) or set(check) != {"readiness", "reason"}
            or check["readiness"] not in ("ready", "blocked", "unknown")):
        raise ValueError("performance 仅填 readiness（ready、blocked 或 unknown）和 reason")
    reason = _text(check["reason"], "performance.reason")
    advice = {
        "ready": "先测基线，固定样本、环境和目标，再改代码。",
        "blocked": "先说明不能实测的原因。可继续独立功能检查，调试包须标注性能未验证。",
        "unknown": "先核对指标、样本、目标环境和已有测试限制。条件不足时单列性能缺口。",
    }
    return {**check, "skill": "volvra-performance-optimization",
            "advice": f"{reason.rstrip('。')}。{advice[check['readiness']]}"}


def _route(data):
    kind = _validate(data)
    risk = data["risk_review"]
    changes = set(data["changes"])
    system = not data["existing_code"] or "global" in changes or data["unknowns"] or not data["modules"]
    high = risk["applicable"] or risk.get("project") or changes & HIGH or not data["reversible"]
    shared = data["shared"] or "shared" in changes or len(data["modules"]) > 1
    if system:
        level, reason = "system", "新项目、全局改动或尚未界定影响范围"
    elif high:
        level, reason = "high-risk", "适用红线、不可逆操作、协议迁移或关键一致性风险"
    elif shared:
        level, reason = "cross-module", "多个模块或共享行为受影响"
    elif (len(data["pages"]) <= 1 and data["ui_scope"] != "design" and len(changes) == 1
          and changes <= ({"fix"} | MINOR if kind == "bug" else MINOR)):
        level, reason = "small", "独立可撤回的一处调整，无新增交互、规则或共享影响"
    else:
        level, reason = "local", "范围已限定在单一模块，需要核对局部规则与异常"
    route = {"policy_version": POLICY_VERSION, "coverage_version": requirement_plan.VERSION, "kind": kind,
             "facts": deepcopy(data),
             "modules": data["modules"].copy(), "pages": data["pages"].copy(),
             "existing_code": data["existing_code"], "ui_scope": data["ui_scope"],
             "red_lines": sorted(risk["applicable"]), "project_red_lines": sorted(risk.get("project", [])),
             "related": _related(data.get("related", [])), "reasons": []}
    if "performance" in changes:
        route["performance"] = _performance(data)
    elif "performance" in data:
        raise ValueError("登记性能测量条件时，changes 必须包含 performance")
    return _apply(route, level, reason)


def local_read_only(route):
    """只合并作者对相同原件的阅读。不得据此降级、授权或跳过独立评审。"""
    facts = (route or {}).get("facts", {})
    changes = set(facts.get("changes", []))
    risk = facts.get("risk_review", {})
    return bool(
        route and route.get("kind") == "requirement" and route.get("impact_level") in ("local", "high-risk")
        and facts.get("existing_code") is True and facts.get("ui_scope") == "none"
        and len(route.get("modules", [])) == 1 and route["modules"] == facts.get("modules")
        and facts.get("shared") is False and facts.get("reversible") is True and facts.get("unknowns") == []
        and not route.get("related") and "read" in changes and changes <= {"read", "feature", "api", "rule"}
        and risk.get("unknown") == [] and not route.get("project_red_lines")
        and set(route.get("red_lines", [])) <= {"R02", "R03"}
    )


def _apply(route, level, reason):
    defect = route["kind"] == "bug"
    profile = "defect" if defect else PROFILE[level]
    ui = route["ui_scope"]
    required = {"change": ["change.md"], "defect": ["bug.md"]}.get(profile, ["prd.md", "prd-review.md"])
    if route.get("coverage_version") and profile in ("brief", "full"):
        required.extend(requirement_coverage.FILES)
    omitted = {}
    if profile == "change":
        omitted["prd-review"] = "独立用例评审同时核对原话与变更单"
    if defect:
        omitted.update({"prd-review": "按原承诺与失败证据复验", "implementation": "按缺陷编号执行 fix"})
    if ui == "design":
        required.extend(["product-intent.json", "prototype/index.html", "prototype/prototype-brief.md"])
    else:
        why = "沿用既有界面并保留实测" if ui == "reuse" else "无用户界面"
        omitted.update({"prototype": why, "ux-design": why})
        if ui == "reuse":
            required.extend(["product-intent.json", "experience/page-contracts.json"])
        else:
            omitted["ux-review"] = why
    floor = max(route.get("minimum_tech_grade", "light"), FLOOR[level], key=GRADES.index)
    route.update(level=None if defect else level, impact_level=level, minimum_tech_grade=floor,
                 entry_profile=profile, required=required, omitted=omitted)
    if reason not in route["reasons"]:
        route["reasons"].append(reason)
    return route


def escalate(route, *, red_lines=(), modules=(), paths=(), concurrency=False, shared=False, unknown=False,
             impact_modules=None):
    """仅返回新的建议，调用方决定是否要求修订，保留已知红线及等级下限。"""
    result = deepcopy(route)
    result["red_lines"] = sorted(set(route["red_lines"]).union(red_lines))
    result["modules"] = list(dict.fromkeys([*route["modules"], *modules]))
    level, reason = change_scope.observed(paths, unknown=unknown, risk=result["red_lines"] or concurrency,
                                          shared=shared or len(result["modules"]) > 1, impact_modules=impact_modules)
    if level is None or LEVELS.index(level) <= LEVELS.index(route["impact_level"]):
        return result
    return _apply(result, level, reason)


def _related(items):
    if not isinstance(items, list):
        raise ValueError("related 须为关联事项列表")
    seen = set()
    for item in items:
        if not isinstance(item, dict) or item.keys() - {"source", "goal", "status", "requirement_id", "depends_on"}:
            raise ValueError("关联事项字段无效")
        source, goal = (_text(item.get(key), key) for key in ("source", "goal"))
        if item.get("status") not in ("pending", "linked"):
            raise ValueError("关联事项应标记 pending 或 linked")
        rid = item.get("requirement_id")
        if "requirement_id" in item or item["status"] == "linked":
            if not isinstance(rid, str) or not RID.fullmatch(rid):
                raise ValueError("关联事项的任务编号无效")
        if "depends_on" in item:
            _text(item["depends_on"], "depends_on")
        key = rid or (source, goal)
        if key in seen:
            raise ValueError("关联事项重复")
        seen.add(key)
    return deepcopy(items)


def _local(root, rel):
    try:
        return document_history.local(root, rel)
    except (document_history.HistoryError, OSError, RuntimeError) as exc:
        raise ValueError("来源路径越界或包含链接") from exc


def _basis(root, data, req, git, commit, *, preview):
    items = data.get("basis")
    if not items and preview:
        return []
    if not isinstance(items, list) or not items:
        raise ValueError("basis 至少提供一条可核实的来源")
    result = []
    for item in items:
        if not isinstance(item, dict) or item.keys() != {"source", "finding"}:
            raise ValueError("每条来源应包含 source 和 finding")
        _text(item["finding"], "finding")
        src = item["source"]
        if (not isinstance(src, str) or not src or any(c in src for c in "\\:*?[]\x00\n\r")
                or src.split("/")[0].casefold() in (".git", "workspace", ".volvra")):
            raise ValueError("source 必须是任务来源或项目内普通文件的相对路径")
        task = src.startswith("sources/")
        path = _local(req if task and req else root, src)
        record = {**item, "origin": "task" if task else "project"}
        if preview and (task and req is None or not path.is_file()):
            result.append(record)
            continue
        if (task and req is None) or not path.is_file() or not path.stat().st_size:
            raise ValueError(f"请核对非空来源 {src}")
        raw = path.read_bytes()
        if not task and isinstance(git, GitOps):
            if not commit:
                raise ValueError("请先核实项目来源的基准提交")
            committed = dict(git.small_text_files(commit, [src], 1024 * 1024)).get(src)
            if committed is None or committed.replace("\r\n", "\n") != raw.decode("utf-8-sig").replace("\r\n", "\n"):
                raise ValueError(f"项目来源与基准提交不符，请核对 {src}")
        result.append({**record, "sha256": hashlib.sha256(raw).hexdigest()})
    return result


def _build(root, data, req, git, *, preview=False):
    route = _route(data)
    if git is None and (root / ".git").exists():
        git = GitOps(root)
    commit = git.head_commit() if git and route["existing_code"] else None
    route["baseline_commit"] = commit
    route["basis"] = _basis(root, data, req, git, commit, preview=preview)
    return route


def build(root, data, *, req=None, git=None):
    return _build(root, data, req, git)


def recheck(root, route, *, req=None, git=None):
    """启动前核对来源。新工程可在准备和启动之间创建骨架。"""
    fresh = build(root, route["facts"], req=req, git=git)
    if route["baseline_commit"] != fresh["baseline_commit"] or route["basis"] != fresh["basis"]:
        raise ValueError("入口来源或基准提交已变化，请复核事实并修订")


def _candidate(root, rid, git):
    if not isinstance(rid, str) or not RID.fullmatch(rid):
        raise ValueError("请核对候选任务编号")
    path = _local(root, f"workspace/{rid}/flow/state.json")
    if not path.is_file():
        raise ValueError("当前工作区找不到候选任务，请核对版本或工作树")
    state = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(state, dict) or state.get("requirement_id") != rid:
        raise ValueError("候选编号与状态不符")
    status = state.get("status")
    if status in ("awaiting-decision", "aborted", "no-change"):
        return None
    if status not in ("preparing", "running", "paused"):
        raise ValueError("无法判断候选任务当前状态")
    branch = git.current_branch() if git else None
    if branch and branch.startswith("artifact/") and branch != f"artifact/{rid}":
        raise ValueError("工作树指向另一项交付，请核对编号和分支")
    return {"action": "continue", "requirement_id": rid, "status": status, "stage": state.get("stage")}


def _preview(root, item, req, git):
    data = deepcopy(item)
    if not isinstance(data, dict):
        raise ValueError("每项分流事实应为对象")
    if "candidate_id" in data:
        if "candidate_ids" in data:
            raise ValueError("不能同时指定单个候选编号和编号列表")
        data["candidate_ids"] = [data.pop("candidate_id")]
    candidates = data.pop("candidate_ids", [])
    if not isinstance(candidates, list) or len(candidates) > 1:
        raise ValueError("请按目标版本和验收范围区分候选任务")
    if candidates:
        rid = candidates[0]
        current = _candidate(root, rid, git)
        if current:
            return current
        linked = _related(data.get("related", []))
        if not any(row.get("requirement_id") == rid for row in linked):
            linked.append({"status": "linked", "source": rid, "requirement_id": rid,
                           "goal": "保留历史交付的验收记录"})
        data["related"] = linked
    route = _build(root, data, req, git, preview=True)
    missing = [b["source"] for b in route["basis"] if not b.get("sha256")]
    if not route["basis"]:
        missing.append("basis")
    return {"action": "new", "routing": route, "missing_sources": missing}


def triage(root, data, *, req=None, git=None):
    """只预览，不执行 next、写任务或接受跨事项的授权。"""
    if git is None and (root / ".git").exists():
        git = GitOps(root)

    def preview(item):
        try:
            return _preview(root, item, req, git)
        except (ValueError, OSError) as exc:
            return {"action": "investigate", "reason": str(exc)}

    if isinstance(data, dict) and "items" in data:
        items = data["items"]
        if set(data) != {"items"} or not isinstance(items, list) or not items:
            raise ValueError("混合输入应只包含非空 items 列表，各项分别说明事实")
        if len(items) > 1:
            return {"action": "split", "items": [preview(item) for item in items]}
        return preview(items[0])
    return preview(data)
