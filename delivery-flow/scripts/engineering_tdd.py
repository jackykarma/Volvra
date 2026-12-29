"""在需求分支实跑切片测试。作者回执只描述行为与反例，门禁从本轮执行记录核对。"""
import argparse
import hashlib
import json
import re
import subprocess
import sys
import tempfile
from pathlib import Path

import capture_pool
import slice_plan
from engineering_evidence import EMPTY_RUN, NON_PASS, TIMEOUT, no_tests_passed
from engineering_metrics import specific
from qa_evidence import local

PHASES = ("red", "green", "baseline", "verify", "alternative")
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
        with tempfile.TemporaryDirectory(dir=path.parent) as folder:
            tmp = Path(folder) / path.name
            with tmp.open("xb") as log:
                log.write(header)
                log.write(output)
            _read(req, reservation)
            tmp.replace(path)
    else:
        with path.open("xb") as log:
            log.write(header)
            log.write(output)
    entry["sha256"] = _checksum(header, output)


def _record(req, state, phase, test, command, commit, output, exit_code, *, timed_out=False, reservation=None):
    entry = _entry(state, phase, test, command, commit, exit_code)
    if timed_out:
        entry["timed_out"] = True
    _write(req, entry, output, reservation)
    state["engineering"].setdefault("tdd_runs", []).append(entry)
    return entry


def _read(req, entry):
    path = local(req, entry["log"])
    if not path.is_file():
        raise ValueError(f"TDD 日志缺失或已改变 {entry['log']}")
    with path.open("rb") as log:
        header, output = log.readline(), log.read()
    if _checksum(header, output) != entry.get("sha256"):
        raise ValueError(f"TDD 日志缺失或已改变 {entry['log']}")
    if header != _header(entry):
        raise ValueError("TDD 记录与日志不一致")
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


def _check_output(test, output, phase, item):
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


def _check_slice(item, runs, req, commit):
    test, steps = item["test"], phases(item)
    # 每步只采信最近一次，重跑上一步就要重跑后续各步。
    latest = {run["phase"]: run for run in runs}
    if tuple(sorted(latest, key=lambda p: latest[p]["number"])) != steps:
        raise ValueError(f"TDD {test} 须按顺序执行 {steps}")
    for phase in steps:
        run = latest[phase]
        if (run.get("unverified") or run["command"] != latest[steps[0]]["command"]
                or not _expected_exit(phase, run["exit_code"])
                or phase in FINAL and run["commit"] != commit):
            raise ValueError(f"TDD {test} 的 {phase} 命令、退出码或最终提交不符")
        _check_output(test, _read(req, run), phase, item)


def validate(req, state, receipt):
    eng = state["engineering"]
    check_index(req, state, eng["round"] + 1)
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
    behaviors = set()
    for item in items:
        if (not isinstance(item, dict) or not specific(item.get("behavior"))
                or not specific(item.get("test")) or item["test"] not in groups):
            raise ValueError("TDD 切片缺行为、重复引用或没有本轮测试记录")
        test = item["test"]
        if item.get("kind") == "regression" and not slice_plan.enabled(state):
            raise ValueError("regression 仅用于切片计划中的旧行为保护")
        _check_slice(item, groups.pop(test), req, commit)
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


def recheck(req, state):
    eng = state["engineering"]
    if "tdd_version" in eng:
        check_index(req, state, eng["round"])
    for run in eng.get("tdd_runs", []):
        if run["round"] == eng["round"] or state["stage"] == "release-gate":
            _read(req, run)


def _check_order(state, phase, test, command):
    eng = state["engineering"]
    previous = next((r for r in reversed(eng.get("tdd_runs", []))
                     if r["test"] == test and r["round"] == eng["round"] + 1
                     and r["revision"] == state["revision"] and r["phase"] != phase), None)
    required = {"green": ("red",), "verify": ("green", "baseline")}.get(phase)
    if required and (not previous or previous.get("unverified") or previous["phase"] not in required
                     or not _expected_exit(previous["phase"], previous["exit_code"])
                     or previous["command"] != command):
        raise ValueError(f"TDD {test} 请先用相同命令完成 {' 或 '.join(required)}")


def _ready(workflow, rid):
    state = workflow.load_state(rid)
    if (state["status"] != "running" or state["stage"] not in ("implementation", "fix")
            or state.get("engineering", {}).get("tdd_version") != 1):
        raise ValueError("仅在启用 TDD 的实现或修复阶段采集")
    workflow.check_baselines(state)
    workflow.check_handoff(state)
    return state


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


