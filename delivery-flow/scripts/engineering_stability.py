"""在作者交回前合并正式复测与补充实测。只有登记的原命令能证明修复有效。"""
import hashlib
import os
import re
from pathlib import Path

import change_scope
from evidence_files import local
from quality_gates import checked

ROOTS = ("checks", "engineering/diagnostics")
CATEGORIES = ("product", "test", "environment", "unknown")
# 只识别有逐例结果的行，不从文档、文件名或通用构建摘要猜测测试或提交。
FAILURE = re.compile(r"^(?:--- )?(?:FAIL(?:ED)?|ERROR|TIMEOUT)\b|\.\.\.\s*(?:FAIL(?:ED)?|ERROR)\b"
                     r"|\s(?:FAIL(?:ED)?|ERROR|TIMEOUT)$|\b(?:failed|errors|skipped)\s*[:=]\s*[1-9]"
                     r"|\b(?:SKIPPED|XFAIL|XPASS)\b", re.I)
SUCCESS = re.compile(r"\bpassed\s*[:=]\s*[1-9]|\.\.\.\s*ok\b|^(?:--- )?PASS(?:ED)?\b|\sPASSED$", re.I)


def enabled(state):
    return state.get("engineering", {}).get("stability_version") == 1


def bind_finding(eng, item):
    """评审只引用本轮实际交付的测试。未归因问题按完整范围处理。"""
    data = item["stability"]
    tests = data.get("tests") if isinstance(data, dict) else None
    names = {t["test"] for t in eng["trend"][-1]["tdd"]}
    if (item["level"] != "blocker" or not isinstance(tests, list) or not tests
            or any(not isinstance(t, str) or t not in names for t in tests) or len(set(tests)) != len(tests)
            or set(data) != {"category", "tests"} or data["category"] not in CATEGORIES):
        raise ValueError("稳定性阻塞项的 stability 须填写 category 和本轮实际测试名 tests")


def obligations(eng, revision):
    """未关闭的稳定性问题在同修订内保留原测试与原条款。"""
    required = {}
    if eng.get("stability_version") != 1:
        return required
    rows = {r["round"]: r for r in eng["trend"] if r["revision"] == revision}
    for key, issue in eng["issues"].items():
        if "resolution" in issue or "stability" not in issue or issue["round"] not in rows:
            continue
        link = issue["stability"]
        for item in rows[issue["round"]]["tdd"]:
            if item["test"] in link["tests"]:
                task = required.setdefault(item["test"], {"issues": {}, "clauses": []})
                task["issues"][key] = link["category"]
                task["clauses"] = sorted(set(task["clauses"]).union(item["clauses"]))
    return required


def targeted(state, paths):
    """只在原门禁允许增量时进一步区分独立测试修复，绝不缩小生产、未知和共享路径。"""
    if not enabled(state) or not paths:
        return {}
    eng = state["engineering"]
    required = obligations(eng, state["revision"])
    blockers = {k for k, v in eng["issues"].items() if v["level"] == "blocker" and "resolution" not in v}
    categories = {key: kind for task in required.values() for key, kind in task["issues"].items()}
    if not required or categories.keys() != blockers or set(categories.values()) - {"test", "environment"}:
        return {}
    modules = state.get("impact_map", {}).get("modules", {})
    for path in paths:
        production, owners = change_scope._owners(modules, path)
        if (production or len(owners) != 1 or not change_scope.TEST_FILE.search(path)
                or change_scope.protected_paths(modules, [path]) or modules[next(iter(owners))].get("risks")):
            return {}
    return required


def _raise(error):
    raise error


def _files(req):
    req = req.absolute()
    for folder in ROOTS:
        root = local(req, folder)
        if not root.exists():
            continue
        if not root.is_dir():
            raise ValueError(f"补充诊断路径须为目录 {folder}")
        for parent, dirs, names in os.walk(root, onerror=_raise):
            for name in dirs:
                child = Path(parent) / name
                if child.is_symlink() or child.resolve() != child:
                    raise ValueError(f"补充诊断目录不能含链接 {child.relative_to(req)}")
            for name in names:
                if name.lower().endswith(".log"):
                    rel = (Path(parent) / name).relative_to(req).as_posix()
                    yield rel, _log_path(req, rel)


def _log_path(req, rel):
    """项目自有日志可以使用中文和空格，原件必须位于约定目录内。"""
    path = Path(rel)
    if (path.anchor or ".." in path.parts or ":" in rel or path.as_posix() != rel
            or not any(rel.startswith(root + "/") for root in ROOTS) or path.suffix.lower() != ".log"):
        raise ValueError(f"补充诊断路径无效 {rel}")
    source = req.absolute() / path
    if source.is_symlink() or source.resolve() != source or not source.is_file():
        raise ValueError(f"补充诊断原件缺失或已改变 {rel}")
    return source


def _digest(path):
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def baseline(req):
    return {rel: _digest(path) for rel, path in _files(req)}


