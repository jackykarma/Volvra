"""测试资产的入库、复核与查询。可共享定义不含原始执行证据。"""
from contextlib import nullcontext
from copy import deepcopy
from hashlib import sha256
import json

import case_import
import case_lifecycle as life
import case_resources
import case_store as store
import change_scope
import document_history
import entry_spec
from flow_git import GitOps

DESIGN = ("product-intent.json", "experience/page-contracts.json", "experience/interaction-spec.md",
          "experience/visual-spec.md", "experience/motion-spec.md")


def _materials(req, state):
    if "routing" not in state:
        return ["prd.md", *DESIGN]
    files = [entry_spec.path(state)]
    ui = state["routing"]["ui_scope"]
    if ui == "design":
        files.extend(DESIGN)
    elif ui == "reuse":
        files.extend(["product-intent.json", "experience/page-contracts.json"])
        if state["flags"].get("motion_ids"):
            files.append("experience/motion-spec.md")
    return files


def _references(root, group):
    req = root / "workspace" / group["requirement_id"]
    if not req.is_dir() or req.resolve() != req:
        return None
    state_file = store.local(req, "flow/state.json")
    state = json.loads(state_file.read_text(encoding="utf-8-sig")) if state_file.is_file() else {}
    refs = {name: sha256(path.read_bytes()).hexdigest() for name in _materials(req, state)
            if (path := req / name).is_file() and path.resolve() == path and path.stat().st_nlink == 1}
    if state.get("routing", {}).get("ui_scope") == "reuse":
        # 旧稿或截图变化须复核用例，原件及其文件名不进入共享索引。
        originals = set(state["flags"].get("page_refs", []))
        originals.update(p for p in state.get("baselines", {}).get("requirements", {}).get("hashes", {})
                         if p.startswith("sources/"))
        digests = []
        for name in sorted(originals):
            if not name.startswith(("sources/", "experience/references/")):
                raise ValueError("复用页面的来源路径无效")
            try:
                path = document_history.local(req, name)
            except document_history.HistoryError as exc:
                raise ValueError("复用页面的来源路径无效") from exc
            if path.is_file() and path.stat().st_nlink == 1:
                digests.append(sha256(path.read_bytes()).hexdigest())
        refs["experience/page-contracts.json"] = store.checksum(
            [refs.get("experience/page-contracts.json"), *digests])
    return refs


def _affected(data, root, base, head):
    if not base or not head:
        return None
    if base == head:
        return set()
    paths = GitOps(root).changed_files(base, head)
    if paths is None:
        return None
    paths = [p for p in paths if not p.startswith(("workspace/", ".volvra/knowledge/"))]
    direct, touched, unknown = change_scope.affected(data["modules"], paths)
    if (unknown or any(change_scope.SYSTEM.search(p) or change_scope.SENSITIVE.search(p) for p in paths)
            or any("global" in data["modules"][m].get("risks", []) for m in touched)):
        return None
    return touched


