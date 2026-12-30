"""本机交付记录盘点。分类只决定如何保管，不给任何阶段补结论。"""
import json
import os
import stat
from collections import Counter
from pathlib import Path

import artifact_archive
import artifact_git
import document_history
import receipt_protocol
from evidence_files import digest


# 只按明确的临时目录约定排除。build、local、repairs 都可能被回执引用。
CACHE_DIRS = (".volvra-tmp", "__pycache__", "ref-profile", "browser-profile")
GIT_RULES = {
    ".gitignore": ("".join(f"{name}/\n" for name in CACHE_DIRS) + "*.pyc\n/flow/.writer.lock\n/flow/leases/*.lock\n"
                   "!/engineering/evidence/**/build/\n"),
    ".gitattributes": "# Volvra records exact file bytes, including mixed line endings.\n* -text\n",
}


def _redirected(info):
    return stat.S_ISLNK(info.st_mode) or bool(getattr(info, "st_file_attributes", 0)
                                             & stat.FILE_ATTRIBUTE_REPARSE_POINT)


def requirement_directory(root, rid):
    root = Path(root).resolve()
    req = root / "workspace" / rid
    for path in (req.parent, req, req / "flow", req / "flow/state.json"):
        if _redirected(path.lstat()):
            raise ValueError("需求目录和状态文件不能使用链接或目录联接")
    return req


def _protect(req):
    # 在任何写入之前拒绝嵌套仓库或链接。先检查两份规则，不能用默认值覆盖项目约定。
    if os.path.lexists(req.parent / ".git"):
        raise ValueError("workspace 目录包含嵌套仓库")
    for _ in _walk(req):
        pass
    for name, rule in GIT_RULES.items():
        path = req / name
        if os.path.lexists(path) and (_redirected(path.lstat()) or not path.is_file()
                                     or path.read_bytes() != rule.encode()):
            raise ValueError(f"已有自定义 {name}，保留原文件，请对照产物管理说明合并规则")
    for name, rule in GIT_RULES.items():
        path = req / name
        if not path.exists():
            with path.open("xb") as handle:
                handle.write(rule.encode())


def _category(name, documents):
    parts = name.lower().split("/")
    if (any(part in CACHE_DIRS for part in parts[:-1]) or name.lower().endswith(".pyc")
            or name.lower() == "flow/.writer.lock"
            or len(parts) == 3 and parts[:2] == ["flow", "leases"] and parts[2].endswith(".lock")):
        return "temporary"
    if name.startswith(("quality/evidence/", "engineering/evidence/", "engineering/tdd/")):
        return "evidence"
    if parts[0] in ("context", "flow"):
        return "history"
    if name in documents or parts[0] == "sources":
        return "delivery"
    return "supplement"


def _walk(req):
    """只遍历需求内普通文件。遇到重定向时拒绝导出，避免悄悄漏件。"""
    for entry in sorted(req.iterdir()):
        info = entry.lstat()
        if _redirected(info) or entry.name.lower() == ".git":
            raise ValueError(f"目录包含链接、联接或嵌套仓库，请单独核对 {entry}")
        if stat.S_ISDIR(info.st_mode):
            yield from _walk(entry)
        elif stat.S_ISREG(info.st_mode):
            yield entry, info
        else:
            raise ValueError(f"不是普通文件 {entry}")


