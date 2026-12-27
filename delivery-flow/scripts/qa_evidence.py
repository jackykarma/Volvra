"""质量取证。流程状态固定用例与各轮结果摘要，清单、查阅页和判定表可随时重建。"""
import hashlib
import json
import re
import shutil
from datetime import datetime
from pathlib import Path
from tempfile import NamedTemporaryFile

from evidence_capture import capture
from evidence_media import check_media
from evidence_report import render
import quality_gates
import red_lines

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


def parse_cases(path, clauses, ui, *, strict=False, guarded=False):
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
        if not ids or set(ids) - set(clauses):
            raise ValueError(f"{case} 追溯须引用 PRD 第 9 节的有效条款")
        if not tags or tags - TAGS.keys():
            raise ValueError(f"{case} 取证类型应选用 {', '.join(TAGS)}")
        extra = {}
        if strict:
            priority = quality_gates.check_case(case, body)
            if guarded:
                extra = red_lines.case_fields(case, body, tags, priority)
        required = {"log"}.union(*(TAGS[t] for t in tags))
        cases.append({"id": case, "title": match[2], "clauses": ids, "tags": sorted(tags),
                      "requires": sorted(required), **extra})
    missing = set(clauses) - {ref for case in cases for ref in case["clauses"]}
    if not cases or missing:
        raise ValueError(f"测试用例未覆盖验收条款 {', '.join(sorted(missing))}")
    if ui and not any("screenshot" in c["requires"] for c in cases):
        raise ValueError("有界面需求须登记至少一条界面取证用例")
    return cases


def plan(req, state, clauses):
    path = local(req, PLAN)
    strict = "quality" in state
    guarded = red_lines.active(state)
    cases = parse_cases(path, clauses, state["flags"]["has_ui"], strict=strict, guarded=guarded)
    if guarded:
        red_lines.check_plan(state, cases)
    result = {"sha256": digest(path), "cases": cases}
    if strict:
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
            record=False, timeout=300, log=None, readback=None, screenshot=(), recording=(), ui=None):
    """先分配独占目录。采集故障和失败一并入账，避免重跑抹掉失败。"""
    if state["stage"] != "verification" or state["status"] != "running":
        raise ValueError("只能在验证阶段采集证据")
    if build != state["build_commit"]:
        raise ValueError("证据构建必须与当前提测提交完全一致")
    cases = {item["id"]: item for item in check_plan(req, state)}
    if case not in cases or not environment.strip() or not summary.strip():
        raise ValueError("请指定已规划的用例、执行环境和判定说明")
    if command or ui:
        if command is not None and (not command or not command[0]):
            raise ValueError("--exec 后需提供测试或回读命令")
        if status or log or readback or screenshot or recording:
            raise ValueError("命令模式从 VOLVRA_EVIDENCE_DIR 采集本次输出，已有附件请改用 --status 导入")
        if timeout <= 0 or (record and not android):
            raise ValueError("超时需为正数，录屏需指定 Android 设备")
        if ui and (not android or android != ui.device.serial):
            raise ValueError("操作与取证必须使用同一台 Android 设备")
        if ui and "readback" in cases[case]["requires"] and not command:
            raise ValueError("此用例必须提供独立的 --exec 回读命令，界面断言不能代替事实来源")
        if ui and "recording" in cases[case]["requires"] and not record:
            raise ValueError("此用例要求录屏，请先核对录屏授权并提供 --record")
    elif status not in ("passed", "failed", "unverified") or android or record:
        raise ValueError("导入记录须指定 --status，执行用例须指定 --exec 或 Android 的 --ui-plan")
    root = local(req, ROOT)
    revision = state["revision"]
    index = state["evidence"]["runs"]
    number = next_number(index, revision, build, case)
    rel = run_path(revision, build, case, number)
    directory = local(root, rel)
    if directory.exists():
        raise ValueError(f"{rel} 已存在，请先核实并用 evidence-report --recover 恢复")
    directory.mkdir(parents=True, exist_ok=False)
    result = {"case": case, "definition": cases[case], "revision": revision, "build": build, "run": number,
              "time": datetime.now().astimezone().isoformat(timespec="seconds"),
              "environment": environment, "summary": summary, "exit_code": None, "files": [],
              "source": "command" if command or ui else "import", "device": android}
    errors = []
    files = {}
    if command or ui:
        try:
            code = capture(directory, command, android=android, record=record, timeout=timeout, ui=ui)
            result["exit_code"] = code
            status = "passed" if code == 0 else "failed"
        except (ValueError, OSError) as exc:
            errors.append(str(exc))
            result["exit_code"] = getattr(exc, "exit_code", None)
            status = "failed" if result["exit_code"] else "unverified"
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
    for name, kind in files.items():
        try:
            path = local(directory, name)
            if not path.is_file():
                raise ValueError(f"{name} 必须是普通文件")
            if not check_file(path, kind):
                status = "failed"
            result["files"].append({"kind": kind, "path": f"{rel}/{name}", "sha256": digest(path)})
        except (ValueError, OSError) as exc:
            errors.append(str(exc))
    missing = set(cases[case]["requires"]) - {f["kind"] for f in result["files"]}
    if ui and command and not any(f["kind"] == "readback" for f in result["files"]):
        missing.add("readback")
    if missing and status != "unverified":
        errors.append(f"{case} 缺少 {', '.join(sorted(missing))}")
    if errors:
        result["summary"] += "（取证异常，" + "，".join(errors) + "）"
        if status != "failed":
            status = "unverified"
    result["status"] = status
    result_path = local(directory, "result.json")
    with result_path.open("x", encoding="utf-8") as out:
        json.dump(result, out, ensure_ascii=False, indent=2)
    index[f"{rel}/result.json"] = digest(result_path)
    return result