def refresh(root, data, approved=()):
    active = data["active"]
    head = GitOps(root).head_commit()
    scans, touched, references = {}, {}, {}
    # 退役、合并或更换脚本不能抹去真实运行，重复来源用同一运行编号去重。
    runs = {run: stamp for row in data["retired"].values() for run, stamp in row["observations"].items()}
    for key, row in active.items():
        issues = []
        group = data["index"]["sources"][row["source"]]
        if group.get("references"):
            rid = row["requirement_id"]
            if rid not in references:
                references[rid] = _references(root, group)
            if references[rid] is not None and group["references"] != references[rid]:
                issues.append("requirements-or-design-changed")
        if key not in group["assets"].values():
            issues.append("check-removal")
        base = row.get("baseline")
        if not row["modules"]:
            issues.append("unmapped")
        elif base != head:
            if base not in touched:
                touched[base] = _affected(data, root, base, head)
            if touched[base] is None or touched[base].intersection(row["modules"]):
                issues.append("source-changed")
                for module in row["modules"]:
                    paths = data["modules"][module]["paths"]
                    if not any((root / p).exists() for p in paths):
                        issues.append("check-removal")
                        break
        for kind in case_resources.KINDS:
            for path in row.get(kind, []):
                if (kind, path) not in scans:
                    scans[kind, path] = case_resources.scan(root, {kind: [path]})[kind][path]
                result = scans[kind, path]
                versions = row.setdefault("resource_versions", {}).setdefault(kind, {})
                if key in approved or path not in versions:
                    versions[path] = result["sha256"]
                if result["status"] != "valid":
                    issues.append(f"{kind}-{result['status']}")
                elif versions[path] != result["sha256"]:
                    issues.append(f"{kind}-changed")
        runs.update(row["observations"])
        row["issues"] = sorted(set(issues))
        row["status"] = "needs-review" if issues else "active"
    stats = case_resources.summarize(runs)
    for (kind, path), result in scans.items():
        entry = data[kind].setdefault(path, {"versions": []})
        if result["sha256"] and result["sha256"] not in entry["versions"]:
            entry["versions"].append(result["sha256"])
        entry.update(result)
    for kind in case_resources.KINDS:
        for path, entry in data[kind].items():
            entry["current"] = (kind, path) in scans
            if kind == "scripts":
                entry["execution"] = stats.get(path, {"runs": 0, "successes": 0, "unknown": 0,
                                                      "success_rate": None, "versions": {}})
    life.indexes(data)


def _ingest(root, directory, data, exclude):
    known = {(s["requirement_id"], s["revision"]): s["plan_sha256"]
             for s in data["index"]["sources"].values()}
    events = []
    docs, warnings = case_import.discover(root, directory, exclude=exclude, skip=known, updates=events)
    count = 0
    for doc in docs:
        try:
            clean = life.public(doc, warnings)
        except ValueError:
            warnings.append(f"已跳过 {life.source(doc)}，请检查模块信息是否已脱敏")
            continue
        if clean["cases"]:
            life.apply(data, clean, historical=True)
            group = data["index"]["sources"][life.source(clean)]
            group["references"] = _references(root, group)
            count += len(clean["cases"])
    for doc in events:
        group = data["index"]["sources"].get(life.source(doc))
        if not group:
            continue
        if "withdrawn" in doc:
            life.withdraw(data, doc, warnings)
        else:
            update = life.public(doc, warnings)
            life.withdraw(data, update, warnings)
            _events(data, update, group["assets"], {}, update_baseline=False)
    return count, warnings


def sync(root, directory, *, dry_run=False, exclude=None):
    with nullcontext() if dry_run else store.writer(directory.parents[1]):
        data = store.load(root)
        count, warnings = _ingest(root, directory, data, exclude)
        refresh(root, data)
        changed = []
        if not dry_run and data["index"]["sources"]:
            changed = store.save(root, data)
    return data, {"imported": count, "warnings": warnings, "changed": changed}


def status(root, operation, dry_run):
    import case_library
    root = root.resolve()
    directory = case_library._directory(root)
    if directory is None:
        raise ValueError("请在项目 Git 仓库根目录管理测试资产")
    if operation == "sync":
        data, report = sync(root, directory, dry_run=dry_run)
    else:
        data, report = store.load(root), {}
    return {"ok": True, "directory": store.ROOT, "dry_run": dry_run, **report,
            "sources": len(data["index"]["sources"]), "current": len(data["active"]),
            "retired": len(data["retired"]), "needs_review": data["suites"].get("needs-review", []),
            "retirement_candidates": [k for k, row in data["active"].items() if "check-removal" in row["issues"]],
            "regression": len(data["suites"].get("defect-regression", [])),
            "possible_duplicates": data["index"].get("possible_duplicates", [])}


def _validation(data, assets, changes):
    life.check_changes(data, changes, assets)
    keys = {v["asset_id"] for v in assets.values() if "asset_id" in v}
    keys.update(c[k] for c in changes for k in ("id", "into") if k in c)
    return store.checksum({"changes": changes, "assets": assets,
                           "current": {k: data["active"][k]["version"] for k in keys}})


