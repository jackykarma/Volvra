"""新需求的英文名须能区分同一产品的不同改动。旧需求沿用建单时的标识。"""
import json
import re
import xml.etree.ElementTree as ET
from itertools import chain

from flow_git import FlowError


GENERIC = frozenset(
    "app application project product feature req requirement task issue demo sample test todo "
    "new change update upgrade fix bug improvement optimize optimization refactor version release "
    "id android ios web".split()
)
NUMBER = re.compile(r"(?:v|ver|version|req|task|issue|id)?[0-9]+|v")
PROJECT_FILES = ("settings.gradle", "settings.gradle.kts", "package.json")
ANDROID_VALUES = "app/src/main/res/values"
LIMIT = 1024 * 1024


def _identities(parts):
    words = [part for part in parts if not NUMBER.fullmatch(part)]
    return {"".join(parts), "".join(words), "".join(word for word in words if word not in GENERIC)} - {""}


def _metadata(path):
    """项目还没搭好或文件无法解析时，仍可核对目录名和总控提供的应用名。"""
    try:
        if path.is_file() and not path.is_symlink() and path.stat().st_size <= LIMIT:
            return path.read_text(encoding="utf-8-sig")
    except (OSError, UnicodeError):
        pass
    return ""


def _local_files(root):
    for filename in PROJECT_FILES:
        yield filename, _metadata(root / filename)
    for path in (root / ANDROID_VALUES).glob("*.xml"):
        yield path.name, _metadata(path)


def _project_names(files):
    for filename, text in files:
        if filename in ("settings.gradle", "settings.gradle.kts"):
            match = re.search(r"""(?m)^\s*rootProject\.name\s*=\s*["']([^"']+)["']""", text)
            if match:
                yield match[1]
        elif filename == "package.json":
            try:
                package = json.loads(text or "{}")
            except (ValueError, RecursionError):
                continue
            if isinstance(package, dict):
                for key in ("name", "displayName", "productName"):
                    if isinstance(package.get(key), str):
                        yield package[key].split("/")[-1]
        elif filename.endswith(".xml") and "app_name" in text:
            try:
                yield ET.fromstring(text).findtext("string[@name='app_name']") or ""
            except ET.ParseError:
                continue


def check(root, rid, app_names=(), *, files=None):
    """调用方先验证标识的字符和段落格式。语义由总控对照原始需求核实。"""
    slug = rid.split("-", 2)[2].rsplit("-", 1)[0]
    parts = slug.split("-")
    words = {part for part in parts if not NUMBER.fullmatch(part)}
    hint = "请按本次改动的对象和动作重写需求英文名，如 photo-export 或 ux-motion-polish，保留日期和编号"
    if len(words) < 2 or words <= GENERIC:
        raise FlowError(f"需求英文名 {slug} 需包含至少两个不同的英文词，不能只用编号、版本或占位词。{hint}")
    # 比对完整名称及去掉通用修饰词后的名称，兼容大小写、空格、连字符和中英双语名称。
    candidates = _identities(parts)
    repo = root.resolve().name.partition("-REQ-")[0]
    names = _project_names(_local_files(root) if files is None else files)
    for name in chain((repo,), app_names, names):
        if _identities(re.findall("[a-z0-9]+", name.lower())) & candidates:
            raise FlowError(f"需求英文名 {slug} 只写了项目名或应用名。{hint}")


def check_base(git, commit, rid):
    files = git.small_text_files(commit, (*PROJECT_FILES, ANDROID_VALUES), LIMIT)
    check(git.root, rid, files=files)


def prd_title(req, filename="prd.md"):
    """仅展示工作稿的一行纯文本标题，不将其作为身份或派发依据。"""
    path = req / filename
    try:
        if not path.is_file() or path.is_symlink():
            return None
        with path.open(encoding="utf-8-sig") as stream:
            first = stream.readline(512).strip()
    except (OSError, UnicodeError):
        return None
    match = re.fullmatch(r"#\s+([^<>\[\]`]{1,160})", first)
    return match[1].strip() if match else None
