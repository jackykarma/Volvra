"""在目标提交的独立副本执行工程检查，门禁从原始记录复核每项最近一次结果。"""
import json
import os
import re
import subprocess
from datetime import datetime
from pathlib import Path

import capture_pool
import evidence_files
import receipt_protocol
from evidence_files import digest, local, temporary_directory

ROOT = "engineering/evidence"
REQUIRED = ("build", "static", "unit", "regression")
EXEMPTIBLE = ("complexity", "duplication", "architecture")
OPTIONAL = (*EXEMPTIBLE, "mutation")
TIMEOUT = 3600

# 只判定日志能明确说明的空跑。自定义框架没有通用摘要时仍由独立评审核对。
EMPTY_RUN = re.compile(r"\b(?:no (?:matching )?tests? (?:ran|found|collected|executed|files|to run)|"
                       r"collected 0 (?:items?|tests?)|(?:ran|running|executed) 0 tests?|"
                       r"0 tests? (?:collected|executed|found|ran)|0 tests?$)\b", re.I | re.M)
PASSED = re.compile(r"\b(\d+) (?:tests? )?passed\b|\bpassed\s*[:=]\s*(\d+)\b|^# pass (\d+)\b", re.I)
TOTAL = re.compile(r"\btests? run:\s*(\d+)|\b(\d+) tests? completed\b|\b(\d+) total\b", re.I)
NON_PASS = r"(?:skipped|ignored|disabled|expected ?failures?|xfail(?:ed)?|xpass(?:ed)?)"
EXCLUDED = rf"(?:{NON_PASS}|deselected|pending)"
OMITTED = re.compile(rf"\b(\d+) (?:tests? )?{EXCLUDED}\b|\b{EXCLUDED}\s*[:=]\s*(\d+)\b", re.I)


def no_tests_passed(lines):
    """多套测试共用一条命令时，只要有一套确实通过了用例，就不属于全部空跑。"""
    empty = False
    ran = None
    for raw in lines:
        line = re.sub(r"\x1b\[[0-9;]*m", "", raw).strip()
        if match := re.match(r"Ran (\d+) tests?\b", line):
            ran = int(match[1])
            empty |= ran == 0
            continue
        if line.startswith("--- PASS:"):
            return False
        if passed := PASSED.search(line):
            if int(passed[passed.lastindex]):
                return False
            empty = True
            continue
        # unittest 分两行给出总数和跳过、预期失败数。其他框架常在同一行汇总。
        omitted = sum(int(a or b) for a, b in OMITTED.findall(line))
        if ran is not None and line.startswith("OK"):
            total, ran = ran, None
        elif (counts := TOTAL.search(line)) and ("test" in line.lower() or omitted):
            total = int(counts[counts.lastindex])
        else:
            if (omitted or EMPTY_RUN.search(line) or line.startswith("--- SKIP:")
                    or re.search(r"\.\.\. (?:skipped|expected ?failure)\b|\bno tests passed\b", line, re.I)):
                empty = True
            continue
        if total > omitted:
            return False
        empty = True
    return empty


def _empty_suite(path, kind):
    if kind not in ("unit", "regression", "mutation"):
        return False
    with path.open(encoding="utf-8", errors="replace") as log:
        next(log, None)  # 参数和环境也可能含有摘要样例，只检查实际输出。
        if kind == "mutation":
            # 只有显式选择的变异全部被测试识别才能放行，空跑、重复摘要均不可采信。
            rows = [line.strip().removeprefix("VOLVRA_MUTATION ") for line in log
                    if re.match(r"^\s*VOLVRA_MUTATION\b", line)]
            try:
                summary = receipt_protocol.parse(rows[0].encode()) if len(rows) == 1 else None
            except (ValueError, RecursionError):
                return True
            return not (isinstance(summary, dict) and set(summary) == {"total", "killed"}
                        and all(type(value) is int for value in summary.values())
                        and summary["total"] == summary["killed"] > 0)
        return no_tests_passed(log)


def validate_commands(commands: dict) -> None:
    if not isinstance(commands, dict) or not set(REQUIRED) <= commands.keys() <= set(REQUIRED + OPTIONAL):
        raise ValueError(f"工程检查须包含 {', '.join(REQUIRED)}，可选 {', '.join(OPTIONAL)}")
    for kind, argv in commands.items():
        if (not isinstance(argv, list) or not argv
                or any(not isinstance(arg, str) or "\0" in arg for arg in argv) or not argv[0].strip()):
            raise ValueError(f"{kind} 需提供非空命令参数数组")


