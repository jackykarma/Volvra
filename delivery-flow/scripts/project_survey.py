"""存量接入取证和覆盖度报告。未提供证据的清单项一律保留。"""
import argparse
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys

from evidence_files import temporary_directory
from evidence_media import check_media
from project_init import git, single, workspace, write_text
from survey_html import render_report

KINDS = {"product": "产品功能", "domain": "业务规则", "ux": "用户流程", "page": "界面状态",
         "component": "组件", "token": "设计变量", "module": "工程模块", "quality": "测试场景"}
LABELS = {"verified": "已核实", "pending": "待确认", "uncovered": "未覆盖"}
MEDIA = {".png", ".jpg", ".jpeg", ".mp4", ".webm"}
CONTEXT = ("scope", "baseline", "build", "environment")


def identifier(value):
    if not single(value) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}", value):
        raise ValueError("批次、条目和取证编号限 1 至 64 个字母、数字、下划线或短横线，首位用字母或数字")
    return value


def local(path):
    if path.resolve() != path:
        raise ValueError(f"不得经链接读写 {path.name}")
    return path


def read(path):
    def unique(pairs):
        if len(pairs) != len(dict(pairs)):
            raise ValueError("JSON 存在重名字段")
        return dict(pairs)

    data = json.loads(local(path).read_text(encoding="utf-8-sig"), object_pairs_hook=unique)
    if not isinstance(data, dict):
        raise ValueError(f"{path.name} 须为对象")
    return data


def inventory(folder):
    spec = read(folder / "inventory.json")
    if (not all(single(spec.get(k)) for k in CONTEXT)
            or not re.fullmatch("[a-f0-9]{40}|[a-f0-9]{64}", spec["baseline"])
            or not isinstance(spec.get("items"), list) or not spec["items"]):
        raise ValueError("清单需要范围、完整基线提交、构建、环境和非空调查项")
    seen = set()
    for row in spec["items"]:
        if (not isinstance(row, dict) or row.keys() != {"name", "kind", "id"}
                or not single(row.get("name")) or row.get("kind") not in tuple(KINDS)
                or identifier(row.get("id")) in seen):
            raise ValueError("清单项编号重复，或名称、类型无效")
        seen.add(row["id"])
    previous = local(folder / "coverage.json")
    if previous.exists():
        previous = read(previous)
        if any(previous.get(k) != spec[k] for k in CONTEXT):
            raise ValueError("调查范围、基线、构建或环境已变，请另开批次")
        current = {r["id"]: r for r in spec["items"]}
        old = previous.get("items")
        if not isinstance(old, list) or any(
                not isinstance(r, dict) or not single(r.get("id"))
                or current.get(r["id"]) != {k: r.get(k) for k in ("id", "name", "kind")}
                for r in old):
            raise ValueError("已报告的清单项不能删除或改名，请追加发现或另开批次")
    return spec


def digest(path):
    result = hashlib.sha256()
    with local(path).open("rb") as f:
        for block in iter(lambda: f.read(1048576), b""):
            result.update(block)
    return result.hexdigest()


def android(device, package):
    """仅截指定测试应用，前后台发生切换时丢弃画面。"""
    if not re.fullmatch(r"[a-zA-Z0-9_:.+-]+", device) or not re.fullmatch(r"[a-zA-Z0-9_.]+", package):
        raise ValueError("请指定 ADB 设备和应用包名")
    adb = ["adb", "-s", device]

    def check_app():
        data = subprocess.check_output([*adb, "shell", "dumpsys", "window", "windows"], timeout=20)
        line = next((s for s in data.decode("utf-8", "replace").splitlines() if "mCurrentFocus=" in s), "")
        if not re.search(r"\s" + re.escape(package) + "/", line):
            raise ValueError("未核实目标应用在前台，停止采集")

    check_app()
    image = subprocess.check_output([*adb, "exec-out", "screencap", "-p"], timeout=30)
    check_app()
    return image


