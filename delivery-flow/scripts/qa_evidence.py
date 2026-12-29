"""质量取证。流程状态固定用例与各轮结果摘要，清单、查阅页和判定表可随时重建。"""
import argparse
import hashlib
import json
import re
import shutil
import subprocess
import sys
from datetime import datetime
from pathlib import Path
from tempfile import NamedTemporaryFile

from evidence_capture import capture, probe_capture
from evidence_media import check_media
from evidence_report import render
from flow_intake import DEVICE_POLICY
import capture_pool
import flow_policy
import change_scope
import motion_checks
import performance_gate
import quality_gates
import red_lines
import retest_conditions
import slice_plan

PLAN = "quality/test-cases.md"
ROOT = "quality/evidence"
ACCEPTANCE = "quality/acceptance-test.md"
RELEASE = "quality/volvra-release-gate.md"
LABELS = {"passed": "通过", "failed": "未通过", "unverified": "未验证", "unstable": "未通过"}
TAGS = {
    "data": {"readback"}, "api": {"readback"}, "ui": {"screenshot"},
    "device": {"readback", "screenshot"},
    **{k: {"screenshot", "recording"} for k in ("interaction", "motion", "complex", "reproduction")},
}
EXTENSIONS = {"screenshot": {".png", ".jpg", ".jpeg"}, "recording": {".mp4", ".webm"},
              "readback": {".json"}, "log": {".log", ".txt"}}
OUTPUTS = ["manifest.json", "index.html", "results.md"]


def digest(path):
    h = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def _read_run(root, rel, checksum):
    path = local(root, rel)
    try:
        raw = path.read_bytes()
    except FileNotFoundError:
        raise ValueError(f"执行记录缺失或已改变 {rel}") from None
    if hashlib.sha256(raw).hexdigest() != checksum:
        raise ValueError(f"执行记录缺失或已改变 {rel}")
    return json.loads(raw)


def local(root, rel):
    """拒绝目录穿越、符号链接和 Windows 目录联接。"""
    path = root.absolute()
    for part in rel.split("/"):
        if not re.fullmatch(r"[a-zA-Z0-9_.-]+", part) or part in (".", ".."):
            raise ValueError(f"非法证据路径 {rel}")
        path /= part
        if path.is_symlink() or path.resolve() != path:
            raise ValueError(f"证据路径含链接 {rel}")
    return path


def required_files(tags):
    return {"log"}.union(*(TAGS[t] for t in tags))


def read_cases(path, *, strict=False, guarded=False, signatures=None, motion_ids=None, pages=None,
               performance=False, integrations=None):
    """草稿预检与正式规划共用取证标签解析。正式规划另核对 PRD 和界面范围。"""
    text = path.read_text(encoding="utf-8-sig")
    sections = re.split(r"^###\s+(?=TC-)", text, flags=re.M)[1:]
    cases = []
    seen = set()
    for section in sections:
        header, _, body = section.partition("\n")
        match = re.fullmatch(r"(TC-[0-9]+)\s+(.+)", header.strip())
        if not match or match[1] in seen:
            raise ValueError(f"用例编号无效或重复 {header}")
        case = match[1]
        seen.add(case)
        body = re.split(r"^#{1,3}\s", body, maxsplit=1, flags=re.M)[0]
        refs = re.findall(r"^-\s*追溯[：:][ \t]*(.+)$", body, re.M)
        methods = re.findall(r"^-\s*取证[：:][ \t]*(.+)$", body, re.M)
        if len(refs) != 1 or len(methods) != 1:
            raise ValueError(f"{case} 应各有一行「- 追溯」和「- 取证」")
        ids = sorted(set(quality_gates.CLAUSE_PATTERN.findall(refs[0])))
        tags = set(re.split(r"[,，、\s]+", methods[0].strip()))
        if not ids:
            raise ValueError(f"{case} 追溯须引用 PRD 第 9 节的有效条款")
        if not tags or tags - TAGS.keys():
            raise ValueError(f"{case} 取证类型应选用 {', '.join(TAGS)}")
        files = required_files(tags)
        extra = {}
        if strict:
            priority = quality_gates.check_case(case, body)
            if signatures is not None:
                # 标题、优先级和空白变化不能消除原来的用例歧义。
                values = quality_gates.fields(body, quality_gates.CASE_FIELDS[1:], case)
                text = "\n".join(" ".join(value.split()) for value in values.values())
                signatures[case] = hashlib.sha256(text.encode("utf-8")).hexdigest()
            if guarded:
                extra = red_lines.case_fields(case, body, tags, priority)
        if performance and (spec := performance_gate.criterion(case, body, files)):
            extra["performance"] = spec
        if integrations is not None:
            links = re.findall(r"^-[ \t]*联测[：:][ \t]*(.*)$", body, re.M)
            if links:
                key = links[0].strip()
                if len(links) != 1 or key not in integrations:
                    raise ValueError(f"{case} 联测须单列一行且只引用当前计划的一项联测编号")
                if missing := integrations[key] - set(ids):
                    raise ValueError(f"{case} 联测 {key} 缺少同一条用例中的追溯条款 {sorted(missing)}")
                extra["integration"] = key
        if motion_ids is not None:
            keys = motion_checks.case_ids(case, body, tags, has_design=bool(motion_ids))
            if keys:
                extra["motion_ids"] = keys
        if pages:
            refs = re.findall(r"^-[ \t]*页面[：:][ \t]*(.*)$", body, re.M)
            if refs:
                key = refs[0].strip()
                if len(refs) != 1 or key not in pages or pages[key] not in ids or "ui" not in tags:
                    raise ValueError(f"{case} 须绑定单个页面、对应 PRD 条款和 ui 取证")
                extra["page_id"] = key
        cases.append({"id": case, "title": match[2], "clauses": ids, "tags": sorted(tags),
                      "requires": sorted(files), **extra})
    if not cases:
        raise ValueError("测试用例未覆盖验收条款，请按 ### TC-编号 标记用例")
    if motion_ids is not None:
        covered = {key for case in cases for key in case.get("motion_ids", [])}
        motion_checks.coverage(motion_ids, covered, "测试用例")
    if pages and (missing := pages.keys() - {c.get("page_id") for c in cases}):
        raise ValueError(f"缺少实际入口的页面用例 {sorted(missing)}")
    if integrations and (missing := integrations.keys() - {c.get("integration") for c in cases}):
        raise ValueError(f"缺少跨片联测用例 {sorted(missing)}")
    return cases


