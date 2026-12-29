"""本机归档只存一份相同内容，恢复时按清单为每条路径写独立文件。"""
import hashlib
import json
import ntpath
import os
import re
import shutil
import tempfile
import zlib
from pathlib import Path, PureWindowsPath
from zipfile import BadZipFile, ZIP_DEFLATED, ZipFile

from evidence_files import digest


def _new_target(root, target):
    if target is None:
        raise ValueError("请用 --output 指定项目外尚不存在的目录")
    target = Path(target).absolute()
    if os.path.lexists(target) or target.resolve().is_relative_to(Path(root).resolve()):
        raise ValueError("请指定项目以外、尚不存在的本机输出路径")
    target.parent.mkdir(parents=True, exist_ok=True)
    return target


def _safe(name):
    reserved = getattr(ntpath, "isreserved", None)
    if not isinstance(name, str) or any(
            not part or part in (".", "..") or part.lower() == ".git"
            or part.endswith((" ", ".")) or "\\" in part or ":" in part or "\0" in part
            or (reserved(part) if reserved else PureWindowsPath(part).is_reserved()) for part in name.split("/")):
        raise ValueError("归档包含无效相对路径")


def _read(archive, rid, destination=None):
    """只读显式对象，不按 ZIP 成员名解压。校验后才把新目录交出去。"""
    try:
        with ZipFile(archive) as source:
            manifest = json.loads(source.read("manifest.json"))
            if manifest["version"] != 1 or manifest["requirement_id"] != rid:
                raise ValueError("归档版本或需求标识不符")
            files = manifest["files"]
            if "flow/state.json" not in files:
                raise ValueError("归档缺少流程状态")
            seen = {}
            for name, data in files.items():
                _safe(name)
                sha = data["sha256"]
                if not re.fullmatch("[0-9a-f]{64}", sha):
                    raise ValueError("归档中的文件摘要无效")
                key = "objects/" + sha
                if source.getinfo(key).file_size != data["bytes"]:
                    raise ValueError(f"归档文件大小不符 {name}")
                if destination is not None:
                    path = destination / name
                    path.parent.mkdir(parents=True, exist_ok=True)
                    with path.open("xb") as output:
                        if sha in seen:
                            with seen[sha].open("rb") as cached:
                                shutil.copyfileobj(cached, output)
                        else:
                            with source.open(key) as raw:
                                shutil.copyfileobj(raw, output)
                    if digest(path) != sha:
                        raise ValueError(f"还原后文件摘要不符 {name}")
                    seen[sha] = path
                elif sha not in seen:
                    h = hashlib.sha256()
                    with source.open(key) as raw:
                        for block in iter(lambda: raw.read(1024 * 1024), b""):
                            h.update(block)
                    if h.hexdigest() != sha:
                        raise ValueError(f"归档内容校验失败 {name}")
                    seen[sha] = None
            if len(source.infolist()) != len(seen) + 1:
                raise ValueError("归档有重复或未登记的成员")
            state = json.loads(source.read("objects/" + files["flow/state.json"]["sha256"]))
            if state["requirement_id"] != rid:
                raise ValueError("归档的流程状态与需求标识不符")
            return len(files)
    except (BadZipFile, KeyError, TypeError, AttributeError, RuntimeError, EOFError, zlib.error) as exc:
        raise ValueError("归档无法读取，请核对文件和清单") from exc


def export(req, archive, rows, objects, report):
    target = _new_target(req.parent.parent, archive)
    files = {name: row for name, row in rows.items() if "sha256" in row}
    manifest = {"version": 1, "requirement_id": req.name, "files": files, "audit": report}
    for name in files:
        _safe(name)
    with tempfile.TemporaryDirectory(dir=target.parent) as folder:
        pending = Path(folder) / "pending.zip"
        with ZipFile(pending, "x", compression=ZIP_DEFLATED, compresslevel=1, strict_timestamps=False) as store:
            store.writestr("manifest.json", json.dumps(manifest, ensure_ascii=False).encode())
            for sha, name in objects.items():
                store.write(req / name, "objects/" + sha)
        _read(pending, req.name)
        # 别名也要复查。归档期间流程可能在别处继续写入。
        if any(digest(req / name) != row["sha256"] for name, row in files.items()):
            raise ValueError("归档期间原件发生变化，待写入结束后重试")
        # Windows 的 rename 拒绝覆盖。POSIX 用 link 原子发布，临时目录随后释放原名。
        if os.name == "nt":
            pending.rename(target)
        else:
            os.link(pending, target)
    return {"path": str(target), "bytes": target.stat().st_size, "sha256": digest(target)}


def restore(root, rid, archive, output):
    target = _new_target(root, output)
    with tempfile.TemporaryDirectory(dir=target.parent) as folder:
        pending = Path(folder) / "recovered"
        count = _read(archive, rid, pending)
        pending.rename(target)
    return {"requirement_id": rid, "directory": str(target), "files": count}