def logs(req, eng, tests):
    """按本轮首次登记的摘要排除旧日志。一份日志中任何失败均优先于通过。"""
    if not tests:
        return {}
    prior = eng.get("slice_registration", {}).get("prior_logs", {})
    target = re.compile(r"(?<![\w.])(?:" + "|".join(map(re.escape, sorted(tests, key=len, reverse=True)))
                        + r")(?![\w.])")
    found = {}
    for rel, path in _files(req):
        digest = hashlib.sha256()
        results = {}
        with path.open("rb") as stream:
            for raw in stream:
                digest.update(raw)
                line = re.sub(r"\x1b\[[0-9;]*m", "", raw.decode("utf-8-sig", errors="replace")).strip()
                summary = re.sub(r"\b(?:0\s+skipped|skipped\s*[:=]\s*0)\b", "", line, flags=re.I)
                failed = bool(FAILURE.search(summary))
                if failed or SUCCESS.search(line):
                    for match in target.finditer(line):
                        name = match[0]
                        results[name] = results.get(name, False) or failed
        sha = digest.hexdigest()
        if prior.get(rel) != sha:
            for name, failed in results.items():
                found.setdefault(name, {})[rel] = {"sha256": sha, "failed": failed}
    return found


def verify_logs(req, records):
    for rel, binding in records.items():
        if _digest(_log_path(req, rel)) != binding["sha256"]:
            raise ValueError(f"补充诊断原件缺失或已改变 {rel}")


def _failed(run):
    return (run["exit_code"] not in (None, 0) or run.get("timed_out") or run.get("interrupted")
            or run.get("unverified"))


def _conditions(run):
    batch = run.get("batch")
    prepared = (batch["command"], batch["artifacts_sha256"]) if batch else None
    return run["command"], run["commit"], run["phase"], prepared


def _attempts(runs, extra):
    failures, passes = [], []
    failed_logs = {path: v for path, v in extra.items() if v["failed"]}
    for run in runs:
        if run["phase"] not in ("verify", "alternative", "diagnostic"):
            continue
        if _failed(run):
            failures.append(run["number"])
            passes.clear()
        elif run["phase"] != "diagnostic" and run["exit_code"] == 0:
            if passes and _conditions(passes[-1]) != _conditions(run):
                passes.clear()
            if failed_logs.items() <= run.get("diagnostic_logs", {}).items():
                passes.append(run)
    return dict(failed=failures, logs=sorted(failed_logs), passed=passes[-1]["number"] if passes else None,
                consecutive=[r["number"] for r in passes])


def preview(req, eng, runs, revision):
    grouped = {}
    for run in runs:
        grouped.setdefault(run["test"], []).append(run)
    required = obligations(eng, revision)
    tests = set(grouped) | set(eng.get("slice_registration", {}).get("tests", {})) | set(required)
    extra = logs(req, eng, tests)
    problems = {}
    for name in sorted(tests):
        row = _attempts(grouped.get(name, []), extra.get(name, {}))
        if name in required or row["failed"] or row["logs"]:
            problems[name] = row
    return {"categories": CATEGORIES, "diagnostic_logs": extra, "recheck": problems, "required": required}


def _explained(value):
    return checked(value) and not re.search(r"未知|不明|未明|未确定|未定位|原因待|待查|无法确定|^unknown$", value, re.I)


def validate(item, runs, last, extra, git, required):
    """保留不同候选提交上的失败。只有正式命令启动前已绑定的外部失败才能算作已复测。"""
    name = item["test"]
    pending = _attempts(runs, extra)
    if name in required and len(pending["consecutive"]) < 2:
        raise ValueError(f"{name} 须针对原稳定性阻塞项连续复测两次 {required[name]}")
    if not pending["failed"] and not pending["logs"]:
        if "instability" in item:
            raise ValueError(f"{name} 没有需要解释的失败记录")
        return
    if last["number"] != pending["passed"]:
        raise ValueError(f"{name} 补充诊断后缺少原命令复测，请用 recheck 核对 {pending}")
    note = item.get("instability")
    if (not isinstance(note, dict) or note.get("failed") != pending["failed"]
            or any(type(n) is not int for n in note["failed"]) or note.get("logs", []) != pending["logs"]
            or type(note.get("passed")) is not int or note["passed"] != pending["passed"]):
        raise ValueError(f"{name} 的 instability 须关联全部失败和最后一次复测 {pending}")
    category = note.get("category")
    if (category not in CATEGORIES[:-1] or not _explained(note.get("cause"))
            or not checked(note.get("evidence")) or note["cause"].strip() == note["evidence"].strip()):
        raise ValueError(f"{name} 须核实失败分类、原因和实测依据，原因不明不能交审")
    if category == "environment":
        if (not checked(note.get("control")) or len(pending["consecutive"]) < 2
                or note["control"].strip() == note["evidence"].strip()):
            raise ValueError(f"{name} 环境波动须记录对照条件 control 并在同一提交连续复测通过两次")
        return
    # 不能用改动说明代替对原失败提交和修复差异的核实。
    path, base = note.get("fix_path"), note.get("base")
    failed_commits = [run["commit"] for run in runs if run["number"] in pending["failed"]]
    candidates = {r["commit"] for r in runs if r.get("commit")}
    if (not isinstance(base, str) or not re.fullmatch("[0-9a-f]{40}", base)
            or base == last["commit"] or not isinstance(path, str) or path not in item.get("paths", [])
            or base not in candidates or (failed_commits and base != failed_commits[-1])
            or git is None or path not in (git.changed_files(base, last["commit"]) or [])):
        raise ValueError(f"{name} 须用 base 和 fix_path 关联原提交与实际修复差异")
    if last["commit"] in failed_commits:
        raise ValueError(f"{name} 修复提交仍有失败，不能靠重跑关闭产品或测试缺陷")
    if category == "product" and change_scope.TEST_FILE.search(path):
        raise ValueError(f"{name} 产品缺陷不能只关联测试文件")
    if category == "test" and not checked(note.get("negative_control")):
        raise ValueError(f"{name} 测试修复须在 negative_control 证明原反例仍能报错")