def parse_cases(path, clauses, ui, *, strict=False, guarded=False, signatures=None, motion_ids=None, pages=None,
                performance=False, integrations=None):
    cases = read_cases(path, strict=strict, guarded=guarded, signatures=signatures, motion_ids=motion_ids,
                       pages=pages, performance=performance, integrations=integrations)
    valid = set(clauses)
    for case in cases:
        if set(case["clauses"]) - valid:
            raise ValueError(f"{case['id']} 追溯须引用 PRD 第 9 节的有效条款")
    missing = valid - {ref for case in cases for ref in case["clauses"]}
    if missing:
        raise ValueError(f"测试用例未覆盖验收条款 {', '.join(sorted(missing))}")
    if ui and not any("screenshot" in c["requires"] for c in cases):
        raise ValueError("有界面需求须登记至少一条界面取证用例")
    return cases


def _api_changed(state):
    return "api" in state.get("routing", {}).get("facts", {}).get("changes", [])


def check_api_cases(state, cases):
    if _api_changed(state) and not any("api" in c["tags"] for c in cases):
        raise ValueError("入口含 api 改动，须补充标注 api 的可执行接口用例，重新规划并独立评审")


def feasibility(state):
    """只读预检。授权摘要只用于定位核对项，不能代替当次授权或试采。"""
    cases = state.get("evidence", {}).get("plan", {}).get("cases", [])
    by_tag = {tag: 0 for tag in TAGS}
    requires = {kind: 0 for kind in EXTENSIONS}
    mixed = []
    for case in cases:
        tags = set(case["tags"])
        files = case.get("requires") or required_files(tags)
        for tag in tags:
            by_tag[tag] += 1
        for kind in files:
            requires[kind] += 1
        # device 单独就要求回读和截图，不能把这种必需组合误报为可拆分的断言。
        if tags & {"data", "api"} and "screenshot" in files:
            mixed.append(case["id"])
    scopes = sorted({entry["key"] for entry in state.get("intake", [])
                     if entry.get("key") in ("emulator", "performance-device", "tools")})
    checks = dict.fromkeys(("device", "screenshot", "recording", "readback"),
                           "not-required" if cases else "pending-plan")
    actions = []
    if not cases:
        actions.append("起草后运行 qa_evidence.py --plan <用例文件>，按断言核对取证标签。")
    if _api_changed(state):
        actions.append("入口含 api 改动，须针对接口契约和异常路径设计 api 用例，核对独立回读与接口专项范围。")
    if "performance" in state.get("routing", {}):
        actions.append("按 docs/design/routing-facts.md 在性能用例标注目标和测量条件。功能包不代表性能通过。")
        metrics = [c["id"] for c in cases if "performance" in c]
        if cases and not metrics:
            actions.append("计划尚未绑定性能指标，只能验证功能。建议放行前须补齐计划并实测。")
        missing = [k for k in metrics if not state.get("case_assets", {}).get(k, {}).get("scripts")]
        if missing:
            actions.append(f"性能用例 {'、'.join(missing)} 缺少测量脚本。请在规划回执 case_assets 中登记，无法测量时保留缺口。")
    if requires["readback"]:
        checks["readback"] = "verify-source"
        actions.append("核对隔离样本和独立回读来源，先跑不依赖画面的用例。")
    if requires["screenshot"] or (not cases and state.get("flags", {}).get("has_ui")):
        checks["device"] = "review-scope" if set(scopes) & {"emulator", "performance-device"} else "physical-first"
        checks["screenshot"] = "probe"
        if requires["recording"]:
            checks["recording"] = "probe"
        actions.append(DEVICE_POLICY)
        actions.append("按用例要求先试采测试应用画面，再批量执行。模拟器证据须标明，真机专属结论留待补测。")
        actions.append("缺少条件时列明受影响编号、原因和补测办法，验证阶段逐条登记 unverified。")
    if mixed:
        actions.append("复核混合用例。独立业务断言与画面断言分开编号，同一操作的必要回读和画面须一并保留。")
    if cases and requires["recording"] == len(cases):
        actions.append("全部用例要求录屏，请逐项检查是否把静态界面或纯数据断言也标成了关键交互。")
    if state.get("delivery_version") == 6:
        actions.append("复用已有设备限制，按 docs/design/test-evidence.md 准备 flow/capture.json，"
                       "用 qa_evidence.py --plan <用例> --resources <配置> 检查脚本、样本和并发预算。")
    return {"planned": bool(cases), "cases": len(cases), "by_tag": by_tag, "requires": requires,
            "mixed_cases": mixed, "scope_keys": scopes, "checks": checks, "actions": actions}


def plan(req, state, clauses):
    path = local(req, PLAN)
    strict = "quality" in state
    guarded = red_lines.active(state)
    signatures = {}
    motion_ids = state["flags"].get("motion_ids", []) if "motion_version" in state else None
    integrations = None
    if slice_plan.enabled(state):
        design = state["engineering"].get("slice_plan")
        if not design or design["revision"] != state["revision"]:
            raise ValueError("请先核对当前修订的切片计划再设计联测用例")
        integrations = {item["id"]: set(item["clauses"]) for item in design["integrations"]}
    cases = parse_cases(path, clauses, state["flags"]["has_ui"], strict=strict, guarded=guarded,
                        signatures=signatures, motion_ids=motion_ids, pages=state["flags"].get("page_ids"),
                        performance="performance" in state.get("routing", {}), integrations=integrations)
    check_api_cases(state, cases)
    for ref, rule in state.get("entry_criteria", {}).items():
        if "performance" in rule and not any(
                ref in case["clauses"] and case.get("performance") == rule["performance"] for case in cases):
            raise ValueError(f"条款 {ref} 至少需要一条追溯该条款且性能条件与 requirement-coverage.json 一致的用例")
    if guarded:
        red_lines.check_plan(state, cases)
    result = {"sha256": digest(path), "cases": cases}
    if strict:
        result["signatures"] = signatures
        counts = quality_gates.check_matrix(path.read_text(encoding="utf-8-sig"), {c["id"] for c in cases})
        result["coverage"] = {"cases": len(cases), "clauses": len(set(clauses)), **counts}
    return result


