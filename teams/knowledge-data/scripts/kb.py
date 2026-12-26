"""
/*********************************************************************************
 ** Copyright (C), 2019-2029, limao
 ** All rights reserved.
 **
 ** File: - kb.py
 ** Description: 项目知识库脚本。初始化目录骨架，检查条目格式与引用，找出可能过时的条目，按阶段组装上下文包。
 ** Version: 1.0
 ** Date: 2026/12/25
 ** Author: limao
 **
 ** ------------------------------- Revision History: ----------------------------
 ** <author> <date> <version> <desc>
 ** ------------------------------------------------------------------------------
 ** limao 2026/12/25 1.0 INIT
 *********************************************************************************/
"""

import argparse
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from datetime import datetime
from pathlib import Path

import kb_graph
import kb_intake
import kb_search
import kb_lifecycle
import kb_delivery

SCRIPT_DIR = Path(__file__).resolve().parent
TEMPLATE_DIR = SCRIPT_DIR.parent / "templates" / "knowledge"
KB_DIR = ".volvra/knowledge"
DOMAINS = ("product", "domain", "ux", "ui", "architecture", "code", "quality", "experience")
MODE_DOMAINS = ("product", "domain", "ux", "ui")
MODES = ("链接", "聚合", "共建", "待定")
LINK_MODE = "链接"
STATUSES = ("candidate", "active", "stale", "superseded", "retired")
PROFILE_STATUSES = ("candidate", "active")
CONFIDENCES = ("verified", "inferred", "unknown")
OWNERSHIPS = ("project", "business")
RESTRICTED = ("none", "quality")
REQUIRED_KEYS = (
    "id", "domain", "ownership", "status", "confidence", "sources",
    "applies_when", "restricted", "confirmed_by", "confirmed_at", "supersedes",
)
PROFILE_KEYS = ("status", "base_commit", "profile_version", "confirmed_by", "confirmed_at")
ID_PATTERN = re.compile(r"KB-([a-z]+)-(\d{4})")
SRC_ID_PATTERN = re.compile(r"SRC-[0-9A-Za-z][0-9A-Za-z-]*")
COMMIT_PATTERN = re.compile(r"[0-9a-f]{7,40}")
RID_PATTERN = re.compile(r"[A-Za-z0-9][A-Za-z0-9-]*")
LINK_PATTERN = re.compile(r"\[[^\]]*\]\(([^)\s]+)\)")
COMMENT_PATTERN = re.compile(r"<!--.*?-->", re.S)
SEPARATOR_CELL = re.compile(r":?-{3,}:?")
NONE_VALUES = ("", "none", "无")
DEFAULT_MAX_CHARS = 60000
STALE_NOTE = "可能过时"


class KbError(ValueError):
    """知识库命令无法执行时抛出，main 会把它转成失败输出。"""


