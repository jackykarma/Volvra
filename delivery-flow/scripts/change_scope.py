"""同需求、同修订的增量验证。依赖表由质量团队在规划时冻结，执行时只读 Git 提交。"""
import hashlib
import json
import re
from pathlib import PurePosixPath

import capture_pool
import case_store
import evidence_files
import flow_policy
import quality_gates
import quality_state

GUIDE = "docs/design/incremental-delivery.md"
AUTHORS = ("implementation", "fix")
LINK_FIELDS = ("paths", "test_paths", "depends_on", "data", "reads", "writes", "risks")
TEST_FILE = re.compile(r"^(?:tests?|__tests__)/|(?:^|/)src/(?:test|androidTest)/|/__tests__/")
SYSTEM = re.compile(r"(^|/)(?:themes?|navigation|global|common|shared|core|design.system|"
                    r"build\.gradle|package(?:-lock)?\.json|.*\.lock|AndroidManifest\.xml)(?:[./_-]|$)", re.I)
# 独立的 author(s) 表示作者。后缀区分大小写，避免把 AuthOrGuest 或 AUTHORIZATION 当作作者。
AUTHOR_SUFFIX = r"(?-i:ors?(?![a-z])|ORS?(?![a-zA-Z]))"
SENSITIVE = re.compile(rf"permission|privacy|auth(?!{AUTHOR_SUFFIX})|credential|migration|schema|database|"
                       r"repository|payment|billing|session|encrypt|\.sql$|权限|撤权|隐私|迁移|持久化|支付", re.I)


def enabled(state):
    return state.get("delivery_version") == 6


def plan(state, receipt):
    if not enabled(state):
        return
    # 没有可审计的映射也能交付，按完整范围验证。
    mapping = receipt.get("impact_map")
    reset = ("impact_map", "reuse", "qa_anchor", "page_bank", "motion_bank", "delta")
    if mapping is None:
        for key in reset:
            state.pop(key, None)
        return
    if not isinstance(mapping, dict) or set(mapping) - {"smoke", "modules"}:
        raise ValueError("impact_map 只接受 modules 和 smoke")
    modules = mapping.get("modules")
    if not isinstance(modules, dict) or not modules:
        raise ValueError("impact_map.modules 不能为空")
    cases = state["evidence"]["plan"]["cases"]
    valid = {"cases": {c["id"] for c in cases}, "pages": set(state["flags"].get("page_ids", {})),
             "motion": set(state["flags"].get("motion_ids", [])), "depends_on": set(modules)}

    def values(data, key, allowed=None):
        items = data.get(key, [])
        if (not isinstance(items, list) or not all(isinstance(k, str) and k.strip() == k and k for k in items)
                or len(set(items)) != len(items) or (allowed is not None and set(items) - allowed)):
            raise ValueError(f"impact_map 的 {key} 存在无效或重复的项")
        return items

    if not values(mapping, "smoke", valid["cases"]):
        raise ValueError("impact_map.smoke 至少保留一条必测用例")
    for name, module in modules.items():
        if (not name.strip() or not isinstance(module, dict)
                or module.keys() - (valid.keys() | set(LINK_FIELDS))):
            raise ValueError(f"impact_map 模块无效 {name}")
        for key in (*valid, "risks", "data", "reads", "writes"):
            values(module, key, valid.get(key))
        paths = values(module, "paths")
        tests = values(module, "test_paths")
        if not paths or any(not PurePosixPath(p).parts or p.startswith("/") or ".." in PurePosixPath(p).parts
                            or any(c in p for c in "\\*?[]:") or str(PurePosixPath(p)) != p.removesuffix("/")
                            for p in paths + tests):
            raise ValueError(f"{name} 的 paths 必须是相对文件路径或以 / 结尾的目录")
        if tests and (not module.get("cases") or any(
                p.endswith("/") or not TEST_FILE.search(p) for p in tests)):
            raise ValueError(f"{name} 的 test_paths 须逐一列出测试目录内的文件，并关联用例")
    for key in reset:
        state.pop(key, None)
    state["impact_map"] = mapping


def changed(git, base, head):
    if not base or not head or not hasattr(git, "changed_files"):
        return None
    return git.changed_files(base, head)


def change_paths(req, state, git, stage):
    """规划期取预计路径，验证期只用已提交的差异。"""
    if stage == "verification":
        return changed(git, state.get("delivery_base"), state.get("build_commit")) or []
    path = req / "context/test-planning.scope.json"
    if not path.exists():
        return []
    paths = case_store.read_json(path).get("paths", [])
    return paths if isinstance(paths, list) and all(isinstance(p, str) and p for p in paths) else []


def _owners(modules, path):
    production = {name for name, mod in modules.items() if any(
        path == p or (p.endswith("/") and path.startswith(p)) for p in mod["paths"])}
    tests = {name for name, mod in modules.items() if path in mod.get("test_paths", [])}
    return production, tests