def check_plan(req, state):
    plan_data = state["evidence"].get("plan")
    if not plan_data or digest(local(req, PLAN)) != plan_data["sha256"]:
        raise ValueError("测试用例与规划阶段不一致，请恢复原文件或修订后重新规划")
    return plan_data["cases"]


def check_file(path, kind):
    size = path.stat().st_size
    suffix = path.suffix.lower()
    if not size or suffix not in EXTENSIONS[kind]:
        raise ValueError(f"{path.name} 为空或扩展名不符")
    if kind == "readback":
        data = json.loads(path.read_text(encoding="utf-8-sig"))
        if (not isinstance(data, dict) or not {"expected", "actual"} <= data.keys()
                or data["expected"] is None and data["actual"] is None):
            raise ValueError(f"{path.name} 回读需要 expected 和 actual")
        # 不让 false 和 0 在比较中相等。
        return (json.dumps(data["expected"], sort_keys=True, allow_nan=False)
                == json.dumps(data["actual"], sort_keys=True, allow_nan=False))
    if kind == "log":
        with path.open("rb") as log:
            if not any(block.strip() for block in iter(lambda: log.read(65536), b"")):
                raise ValueError(f"{path.name} 没有执行记录")
    else:
        check_media(path)
    return True


def run_path(revision, build, case, run):
    return f"r{revision}/build-{build}/{case}/run-{run:03d}"


def next_number(index, revision, build, case):
    number = 1
    while True:
        rel = run_path(revision, build, case, number)
        if not any(f"{rel}/{name}" in index for name in ("result.json", "interrupted.json")):
            return number
        number += 1


def interrupted(root, index):
    folders = {name.rsplit("/", 1)[0] for name in index}
    return sorted(p.relative_to(root).as_posix() for p in root.glob("r*/build-*/TC-*/run-*")
                  if p.relative_to(root).as_posix() not in folders)


def recover(req, state):
    """原件保留在原目录，另记中断。同一构建上已知的失败不能因恢复而消失。"""
    if state["stage"] != "verification" or state["status"] != "running":
        raise ValueError("只能在验证阶段恢复中断的执行")
    root = local(req, ROOT)
    index = state["evidence"]["runs"]
    cases = {c["id"]: c for c in check_plan(req, state)}
    build, revision = state["build_commit"], state["revision"]
    for rel in interrupted(root, index):
        case = rel.split("/")[2]
        if state.get("delivery_version") == 6:
            # 调用方持有写锁。检查仍在采集的用例，不能把别人的进行中任务收为中断。
            with capture_pool.case_lock(req, case):
                pass
        number = next_number(index, revision, build, case)
        if case not in cases or rel != run_path(revision, build, case, number):
            raise ValueError(f"{rel} 与当前用例或执行顺序不符，不能自动恢复")
        folder = local(root, rel)
        files = []
        failed = False
        for path in sorted(folder.iterdir()):
            if path.name == "interrupted.json":
                continue
            path = local(folder, path.name)
            if not path.is_file():
                raise ValueError(f"中断目录含意外文件夹 {path.name}")
            if path.name == "result.json":
                try:
                    original = json.loads(path.read_text(encoding="utf-8"))
                    failed |= isinstance(original, dict) and original.get("status") == "failed"
                except ValueError:
                    pass  # 文件可能只写了一部分，仍保留原件。
            if path.name == "execution.log":
                with path.open("rb") as log:
                    failed |= any(re.search(rb"\[volvra [^\]]+\] " + "退出码 ".encode() + rb"-?[1-9]", line)
                                  for line in log)
            if re.fullmatch(r"readback(?:-\d+)?\.json", path.name):
                try:
                    failed |= not check_file(path, "readback")
                    if spec := cases[case].get("performance"):
                        failed |= not performance_gate.compare(state, spec, path)
                except ValueError:
                    pass  # 中断可能只留下半份 JSON，保留原件，不推断通过。
            kind = next((k for k, ext in EXTENSIONS.items() if path.suffix.lower() in ext), "result")
            files.append({"kind": kind, "path": f"{rel}/{path.name}", "sha256": digest(path)})
        note = local(folder, "interrupted.json")
        previous = json.loads(note.read_text(encoding="utf-8")) if note.exists() else {}
        if not isinstance(previous, dict) or not isinstance(previous.get("time", ""), str):
            raise ValueError(f"{rel} 恢复记录异常，请核对原件")
        entry = {"case": case, "definition": cases[case], "revision": revision, "build": build, "run": number,
                 "time": previous.get("time") or datetime.now().astimezone().isoformat(timespec="seconds"),
                 "environment": "执行中断，环境见原始记录", "summary": "归档中断，按残留原件恢复，请核查",
                 "source": "interrupted", "files": files, "status": "failed" if failed else "unverified"}
        if not note.exists():
            with note.open("x", encoding="utf-8") as stream:
                json.dump(entry, stream, ensure_ascii=False, indent=2)
        elif previous != entry:
            raise ValueError(f"{rel} 恢复记录不一致，请核对原件")
        index[f"{rel}/interrupted.json"] = digest(note)


