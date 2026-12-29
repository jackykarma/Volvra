"""从固定的知识版本筛出可见条目。正文、权限和检索索引始终使用同一快照。"""

import hashlib
import json
import posixpath
import re
import tempfile
from pathlib import Path

import kb_facts
import kb_graph
import kb_intake
import kb_lifecycle as lifecycle
import kb_links
import kb_search
from kb_git import is_qa_asset

BASE = ".volvra/knowledge"
VERSION = Path(__file__).resolve().parents[3] / "VERSION"


def catalog(kb, commit, include_restricted):
    files = kb.git.knowledge_snapshot(commit)
    pinned = kb_intake.source_records(files.get(f"{BASE}/sources.md", ""))
    current = lifecycle.records(kb)
    entries, blocked, invalid = {}, set(), 0
    profile = files.get(f"{BASE}/profile.md")
    if not profile:
        raise ValueError("固定版本中缺少项目画像 profile.md")
    image, _ = kb.parse_front_matter(profile)
    errors = kb.check_profile(image, require_active=True)
    if errors:
        raise ValueError("固定版本中的项目画像未生效：" + "；".join(errors))
    for path in sorted(files):
        if not path.startswith(f"{BASE}/entries/") or not path.endswith(".md"):
            continue
        try:
            meta, body = kb.parse_front_matter(files[path])
        except ValueError:
            invalid += 1
            continue
        restriction = meta.get("restricted")
        if restriction != "none" and not (include_restricted and restriction == "quality"):
            continue
        eid = meta.get("id")
        must = meta.get("required") == "true" or meta.get("level") == "L1"
        if meta.get("status") != "active":
            if must and meta.get("status") == "stale" and isinstance(eid, str):
                blocked.add(eid)
            continue
        if (not isinstance(eid, str) or not lifecycle.ID.fullmatch(eid) or meta.get("domain") not in kb.DOMAINS
                or path != f"{BASE}/entries/{meta.get('domain')}/{eid}.md" or lifecycle.validate(meta)
                or not isinstance(meta.get("applies_when"), str) or not isinstance(meta.get("sources"), list)
                or not meta["sources"] or kb.check_confirmation(path, meta)):
            raise ValueError(f"生效条目格式或确认记录不完整，请运行 check：{path}")
        refs = [kb.split_source(ref) for ref in meta["sources"] if ref.startswith("SRC-")]
        # 固定版本可能早于当前校验规则。手工写入的直接引用和登记位置都须核对。
        if restriction != "quality" and (
                any(is_qa_asset(kb.split_source(ref)[0]) for ref in meta["sources"])
                or any(is_qa_asset(table.get(target, {}).get("location", ""))
                       for target, _, _ in refs for table in (pinned, current))):
            continue
        denied = any(not anchor or not revision or target not in pinned or target not in current
                     or any(r[target]["status"] in lifecycle.DENIED for r in (current, pinned))
                     for target, anchor, revision in refs)
        if denied or lifecycle.expired(meta):
            if must:
                blocked.add(eid)
            continue
        warnings = lifecycle.source_warnings(kb, meta, current)
        if lifecycle.due(meta):
            warnings.append("已到复核日")
        entries[eid] = {"id": eid, "path": path, "meta": meta, "body": body.lstrip("\n").rstrip(), "required": must,
                        "possibly_stale": warnings}
    return profile.strip(), entries, blocked, invalid


