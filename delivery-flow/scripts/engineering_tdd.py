"""在需求分支实跑切片测试。作者回执只描述行为与反例，门禁从本轮执行记录核对。"""
import argparse
import subprocess
import sys
from pathlib import Path

import device_leases
import engineering_slices
import engineering_stability as stability
import flow
import flow_budget
import slice_plan
import tdd_records as records
from engineering_evidence import TIMEOUT
from engineering_quality import check_branch, checked_head, current_execution, execution
from quality_gates import specific


def _ready(workflow, rid):
    state = workflow.load_state(rid)
    if (state["status"] != "running" or state["stage"] not in ("implementation", "fix")
            or state.get("engineering", {}).get("tdd_version") != 1):
        raise ValueError("仅在启用 TDD 的实现或修复阶段采集")
    workflow.check_baselines(state)
    workflow.check_handoff(state)
    return state


def recover(workflow, rid):
    """仅补登记本轮紧邻索引的日志，绝不执行项目命令。"""
    with execution(workflow, rid, "tdd", recover=True) as writer, device_leases.lock(writer, wait=30):
        state = _ready(workflow, rid)
        check_branch(rid, workflow.git)
        req = workflow.req_dir(rid)
        eng = state["engineering"]
        entry = records.pending_entry(req, state)
        if entry is None:
            return {"recovered": None}
        if slice_plan.enabled(state):
            engineering_slices.before_capture(state, entry["test"], entry["phase"])
            if entry["phase"] != "red" and entry["exit_code"] == 0:
                try:
                    records.check_output(entry["test"], records.read(req, entry), entry["phase"], {})
                except ValueError:
                    entry["unverified"] = True
        if entry["phase"] in (*records.FINAL, "diagnostic") and entry["commit"] != checked_head(state, workflow.git):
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
    if phase in (*records.FINAL, "diagnostic"):
        return checked_head(state, workflow.git)
    check_branch(state["requirement_id"], workflow.git)
    return workflow.git.head_commit()


def capture(workflow, rid, phase, test, command, *, expected=None):
    if phase not in records.PHASES or not specific(test) or not command:
        raise ValueError("TDD 请指定测试标识和实际执行命令")
    with execution(workflow, rid, "tdd") as writer:
        req = workflow.req_dir(rid)
        with device_leases.lock(writer, wait=30):
            state = _ready(workflow, rid)
            if phase == "diagnostic" and not stability.enabled(state):
                raise ValueError("本单未启用补充诊断")
            if expected is not None and _context(state) != expected[:-1]:
                raise ValueError("专项复验的阶段、修订或轮次已变化")
            flow_budget.guard(state)
            records.check_index(req, state, state["engineering"]["round"] + 1)
            engineering_slices.before_capture(state, test, phase)
            records.check_order(state, phase, test, command)
            head = _head(workflow, state, phase)
            commit = head if phase in (*records.FINAL, "diagnostic") else None
            if expected is not None and commit != expected[-1]:
                raise ValueError("专项复验期间提交发生变化")
            reservation = records.reserve(req, state, phase, test, command, commit)
        output, code, timed_out = _execute(workflow, command)
        with device_leases.lock(writer, wait=30):
            latest = current_execution(workflow, rid, state)
            if _head(workflow, latest, phase) != head:
                raise ValueError("TDD 执行期间提交发生变化，请核对原件后恢复")
            entry = records.record(req, latest, phase, test, command, commit, output, code,
                                   timed_out=timed_out, reservation=reservation)
            try:
                if phase != "red" and code == 0:
                    records.check_output(test, output.decode(errors="replace"), phase, {})
            except ValueError:
                entry["unverified"] = True
                raise
            finally:
                workflow.save_state(rid, latest)
    return entry


def _context(state):
    return state["revision"], state["stage"], state["engineering"]["round"]


def recheck(workflow, rid, test):
    """只重复目标测试的正式命令。两次均走预算、工作区、写锁及取证检查。"""
    state = _ready(workflow, rid)
    if not stability.enabled(state):
        raise ValueError("本单未启用专项复验")
    eng = state["engineering"]
    original = next((r for r in reversed(eng.get("tdd_runs", []))
                     if r["revision"] == state["revision"] and r["round"] == eng["round"] + 1
                     and r["test"] == test and r["phase"] in records.FINAL), None)
    if not original:
        raise ValueError("本轮没有该测试的正式复测命令")
    records.read(workflow.req_dir(rid), original)
    expected = (*_context(state), checked_head(state, workflow.git))
    results = []
    for _ in range(2):
        entry = capture(workflow, rid, original["phase"], test, original["command"], expected=expected)
        results.append(entry)
        if entry["exit_code"] != 0:
            break
    return results


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path.cwd())
    parser.add_argument("requirement")
    parser.add_argument("phase", choices=(*records.PHASES, "recover", "recheck"))
    parser.add_argument("test", nargs="?")
    parser.add_argument("command", nargs=argparse.REMAINDER)
    args = parser.parse_args(argv)
    root = args.root.resolve()
    try:
        workflow = flow.Flow(root, flow.load_json(flow.DEFAULT_CONFIG), flow.GitOps(root))
        if args.phase == "recheck":
            if not args.test or args.command:
                raise ValueError("recheck 只接受本轮的测试名，不能替换原命令")
            attempts = recheck(workflow, args.requirement, args.test)
            flow.print_json({"attempts": attempts})
            code = attempts[-1]["exit_code"]
            return code if code is not None else 2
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