def collect(req, state, case, *, build, environment, summary, status=None, command=None, android=None,
            record=False, timeout=300, log=None, readback=None, screenshot=(), recording=(), ui=None, device=None,
            allocate=None, resources=None, before_execute=None, wait_for=None, required_device=None):
    """先分配独占目录。采集故障和失败一并入账，避免重跑抹掉失败。"""
    if state["stage"] != "verification" or state["status"] != "running":
        raise ValueError("只能在验证阶段采集证据")
    if build != state["build_commit"]:
        raise ValueError("证据构建必须与当前提测提交完全一致")
    cases = {item["id"]: item for item in check_plan(req, state)}
    if case not in cases or not environment.strip() or not summary.strip():
        raise ValueError("请指定已规划的用例、执行环境和判定说明")
    unstarted = status == "unverified" and not (
        command or ui or android or device or record or log or readback or screenshot or recording)
    if wait_for is not None and not unstarted:
        raise ValueError("--wait-for 仅适用于没有附件且尚未执行的 --status unverified")
    if wait_for in ("physical", "emulator"):
        if required_device and wait_for != required_device:
            raise ValueError("不能改变已登记的补测设备类型")
        required_device = wait_for
    if required_device and unstarted and wait_for != "manual":
        wait_for = required_device
    pending = (retest_conditions.registration(req, state, cases[case], resources or {}, wait_for)
               if unstarted else "manual")
    if command or ui:
        if command is not None and (not command or not command[0]):
            raise ValueError("--exec 后需提供测试或回读命令")
        if status or log or readback or screenshot or recording:
            raise ValueError("命令模式从 VOLVRA_EVIDENCE_DIR 采集本次输出，已有附件请改用 --status 导入")
        if timeout <= 0 or (record and not android):
            raise ValueError("超时需为正数，录屏需指定 Android 设备")
        device = ui.device if ui else device
        if device and (not android or android != device.serial):
            raise ValueError("操作与取证必须使用同一台 Android 设备")
        if ui and "readback" in cases[case]["requires"] and not command:
            raise ValueError("此用例必须提供独立的 --exec 回读命令，界面断言不能代替事实来源")
        if ui and "recording" in cases[case]["requires"] and not record:
            raise ValueError("此用例要求录屏，请在 --exec 前提供 --record")
    elif status not in ("passed", "failed", "unverified") or android or record:
        raise ValueError("导入记录须指定 --status，执行用例须指定 --exec 或 Android 的 --ui-plan")
    flow_policy.check_capture(state, case, status, device)
    spec = cases[case].get("performance")
    if spec and status == "passed":
        raise ValueError(f"{case} 性能达标须用 --exec 实测，不能手工导入通过")
    script = None
    worker_config = resources or {}
    if required_device and (command or ui or status == "passed"):
        if not device or worker_config.get("devices", "auto") not in ("auto", required_device):
            raise ValueError("请按已登记的补测设备类型绑定测试应用和设备")
        if device.physical_only and required_device != "physical":
            raise ValueError("补测设备与限真机要求冲突")
        worker_config = {**worker_config, "devices": required_device}
    if command or ui:
        import case_resources
        scripts = state.get("case_assets", {}).get(case, {}).get("scripts", [])
        script = case_resources.script_entry(req.parents[1], scripts, command) if scripts else None
        if spec:
            if not script:
                raise ValueError(f"{case} 请用 --exec 直接执行 case_assets 中登记的性能测量脚本")
            worker_config = performance_gate.resources_for(spec, device, worker_config)
    root = local(req, ROOT)
    revision = state["revision"]
    index = state["evidence"]["runs"]
    number = next_number(index, revision, build, case)
    rel = run_path(revision, build, case, number)
    directory = local(root, rel)
    if directory.exists():
        raise ValueError(f"{rel} 已存在，请先核实并用 evidence-report --recover 恢复")
    if allocate:
        allocate(directory)
    else:
        directory.mkdir(parents=True, exist_ok=False)
    result = {"case": case, "definition": cases[case], "revision": revision, "build": build, "run": number,
              "time": datetime.now().astimezone().isoformat(timespec="seconds"),
              "environment": environment, "summary": summary, "exit_code": None, "files": [],
              "source": "command" if command or ui else "import", "device": android}
    errors = []
    files = {}
    legacy_device = not allocate and android and resources is not None
    resources = resources or {}
    config = resources.get("cases", {}).get(case, {})
    if command or ui:
        timed_out = False
        try:
            options = dict(android=android, record=record, timeout=timeout, ui=ui, device=device)
            if legacy_device and not device:
                with capture_pool.host_worker(capture_pool.capacity()), \
                        capture_pool.select(req.parents[1], req, resources, serial=android, touch=True):
                    code = capture(directory, command, **options)
            elif allocate or legacy_device:
                project = req.parents[1]
                try:
                    capture_pool.preflight(project, config, command)
                except (OSError, ValueError):
                    # 仅当已登记的资源本身也未通过检查时，才可在恢复后重排。
                    if not android or android == "auto":
                        pending = retest_conditions.preflight_failure(req, state, cases[case], config, device)
                    raise
                if device and android == "auto":
                    pending = retest_conditions.registration(req, state, cases[case], resources, required_device or "device")
                with capture_pool.workers(project, req, worker_config, case, options):
                    pending = "manual"  # 设备分配后可能已发出操作；不可按异常文字推断可重放。
                    if before_execute:
                        before_execute()
                    code = capture(directory, command, **options)
            else:
                with capture_pool.host_worker(capture_pool.capacity()):
                    code = capture(directory, command, **options)
            result["exit_code"] = code
            status = "passed" if code == 0 else "failed"
        except capture_pool.Busy:
            # 尚未开始操作，仅撤回本次独占创建的空目录，不占用正式执行次数。
            directory.rmdir()
            raise
        except (ValueError, OSError) as exc:
            errors.append(str(exc))
            result["exit_code"] = getattr(exc, "exit_code", None)
            timed_out = isinstance(exc.__cause__, subprocess.TimeoutExpired) and exc.__cause__.cmd == command
            status = "failed" if result["exit_code"] else "unverified"
        if script and case_resources.confirmed(req.parents[1], script, directory, result["exit_code"], timed_out):
            result["script_run"] = script
        if device:
            result["device"] = None if device.serial == "auto" else device.serial
            if device.kind:
                result["device_kind"] = device.kind
                label = "模拟器，降级证据" if device.kind == "emulator" else "真机"
                result["environment"] += f"（{label}）"
        if ui:
            result["android_ui"] = ui.report
            result["summary"] += f"（Android UI，{ui.summary()}）"
        for path in sorted(directory.iterdir()):
            if path.name == "execution.log":
                files[path.name] = "log"
            elif path.name == "readback.json":
                files[path.name] = "readback"
            elif path.suffix.lower() in EXTENSIONS["screenshot"]:
                files[path.name] = "screenshot"
            elif path.suffix.lower() in EXTENSIONS["recording"]:
                files[path.name] = "recording"
    for kind, sources in (("log", [log]), ("readback", [readback]),
                          ("screenshot", screenshot), ("recording", recording)):
        for i, source in enumerate(sources or [], 1):
            if source is None:
                continue
            source = Path(source)
            try:
                if not source.is_file() or source.suffix.lower() not in EXTENSIONS[kind]:
                    raise ValueError(f"{source.name} 缺失或格式不支持")
                name = f"{kind}-{i}{source.suffix.lower()}"
                shutil.copyfile(source, local(directory, name))
                files[name] = kind
            except (ValueError, OSError) as exc:
                errors.append(str(exc))
    valid_recording = False
    short_clips = []
    for name, kind in files.items():
        try:
            path = local(directory, name)
            if not path.is_file():
                raise ValueError(f"{name} 必须是普通文件")
            if not check_file(path, kind):
                status = "failed"
            result["files"].append({"kind": kind, "path": f"{rel}/{name}", "sha256": digest(path)})
            if kind == "readback" and spec and status == "passed":
                if not performance_gate.measured(state, spec, result, path):
                    status = "failed"
                    result["summary"] += "（性能实测未达标）"
            if kind == "recording" and state.get("delivery_version") == 6:
                try:
                    check_media(path, min_frames=2, min_ms=config.get("recording_ms", 0))
                    valid_recording = True
                except ValueError as exc:
                    short_clips.append(str(exc))
        except (ValueError, OSError) as exc:
            errors.append(str(exc))
    missing = set(cases[case]["requires"]) - {f["kind"] for f in result["files"]}
    if short_clips:
        result["short_clips"] = short_clips
        if not valid_recording and "recording" in cases[case]["requires"]:
            errors.extend(short_clips)
    if ui and command and not any(f["kind"] == "readback" for f in result["files"]):
        missing.add("readback")
    if missing and status != "unverified":
        errors.append(f"{case} 缺少 {', '.join(sorted(missing))}")
    if errors:
        result["summary"] += "（取证异常，" + "，".join(errors) + "）"
        if status != "failed":
            status = "unverified"
    if change_scope.enabled(state) and status == "passed":
        try:
            if result["source"] == "import":
                capture_pool.preflight(req.parents[1], config)
            result["capture_signature"] = capture_pool.signature(req.parents[1], resources, case)
        except (OSError, ValueError) as exc:
            status = "unverified"
            errors.append(str(exc))
            result["summary"] += f"（取证依赖不完整，{exc}）"
    result["status"] = status
    if required_device and status == "passed" and result.get("device_kind") != required_device:
        result["summary"] += "（实际设备与补测要求不符）"
        result["status"] = status = "unverified"
    if status == "unverified":
        if required_device:
            result["required_device"] = required_device
            if pending != "manual":
                pending = required_device
        result["wait_for"] = pending
        if device and pending in retest_conditions.DEVICES:
            result["wait_package"] = device.package
    if state.get("delivery_version") == 6 and status != "passed":
        result["recovery"] = capture_pool.classify(
            errors, status, result["exit_code"], flow_policy.restriction(state, case))
    result_path = local(directory, "result.json")
    with result_path.open("x", encoding="utf-8") as out:
        json.dump(result, out, ensure_ascii=False, indent=2)
    index[f"{rel}/result.json"] = digest(result_path)
    return result