def select(entries, domains, context, related, explicit):
    mandatory = explicit | {eid for eid, item in entries.items() if item["required"]}
    available = [{**item, "required": eid in mandatory} for eid, item in entries.items()
                 if eid in mandatory or item["meta"]["domain"] in domains]
    order = list(dict.fromkeys([*domains, *(row["meta"]["domain"] for row in available)]))
    ranked, engine = kb_search.rank(available, context, order, related)
    selected = {item["id"]: item for item in ranked
                if item["required"] or item["matched"] or not (context["query"].strip() or related)}
    # 依赖与冲突必须并列；先确定可见集合，任何引用都不能恢复已筛掉的内容。
    reverse_conflicts = {}
    for eid, item in entries.items():
        for other in item["meta"].get("conflicts_with", []):
            reverse_conflicts.setdefault(other, []).append(eid)
    pending, visited = list(selected), set()
    while pending:
        key = pending.pop()
        if key in visited:
            continue
        visited.add(key)
        meta = entries[key]["meta"]
        linked = meta.get("requires", []) + meta.get("conflicts_with", []) + reverse_conflicts.get(key, [])
        if linked:
            mandatory.add(key)
        for other in linked:
            mandatory.add(other)
            if other in entries and other not in selected:
                selected[other] = {**entries[other], "score": 0, "reasons": ["必要依赖或冲突"]}
                pending.append(other)
    for eid in mandatory.intersection(selected):
        selected[eid]["required"] = True
    return sorted(selected.values(), key=lambda x: not x["required"]), mandatory - selected.keys(), engine


def _history_text(text):
    # history/<阶段>/<摘要>/ 比当前包深三层。临时目录和机器路径不参与换算。
    return kb_links.rebase(text, "../../..")


def _body_info(text):
    return {"chars": len(text), "sha256": hashlib.sha256(text.encode()).hexdigest()}


def assemble(kb, rid, stage, commit, domains, include_restricted, max_chars, query, required, code_commit,
             current_facts=False):
    if not isinstance(max_chars, int) or max_chars <= 0:
        raise ValueError("上下文包的字符上限必须为正整数")
    if not re.fullmatch("[0-9a-f]{7,40}", commit):
        raise ValueError("固定知识版本需使用提交号")
    code_commit = kb.git.resolve_commit(code_commit) if code_commit else kb.git.head()
    context = kb_search.context(kb.root, rid, stage, query)
    explicit = set(required) | set(lifecycle.ID.findall(context["query"]))
    if any(not lifecycle.ID.fullmatch(eid) for eid in explicit):
        raise ValueError("必需条目编号无效")
    profile, entries, missing, invalid = catalog(kb, commit, include_restricted)
    if current_facts:
        facts = kb_facts.snapshot(kb, profile, code_commit)
    folder = f"workspace/{rid}/context"
    profile = kb_links.rebase(profile, posixpath.relpath(BASE, folder))
    if current_facts:
        profile = kb_facts.annotate(profile, facts)
    graph = kb_graph.ensure(kb.root, seeds=context["seeds"], commit=code_commit)
    candidates, gaps, engine = select(entries, domains, context, graph.get("related", []), explicit)
    missing.update(gaps)
    blocks, delivered, omitted = [], [], []
    # 归档相对路径更长，按归档后的长度选取条目，保证两份正文都能装下。
    used = len(_history_text(kb.render_pack(rid, stage, commit, domains, profile, [""], [])))
    diffs = {}
    for item in candidates:
        meta = item["meta"]
        for target, rev in kb.tracked_targets(meta):
            if not rev:
                continue
            if rev not in diffs:
                diffs[rev] = kb.git.changed_files(rev, code_commit) if re.fullmatch("[a-f0-9]{7,40}", rev) else None
            if diffs[rev] is None or target in diffs[rev]:
                item["possibly_stale"].append(target)
        prefix = posixpath.relpath(posixpath.dirname(item["path"]), folder)
        block = kb_links.rebase(kb.render_entry(item), prefix)
        size = len(_history_text(block))
        if used + size > max_chars:
            omitted.append(item["id"])
            if item["required"]:
                missing.add(item["id"])
            continue
        blocks.append(block)
        used += size
        delivered.append({**{k: item[k] for k in ("id", "path", "possibly_stale", "required", "score", "reasons")},
                          "level": kb_search.level(meta), "sources": meta["sources"]})
    text = kb.render_pack(rid, stage, commit, domains, profile, blocks, omitted)
    size = len(_history_text(text))
    if size > max_chars and omitted:
        text = kb.render_pack(rid, stage, commit, domains, profile, blocks, [])
        size = len(_history_text(text))
    if size > max_chars:
        missing.add("profile/context")
    if missing:
        text = "# 缺少必要依据，暂缓派发\n\n" + "\n".join(sorted(missing)) + "\n"
        delivered = []
    manifest = {
        "schema": 2, "requirement_id": rid, "stage": stage, "knowledge_commit": commit,
        "plugin_version": VERSION.read_text(encoding="utf-8").strip() if VERSION.exists() else None,
        "code_commit": code_commit, "domains": list(domains), "include_restricted": include_restricted,
        "graph": {k: v for k, v in graph.items() if k != "related"}, "engine": engine,
        "max_chars": max_chars, "profile": profile is not None, "delivered": delivered, "omitted": omitted,
        "excluded": len(entries) - len(candidates), "missing_required": sorted(missing),
        "unparsed_count": invalid, **_body_info(text),
        "query_sha256": hashlib.sha256(context["query"].encode()).hexdigest(),
    }
    if current_facts:
        manifest["current_facts"] = facts
    return text, manifest


