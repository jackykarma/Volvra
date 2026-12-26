"""知识条目的复核、修订、退役和影响检查。所有变更经 Knowledge.apply_changes 提交。"""

import json
import re
from datetime import date

import kb_graph
import kb_intake

LIST_KEYS = ("modules", "features", "entities", "actions", "aliases", "symbols", "related_entries",
             "requires", "conflicts_with")
EXTRA_KEYS = (*LIST_KEYS, "level", "review_on", "expires_on", "required", "reference", "scope",
              "retired_by", "retired_at", "retired_reason")
DENIED = {"revoked", "denied"}
ID = re.compile(r"KB-[a-z]+-\d{4}")


def real_date(value):
    try:
        return date.fromisoformat(str(value)).isoformat() == value
    except ValueError:
        return False


def validate(meta):
    errors = []
    if "level" in meta and meta["level"] not in ("L1", "L2", "L3", "L4"):
        errors.append("level 应为 L1 到 L4，L0 由插件管理")
    for key in LIST_KEYS:
        if key in meta:
            values = meta[key]
            if not isinstance(values, list) or not values or any(not isinstance(v, str) or not v.strip() for v in values):
                errors.append(f"{key} 应为非空的单层列表")
            elif len(values) != len(set(values)):
                errors.append(f"{key} 包含重复值")
    for key in ("required", "reference"):
        if key in meta and meta[key] not in ("true", "false"):
            errors.append(f"{key} 应为 true 或 false")
    for key in ("review_on", "expires_on", "retired_at"):
        if key in meta and not real_date(meta[key]):
            errors.append(f"{key} 应为真实的 yyyy-MM-dd 日期")
    if meta.get("status") == "retired":
        for key in ("retired_by", "retired_at", "retired_reason"):
            if not isinstance(meta.get(key), str) or meta[key].lower() in ("", "none", "无"):
                errors.append("作废条目需要 " + key)
    return errors


def check_links(entries, by_id):
    errors = []
    for rel, meta, _ in entries:
        for key in ("related_entries", "requires", "conflicts_with"):
            targets = meta.get(key)
            if not isinstance(targets, list):
                continue
            for target in targets:
                if target == meta.get("id") or target not in by_id:
                    errors.append(f"{rel}：{key} 引用自身或不存在的编号 {target}")
                elif (meta.get("restricted") != "quality" and by_id[target][1].get("restricted") == "quality"):
                    errors.append(f"{rel}：公开条目不能关联受限条目")
    return errors


def records(kb):
    source = kb.kb / "sources.md"
    return kb_intake.source_records(source.read_text(encoding="utf-8-sig")) if source.is_file() else {}


def source_warnings(kb, meta, registry):
    """读取状态独立于知识版本，绝不把新修订的正文混入旧包。"""
    warnings = []
    for ref in meta.get("sources", []):
        target, anchor, rev = kb.split_source(ref)
        if not target.startswith("SRC-"):
            continue
        row = registry.get(target)
        if row is None:
            warnings.append(target + " 未登记")
            continue
        if not anchor or not rev:
            warnings.append(target + " 缺少定位或修订")
        if row["status"] not in ("available", "unknown") or (row["status"] == "unknown" and row["revision"]):
            warnings.append(f"{target} 无法核实（{row['status']}）")
        if row["revision"] and row["revision"] != rev:
            warnings.append(target + " 修订已变化")
        elif row["status"] == "available" and row["method"].lower() in ("git", "raw"):
            try:
                kind, path = row["method"].lower(), row["location"]
                status, _, _ = kb_intake._local(kb, kind, path, rev, anchor)
                if status != "available" or (kind == "git" and kb.git.changed_since(rev, path) is not False):
                    warnings.append(target + " 登记文件已变化或无法核实")
            except (OSError, ValueError):
                warnings.append(target + " 原始资料需复核")
    return warnings


def due(meta):
    return bool(meta.get("review_on") and str(meta["review_on"]) <= date.today().isoformat())


def expired(meta):
    return bool(meta.get("expires_on") and str(meta["expires_on"]) <= date.today().isoformat())


def replace_fields(text, fields):
    # 保留条目中其他字段的顺序、原文及正文里的同名字段。
    lines = text.splitlines(keepends=True)
    end = next(i for i, line in enumerate(lines[1:], 1) if line.strip() == "---")
    result = [lines[0]]
    skip = False
    for line in lines[1:end]:
        if not line.startswith((" ", "\t")):
            skip = line.partition(":")[0] in fields
        if not skip:
            result.append(line)
    for key, value in fields.items():
        if isinstance(value, list):
            result.append(f"{key}:\n")
            result.extend(f"  - {item}\n" for item in value)
        elif value is not None:
            result.append(f"{key}: {value}\n")
    return "".join(result + lines[end:])


def require_line(value, field):
    if not isinstance(value, str) or value.strip().lower() in ("", "none", "无") or not value.isprintable():
        raise ValueError(f"{field} 必须为非空单行")
    return value.strip()