def check_capture(folder, key, origin, steps, item, *, device_platform=None):
    """在接触设备或读取样本前核对本轮实际允许的取证方式。"""
    spec = inventory(folder)
    identifier(key)
    row = next((r for r in spec["items"] if r["id"] == item), None)
    if not row or origin not in ("live", "provided") or not single(steps):
        raise ValueError("请核对调查项、来源和操作步骤")
    root = folder.parents[2]  # <项目>/workspace/project-init/<批次>
    if git(root, "rev-parse", "--verify", spec["baseline"] + "^{commit}") != spec["baseline"]:
        raise ValueError("基线提交不存在")
    state = local(folder.parent / "wizard.json")
    if state.exists():
        answers = read(state).get("answers")
        if (not isinstance(answers, dict) or answers.get("decision") not in ("execute", "survey")
                or answers.get("method") not in ("capture", "full", "provided")
                or (answers.get("method") == "provided" and origin != "provided")
                or any(answers.get(k) != spec[k] for k in ("scope", "baseline"))):
            raise ValueError("当前向导未选择这次取证，请核对调查方式、范围、基线和执行决定")
        platforms = answers.get("platforms")
        if device_platform and (not isinstance(platforms, list) or device_platform not in platforms):
            raise ValueError("所选平台与设备不符，请核对项目和测试设备")
    if local(folder / "media" / (key + ".json")).exists():
        raise ValueError("取证编号已用，请为本次操作另选编号")
    return spec, row


def record(folder, key, source, origin, steps, item):
    spec, row = check_capture(folder, key, origin, steps, item)
    if source.suffix.lower() not in MEDIA:
        raise ValueError("请核对媒体格式")
    media = local(folder / "media")
    media.mkdir(exist_ok=True)
    target = local(media / (key + source.suffix.lower()))
    meta = local(media / (key + ".json"))
    if target.exists():
        raise ValueError("取证编号已用，请为本次操作另选编号")
    with source.open("rb") as src, target.open("xb") as f:
        for block in iter(lambda: src.read(1048576), b""):
            f.write(block)
    try:
        check_media(target)
        details = {"item": row, "scope": spec["scope"], "origin": origin, "steps": steps, "file": target.name,
                   "sha256": digest(target), "baseline": spec["baseline"], "build": spec["build"],
                   "environment": spec["environment"]}
        with meta.open("x", encoding="utf-8") as out:
            json.dump(details, out, ensure_ascii=False, indent=2)
    except (OSError, ValueError):
        target.unlink()
        raise
    return details


def proof(folder, spec, row, key):
    data = read(folder / "media" / (identifier(key) + ".json"))
    if (data.get("item") != row or data.get("origin") not in ("live", "provided")
            or not single(data.get("steps")) or data.get("file") not in {key + suffix for suffix in MEDIA}
            or any(data.get(k) != spec[k] for k in CONTEXT)):
        raise ValueError(f"{key} 与调查项、基线、构建或环境不符")
    file = local(folder / "media" / data["file"])
    check_media(file)
    if data.get("sha256") != digest(file):
        raise ValueError(f"{key} 取证文件已变化")
    return data


def check_ref(root, baseline, ref, lengths):
    match = re.fullmatch(r"([^#@|:\\]+)#L([1-9][0-9]*)", ref)
    if not match or any(p in ("", ".", "..", ".git") for p in ref.split("#")[0].split("/")):
        raise ValueError(f"需要基线内的相对文件路径和行号：{ref}")
    path, line = match.groups()
    if path not in lengths:
        result = subprocess.run(["git", "cat-file", "blob", baseline + ":" + path],
                                cwd=root, capture_output=True)
        if result.returncode or b"\0" in result.stdout:
            raise ValueError(f"基线中找不到文本文件 {path}")
        lengths[path] = len(result.stdout.splitlines())
    if int(line) > lengths[path]:
        raise ValueError(f"行号超出范围：{ref}")


def evaluate(root, folder, spec, findings):
    lengths = {}
    if findings.keys() - {row["id"] for row in spec["items"]}:
        raise ValueError("发现清单外的调查项，请先补充范围")
    for row in spec["items"]:
        key = row["id"]
        obs = findings.get(key, {})
        if not isinstance(obs, dict) or obs.keys() - {"media", "refs", "observation", "value", "question",
                                                    "owner", "inference", "gap", "exception"}:
            raise ValueError(f"{key} 调查字段无效")
        for name, value in obs.items():
            if name in ("media", "refs"):
                if not isinstance(value, list) or not all(map(single, value)) or len(set(value)) != len(value):
                    raise ValueError(f"{key} 的 {name} 应为不重复的证据列表")
            elif not single(value):
                raise ValueError(f"{key} 的 {name} 需要单行文本")
        for ref in obs.get("refs", []):
            check_ref(root, spec["baseline"], ref, lengths)
        evidence = [proof(folder, spec, row, k) for k in obs.get("media", [])]
        live = any(e["origin"] == "live" for e in evidence)
        if ("observation" in obs) != bool(evidence or obs.get("refs")):
            raise ValueError(f"{key} 的观察与证据必须同时提供")
        if "question" in obs and "owner" not in obs:
            raise ValueError(f"{key} 未填确认人")
        if ("value" in obs or "inference" in obs) and "observation" not in obs:
            raise ValueError(f"{key} 的取值或推断缺少观察")
        status = "uncovered"
        if "question" in obs or "inference" in obs or ("gap" in obs and "observation" in obs):
            status = "pending"
        elif "observation" in obs:
            if row["kind"] == "ux":
                frames = [p for p in evidence if p["origin"] == "live"]
                supported = (len({p["sha256"] for p in frames}) >= 2 or
                             any(p["file"].endswith((".mp4", ".webm")) for p in frames))
            else:
                supported = live or (row["kind"] != "page" and obs.get("refs"))
            status = "verified" if supported else "pending"
        yield {**row, **obs, "proof": evidence, "status": status, "live": live}