def verdict(statuses):
    latest = statuses[-1] if statuses else "unverified"
    if "failed" in statuses:
        return "unstable" if latest == "passed" else "failed"
    return latest


def preview(req, state, result):
    """大计划在收齐记录时汇总。中间只复核同一用例本轮的结果，不用预览代替验收。"""
    evidence = state["evidence"]
    case = result["case"]
    cases = evidence["plan"]["cases"]
    if len(cases) >= 16:
        accounted = change_scope.recorded_cases(state).keys() | change_scope.inherited(state, verify=False).keys()
        if any(c["id"] not in accounted for c in cases):
            statuses = []
            for key, rel, checksum in change_scope.current_runs(state):
                if case == key:
                    statuses.append(_read_run(req / ROOT, rel, checksum)["status"])
            if not evidence.get("report_pending"):
                note = "本批证据待汇总。运行 flow.py evidence-report 核对全部原件并刷新报告。"
                _publish(req, (json.dumps({"report_pending": True}), '<meta charset="utf-8">' + note, note))
            evidence["report_pending"] = True
            return verdict(statuses), None
    data = manifest(req, state, verify=False, check_inputs=True)
    evidence.pop("report_pending", None)
    return next(c["status"] for c in data["cases"] if c["id"] == case), data


def _archivable(item):
    return item["kind"] in EXTENSIONS and item["path"].rpartition("/")[2] not in ("result.json", "interrupted.json")


