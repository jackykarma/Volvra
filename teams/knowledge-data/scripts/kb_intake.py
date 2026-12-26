"""来源登记、按修订试读、知识起草。外部系统的只读连接由宿主负责。"""

import hashlib
import json
from pathlib import Path
import re


SOURCE_COLUMNS = {"domain": "领域", "location": "位置", "owner": "责任人", "method": "读取方式",
                  "revision_key": "修订标识", "revision": "当前修订", "status": "读取状态", "anchor": "核实定位"}
STATUSES = {"available", "denied", "revoked", "unavailable", "unlocated", "unversioned", "unknown"}
MODE_DOMAINS = {"product", "domain", "ux", "ui"}
REFERENCE_FIELDS = {"reference_id", "applies_when", "supersedes", "quote", "quote_allowed"}
MAX_QUOTE = 200
UNVERSIONED = {"none", "unknown", "latest", "head", "无", "最新版", "未知"}


def _unique_fields(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("JSON 字段重复，请核对输入")
    return result


def _text(value, label):
    if not isinstance(value, str) or not value.strip() or not value.isprintable() or "<!--" in value:
        raise ValueError(f"{label} 需要非空单行文本")
    return value.strip()


def _fields(item, allowed):
    if not isinstance(item, dict) or item.keys() - set(allowed):
        raise ValueError(f"需要 JSON 对象，允许字段为 {', '.join(sorted(allowed))}")
    return item


def _array(value):
    if not isinstance(value, list):
        raise ValueError("需要 JSON 列表")
    return value


def _identifier(value, name):
    value = _text(value, name)
    if any(char in value for char in "#@|"):
        raise ValueError(f"{name} 不能含 #、@ 或 |")
    return value


def _validate_relative(path):
    parts = path.lower().split("/")
    if ("\\" in path or ":" in path or any(x in ("", ".", "..", ".git") or x.endswith((" ", ".")) for x in parts)
            or parts[0] in ("wiki", ".volvra")):
        raise ValueError(f"来源路径越界或指向整理层：{path}")


def _file(root, relative):
    _validate_relative(relative)
    path = root / relative
    if path.resolve() != root.resolve() / relative or not path.is_file():
        raise ValueError(f"文件不存在或经过链接重定向：{relative}")
    return path


def _cells(line):
    return [s.strip() for s in line.strip().strip("|").split("|")]


def _table(text, key):
    """记录行号，修改表格时保留其余 Markdown、额外列和未编辑的单元格。"""
    visible = re.sub(r"<!--.*?-->", lambda m: "\n" * m[0].count("\n"), text, flags=re.S)
    lines = visible.splitlines()
    rows, header = {}, []
    start = None
    for i, line in enumerate(lines):
        if not line.strip().startswith("|"):
            if start is not None:
                break
            continue
        cells = _cells(line)
        if start is None:
            if key in cells and "领域" in cells:
                header, start = cells, i
            continue
        if i == start + 1:
            if any(not re.fullmatch(r":?-{3,}:?", c) for c in cells):
                raise ValueError(f"sources.md 的{key}表缺少分隔行")
            continue
        row = dict(zip(header, cells))
        value = row.get("领域" if key == "接入模式" else key, "")
        if value in rows:
            raise ValueError(f"sources.md 的 {value} 重复")
        if value:
            rows[value] = (i, row)
    return start, header, rows


def _update_table(text, key, updates):
    if not updates:
        return text
    start, header, rows = _table(text, key)
    lines = text.splitlines(keepends=True)
    if (start is None or len(lines) < start + 2 or len(header) != len(set(header))
            or not lines[start + 1].strip().startswith("|")):
        raise ValueError(f"sources.md 缺少{key}表")
    newline = "\r\n" if lines[start].endswith("\r\n") else "\n"
    extra = [name for row in updates.values() for name in row if name not in header]
    extra = list(dict.fromkeys(extra))
    end = max([start + 1, *(r[0] for r in rows.values())]) + 1
    if extra:
        for i in range(start, end):
            left = lines[i].rstrip()
            columns = extra if i == start else [":---" if i == start + 1 else ""] * len(extra)
            lines[i] = left + ("" if left.endswith("|") else " |") + " " + " | ".join(columns) + " |" + newline
    header += extra
    added = []
    for name, values in updates.items():
        if any("|" in v for v in values.values()):
            raise ValueError("表格字段不能含 |")
        if name not in rows:
            added.append("| " + " | ".join(values.get(col, "") for col in header) + " |" + newline)
            continue
        index, row = rows[name]
        cells = lines[index].rstrip("\r\n").split("|")
        for col, value in values.items():
            if row.get(col, "") != value:
                pos = header.index(col) + 1
                if pos >= len(cells):
                    raise ValueError(f"sources.md 的 {name} 列数不完整")
                cells[pos] = f" {value} "
        lines[index] = "|".join(cells) + (newline if lines[index].endswith("\n") else "")
    if added and not lines[end - 1].endswith("\n"):
        lines[end - 1] += newline
    lines[end:end] = added
    return "".join(lines)


def source_records(text):
    """兼容六列旧表。修订标识是版本识别方式，不能冒充最近一次读到的版本。"""
    result = {}
    for sid, (_, row) in _table(text, "来源编号")[2].items():
        record = {name: row.get(col, "") for name, col in SOURCE_COLUMNS.items()}
        if record["status"] not in STATUSES:
            record["status"] = "unknown"
        result[sid] = record
    return result


def _locate(text, anchor):
    lines = text.splitlines()
    match = re.fullmatch(r"L(\d{1,9})(?:-L?(\d{1,9}))?", anchor)
    if match:
        start, end = int(match[1]), int(match[2] or match[1])
        if 1 <= start <= end <= len(lines):
            return "\n".join(lines[start - 1:end])
    else:
        headings = [i for i, line in enumerate(lines) if re.fullmatch(r"#{1,6}\s+" + re.escape(anchor), line.strip())]
        if len(headings) == 1:
            start = headings[0]
            end = next((i for i in range(start + 1, len(lines)) if re.match(r"^#{1,6}\s", lines[i])), len(lines))
            return "\n".join(lines[start:end])
        matches = [line for line in lines if anchor in line]
        if len(matches) == 1:
            return matches[0]
    return None


def _local(kb, method, path, revision, anchor):
    """仅查看仓库对象或许可快照。失败时不把本轮修订写成最近可用修订。"""
    _validate_relative(path)
    if method == "git":
        if not re.fullmatch(r"[0-9a-f]{7,40}", revision):
            raise ValueError("Git 来源要指定提交号")
        if not kb.git.commit_exists(revision):
            return "unavailable", "", ""
        result = kb.git._run("cat-file", "blob", f"{revision}:{path}")
        if result.returncode or "\0" in result.stdout:
            return "unavailable", "", ""
        text = result.stdout
    else:
        if not path.startswith("raw/"):
            raise ValueError("快照只能来自 raw/")
        try:
            data = _file(kb.kb, path).read_bytes()
        except (OSError, ValueError):
            return "unavailable", "", ""
        actual = hashlib.sha256(data).hexdigest()
        if revision and revision != actual:
            raise ValueError("快照内容已变，不能继续引用原修订")
        text, revision = data.decode("utf-8-sig"), actual
    fragment = _locate(text, anchor)
    if not fragment:
        return "unlocated", "", ""
    return "available", revision, fragment


def _quote(item):
    if "quote" not in item:
        return ""
    quote = item["quote"]
    _text(quote, "quote")
    if item.get("quote_allowed") is not True or len(quote) > MAX_QUOTE:
        raise ValueError(f"引文需要 quote_allowed=true，且最多 {MAX_QUOTE} 字")
    return quote


def _probe(kb, item, record):
    method, location = record["method"].lower(), record["location"]
    local = method in ("git", "raw")
    if local:
        _validate_relative(location)
    status = item.get("status", "available" if local else "unknown")
    if not isinstance(status, str) or status not in STATUSES:
        raise ValueError("未知读取状态")
    if record.get("status") in ("denied", "revoked") and item.get("status") not in ("available", "revoked"):
        return record["status"]
    if status != "available":
        return status
    anchor = _identifier(item.get("anchor"), "anchor")
    revision = _identifier(item["revision"], "revision") if item.get("revision") else ""
    if method == "raw" and record.get("revision"):
        if revision and revision != record["revision"]:
            raise ValueError("快照修订冲突，请为新快照另建来源")
        revision = record["revision"]
    if local:
        status, revision, _ = _local(kb, method, location, revision, anchor)
    elif not revision or revision.lower() in UNVERSIONED:
        return "unversioned"
    elif "location" not in item:
        raise ValueError("宿主的读取结果需要 location")
    if status == "available":
        record.update(revision=revision, anchor=anchor)
    return status


def _prepare_source(kb, item, old):
    _fields(item, {"id", *SOURCE_COLUMNS, *REFERENCE_FIELDS})
    record = old.copy()
    for key in ("domain", "location", "owner", "method", "revision_key"):
        default = old.get(key)
        if key == "revision_key" and not default:
            default = {"git": "Git 提交号", "raw": "SHA-256"}.get(record["method"].lower(), "版本号")
        value = _text(item.get(key, default), key)
        if old.get(key) and old[key] != value:
            raise ValueError(f"{item['id']} 的 {key} 与原登记冲突")
        record[key] = value
    if record["domain"] not in kb.DOMAINS:
        raise ValueError("来源领域无效")
    if re.search(r"://[^/]*@|[?&](token|access_token|key|password|signature)=", record["location"], re.I):
        raise ValueError("来源位置不能带凭据")
    record["status"] = _probe(kb, item, record)
    return record


def _reference(item, row, modes):
    if row["status"] != "available" or modes.get(row["domain"]) != "链接":
        raise ValueError("reference_id 只能用于已核实的链接来源")
    ref = f"{item['id']}#{row['anchor']}@{row['revision']}"
    entry = dict(id=item["reference_id"], domain=row["domain"], applies_when=item.get("applies_when"),
                 sources=[ref], supersedes=item.get("supersedes", "none"))
    if "quote" in item:
        entry["evidence"] = [dict(source=ref, id=item["id"], location=row["location"], status=row["status"],
                                  revision=row["revision"], anchor=row["anchor"], quote=_quote(item), quote_allowed=True)]
    return entry


def _sync(kb, text, data):
    _fields(data, {"modes", "sources"})
    modes = _fields(data.get("modes", {}), MODE_DOMAINS)
    rows = _table(text, "接入模式")[2]
    updated = {}
    for domain, item in modes.items():
        _fields(item, {"mode", "owner"})
        if domain not in rows:
            raise ValueError(f"sources.md 缺少 {domain}")
        old = rows[domain][1]
        mode = _text(item.get("mode"), "mode")
        owner = _text(item.get("owner", old.get("负责人")), "owner")
        if old.get("接入模式") not in ("待定", mode) or old.get("负责人") not in ("", owner):
            raise ValueError(f"{domain} 与原接入模式或负责人冲突")
        updated[domain] = {"接入模式": mode, "负责人": owner}
    changed = _update_table(text, "接入模式", updated)
    effective = {key: row.get("接入模式") for key, (_, row) in _table(changed, "接入模式")[2].items()}
    records, updates, results, drafts = source_records(changed), {}, [], []
    for item in _array(data.get("sources", [])):
        if not isinstance(item, dict):
            raise ValueError("来源必须是对象")
        sid = _text(item.get("id"), "id")
        if not re.fullmatch(r"SRC-[0-9A-Za-z][0-9A-Za-z-]*", sid) or sid in updates:
            raise ValueError(f"来源编号无效或重复：{sid}")
        old = records.get(sid, {})
        new = _prepare_source(kb, item, old)
        updates[sid] = {"来源编号": sid, **{col: new.get(k, "") for k, col in SOURCE_COLUMNS.items()}}
        if "reference_id" in item:
            drafts.append(_draft(kb, {sid: new}, _reference(item, new, effective), effective))
        elif item.keys() & REFERENCE_FIELDS:
            raise ValueError("同时起草引用时请指定 reference_id")
        previous, revision = old.get("revision", ""), new.get("revision", "")
        results.append(dict(id=sid, previous_revision=previous, revision=revision, status=new["status"],
                            changed=bool(previous and revision != previous)))
    changed = _update_table(changed, "来源编号", updates)
    changes = {kb.kb / "sources.md": changed} if changed != text else {}
    report = _publish(kb, drafts, [], changes, "登记来源 " + "、".join([*updated, *updates]))
    return {**report, "sources": results, "updated": changed != text}


def _source_read(kb, record, sid, anchor, revision, host):
    anchor = _identifier(anchor, "anchor")
    if not record or record["status"] != "available" or not record["revision"]:
        status = record["status"] if record else "未登记"
        raise ValueError(f"{sid} 无法核实（{status}），请检查来源登记与授权")
    method = record["method"].lower()
    revision = _identifier(revision or record["revision"], "revision")
    if revision.lower() in UNVERSIONED:
        raise ValueError("试读需要明确的修订")
    if method in ("git", "raw"):
        status, _, fragment = _local(kb, method, record["location"], revision, anchor)
        if status != "available":
            raise ValueError(f"{sid} 无法读取：{status}")
    else:
        _fields(host, {"id", *SOURCE_COLUMNS, "quote", "quote_allowed"})
        expected = dict(id=sid, location=record["location"], status="available", revision=revision, anchor=anchor)
        if any(host.get(key) != value for key, value in expected.items()):
            raise ValueError("宿主的读取结果与来源、修订或定位不符")
        fragment = _quote(host)
    return dict(ok=True, id=sid, revision=revision, anchor=anchor, fragment=fragment[:MAX_QUOTE],
                truncated=len(fragment) > MAX_QUOTE, changed=revision != record["revision"])


def register(sub):
    sync = sub.add_parser("source-sync", help="登记来源和领域模式，记录本轮核实结果")
    sync.add_argument("--input", type=Path, required=True, help="来源和模式 JSON")
    read = sub.add_parser("source-read", help="按修订和定位试读 Git、raw 或宿主的授权结果")
    read.add_argument("source")
    read.add_argument("--anchor", required=True)
    read.add_argument("--revision")
    read.add_argument("--input", type=Path, help="外部来源的宿主读取结果 JSON")
    intake = sub.add_parser("intake", help="批量起草候选、登记待确认问题或导入经验候选")
    inputs = intake.add_mutually_exclusive_group(required=True)
    inputs.add_argument("--input", type=Path, help="候选和问题 JSON")
    inputs.add_argument("--candidates", type=Path, help="需求的 knowledge/candidates.md")
    for parser in (sync, read, intake):
        parser.set_defaults(intake_command=True)


def dispatch(kb, args):
    kb.require_kb()
    if kb.kb.resolve() != kb.root.resolve() / ".volvra/knowledge":
        raise ValueError("知识库目录重定向")
    text = _file(kb.kb, "sources.md").read_bytes().decode("utf-8")
    data = json.loads(args.input.read_text(encoding="utf-8-sig"), object_pairs_hook=_unique_fields) if args.input else None
    if args.command == "source-sync":
        return _sync(kb, text, data)
    records = source_records(text)
    if args.command == "source-read":
        return _source_read(kb, records.get(args.source), args.source, args.anchor, args.revision, data)
    if args.command == "intake":
        return _intake(kb, records, data, args.candidates)
    raise ValueError(f"未知命令：{args.command}")


LIST_FIELDS = ("modules", "features", "entities", "actions", "aliases", "symbols", "related_entries",
               "requires", "conflicts_with")
OPTIONAL = (*LIST_FIELDS, "level", "review_on", "expires_on", "required", "scope")
CANDIDATE = {"id", "domain", "ownership", "confidence", "sources", "applies_when", "restricted", "supersedes",
             *OPTIONAL}
BODY = {"conclusion", "observation", "inference", "exceptions", "positive", "negative", "verification"}


def _identity(kb, item):
    if not isinstance(item, dict):
        raise ValueError("条目必须是对象")
    eid = _text(item.get("id"), "id")
    match = re.fullmatch(r"KB-([a-z]+)-[0-9]{4}", eid)
    if not match or match[1] not in kb.DOMAINS or item.get("domain", match[1]) != match[1]:
        raise ValueError(f"{eid} 编号或领域错误")
    return eid, match[1]


def _evidence_map(evidence, refs):
    result = {}
    for item in _array(evidence):
        _fields(item, {"source", "id", *SOURCE_COLUMNS, "quote", "quote_allowed", "observation", "observed_at"})
        ref = item.get("source") or f"{item.get('id')}#{item.get('anchor')}@{item.get('revision')}"
        if not isinstance(ref, str) or ref not in refs or ref in result:
            raise ValueError("证据未对应唯一的 sources 引用")
        result[ref] = item
    return result


def _fragment(kb, records, ref, domain, link, proof):
    target, anchor, rev = kb.split_source(ref)
    _identifier(anchor, "定位")
    if target.startswith("SRC-"):
        row = records.get(target)
        if not row or row["status"] != "available" or not rev or rev != row["revision"]:
            raise ValueError(f"{target} 未登记、不可用或修订不符")
        if link and row["domain"] != domain:
            raise ValueError("链接模式需要本领域的权威来源")
        method = row["method"].lower()
        if method in ("git", "raw"):
            status, _, fragment = _local(kb, method, row["location"], rev, anchor)
        else:
            host = {k: v for k, v in proof.items() if k not in ("observation", "observed_at", "source")}
            if not host and anchor == row["anchor"]:
                return ""
            return _source_read(kb, row, target, anchor, rev, host)["fragment"]
    elif link:
        raise ValueError("链接模式只允许引用已登记来源")
    elif target.startswith("workspace/") and not rev:
        fragment = _locate(_file(kb.root, target).read_text(encoding="utf-8-sig"), anchor)
        status = "available" if fragment else "unlocated"
    else:
        method = "raw" if target.startswith("raw/") else "git"
        status, _, fragment = _local(kb, method, target, rev, anchor)
    if status != "available":
        raise ValueError(f"{ref} 无法核实（{status}）")
    return fragment


def _evidence(kb, records, meta, evidence, link):
    refs = _array(meta.get("sources"))
    if not refs or any(not isinstance(r, str) for r in refs) or len(set(refs)) != len(refs):
        raise ValueError("sources 需要非空且不重复的引用列表")
    proofs = _evidence_map(evidence, refs)
    lines = []
    for ref in refs:
        proof = proofs.get(ref, {})
        fragment = _fragment(kb, records, _text(ref, "来源"), meta["domain"], link, proof)
        quote = _quote(proof)
        if quote and quote not in fragment:
            raise ValueError(f"引文与原文不符：{ref}")
        line = f"- {ref}"
        if link and ("observed_at" in proof or "observation" in proof):
            raise ValueError("链接模式不能补写观察")
        if "observed_at" in proof:
            line += " / " + _text(proof["observed_at"], "observed_at")
        if quote:
            line += " / 引文「" + quote + "」"
        if "observation" in proof:
            line += " / 观察 " + _text(proof["observation"], "observation")
        lines.append(line)
    return lines


def _metadata(item, eid, domain, link):
    ownership = "business" if domain in MODE_DOMAINS else "project"
    meta = dict(id=eid, domain=domain, ownership=item.get("ownership", ownership), status="candidate",
                confidence=item.get("confidence", "inferred" if "inference" in item else "unknown"),
                sources=_array(item.get("sources")), applies_when=item.get("applies_when"),
                restricted=item.get("restricted", "none"), confirmed_by="none", confirmed_at="none",
                supersedes=item.get("supersedes", "none"))
    if domain == "domain" and meta["ownership"] != "business":
        raise ValueError("业务规则由业务方确认")
    if "inference" in item and meta["confidence"] == "verified":
        raise ValueError("推断不能标为 verified")
    for key in OPTIONAL:
        if key in item:
            meta[key] = str(item[key]).lower() if key == "required" and isinstance(item[key], bool) else item[key]
    if link:
        meta["reference"] = "true"
    return meta


def _header(meta):
    lines = ["---"]
    for key, value in meta.items():
        if key in LIST_FIELDS or key == "sources":
            lines.append(f"{key}:")
            lines.extend("  - " + _text(v, key) for v in _array(value))
        else:
            lines.append(f"{key}: " + _text(value, key))
    return "\n".join([*lines, "---", ""])


def _draft(kb, records, item, modes):
    eid, domain = _identity(kb, item)
    mode = modes.get(domain)
    if mode == "待定":
        raise ValueError(f"{domain} 尚未决定接入模式，只能登记问题")
    link = mode == "链接"
    _fields(item, (CANDIDATE | {"evidence"}) if link else (CANDIDATE | BODY | {"evidence"}))
    meta = _metadata(item, eid, domain, link)
    header = _header(meta)
    evidence = _evidence(kb, records, meta, item.get("evidence", []), link)
    if link:
        body = ["## 结论", "", *evidence, "", "## 例外与反例", "", "按原文核对。",
                "", "## 怎样核实", "", "按所列修订和定位回原系统核对。"]
    else:
        body = ["## 结论", "", _text(item.get("conclusion"), "conclusion"), "", *evidence]
        for key, label in (("observation", "观察"), ("inference", "推断")):
            if key in item:
                body.append(f"- {label} " + _text(item[key], key))
        body += ["", "## 例外与反例", "", _text(item.get("exceptions", "待确认"), "exceptions")]
        for key, label in (("positive", "应当成立"), ("negative", "必须拒绝")):
            if domain == "domain" or key in item:
                body.append(f"- {label} " + _text(item.get(key), key))
        body += ["", "## 怎样核实", "", _text(item.get("verification"), "verification")]
    return meta, header + "\n" + "\n".join(body) + "\n"


def _capture(kb, records, path):
    """只接收本项目需求目录内完整的经验候选，不采纳文件里的确认或状态变更。"""
    if path.is_absolute():
        path = path.relative_to(kb.root.resolve())
    if not re.fullmatch(r"workspace/[A-Za-z0-9][A-Za-z0-9-]*/knowledge/candidates\.md", path.as_posix()):
        raise ValueError("候选应来自本项目 workspace/<需求标识>/knowledge/candidates.md")
    text = _file(kb.root, path.as_posix()).read_text(encoding="utf-8-sig")
    blocks = re.findall(r"^```markdown[ \t]*\n(.*?)^```[ \t]*$", text, re.M | re.S)
    if len(blocks) != len(re.findall(r"^```markdown[ \t]*$", text, re.M)) or not blocks:
        if not blocks and "本需求没有新增候选" in text and "```" not in text:
            return
        raise ValueError("候选应使用完整的 markdown 围栏")
    for block in blocks:
        meta, body = kb.parse_front_matter(block)
        _fields(meta, CANDIDATE | {"status", "confirmed_by", "confirmed_at"})
        _, domain = _identity(kb, meta)
        if domain not in ("architecture", "code", "quality", "experience"):
            raise ValueError("需求回流只接收架构、代码、质量和经验候选")
        if (meta.get("status") != "candidate" or meta.get("confirmed_by") != "none"
                or meta.get("confirmed_at") != "none"):
            raise ValueError("回流条目不能代人确认")
        if not all(re.search(rf"^## {section}\s*$", body, re.M) for section in ("结论", "例外与反例", "怎样核实")):
            raise ValueError("回流条目缺少正文段落")
        _evidence(kb, records, meta, [], False)
        yield meta, block.rstrip() + "\n"


def _question(kb, item):
    _fields(item, {"id", "domain", "sources", "question", "owner", "impact"})
    if "id" in item:
        subject, domain = _identity(kb, item)
    else:
        subject = domain = _text(item.get("domain"), "domain")
    if domain not in kb.DOMAINS:
        raise ValueError("待确认问题领域无效")
    message = _text(item.get("question"), "缺少事实，请填写 question")
    owner = _text(item.get("owner"), "owner")
    impact = " / " + _text(item["impact"], "impact") if "impact" in item else ""
    return f"- {subject} / {owner} / {message}{impact}"


def _add(changes, path, line, title="", before=""):
    current = changes.get(path)
    if current is None:
        current = path.read_text(encoding="utf-8") if path.exists() else f"# {title}\n"
    if line in current.splitlines():
        return False
    if before and before in current:
        pos = current.index(before)
        changes[path] = current[:pos].rstrip() + "\n" + line + "\n\n" + current[pos:]
    else:
        changes[path] = current.rstrip() + "\n" + line + "\n"
    return True


def _publish(kb, drafts, questions, pending=None, summary=""):
    changes, created, seen = dict(pending or {}), [], set()
    index = kb.kb / "index.md"
    for meta, body in drafts:
        eid, domain = meta["id"], meta["domain"]
        if eid in seen:
            raise ValueError(f"本批次编号重复：{eid}")
        seen.add(eid)
        relative = f"entries/{domain}/{eid}.md"
        path = kb.kb / relative
        if path.exists():
            if path.read_text(encoding="utf-8-sig") != body:
                raise ValueError(f"{eid} 与已有条目冲突，请复核或另建候选")
            continue
        changes[path] = body
        created.append(eid)
        _add(changes, index, f"- [{eid}]({relative})", before="## 整理层")
        _add(changes, kb.kb / f"wiki/{domain}.md", f"- [{eid}](../{relative})", domain)
        _add(changes, index, f"- [{domain}](wiki/{domain}.md)")
    added = sum(_add(changes, kb.kb / "wiki/open-questions.md", line, "待确认问题") for line in questions)
    if added:
        _add(changes, index, "- [待确认问题](wiki/open-questions.md)")
    if changes:
        summary = (summary + f" 新增 {len(created)} 个候选，{added} 个问题 " + "、".join(created)).strip()
        kb.apply_changes(changes, "ingest", summary[:500])
    return {"ok": True, "created": created, "questions_added": added}


def _intake(kb, records, data, candidates):
    modes, _, errors = kb.read_sources()
    if errors:
        raise ValueError("\n".join(errors))
    if candidates is not None:
        return _publish(kb, _capture(kb, records, candidates), [])
    _fields(data, {"entries", "questions"})
    questions = [_question(kb, item) for item in _array(data.get("questions", []))]
    drafts = []
    for item in _array(data.get("entries", [])):
        if not isinstance(item, dict):
            raise ValueError("条目必须是对象")
        if item.get("sources", []) == []:
            questions.append(_question(kb, item))
        else:
            drafts.append(_draft(kb, records, item, modes))
    return _publish(kb, drafts, questions)