def export_notes(root, folder, spec, rows):
    """只导出经许可的文字观察，原图和待定结论留在本地。"""
    raw = local(root / ".volvra/knowledge/raw")
    if not raw.is_dir():
        raise ValueError("请先初始化知识库")
    lines = [f"调查 {folder.name} / {spec['scope']} / {spec['baseline']} / {spec['build']} / {spec['environment']}"]
    positions = {}
    for row in rows:
        if not row.get("observation"):
            continue
        links = row.get("refs", []) + [f"{p['origin']} {p['file']} {p['sha256']}" for p in row["proof"]]
        value = f" / {row['value']}" if "value" in row else ""
        lines.append(f"{row['id']} {row['name']} / {row['observation']}{value} / " + "、".join(links))
        positions[row["id"]] = len(lines)
    if not positions:
        return {}
    data = ("\n".join(lines) + "\n").encode("utf-8")
    path = local(raw / ("survey-" + hashlib.sha256(data).hexdigest()[:16] + ".md"))
    if path.exists():
        if path.read_bytes() != data:
            raise ValueError("原始快照已被修改")
    else:
        with path.open("xb") as out:
            out.write(data)
    return {key: f"raw/{path.name}#L{line}" for key, line in positions.items()}


def report(root, folder, export=False):
    spec = inventory(folder)
    baseline = spec["baseline"]
    if git(root, "rev-parse", "--verify", baseline + "^{commit}") != baseline:
        raise ValueError("基线提交不存在")
    rows = list(evaluate(root, folder, spec, read(folder / "findings.json")))
    counts = {k: dict.fromkeys(LABELS, 0) for k in KINDS}
    for row in rows:
        counts[row["kind"]][row["status"]] += 1
    summary = {"counts": counts, "runtime": [r["id"] for r in rows if r["live"]],
               "sources": export_notes(root, folder, spec, rows) if export else {}}
    data = {**spec, "items": rows, **summary}
    write_text(local(folder / "index.html"), render_report(data, KINDS, LABELS))
    write_text(local(folder / "coverage.json"), json.dumps(data, ensure_ascii=False, indent=2) + "\n")
    return summary


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path.cwd())
    parser.add_argument("run", help="workspace/project-init/ 下的批次名")
    sub = parser.add_subparsers(dest="action", required=True)
    capture = sub.add_parser("record")
    capture.add_argument("key")
    capture.add_argument("--item", required=True)
    capture.add_argument("--steps", required=True)
    capture.add_argument("--origin", choices=("live", "provided"), required=True)
    capture.add_argument("--isolated", action="store_true", required=True, help="已核实隔离样本与留存许可")
    choice = capture.add_mutually_exclusive_group(required=True)
    choice.add_argument("--file", type=Path)
    choice.add_argument("--android", nargs=2, metavar=("SERIAL", "PACKAGE"))
    summary = sub.add_parser("report")
    summary.add_argument("--export", action="store_true", help="已获准留存脱敏文字，导出可引用快照")
    args = parser.parse_args()
    try:
        root = args.root.resolve(strict=True)
        folder = local(workspace(root) / identifier(args.run))
        if args.action == "report":
            result = report(root, folder, args.export)
        elif args.android:
            if args.origin != "live":
                raise ValueError("设备采集必须标明 live")
            check_capture(folder, args.key, args.origin, args.steps, args.item, device_platform="android")
            with temporary_directory(fallback=folder) as tmp:
                image = tmp / "screen.png"
                image.write_bytes(android(*args.android))
                result = record(folder, args.key, image, args.origin, args.steps, args.item)
        else:
            result = record(folder, args.key, args.file, args.origin, args.steps, args.item)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        print(json.dumps({"error": str(exc)}, ensure_ascii=False))
        return 1


if __name__ == "__main__":
    sys.exit(main())