def archive_loss(req, state, review, now):
    """只登记已作废轮次确实丢失的附件。调用者须在完整核验通过后才保存状态。"""
    if state["stage"] != "verification" or state["status"] != "running":
        raise ValueError("只能在验证阶段独立复核旧计划附件缺失")
    eng = state.get("engineering", {})
    plan = state["evidence"].get("plan", {})
    authors = set(eng.get("authors", [])) | set(eng.get("designers", [])) | set(eng.get("candidate_reviewers", []))
    authors.update(("无", plan.get("planner"), plan.get("scope_reviewer")))
    authors.update(r.get("executor") for r in eng.get("reviews", []) + state.get("module_checks", []))
    authors.update(state.get("design_guards", {}).get("executors", {}).values())
    quality = state.get("quality", {})
    delivery = quality.get("delivery", {})
    authors.add(delivery.get("verification_executor"))
    authors.update(r.get("executor") for r in delivery.get("tasks", {}).values())
    if state["flags"].get("quality_review"):
        import quality_tasks
        authors.update(r.get("executor") for r in quality_tasks.board(req, state)["tasks"].values())
    for tasks in quality.get("live", {}).get("activity", {}).values():
        authors.update(event["executor"] for steps in tasks.values() for event in steps)
    if (not isinstance(review, dict) or review.get("isolation") != "isolated"
            or not quality_gates.meaningful(review.get("executor")) or review["executor"].strip() in authors
            or not quality_gates.meaningful(review.get("reason")) or review["reason"].strip() == "无"
            or type(review.get("revision")) is not int
            or (review.get("revision"), review.get("build")) != (state["revision"], state["build_commit"])):
        raise ValueError("须由独立会话复核当前构建并填写 revision、build、isolation、executor 和无法恢复的 reason")
    files = review.get("files")
    if not isinstance(files, list) or not files or not all(isinstance(f, str) for f in files):
        raise ValueError("files 须逐项列出旧计划缺失的附件路径")
    data = manifest(req, state, verify=False, check_inputs=True)
    fresh = {c["id"]: c["latest"] for c in data["cases"] if c["status"] == "passed" and c["attempts"]}
    root = local(req, ROOT)
    index = state["evidence"]["runs"]
    approved = {}
    for run in data["runs"]:
        key = run["case"]
        if not run.get("superseded") or key not in fresh or run.get("retained"):
            continue
        result = run["files"][-1]
        folder = run_path(run["revision"], run["build"], key, run["run"])
        for item in run["files"][:-1]:
            name = item["path"]
            if (name not in files or not _archivable(item)
                    or name.rpartition("/")[0] != folder or result["path"].rpartition("/")[0] != folder):
                continue
            try:
                local(root, name).stat()
            except FileNotFoundError:
                approved[name] = {"sha256": item["sha256"], "run": result["path"], "case": key,
                                  "run_sha256": result["sha256"], "replacement": fresh[key],
                                  "replacement_sha256": index[fresh[key]]}
    if set(approved) != set(files):
        raise ValueError("仅限已作废的旧计划附件，须确实缺失且同一用例已在当前计划重新实测通过")
    state["evidence"].setdefault("archive_losses", []).append({
        "revision": state["revision"], "build": state["build_commit"], "at": now,
        "executor": review["executor"].strip(), "reason": review["reason"], "files": approved})


def manifest(req, state, *, verify=True, check_inputs=False):
    root = local(req, ROOT)
    cases = check_plan(req, state)
    build, revision = state["build_commit"], state["revision"]
    audit = state.get("quality", {}).get("reconciliation", {})
    gaps = {}
    if (audit.get("result") == "unrecoverable" and audit.get("issues") and "required_cases" in audit
            and revision > audit["revision"] and build and build != audit["build"]):
        gaps = audit.get("missing_files", {})
    runs = []
    archive = {name: gap for review in state["evidence"].get("archive_losses", [])
               for name, gap in review["files"].items()}
    current = {c["id"]: [] for c in cases}
    if verify and (pending := interrupted(root, state["evidence"]["runs"])):
        raise ValueError(f"发现未登记或中断的执行记录 {pending[0]}，请核实并用 evidence-report --recover 恢复")
    for position, (rel, checksum) in enumerate(state["evidence"]["runs"].items()):
        run = _read_run(root, rel, checksum)
        obsolete = change_scope.superseded(state["evidence"], position)
        # 旧版核对只可解释当时缺失的附件，不能豁免执行摘要、已找回的原件或新缺口。
        historical = gaps and (run["revision"], run["build"]) == (audit["revision"], audit["build"])
        if verify or historical or (obsolete and archive):
            missing = []
            for item in run["files"]:
                gap = gaps.get(item["path"]) if historical else None
                loss = archive.get(item["path"]) if obsolete and _archivable(item) else None
                if loss and state["evidence"]["runs"].get(loss["replacement"]) == loss["replacement_sha256"]:
                    gap = {k: loss[k] for k in ("sha256", "run", "run_sha256", "case")}
                if not verify and not gap:
                    continue
                file = local(root, item["path"])
                if gap and gap == {"sha256": item["sha256"], "run": rel,
                                   "run_sha256": checksum, "case": run["case"]}:
                    try:
                        file.stat()
                    except FileNotFoundError:
                        missing.append(item)
                        continue
                if not file.is_file() or digest(file) != item["sha256"]:
                    raise ValueError(f"原始证据缺失或已改变 {item['path']}")
            if missing:
                run["missing_files"] = missing
                run["files"] = [item for item in run["files"] if item not in missing]
                run["summary"] += "（历史附件缺失，已登记：" + "、".join(f["path"] for f in missing) + "）"
        run["files"].append({"kind": "result", "path": rel, "sha256": checksum})
        runs.append(run)
        if obsolete:
            run["superseded"] = True
        elif (run["revision"], run["build"]) == (revision, build):
            current[run["case"]].append(run)
    rows = []
    inherit = change_scope.inherited(state, req, verify=verify or check_inputs)
    sources, failed = {}, set()
    for run in runs:
        key = run["case"]
        rel = run["files"][-1]["path"]
        retained = state["evidence"].get("retained_runs", {}).get(rel) == key and inherit.get(key) == rel
        if (key in inherit and (not run.get("superseded") or retained) and run["revision"] == revision
                and run["build"] == change_scope.source_build(state, key)):
            sources[key] = run
            if run["status"] == "failed":
                failed.add(key)
    for case in cases:
        attempts = current[case["id"]]
        status = verdict([run["status"] for run in attempts])
        link = attempts[-1]["files"][-1]["path"] if attempts else None
        row = {**case, "status": status, "attempts": len(attempts), "latest": link}
        if not attempts and case["id"] in inherit:
            path = inherit[case["id"]]
            prior = sources.get(case["id"])
            if (not prior or case["id"] in failed or prior["files"][-1]["path"] != path
                    or prior.get("capture_signature") != state["reuse"]["signatures"].get(case["id"])
                    or prior["definition"] != case or prior["status"] != "passed" or prior.get("missing_files")):
                raise ValueError(f"{case['id']} 继承证据与原构建不符")
            row.update(status="passed", latest=path, inherited_from=prior["build"])
            if prior.get("superseded"):
                prior["retained"] = True
        if attempts and attempts[-1]["run"] != len(attempts):
            row["latest_run"] = attempts[-1]["run"]
        rows.append(row)
    data = {"requirement_id": state["requirement_id"], "revision": revision,
            "build": build, "cases": rows, "runs": runs}
    lost = sorted({run["case"] for run in runs for item in run.get("missing_files", [])
                   if item["path"] in archive})
    if lost:
        data["archive_gaps"] = lost
    return data