def _plan(state):
    plan = state.get("engineering")
    if not isinstance(plan, dict) or not isinstance(plan.get("runs", {}), dict):
        raise ValueError("缺少工程检查计划或执行索引无效")
    validate_commands(plan.get("commands"))
    checks = plan.get("checks")
    if (not isinstance(checks, list) or len(checks) != len(plan["commands"])
            or not all(isinstance(k, str) for k in checks) or set(checks) != plan["commands"].keys()):
        raise ValueError("工程检查项与命令必须一一对应")
    if any(type(i) is not int or i < 0 for i in (state.get("revision"), plan.get("round"))):
        raise ValueError("工程检查修订号和轮次无效")
    return plan


def _git(cwd, env, *args):
    try:
        result = subprocess.run(["git", *args], cwd=cwd, env=env, stdin=subprocess.DEVNULL,
                                capture_output=True, timeout=TIMEOUT)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise ValueError(f"无法执行 Git 操作 {exc}") from exc
    if result.returncode:
        raise ValueError("Git 操作失败 " + result.stderr.decode(errors="replace").strip())
    return result.stdout.decode().strip()


def _execute(root, req, commit, env, command, log, before_execute=None):
    # 独立对象库和索引，避免检查脚本污染开发目录或共享引用。
    with temporary_directory(fallback=req) as temporary:
        checkout = temporary / "project"
        hooks = f"core.hooksPath={temporary}/disabled-hooks"
        if evidence_files.restricted_windows():
            # 受限 Windows 令牌下本地 clone 可能无法启动 Git 的 sh。用原生 bundle 传输已提交对象。
            # 忽略规则仅写入本次临时目录，检查期间 git status 也不显示临时文件。
            (temporary / ".gitignore").write_text("*\n", encoding="ascii")
            bundle = str(temporary / "head.bundle")
            _git(root, env, "-c", hooks, "bundle", "create", bundle, "HEAD")
            if _git(root, env, "bundle", "list-heads", bundle) != f"{commit} HEAD":
                raise ValueError("创建工程检查副本时提交发生变化")
            _git(root, env, "-c", hooks, "clone", "--no-checkout", "--quiet", "--", bundle, str(checkout))
        else:
            _git(root, env, "-c", hooks, "clone", "--local", "--no-hardlinks", "--no-checkout", "--quiet",
                 "--", str(root.resolve()), str(checkout))
        # 大项目并行写入检出文件。小项目省去派生进程，仍为每项独立复制对象库与索引。
        workers = min(4, os.cpu_count() or 1)
        _git(checkout, env, "-c", hooks, "-c", f"checkout.workers={workers}",
             "-c", "checkout.thresholdForParallelism=1000", "checkout", "--quiet", "--detach", commit)
        if before_execute:
            before_execute()
        # Windows 查找可执行文件时不使用 cwd。项目里的相对路径要指向副本。
        if os.name == "nt" and os.path.dirname(command[0]) and not os.path.isabs(command[0]):
            command = [str(checkout / command[0]), *command[1:]]
        env["PWD"] = str(checkout)
        result = subprocess.run(command, cwd=checkout, env=env, stdin=subprocess.DEVNULL,
                                stdout=log, stderr=subprocess.STDOUT, timeout=TIMEOUT)
        return result.returncode


def _history(req, state, kind):
    """目录和索引共同决定序号。中断时保留现场，目录丢失时也不覆盖原索引。"""
    plan = state["engineering"]
    folder = f"{ROOT}/r{state['revision']}-{plan['round']}/{kind}"
    directory = local(req, folder)
    paths = {}
    for path in plan.get("runs", {}):
        if not isinstance(path, str):
            raise ValueError("工程检查索引含无效路径")
        if path.startswith(folder + "/"):
            number, _, filename = path.removeprefix(folder + "/").partition("/")
            if not number.isdecimal() or number.startswith("0") or filename != "result.json":
                raise ValueError(f"工程检查索引路径无效 {path}")
            paths[int(number)] = path
    latest = max(paths, default=0)
    if directory.is_dir():
        for path in directory.iterdir():
            if path.name.isdecimal():
                latest = max(latest, int(path.name))
    return folder, paths, latest


def reserve(root, req, state, kind, environment, command):
    """只预留与方案相符的命令。独占目录从创建起就阻止门禁沿用旧结果。"""
    plan = _plan(state)
    if kind not in plan["checks"] or command != plan["commands"][kind]:
        raise ValueError("请显式传入与工程检查计划一致的检查项和命令")
    if not isinstance(environment, str) or not environment.strip():
        raise ValueError("请填写工程检查的执行环境")
    # 从 Git 钩子等入口调用时，不能让外部仓库定位变量把操作引回原工作区。
    env = os.environ.copy()
    for key in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_COMMON_DIR",
                "GIT_OBJECT_DIRECTORY", "GIT_ALTERNATE_OBJECT_DIRECTORIES"):
        env.pop(key, None)
    commit = _git(root, env, "rev-parse", "--verify", "HEAD^{commit}")
    if commit != state.get("build_commit"):
        raise ValueError("当前 HEAD 与待检查的提交不一致")

    folder, _, latest = _history(req, state, kind)
    rel = f"{folder}/{latest + 1}"
    local(req, rel).mkdir(parents=True)
    entry = {"kind": kind, "revision": state["revision"], "round": plan["round"], "commit": commit,
             "command": command, "environment": environment, "log": f"{rel}/execution.log",
             "time": datetime.now().astimezone().isoformat(timespec="seconds")}
    return entry, env


