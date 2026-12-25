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
import json
import re
import shutil
import subprocess
import sys
from datetime import datetime
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
TEMPLATE_DIR = SCRIPT_DIR.parent / "templates" / "knowledge"
KB_DIR = ".volvra/knowledge"
DOMAINS = ("product", "domain", "ux", "ui", "architecture", "code", "quality", "experience")
MODE_DOMAINS = ("product", "domain", "ux", "ui")
MODES = ("链接", "聚合", "共建", "待定")
LINK_MODE = "链接"
STATUSES = ("candidate", "active", "stale", "superseded")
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
DATE_PATTERN = re.compile(r"\d{4}-\d{2}-\d{2}")
RID_PATTERN = re.compile(r"[A-Za-z0-9][A-Za-z0-9-]*")
LINK_PATTERN = re.compile(r"\[[^\]]*\]\(([^)\s]+)\)")
COMMENT_PATTERN = re.compile(r"<!--.*?-->", re.S)
SEPARATOR_CELL = re.compile(r":?-{3,}:?")
NONE_VALUES = ("", "none", "无")
DEFAULT_MAX_CHARS = 60000
STALE_NOTE = "可能过时"


class KbError(Exception):
    """知识库命令无法执行时抛出，main 会把它转成失败输出。"""


class GitOps:
    """通过 git 命令读取指定提交中的文件和改动。"""

    def __init__(self, root):
        self.root = Path(root)

    def _run(self, *args):
        return subprocess.run(
            ["git", *args], cwd=self.root, capture_output=True, text=True, encoding="utf-8", errors="replace"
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

    def list_files(self, rev, prefix):
        result = self._run("ls-tree", "-r", "-z", "--name-only", rev, "--", prefix)
        if result.returncode != 0:
            raise KbError(f"列出 {rev}:{prefix} 失败：{result.stderr.strip()}")
        return [path for path in result.stdout.split("\0") if path]

    def changed_since(self, rev, path):
        """rev 之后到 HEAD 之间 path 有改动时返回 True，无法比较时返回 None。"""
        result = self._run("diff", "--name-only", "-z", rev, "HEAD", "--", path)
        if result.returncode != 0:
            return None
        return bool(result.stdout.strip("\0"))


def read_text(path):
    return path.read_text(encoding="utf-8-sig")


def write_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    tmp.replace(path)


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

    def check_profile(self):
        meta, errors = self.read_profile()
        if errors:
            return errors
        missing = [key for key in PROFILE_KEYS if key not in meta]
        if missing:
            return [f"profile.md：缺少字段 {', '.join(missing)}"]
        status = meta["status"]
        if status not in PROFILE_STATUSES:
            errors.append(f"profile.md：status 应为 {' 或 '.join(PROFILE_STATUSES)}")
        base = meta["base_commit"]
        if not is_none(base) and not self.git.commit_exists(base):
            errors.append(f"profile.md：base_commit {base} 在仓库中不存在")
        if status == "active":
            if is_none(base):
                errors.append("profile.md：生效的画像必须写明 base_commit")
            if not str(meta["profile_version"]).isdigit() or int(meta["profile_version"]) < 1:
                errors.append("profile.md：生效的画像 profile_version 应为不小于 1 的整数")
            errors.extend(self.check_confirmation("profile.md", meta))
        return errors

    @staticmethod
    def check_confirmation(rel, meta):
        errors = []
        if is_none(meta.get("confirmed_by", "")):
            errors.append(f"{rel}：生效前必须写明确认人 confirmed_by")
        if not DATE_PATTERN.fullmatch(str(meta.get("confirmed_at", ""))):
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
        keys = ("id", "domain", "ownership", "status", "confidence", "restricted", "applies_when", "supersedes")
        return {
            "modes": {domain: modes.get(domain) for domain in MODE_DOMAINS},
            "entries": [{"path": rel, **{key: meta.get(key) for key in keys}} for rel, meta, _ in entries],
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

    def stale(self, since, mark):
        self.require_kb()
        if not self.git.commit_exists(since):
            raise KbError(f"提交 {since} 在仓库中不存在")
        entries, errors = self.load_entries()
        found = []
        for rel, meta, _ in entries:
            if meta.get("status") != "active":
                continue
            changed = [target for target, _ in self.tracked_targets(meta) if self.git.changed_since(since, target)]
            if not changed:
                continue
            found.append({"id": meta.get("id"), "path": rel, "changed": changed})
            if mark:
                path = self.kb / rel
                path.write_text(replace_status(read_text(path), "stale"), encoding="utf-8")
        return {"since": since, "marked": mark, "stale": found, "unparsed": errors}

    def status(self):
        self.require_kb()
        modes, _, source_errors = self.read_sources()
        profile, profile_errors = self.read_profile()
        entries, errors = self.load_entries()
        by_status = {status: 0 for status in STATUSES}
        active_by_domain = {domain: 0 for domain in DOMAINS}
        candidates, stale = [], []
        for rel, meta, _ in entries:
            status = meta.get("status")
            if status in by_status:
                by_status[status] += 1
            if status == "active" and meta.get("domain") in active_by_domain:
                active_by_domain[meta["domain"]] += 1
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
            "candidates": candidates,
            "stale": stale,
            "problems": source_errors + profile_errors + errors,
        }

    def pack(self, rid, stage, commit, domains, include_restricted, max_chars):
        if not RID_PATTERN.fullmatch(rid) or not RID_PATTERN.fullmatch(stage):
            raise KbError("需求标识和阶段名只能包含字母、数字和短横线")
        unknown = [domain for domain in domains if domain not in DOMAINS]
        if unknown:
            raise KbError(f"未知的领域：{', '.join(unknown)}")
        if not self.git.commit_exists(commit):
            raise KbError(f"知识库版本 {commit} 在仓库中不存在")
        files = self.git.list_files(commit, KB_DIR)
        profile_path = f"{KB_DIR}/profile.md"
        profile = self.git.show(commit, profile_path).strip() if profile_path in files else None
        candidates, unparsed = self.pack_candidates(commit, files, domains, include_restricted)
        blocks, delivered, omitted = [], [], []
        used = len(profile or "")
        for item in candidates:
            block = self.render_entry(item)
            if used + len(block) > max_chars:
                omitted.append(item["id"])
                continue
            used += len(block)
            blocks.append(block)
            delivered.append({"id": item["id"], "path": item["path"], "possibly_stale": item["possibly_stale"]})
        text = self.render_pack(rid, stage, commit, domains, profile, blocks, omitted)
        out_dir = self.root / "workspace" / rid / "context"
        out_dir.mkdir(parents=True, exist_ok=True)
        (out_dir / f"{stage}.md").write_text(text, encoding="utf-8")
        manifest = {
            "requirement_id": rid,
            "stage": stage,
            "knowledge_commit": commit,
            "domains": list(domains),
            "include_restricted": include_restricted,
            "max_chars": max_chars,
            "profile": profile is not None,
            "delivered": delivered,
            "omitted": omitted,
            "unparsed": unparsed,
            "chars": len(text),
        }
        write_json(out_dir / f"{stage}.json", manifest)
        return manifest

    def pack_candidates(self, commit, files, domains, include_restricted):
        prefix = f"{KB_DIR}/entries/"
        items, unparsed = [], []
        for path in files:
            if not path.startswith(prefix) or not path.endswith(".md"):
                continue
            try:
                meta, body = parse_front_matter(self.git.show(commit, path))
            except ValueError:
                unparsed.append(path)
                continue
            if meta.get("status") != "active" or meta.get("domain") not in domains:
                continue
            restricted = meta.get("restricted", "none")
            if restricted != "none" and not (restricted == "quality" and include_restricted):
                continue
            possibly_stale = [
                target for target, rev in self.tracked_targets(meta) if rev and self.git.changed_since(rev, target)
            ]
            items.append({
                "id": meta.get("id") or path,
                "path": path,
                "meta": meta,
                "body": body.strip(),
                "possibly_stale": possibly_stale,
            })
        items.sort(key=lambda item: (domains.index(item["meta"]["domain"]), str(item["id"])))
        return items, unparsed

    @staticmethod
    def render_entry(item):
        meta = item["meta"]
        title = f"### {item['id']}（{meta.get('domain')}，{meta.get('confidence')}）"
        if item["possibly_stale"]:
            title += f"　{STALE_NOTE}：{', '.join(item['possibly_stale'])}"
        sources = meta.get("sources") if isinstance(meta.get("sources"), list) else []
        lines = [
            title,
            "",
            f"- 适用条件：{meta.get('applies_when')}",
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
    sub.add_parser("status", help="输出条目和接入模式的统计")

    stale = sub.add_parser("stale", help="找出引用的文件在指定提交之后改过的生效条目")
    stale.add_argument("--since", required=True, help="上次复核时的提交号")
    stale.add_argument("--mark", action="store_true", help="把找到的条目改为 stale")

    pack = sub.add_parser("pack", help="按阶段组装上下文包")
    pack.add_argument("requirement")
    pack.add_argument("stage")
    pack.add_argument("--commit", required=True, help="需求启动时固定的知识库提交号")
    pack.add_argument("--domains", required=True, help="逗号分隔的领域列表")
    pack.add_argument("--include-restricted", action="store_true", help="包含只给质量团队的条目")
    pack.add_argument("--max-chars", type=int, default=DEFAULT_MAX_CHARS, help="上下文包的字符上限")
    return parser


def dispatch(kb, args):
    if args.command == "init":
        print_json({"ok": True, "created": kb.init()})
        return 0
    if args.command == "check":
        errors = kb.check()
        print_json({"ok": not errors, "errors": errors})
        return 0 if not errors else 1
    if args.command == "status":
        print_json(kb.status())
        return 0
    if args.command == "stale":
        print_json({"ok": True, **kb.stale(args.since, args.mark)})
        return 0
    if args.command == "pack":
        domains = [domain.strip() for domain in args.domains.split(",") if domain.strip()]
        manifest = kb.pack(args.requirement, args.stage, args.commit, domains, args.include_restricted, args.max_chars)
        print_json({"ok": True, **manifest})
        return 0
    raise KbError(f"未知命令：{args.command}")


def main(argv=None):
    sys.stdout.reconfigure(encoding="utf-8")
    args = build_parser().parse_args(argv)
    try:
        root = args.root if args.root is not None else Path.cwd()
        return dispatch(Knowledge(root, GitOps(root)), args)
    except KbError as exc:
        print_json({"ok": False, "errors": [str(exc)]})
        return 2


if __name__ == "__main__":
    sys.exit(main())
