"""TDD 的日志原件、执行顺序和回执校验。采集入口与工程门禁共用同一套规则。"""
import hashlib
import json
import re

import engineering_batch
import engineering_reuse as reuse
import engineering_stability as stability
import slice_plan
from engineering_evidence import EMPTY_RUN, NON_PASS, no_tests_passed
from evidence_files import local, temporary_directory
from quality_gates import checked, specific

PHASES = ("red", "green", "baseline", "verify", "alternative", "diagnostic")
EXCEPTIONS = ("visual", "scaffold", "spike")
FINAL = ("verify", "alternative")


def _path(entry):
    return f"engineering/tdd/r{entry['revision']}-{entry['round']}/{entry['number']}.log"


def _header(entry):
    fields = {k: v for k, v in entry.items() if k not in ("sha256", "unverified")}
    return (json.dumps(fields, ensure_ascii=False, sort_keys=True) + "\n").encode()


def _entry(state, phase, test, command, commit, exit_code):
    eng = state["engineering"]
    entry = dict(requirement=state["requirement_id"], revision=state["revision"], round=eng["round"] + 1,
                 stage=state["stage"], number=len(eng.get("tdd_runs", [])) + 1, phase=phase, test=test,
                 command=command, commit=commit, exit_code=exit_code)
    entry["log"] = _path(entry)
    return entry


def _checksum(header, output):
    checksum = hashlib.sha256(header)
    checksum.update(output)
    return checksum.hexdigest()


def _write(req, entry, output, reservation=None):
    path = local(req, entry["log"])
    path.parent.mkdir(parents=True, exist_ok=True)
    # 恢复时即使还没有状态索引，也能核对命令、结果和输出是否完整。
    entry["capture_sha256"] = _checksum(_header(entry), output)
    header = _header(entry)
    if reservation:
        with temporary_directory(path.parent) as folder:
            tmp = folder / path.name
            with tmp.open("xb") as log:
                log.write(header)
                log.write(output)
            read(req, reservation)
            tmp.replace(path)
    else:
        with path.open("xb") as log:
            log.write(header)
            log.write(output)
    entry["sha256"] = _checksum(header, output)


def reserve(req, state, phase, test, command, commit, *, batch=None):
    entry = _entry(state, phase, test, command, commit, None)
    if batch is not None:
        entry["batch"] = engineering_batch.reference(batch)
    if stability.enabled(state) and phase in FINAL:
        logs = stability.logs(req, state["engineering"], [test]).get(test)
        if logs:
            entry["diagnostic_logs"] = logs
    if fingerprint := reuse.capture(req, state, entry):
        entry["inputs_sha256"] = fingerprint
    entry["interrupted"] = True
    _write(req, entry, b"")
    return entry


def record(req, state, phase, test, command, commit, output, exit_code, *, timed_out=False, reservation=None):
    entry = _entry(state, phase, test, command, commit, exit_code)
    if reservation and "batch" in reservation:
        entry["batch"] = reservation["batch"]
    if reservation and reservation.get("diagnostic_logs"):
        entry["diagnostic_logs"] = reservation["diagnostic_logs"]
    if reservation and reservation.get("inputs_sha256") and reuse.capture(req, state, entry) == reservation["inputs_sha256"]:
        entry["inputs_sha256"] = reservation["inputs_sha256"]
    if timed_out:
        entry["timed_out"] = True
    _write(req, entry, output, reservation)
    state["engineering"].setdefault("tdd_runs", []).append(entry)
    return entry


def read(req, entry, *, setups=None):
    path = local(req, entry["log"])
    if not path.is_file():
        raise ValueError(f"TDD 日志缺失或已改变 {entry['log']}")
    with path.open("rb") as log:
        header, output = log.readline(), log.read()
    if _checksum(header, output) != entry.get("sha256"):
        raise ValueError(f"TDD 日志缺失或已改变 {entry['log']}")
    if header != _header(entry):
        raise ValueError("TDD 记录与日志不一致")
    if "batch" in entry:
        engineering_batch.check_log(req, entry["batch"], entry=entry, cache=setups)
    return output.decode(errors="replace")


