"""核对需求目录的 Git 暂存情况和原件字节。只读索引，不运行检出或清理过滤器。"""
import hashlib
import heapq
import os
import subprocess


_GIT = ["git", "--no-optional-locks", "--no-replace-objects", "-c", "core.fsmonitor=false"]
_CHECK = {"delivery", "history", "evidence"}
_CHUNK = 256 * 1024


def _summary(paths):
    return {"count": len(paths), "samples": heapq.nsmallest(10, paths)}


def _records(req, env, *args):
    # 只收集名称和索引元数据。NUL 分隔可保留中文、空格和文件名中的换行。
    data = subprocess.run([*_GIT, *args, "-z", "--", "."], cwd=req, env=env,
                          capture_output=True, check=True).stdout
    return (row.decode("utf-8", "surrogateescape") for row in data.split(b"\0") if row)


def _fingerprint(stream, size, oid):
    """逐块计算 Git 原始对象号和仅将 CRLF 换成 LF 的摘要，保留跨块的 CR。"""
    raw = hashlib.new("sha1" if len(oid) == 40 else "sha256", f"blob {size}\0".encode("ascii"))
    normalized = hashlib.sha256()
    tail = b""
    while size:
        block = stream.read(min(_CHUNK, size))
        if not block:
            raise OSError("内容不完整")
        size -= len(block)
        raw.update(block)
        block = tail + block
        tail = b"\r" if block.endswith(b"\r") and size else b""
        normalized.update(block.removesuffix(tail).replace(b"\r\n", b"\n"))
    return raw.hexdigest(), normalized.digest()


def _compare(req, env, files, rows):
    endings, mismatch = set(), set()
    # 只向同一个进程请求字节不同的对象。使用对象号，无需向 Git 拼接路径表达式。
    with subprocess.Popen([*_GIT, "cat-file", "--batch"], cwd=req, env=env, stdin=subprocess.PIPE,
                          stdout=subprocess.PIPE, stderr=subprocess.DEVNULL) as batch:
        for row in rows:
            meta, name = row.split("\t", 1)
            if files.get(name) not in _CHECK:
                continue
            mode, oid, stage = meta.split()
            path = req / name
            if (stage != "0" or mode not in ("100644", "100755")
                    or path.resolve() != path or not path.is_file()):
                mismatch.add(name)
                continue
            with path.open("rb") as stream:
                raw, normalized = _fingerprint(stream, os.fstat(stream.fileno()).st_size, oid)
            if raw == oid:
                continue
            batch.stdin.write(oid.encode("ascii") + b"\n")
            batch.stdin.flush()
            header = batch.stdout.readline().split()
            if len(header) != 3 or header[1] != b"blob":
                raise ValueError("索引对象不可用")
            original, lf = _fingerprint(batch.stdout, int(header[2]), oid)
            if original != oid or batch.stdout.read(1) != b"\n":
                raise ValueError("索引对象不完整")
            (endings if normalized == lf else mismatch).add(name)
    if batch.returncode:
        raise ValueError("无法读取索引对象")
    return endings, mismatch


def inspect_index(req, files):
    """只检查清单列出的相对路径。工作区文件与索引仅换行不同和其他差异分别计数。"""
    env = dict(os.environ, GIT_NO_LAZY_FETCH="1")
    for key in ("GIT_DIR", "GIT_WORK_TREE", "GIT_COMMON_DIR", "GIT_INDEX_FILE"):
        env.pop(key, None)
    try:
        changes = _records(req, env, "diff", "--cached", "--relative", "--name-only",
                           "--no-ext-diff", "--no-renames", "--no-textconv")
        staged = {p for p in changes if p in files}
        temporary = {p for p in staged if files[p] == "temporary"}
        ignored = {p for p in _records(req, env, "ls-files", "--others", "--ignored", "--exclude-standard")
                   if files.get(p) == "evidence"}
        endings, mismatch = _compare(req, env, files, _records(req, env, "ls-files", "--stage"))
    except (OSError, ValueError, subprocess.CalledProcessError):
        return {"available": False, "error": "无法核对 Git 索引，请检查仓库、文件及 Git 命令是否可用",
                **{key: _summary(()) for key in ("staged", "staged_temporary", "ignored_evidence",
                                                "line_endings", "content_mismatch")}}
    return {"available": True, "staged": _summary(staged), "staged_temporary": _summary(temporary),
            "ignored_evidence": _summary(ignored), "line_endings": _summary(endings),
            "content_mismatch": _summary(mismatch)}