class GitOps:
    """通过 git 命令读取指定提交中的文件和改动。"""

    def __init__(self, root):
        self.root = Path(root)

    def _run(self, *args):
        return subprocess.run(
            ["git", *args], cwd=self.root, capture_output=True, text=True, encoding="utf-8", errors="replace",
            env={**os.environ, "GIT_NO_LAZY_FETCH": "1", "GIT_TERMINAL_PROMPT": "0"}
        )

    def commit_exists(self, rev):
        return self._run("cat-file", "-e", f"{rev}^{{commit}}").returncode == 0

    def path_exists(self, rev, path):
        return self._run("cat-file", "-e", f"{rev}:{path}").returncode == 0

    def show(self, rev, path):
        result = self._run("show", f"{rev}:{path}")
        if result.returncode != 0:
            raise KbError(f"读取 {rev}:{path} 失败：{result.stderr.strip()}")
        return result.stdout

    def knowledge_snapshot(self, rev):
        """只批量读取依据层和来源表，既不加载 raw 材料，也不以当前索引替代固定提交。"""
        if not COMMIT_PATTERN.fullmatch(rev):
            raise KbError("知识版本无效")
        listing = self._run("ls-tree", "-rz", rev, "--", f"{KB_DIR}/profile.md",
                            f"{KB_DIR}/sources.md", f"{KB_DIR}/entries")
        if listing.returncode:
            raise KbError(f"无法列出固定知识版本 {rev}")
        objects = {}
        for line in listing.stdout.split("\0"):
            info, _, path = line.partition("\t")
            if not path.endswith(".md"):
                continue
            mode, kind, oid = info.split()
            if kind != "blob" or not mode.startswith("100"):
                raise KbError("知识依据必须为普通文件")
            objects[path] = oid
        data = subprocess.run(["git", "cat-file", "--batch"], cwd=self.root, capture_output=True,
                              env={**os.environ, "GIT_NO_LAZY_FETCH": "1", "GIT_TERMINAL_PROMPT": "0"},
                              input="".join(f"{oid}\n" for oid in objects.values()).encode("ascii"))
        if data.returncode:
            raise KbError(f"无法批量读取固定知识版本 {rev}")
        stream = io.BytesIO(data.stdout)
        snapshot = {}
        for path, oid in objects.items():
            header = stream.readline().decode("ascii").split()
            if len(header) != 3 or header[:2] != [oid, "blob"]:
                raise KbError(f"缺少知识对象：{path}")
            text = stream.read(int(header[2])).decode("utf-8-sig")
            if stream.read(1) != b"\n":
                raise KbError(f"知识对象不完整：{path}")
            snapshot[path] = text.replace("\r\n", "\n")
        return snapshot

    def head(self):
        result = self._run("rev-parse", "--verify", "HEAD")
        return result.stdout.strip() if result.returncode == 0 else None

    def resolve_commit(self, value):
        if not COMMIT_PATTERN.fullmatch(value):
            raise KbError("代码版本需为提交号")
        result = self._run("rev-parse", "--verify", f"{value}^{{commit}}")
        if result.returncode:
            raise KbError(f"代码提交不存在：{value}")
        return result.stdout.strip()

    def changed_files(self, since, through="HEAD"):
        result = self._run("diff", "--no-renames", "--name-only", "-z", since, through)
        if result.returncode:
            raise KbError("无法读取版本差异")
        return set(result.stdout.rstrip("\0").split("\0")) - {""}

    def changed_since(self, rev, path):
        """rev 之后到 HEAD 之间 path 有改动时返回 True，无法比较时返回 None。"""
        result = self._run("diff", "--name-only", "-z", rev, "HEAD", "--", path)
        if result.returncode != 0:
            return None
        return bool(result.stdout.strip("\0"))


def read_text(path):
    return path.read_text(encoding="utf-8-sig")


def atomic_write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = tempfile.NamedTemporaryFile(dir=path.parent, delete=False)
    try:
        with tmp:
            tmp.write(data)
        os.replace(tmp.name, path)
    finally:
        Path(tmp.name).unlink(missing_ok=True)


