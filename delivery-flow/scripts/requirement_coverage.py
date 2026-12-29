"""需求准备的只读门禁。next 提供独立任务输入，预检和启动均从原件重新核对。"""
import hashlib
import re

import change_scope
import document_history
import motion_checks
import page_fidelity
import performance_gate
import product_records
import evidence_files
import quality_gates
import receipt_protocol
import requirement_plan as plan


GUIDE = "docs/design/requirement-coverage.md"
CHALLENGE = "flow/review/requirement-challenge.json"
MATRIX = "requirement-coverage.json"
REVIEW = "flow/review/requirement-completeness.json"
INTENT = "flow/review/原意清单.md"
FILES = (CHALLENGE, product_records.CLARIFICATION, MATRIX, REVIEW, INTENT)
DIMENSIONS = ("目标", "范围", "前提", "规则", "异常", "术语与状态", "冲突", "AI 能力")
EXCEPTIONS = ("空数据", "加载失败", "无权限", "重复提交", "中途退出", "并发修改", "数据超限", "外部服务不可用", "用户撤销")
NFR = ("性能", "数据安全与完整性", "隐私保护", "信息安全", "合规性", "可靠性", "可用性", "兼容性", "无障碍",
       "资源消耗", "容量与负载", "容灾与恢复", "可观测性", "可扩展性", "可维护性", "国际化与本地化", "AI 输出质量")
CHECKS = DIMENSIONS + EXCEPTIONS + NFR
RED_LINES = {"R01": "数据安全与完整性", "R02": "隐私保护", "R03": "信息安全", "R04": "合规性", "R07": "资源消耗"}
SCENARIO = ("given", "when", "then", "forbidden", "boundary", "exception", "method", "environment")


def supported(route):
    version = route.get("coverage_version")
    return type(version) is int and version in (1, plan.VERSION)


def enabled(route):
    return supported(route) and route["entry_profile"] in ("brief", "full")


def _text(value, label):
    if (not quality_gates.meaningful(value) or value != value.strip() or "\n" in value
            or value in ("无", "同上", "略", "待确认", "不适用", "通过", "尽量快", "加载要快")):
        raise ValueError(f"{label} 须写明具体内容")
    return value


def _keys(obj, keys, name):
    if not isinstance(obj, dict):
        raise ValueError(f"{name} 须为对象")
    diff = set(obj) ^ set(keys)
    if diff:
        raise ValueError(f"{name} 缺少或多出字段：{'、'.join(sorted(diff))}")


def _refs(values, allowed, name):
    if (not isinstance(values, list) or not values or not all(isinstance(v, str) for v in values)
            or len(set(values)) != len(values) or set(values) - set(allowed)):
        raise ValueError(f"{name} 需要非空、无重复且有效的编号列表")
    return set(values)


def _file(req, name):
    path = document_history.local(req, name)
    if not path.is_file() or not path.stat().st_size:
        raise ValueError(f"缺少或空白的 {name}")
    return path


def _read(req, name, hashes):
    raw = _file(req, name).read_bytes()
    if hashes is not None:
        hashes[name] = hashlib.sha256(raw).hexdigest()
    return raw


def _document(req, name, hashes):
    return _read(req, name, hashes).decode("utf-8-sig").replace("\r\n", "\n").replace("\r", "\n")


def _load(req, name, revision, hashes):
    data = receipt_protocol.parse(_read(req, name, hashes))
    if not isinstance(data, dict) or type(data.get("revision")) is not int or data["revision"] != revision:
        raise ValueError(f"{name} 须对应需求修订 {revision}")
    return data


def _independent(report, others):
    reviewer = _text(report.get("reviewer"), "reviewer")
    if report.get("isolation") != "isolated" or reviewer in others:
        raise ValueError("须由不同的隔离会话独立执行，核对 reviewer 和 isolation")
    return reviewer


def _challenge(data, sources, digest):
    _keys(data, ("revision", "reviewer", "isolation", "source_sha256", "intents", "questions"), CHALLENGE)
    _independent(data, ())
    if data["source_sha256"] != digest:
        raise ValueError("独立挑战与本轮原件不符，请按 source_sha256 重新挑战")
    for group, prefix in (("intents", "I"), ("questions", "D")):
        rows = data[group]
        if not isinstance(rows, dict) or not rows or any(not re.fullmatch(prefix + r"-\d+", k) for k in rows):
            raise ValueError(f"{group} 须列出 {prefix}-01 等编号及内容")
    seen = set()
    for key, intent in data["intents"].items():
        _keys(intent, ("source", "text"), key)
        seen.add(_text(intent["source"], key))
        _text(intent["text"], key)
    if seen != set(sources):
        raise ValueError("独立原意与本轮来源不一致：" + "、".join(sorted(seen ^ set(sources))))
    for key, question in data["questions"].items():
        _keys(question, ("intent", "scenario", "question", "risk"), key)
        if _text(question["intent"], key) not in data["intents"]:
            raise ValueError(f"{key} 未关联有效原意")
        _text(question["scenario"], key)
        _text(question["question"], key)
        _text(question["risk"], key)


