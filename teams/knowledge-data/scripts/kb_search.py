"""按当前需求检索已获准投递的条目。每次调用独立建内存索引，不打开其他知识版本。"""

import json
import re
import stat
from collections import Counter, defaultdict
from contextlib import closing
from pathlib import Path

try:
    import sqlite3
except ImportError:  # 有些 Python 发行版不含 SQLite。
    sqlite3 = None


FIELDS = {"modules": "模块", "features": "功能", "entities": "实体", "actions": "动作",
          "aliases": "别名", "symbols": "符号", "paths": "来源路径"}
WEIGHTS = {"id": 500, **dict.fromkeys(FIELDS, 40), "graph": 30, "related": 20, "text": 1}
LABELS = {"id": "条目编号", **FIELDS, "graph": "代码图谱", "related": "关联条目", "text": "全文"}
STAGE_LEVELS = {
    "L1": ("release-gate",),
    "L2": ("ux-design", "ux-review", "product-acceptance", "test-planning", "test-case-review"),
    "L3": ("tech-design", "tech-review", "design-challenge"),
    "L4": ("implementation", "engineering-review", "build-check", "verification", "fix", "quality-review"),
}
IDENTIFIER = re.compile(r"(?<![./:A-Za-z0-9_-])[A-Za-z_][A-Za-z0-9_]*(?:[./-][A-Za-z0-9_]+)*")
WORDS = re.compile(r"[\u3400-\u9fff]+|[a-zA-Z0-9_]+")
PARTS = re.compile(r"[A-Z]+(?=[A-Z][a-z]|$)|[A-Z]?[a-z]+|[A-Z]+|[0-9]+")
REFERENCE = re.compile(r"\b(?:KB-[a-z]+-\d{4}|SRC-[A-Za-z0-9-]+)\b", re.ASCII | re.I)


def level(meta):
    """L0 由插件提供。旧条目按领域推断层级，显式标注优先。"""
    return meta.get("level") or {"code": "L4", "architecture": "L3"}.get(meta.get("domain"), "L2")


def _read_optional(path):
    # 固定文件名仍可能通过目录联接、符号链接或硬链接指向其他阶段。
    try:
        if path.resolve() != path:
            raise ValueError(f"{path.name} 不允许重定向")
        info = path.lstat()
        if not stat.S_ISREG(info.st_mode) or info.st_nlink > 1:
            raise ValueError(f"{path.name} 必须是独立的普通文件")
        return path.read_text(encoding="utf-8-sig")
    except FileNotFoundError:
        return None
    except (OSError, UnicodeError, RuntimeError) as exc:
        raise ValueError(f"无法读取 {path.name}") from exc


def _strings(values):
    return isinstance(values, list) and all(isinstance(s, str) and s.strip() for s in values)


def _scope(text):
    try:
        data = json.loads(text)
    except (ValueError, RecursionError) as exc:
        raise ValueError("阶段检索范围不是有效 JSON") from exc
    if (not isinstance(data, dict) or not isinstance(data.get("query", ""), str)
            or data.keys() - FIELDS.keys() - {"query"}):
        raise ValueError("阶段检索范围只接受 query 字符串和检索字段列表")
    for key in FIELDS:
        if not _strings(data.get(key, [])):
            raise ValueError(f"阶段检索范围 {key} 应为非空字符串组成的列表")
    return data


def _graph_seeds(scope, text):
    # 显式的图谱查询词在前，保留代码大小写。仅允许标识符或项目相对路径。
    values = [value for key in ("symbols", "modules", "paths") for value in scope.get(key, [])]
    values.extend(IDENTIFIER.findall(REFERENCE.sub(" ", text.replace("\\", "/"))))
    seeds = {}
    for value in values:
        term = value.strip().replace("\\", "/")
        if term.casefold().startswith(("workspace/", "qa/")) or ".." in term:
            continue
        if re.fullmatch(r"[\w$](?:[\w$./-]|::)*", term):
            seeds[term] = None
    return list(seeds)