def _unindexed(req, state, number):
    folder = f"engineering/tdd/r{state['revision']}-{number}"
    directory = local(req, folder)
    if not directory.is_dir():
        return []
    indexed = {r["log"] for r in state["engineering"].get("tdd_runs", [])
               if r["revision"] == state["revision"] and r["round"] == number}
    return sorted(f"{folder}/{p.name}" for p in directory.iterdir()
                  if p.suffix.lower() == ".log" and f"{folder}/{p.name}" not in indexed)


def check_index(req, state, number):
    pending = _unindexed(req, state, number)
    if pending:
        raise ValueError(f"TDD 有执行中或未登记的日志 {pending[0]}，请先核对命令和副作用，"
                         f"再执行 engineering_tdd.py {state['requirement_id']} recover")


def pending_tests(state, number, *, phase=None):
    eng = state["engineering"]
    batches = [row for row in eng.get("batches", [])
               if row["revision"] == state["revision"] and row["round"] == number
               and (phase is None or row["phase"] == phase)]
    if not batches:
        return set()
    # 只看计划登记后同一步骤的实跑。失败和跳过仍由原门禁拦截。
    latest = {(r["phase"], r["test"]): r["number"] for r in eng.get("tdd_runs", [])
              if r["revision"] == state["revision"] and r["round"] == number}
    # 准备失败且从未启动的测试可撤销或改绑。已启动的绑定由切片登记门禁保护。
    tests = eng.get("slice_registration", {}).get("tests", {})
    return {name for row in batches for name in row["tests"]
            if name in tests and row["phase"] in phases(tests[name])
            and latest.get((row["phase"], name), 0) <= row["after"]}


def check_pending(req, state, number, *, setups=None):
    eng = state["engineering"]
    if pending := pending_tests(state, number):
        raise ValueError(f"批量准备后仍有未执行的测试，请单独补跑或重新组批 {sorted(pending)}")
    for row in eng.get("batches", []):
        if not row.get("interrupted") and (row["round"] == number or state["stage"] == "release-gate"):
            engineering_batch.check_log(req, row, cache=setups)


def _expected_exit(phase, code):
    return type(code) is int and (0 < code < 126 if phase == "red" else code == 0)


def _failure_text(test, target, output):
    """识别框架给出的用例归属，不能从整套测试中拼出一次红灯。"""
    counts = re.findall(r"^Ran (\d+) tests? in ", output, re.M)
    if counts:  # unittest 的 FAIL 与 ERROR 分别表示断言失败和执行异常。
        failures = list(re.finditer(r"^(FAIL|ERROR): (.+)$", output, re.M))
        if (counts != ["1"] or len(failures) != 1 or failures[0][1] != "FAIL"
                or not re.search(target, failures[0][2])):
            raise ValueError(f"TDD {test} 须单独运行并由目标用例断言失败")
        return output[failures[0].end():].partition("\nRan 1 test in ")[0]

    # pytest 的失败摘要、Go 的失败行、其他框架的逐例结果。无此格式时保留原断言供评审。
    named = re.findall(r"^(?:FAILED |--- FAIL: )([^\r\n]+)", output, re.M)
    if (any(not re.search(target, row.partition(" - ")[0]) for row in named)
            or re.search(target + r"[^\n]*?\s(?:ok|passed|pass)\b", output, re.I)
            or re.search(r"\b(?:ImportError|ModuleNotFoundError|SyntaxError|FileNotFoundError|"
                         r"PermissionError|TimeoutError|ConnectionError|ENOENT|EACCES)\b|"
                         r"command not found|can't open file|cannot find module|no such file or directory|"
                         r"error collecting|error at setup|no tests found|compilation failed", output, re.I)):
        raise ValueError(f"TDD {test} 请排除环境错误，单独运行目标用例并确认断言失败")
    return output