def plan(root, state, receipt):
    import case_library
    assets = case_library.metadata(receipt.get("case_assets", {}), state["evidence"]["plan"])
    tests = {}
    for module in state.get("impact_map", {}).get("modules", {}).values():
        for path in module.get("test_paths", []):
            tests.setdefault(path, set()).update(module["cases"])
    for case, asset in assets.items():
        if any(case not in tests[path] for path in asset.get("scripts", []) if path in tests):
            raise ValueError(f"test_paths 对应模块漏列了使用该测试文件的用例 {case}")
    changes = receipt.get("case_changes", [])
    state.pop("case_change_review", None)
    if changes != [] or any("asset_id" in v for v in assets.values()):
        if not case_library._directory(root):
            raise ValueError("项目用例变更需要 Git 仓库")
        if any(v.get("restricted") and "asset_id" in v for v in assets.values()):
            raise ValueError("受限用例不能覆盖共享资产")
        digest = _validation(store.load(root), assets, changes)
        state["case_change_review"] = {"changes": changes, "asset_sha256": digest,
                                       "bindings": {k: v["asset_id"] for k, v in assets.items() if "asset_id" in v}}


def validate_review(root, state, receipt):
    review = state.get("case_change_review")
    if review and receipt.get("verdict") == "pass":
        digest = _validation(store.load(root), state.get("case_assets", {}), review["changes"])
        if digest != review["asset_sha256"] or receipt.get("asset_sha256") != digest:
            raise ValueError("请独立核对当前项目用例的更新、退役及合并关系，按本版填写 asset_sha256")


def _events(data, doc, links, runs, *, update_baseline=True):
    for tc, key in links.items():
        if key not in data["active"] or tc not in doc["cases"]:
            continue
        row, case = data["active"][key], doc["cases"][tc]
        for bug, fields in case["defects"].items():
            reference = doc["requirement_id"] + "/" + bug
            previous = row["bugs"].get(reference, {})
            if fields.get("sequence", 0) >= previous.get("sequence", 0):
                row["bugs"][reference] = {**previous, **fields}
        row["observations"].update(runs.get(tc, {}))
        if update_baseline and row["source"] == life.source(doc) and doc.get("build"):
            row["baseline"] = doc["build"]


def update(req, state, doc, directory):
    import case_library
    root = req.parents[1].resolve()
    label = life.source(doc)
    warnings = []
    doc = life.public(doc, warnings)
    with store.writer(directory.parents[1]):
        data = store.load(root)
        entry = data["index"]["sources"].get(label)
        cache_path = directory / f"{label}.json"
        if doc.get("withdrawn"):
            # 撤回通知只适用于已知旧版。空工作树也必须替换同源的公共缓存。
            if entry:
                doc["withdrawn_plan"] = entry["plan_sha256"]
            elif cache_path.is_file():
                previous = case_library._read(cache_path)
                if previous.pop("digest", None) == case_library._hash(previous) and life.source(previous) == label:
                    doc["withdrawn_plan"] = previous["plan_sha256"]
        if not doc["cases"] and not entry and not state.get("case_change_review", {}).get("changes"):
            if cache_path.exists():
                case_library._write(cache_path, {**doc, "impact_map": {}})
                warnings.append(f"{label} 已撤回本地缓存，请核对其他副本及已提交历史。")
            state.setdefault("warnings", []).extend(warnings)
            return
        life.withdraw(data, doc, warnings)
        reviewed = doc["stage"] == "test-case-review"
        if reviewed or not entry:
            review = state.get("case_change_review", {}) if reviewed else {}
            changes = review.get("changes", [])
            if review:
                if review["asset_sha256"] != _validation(data, state.get("case_assets", {}), changes):
                    raise ValueError("评审期间项目用例版本发生变化")
                life.retire(data, changes, label)
            links = life.apply(data, doc)
            group = data["index"]["sources"][label]
            group["references"] = _references(root, group)
        else:
            if entry["plan_sha256"] != doc["plan_sha256"]:
                raise ValueError("用例计划已变化，请先重新评审")
            links = entry["assets"]
        if not reviewed:
            _events(data, doc, links, case_resources.observations(req, state))
        refresh(root, data, set(links.values()) if reviewed else ())
        protected = [tc for tc, key in links.items() if key in data["suites"]["defect-regression"]]
        if protected:
            state["regression_cases"] = protected
        else:
            state.pop("regression_cases", None)
        store.save(root, data)
        # 保留 6.0 兼容快照供其他工作树发现。它不决定当前有效版本或历史通过结论。
        cache = deepcopy(doc)
        if cache["impact_map"] and not cache["impact_map"].get("smoke"):
            cache["impact_map"] = {}
        case_library._write(cache_path, cache)
    if warnings:
        state.setdefault("warnings", []).extend(warnings)