def review(kb, entry_id, decision, by, reason, sources=None, review_on=None):
    kb.require_kb()
    kb.watch()
    by, reason = require_line(by, "确认人"), require_line(reason, "依据")
    entries, errors = kb.load_entries()
    if errors:
        raise ValueError("\n".join(errors))
    by_id = {meta["id"]: (kb.kb / rel, meta) for rel, meta, _ in entries if isinstance(meta.get("id"), str)}
    if entry_id not in by_id:
        raise ValueError("找不到知识条目 " + entry_id)
    path, meta = by_id[entry_id]
    if not isinstance(meta.get("sources"), list) or not meta.get("domain") or not isinstance(meta.get("status"), str):
        raise ValueError("条目完整性检查未通过，请先运行 check")
    allowed = {"activate": ("candidate",), "refresh": ("active", "stale"),
               "retire": ("active", "stale"), "reject": ("candidate",)}
    if meta["status"] not in allowed[decision]:
        raise ValueError(f"不允许从 {meta['status']} 执行 {decision}")
    today = date.today().isoformat()
    changes = {}
    affected = [entry_id]
    if decision in ("retire", "reject"):
        if sources or review_on:
            raise ValueError("作废或驳回时不改来源和复核日")
        fields = {"status": "retired", "retired_by": by, "retired_at": today, "retired_reason": reason}
    else:
        fields = {"status": "active", "confirmed_by": by, "confirmed_at": today}
        if sources:
            fields["sources"] = [require_line(s, "来源") for s in sources]
        if review_on:
            fields["review_on"] = review_on
        updated = {**meta, **fields}
        if expired(updated) or due(updated):
            raise ValueError("已过期的规则需另建候选，已到复核日的条目需登记下一次复核日")
        registry = records(kb)
        issues = source_warnings(kb, updated, registry)
        for ref in updated["sources"]:
            kb_intake._fragment(kb, registry, ref, meta["domain"], meta.get("reference") == "true", {})
        for target, rev in kb.tracked_targets(updated):
            if rev and kb.git.changed_since(rev, target) is not False:
                issues.append(f"请核实 {target} 并更新来源提交号")
        if issues:
            raise ValueError("，".join(issues))
        old_id = meta.get("supersedes", "none")
        if decision == "activate" and old_id in by_id:
            old_path, old = by_id[old_id]
            if old_id == entry_id or old["status"] not in ("active", "stale"):
                raise ValueError("只能替代其他生效或待核条目")
            if old["restricted"] != meta["restricted"] or old["ownership"] != meta["ownership"]:
                raise ValueError("替代条目的可见范围和归属必须一致")
            changes[old_path] = replace_fields(old_path.read_text(encoding="utf-8-sig"), {"status": "superseded"})
            affected.append(old_id)
    text = replace_fields(path.read_text(encoding="utf-8-sig"), fields)
    if sources and sources != meta["sources"]:
        if len(sources) != len(meta["sources"]) or "引文「" in text:
            raise ValueError("来源数量或带逐字引文的依据发生变化，请新建替代候选")
        for old, new in zip(meta["sources"], sources):
            text = text.replace("- " + old + "\n", "- " + new + "\n")
    changes[path] = text
    kb.apply_changes(changes, decision, f"{', '.join(affected)} / {by} / {reason}")
    return {"ok": True, "affected": affected, "status": fields["status"]}


def feedback_errors(kb, state):
    """只沿用针对同一条目版本的有效反馈，复核后不因旧回执重复标记。"""
    flagged = {row["id"] for batch in state.get("knowledge_usage", [])
               if batch.get("knowledge_commit") == state.get("knowledge_commit") for row in batch["feedback"]
               if row["result"] == "error"}
    commit = state.get("knowledge_commit", "")
    if not re.fullmatch(r"[0-9a-f]{7,40}", commit or ""):
        return set()
    unresolved = set()
    for eid in flagged:
        if not ID.fullmatch(eid):
            continue
        rel = f"entries/{eid.split('-')[1]}/{eid}.md"
        path = kb.kb / rel
        original = kb.git._run("show", f"{commit}:.volvra/knowledge/{rel}")
        if path.is_file() and not original.returncode and path.read_text(encoding="utf-8-sig") == original.stdout:
            unresolved.add(eid)
    return unresolved


def requirement_states(kb, rid=None):
    root = kb.root.resolve() / "workspace"
    for path in sorted((kb.root / "workspace").glob("*/flow/state.json")):
        req = path.parents[1]
        if rid and req.name != rid or path.resolve() != root / req.name / "flow/state.json":
            continue
        state = json.loads(path.read_text(encoding="utf-8-sig"))
        if isinstance(state, dict):
            yield req, state


