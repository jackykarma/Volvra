"""工作流只消费 kb.py 的命令结果与阶段清单，不加载知识库实现。"""

import hashlib
import json
import re
import subprocess
import sys

import case_library

RESULTS = ("used", "error", "missed", "unused")


def run(script, root, command, *args, input_text=None):
    try:
        proc = subprocess.run([sys.executable, str(script), "--root", str(root), command, *args], cwd=root,
                              input=input_text, stdin=subprocess.DEVNULL if input_text is None else None,
                              capture_output=True, encoding="utf-8", timeout=360)
        result = json.loads(proc.stdout)
        if isinstance(result, dict):
            if not proc.returncode or result.get("status") == "fallback":
                return result
            if command == "check-profile" and result.get("ok") is False:
                return result
    except (ValueError, OSError, subprocess.TimeoutExpired):
        pass
    return {"ok": False, "status": "fallback", "reason": "知识库辅助命令未完成，请核实后再使用结果"}


def baseline(script, root, state):
    if state.get("delivery_version") != 6 or not (root / ".git").exists():
        return
    state.pop("knowledge_baseline", None)
    if not state.get("knowledge_commit"):
        return
    result = run(script, root, "facts", "--commit", state["knowledge_commit"])
    facts = result.get("current_facts")
    if not facts:
        state.setdefault("warnings", []).append("无法复核画像基线，请从当前工程核对模块和版本。")
        return
    state["knowledge_baseline"] = facts
    if facts["changed"]:
        state.setdefault("warnings", []).append("已确认画像和工程存在差异。阶段包将附当前提交的目录、版本和变动路径。")


def dispatch(req, state, action, git):
    if state.get("delivery_version") != 6 or action.get("action") != "run-stage":
        return
    facts = state.get("knowledge_baseline")
    # 非质量阶段不展示质量人员的检索结果、用例资产和受限反馈。
    qa = action.get("owner") == "volvra-qa-owner"
    last = next((u for u in reversed(state.get("knowledge_usage", []))
                 if qa or not u.get("restricted")), {})
    action["knowledge_health"] = {
        "needs_refresh": not facts or facts["changed"] or last.get("needs_refresh", False),
        "instruction": "按阶段包的当前工程事实核对变动。未投递业务依据时从原需求、设计和源码核实，"
                       "记录待复核线索，保留原授权。工程观察不能直接生效为业务规则。"}
    if qa and action["stage"] in ("test-planning", "verification"):
        try:
            action["case_library"] = case_library.recommend(req, state, git, action["stage"])
        except (OSError, subprocess.TimeoutExpired, ValueError, TypeError, KeyError, AttributeError, RecursionError):
            action["case_library"] = {"mode": "full", "groups": [],
                                      "warning": "无法核对历史用例和改动范围，按完整风险范围规划与复核。"}


def archive(req, state, stage, receipt):
    if state.get("delivery_version") != 6:
        return
    try:
        case_library.archive(req, state, stage, receipt)
    except (OSError, subprocess.TimeoutExpired, ValueError, TypeError, KeyError, AttributeError, RecursionError) as exc:
        # 独立于正式质量台账，旧用例不得成为本轮的执行证据。
        state.setdefault("warnings", []).append(f"本次用例未写入项目用例库，请核对归档文件和用例元数据（{type(exc).__name__}）。")