def run(root: Path, req: Path, state: dict, kind: str, environment: str, command: list[str]) -> dict:
    with capture_pool.host_worker(capture_pool.capacity()):
        entry, env = reserve(root, req, state, kind, environment, command)
        result, checksum = execute(root, req, entry, env)
        state["engineering"].setdefault("runs", {})[result] = checksum
        return entry


def execute(root, req, entry, env, before_execute=None):
    """只写已预留的原件，调用方在写锁内核对当前轮次后合并索引。"""
    kind = entry["kind"]
    path = local(req, entry["log"])
    with path.open("xb", buffering=0) as log:
        log.write((json.dumps(entry, ensure_ascii=False) + "\n").encode())
        entry.update(exit_code=None, status="failed")
        try:
            entry["exit_code"] = _execute(root, req, entry["commit"], env, entry["command"], log, before_execute)
            if entry["exit_code"] == 0:
                if _empty_suite(path, kind):
                    entry["error"] = ("mutation 需提供一份有效的 VOLVRA_MUTATION 摘要，选中的变异都要被测试识别"
                                      if kind == "mutation" else
                                      f"{kind} 没有实际通过的用例，请核查测试发现、跳过和预期失败记录")
                else:
                    entry["status"] = "passed"
                    if kind in ("unit", "regression"):
                        entry["output_checked"] = True
        except (OSError, ValueError, subprocess.TimeoutExpired) as exc:
            entry["error"] = str(exc)
            log.write(f"\n[volvra] {exc}\n".encode(errors="replace"))
        log.write(f"\n[volvra] 退出码 {entry['exit_code']}\n".encode())
    entry["sha256"] = digest(path)
    result = entry["log"].removesuffix("execution.log") + "result.json"
    with local(req, result).open("x", encoding="utf-8") as out:
        json.dump(entry, out, ensure_ascii=False, indent=2)
    return result, digest(local(req, result))


def _read_entry(req, rel, expected_digest):
    result = local(req, rel)
    if not result.is_file() or digest(result) != expected_digest:
        raise ValueError(f"工程检查记录缺失或已改变 {rel}")
    entry = json.loads(result.read_text(encoding="utf-8"))
    log = rel.removesuffix("result.json") + "execution.log"
    path = local(req, log)
    if (not isinstance(entry, dict) or entry.get("log") != log
            or not path.is_file() or digest(path) != entry.get("sha256")):
        raise ValueError(f"工程检查日志缺失或已改变 {log}")
    return entry


def _latest(req, state, kind):
    """按独占的递增目录取最新结果，不能靠重排索引或遗漏最近一次执行来回退。"""
    _, paths, latest = _history(req, state, kind)
    if not latest:
        raise ValueError(f"缺少当前轮次的 {kind} 工程检查记录")
    if latest not in paths:
        raise ValueError(f"{kind} 工程检查中断或未登记，请核查后重新执行")
    for number, rel in paths.items():
        entry = _read_entry(req, rel, state["engineering"]["runs"][rel])
        if number == latest:
            current = entry
    return current


def validate(req: Path, state: dict, commit: str) -> dict:
    """复核现有证据，不执行项目命令。"""
    plan = _plan(state)
    if not commit or commit != state.get("build_commit"):
        raise ValueError("工程检查与提测提交不一致")
    if state.get("stage") == "release-gate":
        prefix = f"{ROOT}/r{state['revision']}-{plan['round']}/"
        for rel, checksum in plan.get("runs", {}).items():
            if not rel.startswith(prefix):
                _read_entry(req, rel, checksum)
    results = {}
    for kind in plan["checks"]:
        entry = _latest(req, state, kind)
        expected = {"kind": kind, "revision": state["revision"], "round": plan["round"],
                    "commit": commit, "command": plan["commands"][kind]}
        if any(entry.get(key) != value for key, value in expected.items()):
            raise ValueError(f"{kind} 工程检查与本轮提交或计划不一致，请重新执行")
        if entry.get("status") != "passed" or type(entry.get("exit_code")) is not int or entry["exit_code"]:
            raise ValueError(f"{kind} 工程检查未通过，详见 {entry['log']}")
        # 旧归档只核过退出码。新记录的输出和判定已一起校验摘要，无需每次 QA 取证时重新解析。
        if not entry.get("output_checked") and _empty_suite(local(req, entry["log"]), kind):
            raise ValueError(f"{kind} 没有实际通过的用例，详见 {entry['log']}")
        results[kind] = entry
    return results