def _reference_errors(req, state, git, rows):
    """按已登记的摘要回读。只从本轮遍历命中的路径读附件清单。"""
    errors = []
    checked = set()

    def check(name, sha):
        checked.add(name)
        if not sha or rows.get(name, {}).get("sha256") != sha:
            errors.append(name)
            return False
        return True

    if json.loads((req / "flow/state.json").read_bytes()) != state:
        raise ValueError("盘点期间流程状态已变化，请重试")
    for baseline in state.get("baselines", {}).values():
        for name, sha in baseline.get("hashes", {}).items():
            check(name, sha)
    # 结构化回执只有实际交过才计轮次。格式错误和门禁拒绝的原件也要留给对账人。
    receipts = 0
    if receipt_protocol.structured(state):
        last = state.get("last_completion", {})
        for stage, count in state.get("runs", {}).items():
            if type(count) is not int or count < 0 or count > len(rows) + 1:
                raise ValueError("阶段轮次无效或原件大量缺失，请核对流程状态")
            for attempt in range(1, count + 1):
                name = f"flow/receipts/{stage}-{attempt}.json"
                receipts += 1
                if (last.get("stage"), last.get("attempt")) == (stage, attempt):
                    check(name, last["sha256"])
                elif name not in rows:
                    errors.append(name)
    engineering = state.get("engineering", {})
    batches = {(row["log"], row["sha256"]) for row in engineering.get("batches", []) if not row.get("interrupted")}
    for item in engineering.get("tdd_runs", []):
        check(item["log"], item["sha256"])
        if batch := item.get("batch"):
            batches.add((batch["log"], batch["sha256"]))
    for name, sha in sorted(batches):
        check(name, sha)
    for source, prefix in ((engineering, ""), (state.get("evidence", {}), "quality/evidence/")):
        for rel, sha in source.get("runs", {}).items():
            name = prefix + rel
            if not check(name, sha):
                continue
            run = json.loads((req / name).read_bytes())
            if prefix:
                for item in run.get("files", []):
                    check(prefix + item["path"], item["sha256"])
            else:
                check(run["log"], run["sha256"])

    docs = state.get("documents", {})
    origins = docs.get("objects", {})
    for sha in origins:
        try:
            document_history.read(req, git, docs, sha)
        except document_history.HistoryError:
            errors.append(f"documents/{sha}")
    for record in docs.get("records", []):
        for name, sha in record["files"].items():
            if sha not in origins:
                errors.append(f"documents/{sha}")
            if rows.get(name, {}).get("kind") == "temporary":
                errors.append(name)
    return {"paths": len(checked), "receipts": receipts, "history_objects": len(origins),
            "git_objects": sum(origin != "local" for origin in origins.values()),
            "errors": {"count": len(errors), "samples": errors[:10]}}


def _inventory(req, docs):
    groups = {}
    sizes = Counter()
    caches = Counter()
    copies = Counter()
    rows, physical, objects = {}, {}, {}
    for path, info in _walk(req):
        name = path.relative_to(req).as_posix()
        kind = _category(name, docs)
        size = info.st_size
        row = rows[name] = {"kind": kind, "bytes": size}
        group = groups.setdefault(kind, {"files": 0, "bytes": 0, "samples": []})
        group["files"] += 1
        group["bytes"] += size
        if len(group["samples"]) < 5:
            group["samples"].append(name)
        sizes[name.partition("/")[0]] += size
        if kind == "temporary":
            parts = name.split("/")
            root = next((i + 1 for i, p in enumerate(parts) if p.lower() in CACHE_DIRS), len(parts))
            caches["/".join(parts[:root])] += 1
            continue
        key = (info.st_dev, info.st_ino) if info.st_ino else name
        if key not in physical:
            physical[key] = (digest(path), size)
            copies[physical[key][0]] += 1
        sha, _ = physical[key]
        row["sha256"] = sha
        objects.setdefault(sha, name)

    count = len(rows) - groups.get("temporary", {}).get("files", 0)
    included = sum(row["bytes"] for row in rows.values() if "sha256" in row)
    actual = sum(size for _, size in physical.values())
    unique = sum(rows[name]["bytes"] for name in objects.values())
    repeated = Counter({objects[sha]: (n - 1) * rows[objects[sha]]["bytes"]
                        for sha, n in copies.items() if n > 1})
    report = {
        "files": len(rows), "bytes": sum(sizes.values()), "groups": groups,
        "largest": dict(sizes.most_common(8)),
        "temporary_paths": dict(caches.most_common(10)),
        "largest_duplicates": dict(repeated.most_common(5)),
        "included": {"files": count, "bytes": included, "objects": len(objects), "unique_bytes": unique,
                     "hardlinks": count - len(physical), "hardlink_bytes": included - actual,
                     "duplicate_files": len(physical) - len(objects), "duplicate_bytes": actual - unique},
    }
    return report, rows, objects


def audit(req, state, git, *, protect=False, archive=None):
    if protect:
        _protect(req)
    try:
        docs = {path for record in state.get("documents", {}).get("records", []) for path in record["files"]}
        docs.update(path for b in state.get("baselines", {}).values() for path in b.get("hashes", {}))
        inventory, rows, objects = _inventory(req, docs)
        verification = _reference_errors(req, state, git, rows)
    except (TypeError, KeyError, AttributeError) as exc:
        raise ValueError("无法识别本需求的摘要索引，请核对状态和取证记录") from exc
    report = {
        "requirement_id": req.name, "revision": state.get("revision"), "stage": state.get("stage"),
        "status": state.get("status"), "build": state.get("build_commit"),
        **inventory, "verification": verification,
        "git": artifact_git.inspect_index(req, {name: row["kind"] for name, row in rows.items()}),
    }
    if protect:
        report["git_rules"] = list(GIT_RULES)
    if archive is not None:
        if verification["errors"]["count"]:
            raise ValueError("登记原件缺失或摘要不符，未归档。请先运行 artifacts 核对 verification")
        report["archive"] = artifact_archive.export(req, archive, rows, objects, report)
    return report