def revoke_cached(root, revoked, atomic_write):
    """仅替换本工具生成、正文未改且包含已撤权来源的包。目录和投递清单留作追溯。"""
    result = {"invalidated": 0, "manual_review": []}
    if not revoked:
        return result
    marker = "# 此上下文包的来源授权已经撤回，请重新组装。\n".encode()
    workspace = root.resolve() / "workspace"
    for pattern in ("*/context/*.json", "*/context/history/*/*/manifest.json"):
        for path in workspace.glob(pattern):
            if path.name.endswith(".scope.json") or path.resolve() != path:
                continue
            try:
                manifest = json.loads(path.read_text(encoding="utf-8-sig"))
                if not isinstance(manifest, dict) or manifest.get("schema") != 2:
                    continue
                if not any(ref.split("#", 1)[0] in revoked for item in manifest["delivered"] for ref in item["sources"]):
                    continue
                body = path.with_name("context.md") if path.name == "manifest.json" else path.with_suffix(".md")
                if body.resolve() != body or not body.is_file():
                    raise ValueError("无法核对正文")
                data = body.read_bytes()
                if data == marker:
                    continue
                if hashlib.sha256(data).hexdigest() != manifest["sha256"] or not data.startswith("# 上下文包：".encode()):
                    raise ValueError("正文有本地修改")
                atomic_write(body, marker)
                result["invalidated"] += 1
            except (OSError, ValueError, TypeError, KeyError, AttributeError):
                result["manual_review"].append(path.relative_to(workspace).as_posix())
    return result


def write_pack(kb, rid, stage, text, manifest, atomic_write, write_json):
    folder = kb.root / "workspace" / rid / "context"
    if folder.resolve() != kb.root.resolve() / "workspace" / rid / "context":
        raise ValueError("上下文目录不能重定向")
    # 补查和重跑不能覆盖历史清单。相同上下文按内容归档。
    delivered = {k: v for k, v in manifest.items() if k != "archive"}
    key = hashlib.sha256(json.dumps(delivered, sort_keys=True).encode()).hexdigest()
    archive = folder / "history" / stage / key
    if archive.resolve() != folder.resolve() / "history" / stage / key:
        raise ValueError("上下文历史目录不能重定向")
    manifest["archive"] = archive.relative_to(folder.parent).as_posix()
    history = _history_text(text)
    historical = {**manifest, **_body_info(history)}
    if archive.exists():
        # 不能用重跑结果覆盖已撤权的提示或改过的历史记录。
        body, record = archive / "context.md", archive / "manifest.json"
        if (any(path.is_symlink() or not path.is_file() for path in (body, record))
                or body.read_bytes() != history.encode() or json.loads(record.read_text(encoding="utf-8")) != historical):
            raise ValueError("已有上下文归档与待写入的内容不符，已保留原件，请核对归档")
    else:
        archive.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=folder) as tmp:
            atomic_write(Path(tmp) / "context.md", history.encode())
            write_json(Path(tmp) / "manifest.json", historical)
            Path(tmp).rename(archive)
    atomic_write(folder / f"{stage}.md", text.encode())
    write_json(folder / f"{stage}.json", manifest)
