"""一次准备只服务同一干净提交上的一组单项命令。准备结果永远不算测试结果。"""
import hashlib
import json
import os
import secrets
from contextlib import contextmanager

from evidence_files import digest, local, temporary_directory
from quality_gates import specific


def _command(command):
    return (isinstance(command, list) and command and all(isinstance(v, str) and "\0" not in v for v in command)
            and command[0].strip())


def validate(plan):
    if (not isinstance(plan, dict) or set(plan) != {"phase", "setup", "tests"}
            or plan["phase"] not in ("baseline", "verify") or not _command(plan["setup"])
            or not isinstance(plan["tests"], list) or not plan["tests"]):
        raise ValueError("batch 须提供 phase（baseline 或 verify）、setup 命令数组和非空 tests")
    names = set()
    for item in plan["tests"]:
        if (not isinstance(item, dict) or set(item) != {"test", "command"}
                or not specific(item["test"]) or item["test"] in names or not _command(item["command"])):
            raise ValueError("batch 的 tests 须逐项提供不重复的 test 和单项 command 参数数组")
        names.add(item["test"])


def start(state, plan, head):
    # 在启动准备命令前登记。即使准备中断，本批也不能退回到早前的成功结果。
    eng = state["engineering"]
    row = dict(revision=state["revision"], round=eng["round"] + 1, after=len(eng.get("tdd_runs", [])),
               commit=head, phase=plan["phase"], command=plan["setup"], interrupted=True,
               tests=[item["test"] for item in plan["tests"]])
    eng.setdefault("batches", []).append(row)


def _header(row):
    fields = {k: v for k, v in row.items() if k != "sha256"}
    return (json.dumps(fields, ensure_ascii=False, sort_keys=True) + "\n").encode()


def finish(req, state, output, code, timed_out, *, inputs):
    row = state["engineering"]["batches"][-1]
    row.pop("interrupted")
    row.update(exit_code=code, timed_out=timed_out, log=f"engineering/tdd/batches/{secrets.token_hex(12)}.log")
    if inputs:
        row["artifacts_sha256"] = inputs
    path = local(req, row["log"])
    path.parent.mkdir(parents=True, exist_ok=True)
    header = _header(row)
    with path.open("xb") as stream:
        stream.write(header)
        stream.write(output)
    checksum = hashlib.sha256(header)
    checksum.update(output)
    row["sha256"] = checksum.hexdigest()
    return row


def reference(row):
    return {key: row[key] for key in ("command", "commit", "artifacts_sha256", "log", "sha256")}


def check_log(req, row, *, entry=None, cache=None):
    # 同一次校验只读取一遍准备日志。每项仍独立比对编号、命令、提交与轮次。
    key = (row["log"], row.get("sha256"))
    header = cache.get(key) if cache is not None else None
    if header is None:
        path = local(req, row["log"])
        if not path.is_file():
            raise ValueError(f"批量准备日志缺失或已改变 {row['log']}")
        with path.open("rb") as stream:
            header = stream.readline()
            checksum = hashlib.sha256(header)
            for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                checksum.update(chunk)
        if checksum.hexdigest() != row.get("sha256"):
            raise ValueError(f"批量准备日志缺失或已改变 {row['log']}")
        if cache is not None:
            cache[key] = header
    if entry is None:
        if header != _header(row):
            raise ValueError("批量准备记录与日志不一致")
        return
    setup = json.loads(header)
    if (setup.get("exit_code") != 0 or setup.get("timed_out") or not setup.get("artifacts_sha256")
            or any(setup.get(k) != row.get(k) for k in ("command", "commit", "artifacts_sha256", "log"))
            or entry["commit"] and entry["commit"] != row["commit"]
            or any(setup.get(k) != entry[k] for k in ("revision", "round", "phase"))
            or setup.get("after", entry["number"]) >= entry["number"] or entry["test"] not in setup.get("tests", [])):
        raise ValueError("批量准备与单项测试的命令、提交或轮次不一致")


def snapshot(root):
    """准备文件由项目适配器生成，只供各测试读取。写入只允许使用单项临时目录。"""
    if root.is_symlink() or not root.is_dir() or root.resolve() != root:
        raise ValueError("批量准备目录无效")
    result = {}
    for path in root.rglob("*"):
        if path.is_symlink() or path.resolve() != path:
            raise ValueError("批量准备目录不能含链接")
        if not path.is_dir():
            if not path.is_file():
                raise ValueError("批量准备目录只支持普通文件")
            result[path.relative_to(root).as_posix()] = digest(path)
    return hashlib.sha256(json.dumps(result, sort_keys=True).encode()).hexdigest()


def environment(folder):
    env = dict(os.environ, VOLVRA_BATCH_DIR=str(folder))
    env.pop("VOLVRA_CASE_DIR", None)
    return env


@contextmanager
def isolated_case(req, folder, setup):
    with temporary_directory(fallback=req) as case:
        yield dict(environment(folder), VOLVRA_CASE_DIR=str(case))
    if snapshot(folder) != setup["artifacts_sha256"]:
        raise ValueError("测试改动了批量准备文件，请核查后恢复并重新准备")