def context(root, rid, stage, query=""):
    """只取本需求的 PRD 与当前阶段的检索提示。paths 是查询词，不作文件输入。"""
    if not all(re.fullmatch("[A-Za-z0-9][A-Za-z0-9-]*", name) for name in (rid, stage)):
        raise ValueError("需求标识和阶段名只能包含字母、数字和短横线")
    folder = Path(root).resolve() / "workspace" / rid
    raw = _read_optional(folder / "context" / f"{stage}.scope.json")
    scope = _scope(raw) if raw is not None else {}
    prd = _read_optional(folder / "prd.md")
    text = "\n".join(part for part in (query, scope.get("query"), prd) if part)
    values = [value for key in FIELDS for value in scope.get(key, [])]
    return {"stage": stage, "query": "\n".join([text, *values]).strip(), "seeds": _graph_seeds(scope, text)}


def _tokens(text):
    """中文按相邻双字切分，英文同时保留完整标识符和驼峰、下划线分词。"""
    for word in WORDS.findall(REFERENCE.sub(" ", text)):
        if word[0] >= "\u3400":
            for i in range(len(word) - 1):
                yield word[i:i + 2]
        elif len(word) > 1 and word.strip("_"):
            yield word.lower()
            for part in PARTS.findall(word):
                if len(part) > 1 and part != word:
                    yield part.lower()


def _document(item):
    meta = item["meta"]
    fields = [value for key in FIELDS for value in meta.get(key, [])]
    return " ".join(_tokens(" ".join([meta.get("applies_when", ""), *fields, item["body"]])))


def _bm25(items, docs, terms):
    scores = Counter()
    with closing(sqlite3.connect(":memory:")) as db:
        db.execute("""CREATE VIRTUAL TABLE kb USING fts5(words, tokenize="unicode61 tokenchars '_'")""")
        db.executemany("INSERT INTO kb(rowid, words) VALUES (?, ?)", enumerate(docs, 1))
        # 词元只含汉字、字母、数字或下划线。引号隔离关键字，长查询分批累加各词的 BM25。
        for start in range(0, len(terms), 256):
            match = " OR ".join(f'"{term}"' for term in terms[start:start + 256])
            rows = db.execute("SELECT rowid, -bm25(kb) FROM kb WHERE kb MATCH ?", (match,))
            for row, score in rows:
                scores[items[row - 1]["id"]] += score
    return scores


def _fulltext(items, query):
    terms = set(_tokens(query))
    if not items or not terms:
        return {}, "structured"
    docs = [_document(item) for item in items]
    shared = sorted({term for doc in docs for term in terms.intersection(doc.split())})
    if not shared:
        return {}, "structured"
    if sqlite3:
        try:
            return _bm25(items, docs, shared), "fts5-bm25"
        except sqlite3.OperationalError as exc:
            if "no such module: fts5" not in str(exc).lower():
                raise
    scores = {item["id"]: len(terms.intersection(doc.split())) for item, doc in zip(items, docs)}
    return scores, "tokens"


def _normalized(value):
    return value.strip().replace("\\", "/").casefold()


def _index(items):
    """索引字段值到条目编号。来源只用路径或登记编号，不读取文件和外部原文。"""
    index = defaultdict(lambda: defaultdict(set))
    for item in items:
        key, meta = item["id"], item["meta"]
        index[_normalized(key)]["id"].add(key)
        for field in FIELDS:
            for value in meta.get(field, []):
                index[_normalized(value)][field].add(key)
        for ref in meta.get("sources", []):
            target, _, anchor = ref.rsplit("@", 1)[0].partition("#")
            index[_normalized(target)]["paths"].add(key)
            if anchor and not target.startswith(("SRC-", "workspace/", "raw/")) and IDENTIFIER.fullmatch(anchor):
                index[_normalized(anchor)]["symbols"].add(key)
    return index


def _contains(query, term):
    if term not in query:
        return False
    # 中文词可紧邻英文，避免把 pay 当成 repay 或把 SRC-pay 当成 SRC-pay-sheet。
    before = r"(?<![a-z0-9_-])" if term[0].isascii() else ""
    after = r"(?![a-z0-9_-])" if term[-1].isascii() else ""
    return re.search(before + re.escape(term) + after, query) is not None


def _matches(items, query, related):
    """查找直接命中和图谱命中。"""
    hits = defaultdict(set)
    for term, fields in _index(items).items():
        if not term:
            continue
        direct = _contains(query, term)
        for field, ids in fields.items():
            if direct:
                for key in ids:
                    hits[key].add(field)
            if term in related and field in ("paths", "symbols", "modules"):
                for key in ids:
                    hits[key].add("graph")
    return hits


