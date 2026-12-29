"""只读核对历史工作区与 6.0 本机用例库，返回可导入的定义。"""
import json
import re

import change_scope


STAGES = ("release-gate", "verification", "test-case-review")
PLAN = "quality/test-cases.md"
FIELDS = ("schema", "requirement_id", "revision", "stage", "plan_sha256", "base", "build", "impact_map")
LIST_FIELDS = ("clauses", "tags", "requires", "red_lines", "decisions", "motion_ids")
ASSETS = ("features", "environment", "scripts", "fixtures", "restricted")
INVALID = (OSError, ValueError, KeyError, TypeError, IndexError, AttributeError, RuntimeError, OverflowError)


class _Rejected(ValueError):
    """只有由导入器生成的说明可出现在警告里，避免带出历史原文。"""


def _entries(directory, warnings):
    if directory is None:
        return []
    try:
        directory = directory.absolute()
        if directory.is_symlink() or directory.resolve() != directory:
            raise _Rejected("目录含链接")
        return sorted(directory.iterdir(), key=lambda p: p.name)
    except FileNotFoundError:
        return []
    except (OSError, ValueError, RuntimeError):
        warnings.append(f"无法核对历史用例目录 {directory.name}，已跳过。")
        return []


def _source(data):
    rid, revision = data["requirement_id"], data["revision"]
    if not re.fullmatch(r"[A-Za-z0-9-]+", rid) or type(revision) is not int or revision < 0:
        raise _Rejected("需求编号或修订无效")
    return rid, revision


def _review_stage(state, plan):
    completed = state.get("completed")
    if not isinstance(completed, list) or "test-case-review" not in completed:
        raise _Rejected("缺少已通过的用例评审")
    # 新版有文档登记时，还要防止把前一修订的评审、或重新规划前的评审用于当前文件。
    if "documents" in state:
        records = [r for r in state["documents"]["records"] if r["revision"] == state["revision"]
                   and r["stage"] in ("test-planning", "test-case-review")]
        planning = next((r for r in reversed(records) if r["stage"] == "test-planning"), None)
        if (not planning or planning["result"] != "pass" or planning["files"][PLAN] != plan["sha256"]
                or records[-1]["stage"] != "test-case-review" or records[-1]["result"] != "pass"):
            raise _Rejected("本修订的规划与评审记录不匹配")
    return next(stage for stage in STAGES if stage in completed)


def _definition(key, row):
    header = row["body"].partition("\n")[0].strip()
    if (not re.fullmatch(r"TC-[0-9]+", key) or row["id"] != key or not row["title"].strip()
            or header.split(maxsplit=2) != ["###", key, row["title"]]):
        raise _Rejected("用例编号或标题与正文不符")
    for name in LIST_FIELDS:
        values = row.get(name, [])
        if not isinstance(values, list) or not all(isinstance(v, str) and v.strip() for v in values):
            raise _Rejected("用例条款或标签格式无效")
    for name in ("priority", "page_id"):
        if name in row and not isinstance(row[name], str):
            raise _Rejected("用例优先级或页面标识无效")
    if row["signature"] is not None and not re.fullmatch(r"[0-9a-f]{64}", row["signature"]):
        raise _Rejected("用例步骤摘要无效")
    fields = ("id", "title", "body", "signature", "priority", "page_id", *LIST_FIELDS, *ASSETS)
    result = {name: row[name] for name in fields if name in row}
    result["defects"] = {}
    for name, bug in row["defects"].items():
        if not all(isinstance(bug[k], str) and bug[k].strip() for k in ("severity", "status")):
            raise _Rejected("缺陷摘要无效")
        result["defects"][name] = {"severity": bug["severity"], "status": bug["status"]}
        if type(bug.get("sequence")) is int and bug["sequence"] > 0:
            result["defects"][name]["sequence"] = bug["sequence"]
    return result


