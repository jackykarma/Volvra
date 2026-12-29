"""项目用例库只管理固定的 JSON 数据文件。工作树共享写锁，不改动工程提交或索引。"""
import hashlib
import json
import os
import subprocess
import sys
import tempfile
from contextlib import contextmanager
from pathlib import Path

ROOT = ".volvra/testing"
FILES = {"active": "cases/active.json", "retired": "deprecated/cases.json",
         "history": "history/versions.json", "suites": "suites/index.json",
         "modules": "modules/index.json", "scripts": "scripts/index.json",
         "fixtures": "fixtures/index.json", "index": "index.json"}
MANAGED = tuple(f"{ROOT}/{name}" for name in FILES.values())


def cache_directory(root):
    # 使用同一个本地仓库的工作树共享目录，独立于工程文件、知识条目和提测提交。
    if not (root / ".git").exists():
        return None
    result = subprocess.run(["git", "rev-parse", "--show-toplevel", "--git-common-dir"],
                            cwd=root, encoding="utf-8", capture_output=True, timeout=10)
    paths = result.stdout.splitlines()
    if result.returncode or len(paths) != 2 or Path(paths[0]).resolve() != root.resolve():
        raise ValueError("无法定位当前工程的本地用例库")
    common = (root / paths[1]).resolve()
    directory = common / "volvra" / "cases-v6"
    if not common.is_dir() or directory.resolve() != directory:
        raise ValueError("用例库目录无效")
    return directory


def cache_digest(data):
    """沿用 6.0 兼容缓存的 JSON 编码，与项目索引的 checksum 分开。"""
    return hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()


def write_cache(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    data["digest"] = cache_digest(data)
    with tempfile.TemporaryDirectory(dir=path.parent) as folder:
        new = Path(folder) / "cases.json"
        new.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
        new.replace(path)


def read_json(path):
    if path.resolve() != path or not path.is_file() or path.stat().st_nlink != 1:
        raise ValueError("用例库不读取链接")
    return json.loads(path.read_text(encoding="utf-8-sig"))


def checksum(obj):
    return hashlib.sha256(json.dumps(obj, sort_keys=True, ensure_ascii=False,
                                     separators=(",", ":")).encode("utf-8")).hexdigest()


def local(root, rel):
    target = Path(root).resolve()
    for part in Path(rel).parts:
        target /= part
        if target.is_symlink() or target.resolve() != target:
            raise ValueError(f"用例资产不能经过链接 {rel}")
    if target.exists() and (not target.is_file() or target.stat().st_nlink != 1):
        raise ValueError(f"无法核实用例资产文件 {rel}")
    return target


@contextmanager
def writer(common):
    path = local(common, "volvra/test-assets.lock")
    path.parent.mkdir(exist_ok=True)
    with path.open("a+b") as handle:
        try:
            if sys.platform == "win32":
                import msvcrt
                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_LOCK, 1)
            else:
                import fcntl
                fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
        except OSError as exc:
            raise ValueError("用例库正在更新，请稍后重试") from exc
        yield


def load(root):
    paths = {key: local(root, f"{ROOT}/{rel}") for key, rel in FILES.items()}
    if not any(p.exists() for p in paths.values()):
        return {k: {} for k in paths} | {"index": {"schema": 2, "sources": {}}}
    if not all(p.is_file() for p in paths.values()):
        raise ValueError("项目用例库不完整，请从同一 Git 版本恢复")
    data = {k: json.loads(p.read_text(encoding="utf-8-sig")) for k, p in paths.items()}
    if not all(isinstance(d, dict) for d in data.values()):
        raise ValueError("项目用例库结构错误")
    index = data["index"]
    if (index.get("schema") != 2 or index.pop("digest", None) != checksum(index)
            or index.get("files") != checksums(data)):
        raise ValueError("项目用例库摘要不符，请核实 Git 版本和本地改动")
    return data


def checksums(data):
    return {FILES[k]: checksum(v) for k, v in data.items() if k != "index"}


def save(root, data):
    """先准备所有文件，最后发布索引。失败时还原本次替换的文件，读端始终核对摘要。"""
    index = data["index"]
    index["files"] = checksums(data)
    payload = {**data, "index": {**index, "digest": checksum(index)}}
    paths = {key: local(root, f"{ROOT}/{rel}") for key, rel in FILES.items()}
    changed = {}
    for key, path in paths.items():
        content = json.dumps(payload[key], indent=2, sort_keys=True, ensure_ascii=False) + "\n"
        old = path.read_bytes() if path.exists() else None
        if old is None or old.decode("utf-8-sig").replace("\r\n", "\n") != content:
            changed[path] = (old, content)
    if not changed:
        return []
    location = root / ROOT
    location.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=location) as tmp:
        for i, (old, content) in enumerate(changed.values()):
            (Path(tmp) / str(i)).write_bytes(content.encode("utf-8"))
            if old is not None:
                (Path(tmp) / f"{i}.old").write_bytes(old)
        written = []
        try:
            for i, path in enumerate(changed):
                path.parent.mkdir(exist_ok=True)
                os.replace(Path(tmp) / str(i), path)
                written.append((i, path))
        except OSError:
            for i, path in reversed(written):
                backup = Path(tmp) / f"{i}.old"
                if backup.exists():
                    os.replace(backup, path)
                else:
                    path.unlink()
            raise
    return [p.relative_to(root).as_posix() for p in changed]
