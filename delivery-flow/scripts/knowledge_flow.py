"""工作流只消费 kb.py 的命令结果与阶段清单，不加载知识库实现。"""

import hashlib
import json
import re
import subprocess
import sys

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


def check(req, knowledge, manifest, state, receipt):
    stage = state["stage"]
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
    return []


def summary(state):
    records = state.get("knowledge_usage", [])
    feedback = [item for record in records for item in record["feedback"]]
    return {"packs": len(records), "delivered": sum(r["delivered"] for r in records),
            "omitted": sum(r["omitted"] for r in records),
            **{key: sum(item["result"] == key for item in feedback) for key in RESULTS}}


def capture(state):
    """交接可见编号和统计。受限反馈按原阶段交给质量负责人复核。"""
    return {"summary": summary(state), "feedback": [
        {"stage": row["stage"], "revision": row["revision"], "attempt": row["attempt"], **item}
        for row in state.get("knowledge_usage", []) if not row["restricted"] for item in row["feedback"]
    ]}