def sensitive(modules, path):
    """只对独立测试文件名中的 Session 消除歧义，目录和其他敏感词仍按原规则核查。"""
    match = SENSITIVE.search(path)
    if not match:
        return False
    if (match[0].lower() != "session" or match.start() < path.rfind("/") or SENSITIVE.search(path, match.end())
            or not modules or not TEST_FILE.search(path) or SYSTEM.search(path)):
        return True
    production, tests = _owners(modules, path)
    return bool(production) or len(tests) != 1


def protected_paths(modules, paths):
    return any(SYSTEM.search(p) or sensitive(modules, p) for p in paths)


def affected(modules, paths, *, roots=()):
    """从生产改动沿调用方和写入影响传播。独立测试文件只触发其所有归属模块的复核。"""
    direct, tests, unknown = set(), set(), []
    for path in paths:
        matches, owners = _owners(modules, path)
        if not matches and not owners:
            unknown.append(path)
        direct.update(matches)
        tests.update(owners)
    touched = direct.union(roots)
    while True:
        # 旧 data 未区分读写，保留双向传播。写入也会影响竞争写入方。
        writes = {item for name in touched for key in ("data", "writes") for item in modules[name].get(key, [])}
        more = {name for name, mod in modules.items() if touched.intersection(mod.get("depends_on", []))
                or any(writes.intersection(mod.get(key, [])) for key in ("data", "writes", "reads"))}
        if more <= touched:
            return direct | tests, touched | tests, unknown
        touched.update(more)


LEVELS = ("small", "local", "cross-module", "high-risk", "system")


def observed(paths, *, unknown=False, risk=False, shared=False, impact_modules=None):
    """派发、升档检查和回执使用相同的实际影响下限。"""
    common = re.compile(r"(^|/)shared/", re.I)
    if unknown or any(SYSTEM.search(p) and not common.search(p) for p in paths):
        return "system", "出现全局组件或无法归属的实际改动"
    if risk or any(sensitive(impact_modules, p) for p in paths):
        return "high-risk", "发现红线、并发或敏感路径"
    if shared or any(common.search(p) for p in paths):
        return "cross-module", "调查或提交涉及共享模块"
    return None, None


def classify(state, paths=None):
    flags = state["flags"]
    modules = state.get("impact_map", {}).get("modules", {})
    paths = paths or []
    _, touched, unknown = affected(modules, paths)
    risky = [p for p in paths if sensitive(modules, p)]
    unmapped_tests = [p for p in unknown if TEST_FILE.search(p)]
    high = [name for name in sorted(touched) if modules[name].get("risks")]
    inputs = state.get("scope_inputs", {})
    if route := state.get("routing"):
        # Bug 的影响范围用于安排检查，保持 routing.level 为空。技术方案等级不决定需求范围。
        known = {row["source"] for row in route["basis"] if row["origin"] == "project"}
        unknown = sorted(set(unknown) - known)
        scope, _ = observed(paths, impact_modules=modules,
                            unknown=unknown or any("global" in modules[m].get("risks", []) for m in touched),
                            risk=high or inputs.get("red_lines") or flags.get("red_line_checks")
                            or state.get("engineering", {}).get("concurrency"),
                            shared=len(touched | set(route["modules"])) > 1)
        level = max(scope or "small", route["impact_level"], key=LEVELS.index)
    elif any("global" in modules[m].get("risks", []) for m in touched):
        level = "system"
    elif (risky or high or inputs.get("red_lines") or flags.get("red_line_checks")
          or state.get("engineering", {}).get("concurrency")):
        level = "high-risk"
    elif any(SYSTEM.search(p) for p in paths) or unknown or (not paths and len(flags.get("page_ids", {})) >= 20):
        level = "system"
    elif len(touched) > 1 or (not paths and (len(modules) > 1 or flags.get("tech_grade") in ("standard", "full"))):
        level = "cross-module"
    elif (flags.get("tech_grade") == "light" or flags.get("tech_grade") is None
          and inputs.get("clauses") == 1 and flags.get("existing_code")) and len(flags.get("page_ids", {})) <= 1:
        level = "small"
    else:
        level = "local"
    return {"level": level, "sensitive": risky, "risk_modules": high, "unknown": unknown,
            "unmapped_tests": unmapped_tests,
            "policy": {"small": "focused", "local": "feature", "cross-module": "dependencies",
                       "high-risk": "independent-risk-review", "system": "full"}[level]}


def calculate(state, git, base, head, *, tdd=None):
    mapping = state.get("impact_map", {})
    paths = changed(git, base, head)
    modules = mapping.get("modules", {})
    direct, touched, unknown = affected(modules, paths or [])
    reasons = []
    if not modules:
        reasons.append("尚无已评审的依赖表")
    if not paths:
        reasons.append("没有可核对的增量")
    if unknown:
        reasons.append("存在未归属的文件")
    if protected_paths(modules, paths or []):
        reasons.append("全局组件、工程配置或敏感路径发生变化")
    if any("global" in modules[m].get("risks", []) for m in touched):
        reasons.append("变更涉及全局模块")
    integrations = _integration_retests(state, touched, set(paths or []), head, tdd)
    safe_cases, safe_pages, safe_motion = _unaffected(state, touched, reasons, integrations=integrations)
    return {"base": base, "build": head, "revision": state["revision"],
            "direct": sorted(direct), "indirect": sorted(touched - direct), "full_reasons": reasons,
            **({"integrations": sorted(integrations)} if integrations else {}),
            "pages": sorted(safe_pages), "motion": sorted(safe_motion), "cases": sorted(safe_cases)}


