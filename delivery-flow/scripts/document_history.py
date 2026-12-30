"""交付物历史。记录随流程状态提交，内容优先复用 Git，未提交的稿件按摘要去重。"""
import hashlib
import re
import tempfile
import zlib
from pathlib import Path

from evidence_files import temporary_directory


class HistoryError(Exception):
    pass


def local(root, rel):
    path = root.absolute()
    for part in rel.split("/"):
        if part in ("", ".", "..") or "\\" in part or ":" in part:
            raise HistoryError(f"非法文档路径 {rel}")
        path /= part
        if path.is_symlink() or path.resolve() != path:
            raise HistoryError(f"文档路径含链接 {rel}")
    return path


def _object(req, checksum):
    if not re.fullmatch(r"[a-f0-9]{64}", checksum):
        raise HistoryError("文档摘要无效")
    return local(req, f"flow/.history/objects/{checksum}")


def read(req, git, documents, checksum):
    origin = documents["objects"].get(checksum)
    if origin == "local":
        path = _object(req, checksum)
        try:
            data = zlib.decompress(path.read_bytes())
        except (OSError, zlib.error) as exc:
            raise HistoryError(f"历史内容缺失或损坏，请从备份恢复 {path}") from exc
    elif isinstance(origin, str) and re.fullmatch(r"[a-f0-9]{40}(?:[a-f0-9]{24})?", origin):
        data = git.read_blob(origin)
    else:
        raise HistoryError(f"文档索引无效 {checksum}")
    if data is None or hashlib.sha256(data).hexdigest() != checksum:
        raise HistoryError(f"无法校验历史内容 {checksum}，请核对 Git 对象 {origin} 或恢复备份")
    return data


def save_content(req, git, documents, data, blob):
    checksum = hashlib.sha256(data).hexdigest()
    objects = documents["objects"]
    if checksum in objects:
        read(req, git, documents, checksum)
    elif blob and git.read_blob(blob) == data:
        objects[checksum] = blob
    else:
        path = _object(req, checksum)
        path.parent.mkdir(parents=True, exist_ok=True)
        with temporary_directory(path.parent) as folder:
            pending = folder / checksum
            pending.write_bytes(zlib.compress(data))
            pending.replace(path)
        objects[checksum] = "local"
    return checksum


def capture(req, git, state, stage, paths, result, at, generated=None):
    """只接收阶段声明的产物。回执中的任意路径不参与文件读取。"""
    docs = state["documents"]
    records = docs["records"]
    files = {}
    generated = generated or {}
    tracked = git.document_blobs(req)
    for rel in dict.fromkeys([*paths, *generated]):
        data = generated[rel] if rel in generated else local(req, rel).read_bytes()
        if not data:
            raise HistoryError(f"交付文件为空：{rel}")
        files[rel] = save_content(req, git, docs, data, tracked.get(rel))
    record = {"id": len(records) + 1, "stage": stage, "revision": state["revision"],
              "attempt": state["runs"].get(stage, 0), "at": at, "result": result,
              "build_commit": state["build_commit"], "files": files}
    records.append(record)
    return record


def restore(req, git, documents, number, output, rel=None):
    """只导出到新目录。先验证整个选择集，避免损坏的后半份记录留下貌似成功的恢复。"""
    records = documents["records"]
    if not 1 <= number <= len(records):
        raise HistoryError(f"找不到文档记录 {number}")
    files = records[number - 1]["files"]
    if rel is not None:
        if rel not in files:
            raise HistoryError(f"记录 {number} 不包含 {rel}")
        files = {rel: files[rel]}
    output = Path(output).resolve()
    if output.is_relative_to(req.resolve()) or output.exists():
        raise HistoryError("请指定需求目录以外、尚不存在的导出目录")
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output.parent) as folder:
        temp = Path(folder) / "export"
        for name, checksum in files.items():
            path = local(temp, name)
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("xb") as handle:
                handle.write(read(req, git, documents, checksum))
        temp.rename(output)
    return {"record": number, "directory": str(output), "files": list(files)}