def check_output(test, output, phase, item):
    output = re.sub(r"\x1b\[[0-9;]*m", "", output)
    target = r"(?<!\w)" + re.escape(test) + r"(?!\w)"
    # 常见测试框架即使没有跳过用例，也会输出 “0 skipped” 或 “ignored: 0”。
    skip = rf"\b(?:{NON_PASS}|unexpected success(?:es)?)\b"
    # 只忽略断言消息本身。保留同一行的执行状态和后续框架摘要。
    summary = re.sub(r"\b(?:AssertionError|AssertionFailedError):[^\r\n]*", "", output)
    summary = re.sub(rf"\b0\s+{skip}|{skip}\s*[:=]\s*0\b", "", summary, flags=re.I)
    if (not re.search(target, output) or re.search(rf"{skip}|--- SKIP:", summary, re.I)
            or EMPTY_RUN.search(summary) or phase != "red" and no_tests_passed(summary.splitlines())):
        raise ValueError(f"TDD {test} 须实际执行目标测试，不能跳过测试、标记预期失败或接受意外成功")
    if phase != "red" and re.search(r"^(?:FAILED\b|ERROR:|--- FAIL:)|\.\.\. (?:FAILED|FAIL|ERROR)\b", summary, re.M):
        raise ValueError(f"TDD {test} 日志仍含失败结果，请核对实际用例和命令退出码")
    if phase == "red":
        failure = item.get("failure")
        detail = _failure_text(test, target, output)
        if not specific(failure) or failure.strip() == test or failure.strip() not in detail:
            raise ValueError(f"TDD {test} 需引用红灯日志中的预期断言失败")


def phases(item):
    kind = item.get("kind", "behavior")
    if kind == "behavior":
        return ("red", "green", "verify")
    if kind in ("refactor", "regression"):
        return ("baseline", "verify")
    if kind in EXCEPTIONS and specific(item.get("reason")):
        return ("alternative",)
    raise ValueError("TDD 例外只允许纯视觉、空脚手架或隔离实验，须写明理由并实跑替代验证")


def unstable(runs):
    """同一轮、同一提交的最终验证发生失败再通过。红灯和开发中的绿灯不参与。"""
    groups = {}
    for run in runs:
        if run["phase"] not in FINAL or not run.get("commit"):
            continue
        key = (run["revision"], run["round"], run["test"], run["phase"], run["commit"], tuple(run["command"]))
        groups.setdefault(key, []).append(run)
    result = []
    for group in groups.values():
        last = group[-1]
        phase = last["phase"]
        if not _expected_exit(phase, last["exit_code"]) or last.get("unverified"):
            continue
        failed = [r["number"] for r in group[:-1] if r.get("timed_out") or r.get("unverified")
                  or (r["exit_code"] is not None and not _expected_exit(phase, r["exit_code"]))]
        if failed:
            result.append(dict(test=last["test"], phase=phase, commit=last["commit"],
                               failed=failed, passed=last["number"]))
    return result


def _check_instability(req, item, runs, last):
    problem = next((row for row in unstable(runs) if row["passed"] == last["number"]), None)
    if not problem:
        if "instability" in item:
            raise ValueError(f"TDD {item['test']} 当前提交没有对应的不稳定记录，请核对 instability")
        return
    failed = problem["failed"]
    for run in runs:
        if run["number"] in failed:
            read(req, run)
    note = item.get("instability")
    if (not isinstance(note, dict) or note.get("failed") != failed
            or any(type(n) is not int for n in note["failed"])
            or type(note.get("passed")) is not int or note["passed"] != last["number"]
            or not specific(note.get("cause")) or not checked(note.get("evidence"))
            or note["cause"].strip() == note["evidence"].strip()):
        raise ValueError(f"TDD {item['test']} 同一提交复测不稳定，请核实原因及补测结果，"
                         f"在 instability 填写 failed={failed}、passed={last['number']}、cause 和 evidence")


def _check_slice(item, runs, req, commit, *, review_evidence=False, extra=None, git=None, required=None, setups=None):
    test, steps = item["test"], phases(item)
    # 每步只采信最近一次，重跑上一步就要重跑后续各步。
    latest = {run["phase"]: run for run in runs if extra is None or run["phase"] != "diagnostic"}
    if tuple(sorted(latest, key=lambda p: latest[p]["number"])) != steps:
        raise ValueError(f"TDD {test} 须按顺序执行 {steps}")
    for phase in steps:
        run = latest[phase]
        if (run.get("unverified") or run["command"] != latest[steps[0]]["command"]
                or not _expected_exit(phase, run["exit_code"])
                or phase in FINAL and run["commit"] != commit):
            raise ValueError(f"TDD {test} 的 {phase} 命令、退出码或最终提交不符")
        check_output(test, read(req, run, setups=setups), phase, item)
    if extra is not None:
        for run in runs:
            if run["phase"] in (*FINAL, "diagnostic"):
                if run is not latest[steps[-1]]:
                    read(req, run, setups=setups)
                stability.verify_logs(req, run.get("diagnostic_logs", {}))
        stability.validate(item, runs, latest[steps[-1]], extra, git, required or {})
    elif review_evidence:
        _check_instability(req, item, runs, latest[steps[-1]])