def _trace_changes(state, paths, head, tdd):
    """历史记录按真实文件匹配。正式回执先在候选状态算影响，通过工程门禁才会持久化。"""
    for row in state["engineering"].get("trend", []):
        if row.get("revision") == state["revision"]:
            for item in row.get("tdd", []):
                if (head and row.get("commit") == head) or paths.intersection(item.get("paths", [])):
                    yield item
    if isinstance(tdd, list):
        yield from (item for item in tdd if isinstance(item, dict))


def _integration_retests(state, touched, paths, head, tdd):
    """合并工程测试与质量用例关联。任一参与切片变化，都要重测相应组合路径。"""
    plan = state.get("engineering", {}).get("slice_plan")
    if not plan or not plan["integrations"]:
        return set()
    cases = state["evidence"]["plan"]["cases"]
    modules = state.get("impact_map", {}).get("modules", {})
    if any(not modules[name].get("cases") for name in touched):
        return {item["id"] for item in plan["integrations"]}
    changed = {key for name in touched for key in modules[name]["cases"]}
    refs = {ref for case in cases if case["id"] in changed for ref in case["clauses"]}
    slices, links = set(), set()
    for test in _trace_changes(state, paths, head, tdd):
        if isinstance(test.get("slice"), str):
            slices.add(test["slice"])
        for field, target in (("clauses", refs), ("integrations", links)):
            if isinstance(test.get(field), list):
                target.update(v for v in test[field] if isinstance(v, str))
    slices.update(row["id"] for row in plan["slices"] if refs.intersection(row["owns"] + row["protects"]))
    return {item["id"] for item in plan["integrations"]
            if item["id"] in links or slices.intersection(item["slices"])}


def _required_cases(state, *, cross_build, integrations=()):
    """复用筛选和派发说明共用必测规则。同构建重评可保留有效的必验条款实测。"""
    qa = state.get("quality", {})
    groups = {
        "冒烟": set(state.get("impact_map", {}).get("smoke", [])),
        "防回归": set(state.get("regression_cases", [])),
        "用例争议": set(qa.get("exceptions", {})),
        "未关闭缺陷": {key for bug in qa.get("defects", {}).values() if bug["status"] != "closed"
                       for key in bug.get("cases", [])},
    }
    mandatory = {k for k, v in state.get("entry_criteria", {}).items() if v["blocking"]}
    for case in state["evidence"]["plan"]["cases"]:
        key = case["id"]
        for label, active in (("P0", case.get("priority") == "P0"), ("红线", case.get("red_lines")),
                              ("技术决策", case.get("decisions")), ("性能", "performance" in case),
                              ("跨片联测", cross_build and case.get("integration") in integrations),
                              ("必验条款", cross_build and mandatory.intersection(case.get("clauses", ()))),
                              ("测试限制", flow_policy.restriction(state, key))):
            if active:
                groups.setdefault(label, set()).add(key)
    return groups


def _unaffected(state, touched, reasons, *, candidates=None, integrations=()):
    mapping = state.get("impact_map", {})
    modules = mapping.get("modules", {})
    cases = state["evidence"]["plan"]["cases"]
    pages = set(state["flags"].get("page_ids", {}))
    motion = set(state["flags"].get("motion_ids", []))
    critical = {m for m, item in modules.items() if item.get("risks")}

    def excluded(key, all_items):
        known = {v for item in modules.values() for v in item.get(key, [])}
        changed_items = {v for m in touched | critical for v in modules[m].get(key, [])}
        return set() if reasons else (all_items & known) - changed_items

    safe_pages = excluded("pages", pages)
    safe_motion = excluded("motion", motion)
    safe_cases = excluded("cases", {c["id"] for c in cases})
    if candidates is not None:
        safe_cases.intersection_update(candidates)
    required = _required_cases(state, cross_build=candidates is None, integrations=integrations)
    safe_cases.difference_update(*required.values())
    qa = state.get("quality", {})
    safe_pages.difference_update(f["page"] for f in qa.get("page_findings", {}).values()
                                 if not f.get("verified_build"))
    # 同一入口或动效的任一关联用例变化，整组重新核对。
    while True:
        size = len(safe_cases) + len(safe_pages) + len(safe_motion)
        for c in cases:
            if (c["id"] not in safe_cases or c.get("page_id") and c["page_id"] not in safe_pages
                    or set(c.get("motion_ids", [])) - safe_motion):
                safe_cases.discard(c["id"])
                safe_pages.discard(c.get("page_id"))
                safe_motion.difference_update(c.get("motion_ids", []))
        if size == len(safe_cases) + len(safe_pages) + len(safe_motion):
            break
    return safe_cases, safe_pages, safe_motion


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()


