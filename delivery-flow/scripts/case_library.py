"""质量团队的跨需求用例目录。只提供复用候选，不改变当前用例或证据判定。"""
import hashlib
import json
import re
import subprocess
import tempfile
from pathlib import Path, PurePosixPath

import change_scope


def _directory(root):
    # 使用同一个本地仓库的工作树共享目录，独立于工程文件、知识条目和提测提交。
    if not (root / ".git").exists():
        return None
    result = subprocess.run(["git", "rev-parse", "--show-toplevel", "--git-common-dir"],
                            cwd=root, encoding="utf-8", capture_output=True, timeout=10)
    paths = result.stdout.splitlines()
    if result.returncode or len(paths) != 2 or Path(paths[0]).resolve() != root.resolve():
        raise ValueError("无法定位当前工程的本地用例库")
    common = (root / paths[1]).resolve()
    directory = common / "volvra" / "cases-v6"
    if not common.is_dir() or directory.resolve() != directory:
        raise ValueError("用例库目录无效")
    return directory


def _hash(data):
    return hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()


def _write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    data["digest"] = _hash(data)
    with tempfile.TemporaryDirectory(dir=path.parent) as folder:
        new = Path(folder) / "cases.json"
        new.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
        new.replace(path)


def _read(path):
    if path.resolve() != path or not path.is_file() or path.stat().st_nlink != 1:
        raise ValueError("用例库不读取链接")
    return json.loads(path.read_text(encoding="utf-8-sig"))


def metadata(data, plan):
    if not isinstance(data, dict):
        raise ValueError("case_assets 应按用例编号提供信息")
    extras = {}
    for name, item in data.items():
        if not isinstance(item, dict) or set(item) - {"features", "scripts", "environment"}:
            raise ValueError("用例资产仅收录功能、测试脚本路径和环境说明")
        for key in ("features", "scripts"):
            if not isinstance(item.get(key, []), list) or not all(
                    isinstance(v, str) and v.strip() for v in item.get(key, [])):
                raise ValueError("功能和脚本须为字符串列表")
        if not isinstance(item.get("environment", ""), str):
            raise ValueError("用例环境须为文字说明")
        for script in item.get("scripts", []):
            if (not PurePosixPath(script).parts or script.startswith("/") or ".." in PurePosixPath(script).parts
                    or any(c in script for c in "\\:*?") or script != str(PurePosixPath(script))):
                raise ValueError("用例脚本仅允许项目相对路径")
        extras[name] = item
    if extras.keys() - {c["id"] for c in plan.get("cases", [])}:
        raise ValueError("用例资产包含规划外的编号")
    return extras


def archive(req, state, stage, receipt):
    verdict = receipt["verdict"]
    if stage == "test-planning" and verdict == "pass":
        state.pop("case_assets", None)
        assets = metadata(receipt.get("case_assets", {}), state["evidence"]["plan"])
        if assets:
            state["case_assets"] = assets
        return
    if not (stage == "test-case-review" and verdict == "pass"
            or stage in ("verification", "release-gate") and verdict in ("pass", "fail")):
        return
    directory = _directory(req.parents[1])
    if not directory:
        return
    plan = state.get("evidence", {}).get("plan")
    if not plan:
        return
    path = req / "quality/test-cases.md"
    if path.resolve() != path or not path.is_file() or path.stat().st_nlink != 1:
        raise ValueError("用例路径无法核实")
    text = path.read_bytes()
    if hashlib.sha256(text).hexdigest() != plan["sha256"]:
        raise ValueError("已评审用例已更改")
    sections = re.split(r"^###\s+(?=TC-)", text.decode("utf-8-sig"), flags=re.M)[1:]
    bodies = {part.split()[0]: "### " + re.split(r"^#{1,3}\s", part, maxsplit=1, flags=re.M)[0].strip()
              for part in sections}
    bugs = state.get("quality", {}).get("defects", {})
    cases = {}
    for case in plan["cases"]:
        key = case["id"]
        related = {name: {"severity": b["severity"], "status": b["status"]}
                   for name, b in bugs.items() if key in b.get("cases", [])}
        cases[key] = {**case, "body": bodies[key], "features": [case["title"]], "defects": related,
                      "scripts": [], "environment": "", **state.get("case_assets", {}).get(key, {}),
                      "signature": plan.get("signatures", {}).get(key)}
    rid = state["requirement_id"]
    revision = state["revision"]
    if not re.fullmatch(r"[a-zA-Z0-9-]+", rid) or type(revision) is not int:
        raise ValueError("用例来源无效")
    name = f"{rid}-r{revision}.json"
    snapshot = {"schema": 1, "requirement_id": rid, "revision": revision, "stage": stage,
                "plan_sha256": plan["sha256"], "base": state.get("delivery_base"), "build": state.get("build_commit"),
                "impact_map": state.get("impact_map", {}), "cases": cases}
    _write(directory / name, snapshot)