def reuse_plan(req, state, git, head, tests):
    """只读复测建议。正式交回还会按真实差异、红灯断言和最终回执重算。"""
    eng = state["engineering"]
    number = eng["round"] + 1
    check_index(req, state, number)
    pending = pending_tests(state, number)
    setups = {}
    groups = {name: [] for name in tests}
    for row in eng.get("tdd_runs", []):
        if row["round"] == number and row["revision"] == state["revision"] and row["test"] in groups:
            read(req, row, setups=setups)
            groups[row["test"]].append(row)
    diagnostics = stability.logs(req, eng, tests)
    decision = reuse.Decision(req, state, git, head)
    current, inherited, rerun = [], {}, {}
    for name, runs in groups.items():
        row = next((r for r in reversed(runs) if r["phase"] != "diagnostic"), None)
        extra = diagnostics.get(name, {})
        if name in pending or not row or row["phase"] not in FINAL or row["exit_code"] != 0 or row.get("unverified"):
            rerun[name] = "尚无有效的最终验证"
        elif row["commit"] == head:
            passed = stability._attempts(runs, extra)
            if (passed["passed"] != row["number"] or name in decision.required and len(passed["consecutive"]) < 2):
                rerun[name] = "须核对失败和专项复验要求"
            else:
                current.append(name)
        elif reason := decision.reason(row, runs, extra, decision.reg["paths"][name]):
            rerun[name] = reason
        else:
            inherited[name] = reuse.source(row)
    return dict(ok=True, mode="reuse", commit=head, current=current, reused=inherited, rerun=rerun)


def validate(req, state, receipt, *, git=None, reused=None):
    eng = state["engineering"]
    check_index(req, state, eng["round"] + 1)
    setups = {}
    check_pending(req, state, eng["round"] + 1, setups=setups)
    items = receipt.get("tdd")
    commit = receipt["commit"]
    if not isinstance(items, list) or not items or not re.fullmatch(r"[0-9a-f]{40}", commit):
        raise ValueError("TDD 通过回执须提供非空 tdd 行为切片及完整提交号")
    groups = {}
    for number, run in enumerate(eng.get("tdd_runs", []), 1):
        if run["round"] != eng["round"] + 1 or run["revision"] != state["revision"]:
            continue
        if (run["stage"] != receipt["stage"] or run["requirement"] != state["requirement_id"] or run["number"] != number
                or run["log"] != _path(run)):
            raise ValueError("TDD 证据与本轮需求、阶段或路径不一致")
        groups.setdefault(run["test"], []).append(run)
    diagnostics = stability.logs(req, eng, groups) if stability.enabled(state) else None
    required = stability.obligations(eng, state["revision"])
    behaviors = set()
    decision = None
    for item in items:
        if (not isinstance(item, dict) or not specific(item.get("behavior"))
                or not specific(item.get("test")) or item["test"] not in groups):
            raise ValueError("TDD 切片缺行为、重复引用或没有本轮测试记录")
        test = item["test"]
        if item.get("kind") == "regression" and not slice_plan.enabled(state):
            raise ValueError("regression 仅用于切片计划中的旧行为保护")
        runs = groups.pop(test)
        final = next((r for r in reversed(runs) if r["phase"] in FINAL), None)
        expected = commit
        if (final and final["commit"] != commit and reuse.enabled(state) and git is not None
                and reused is not None):
            if decision is None:
                decision = reuse.Decision(req, state, git, commit, items=items)
            if reason := decision.reason(final, runs, diagnostics.get(test, {}), item["paths"]):
                raise ValueError(f"TDD {test} 请在最终提交复测，{reason}")
            expected = final["commit"]
            reused[test] = reuse.source(final)
        _check_slice(item, runs, req, expected, setups=setups, review_evidence=eng.get("review_evidence_version") == 1,
                     extra=diagnostics.get(test, {}) if diagnostics is not None else None, git=git, required=required)
        if item.get("kind", "behavior") == "behavior":
            behaviors.add(test)
    # 误填标识且程序从未启动时仅留档。超时属于已启动，重跑失败也不能抹掉原执行。
    missing = [test for test, runs in groups.items()
               if any(r["exit_code"] is not None or r.get("timed_out") or r.get("interrupted") for r in runs)]
    if missing:
        raise ValueError(f"TDD 回执漏列本轮测试 {missing}")
    if ((receipt["stage"] == "fix" and not behaviors)
            or any(fix["regression"] not in behaviors for fix in receipt.get("fixes", []))):
        raise ValueError("TDD 缺陷修复须用 fixes.regression 对应的反例完成红灯、绿灯和复测")
    return diagnostics