def remember(state, evidence):
    if not enabled(state):
        return
    # 正式验证已核对本轮全部原件。每条通过项指回真实执行，不能把中间构建当成实测来源。
    runs = {r["files"][-1]["path"]: r for r in evidence["runs"]}
    passed = {c["id"]: c["latest"] for c in evidence["cases"]
              if c["status"] == "passed" and (c["attempts"] or c.get("inherited_from"))}
    state["qa_anchor"] = {"build": state["build_commit"], "revision": state["revision"],
                          "plan": state["evidence"]["plan"]["sha256"],
                          "passed": passed,
                          "sources": {k: runs[path]["build"] for k, path in passed.items()},
                          "signatures": {k: runs[path].get("capture_signature") for k, path in passed.items()}}


def replan_candidates(state, recheck):
    """只允许隔离评审明确界定的局部重测。环境或依赖不明时保留完整验证。"""
    anchor = recheck.pop("anchor", {})
    definitions = recheck.pop("definitions", {})
    review = recheck.get("case_retest")
    plan = state["evidence"]["plan"]
    mapping = state.get("impact_map")
    build = state["build_commit"]
    if (not enabled(state) or not review or not mapping or digest(mapping) != recheck.get("impact_sha256")
            or anchor.get("build") != build or anchor.get("revision") != state["revision"]
            or anchor.get("plan") != recheck["previous_plan"]
            or {c["id"] for c in plan["cases"]} != definitions.keys()):
        return {}
    excluded = set(review["affected"]) | quality_state.retest_cases(state)
    previous = recheck["signatures"]
    current = plan.get("signatures", {})
    keep = set()
    for case in plan["cases"]:
        key = case["id"]
        if (key in excluded or digest(case) != definitions[key]
                or key not in anchor["passed"] or anchor["sources"].get(key) != build
                or not anchor["signatures"].get(key)):
            continue
        if plan["sha256"] == anchor["plan"] or (previous.get(key) and previous[key] == current.get(key)):
            keep.add(key)
    keep, _, _ = _unaffected(state, set(), [], candidates=keep)
    return {"build": build, "revision": state["revision"], "source": build,
            "cases": sorted(keep), "plan": plan["sha256"], "sources": {k: build for k in keep},
            "signatures": {k: anchor["signatures"][k] for k in keep},
            "proofs": {k: anchor["passed"][k] for k in keep}}


def reuse_cases(state, git, head, *, delta=None):
    anchor = state.get("qa_anchor")
    if (not anchor or anchor["revision"] != state["revision"]
            or anchor["plan"] != state["evidence"]["plan"]["sha256"]):
        return {}
    base = state["build_commit"]
    delta = delta or calculate(state, git, base, head)
    keep = set(delta["cases"]) & anchor["passed"].keys()
    keep -= quality_state.retest_cases(state)
    if base != anchor["build"]:
        # 工程评审可能连续打回，上一候选已失效的记录不能因为净差异缩小而恢复。
        prior = inherited(state)
        keep = {k for k in keep if prior.get(k) == anchor["passed"][k]}
    # 旧版只有一个实测来源。多轮复验按原提交分组，每组只核对一次祖先关系和累计差异。
    sources = {k: anchor.get("sources", {}).get(k, anchor["build"]) for k in keep}
    historical_links = set()
    for source in set(sources.values()) - {base}:
        total = calculate(state, git, source, head)
        safe = set(total["cases"])
        if total.get("integrations"):
            historical_links.update(c["integration"] for c in state["evidence"]["plan"]["cases"]
                                    if sources.get(c["id"]) == source and c.get("integration") in total["integrations"])
        keep -= {k for k in keep if sources[k] == source and k not in safe}
    cases = sorted(keep)
    return {"build": head, "revision": state["revision"], "source": anchor["build"],
            "cases": cases, "plan": anchor["plan"], "sources": {k: sources[k] for k in cases},
            **({"integrations": sorted(historical_links)} if historical_links else {}),
            "signatures": {k: anchor["signatures"].get(k) for k in cases},
            "proofs": {k: anchor["passed"][k] for k in cases}}


def source_build(state, case):
    reuse = state["reuse"]
    return reuse.get("sources", {}).get(case, reuse.get("source"))


def inherited(state, req=None, *, verify=True):
    reuse = state.get("reuse", {})
    if (not enabled(state) or not reuse or reuse["revision"] != state["revision"]
            or reuse["build"] != state.get("build_commit")
            or reuse["plan"] != state["evidence"]["plan"]["sha256"]):
        return {}
    excluded = quality_state.retest_cases(state) | recorded_cases(state).keys()
    excluded.update(state.get("quality", {}).get("exceptions", {}))
    excluded.update(state.get("regression_cases", []))
    if req and verify:
        cache = {}
        try:
            path = evidence_files.local(req, "flow/capture.json")
            config = capture_pool.load(path) if path.exists() else {}
        except (OSError, ValueError):
            # 无法核对条件时撤销继承，schedule 会说明配置错误，其他专项仍可继续。
            return {}
        for key in reuse["proofs"].keys() - excluded:
            try:
                current = capture_pool.signature(req.parents[1], config, key, cache)
            except (OSError, ValueError):
                current = None
            if not current or current != reuse.get("signatures", {}).get(key):
                excluded.add(key)
    candidates = {k for k in reuse["proofs"].keys() - excluded if not flow_policy.restriction(state, k)}
    if len(candidates) < len(reuse["proofs"]):
        # 签名或用户限制变化后再次检查同一入口及共享动效，不能保留关联项的旧结论。
        candidates, _, _ = _unaffected(state, set(), [], candidates=candidates)
    return {k: v for k, v in reuse["proofs"].items() if k in candidates}


