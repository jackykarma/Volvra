"""在需求分支实跑切片测试。作者回执只描述行为与反例，门禁从本轮执行记录核对。"""
import argparse
import subprocess
import sys
from pathlib import Path

import device_leases
import engineering_batch as batches
import engineering_reuse as reuse
import engineering_slices
import engineering_stability as stability
import flow
import flow_budget
import receipt_protocol
import slice_plan
import tdd_records as records
from engineering_evidence import TIMEOUT
from engineering_quality import check_branch, checked_head, current_execution, execution
from evidence_files import temporary_directory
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


def _execute(workflow, command, *, env=None):
    # 启动失败或超时也要使同一步骤上次的成功失效。
    try:
        result = subprocess.run(command, cwd=workflow.root, env=env, stdin=subprocess.DEVNULL,
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=TIMEOUT)
        return result.stdout, result.returncode, False
    except subprocess.TimeoutExpired as exc:
        return exc.output or str(exc).encode(), None, True
    except OSError as exc:
        return str(exc).encode(), None, False


def _head(workflow, state, phase, setup=None):
    if setup or phase in (*records.FINAL, "diagnostic"):
        return checked_head(state, workflow.git)
    check_branch(state["requirement_id"], workflow.git)
    return workflow.git.head_commit()


def capture(workflow, rid, phase, test, command, *, expected=None):
    if phase not in records.PHASES or not specific(test) or not command:
        raise ValueError("TDD 请指定测试标识和实际执行命令")
    with execution(workflow, rid, "tdd") as writer:
        _, entry = _one(workflow, rid, writer, phase, test, command, expected=expected)
        return entry


def _one(workflow, rid, writer, phase, test, command, *, expected=None, previous=None, folder=None):
    req = workflow.req_dir(rid)
    with device_leases.lock(writer, wait=30):
        state = current_execution(workflow, rid, previous) if previous else _ready(workflow, rid)
        if phase == "diagnostic" and not stability.enabled(state):
            raise ValueError("本单未启用补充诊断")
        if expected is not None and _context(state) != expected[:-1]:
            raise ValueError("专项复验的阶段、修订或轮次已变化")
        flow_budget.guard(state)
        records.check_index(req, state, state["engineering"]["round"] + 1)
        engineering_slices.before_capture(state, test, phase)
        records.check_order(state, phase, test, command)
        setup = state["engineering"]["batches"][-1] if folder else None
        head = _head(workflow, state, phase, setup)
        commit = head if phase in (*records.FINAL, "diagnostic") else None
        if expected is not None and commit != expected[-1]:
            raise ValueError("专项复验期间提交发生变化")
        if setup and head != setup["commit"]:
            raise ValueError("批量准备后提交发生变化")
        reservation = records.reserve(req, state, phase, test, command, commit, batch=setup)
    if setup:
        with batches.isolated_case(req, folder, setup) as env:
            output, code, timed_out = _execute(workflow, command, env=env)
    else:
        output, code, timed_out = _execute(workflow, command)
    with device_leases.lock(writer, wait=30):
        latest = current_execution(workflow, rid, state)
        if _head(workflow, latest, phase, setup) != head:
            raise ValueError("TDD 执行期间提交发生变化，请核对原件后恢复")
        entry = records.record(req, latest, phase, test, command, commit, output, code,
                               timed_out=timed_out, reservation=reservation)
        try:
            if phase != "red" and code == 0:
                records.check_output(test, output.decode(errors="replace"), phase, {})
        except ValueError:
            entry["unverified"] = True
            if not setup:
                raise
        finally:
            workflow.save_state(rid, latest)
    return latest, entry


def batch(workflow, rid, plan, *, replay=None):
    batches.validate(plan)
    req, phase = workflow.req_dir(rid), plan["phase"]
    with execution(workflow, rid, "tdd") as writer, temporary_directory(fallback=req) as folder:
        with device_leases.lock(writer, wait=30):
            state = current_execution(workflow, rid, replay[0]) if replay else _ready(workflow, rid)
            if not reuse.enabled(state):
                raise ValueError("本单未启用切片批量执行")
            flow_budget.guard(state)
            records.check_index(req, state, state["engineering"]["round"] + 1)
            for item in plan["tests"]:
                engineering_slices.before_capture(state, item["test"], phase)
                records.check_order(state, phase, item["test"], item["command"])
            head = checked_head(state, workflow.git)
            if replay and head != replay[1]:
                raise ValueError("专项复验期间提交发生变化")
            batches.start(state, plan, head)
            workflow.save_state(rid, state)
        result = _execute(workflow, plan["setup"], env=batches.environment(folder))
        inputs = batches.snapshot(folder) if result[1] == 0 else None
        with device_leases.lock(writer, wait=30):
            latest = current_execution(workflow, rid, state)
            setup = batches.finish(req, latest, *result, inputs=inputs)
            workflow.save_state(rid, latest)
            if checked_head(latest, workflow.git) != head:
                raise ValueError("批量准备期间提交发生变化")
        runs, passed = [], set()
        if setup["exit_code"] == 0:
            # 专项复验只准备一次，隔离两次操作的数据，避免将不同制品拼成连续通过。
            for item in plan["tests"] * (2 if replay else 1):
                latest, entry = _one(workflow, rid, writer, phase, **item, previous=latest, folder=folder)
                runs.append(entry)
                if entry["exit_code"] == 0 and not entry.get("unverified"):
                    passed.add(entry["test"])
                elif replay or entry["exit_code"] is None:
                    passed.discard(entry["test"])
                    break  # 专项失败即停。超时或未能启动也须先核实现场。
        retry = [test for test in setup["tests"] if test not in passed]
        return dict(ok=not retry, setup=setup, runs=runs, retry=retry)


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
    if "batch" in original:
        plan = dict(phase=original["phase"], setup=original["batch"]["command"],
                    tests=[dict(test=test, command=original["command"])])
        result = batch(workflow, rid, plan, replay=(state, expected[-1]))
        if not result["runs"]:
            raise ValueError(f"专项复验准备失败，未执行 {test}，请核对 {result['setup']['log']}")
        return result["runs"]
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
    parser.add_argument("phase", choices=(*records.PHASES, "recover", "recheck", "batch"))
    parser.add_argument("test", nargs="?")
    parser.add_argument("command", nargs=argparse.REMAINDER)
    args = parser.parse_args(argv)
    root = args.root.resolve()
    try:
        workflow = flow.Flow(root, flow.load_json(flow.DEFAULT_CONFIG), flow.GitOps(root))
        if args.phase == "batch":
            if not args.test or args.command:
                raise ValueError("batch 只接受一个 JSON 计划文件")
            result = batch(workflow, args.requirement, receipt_protocol.read_receipt(Path(args.test)))
            flow.print_json(result)
            return 0 if result["ok"] else 1
        if args.phase == "recheck":
            if not args.test or args.command:
                raise ValueError("recheck 只接受本轮的测试名，不能替换原命令")
            attempts = recheck(workflow, args.requirement, args.test)
            flow.print_json({"attempts": attempts})
            code = attempts[-1]["exit_code"]
            return code if code is not None and not attempts[-1].get("unverified") else 2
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