def recover(workflow, rid):
    """仅补登记本轮紧邻索引的日志，绝不执行项目命令。"""
    from engineering_quality import check_branch, checked_head, execution

    with execution(workflow, rid, "tdd", recover=True) as writer, capture_pool.lock(writer, wait=30):
        state = _ready(workflow, rid)
        check_branch(rid, workflow.git)
        req = workflow.req_dir(rid)
        eng = state["engineering"]
        pending = _unindexed(req, state, eng["round"] + 1)
        if not pending:
            return {"recovered": None}
        rel = _path({"revision": state["revision"], "round": eng["round"] + 1,
                     "number": len(eng.get("tdd_runs", [])) + 1})
        if pending != [rel]:
            raise ValueError(f"TDD 日志序号不连续或有多个未登记原件，请核对 {pending}")
        entry = _unindexed_entry(req, state, rel)
        if slice_plan.enabled(state):
            import engineering_slices
            engineering_slices.before_capture(state, entry["test"], entry["phase"])
            if entry["phase"] != "red" and entry["exit_code"] == 0:
                try:
                    _check_output(entry["test"], _read(req, entry), entry["phase"], {})
                except ValueError:
                    entry["unverified"] = True
        if entry["phase"] in FINAL and entry["commit"] != checked_head(state, workflow.git):
            entry["unverified"] = True
        eng.setdefault("tdd_runs", []).append(entry)
        workflow.save_state(rid, state)
        return {"recovered": entry}


def _execute(workflow, command):
    # 启动失败或超时也要使同一步骤上次的成功失效。
    timed_out = False
    try:
        result = subprocess.run(command, cwd=workflow.root, stdin=subprocess.DEVNULL,
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=TIMEOUT)
        output, code = result.stdout, result.returncode
    except (OSError, subprocess.TimeoutExpired) as exc:
        output, code = str(exc).encode(), None
        timed_out = isinstance(exc, subprocess.TimeoutExpired)
    return output, code, timed_out


def _head(workflow, state, phase):
    from engineering_quality import check_branch, checked_head

    if phase in FINAL:
        return checked_head(state, workflow.git)
    check_branch(state["requirement_id"], workflow.git)
    return workflow.git.head_commit()


def capture(workflow, rid, phase, test, command):
    from engineering_quality import current_execution, execution
    import engineering_slices
    import flow_budget

    if phase not in PHASES or not specific(test) or not command:
        raise ValueError("TDD 请指定测试标识和实际执行命令")
    with execution(workflow, rid, "tdd") as writer:
        req = workflow.req_dir(rid)
        with capture_pool.lock(writer, wait=30):
            state = _ready(workflow, rid)
            flow_budget.guard(state)
            check_index(req, state, state["engineering"]["round"] + 1)
            engineering_slices.before_capture(state, test, phase)
            _check_order(state, phase, test, command)
            head = _head(workflow, state, phase)
            commit = head if phase in FINAL else None
            reservation = _entry(state, phase, test, command, commit, None)
            reservation["interrupted"] = True
            _write(req, reservation, b"")
        output, code, timed_out = _execute(workflow, command)
        with capture_pool.lock(writer, wait=30):
            latest = current_execution(workflow, rid, state)
            if _head(workflow, latest, phase) != head:
                raise ValueError("TDD 执行期间提交发生变化，请核对原件后恢复")
            entry = _record(req, latest, phase, test, command, commit, output, code,
                            timed_out=timed_out, reservation=reservation)
            try:
                if phase != "red" and code == 0:
                    _check_output(test, output.decode(errors="replace"), phase, {})
            except ValueError:
                entry["unverified"] = True
                raise
            finally:
                workflow.save_state(rid, latest)
    return entry


def main(argv=None):
    # 按需导入，flow 的阶段校验也依赖本模块。
    import flow

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path.cwd())
    parser.add_argument("requirement")
    parser.add_argument("phase", choices=(*PHASES, "recover"))
    parser.add_argument("test", nargs="?")
    parser.add_argument("command", nargs=argparse.REMAINDER)
    args = parser.parse_args(argv)
    root = args.root.resolve()
    try:
        workflow = flow.Flow(root, flow.load_json(flow.DEFAULT_CONFIG), flow.GitOps(root))
        if args.phase == "recover":
            if args.test or args.command:
                raise ValueError("TDD recover 只补登记日志，不接受测试命令")
            flow.print_json(recover(workflow, args.requirement))
            return 0
        entry = capture(workflow, args.requirement, args.phase, args.test, args.command)
        flow.print_json(entry)
        return entry["exit_code"] if entry["exit_code"] is not None else 2
    except (flow.FlowError, OSError, ValueError, subprocess.TimeoutExpired) as exc:
        flow.print_json({"ok": False, "errors": [str(exc)]})
        return 2


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(main())