def _latest_checks(state):
    return {row["module"]: row for row in state.get("module_checks", []) if row["revision"] == state["revision"]}


def _open_failures(state):
    """按追加顺序编号，旧记录无需迁移。同一模块再次失败不能覆盖先前的反例。"""
    failures = {}
    for index, row in enumerate(state.get("module_checks", []), 1):
        if row["revision"] != state["revision"]:
            continue
        if row["verdict"] == "pass":
            failures.pop(row["module"], None)
        else:
            failures.setdefault(row["module"], {})[f"MC-{index}"] = row
    return failures


def module_work(state, git, head):
    base = state.get("build_commit") or state.get("delivery_base")
    paths = changed(git, base, head)
    result = classify(state, paths)
    modules = state.get("impact_map", {}).get("modules", {})
    direct, touched, unknown = affected(modules, paths or [])
    # 有红线时未归属变更也要独立检查。首次范围以技术方案和本次实际变更共同决定。
    high = set(result["risk_modules"])
    # 失败后即使撤回整片改动，仍须独立确认。通过后再改同一模块也须重新核对。
    high.update(_open_failures(state))
    high.update(row["module"] for row in state.get("module_checks", [])
                if row["module"] in touched and row["revision"] == state["revision"] and row["verdict"] == "fail")
    if base and paths is None and hasattr(git, "changed_files"):
        high.add("@unmapped")
        result.update(level="system", policy="full")
    for item in result["sensitive"]:
        high.update(affected(modules, [item])[0] or {"@unmapped"})
    if state["flags"].get("red_line_checks") or state.get("engineering", {}).get("concurrency"):
        high.update(touched)
        if unknown:
            high.add("@unmapped")
    result.update(modules=sorted(touched), checks=sorted(high),
                  changed=paths, direct=sorted(direct), base=base, build=head)
    return result


def _valid_modules(modules, paths):
    """同一评审提交后的差异只需追踪一次。未归属检查始终绑定原提交。"""
    if paths is None or protected_paths(modules, paths):
        return set()
    _, touched, unknown = affected(modules, paths)
    if unknown or any("global" in modules[m].get("risks", []) for m in touched):
        return set()
    return modules.keys() - touched - {"@unmapped"}


def _still_valid(modules, name, paths):
    return name in _valid_modules(modules, paths)


def _pending_repairs(modules, git, head, failures, targets):
    """逐条从失败提交核对相关差异。同一提交只读一次，派发和接收回执共用此规则。"""
    waiting = set()
    for key, row in failures.items():
        base = row["commit"]
        if base not in targets:
            paths = changed(git, base, head) if base != head else []
            _, touched, unknown = affected(modules, paths or [])
            if unknown:
                touched.add("@unmapped")
            targets[base] = touched
        if row["module"] not in targets[base]:
            waiting.add(key)
    return waiting


def _issue_id(row):
    value = row.get("issue_id")
    if isinstance(value, str) and value and not any(c.isspace() for c in value):
        return value
    return None


def _required_resolutions(state, failures):
    strict = state.get("engineering", {}).get("review_evidence_version") == 1
    return [key for key, row in failures.items() if strict or _issue_id(row)]


def _validate_resolutions(state, data, git, modules):
    if data["verdict"] == "fail":
        if "resolved" in data:
            raise ValueError("失败记录不能用 resolved 关闭反例")
        return
    failures = _open_failures(state).get(data["module"], {})
    if _pending_repairs(modules, git, data["commit"], failures, {}):
        raise ValueError("反例未解决，请提交相关模块的修复后重新检查")
    required = _required_resolutions(state, failures)
    resolved = data.get("resolved", {})
    if (not isinstance(resolved, dict) or set(resolved) != set(required)
            or not all(quality_gates.checked(value) for value in resolved.values())):
        raise ValueError(f"resolved 须按本模块的失败检查编号逐项填写实测结果：{required}")


