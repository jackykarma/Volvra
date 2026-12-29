"""入口材料的路径与读取、评审轮次和澄清编号。"""
import re

import document_history
import quality_gates

PRIMARY = {"change": "change.md", "brief": "prd.md", "full": "prd.md", "defect": "bug.md"}
CLARIFICATION = "requirement-clarification.md"
REVIEW = "prd-review.md"
ALIASES = {name: "volvra-" + name for name in (REVIEW, CLARIFICATION, "requirement-analysis.md")}
ROUND = re.compile(r"^## 评审记录(?:[ \t]+.*)?$", re.M)
LINK = re.compile(r"〔澄清[ \t]+([^〕\n]+)〕")


def primary_path(state):
    if "routing" not in state:
        return "prd.md"
    profile = state["routing"]["entry_profile"]
    if profile not in PRIMARY:
        raise ValueError(f"未知入口格式 {profile}")
    return PRIMARY[profile]


def read_material(req, name):
    try:
        text = document_history.local(req, name).read_text(encoding="utf-8-sig")
    except (OSError, document_history.HistoryError) as exc:
        raise ValueError(f"缺少或无法读取 {name}，请检查文件及路径") from exc
    if not text.strip():
        raise ValueError(f"{name} 为空")
    return text


def paths(req, entry, legacy=False):
    """缺省走新名称。两份都在时返回两份，入口报错，运行中则触发修订。"""
    files = []
    for name in entry["artifacts"] + ([] if legacy else entry.get("optional_artifacts", [])):
        old = ALIASES.get(name)
        if old and (req / old).is_file():
            files.append(old)
            if legacy or not (req / name).is_file():
                continue
        if name in entry["artifacts"] or (req / name).is_file():
            files.append(name)
    return files


def prior_text(req, git, state, name):
    docs = state.get("documents", {})
    for record in reversed(docs.get("records", [])):
        if record["stage"] != "requirements":
            continue
        for rel in (name, ALIASES[name]):
            if rel in record["files"]:
                content = document_history.read(req, git, docs, record["files"][rel])
                return content.decode("utf-8-sig").replace("\r\n", "\n")
        break
    return None


def latest_review(text):
    return ROUND.split(text)[-1]


def table(text, section):
    """返回指定章节的数据行，跳过标题和分隔行。"""
    match = re.search(rf"^## {section}[.、][^\n]*\n(.*?)(?=^## |\Z)", text, re.M | re.S)
    if not match:
        return []
    lines = [line.strip() for line in match[1].splitlines() if line.strip().startswith("|")]
    return [[cell.strip() for cell in re.split(r"(?<!\\)\|", line.strip("|"))]
            for line in lines[1:] if not re.match(r"^\|\s*:?-+", line)]