def find_stale(kb, since, mark, reported=()):
    kb.require_kb()
    if mark:
        kb.watch()
    if since == "HEAD":
        since = kb.git.head() or ""
    if not re.fullmatch(r"[0-9a-f]{7,40}", since) or not kb.git.commit_exists(since):
        raise ValueError(f"提交 {since} 在仓库中不存在")
    entries, errors = kb.load_entries()
    reported = set(reported)
    for _, state in requirement_states(kb):
        if state.get("status") != "aborted":
            reported.update(feedback_errors(kb, state))
    changed = kb.git.changed_files(since)
    registry = records(kb)
    seeds = sorted(path for path in changed if not path.startswith((".volvra/", "workspace/")))
    graph = kb_graph.ensure(kb.root, seeds=seeds)
    related = set(graph.get("related", []))
    found, indirect, updates = [], [], {}
    for rel, meta, _ in entries:
        if meta.get("status") != "active":
            continue
        refs = [kb.split_source(ref)[0] for ref in meta.get("sources", [])]
        paths = [(".volvra/knowledge/" + ref if ref.startswith("raw/") else ref) for ref in refs]
        direct = [path for path in paths if path in changed]
        reasons = source_warnings(kb, meta, registry)
        if expired(meta):
            reasons.append("已到失效日")
        if due(meta):
            reasons.append("已到复核日")
        if meta["id"] in reported:
            reasons.append("需求反馈指出错误")
        affected = related.intersection(paths + meta.get("symbols", []))
        if direct or reasons:
            found.append({"id": meta["id"], "path": rel, "changed": direct, "reasons": reasons})
            if mark:
                path = kb.kb / rel
                updates[path] = replace_fields(path.read_text(encoding="utf-8-sig"), {"status": "stale"})
        elif affected:
            indirect.append({"id": meta["id"], "review": sorted(affected)})
    if updates:
        kb.apply_changes(updates, "refresh", f"{since}..{kb.git.head()} / 标记 {len(updates)} 条待核")
    return {"since": since, "marked": mark, "stale": found, "indirect": indirect, "unparsed": errors,
            "graph": {k: v for k, v in graph.items() if k != "related"}}


def impact(kb, rid=None):
    """列出当前工作树变更对在途需求的影响，不写需求状态或刷新固定版本。"""
    kb.require_kb()
    entries, errors = kb.load_entries()
    current = {meta["id"]: (rel, meta) for rel, meta, _ in entries if isinstance(meta.get("id"), str)}
    registry = records(kb)
    affected = []
    for req, state in requirement_states(kb, rid):
        try:
            commit = state.get("knowledge_commit")
            if state.get("status") not in ("running", "paused", "awaiting-decision") or not commit:
                continue
            if not re.fullmatch(r"[a-f0-9]{7,40}", commit):
                raise ValueError("固定版本格式不正确")
            snapshot = kb.git.knowledge_snapshot(commit)
            issues = [{"id": eid, "reason": "需求反馈指出错误"} for eid in sorted(feedback_errors(kb, state))]
            for path in sorted((req / "context").glob("*.json")):
                if path.name.endswith(".scope.json") or not path.resolve().is_relative_to(req.resolve()):
                    continue
                manifest = json.loads(path.read_text(encoding="utf-8-sig"))
                if manifest.get("knowledge_commit") != commit:
                    continue
                for item in manifest.get("delivered", []):
                    eid = item["id"]
                    blocked = False
                    if eid not in current:
                        reason = "条目已移除"
                    else:
                        rel, meta = current[eid]
                        revoked = any(registry.get(kb.split_source(ref)[0], {}).get("status") in DENIED
                                      or kb.split_source(ref)[0] not in registry
                                      for ref in item.get("sources", []) if ref.startswith("SRC-"))
                        blocked = revoked or expired(meta)
                        if revoked:
                            reason = "来源权限已撤回或登记已移除"
                        elif meta.get("status") != "active" or expired(meta):
                            reason = "已到期" if expired(meta) else meta.get("status")
                        elif due(meta):
                            reason = "已到复核日"
                        elif source_warnings(kb, meta, registry):
                            reason = "来源需复核"
                        elif snapshot.get(".volvra/knowledge/" + rel) != (kb.kb / rel).read_text(encoding="utf-8-sig"):
                            reason = "条目已变更"
                        else:
                            continue
                    issues.append({"stage": path.stem, "id": eid, "reason": reason, "blocked": blocked})
            for eid, (rel, meta) in current.items():
                if (meta.get("status") == "active" and meta.get("restricted") == "none"
                        and (meta.get("level") == "L1" or meta.get("required") == "true")
                        and snapshot.get(".volvra/knowledge/" + rel) != (kb.kb / rel).read_text(encoding="utf-8-sig")
                        and not any(issue.get("id") == eid for issue in issues)):
                    issues.append({"id": eid, "reason": "新增或调整必需依据"})
            profile = kb.kb / "profile.md"
            original = snapshot.get(".volvra/knowledge/profile.md")
            if not profile.is_file() or original != profile.read_text(encoding="utf-8-sig"):
                issues.append({"reason": "项目画像或红线有变化"})
            if issues:
                affected.append({"requirement_id": req.name, "knowledge_commit": commit, "issues": issues})
        except (OSError, KeyError, TypeError, ValueError, AttributeError) as exc:
            errors.append(f"{req.name}：{exc}")
    return {"ok": not errors, "affected": affected, "errors": errors}