def checkpoint(req, state, data, git, head):
    """工程分片提交后先由隔离评审者核实；未通过的模块不能沿用旧通过记录。"""
    if not enabled(state) or state["stage"] not in AUTHORS or state["status"] != "running":
        raise ValueError("只在 6.0 的开发或修复期间提交模块检查")
    if (not isinstance(data, dict) or not head or not isinstance(data.get("commit"), str)
            or not re.fullmatch("[0-9a-f]{40}", data["commit"]) or data.get("isolation") != "isolated"):
        raise ValueError("模块独立检查须绑定完整提交并使用隔离会话")
    reviewed, name = data["commit"], data.get("module")
    if not isinstance(name, str):
        raise ValueError("请填写评审模块")
    modules = state.get("impact_map", {}).get("modules", {})
    work = module_work(state, git, reviewed)
    if reviewed != head and (not work["changed"] or not _still_valid(modules, name, changed(git, reviewed, head))):
        raise ValueError("评审提交之后存在相关变化或无法确认范围，请按最新提交重新核对")
    if name not in work["modules"] + work["checks"]:
        raise ValueError("请按当前变更派发的模块登记检查")
    if data.get("verdict") not in ("pass", "fail") or any(
            not isinstance(data.get(key), str) or not data[key].strip()
            for key in ("executor", "author", "test", "counterexample", "observation")):
        raise ValueError("请记录模块作者、独立检查人、测试、反例、实测结果和判定")
    if "issue_id" in data and (data["verdict"] != "fail" or not _issue_id(data)):
        raise ValueError("仅失败记录可填写 issue_id，须为不含空白的非空编号")
    if data["verdict"] == "pass" and state.get("path_checks_version") == 1:
        if not quality_gates.checked(data["observation"]):
            raise ValueError("分片评审通过须写明反例的实测结果")
    eng = state["engineering"]
    data = {**data, "executor": data["executor"].strip(), "author": data["author"].strip()}
    if data["executor"] in [data["author"], *eng["authors"], *eng["designers"],
                            *(row["executor"] for row in eng["reviews"])]:
        raise ValueError("模块评审与设计或实现人员必须隔离")
    _validate_resolutions(state, data, git, modules)
    state.setdefault("module_checks", []).append({**data, "revision": state["revision"]})


def outstanding(state, git, work, author=None):
    missing = []
    modules = state.get("impact_map", {}).get("modules", {})
    latest, valid = _latest_checks(state), {}
    for name in work["checks"]:
        row = latest.get(name)
        if not row or row["verdict"] != "pass" or row["executor"] == author:
            missing.append(name)
            continue
        if row["commit"] != work["build"]:
            base = row["commit"]
            if base not in valid:
                valid[base] = _valid_modules(modules, changed(git, base, work["build"]))
            if name not in valid[base]:
                missing.append(name)
    return missing


def _check_queue(state, git, work):
    """只合并明确同源的修复，模块反例、提交差异和通过判定仍逐项核对。"""
    modules = state.get("impact_map", {}).get("modules", {})
    pending, failures = outstanding(state, git, work), _open_failures(state)
    groups, targets, required, waiting = {}, {}, {}, set()
    for name in pending:
        if name not in failures:
            continue
        if ids := _required_resolutions(state, failures[name]):
            required[name] = ids
        repairs = _pending_repairs(modules, git, work["build"], failures[name], targets)
        if repairs:
            waiting.add(name)
        for check_id, row in failures[name].items():
            issue = _issue_id(row)
            key = (issue, None if issue else check_id)
            group = groups.setdefault(key, {"issue_id": issue, "modules": [], "evidence": [], "repair": []})
            if name not in group["modules"]:
                group["modules"].append(name)
            if check_id in repairs and name not in group["repair"]:
                group["repair"].append(name)
            evidence = {k: row[k] for k in ("module", "commit", "executor", "test", "counterexample", "observation")
                        if k in row}
            group["evidence"].append({"check_id": check_id, **evidence})
    for group in groups.values():
        group["recheck"] = [m for m in group["modules"] if m not in waiting]
        group["waiting"] = [m for m in group["modules"] if m in waiting and m not in group["repair"]]
    return {"pending_checks": pending, "ready_checks": [m for m in pending if m not in waiting],
            "required_resolutions": required, "issue_groups": list(groups.values())}


def prepare_author(state, git, head, *, tdd=None):
    """仅在候选副本或只读预览中调用。每次换版丢弃受影响的历史结论。"""
    work = module_work(state, git, head)
    delta = calculate(state, git, state.get("build_commit"), head, tdd=tdd)
    state["delta"] = delta
    state["reuse"] = reuse_cases(state, git, head, delta=delta)
    for stage, bank in state.get("page_bank", {}).items():
        for page in list(bank):
            if page not in delta["pages"]:
                del bank[page]
    for bank in state.get("motion_bank", {}).values():
        for key in list(bank):
            if key not in delta["motion"]:
                del bank[key]
    bases = {work["base"]: work["changed"]}
    for name, base in (("requirement", state.get("delivery_base")),
                       ("qa", state.get("qa_anchor", {}).get("build"))):
        if base:
            if base not in bases:
                bases[base] = changed(git, base, head)
            work[name + "_base"] = base
            work[name + "_changed"] = bases[base]
    state["delivery_risk"] = work
    return work