def _clean(doc):
    from case_library import metadata

    if type(doc["schema"]) is not int or doc["schema"] != 1 or doc["stage"] not in STAGES:
        raise _Rejected("用例库版本或归档阶段无效")
    if not re.fullmatch(r"[0-9a-f]{64}", doc["plan_sha256"]):
        raise _Rejected("用例文件摘要无效")
    for field in ("base", "build"):
        if doc[field] is not None and not re.fullmatch(r"[0-9a-f]{40}(?:[0-9a-f]{24})?", doc[field]):
            raise _Rejected("提交号无效")
    cases = {key: _definition(key, row) for key, row in doc["cases"].items()}
    if not cases:
        raise _Rejected("缺少用例定义")
    plan = {"cases": list(cases.values())}
    metadata({key: {k: row[k] for k in ASSETS if k in row} for key, row in cases.items()}, plan)
    if doc["impact_map"] != {}:
        # 复用规划阶段的相对路径、引用和字段校验，只操作临时状态。
        flags = {"page_ids": {c["page_id"] for c in cases.values() if "page_id" in c},
                 "motion_ids": {m for c in cases.values() for m in c.get("motion_ids", [])}}
        if not isinstance(doc["impact_map"], dict):
            raise _Rejected("用例影响范围无效")
        change_scope.plan({"delivery_version": 6, "flags": flags, "evidence": {"plan": plan}}, doc)
    # 按白名单投影。不能沿用旧资产编号，也不能重放历史合并或退役操作。
    result = {k: doc[k] for k in FIELDS}
    result["cases"] = cases
    # JSON 中的孤立代理码位可能在整库写入 UTF-8 时才报错，先隔离问题来源。
    json.dumps(result, ensure_ascii=False, allow_nan=False).encode("utf-8")
    return result


def _known(existing, key, checksum):
    if key not in existing:
        return False
    if existing[key] != checksum:
        raise _Rejected("同一需求修订的用例摘要冲突")
    return True


def _workspace(req, existing, exclude, updates):
    from case_library import _read, metadata, snapshot

    if req.name == exclude or not re.fullmatch(r"[A-Za-z0-9-]+", req.name):
        return None
    path = req / "flow/state.json"
    if req.is_symlink() or req.resolve() != req or path.resolve() != path:
        raise _Rejected("工作区路径含链接")
    if not path.exists():
        if (req / PLAN).exists():
            raise _Rejected("缺少流程状态")
        return None
    state = _read(path)
    key = _source(state)
    if key[0] != req.name:
        raise _Rejected("需求编号与目录不符")
    # 已知工作区修订后先占位，避免下方评审失效时又从同修订旧缓存导入。
    known = key in existing
    existing.setdefault(key, None)
    plan = state.get("evidence", {}).get("plan")
    if not plan:
        if (req / PLAN).exists() or "test-case-review" in state.get("completed", []):
            raise _Rejected("缺少已评审的用例规划")
        return None
    stage = _review_stage(state, plan)
    if known and _known(existing, key, plan["sha256"]):
        if updates is not None and (state.get("quality", {}).get("defects")
                                    or any(v.get("restricted") for v in state.get("case_assets", {}).values())):
            metadata(state.get("case_assets", {}), plan)
            updates.append(_clean(snapshot(req, state, stage)))
        return None
    if len({c["id"] for c in plan["cases"]}) != len(plan["cases"]):
        raise _Rejected("用例编号重复")
    metadata(state.get("case_assets", {}), plan)
    return _clean(snapshot(req, state, stage))


def _cache(path, existing, exclude, updates):
    from case_library import _hash, _read

    if path.suffix != ".json" or path.stem.rpartition("-r")[0] == exclude:
        return None
    doc = _read(path)
    if doc.pop("digest", None) != _hash(doc):
        raise _Rejected("旧用例库摘要不符")
    key = _source(doc)
    if path.name != f"{key[0]}-r{key[1]}.json":
        raise _Rejected("归档文件名与需求修订不符")
    withdrawn = doc.get("withdrawn", [])
    if withdrawn:
        if not isinstance(withdrawn, list) or not all(re.fullmatch(r"TC-\d+", tc) for tc in withdrawn):
            raise _Rejected("撤回记录无效")
        if key in existing and existing[key] not in (doc["plan_sha256"], doc.get("withdrawn_plan")):
            raise _Rejected("同一需求修订的撤回摘要冲突")
        if updates is not None:
            updates.append({"requirement_id": key[0], "revision": key[1], "withdrawn": withdrawn})
        if not doc.get("cases"):
            return None
    if _known(existing, key, doc["plan_sha256"]):
        if updates is not None and any(v.get("defects") for v in doc["cases"].values()):
            updates.append(_clean(doc))
        return None
    return _clean(doc)


def discover(root, legacy_dir, *, exclude=None, skip=None, updates=None):
    """按需求和修订去重。skip 保存已导入的规划摘要，命中时无需打开用例正文。"""
    results, warnings = {}, []
    existing = dict(skip or {})
    for directory, read in ((root / "workspace", _workspace), (legacy_dir, _cache)):
        for path in _entries(directory, warnings):
            try:
                doc = read(path, existing, exclude, updates)
                if doc:
                    key = _source(doc)
                    results[key] = doc
                    existing[key] = doc["plan_sha256"]
            except INVALID as exc:
                reason = str(exc) if isinstance(exc, _Rejected) else "文件、摘要或用例格式无效"
                warnings.append(f"已跳过历史用例 {path.name}，{reason}。")
    return [results[key] for key in sorted(results)], warnings