def _sources(directory, rid):
    for path in sorted(directory.glob("*.json")):
        data = _read(path)
        if not isinstance(data, dict) or data.get("schema") != 1:
            raise ValueError("无法辨认用例库版本")
        checksum = data.pop("digest", None)
        if checksum != _hash(data):
            raise ValueError("用例库摘要不符")
        if data["requirement_id"] != rid:
            yield path, data


def _change_paths(req, state, git, stage):
    if stage == "verification":
        return change_scope.changed(git, state.get("delivery_base"), state.get("build_commit")) or []
    path = req / "context/test-planning.scope.json"
    if not path.exists():
        return []
    paths = _read(path).get("paths", [])
    return paths if isinstance(paths, list) and all(isinstance(p, str) and p for p in paths) else []


def recommend(req, state, git, stage):
    directory = _directory(req.parents[1])
    docs = list(_sources(directory, state["requirement_id"])) if directory else []
    if not docs:
        return {"mode": "empty", "groups": []}
    paths = _change_paths(req, state, git, stage)
    # 按历史映射的并集核对重名模块、调用方和共享数据。
    modules = {}
    for mapping in [*(doc["impact_map"] for _, doc in docs), state.get("impact_map", {})]:
        for key, module in mapping.get("modules", {}).items():
            merged = modules.setdefault(key, {})
            for field in ("paths", "depends_on", "data", "risks"):
                merged.setdefault(field, set()).update(module.get(field, []))
    direct, touched, unknown = change_scope.affected(modules, paths)
    full = (not paths or unknown or any(change_scope.SYSTEM.search(p) or change_scope.SENSITIVE.search(p)
                                        for p in paths) or any("global" in modules[k]["risks"] for k in touched))
    groups = []
    plan = state.get("evidence", {}).get("plan", {})
    signatures = set(plan.get("signatures", {}).values())
    for source, doc in docs:
        mapping = doc["impact_map"]
        selected, matches = {}, []
        for case, row in doc["cases"].items():
            owners = {k for k, v in mapping.get("modules", {}).items() if case in v.get("cases", [])}
            reasons = []
            if full:
                reasons.append("full")
            if case in mapping.get("smoke", []):
                reasons.append("smoke")
            if not owners:
                reasons.append("unmapped")
            if owners & touched:
                reasons.append("direct" if owners & direct else "indirect")
                if row.get("red_lines"):
                    reasons.append("red-line")
                if row["defects"]:
                    reasons.append("history")
            if reasons:
                selected[case] = reasons
                if row["signature"] and row["signature"] in signatures:
                    matches.append(case)
        if selected:
            groups.append({"source": str(source), "requirement_id": doc["requirement_id"],
                           "revision": doc["revision"], "selected": selected, "same_steps": matches})
    return {"mode": "full" if full else "targeted", "basis": "diff" if stage == "verification" else "planned",
            "groups": groups, "unknown": unknown,
            "instruction": "按来源读取候选步骤和关联风险，核对本轮条款、测试范围与数据。脚本先审查再复用。"
                           "同样的步骤也要核实验收标准，新增遗漏按流程补充规划，任何历史结果均不计本轮通过。"}