def validate(state, git, receipt):
    if not enabled(state) or receipt["verdict"] != "pass":
        return
    stage = state["stage"]
    executor = str(receipt.get("executor", "")).strip()
    if stage == "test-case-review":
        quality_gates.check_api_cases(state, state["evidence"]["plan"]["cases"])
        if state.get("impact_map") and receipt.get("impact_sha256") != digest(state["impact_map"]):
            raise ValueError("独立评审须确认当前模块依赖和冒烟集，填写 impact_sha256")
    elif stage in AUTHORS:
        head = receipt["commit"]
        work = prepare_author(state, git, head, tdd=receipt.get("tdd"))
        test_paths = {p for mod in state.get("impact_map", {}).get("modules", {}).values()
                      for p in mod.get("test_paths", [])}
        if ((stage == "implementation" or state["flags"].get("bug")) and state.get("path_checks_version") == 1
                and not state.get("build_commit") and hasattr(git, "changed_files")
                and not any(path not in test_paths and not path.startswith(("workspace/", ".volvra/"))
                            for path in work["changed"] or [])):
            raise ValueError("首版相对需求基线没有实现差异或无法验证提交关系，请核对实现提交")
        if any(r["executor"] == executor for r in state.get("module_checks", [])):
            raise ValueError("分片检查人不能代改实现")
        if missing := outstanding(state, git, work, executor):
            raise ValueError(f"以下高风险模块缺少当前变更的独立反例检查，请先提交 module-check：{missing}")
    elif stage == "engineering-review" and any(
            r["executor"] == executor for r in state.get("module_checks", [])):
        raise ValueError("整版工程复验须独立于分片检查")


def mapping_review(state, req):
    """在评审前暴露可能导致整版复验的映射，预测路径不能替代提交差异。"""
    modules = state["impact_map"]["modules"]
    pages = set(state["flags"].get("page_ids", {}))
    safe_cases, safe_pages, safe_motion = _unaffected(state, set(), [])
    preview = {
        "reuse_ceiling": {"cases": len(safe_cases), "pages": len(safe_pages), "motion": len(safe_motion)},
        "all_pages": sorted(name for name, mod in modules.items()
                            if len(pages) > 1 and pages <= set(mod.get("pages", []))),
        "undirected_data": sorted({key for mod in modules.values() for key in mod.get("data", [])}),
    }
    try:
        paths = change_paths(req, state, None, "test-planning") if req else []
    except (ValueError, OSError, AttributeError):
        paths = []
    if not paths:
        preview["scope_missing"] = True
    scripts = {p for asset in state.get("case_assets", {}).values()
               if not asset.get("restricted") for p in asset.get("scripts", [])}
    _, _, missing = affected(modules, sorted(set(paths) | scripts))
    preview["unmapped"] = missing
    preview["unmapped_tests"] = [p for p in missing if TEST_FILE.search(p)]
    return preview


def _verification_reasons(state, pending):
    """仅向 QA 解释本轮派发。必测或原件失效不扩大工程评审的 Git 差异范围。"""
    delta = state.get("delta", {})
    modules = state.get("impact_map", {}).get("modules", {})
    reuse = state.get("reuse", {})
    links = set(delta.get("integrations", ())) | set(reuse.get("integrations", ()))
    groups = _required_cases(state, cross_build=reuse.get("source") != state["build_commit"], integrations=links)

    def cases_of(names):
        return {key for name in names for key in modules.get(name, {}).get("cases", [])}

    groups["直接改动"] = cases_of(delta.get("direct", []))
    groups["依赖或共享数据"] = cases_of(delta.get("indirect", []))
    groups["高风险模块"] = cases_of(m for m in modules if modules[m].get("risks"))
    groups["未归属用例"] = pending - cases_of(modules)
    groups["待核实发现"] = quality_state.retest_cases(state) - groups["未关闭缺陷"]
    full = delta.get("full_reasons", [])
    candidates = set(delta.get("cases", []))
    prior = state.get("qa_anchor", {}).get("passed", {})
    reasons = {}
    for key in sorted(pending):
        labels = [label for label, ids in groups.items() if key in ids]
        if full:
            labels.extend(full)
        elif not labels:
            if delta and key not in candidates:
                labels.append("关联页面或动效须重验")
            elif key in reuse.get("proofs", {}) or key in prior:
                labels.append("证据失效")
            else:
                labels.append("无可沿用的通过记录")
        reasons[key] = labels
    if not full and len(pending) == len(state["evidence"]["plan"]["cases"]):
        full = sorted({label for labels in reasons.values() for label in labels})
    return {"case_reasons": reasons, "full_reasons": full}