def _items(text, *, grouped=False):
    """沿用现有问答表校验；此时还没有 PRD，引用在出稿后单独核对。"""
    errors = product_records.clarification_errors(text, None, None, True)
    if errors:
        raise ValueError("、".join(errors))
    for row in product_records.table(text, 2):
        if not re.fullmatch(r"Q-\d+", row[0]):
            raise ValueError("问答请使用 Q-01 等编号")
        if grouped and (len(row) != 6 or row[3] in ("待回答", "待回复", "待答复", "未答", "未答复", "未回答", "未回复", "待填", "-", "—")):
            raise ValueError(f"{row[0]} 须单列实际答复，漏答的澄清项保留待问状态")
    pending = {}
    for row in product_records.table(text, 3):
        if len(row) != 6 or row[0] in pending or row[5] != "否":
            raise ValueError("挂起项须逐项注明负责人、决定时点和不阻塞开工的结论")
        for value in row[1:5]:
            _text(value, row[0])
        pending[row[0]] = row
    items = {}
    for row in product_records.table(text, 1):
        if len(row) != 6 or not re.fullmatch(r"C-\d+", row[0]):
            raise ValueError("澄清项应为 C-01 等编号及六列内容")
        if row[3] == "已替代":
            continue
        for value in (row[1], row[2], row[5]):
            _text(value, row[0])
        if row[3] != "不适用":
            _text(row[4], row[0])
        items[row[0]] = row[3]
    if set(pending) != {k for k, v in items.items() if v == "挂起"}:
        raise ValueError("澄清清单与挂起事项编号不一致")
    return items


def _matrix(data, challenge, text, route):
    fields = {"revision", "author", "intents", "questions", "checks", "assumptions", "criteria"}
    if route.get("coverage_version") == plan.VERSION and "dependencies" in data:
        fields.add("dependencies")
    _keys(data, fields, MATRIX)
    if _text(data["author"], "author") == challenge["reviewer"]:
        raise ValueError("独立挑战者不能兼任作者")
    items = _items(text, grouped=route.get("coverage_version") == plan.VERSION)
    commitments = {key for key, status in items.items() if status in ("已明确", "AI 假设")}
    linked = set()
    for group in ("intents", "questions"):
        _keys(data[group], challenge[group], group)
        for key, refs in data[group].items():
            linked.update(_refs(refs, items, key))
    if set(items) - linked:
        raise ValueError("澄清项缺少原意或问题来源：" + "、".join(sorted(set(items) - linked)))
    assumptions = data["assumptions"]
    _keys(assumptions, [k for k, v in items.items() if v == "AI 假设"], "AI 假设")
    for key, assumption in assumptions.items():
        _keys(assumption, ("risk", "verify"), key)
        for value in assumption.values():
            _text(value, key)
    required = {"目标", "范围", "规则"}
    required.update(RED_LINES[r] for r in route["red_lines"] if r in RED_LINES)
    if "performance" in route:
        required.add("性能")
    checks = data["checks"]
    _keys(checks, CHECKS, "澄清覆盖检查")
    if isinstance(checks["AI 能力"], list):
        required.add("AI 输出质量")
    if any(isinstance(checks[k], list) for k in EXCEPTIONS):
        required.add("异常")
    assessed = set()
    for key, refs in checks.items():
        if isinstance(refs, dict) and key not in required:
            _keys(refs, ("excluded",), key)
            _text(refs["excluded"], key)
        else:
            assessed.update(_refs(refs, commitments, key))
    if commitments - assessed:
        raise ValueError("承诺未纳入适用性检查：" + "、".join(sorted(commitments - assessed)))
    criteria = data["criteria"]
    if not isinstance(criteria, dict) or not criteria:
        raise ValueError("请逐项编写验收标准 criteria")
    covered, measured = set(), set()
    for key, row in criteria.items():
        if not quality_gates.CLAUSE_PATTERN.fullmatch(key) or not isinstance(row, dict):
            raise ValueError(f"验收条款应使用三段编号和对象：{key}")
        fields = {"items", "blocking", *SCENARIO}
        if "performance" in row:
            fields.add("performance")
        _keys(row, fields, key)
        refs = _refs(row["items"], commitments, key)
        covered.update(refs)
        for name in SCENARIO:
            _text(row[name], f"{key}.{name}")
        if type(row["blocking"]) is not bool or row["then"] == row["forbidden"]:
            raise ValueError(f"{key} 须明确是否必验，且正反结果不能相同")
        if "performance" in row:
            if "performance" not in route:
                raise ValueError("发现性能目标，请修订分流并登记 performance")
            performance_gate.validate_spec(key, row["performance"])
            if not row["blocking"] or not refs.intersection(checks["性能"]):
                raise ValueError(f"{key} 性能条款须关联性能澄清项并列为必验")
            measured.update(refs)
    if commitments - covered:
        raise ValueError("缺少验收标准：" + "、".join(sorted(commitments - covered)))
    if not any(row["blocking"] for row in criteria.values()):
        raise ValueError("至少一项核心承诺应为必验")
    if isinstance(checks["性能"], list) and set(checks["性能"]) - measured:
        raise ValueError("性能承诺缺少量化验收条件，请核对分流 performance 及验收条款")
    if "dependencies" in data:
        _keys(data["dependencies"], criteria, "条款依赖")
        for key, refs in data["dependencies"].items():
            if refs != []:
                _refs(refs, criteria.keys() - {key}, f"{key} 条款依赖")
    return criteria, list(items)