def recommend(req, state, git, stage, directory):
    import case_library
    root = req.parents[1].resolve()
    rid = state["requirement_id"]
    data, report = sync(root, directory, exclude=rid)
    if not data["active"]:
        return {"mode": "empty", "groups": [], "warnings": report["warnings"]}
    paths = case_library._change_paths(req, state, git, stage)
    modules = deepcopy(data["modules"])
    for key, module in state.get("impact_map", {}).get("modules", {}).items():
        merged = modules.setdefault(key, {})
        for field in change_scope.LINK_FIELDS:
            merged[field] = sorted(set(merged.get(field, [])) | set(module.get(field, [])))
    direct, touched, unknown = change_scope.affected(modules, paths)
    full = (not paths or unknown or any(change_scope.SYSTEM.search(p) or change_scope.SENSITIVE.search(p)
                                        for p in paths) or any("global" in modules[k].get("risks", []) for k in touched))
    signatures = set(state.get("evidence", {}).get("plan", {}).get("signatures", {}).values())
    groups = {}
    for key, row in sorted(data["active"].items()):
        if row["requirement_id"] == rid:
            continue
        owners = set(row["modules"])
        reasons = ["full"] if full else []
        if row["smoke"]:
            reasons.append("smoke")
        if not owners:
            reasons.append("unmapped")
        if owners & touched:
            reasons.append("direct" if owners & direct else "indirect")
            if row.get("red_lines"):
                reasons.append("red-line")
            if row["bugs"]:
                reasons.append("history")
        if reasons and row["issues"]:
            reasons.append("needs-review")
        if not reasons:
            continue
        label, tc = row["source"], row["id"]
        if label not in groups:
            path = directory / f"{label}.json"
            if path.exists():
                doc = case_library._read(path)
                if (doc.pop("digest", None) != case_library._hash(doc)
                        or life.source(doc) != label
                        or doc["plan_sha256"] != data["index"]["sources"][label]["plan_sha256"]):
                    raise ValueError("用例库摘要不符")
            else:
                path = root / store.ROOT / store.FILES["active"]
            groups[label] = {"source": str(path), "requirement_id": row["requirement_id"],
                             "revision": row["revision"], "selected": {}, "same_steps": [], "asset_ids": {}}
        group = groups[label]
        group["selected"][tc] = reasons
        group["asset_ids"][tc] = key
        if row.get("signature") in signatures:
            group["same_steps"].append(tc)
    return {"mode": "full" if full else "targeted", "basis": "diff" if stage == "verification" else "planned",
            "groups": list(groups.values()), "unknown": unknown, "warnings": report["warnings"],
            "directory": store.ROOT, "counts": data["index"]["counts"],
            "maintenance": {k: row["issues"] for k, row in data["active"].items()
                            if row["issues"] and row["requirement_id"] != rid},
            "retirement_candidates": [k for k, row in data["active"].items() if "check-removal" in row["issues"]],
            "possible_duplicates": data["index"]["possible_duplicates"],
            "instruction": "按 asset_ids 读取 cases/active.json，复核受影响、失效与防回归项。"
                           "绑定原编号更新用例，删除或合并须独立评审。历史执行不能作为本轮通过依据。"}