def _expand(items, matches):
    """只沿最初命中的条目扩展一跳，关联边不能恢复被筛除的条目。"""
    direct = set(matches)
    visible = {item["id"] for item in items}
    for item in items:
        key = item["id"]
        for linked in item["meta"].get("related_entries", []):
            if linked in direct and key not in direct:
                matches[key].add("related")
            if key in direct and linked in visible and linked not in direct:
                matches[linked].add("related")


def _score(item, matches, text_weight, stage):
    # 编号优先。精确字段 > 图谱 > 关联 > 纯全文。层级只在已命中时微调。
    score = sum(WEIGHTS[key] for key in matches) + 15 * text_weight
    reasons = [LABELS[key] for key in LABELS if key in matches]
    layer = level(item["meta"])
    if matches and stage in STAGE_LEVELS.get(layer, ()):
        score += 2
        reasons.append(f"阶段偏好 {layer}")
    if item.get("required"):
        reasons.insert(0, "必需条目")
    return {**item, "score": round(score, 6), "matched": bool(matches), "reasons": reasons}


def _legacy_order(row, domains):
    domain = row["meta"]["domain"]
    return domains.index(domain) if domain in domains else len(domains), row["id"]


def rank(items, context, domains, related=()):
    """调用方先按版本、状态和可见范围过滤。返回排好序的副本，保留全部候选。"""
    query = context.get("query", "").strip()
    graph = {_normalized(value) for value in related}
    matches, weights, engine = defaultdict(set), {}, "none"
    if query or graph:
        weights, engine = _fulltext(items, query)
        matches = _matches(items, _normalized(query), graph)
        for key, weight in weights.items():
            if weight:
                matches[key].add("text")
        _expand(items, matches)
    maximum = max(weights.values(), default=0) or 1
    ranked = [_score(item, matches[item["id"]], weights.get(item["id"], 0) / maximum,
                     context.get("stage")) for item in items]
    ranked.sort(key=lambda row: (not row.get("required"), -row["score"], _legacy_order(row, domains)))
    return ranked, engine


def _labels(sample):
    if not isinstance(sample, dict) or not _strings([sample.get("stage"), sample.get("query")]):
        raise ValueError("每个评测样本都需要 stage 和 query")
    if not _strings(sample.get("expected")) or not _strings(sample.get("forbidden", [])):
        raise ValueError("评测样本的 expected 和可选的 forbidden 应为编号列表")
    expected, forbidden = set(sample["expected"]), set(sample.get("forbidden", []))
    if expected & forbidden:
        raise ValueError("同一个条目不能既是预期条目又是禁投条目")
    return expected, forbidden


def _metrics(counts):
    hits, expected, delivered = counts["hits"], counts["expected"], counts["delivered"]
    return {
        "hits": hits, "expected": expected, "delivered": delivered,
        "missed": expected - hits, "irrelevant": delivered - hits, "restricted": counts["restricted"],
        "recall": hits / expected if expected else None,
        "precision": hits / delivered if delivered else None,
        "irrelevant_ratio": (delivered - hits) / delivered if delivered else None,
    }


def evaluate(items, samples, domains, k=10):
    """同一可见语料上比较旧顺序和检索前 k 项。只汇总计数，不输出样本、原文或编号。"""
    if type(k) is not int or k < 1 or not isinstance(samples, list) or not samples:
        raise ValueError("评测需要非空样本列表和正整数 k")
    baseline = sorted(items, key=lambda row: _legacy_order(row, domains))
    totals = {"baseline": Counter(), "ranked": Counter()}
    for sample in samples:
        expected, forbidden = _labels(sample)
        ranked, _ = rank(items, sample, domains)
        relevant = [row for row in ranked if row["matched"] or row.get("required")]
        for name, rows in (("baseline", baseline), ("ranked", relevant)):
            selected = {row["id"] for row in rows[:k]}
            totals[name].update(hits=len(selected & expected), expected=len(expected),
                                delivered=len(selected), restricted=len(selected & forbidden))
    return {"samples": len(samples), "k": k, **{name: _metrics(data) for name, data in totals.items()}}