def _review(report, challenge, matrix, task):
    if report.get("coverage_sha256") != task["coverage_sha256"]:
        raise ValueError("完整性评审已过期，须复核最新澄清与验收标准")
    fields = {"revision", "reviewer", "isolation", "coverage_sha256", "checked",
              "counterexample", "issues", "verdict"}
    if task.get("strategy") == "simple" and "intent_sha256" in report:
        fields.add("intent_sha256")
        if not re.fullmatch("[a-f0-9]{64}", _text(report["intent_sha256"], "intent_sha256")):
            raise ValueError("合并评审须先封存原意，再登记 intent_sha256")
    expected = task["checks_required"]
    if "base_sha256" in report:
        scope = task.get("review_scope", {})
        if scope.get("mode") != "incremental" or report["base_sha256"] != scope["base_sha256"]:
            raise ValueError("增量依据缺失或发生变化，请按 checks_required 重新全量独立评审")
        fields.add("base_sha256")
        expected = scope["required"]
    _keys(report, fields, REVIEW)
    _independent(report, (challenge["reviewer"], matrix["author"]))
    if report["verdict"] != "pass" or report["issues"] != []:
        raise ValueError("完整性评审未通过，按 issues 补问、修订并独立复核")
    if _refs(report["checked"], expected, "checked") != set(expected):
        raise ValueError("独立复核遗漏原意、问题、澄清项或验收条款")
    _text(report["counterexample"], "独立评审反例")


def _review_scope(req, route, task, report, challenge, text, matrix, verified):
    """只从一次通过的全量评审推导本轮复核范围。没有可靠依据时回到全量。"""
    if (not plan.eligible(task, matrix) or report.get("verdict") != "pass" or report.get("issues") != []
            or (report.get("coverage_sha256") == task["coverage_sha256"] and "base_sha256" not in report)):
        return
    try:
        key = report.get("base_sha256") or change_scope.digest(report)
        path = plan.base_path(key)
        raw = _read(req, path, None)
        old, prior = plan.prior(raw, key, challenge, text, matrix)
        if type(prior.get("revision")) is not int or prior["revision"] != task["revision"]:
            return
        _matrix(old, challenge, text, route)
        # 旧摘要已由 prior 用本轮材料重新计算。旧报告必须覆盖全部编号且不得引用上一份增量。
        _review(prior, challenge, old, {**task, "coverage_sha256": prior["coverage_sha256"]})
        delta = plan.affected(challenge, matrix, old, ("前提", "术语与状态", "冲突", *EXCEPTIONS, *NFR))
        if delta:
            changed, seen = delta
            if verified is not None:
                verified[path] = hashlib.sha256(raw).hexdigest()
            task["review_scope"] = {"mode": "incremental", "base_sha256": key, "base_path": path,
                                    "base_reviewer": prior["reviewer"],
                                    "changed": changed, "required": [i for i in task["checks_required"] if i in seen]}
            task["inputs"].append(path)
    except (ValueError, OSError, document_history.HistoryError):
        return