def check(req, knowledge, manifest, state, receipt):
    stage = state["stage"]
    current = state.get("delivery_version") == 6
    if current and stage == "test-planning" and receipt.get("verdict") == "pass":
        try:
            case_library.metadata(receipt.get("case_assets", {}), state.get("evidence", {}).get("plan", {}))
        except ValueError as exc:
            return [str(exc)]
    facts = manifest.get("current_facts", {})
    if current and (not isinstance(facts, dict) or facts and facts.get("code_commit") != manifest.get("code_commit")):
        return ["当前工程观察与投递代码提交不符"]
    if manifest.get("knowledge_commit") != knowledge["commit"]:
        return [f"上下文包的知识库版本与需求固定的版本 {knowledge['commit'][:7]} 不一致"]
    if manifest.get("missing_required"):
        return ["缺少必需知识，补齐依据或调整字符预算后重新组装"]
    if "knowledge_usage" in state or "schema" in manifest:
        required = {"schema": 2, "requirement_id": state["requirement_id"], "stage": stage,
                    "domains": knowledge["domains"], "include_restricted": knowledge["include_restricted"]}
        if any(manifest.get(k) != v for k, v in required.items()):
            return ["上下文包的阶段、领域或可见范围不一致"]
        if knowledge["code_commit"] and not str(manifest.get("code_commit")).startswith(knowledge["code_commit"]):
            return ["上下文包的代码提交与当前构建不一致"]
        if not isinstance(manifest.get("omitted"), list) or not isinstance(manifest.get("missing_required"), list):
            return ["上下文包缺少预算和必需知识清单"]
        path = req / knowledge["context"]
        if not path.is_file() or manifest.get("sha256") != hashlib.sha256(path.read_bytes()).hexdigest():
            return ["上下文包正文缺失或与投递清单不一致"]
    items = manifest.get("delivered", [])
    if not isinstance(items, list) or not all(isinstance(item, dict) and isinstance(item.get("id"), str)
                                              for item in items):
        return ["上下文包 delivered 格式错误"]
    ids = {item["id"] for item in items}
    feedback = receipt.get("knowledge_feedback", [])
    if not isinstance(feedback, list):
        return ["knowledge_feedback 应为列表"]
    seen = set()
    for item in feedback:
        if (not isinstance(item, dict) or item.get("result") not in RESULTS
                or not isinstance(item.get("id"), str) or not re.fullmatch(r"KB-[a-z]+-\d{4}", item["id"])
                or not isinstance(item.get("reason"), str) or not item["reason"].strip()):
            return ["knowledge_feedback 需要知识编号 id、result 和非空 reason"]
        eid = item["id"]
        if eid in seen or (eid in ids) == (item["result"] == "missed"):
            return ["知识反馈重复或与实际投递不一致，missed 只能指未投递项"]
        seen.add(eid)
    critical = {item["id"] for item in items if item.get("required")}
    needs_review = any(row["result"] == "error" and row["id"] in critical for row in feedback)
    if "knowledge_usage" in state or feedback:
        # 原因和受限编号只留在原始回执，统计与非质量任务不读取受限条目的正文。
        records = state.setdefault("knowledge_usage", [])
        records.append({"stage": stage, "revision": state.get("revision", 0), "attempt": receipt["attempt"],
                        "knowledge_commit": knowledge["commit"],
                        "restricted": knowledge["include_restricted"], "delivered": len(items),
                        "needs_review": needs_review,
                        "omitted": len(manifest.get("omitted", [])), "archive": manifest.get("archive"),
                        "feedback": [{"id": item["id"], "result": item["result"]} for item in feedback]})
        if current:
            # 缺少业务依据需要主动查证，不构成人工暂停；必需知识明确错误仍按原规则处理。
            records[-1].update(needs_refresh=not items or not facts or facts.get("changed", False)
                               or any(row.get("possibly_stale") for row in items),
                               observed_commit=facts.get("code_commit"))
    return []


def summary(state):
    records = state.get("knowledge_usage", [])
    feedback = [item for record in records for item in record["feedback"]]
    return {"packs": len(records), "delivered": sum(r["delivered"] for r in records),
            "omitted": sum(r["omitted"] for r in records),
            **{key: sum(item["result"] == key for item in feedback) for key in RESULTS}}


def capture(state):
    """交接可见编号和统计。受限反馈按原阶段交给质量负责人复核。"""
    data = {"summary": summary(state), "feedback": [
        {"stage": row["stage"], "revision": row["revision"], "attempt": row["attempt"], **item}
        for row in state.get("knowledge_usage", []) if not row["restricted"] for item in row["feedback"]
    ]}
    if state.get("delivery_version") == 6:
        data["refresh"] = [{"stage": item["stage"], "code_commit": item.get("observed_commit")}
                           for item in state.get("knowledge_usage", [])
                           if item.get("needs_refresh") and not item["restricted"]]
    return data