def dispatch(state, action, git, req=None):
    if not enabled(state):
        return
    stage = state["stage"]
    plan_data = state.get("evidence", {}).get("plan", {})
    paths = state.get("delivery_risk", {}).get("changed")
    info = {"guide": GUIDE, **classify(state, paths)}
    action["delivery"] = info
    if stage == "tech-design":
        info["recommended_grade"] = {"small": "light", "local": "standard", "cross-module": "standard",
                                     "high-risk": "full", "system": "full"}[info["level"]]
    if stage == "test-planning":
        info["mapping_field"] = "impact_map"
    if stage == "test-case-review" and state.get("impact_map"):
        info.update(impact_sha256=digest(state["impact_map"]), impact_map=state["impact_map"],
                    mapping_review=mapping_review(state, req))
    if stage == "test-case-review" and state.get("case_change_review"):
        info["asset_review"] = state["case_change_review"]
    if stage in AUTHORS and plan_data:
        head = git.head_commit()
        if head and head != (state.get("build_commit") or state.get("delivery_base")):
            work = prepare_author(state, git, head)
            info.update(work, **_check_queue(state, git, work),
                        delta={k: v for k, v in state["delta"].items() if k not in ("cases", "integrations")})
        else:
            # 改完才知道最终差异。不能把未变更的 HEAD 当成可继承的结论。
            state.pop("page_bank", None)
            state.pop("motion_bank", None)
            info["refresh_after_commit"] = True
        info["modules"] = {k: {f: v for f, v in m.items() if f not in ("cases",)}
                           for k, m in state.get("impact_map", {}).get("modules", {}).items()}
    if stage == "verification" and plan_data:
        paused = quality_state.paused_cases(state)
        recorded = recorded_cases(state)
        reuse = {k: v for k, v in inherited(state, req).items() if k not in recorded}
        info["inherit"] = {k: source_build(state, k) for k in reuse}
        smoke = set(state.get("impact_map", {}).get("smoke", []))
        queue = {key: [] for key in ("smoke", "risk", "feature", "regression")}
        for c in plan_data["cases"]:
            key = c["id"]
            if key not in reuse and key not in paused and key not in recorded:
                group = ("smoke" if key in smoke else "risk" if c.get("red_lines") or c.get("priority") == "P0"
                         else "feature" if c.get("page_id") or c.get("motion_ids") else "regression")
                queue[group].append(key)
        info["test_batches"] = queue
        info["verification_scope"] = {
            "planned": len(plan_data["cases"]), "recorded": len(recorded),
            "inherited": len(reuse), "pending": sum(map(len, queue.values())),
            "p0": sum(c.get("priority") == "P0" for c in plan_data["cases"]),
            **_verification_reasons(state, {key for batch in queue.values() for key in batch}),
        }


def recorded_cases(state):
    return {key: (rel, checksum) for key, rel, checksum in evidence_files.current_runs(state)}


def recovery(req, state, action, *, snapshot=None):
    """调度者只自动补正可逆步骤。保留失败，不重放写入、不跨越人工暂停。"""
    if action["action"] != "run-stage" or action.get("knowledge_alert"):
        return
    steps = list(action.get("progress", {}).get("runtime", {}).get("recovery", []))
    if steps and state.get("mode") == "auto":
        action["recovery_steps"] = steps
    if state["stage"] != "verification" or "quality" not in action or "test_batches" not in action["delivery"]:
        return
    quality = action["quality"]
    live = quality.get("live", {})
    actions, results, failures = {}, {}, {}
    for case, rel, checksum in evidence_files.current_runs(state):
        if case in results and results[case] is None:
            continue
        try:
            if snapshot is not None and rel in snapshot:
                result = snapshot[rel]
            else:
                raw = evidence_files.local(req, f"{evidence_files.ROOT}/{rel}").read_bytes()
                result = json.loads(raw) if hashlib.sha256(raw).hexdigest() == checksum else None
            if not isinstance(result, dict) or not result.get("status"):
                raise ValueError("原件变化")
        except (ValueError, OSError):
            actions[case] = {"kind": "restore", "action": "核对原始记录，勿执行产品操作"}
            results[case] = None
            continue
        if result["status"] == "failed":
            failures[case] = result
        results[case] = failures.get(case, result)
    # 已登记的缺口只在条件恢复后重回取证队列。归档仍保留原判定，直到本轮有新的实测。
    queue = action.get("retests", {})
    if ready := queue.get("ready"):
        delivery = action["delivery"]
        delivery["test_batches"]["retest"] = list(ready)
        delivery["verification_scope"]["retest"] = len(ready)
        for case in ready:
            delivery["verification_scope"]["case_reasons"][case] = ["取证条件恢复，补测缺口"]
            results.pop(case, None)
    # 只登记了缺口、尚未发出操作的用例没有试跑结果，不能用来拦住独立用例。
    for case in queue.get("waiting", {}):
        result = results.get(case)
        if (result and result["status"] == "unverified"
                and (queue.get("conditions", {}).get(case) in ("physical", "emulator", "device", "resources")
                     or result.get("source") == "import" and result.get("files") == [])):
            del results[case]
    # 后续空登记不能抹去已经发出操作的中断现场，按原件决定哪些共享环境仍须等待。
    for case, rel in queue.get("prior_operations", {}).items():
        if snapshot and snapshot.get(rel):
            results[case] = snapshot[rel]
    for case, result in results.items():
        recovery = result and result.get("recovery")
        if recovery and case not in live.get("paused_cases", []) and recovery["kind"] != "policy":
            actions[case] = recovery
    capture_pool.schedule(req, state, action, results)
    if actions:
        quality["recovery_queue"] = actions