def assertions(text, profile):
    """只取验收段行首的有效声明。句中的版本号或引用不产生新条款。"""
    title = r"9[.、][ \t]*验收要点" if profile == "full" else "验收要点"
    parts = re.split(rf"^##[ \t]+{title}[ \t]*$", text, flags=re.M)
    if len(parts) != 2:
        raise ValueError("请填写唯一的验收要点章节，完整规格放在第 9 节")
    body = re.split(r"^#{1,2}[ \t]", parts[1], maxsplit=1, flags=re.M)[0]
    rows = {}
    for line in body.splitlines():
        if not line.strip():
            continue
        match = re.match(r"^\s*-\s+(\d+\.\d+\.\d+)(?![\d.])", line)
        if not match:
            raise ValueError(f"验收要点须写三段编号、预期和澄清引用：{line}")
        if product_records.RETIRED_CLAUSE.match(line, match.end()):
            continue
        key = match[1]
        tail = line[match.end():]
        if key in rows or not tail.startswith((" ", "\t")) or not tail.strip():
            raise ValueError(f"验收条款 {key} 重复或缺少具体断言")
        rows[key] = tail.strip()
    return rows


def _prd(text, profile, criteria):
    rows = assertions(text, profile)
    _keys(rows, criteria, "验收要点")
    for key, assertion in rows.items():
        refs = product_records.LINK.findall(assertion)
        if (product_records.LINK.sub("", assertion).strip() != criteria[key]["then"]
                or sorted(refs) != sorted(criteria[key]["items"])):
            raise ValueError(f"验收条款 {key} 与独立评审的预期结果或澄清引用不一致")
    # 只检查条款声明，避免将系统版本、设备型号等三段数字当作承诺。
    for line in text.splitlines():
        match = re.match(r"^\s*(?:(?:[-*+]|\|)\s+|#{3,6}\s+)?(?:\*\*)?(\d+\.\d+\.\d+)(?=\s|[：:*|]|$)", line)
        if match and match[1] not in rows and not product_records.RETIRED_CLAUSE.match(line, match.end(1)):
            raise ValueError(f"PRD 正文条款 {match[1]} 未纳入验收")


def _attachments(req, route):
    names = [p for p in route["required"] if p.startswith("prototype/") or p == page_fidelity.INTENT]
    if route.get("coverage_version") == plan.VERSION and route["ui_scope"] == "reuse":
        names.append(page_fidelity.CONTRACT)
        pages = receipt_protocol.read_receipt(_file(req, page_fidelity.CONTRACT))
        _keys(pages, route["pages"], page_fidelity.CONTRACT)
        for key, spec in pages.items():
            if not isinstance(spec, dict):
                raise ValueError(f"须先补齐 {key} 的页面约定")
            if "reference" in spec:
                ref = _text(spec["reference"], key)
                if not ref.startswith("experience/references/"):
                    raise ValueError(f"{key} 对照截图须放在 experience/references/ 下")
                names.append(ref)
            if spec.get("motion_ids"):
                names.append(motion_checks.SPEC)
    return {p: evidence_files.digest(_file(req, p)) for p in dict.fromkeys(names)}


