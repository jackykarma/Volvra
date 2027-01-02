"""根据已登记的风险安排澄清。增量提示只缩小人工复核范围，不能免除入口校验。"""
import json
import re
from collections import defaultdict

import change_scope
import document_history
import product_records
import quality_gates
import receipt_protocol
from evidence_files import temporary_directory


VERSION = 2
RISK_CHANGES = {"migration", "protocol", "consistency", "irreversible", "performance", "concurrency", "write"}
RISK_CHECKS = ("AI 能力", "AI 输出质量", "隐私保护", "信息安全", "合规性", "数据安全与完整性")


def strategy(route, matrix=None):
    facts = route["facts"]
    changes = set(facts["changes"])
    if (route["impact_level"] == "high-risk" or route["red_lines"] or route["project_red_lines"]
            or not facts["reversible"] or changes & RISK_CHANGES or "performance" in route
            or matrix and any(isinstance(matrix["checks"][key], list) for key in RISK_CHECKS)):
        return "high-risk"
    if route["entry_profile"] == "full":
        return "complex"
    if (route["impact_level"] == "local" and route["existing_code"] and len(route["modules"]) == 1
            and route["ui_scope"] != "design" and len(route["pages"]) <= 1 and not route["related"]
            and changes <= {"copy", "resource", "rule"} and not (matrix and matrix["assumptions"])):
        return "simple"
    return "standard"


def parallel(route):
    """四个视角共用原件，只有挑战者独立交文件。"""
    analysis = {"skill": "volvra-requirement-analysis", "isolation": False, "output": "findings"}
    work = [dict(analysis, focus="analysis")]
    if route["existing_code"]:
        work.append({"skill": "volvra-impact-analysis", "isolation": False, "output": "findings"})
    work.append(dict(analysis, focus="nonfunctional"))
    work.append({"skill": "volvra-requirement-challenge", "isolation": True, "output": "challenge"})
    return work


def check_reviewer(task, reviews, current, name, author, challenger, reviewer):
    """同一位独立评审者只能在先封存原意的简单需求首轮续审。"""
    rounds = product_records.ROUND.split(reviews)
    revision = str(task["revision"])
    earlier = set()
    for section in rounds[:-1]:
        earlier.update(re.findall(r"^(?:-[ \t]*)?评审者[：:][ \t]*(.+?)\s*$", section, re.M))
        if re.search(rf"^(?:-[ \t]*)?需求修订[：:][ \t]*{revision}[ \t]*$", section, re.M):
            task.pop("resume_reviewer", None)
    data = quality_gates.fields(current, ("需求修订", "覆盖核对", "评审者"), name)
    if data["需求修订"] == revision and data["覆盖核对"] != task["prd_sha256"]:
        task.pop("resume_reviewer", None)
    actor = data["评审者"]
    reviewers = {reviewer, task["review_scope"].get("base_reviewer")}
    if (actor in (author, challenger, "无", "待确认") or actor in earlier
            or actor in reviewers and actor != task.get("resume_reviewer")):
        raise ValueError("本轮 PRD 评审者须独立。只有派发的 resume_reviewer 可以续审首稿")


def acceptance_lines(criteria):
    return [f"- {key} {row['then']} " + "".join(f"〔澄清 {ref}〕" for ref in row["items"])
            for key, row in criteria.items()]


def eligible(task, matrix):
    return task.get("strategy") in ("simple", "standard") and "dependencies" in matrix


def base_path(key):
    if not isinstance(key, str) or not re.fullmatch(r"[0-9a-f]{64}", key):
        raise ValueError("增量评审缺少有效的 base_sha256")
    return f"flow/review/bases/{key}.json"


def remember(req, key, matrix_path, report_path):
    """只供 next 调用。按已通过的完整评审摘要留存对照件，不存用户答复和来源原文。"""
    path = document_history.local(req, base_path(key))
    if path.is_file():
        return
    matrix = receipt_protocol.read_receipt(document_history.local(req, matrix_path))
    report = receipt_protocol.read_receipt(document_history.local(req, report_path))
    if (not isinstance(matrix, dict) or not isinstance(matrix.get("criteria"), dict)
            or change_scope.digest(report) != key):
        raise ValueError("本轮评审已变，请重读 next")
    path.parent.mkdir(parents=True, exist_ok=True)
    with temporary_directory(path.parent) as folder:
        pending = folder / path.name
        pending.write_text(json.dumps({"criteria": matrix["criteria"], "report": report},
                                      ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        pending.replace(path)


def prior(raw, key, challenge, text, matrix):
    """用本轮原件、挑战、清单和矩阵非条款字段重算旧摘要，任一不同都不允许复用。"""
    record = receipt_protocol.parse(raw)
    if (not isinstance(record, dict) or set(record) != {"criteria", "report"}
            or not isinstance(record["report"], dict) or not isinstance(record["criteria"], dict)
            or change_scope.digest(record["report"]) != key or "base_sha256" in record["report"]):
        raise ValueError("对照件与完整评审不一致")
    original = {**matrix, "criteria": record["criteria"]}
    digest = change_scope.digest([challenge, text, original])
    if digest != record["report"].get("coverage_sha256"):
        raise ValueError("原件、澄清、适用性或条款依赖改变")
    return original, record["report"]


def affected(challenge, matrix, original, coupled_checks):
    """双向传递显式依赖、共用的依据、异常、质量约束和正文中的条款引用。"""
    criteria = matrix["criteria"]
    prior_rows = original["criteria"]
    if criteria.keys() != prior_rows.keys():
        return None
    graph = defaultdict(set)

    def link(key, refs):
        for ref in refs:
            graph[key].add(ref)
            graph[ref].add(key)

    changed = []
    for key, row in criteria.items():
        old = prior_rows[key]
        if row["items"] != old["items"] or row["blocking"] != old["blocking"]:
            return None
        if row != old:
            changed.append(key)
        link(key, row["items"])
        link(key, matrix["dependencies"][key])
        for version in (old, row):
            for value in version.values():
                if isinstance(value, str):
                    link(key, set(quality_gates.CLAUSE_PATTERN.findall(value)).intersection(criteria))
    if not changed:
        return None
    for group in ("intents", "questions"):
        for key, refs in matrix[group].items():
            link(key, refs)
    for key, question in challenge["questions"].items():
        link(key, [question["intent"]])
    for key in coupled_checks:
        refs = matrix["checks"][key]
        if isinstance(refs, list):
            link(key, refs)
    seen, pending = set(changed), changed.copy()
    while pending:
        related = graph[pending.pop()] - seen
        pending.extend(related)
        seen.update(related)
    if seen.issuperset(criteria):
        return None
    return changed, seen