def clarification_errors(text, previous, prd, strict):
    errors = []
    if text is None:
        if previous is not None or LINK.search(prd):
            errors.append("缺少已登记或 PRD 引用的澄清记录")
        return errors
    if not text.strip():
        return ["澄清记录为空"]
    if strict and not re.search(r"状态[：:]\s*可进入 PRD(?:\s|$)", text.split("## ", 1)[0]):
        errors.append("澄清记录头部状态须为“可进入 PRD”")
    answers = table(text, 2)
    old = table(previous or "", 2)
    if answers[:len(old)] != old:
        errors.append("已有问答不得删除、重排或改写，请在澄清记录中追加更正")
    answer_ids = {row[0] for row in answers}
    if len(answer_ids) != len(answers) or "" in answer_ids:
        errors.append("问答编号为空或重复")
    if strict and any(len(row) < 6 or not all((row[1], row[3], row[4], row[5])) for row in answers):
        errors.append("问答记录须保留问题、回答原话、回答人和时间")
    rows = table(text, 1)
    ids = {row[0] for row in rows}
    if len(ids) != len(rows) or "" in ids or (strict and not rows):
        errors.append("澄清清单为空，或编号为空、重复")
    # 独立完整性评审发生在 PRD 之前，此时只检查清单和问答。
    refs = set(LINK.findall(prd or ""))
    for item in sorted(refs - ids):
        errors.append(f"PRD 引用了不存在的澄清项 {item}")
    for row in rows:
        if len(row) < 6:
            errors.append(f"澄清项 {row[0]} 缺少状态、结论或依据")
            continue
        item, status = row[0], row[3]
        if item in refs and status in ("已替代", "不适用"):
            errors.append(f"PRD 仍引用{status}的澄清项 {item}")
        if status in ("待问", "暂缓") or (strict and status not in (
            "已明确", "不适用", "挂起", "授权给工程", "授权给体验", "AI 假设", "已替代"
        )):
            errors.append(f"澄清项 {item} 状态待处理：{status}")
        if strict and status not in ("不适用", "已替代"):
            if prd is not None and item not in refs:
                errors.append(f"PRD 缺少澄清项 {item} 的引用〔澄清 {item}〕")
            if not row[4] or not row[5]:
                errors.append(f"澄清项 {item} 缺少结论或依据")
            for question in re.findall(r"Q-\d+", row[5]):
                if question not in answer_ids:
                    errors.append(f"澄清项 {item} 引用了不存在的问答 {question}")
    for row in table(text, 3):
        if row[-1] in ("是", "阻塞", "阻塞开工"):
            errors.append(f"挂起项 {row[0]} 仍阻塞开工")
    return errors


def check(req, git, state, files, prd, review):
    errors = []
    for name, old in ALIASES.items():
        if name in files and old in files:
            errors.append(f"{name} 和 {old} 同时存在，请合并为一份")
    for name in files:
        if (req / name).is_file() and not (req / name).stat().st_size:
            errors.append(f"入口文件为空：{name}")
    previous = prior_text(req, git, state, REVIEW)
    if previous and ROUND.search(previous) and review.rstrip() != previous.rstrip():
        prefix = previous.rstrip() + "\n"
        if not review.startswith(prefix) or not ROUND.match(review[len(prefix):].lstrip()):
            errors.append("请保留上一轮评审原文，在文件末尾追加评审记录")
    name = next((p for p in (CLARIFICATION, ALIASES[CLARIFICATION]) if p in files), None)
    text = (req / name).read_text(encoding="utf-8-sig") if name else None
    previous = prior_text(req, git, state, CLARIFICATION)
    return errors + clarification_errors(text, previous, prd, name == CLARIFICATION)


RETIRED_CLAUSE = re.compile(
    r"[\s*`：:|]*(?:（已删除）|\(已删除\)|【已删除】|\[已删除\]|已删除(?=[*`\s]*(?:\||$)))"
)


def section_text(text, number):
    """取出 `## <number>.` 或 `## <number>、` 开头的章节正文，直到下一个二级标题。"""
    match = re.search(rf"^## {number}[.、][^\n]*\n", text, re.M)
    if not match:
        return ""
    rest = text[match.end():]
    following = re.search(r"^## ", rest, re.M)
    return rest[: following.start()] if following else rest


def prd_clause_ids(section):
    ids = []
    for line in section.splitlines():
        for match in quality_gates.CLAUSE_PATTERN.finditer(line):
            # 仅剔除编号后的明确状态，保留“已删除的照片”等业务描述及同行的其他条款。
            if RETIRED_CLAUSE.match(line, match.end()):
                continue
            found = match.group()
            if found not in ids:
                ids.append(found)
    return ids


def split_row(line):
    return [cell.strip() for cell in line.strip().strip("|").split("|")]


def table_column(section, column):
    lines = [line.strip() for line in section.splitlines() if line.strip().startswith("|")]
    header_index = next((i for i, line in enumerate(lines) if column in split_row(line)), None)
    if header_index is None:
        return []
    col = split_row(lines[header_index]).index(column)
    rows = []
    for line in lines[header_index + 1:]:
        if re.match(r"^\|\s*:?-{3,}", line):
            continue
        cells = split_row(line)
        if col < len(cells):
            rows.append((cells[0], cells[col]))
    return rows