def manifest(req, state, *, verify=True):
    root = local(req, ROOT)
    cases = check_plan(req, state)
    build, revision = state["build_commit"], state["revision"]
    runs = []
    current = {c["id"]: [] for c in cases}
    if verify and (pending := interrupted(root, state["evidence"]["runs"])):
        raise ValueError(f"发现未登记或中断的执行记录 {pending[0]}，请核实并用 evidence-report --recover 恢复")
    for rel, checksum in state["evidence"]["runs"].items():
        path = local(root, rel)
        if not path.is_file() or digest(path) != checksum:
            raise ValueError(f"执行记录缺失或已改变 {rel}")
        run = json.loads(path.read_text(encoding="utf-8"))
        if verify:
            for item in run["files"]:
                file = local(root, item["path"])
                if not file.is_file() or digest(file) != item["sha256"]:
                    raise ValueError(f"原始证据缺失或已改变 {item['path']}")
        run["files"].append({"kind": "result", "path": rel, "sha256": checksum})
        runs.append(run)
        if (run["revision"], run["build"]) == (revision, build):
            current[run["case"]].append(run)
    rows = []
    for case in cases:
        attempts = current[case["id"]]
        status = attempts[-1]["status"] if attempts else "unverified"
        if any(run["status"] == "failed" for run in attempts):
            status = "unstable" if status == "passed" else "failed"
        link = attempts[-1]["files"][-1]["path"] if attempts else None
        rows.append({**case, "status": status, "attempts": len(attempts), "latest": link})
    return {"requirement_id": state["requirement_id"], "revision": revision,
            "build": build, "cases": rows, "runs": runs}


def table(data):
    """验收和准出共用逐条判定表，避免复制几份互相矛盾的结果。"""
    lines = ["| 条款 | 用例 | 判定 | 执行记录 |", "| --- | --- | --- | --- |"]
    for case in data["cases"]:
        count = case["attempts"]
        if not count:
            continue
        status = LABELS[case["status"]]
        if case["status"] == "unstable":
            status += "（不稳定）"
        for ref in case["clauses"]:
            lines.append(f"| {ref} | {case['id']} | {status} | [第 {count} 次](evidence/{case['latest']}) |")
    return "\n".join(lines) + "\n"


def export(req, data):
    root = local(req, ROOT)
    root.mkdir(parents=True, exist_ok=True)
    outputs = (json.dumps(data, ensure_ascii=False, indent=2) + "\n", render(data), table(data))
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
    if "api" in tags:
        paths.append("quality/integration-test.md")
    return paths


def report_references(line, verdicts):
    """优先核对用例。版本号也有三段数字，只把已登记编号和明确的条款引用当作判定对象。"""
    cases = re.findall(r"TC-\d+", line)
    if cases:
        return cases
    refs = []
    for match in quality_gates.CLAUSE_PATTERN.finditer(line):
        ref = match.group()
        prefix = line[:match.start()].strip(" \t|>*-`")
        if ref in verdicts or not prefix or prefix.endswith(("条款", "条款号", "规格", "§")):
            refs.append(ref)
    return refs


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
    aliases = {"已验证": "通过", "不通过": "未通过", "失败": "未通过", "不稳定": "未通过"}
    for line in text.replace(expected, "").splitlines():
        line = line.replace("**", "").replace("（不稳定）", "")
        for case in report_references(line, verdicts):
            for word in re.findall(r"未通过|不通过|通过|未验证|已验证|不稳定|失败(?!后|时|重试)", line):
                if aliases.get(word, word) != verdicts.get(case):
                    raise ValueError(f"{name} 中的 {case} 判定与执行记录不一致")
    allowed = {f["path"] for run in data["runs"] if run["revision"] == data["revision"]
               and run["build"] == data["build"] for f in run["files"]}
    for link in re.findall(r"\]\(([^)\n]+)\)", text):
        if "evidence/" in link or re.search(r"\.(?:png|jpe?g|webm|mp4)(?:$|[?#])", link, re.I):
            if not link.startswith("evidence/") or link[9:] not in allowed.union(OUTPUTS):
                raise ValueError(f"{name} 存在未归档的证据链接 {link}")


def validate(req, state, stage):
    """验证和准出均从归档原件重算，拒绝跨版本沿用或仅凭 Markdown 放行。"""
    data = manifest(req, state)
    missing = [case["id"] for case in data["cases"] if not case["attempts"]]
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
