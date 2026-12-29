"""用例资源的静态预检与脚本执行记录。"""
import hashlib
import json
import os
from pathlib import Path
import re

import capture_pool
import change_scope
import case_store
import qa_evidence

KINDS = ("scripts", "fixtures")
INTERPRETER = re.compile(r"(?:python(?:\d+(?:\.\d+)?)?|py|node|nodejs|sh|bash|zsh|ruby|perl)(?:\.exe)?", re.I)


def _relative(name):
    if not isinstance(name, str) or re.search(r'[\x00-\x1f\\:*?"<>|]', name):
        return False
    return all(part and part == part.strip() and not part.endswith(".")
               and not re.fullmatch(r"(?i)\.git|(?:con|prn|aux|nul|com[1-9]|lpt[1-9])(?:\..*)?", part)
               for part in name.split("/"))


def validate(item):
    if not isinstance(item, dict):
        raise ValueError("用例资源应为对象")
    for kind in KINDS:
        names = item.get(kind, [])
        if (not isinstance(names, list) or not all(map(_relative, names))
                or len(set(map(Path, names))) != len(names)):
            raise ValueError(f"{kind} 须为不重复的项目相对路径列表")


def _digest(root, name):
    return qa_evidence.digest(case_store.local(root, name))


def _scan_one(root, kind, name):
    checksum = None
    try:
        checksum = _digest(root, name)
        resource = name if kind == "scripts" else {"id": name, "path": name}
        capture_pool.preflight(root, {kind: [resource]})
    except FileNotFoundError:
        return {"sha256": None, "status": "missing"}
    except (ValueError, OSError, RuntimeError):
        return {"sha256": checksum, "status": "invalid"}
    return {"sha256": checksum, "status": "valid"}


def scan(root, item):
    validate(item)
    root = Path(root).resolve()
    return {kind: {name: _scan_one(root, kind, name) for name in item.get(kind, [])}
            for kind in KINDS}


def script_entry(root, names, command):
    """只认实际工作目录下的直接入口。解释器选项、模块、复合命令和脚本参数均不推断。"""
    if not command:
        return None
    if INTERPRETER.fullmatch(Path(command[0]).name):
        if len(command) < 2 or str(command[1]).startswith("-"):
            return None
        entry = command[1]
    elif os.path.dirname(command[0]):
        entry = command[0]
    else:
        return None  # 不能把 PATH 上的同名命令算成本项目的脚本。
    try:
        actual = Path(entry).absolute()
        root = root.resolve()
        for name in names:
            if _relative(name) and actual == root / name:
                return {"script": name, "sha256": _digest(root, name)}
    except (ValueError, OSError, RuntimeError):
        return None


def confirmed(root, script, directory, code, timed_out):
    """UI 失败可提前返回退出码。只有独立命令的退出记录或进程超时能确认已执行。"""
    try:
        if script["sha256"] != _digest(root, script["script"]):
            return False
        if code is None:
            return timed_out
        marker = re.compile(rb"\[volvra [^\]]+\] " + f"退出码 {code}".encode() + rb"\r?\n")
        with qa_evidence.local(directory, "execution.log").open("rb") as log:
            return any(marker.fullmatch(line) for line in log)
    except (ValueError, OSError, RuntimeError):
        return False


def _verified_run(root, path, checksum, plan, assets):
    record = qa_evidence.local(root, path)
    if not record.is_file() or record.stat().st_nlink != 1:
        return None
    raw = record.read_bytes()
    if hashlib.sha256(raw).hexdigest() != checksum:
        return None
    run = json.loads(raw)
    case = run["case"]
    rel = qa_evidence.run_path(run["revision"], run["build"], case, run["run"])
    if (path != f"{rel}/result.json" or run["source"] != "command" or run["definition"] != plan[case]
            or "script_run" not in run):
        return None
    stamp = run["script_run"]
    if (stamp["script"] not in assets[case].get("scripts", [])
            or not re.fullmatch("[0-9a-f]{64}", stamp["sha256"])):
        return None
    log_path = f"{rel}/execution.log"
    logs = [f["sha256"] for f in run["files"] if f["kind"] == "log" and f["path"] == log_path]
    if len(logs) != 1 or logs[0] != _digest(root, log_path):
        return None
    code = run["exit_code"]
    return case, {"script": stamp["script"], "sha256": stamp["sha256"],
                  "success": code == 0 if type(code) is int else None}


def observations(req, state):
    """只核实本轮的执行记录和命令日志。验收仍由正式门禁核对所有附件。"""
    assets = state.get("case_assets", {})
    evidence = state.get("evidence", {})
    if (not state.get("build_commit") or not evidence.get("runs")
            or not any(item.get("scripts") for item in assets.values())):
        return {}
    try:
        plan = {case["id"]: case for case in qa_evidence.check_plan(req, state)}
        root = qa_evidence.local(req, qa_evidence.ROOT)
    except (ValueError, OSError, KeyError, TypeError, RuntimeError):
        return {}
    prefix = f"r{state['revision']}/build-{state['build_commit']}/"
    result = {}
    for position, (path, checksum) in enumerate(evidence["runs"].items()):
        if (change_scope.superseded(evidence, position) or not path.startswith(prefix)
                or not path.endswith("/result.json")):
            continue
        try:
            entry = _verified_run(root, path, checksum, plan, assets)
        except (ValueError, OSError, KeyError, TypeError, RuntimeError):
            continue  # 单条旧记录不完整时，仍保留其他已核实的执行。
        if entry:
            case, observation = entry
            key = hashlib.sha256(f"{state['requirement_id']}/{path}".encode()).hexdigest()
            result.setdefault(case, {})[key] = observation
    return result


def summarize(observations_for_one_tc):
    """每个运行 ID 只计一次。只有取得退出码的执行参与成功率计算。"""
    empty = {"runs": 0, "successes": 0, "unknown": 0}
    result = {}
    for item in observations_for_one_tc.values():
        row = result.setdefault(item["script"], {**empty, "versions": {}})
        version = row["versions"].setdefault(item["sha256"], empty.copy())
        for counts in (row, version):
            counts["runs"] += 1
            counts["successes"] += item["success"] is True
            counts["unknown"] += item["success"] is None
            known = counts["runs"] - counts["unknown"]
            counts["success_rate"] = counts["successes"] / known if known else None
    return result