def table(data):
    """验收和准出共用逐条判定表，避免复制几份互相矛盾的结果。"""
    lines = ["| 条款 | 用例 | 判定 | 执行记录 |", "| --- | --- | --- | --- |"]
    motion = any(case.get("motion_ids") for case in data["cases"])
    if motion:
        lines = ["| 条款 | 用例 | 动效 | 判定 | 执行记录 |", "| --- | --- | --- | --- | --- |"]
    pages = any(case.get("page_id") for case in data["cases"])
    if pages:
        lines[0] = lines[0].replace(" 判定 |", " 页面 | 判定 |")
        lines[1] += " --- |"
    integrations = any(case.get("integration") for case in data["cases"])
    if integrations:
        lines[0] = lines[0].replace(" 判定 |", " 联测 | 判定 |")
        lines[1] += " --- |"
    for case in data["cases"]:
        count = case.get("latest_run", case["attempts"])
        if not count and not case.get("inherited_from"):
            continue
        source = f"继承 {case['inherited_from'][:12]}" if case.get("inherited_from") else f"第 {count} 次"
        status = LABELS[case["status"]]
        if case["status"] == "unstable":
            status += "（不稳定）"
        ids = "、".join(case.get("motion_ids", [])) or "—"
        column = f" {ids} |" if motion else ""
        if pages:
            column += f" {case.get('page_id', '—')} |"
        if integrations:
            column += f" {case.get('integration', '—')} |"
        for ref in case["clauses"]:
            lines.append(f"| {ref} | {case['id']} |{column} {status} | [{source}](evidence/{case['latest']}) |")
    if data.get("archive_gaps"):
        lines.extend(["", "旧计划附件缺失，已独立核对重测记录，涉及 " + "、".join(data["archive_gaps"])])
    return "\n".join(lines) + "\n"


def export(req, data):
    _publish(req, (json.dumps(data, ensure_ascii=False, indent=2) + "\n", render(data), table(data)))


def _publish(req, outputs):
    root = local(req, ROOT)
    root.mkdir(parents=True, exist_ok=True)
    for name, content in zip(OUTPUTS, outputs):
        dest = local(root, name)
        with NamedTemporaryFile("w", encoding="utf-8", dir=root, delete=False) as temp:
            temp.write(content)
        Path(temp.name).replace(dest)


def reports(state):
    tags = {t for case in state["evidence"]["plan"]["cases"] for t in case["tags"]}
    paths = []
    if state["flags"]["has_ui"]:
        paths.append("quality/ui-fidelity-test.md")
    if "device" in tags:
        paths.append("quality/device-test.md")
    if "api" in tags or _api_changed(state):
        paths.append("quality/integration-test.md")
    return paths


_REF = rf"(?:TC-\d+(?!\d)|{quality_gates.CLAUSE_PATTERN.pattern})"
_JOIN = r"\s*[、,，/和与及]\s*"
_VERDICT = r"(?:未通过|不通过|已通过|通过|未验证|已验证|不稳定|失败)"
_PREDICATE = (r"\s*[：:|]?\s*的?(?:用例)?(?:本轮|当前|最终)?(?:测试|执行|验证)?(?:判定|结果|结论)?"
              r"\s*(?:为|是|保留|均|均为|全部|已经|已|仍|仍为)?\s*[：:|=（(]?\s*")
_END = rf"了?(?:测试|验证|验收)?(?=\s*(?:$|[，。、；：,;:|（）()！？!?.]|{_REF}))"
_CLAIM = re.compile(
    rf"(?P<refs>{_REF}(?:{_JOIN}{_REF})*){_PREDICATE}(?P<word>{_VERDICT}){_END}"
    rf"|(?P<label>{_VERDICT})\s*(?:用例|条款)?\s*[：:（(]\s*"
    # “失败：TC-01，TC-02 通过”中的第二个编号有自己的判定，不归入前面的清单。
    rf"(?P<list>{_REF}(?:{_JOIN}{_REF}(?!{_PREDICATE}{_VERDICT}{_END}))*)"
)