def recheck(req, state):
    eng = state["engineering"]
    setups = {}
    if "tdd_version" in eng:
        check_index(req, state, eng["round"])
        check_pending(req, state, eng["round"], setups=setups)
    if stability.enabled(state) and eng.get("trend"):
        for row in eng["trend"]:
            if row["round"] == eng["round"] or state["stage"] == "release-gate":
                if eng.get("efficiency_version") == 1:
                    latest = {r["test"]: r for r in eng.get("tdd_runs", []) if r["round"] == row["round"]
                              and r["revision"] == row["revision"] and r["phase"] in FINAL}
                    actual = {name: reuse.source(r) for name, r in latest.items()
                              if r.get("inputs_sha256") and r["commit"] != row["commit"]}
                    if actual != row.get("reused", {}):
                        raise ValueError("切片复用记录与原始实测不一致")
                for logs in row.get("diagnostic_logs", {}).values():
                    stability.verify_logs(req, logs)
        if state["stage"] == "engineering-review":
            current = eng["trend"][-1]
            extra = stability.logs(req, eng, [item["test"] for item in current["tdd"]])
            for test, logs in extra.items():
                saved = current.get("diagnostic_logs", {}).get(test, {})
                if any(row["failed"] and path not in saved for path, row in logs.items()):
                    raise ValueError(f"{test} 交审后出现新的诊断失败，须退回核查")
    for run in eng.get("tdd_runs", []):
        if run["round"] == eng["round"] or state["stage"] == "release-gate":
            read(req, run, setups=setups)


def check_order(state, phase, test, command):
    eng = state["engineering"]
    previous = next((r for r in reversed(eng.get("tdd_runs", []))
                     if r["test"] == test and r["round"] == eng["round"] + 1
                     and r["revision"] == state["revision"] and r["phase"] not in (phase, "diagnostic")), None)
    required = {"green": ("red",), "verify": ("green", "baseline")}.get(phase)
    if required and (not previous or previous.get("unverified") or previous["phase"] not in required
                     or not _expected_exit(previous["phase"], previous["exit_code"])
                     or previous["command"] != command):
        raise ValueError(f"TDD {test} 请先用相同命令完成 {' 或 '.join(required)}")


def _unindexed_entry(req, state, rel):
    path = local(req, rel)
    with path.open("rb") as log:
        header, output = log.readline(), log.read()
    entry = json.loads(header)
    if (not isinstance(entry, dict) or header != _header(entry)
            or entry.get("phase") not in PHASES or not specific(entry.get("test"))
            or not isinstance(entry.get("command"), list) or not entry["command"]
            or not all(isinstance(a, str) for a in entry["command"])
            or not {"exit_code", "commit"} <= entry.keys()):
        raise ValueError(f"TDD 日志头无效 {rel}")
    expected = _entry(state, entry["phase"], entry["test"], entry["command"], entry["commit"], entry["exit_code"])
    if any(entry.get(k) != v for k, v in expected.items()):
        raise ValueError(f"TDD 日志与本轮需求、阶段或路径不一致 {rel}")
    if "capture_sha256" in entry:
        seal = entry.pop("capture_sha256")
        if _checksum(_header(entry), output) != seal:
            raise ValueError(f"TDD 日志不完整或已改变 {rel}")
        entry["capture_sha256"] = seal
    else:
        # 旧版未登记的日志没有独立摘要。仅留档，不能采信其成功或预期红灯。
        entry["unverified"] = True
    entry["sha256"] = _checksum(header, output)
    return entry


def pending_entry(req, state):
    eng = state["engineering"]
    pending = _unindexed(req, state, eng["round"] + 1)
    if not pending:
        return None
    rel = _path({"revision": state["revision"], "round": eng["round"] + 1,
                 "number": len(eng.get("tdd_runs", [])) + 1})
    if pending != [rel]:
        raise ValueError(f"TDD 日志序号不连续或有多个未登记原件，请核对 {pending}")
    return _unindexed_entry(req, state, rel)
