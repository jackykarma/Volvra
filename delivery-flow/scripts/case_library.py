"""质量团队的跨需求用例目录。只提供复用候选，不改变当前用例或证据判定。"""
import hashlib
import json
import re
import subprocess
import tempfile
from pathlib import Path

import change_scope
import case_resources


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
        if not isinstance(item, dict) or set(item) - {"features", "scripts", "environment", "fixtures",
                                                     "asset_id", "restricted"}:
            raise ValueError("用例资产包含未知字段")
        case_resources.validate(item)
        if type(item.get("restricted", False)) is not bool:
            raise ValueError("restricted 必须是布尔值")
        if "asset_id" in item and (not isinstance(item["asset_id"], str)
                                   or not re.fullmatch(r"QA-[0-9a-f]{20}", item["asset_id"])):
            raise ValueError("asset_id 必须是项目用例的永久编号")
        features = item.get("features", [])
        if not isinstance(features, list) or not all(isinstance(v, str) and v.strip() for v in features):
            raise ValueError("功能须为非空字符串列表")
        if not isinstance(item.get("environment", ""), str):
            raise ValueError("用例环境须为文字说明")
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
    if not state.get("evidence", {}).get("plan"):
        return
    doc = snapshot(req, state, stage)
    import case_catalog
    case_catalog.update(req, state, doc, directory)


def snapshot(req, state, stage):
    plan = state["evidence"]["plan"]
    path = req / "quality/test-cases.md"
    if path.resolve() != path or not path.is_file() or path.stat().st_nlink != 1:
        raise ValueError("用例路径无法核实")
    text = path.read_bytes()
    if hashlib.sha256(text).hexdigest() != plan["sha256"]:
        raise ValueError("已评审用例已更改")
    sections = re.split(r"^###\s+(?=TC-)", text.decode("utf-8-sig"), flags=re.M)[1:]
    bodies = {part.split()[0]: "### " + re.split(r"^#{1,3}\s", part, maxsplit=1, flags=re.M)[0].strip()
              for part in sections}
    if len(sections) != len(bodies) or len(bodies) != len(plan["cases"]):
        raise ValueError("用例编号重复或与规划数量不一致")
    bugs = state.get("quality", {}).get("defects", {})
    cases = {}
    for case in plan["cases"]:
        key = case["id"]
        related = {name: {"severity": b["severity"], "status": b["status"]}
                   for name, b in bugs.items() if key in b.get("cases", [])}
        for name, info in related.items():
            if bugs[name].get("history"):
                info["sequence"] = len(bugs[name]["history"])
            if info["status"] == "closed":
                guard = next((event["regression"] for event in reversed(bugs[name].get("history", []))
                              if event.get("regression")), None)
                if guard:
                    import case_lifecycle
                    if case_lifecycle.shareable(guard):
                        info["regression"] = guard
        if key not in bodies:
            raise ValueError("用例正文与编号不一致")
        definition = {k: case[k] for k in ("id", "title", "clauses", "tags", "priority", "red_lines",
                                            "requires", "decisions", "page_id", "motion_ids") if k in case}
        cases[key] = {**definition, "body": bodies[key], "features": [case["title"]], "defects": related,
                      "scripts": [], "environment": "", **state.get("case_assets", {}).get(key, {}),
                      "signature": plan.get("signatures", {}).get(key)}
    rid = state["requirement_id"]
    revision = state["revision"]
    if not re.fullmatch(r"[a-zA-Z0-9-]+", rid) or type(revision) is not int:
        raise ValueError("用例来源无效")
    snapshot = {"schema": 1, "requirement_id": rid, "revision": revision, "stage": stage,
                "plan_sha256": plan["sha256"], "base": state.get("delivery_base"), "build": state.get("build_commit"),
                "impact_map": state.get("impact_map", {}), "cases": cases}
    return snapshot


def _change_paths(req, state, git, stage):
    if stage == "verification":
        return change_scope.changed(git, state.get("delivery_base"), state.get("build_commit")) or []
    path = req / "context/test-planning.scope.json"
    if not path.exists():
        return []
    paths = _read(path).get("paths", [])
    return paths if isinstance(paths, list) and all(isinstance(p, str) and p for p in paths) else []


def recommend(req, state, git, stage):
    import case_catalog
    directory = _directory(req.parents[1])
    if not directory:
        return {"mode": "empty", "groups": []}
    return case_catalog.recommend(req, state, git, stage, directory)