def report_claims(line, verdicts):
    """只核对直接相连的编号与判定。统计数字、重试经过和其他用例不参与配对。"""
    line = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", line.replace("**", "").replace("`", ""))
    line = " ".join(line.split())
    for match in _CLAIM.finditer(line):
        prefix = line[:match.start()].strip(" \t|>*-")
        for ref in re.findall(_REF, match["refs"] or match["list"]):
            # 版本号也有三段数字。只查已登记条款及明确的条款引用。
            if (ref.startswith("TC-") or ref in verdicts or not prefix or match["list"]
                    or prefix.endswith(("条款", "条款号", "规格", "§"))):
                yield ref, match["word"] or match["label"]


def check_report(req, name, data):
    path = local(req, name)
    text = path.read_text(encoding="utf-8-sig")
    if data["build"][:7] not in text:
        raise ValueError(f"{name} 未绑定当前构建 {data['build'][:7]}")
    expected = table(data).strip()
    if text.count(expected) != 1:
        raise ValueError(f"{name} 判定与原始记录不符，请原样引用 quality/evidence/results.md 中的表格")
    # 允许在表外解释具体用例，但不能另报相反的结论。
    verdicts = {c["id"]: LABELS[c["status"]] for c in data["cases"]}
    for case in data["cases"]:
        for ref in case["clauses"]:
            values = {verdicts[case["id"]], verdicts.get(ref, "通过")}
            verdicts[ref] = next(v for v in ("未通过", "未验证", "通过") if v in values)
    aliases = {"已验证": "通过", "已通过": "通过", "不通过": "未通过", "失败": "未通过", "不稳定": "未通过"}
    for line in text.replace(expected, "").splitlines():
        for case, word in report_claims(line, verdicts):
            if aliases.get(word, word) != verdicts.get(case):
                raise ValueError(f"{name} 中的 {case} 判定与执行记录不一致")
    allowed = {f["path"] for run in data["runs"] if not run.get("superseded")
               and run["revision"] == data["revision"] and run["build"] == data["build"] for f in run["files"]}
    allowed.update(c["latest"] for c in data["cases"] if c.get("inherited_from"))
    for link in re.findall(r"\]\(([^)\n]+)\)", text):
        if "evidence/" in link or re.search(r"\.(?:png|jpe?g|webm|mp4)(?:$|[?#])", link, re.I):
            if not link.startswith("evidence/") or link[9:] not in allowed.union(OUTPUTS):
                raise ValueError(f"{name} 存在未归档的证据链接 {link}")


def validate(req, state, stage):
    """验证和准出均从归档原件重算，拒绝跨版本沿用或仅凭 Markdown 放行。"""
    data = manifest(req, state)
    missing = [case["id"] for case in data["cases"] if not case["attempts"] and not case.get("inherited_from")]
    if missing:
        raise ValueError(f"缺少当前构建的执行记录 {', '.join(missing)}，无法执行时须登记未验证及原因")
    root = local(req, ROOT)
    if (json.loads(local(root, "manifest.json").read_text(encoding="utf-8-sig")) != data
            or local(root, "results.md").read_text(encoding="utf-8-sig") != table(data)
            or local(root, "index.html").read_text(encoding="utf-8-sig") != render(data)):
        raise ValueError("证据清单、判定表或查阅页与原件不一致，请用 evidence-report 重建")
    check_report(req, ACCEPTANCE, data)
    for path in reports(state):
        check_report(req, path, data)
    if stage == "release-gate":
        check_report(req, RELEASE, data)
    return data


def _check_integration_passes(state, evidence):
    """同一联测下每条用例都要通过，沿用的记录按实际来源构建核对。"""
    planned = [c for c in state["evidence"]["plan"]["cases"] if c.get("integration")]
    if not planned:
        return
    results = {c["id"]: c for c in evidence["cases"]}
    runs = {r["files"][-1]["path"]: r for r in evidence["runs"]
            if r["revision"] == state["revision"] and r["status"] == "passed"
            and (not r.get("superseded") or r.get("retained"))}
    gaps = []
    for case in planned:
        result = results.get(case["id"], {})
        run = runs.get(result.get("latest"), {})
        if (result.get("status") != "passed" or result.get("integration") != case["integration"]
                or run.get("definition") != case or run.get("case") != case["id"]
                or run.get("build") != result.get("inherited_from", state["build_commit"])):
            gaps.append(f"{case['integration']}（{case['id']}）")
    if gaps:
        raise ValueError(f"跨片联测缺少通过证据 {'、'.join(gaps)}，不能建议放行")


def check_required_criteria(state, evidence):
    """仅在建议放行时检查。manifest 已核实同一构建重新规划后保留的原件。"""
    check_api_cases(state, evidence["cases"])
    if slice_plan.enabled(state):
        _check_integration_passes(state, evidence)
    required = {ref for ref, rule in state.get("entry_criteria", {}).items() if rule["blocking"]}
    if not required:
        return
    build = state["build_commit"]
    current = {(run["case"], run["files"][-1]["path"]) for run in evidence["runs"]
               if (run["revision"], run["build"]) == (state["revision"], build)
               and (not run.get("superseded") or run.get("retained")) and run["status"] == "passed"}
    missing = required.copy()
    gaps = []
    for case in evidence["cases"]:
        refs = required.intersection(case["clauses"])
        if not refs:
            continue
        missing -= refs
        if (case["status"] != "passed" or case.get("inherited_from", build) != build
                or (case["id"], case["latest"]) not in current):
            gaps.append(f"{'、'.join(sorted(refs))}（{case['id']}）")
    if missing or gaps:
        raise ValueError(f"必验条款缺少本构建通过证据 {'、'.join(sorted(missing) + gaps)}，不能建议放行")


def main(argv=None):
    parser = argparse.ArgumentParser(description="离线统计用例取证要求，或在指定隔离设备上试采", allow_abbrev=False)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--plan", type=Path, help="只读检查用例草稿，不连接设备")
    mode.add_argument("--android", help="试采设备序列号，默认真机优先，无可用真机时用模拟器")
    parser.add_argument("--package", help="试采时允许在前台的应用包名")
    parser.add_argument("--root", type=Path, default=Path.cwd(), help="测试项目根目录")
    parser.add_argument("--resources", type=Path, help="可选的 flow/capture.json 取证资源配置")
    parser.add_argument("--confirm-device", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--confirm-screenshot", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--record", "--confirm-recording", action="store_true", help="同时试采录屏")
    args = parser.parse_args(argv)
    try:
        config = capture_pool.load(args.resources) if args.resources else {}
        if args.plan:
            if args.package or args.confirm_device or args.confirm_screenshot or args.record:
                parser.error("离线检查不接受设备或试采参数")
            cases = read_cases(args.plan)
            result = feasibility({"evidence": {"plan": {"cases": cases}}})
            result["resources"] = capture_pool.inspect(args.root, config, cases)
            if result["resources"]["issues"]:
                result["error"] = "部分用例的脚本或测试数据需要修正"
        else:
            if not args.package:
                parser.error("请指定 --plan 做离线检查，或用 --package 指定试采应用")
            from android_ui import Device
            device = Device(args.root, "auto" if args.android is None else args.android, args.package)
            with capture_pool.probe(args.root, args.resources, config, device):
                result = probe_capture(device, args.record)
    except (ValueError, OSError) as exc:
        result = {"error": str(exc) if isinstance(exc, ValueError) else "无法读取用例文件或检查设备"}
    print(json.dumps(result, ensure_ascii=False))
    return int("error" in result)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    raise SystemExit(main())