def write_json(path, data):
    atomic_write(path, (json.dumps(data, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))


def is_none(value):
    return isinstance(value, str) and value.strip().lower() in NONE_VALUES


def parse_front_matter(text):
    """解析开头的元数据块，只支持“键: 值”和单层列表。返回 (元数据, 正文)。"""
    lines = text.lstrip("\ufeff").splitlines()
    if not lines or lines[0].strip() != "---":
        raise ValueError("缺少开头的元数据块")
    meta = {}
    key = None
    for index, line in enumerate(lines[1:], start=2):
        if line.strip() == "---":
            return meta, "\n".join(lines[index:])
        if not line.strip():
            continue
        item = re.match(r"^\s+-\s*(.*)$", line)
        if item:
            if key is None or not isinstance(meta.get(key), list):
                raise ValueError(f"第 {index} 行的列表项没有所属的键")
            meta[key].append(item.group(1).strip())
            continue
        pair = re.match(r"^([A-Za-z_][A-Za-z0-9_]*):\s*(.*)$", line)
        if not pair:
            raise ValueError(f"第 {index} 行不是“键: 值”格式")
        key, value = pair.group(1), pair.group(2).strip()
        if key in meta:
            raise ValueError(f"第 {index} 行重复字段 {key}")
        meta[key] = value if value else []
    raise ValueError("元数据块没有结束的 ---")


def replace_status(text, status):
    """只改元数据块里的 status 行。"""
    lines = text.splitlines(keepends=True)
    for index, line in enumerate(lines[1:], start=1):
        if line.strip() == "---":
            break
        if re.match(r"^status:", line):
            ending = "\n" if line.endswith("\n") else ""
            lines[index] = f"status: {status}{ending}"
            return "".join(lines)
    raise ValueError("元数据块中没有 status")


def split_source(ref):
    """把“目标#定位@修订”拆成 (目标, 定位, 修订)。"""
    body, sep, rev = ref.rpartition("@")
    if not sep:
        body, rev = ref, ""
    target, _, anchor = body.partition("#")
    return target.strip(), anchor.strip(), rev.strip()


def source_kind(target):
    if target.startswith("wiki/") or target.startswith(f"{KB_DIR}/wiki/"):
        return "wiki"
    if SRC_ID_PATTERN.fullmatch(target):
        return "registered"
    if target.startswith("raw/"):
        return "raw"
    if target.startswith("workspace/"):
        return "workspace"
    return "repo"


def split_row(line):
    return [cell.strip() for cell in line.strip().strip("|").split("|")]


def markdown_tables(text):
    """按表头把 Markdown 表格解析成字典列表。"""
    tables = []
    current = None
    for raw in COMMENT_PATTERN.sub("", text).splitlines():
        line = raw.strip()
        if not line.startswith("|"):
            current = None
            continue
        cells = split_row(line)
        if current is None:
            current = {"header": cells, "rows": []}
            tables.append(current)
        elif all(SEPARATOR_CELL.fullmatch(cell) for cell in cells):
            continue
        else:
            current["rows"].append(dict(zip(current["header"], cells)))
    return tables


class Knowledge:
    DOMAINS = DOMAINS
    parse_front_matter = staticmethod(parse_front_matter)
    split_source = staticmethod(split_source)

    def __init__(self, root, git):
        self.root = Path(root)
        self.git = git
        self.kb = self.root / KB_DIR

    def require_kb(self):
        if not self.kb.is_dir():
            raise KbError(f"{KB_DIR} 不存在，先运行 init")

    def rel(self, path):
        return path.relative_to(self.kb).as_posix()

    def init(self):
        if not TEMPLATE_DIR.is_dir():
            raise KbError(f"找不到模板目录 {TEMPLATE_DIR}")
        created = []
        for src in sorted(TEMPLATE_DIR.rglob("*")):
            if not src.is_file():
                continue
            dest = self.kb / src.relative_to(TEMPLATE_DIR)
            if dest.exists():
                continue
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(src, dest)
            created.append(self.rel(dest))
        for name in ("raw", "wiki", *(f"entries/{domain}" for domain in DOMAINS)):
            folder = self.kb / name
            if folder.exists():
                continue
            folder.mkdir(parents=True)
            (folder / ".gitkeep").touch()
            created.append(f"{name}/")
        return created

    def snapshot(self):
        """覆盖构造变更前的读取窗口，防止旧复核结果覆盖并发提交的撤销。"""
        return {self.rel(path): (stat.st_ino, stat.st_size, stat.st_mtime_ns)
                for path in self.kb.rglob("*")
                if path.is_file() and path.name not in (".write.lock", "index.json")
                for stat in (path.stat(),)}

    def watch(self):
        self._observed = self.snapshot()

    def apply_changes(self, changes, operation, summary):
        """同批写入条目和日志，校验失败时恢复原文件。"""
        if not changes:
            return
        self.require_kb()
        log = self.kb / "log.md"
        root = self.kb.resolve()
        if root != self.root.resolve() / KB_DIR:
            raise ValueError("知识库目录不能指向其他位置")
        for path in [*changes, log, self.kb / "index.json"]:
            if not path.resolve().is_relative_to(root) or path.resolve() != root / path.relative_to(self.kb):
                raise ValueError(f"写入位置越界或链接重定向：{path}")
        if not re.fullmatch("[a-z-]+", operation) or len(summary) > 500 or len(summary.splitlines()) != 1:
            raise ValueError("操作日志需要操作名和单行摘要")
        lock = self.kb / ".write.lock"
        try:
            handle = lock.open("x")
        except FileExistsError as exc:
            raise ValueError("知识库正在写入，先核实 .write.lock") from exc
        try:
            expected = getattr(self, "_observed", None)
            self._observed = None
            if expected is not None and self.snapshot() != expected:
                raise ValueError("知识库在准备期间有变化，请重新读取后复核")
            before = {p: p.read_bytes() if p.exists() else None for p in [*changes, log]}
            previous = read_text(log) if log.exists() else "# 知识库日志"
            addition = f"\n\n## [{datetime.now():%Y-%m-%d}] {operation} | {summary}\n"
            pending = {**changes, log: previous.rstrip() + addition}
            written = []
            try:
                for path, content in pending.items():
                    atomic_write(path, content.encode("utf-8"))
                    written.append(path)
                errors = self.check()
                if errors:
                    raise ValueError("\n".join(errors))
            except BaseException:
                for path in reversed(written):
                    if before[path] is None:
                        path.unlink(missing_ok=True)
                    else:
                        atomic_write(path, before[path])
                raise
        finally:
            handle.close()
            lock.unlink(missing_ok=True)

    def entry_files(self):
        base = self.kb / "entries"
        return sorted(base.rglob("*.md")) if base.is_dir() else []

    def load_entries(self):
        """返回 (条目列表, 解析错误)。条目是 (相对路径, 元数据, 正文)。"""
        entries, errors = [], []
        for path in self.entry_files():
            rel = self.rel(path)
            try:
                meta, body = parse_front_matter(read_text(path))
            except ValueError as exc:
                errors.append(f"{rel}：{exc}")
                continue
            entries.append((rel, meta, body))
        return entries, errors

    def read_sources(self):
        """返回 (各领域接入模式, 已登记来源编号到领域的映射, 错误)。"""
        path = self.kb / "sources.md"
        if not path.is_file():
            return {}, {}, ["缺少 sources.md"]
        modes, registered, errors = {}, {}, []
        for table in markdown_tables(read_text(path)):
            header = table["header"]
            if "领域" in header and "接入模式" in header:
                for row in table["rows"]:
                    modes[row.get("领域", "")] = row.get("接入模式", "")
            if "来源编号" in header:
                for row in table["rows"]:
                    sid = row.get("来源编号", "")
                    if SRC_ID_PATTERN.fullmatch(sid):
                        if sid in registered:
                            errors.append(f"sources.md：重复来源编号 {sid}")
                        registered[sid] = row.get("领域", "")
                    elif not is_none(sid):
                        errors.append(f"sources.md：来源编号 {sid} 格式不对，应为 SRC-<编号>")
        for domain in MODE_DOMAINS:
            mode = modes.get(domain)
            if mode is None:
                errors.append(f"sources.md：领域 {domain} 没有登记接入模式")
            elif mode not in MODES:
                errors.append(f"sources.md：领域 {domain} 的接入模式“{mode}”应为 {'、'.join(MODES)} 之一")
            elif mode == LINK_MODE and domain not in registered.values():
                errors.append(f"sources.md：领域 {domain} 是链接模式，但没有登记来源")
        return modes, registered, errors

    def read_profile(self):
        path = self.kb / "profile.md"
        if not path.is_file():
            return None, ["缺少 profile.md"]
        try:
            meta, _ = parse_front_matter(read_text(path))
        except ValueError as exc:
            return None, [f"profile.md：{exc}"]
        return meta, []

    def check_profile(self, meta=None, *, require_active=False, check_base=True):
        """检查当前或指定版本的画像。流程校验字段时由自己的 Git 接口核对基线。"""
        if meta is None:
            meta, errors = self.read_profile()
            if errors:
                return errors
        missing = [key for key in PROFILE_KEYS if key not in meta]
        if missing:
            return [f"profile.md：缺少字段 {', '.join(missing)}"]
        errors = []
        status = meta["status"]
        if status not in PROFILE_STATUSES:
            errors.append(f"profile.md：status 应为 {' 或 '.join(PROFILE_STATUSES)}")
        elif require_active and status != "active":
            errors.append("profile.md：项目画像尚未经负责人确认生效，请确认后将 status 改为 active")
        base = meta["base_commit"]
        if not isinstance(base, str) or (is_none(base) and (require_active or status == "active")):
            errors.append("profile.md：生效的画像必须写明 base_commit")
        elif check_base and not is_none(base) and not self.git.commit_exists(base):
            errors.append(f"profile.md：base_commit {base} 在仓库中不存在")
        if status == "active":
            if not str(meta["profile_version"]).isdigit() or int(meta["profile_version"]) < 1:
                errors.append("profile.md：生效的画像 profile_version 应为不小于 1 的整数")
            errors.extend(self.check_confirmation("profile.md", meta))
        return errors

    @staticmethod
    def check_confirmation(rel, meta):
        errors = []
        if not isinstance(meta.get("confirmed_by"), str) or is_none(meta["confirmed_by"]):
            errors.append(f"{rel}：生效前必须写明确认人 confirmed_by")
        if not kb_lifecycle.real_date(meta.get("confirmed_at", "")):
            errors.append(f"{rel}：confirmed_at 应为 yyyy-MM-dd 格式的确认日期")
        return errors

    def check_source(self, rel, ref, registered):
        target, _, rev = split_source(ref)
        kind = source_kind(target)
        if not target:
            return [f"{rel}：来源“{ref}”缺少路径"]
        if kind == "wiki":
            return [f"{rel}：依据不能引用整理层 {target}"]
        if kind == "registered":
            return [] if target in registered else [f"{rel}：来源 {target} 没有在 sources.md 登记"]
        if kind == "raw":
            return [] if (self.kb / target).is_file() else [f"{rel}：原始资料 {target} 不存在"]
        if rev:
            if not COMMIT_PATTERN.fullmatch(rev) or not self.git.commit_exists(rev):
                return [f"{rel}：引用的提交 {rev} 在仓库中不存在"]
            if not self.git.path_exists(rev, target):
                return [f"{rel}：{target} 在提交 {rev} 中不存在"]
            return []
        if kind == "workspace":
            return [] if (self.root / target).exists() else [f"{rel}：{target} 不存在，已删除的需求产物要带提交号引用"]
        return [f"{rel}：仓库文件 {target} 的引用必须带提交号"]

    def check_entry(self, rel, meta, registered):
        missing = [key for key in REQUIRED_KEYS if key not in meta]
        if missing:
            return [f"{rel}：缺少字段 {', '.join(missing)}"]
        errors = []
        scalars = {}
        for key in REQUIRED_KEYS:
            if key == "sources":
                continue
            if isinstance(meta[key], list):
                errors.append(f"{rel}：{key} 应为单个值")
                scalars[key] = ""
            else:
                scalars[key] = meta[key]
        errors.extend(f"{rel}：{error}" for error in kb_lifecycle.validate(meta))
        domain = scalars["domain"]
        if domain not in DOMAINS:
            errors.append(f"{rel}：domain 应为 {'、'.join(DOMAINS)} 之一")
        elif rel.split("/")[1] != domain:
            errors.append(f"{rel}：条目应放在 entries/{domain}/ 下")
        match = ID_PATTERN.fullmatch(scalars["id"])
        if not match:
            errors.append(f"{rel}：id 应为 KB-<领域>-<四位序号>")
        elif match.group(1) != domain:
            errors.append(f"{rel}：id 中的领域与 domain 不一致")
        for key, allowed in (
            ("ownership", OWNERSHIPS), ("status", STATUSES), ("confidence", CONFIDENCES), ("restricted", RESTRICTED),
        ):
            if scalars[key] not in allowed:
                errors.append(f"{rel}：{key} 应为 {'、'.join(allowed)} 之一")
        if is_none(scalars["applies_when"]):
            errors.append(f"{rel}：applies_when 不能为空")
        if scalars["status"] == "active":
            errors.extend(self.check_confirmation(rel, scalars))
        sources = meta["sources"]
        if not isinstance(sources, list) or not sources:
            errors.append(f"{rel}：sources 至少要有一条")
            return errors
        for ref in sources:
            target, anchor, revision = split_source(ref)
            if source_kind(target) == "registered" and (not anchor or not revision):
                errors.append(f"{rel}：外部引用需要定位和修订")
            errors.extend(self.check_source(rel, ref, registered))
        if scalars["ownership"] == "business" and not any(
            source_kind(split_source(ref)[0]) in ("raw", "registered") for ref in sources
        ):
            errors.append(f"{rel}：业务知识至少要引用一条原始资料或已登记的来源")
        return errors

    def check_relations(self, entries):
        errors = []
        by_id = {}
        for rel, meta, _ in entries:
            entry_id = meta.get("id")
            if isinstance(entry_id, str) and entry_id:
                if entry_id in by_id:
                    errors.append(f"{rel}：编号 {entry_id} 与 {by_id[entry_id][0]} 重复")
                else:
                    by_id[entry_id] = (rel, meta)
        for rel, meta, _ in entries:
            target = meta.get("supersedes")
            if not isinstance(target, str) or is_none(target):
                continue
            if target not in by_id:
                errors.append(f"{rel}：supersedes 指向的条目 {target} 不存在")
            elif meta.get("status") == "active" and by_id[target][1].get("status") != "superseded":
                errors.append(f"{rel}：被替代的条目 {target} 状态应改为 superseded")
        errors.extend(kb_lifecycle.check_links(entries, by_id))
        return errors

    def check_wiki(self, entries):
        index = self.kb / "index.md"
        if not index.is_file():
            return ["缺少 index.md"]
        errors = []
        index_text = COMMENT_PATTERN.sub("", read_text(index))
        wiki = self.kb / "wiki"
        pages = sorted(wiki.rglob("*.md")) if wiki.is_dir() else []
        for rel in [self.rel(page) for page in pages] + [rel for rel, _, _ in entries]:
            if rel not in index_text:
                errors.append(f"index.md：没有列出 {rel}")
        for page in [index, *pages]:
            text = COMMENT_PATTERN.sub("", read_text(page))
            for link in LINK_PATTERN.findall(text):
                if re.match(r"^[a-z]+:", link) or link.startswith("#"):
                    continue
                target = (page.parent / link.split("#", 1)[0]).resolve()
                if not target.exists():
                    errors.append(f"{self.rel(page)}：链接 {link} 指向的文件不存在")
        return errors

    def check(self):
        self.require_kb()
        modes, registered, errors = self.read_sources()
        errors.extend(self.check_profile())
        entries, parse_errors = self.load_entries()
        errors.extend(parse_errors)
        for rel, meta, _ in entries:
            errors.extend(self.check_entry(rel, meta, registered))
        errors.extend(self.check_relations(entries))
        errors.extend(self.check_wiki(entries))
        if not errors:
            write_json(self.kb / "index.json", self.index_data(entries, modes))
        return errors

    @staticmethod
    def index_data(entries, modes):
        keys = (*REQUIRED_KEYS, *kb_lifecycle.EXTRA_KEYS)
        reverse = {}
        for _, meta, _ in entries:
            for key in ("sources", "modules", "symbols", "features", "entities", "aliases", "actions", "related_entries"):
                for value in meta.get(key, []):
                    term = split_source(value)[0] if key == "sources" else value
                    reverse.setdefault(key, {}).setdefault(term, []).append(meta["id"])
        return {
            "modes": {domain: modes.get(domain) for domain in MODE_DOMAINS},
            "reverse": reverse,
            "entries": [{"path": rel, **{key: meta[key] for key in keys if key in meta},
                         "level": kb_search.level(meta)} for rel, meta, _ in entries],
        }

    @staticmethod
    def tracked_targets(meta):
        """返回条目引用的仓库文件 (路径, 修订)，不含原始资料和外部来源。"""
        sources = meta.get("sources")
        if not isinstance(sources, list):
            return []
        targets = []
        for ref in sources:
            target, _, rev = split_source(ref)
            if source_kind(target) in ("repo", "workspace"):
                targets.append((target, rev))
        return targets

    def stale(self, since, mark, reported=()):
        try:
            return kb_lifecycle.find_stale(self, since, mark, reported)
        except ValueError as exc:
            raise KbError(str(exc)) from exc

    def status(self):
        self.require_kb()
        modes, _, source_errors = self.read_sources()
        profile, profile_errors = self.read_profile()
        entries, errors = self.load_entries()
        by_status = {status: 0 for status in STATUSES}
        active_by_domain = {domain: 0 for domain in DOMAINS}
        candidates, stale, retired, due = [], [], [], []
        levels = dict.fromkeys(("L1", "L2", "L3", "L4"), 0)
        for rel, meta, _ in entries:
            status = meta.get("status")
            if status in by_status:
                by_status[status] += 1
            if status == "active" and meta.get("domain") in active_by_domain:
                active_by_domain[meta["domain"]] += 1
                layer = kb_search.level(meta)
                if layer in levels:
                    levels[layer] += 1
                if kb_lifecycle.due(meta) or kb_lifecycle.expired(meta):
                    due.append(meta.get("id") or rel)
            if status == "retired":
                retired.append(meta.get("id") or rel)
            if status == "candidate":
                candidates.append(meta.get("id") or rel)
            if status == "stale":
                stale.append(meta.get("id") or rel)
        return {
            "profile": None if profile is None else {key: profile.get(key) for key in PROFILE_KEYS},
            "modes": {domain: modes.get(domain) for domain in MODE_DOMAINS},
            "undecided_modes": [domain for domain in MODE_DOMAINS if modes.get(domain) in (None, "待定")],
            "by_status": by_status,
            "active_by_domain": active_by_domain,
            "active_by_level": levels, "retired": retired, "review_due": due,
            "candidates": candidates,
            "stale": stale,
            "problems": source_errors + profile_errors + errors,
        }

    def pack(self, rid, stage, commit, domains, include_restricted, max_chars, *, query="", required=(), code_commit=None):
        if not RID_PATTERN.fullmatch(rid) or not RID_PATTERN.fullmatch(stage):
            raise KbError("需求标识和阶段名只能包含字母、数字和短横线")
        if not domains or any(domain not in DOMAINS for domain in domains):
            raise KbError("领域列表为空或包含未知领域")
        if not COMMIT_PATTERN.fullmatch(commit) or not self.git.commit_exists(commit):
            raise KbError(f"知识库版本 {commit} 在仓库中不存在")
        if include_restricted:
            rules = SCRIPT_DIR.parents[2] / "delivery-flow/stages.json"
            config = json.loads(read_text(rules))["stages"]
            if config.get(stage, {}).get("owner") != "volvra-qa-owner":
                raise KbError("仅质量团队阶段可投递受限条目")
        text, manifest = kb_delivery.assemble(self, rid, stage, commit, domains, include_restricted, max_chars,
                                              query, required, code_commit)
        kb_delivery.write_pack(self, rid, stage, text, manifest, atomic_write, write_json)
        return manifest

    @staticmethod
    def render_entry(item):
        meta = item["meta"]
        title = f"### {item['id']}（{kb_search.level(meta)}，{meta.get('domain')}，{meta.get('confidence')}）"
        if item["possibly_stale"]:
            title += f"　{STALE_NOTE}：{', '.join(item['possibly_stale'])}"
        sources = meta.get("sources") if isinstance(meta.get("sources"), list) else []
        lines = [
            title,
            "",
            f"- 适用条件：{meta.get('applies_when')}",
            f"- 命中依据：{'、'.join(item['reasons']) or '阶段领域'}",
            *([f"- 冲突待裁定：{'、'.join(meta['conflicts_with'])}"] if meta.get("conflicts_with") else []),
            f"- 来源：{'；'.join(sources)}",
            "",
            item["body"],
            "",
        ]
        return "\n".join(lines) + "\n"

    @staticmethod
    def render_pack(rid, stage, commit, domains, profile, blocks, omitted):
        lines = [
            f"# 上下文包：{stage}",
            "",
            f"- 需求：{rid}",
            f"- 知识库版本：{commit}",
            f"- 领域：{'、'.join(domains)}",
            f"- 生成时间：{datetime.now().astimezone().isoformat(timespec='seconds')}",
            f"- 只含依据层中已生效的条目。标为“{STALE_NOTE}”的条目，引用的文件在来源提交之后改过，使用前回源核对。",
            "",
        ]
        if omitted:
            lines.extend([
                "## 未投递的条目",
                "",
                "以下条目因长度上限没有放进本包，需要时按编号到知识库中读取：",
                "",
                *[f"- {entry_id}" for entry_id in omitted],
                "",
            ])
        lines.extend(["## 项目画像", "", profile or "知识库中没有项目画像。", "", "## 条目", ""])
        if not blocks:
            lines.extend(["没有符合条件的生效条目。", ""])
        return "\n".join(lines) + "".join(blocks)


def print_json(data):
    print(json.dumps(data, ensure_ascii=False, indent=2))


def build_parser():
    parser = argparse.ArgumentParser(prog="kb.py", description="项目知识库的初始化、检查与上下文组装")
    parser.add_argument("--root", type=Path, default=None, help="项目仓库根目录（默认当前工作目录）")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("init", help="建立知识库目录骨架，已存在的文件不覆盖")
    sub.add_parser("check", help="检查格式与引用，通过后生成 index.json")
    profile = sub.add_parser("check-profile", help="只读检查项目画像是否生效，不生成索引")
    profile.add_argument("--fields-only", action="store_true", help="从标准输入读取画像，仅检查字段，由调用方核对基线提交")
    sub.add_parser("status", help="输出条目和接入模式的统计")
    kb_intake.register(sub)
    kb_graph.register(sub)

    review = sub.add_parser("review", help="根据负责人已作出的决定生效、复核、作废或驳回")
    review.add_argument("entry")
    review.add_argument("decision", choices=("activate", "refresh", "retire", "reject"))
    review.add_argument("--by", required=True, help="实际确认人")
    review.add_argument("--reason", required=True, help="决定及证据位置")
    review.add_argument("--source", action="append", help="更新后的完整来源列表，每项一次")
    review.add_argument("--review-on", help="下次复核日期")
    impact = sub.add_parser("impact", help="检查在途需求的投递清单与现行知识的差异")
    impact.add_argument("--requirement")
    evaluate = sub.add_parser("evaluate", help="从固定提交读取已生效条目，对比原始与新排序")
    evaluate.add_argument("--samples", type=Path, required=True)
    evaluate.add_argument("--commit", required=True)
    evaluate.add_argument("--domains", required=True)
    evaluate.add_argument("--include-restricted", action="store_true")
    evaluate.add_argument("--k", type=int, default=10)
    stale = sub.add_parser("stale", help="检查代码、外部修订、复核日期和错误反馈")
    stale.add_argument("--since", required=True, help="上次复核时的提交号")
    stale.add_argument("--reported", action="append", default=[], help="反馈有误的条目编号，可重复传入")
    stale.add_argument("--mark", action="store_true", help="把找到的条目改为 stale")

    pack = sub.add_parser("pack", help="按阶段组装上下文包")
    pack.add_argument("requirement")
    pack.add_argument("stage")
    pack.add_argument("--commit", required=True, help="需求启动时固定的知识库提交号")
    pack.add_argument("--domains", required=True, help="逗号分隔的领域列表")
    pack.add_argument("--include-restricted", action="store_true", help="包含只给质量团队的条目")
    pack.add_argument("--query", default="", help="补查时添加的检索词")
    pack.add_argument("--require", action="append", default=[], help="必需条目编号，可重复传入")
    pack.add_argument("--code-commit", help="供图谱核对的构建提交号")
    pack.add_argument("--max-chars", type=int, default=DEFAULT_MAX_CHARS, help="上下文包的字符上限")
    return parser


def dispatch(kb, args):
    if args.command == "init":
        print_json({"ok": True, "created": kb.init()})
        return 0
    if args.command in ("check", "check-profile"):
        details = {}
        if args.command == "check":
            errors = kb.check()
        elif args.fields_only:
            meta, _ = parse_front_matter(sys.stdin.buffer.read().decode("utf-8-sig"))
            errors = kb.check_profile(meta, require_active=True, check_base=False)
            details["base_commit"] = meta.get("base_commit")
        else:
            errors = kb.check_profile(require_active=True)
        print_json({"ok": not errors, "errors": errors, **details})
        return 0 if not errors else 1
    if args.command == "status":
        print_json(kb.status())
        return 0
    if args.command == "stale":
        print_json({"ok": True, **kb.stale(args.since, args.mark, args.reported)})
        return 0
    if args.command == "review":
        print_json(kb_lifecycle.review(kb, args.entry, args.decision, args.by, args.reason, args.source, args.review_on))
        return 0
    if args.command == "impact":
        report = kb_lifecycle.impact(kb, args.requirement)
        print_json(report)
        return 0 if report["ok"] else 1
    if args.command in ("pack", "evaluate"):
        domains = [domain.strip() for domain in args.domains.split(",") if domain.strip()]
        if args.command == "evaluate":
            if not COMMIT_PATTERN.fullmatch(args.commit) or not domains or set(domains) - set(DOMAINS):
                raise KbError("领域或提交号无效")
            _, entries, _, _ = kb_delivery.catalog(kb, args.commit, args.include_restricted)
            items = [e for e in entries.values() if e["required"] or e["meta"]["domain"] in domains]
            print_json(kb_search.evaluate(items, json.loads(read_text(args.samples)), domains, args.k))
            return 0
        manifest = kb.pack(args.requirement, args.stage, args.commit, domains, args.include_restricted, args.max_chars,
                           query=args.query, required=args.require, code_commit=args.code_commit)
        ok = not manifest["missing_required"]
        print_json({"ok": ok, **manifest})
        return 0 if ok else 1
    if args.command == "graph" or getattr(args, "intake_command", False):
        module = kb_graph if args.command == "graph" else kb_intake
        if args.command in ("source-sync", "intake"):
            kb.watch()
        data = module.dispatch(kb, args)
        if args.command == "source-sync":
            denied = {s["id"] for s in data["sources"] if s["status"] in kb_lifecycle.DENIED}
            if denied:
                data["cache"] = kb_delivery.revoke_cached(kb.root, denied, atomic_write)
        print_json(data)
        return 0 if data.get("ok", True) else 1
    raise KbError(f"未知命令：{args.command}")


def main(argv=None):
    sys.stdout.reconfigure(encoding="utf-8")
    args = build_parser().parse_args(argv)
    try:
        root = args.root if args.root is not None else Path.cwd()
        return dispatch(Knowledge(root, GitOps(root)), args)
    except (ValueError, OSError) as exc:
        print_json({"ok": False, "errors": [str(exc)]})
        return 2


if __name__ == "__main__":
    sys.exit(main())
