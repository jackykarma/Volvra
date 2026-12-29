"""在需求分支实跑切片测试。作者回执只描述行为与反例，门禁从本轮执行记录核对。"""
import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

from engineering_evidence import EMPTY_RUN, NON_PASS, TIMEOUT, no_tests_passed
from engineering_metrics import specific
from qa_evidence import digest, local

PHASES = ("red", "green", "baseline", "verify", "alternative")
EXCEPTIONS = ("visual", "scaffold", "spike")
FINAL = ("verify", "alternative")


def _path(entry):
    return f"engineering/tdd/r{entry['revision']}-{entry['round']}/{entry['number']}.log"


def _header(entry):
    fields = {k: v for k, v in entry.items() if k != "sha256"}
    return (json.dumps(fields, ensure_ascii=False, sort_keys=True) + "\n").encode()


def _record(req, state, phase, test, command, commit, output, exit_code, *, timed_out=False):
    eng = state["engineering"]
    runs = eng.setdefault("tdd_runs", [])
    entry = dict(requirement=state["requirement_id"], revision=state["revision"], round=eng["round"] + 1,
                 stage=state["stage"], number=len(runs) + 1, phase=phase, test=test,
                 command=command, commit=commit, exit_code=exit_code)
    if timed_out:
        entry["timed_out"] = True
    entry["log"] = _path(entry)
    path = local(req, entry["log"])
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("xb") as log:
        log.write(_header(entry))
        log.write(output)
    entry["sha256"] = digest(path)
    runs.append(entry)
    return entry


def _read(req, entry):
    path = local(req, entry["log"])
    if not path.is_file() or digest(path) != entry.get("sha256"):
        raise ValueError(f"TDD 日志缺失或已改变 {entry['log']}")
    with path.open("rb") as log:
        if log.readline() != _header(entry):
            raise ValueError("TDD 记录与日志不一致")
        return log.read().decode(errors="replace")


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


def _check_slice(item, runs, req, commit):
    test, kind = item["test"], item.get("kind", "behavior")
    if kind == "behavior":
        phases = ("red", "green", "verify")
    elif kind == "refactor":
        phases = ("baseline", "verify")
    elif kind in EXCEPTIONS and specific(item.get("reason")):
        phases = ("alternative",)
    else:
        raise ValueError("TDD 例外只允许纯视觉、空脚手架或隔离实验，须写明理由并实跑替代验证")
    # 每步只采信最近一次，重跑上一步就要重跑后续各步。
    latest = {run["phase"]: run for run in runs}
    if tuple(sorted(latest, key=lambda p: latest[p]["number"])) != phases:
        raise ValueError(f"TDD {test} 须按顺序执行 {phases}")
    for phase in phases:
        run = latest[phase]
        if (run["command"] != latest[phases[0]]["command"] or not _expected_exit(phase, run["exit_code"])
                or phase in FINAL and run["commit"] != commit):
            raise ValueError(f"TDD {test} 的 {phase} 命令、退出码或最终提交不符")
        _check_output(test, _read(req, run), phase, item)


def validate(req, state, receipt):
    eng = state["engineering"]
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
        _check_slice(item, groups.pop(test), req, commit)
        if item.get("kind", "behavior") == "behavior":
            behaviors.add(test)
    # 误填标识且程序从未启动时仅留档。超时属于已启动，重跑失败也不能抹掉原执行。
    missing = [test for test, runs in groups.items()
               if any(r["exit_code"] is not None or r.get("timed_out") for r in runs)]
    if missing:
        raise ValueError(f"TDD 回执漏列本轮测试 {missing}")
    if ((receipt["stage"] == "fix" and not behaviors)
            or any(fix["regression"] not in behaviors for fix in receipt.get("fixes", []))):
        raise ValueError("TDD 缺陷修复须用 fixes.regression 对应的反例完成红灯、绿灯和复测")


def recheck(req, state):
    eng = state["engineering"]
    for run in eng.get("tdd_runs", []):
        if run["round"] == eng["round"] or state["stage"] == "release-gate":
            _read(req, run)


def _check_order(state, phase, test, command):
    eng = state["engineering"]
    previous = next((r for r in reversed(eng.get("tdd_runs", []))
                     if r["test"] == test and r["round"] == eng["round"] + 1
                     and r["revision"] == state["revision"] and r["phase"] != phase), None)
    required = {"green": ("red",), "verify": ("green", "baseline")}.get(phase)
    if required and (not previous or previous["phase"] not in required
                     or not _expected_exit(previous["phase"], previous["exit_code"])
                     or previous["command"] != command):
        raise ValueError(f"TDD {test} 请先用相同命令完成 {' 或 '.join(required)}")


def capture(workflow, rid, phase, test, command):
    from engineering_quality import check_branch, checked_head

    state = workflow.load_state(rid)
    if (state["status"] != "running" or state["stage"] not in ("implementation", "fix")
            or state.get("engineering", {}).get("tdd_version") != 1):
        raise ValueError("仅在启用 TDD 的实现或修复阶段采集")
    if not specific(test) or not command:
        raise ValueError("TDD 请指定测试标识和实际执行命令")
    workflow.check_baselines(state)
    workflow.check_handoff(state)
    _check_order(state, phase, test, command)
    head = None
    if phase in FINAL:
        head = checked_head(state, workflow.git)
    else:
        check_branch(rid, workflow.git)
    # 启动失败或超时也要使同一步骤上次的成功失效。
    timed_out = False
    try:
        result = subprocess.run(command, cwd=workflow.root, stdin=subprocess.DEVNULL,
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=TIMEOUT)
        output, code = result.stdout, result.returncode
    except (OSError, subprocess.TimeoutExpired) as exc:
        output, code = str(exc).encode(), None
        timed_out = isinstance(exc, subprocess.TimeoutExpired)
    if head and head != checked_head(state, workflow.git):
        raise ValueError("TDD 执行期间提交发生变化，请重新执行")
    entry = _record(workflow.req_dir(rid), state, phase, test, command, head, output, code, timed_out=timed_out)
    workflow.save_state(rid, state)
    if phase != "red" and code == 0:
        _check_output(test, output.decode(errors="replace"), phase, {})
    return entry


def main(argv=None):
    # 按需导入，flow 的阶段校验也依赖本模块。
    import flow

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path.cwd())
    parser.add_argument("requirement")
    parser.add_argument("phase", choices=PHASES)
    parser.add_argument("test")
    parser.add_argument("command", nargs=argparse.REMAINDER)
    args = parser.parse_args(argv)
    root = args.root.resolve()
    try:
        workflow = flow.Flow(root, flow.load_json(flow.DEFAULT_CONFIG), flow.GitOps(root))
        entry = flow.serialized(capture)(workflow, args.requirement, args.phase, args.test, args.command)
        flow.print_json(entry)
        return entry["exit_code"] if entry["exit_code"] is not None else 2
    except (flow.FlowError, OSError, ValueError, subprocess.TimeoutExpired) as exc:
        flow.print_json({"ok": False, "errors": [str(exc)]})
        return 2


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(main())