def inspect(req, route, revision, sources, *, verified=None):
    """只派到首个缺口。摘要由脚本提供，评审者只读当步 inputs。"""
    optimized = route.get("coverage_version") == plan.VERSION
    originals = sorted(set(sources) | {s["source"] for s in route["basis"]})
    task = {"step": "challenge", "guide": GUIDE, "revision": revision, "isolation": True,
            "skill": "volvra-requirement-challenge", "inputs": originals}
    if optimized:
        task.update(strategy=plan.strategy(route), parallel=plan.parallel(route))
    try:
        hashes = {p: evidence_files.digest(_file(req, p)) for p in sources}
        if verified is not None:
            verified.update(hashes)
        # 无状态预检到直接启动之间也不能换掉风险、影响范围或基准提交。
        task["source_sha256"] = change_scope.digest([revision, route if optimized else route["basis"], hashes])
        challenge = _load(req, CHALLENGE, revision, verified)
        _challenge(challenge, task["inputs"], task["source_sha256"])
        task.pop("parallel", None)
        task.update(step="clarify", isolation=False, skill="volvra-requirement-clarification",
                    inputs=[*task["inputs"], CHALLENGE], checks=list(CHECKS))
        text = _document(req, product_records.CLARIFICATION, verified)
        matrix = _load(req, MATRIX, revision, verified)
        criteria, items = _matrix(matrix, challenge, text, route)
        task.update(step="review", isolation=True, skill="volvra-requirement-completeness-review",
                    inputs=[*task["inputs"], product_records.CLARIFICATION, MATRIX],
                    checks_required=[*challenge["intents"], *challenge["questions"], *items, *criteria],
                    coverage_sha256=change_scope.digest([challenge, text, matrix]))
        if optimized:
            task.update(strategy=plan.strategy(route, matrix), review_scope={"mode": "full"})
            if task["strategy"] == "simple":
                task["seal_inputs"] = originals
                if (req / INTENT).is_file():
                    sealed = _file(req, INTENT).read_text(encoding="utf-8-sig")
                    if quality_gates.meaningful(sealed) and sealed.strip() not in ("无", "待确认"):
                        task["intent_sha256"] = change_scope.digest([task["source_sha256"], sealed])
        report = _load(req, REVIEW, revision, verified)
        if (report.get("coverage_sha256") == task["coverage_sha256"]
                and (report.get("verdict") == "fail" or report.get("issues"))):
            task.update(step="clarify", isolation=False, skill="volvra-requirement-clarification",
                        inputs=[*task["inputs"], REVIEW])
            raise ValueError("完整性评审打回，按 issues 补问、修订并独立复核")
        if optimized:
            _review_scope(req, route, task, report, challenge, text, matrix, verified)
        _review(report, challenge, matrix, task)
        if plan.eligible(task, matrix) and "base_sha256" not in report:
            task["snapshot_sha256"] = change_scope.digest(report)
        task.update(step="prd", isolation=False, skill="volvra-prd-writing", inputs=[*task["inputs"], REVIEW])
        if optimized:
            task["acceptance_lines"] = plan.acceptance_lines(criteria)
        prd = _document(req, "prd.md", verified)
        _prd(prd, route["entry_profile"], criteria)
        attachments = _attachments(req, route)
        if verified is not None:
            verified.update(attachments)
        # 首轮先交原件。评审者封存原意后，总控才可提供第二批输入。
        author_inputs = task["inputs"]
        task.pop("acceptance_lines", None)
        task.update(skill="volvra-prd-review", isolation=True, inputs=originals)
        intent = _document(req, INTENT, verified)
        if not quality_gates.meaningful(intent) or intent.strip() in ("无", "待确认"):
            raise ValueError("独立 PRD 评审须先封存原意清单")
        task.update(prd_sha256=change_scope.digest([report, prd, intent, attachments]),
                    review_inputs=[INTENT, MATRIX, product_records.CLARIFICATION, "prd.md", *attachments])
        name = product_records.REVIEW
        if not (req / name).is_file() and (req / product_records.ALIASES[name]).is_file():
            name = product_records.ALIASES[name]
        if (task.get("intent_sha256") and report.get("intent_sha256") == task["intent_sha256"]
                and task["intent_sha256"] == change_scope.digest([task["source_sha256"], intent])):
            task["resume_reviewer"] = report["reviewer"]
        reviews = _document(req, name, verified)
        current = product_records.latest_review(reviews)
        if optimized:
            if re.search(rf"^(?:-[ \t]*)?需求修订[：:][ \t]*{revision}[ \t]*$", reviews, re.M):
                task["review_inputs"].append(name)
            plan.check_reviewer(task, reviews, current, name, matrix["author"], challenge["reviewer"], report["reviewer"])
        fields = quality_gates.fields(current, ("需求修订", "隔离情况", "覆盖核对", "结论"), name)
        isolated = re.fullmatch(r"已隔离(?:作者上下文)?(?:（[^）]+）|\([^)]+\))?", fields["隔离情况"])
        if fields["需求修订"] != str(revision) or not isolated or fields["覆盖核对"] != task["prd_sha256"]:
            raise ValueError("请独立评审当前 PRD，核对需求修订、隔离情况、覆盖核对摘要和结论")
        if fields["结论"] == "不可交付":
            task.update(skill="volvra-prd-writing", isolation=False,
                        inputs=[*author_inputs, "prd.md", *attachments, name])
            if optimized:
                task.pop("resume_reviewer", None)
                task["acceptance_lines"] = plan.acceptance_lines(criteria)
            raise ValueError("PRD 评审打回，按本轮问题修订。承诺变化时先退回澄清，再独立复核")
        if fields["结论"] not in ("可交付", "修改后交付"):
            raise ValueError("请核对本轮 PRD 评审结论")
        task.update(step="ready", skill=None, isolation=False)
        if "dependencies" in matrix:
            task["dependencies"] = matrix["dependencies"]
        return task, criteria
    except (ValueError, OSError, document_history.HistoryError) as exc:
        task["reason"] = str(exc)
        return task, None
