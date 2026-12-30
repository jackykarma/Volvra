"""按断言和取证条件建议测试层。工程原件只供 QA 复核，不生成 QA 执行记录。"""
import re
from collections import defaultdict

import change_scope
import flow_policy
import quality_state
import tdd_records
from quality_gates import checked


LAYERS = ("unit", "integration", "ui", "device")
SCREEN = {"ui", "interaction", "motion", "complex", "reproduction"}


def enabled(state):
    return state.get("engineering", {}).get("efficiency_version") == 1


def declaration(case, body, layers):
    labels = re.findall(r"^-[ \t]*测试层[：:][ \t]*(.*)$", body, re.M)
    if labels:
        if len(labels) != 1 or labels[0].strip() not in LAYERS:
            raise ValueError(f"{case} 只可填写一行测试层，取值为 {', '.join(LAYERS)}")
        layers[case] = labels[0].strip()


def _protected(state):
    """冒烟、必验条款、争议、红线等沿用增量验证的必测口径。"""
    groups = change_scope._required_cases(state, cross_build=True)
    protected = quality_state.retest_cases(state).union(*groups.values())
    for module in state.get("impact_map", {}).get("modules", {}).values():
        if module.get("risks"):
            protected.update(module.get("cases", []))
    return protected


def summary(state):
    plan = state.get("evidence", {}).get("plan", {})
    groups = {layer: [] for layer in LAYERS}
    combinations = {"unit": [], "integration": []}
    gaps, downshift, physical, deferred = {}, {}, [], []
    protected = _protected(state) if plan.get("cases") else set()
    for case in plan.get("cases", []):
        key, tags = case["id"], set(case["tags"])
        selected = plan.get("layers", {}).get(key)
        environment = case.get("performance", {}).get("environment")
        restriction = flow_policy.restriction(state, key)
        if restriction == "defer":
            deferred.append(key)
        if restriction == "physical-only" or environment == "physical":
            physical.append(key)
        if "device" in tags or restriction == "physical-only" or environment in ("physical", "emulator"):
            layer = "device"
        elif tags & SCREEN:
            layer = "ui"
        elif "api" in tags or case.get("integration") or key in protected:
            layer = "integration"
        else:
            layer = "unit"
        groups[layer].append(key)
        # 只建议拆出可独立判断的工程组合。缺少数据断言的画面、性能与延期项不推断。
        if (layer in ("ui", "device") or key in protected) and not environment and not restriction:
            if "api" in tags or case.get("integration"):
                combinations["integration"].append(key)
            elif "data" in tags:
                combinations["unit"].append(key)
        if selected and LAYERS.index(selected) < LAYERS.index(layer):
            gaps[key] = {"declared": selected, "required": layer}
        elif (layer in ("unit", "integration") and key not in protected
              and not case.get("integration") and (not selected or LAYERS.index(selected) > LAYERS.index(layer))):
            downshift[key] = layer
    return {"recommended": groups, "counts": {k: len(v) for k, v in groups.items()},
            "engineering_combinations": combinations, "downshift": downshift,
            "gaps": gaps, "physical_only": physical, "deferred": deferred}


def _workers(state):
    eng = state["engineering"]
    return (set(eng.get("authors", [])) | set(eng.get("designers", [])) | set(eng.get("candidate_reviewers", []))
            | {r["executor"] for r in eng["reviews"]} | {r["executor"] for r in state.get("module_checks", [])})


def _eligible_cases(state):
    blocked = _protected(state)
    modules = state["impact_map"]["modules"]
    plan = state["evidence"]["plan"]
    cases = defaultdict(set)
    by_id = {case["id"]: case for case in plan["cases"]}
    for name, module in modules.items():
        for key in module.get("cases", []):
            case = by_id.get(key)
            if (not case or key in blocked or case.get("integration") or case.get("priority") not in ("P1", "P2")
                    or set(case["tags"]) - {"data", "api"}
                    or state.get("case_assets", {}).get(key, {}).get("restricted")):
                continue
            layer = plan.get("layers", {}).get(key)
            for target in ("unit", "integration"):
                if (not layer or layer == target) and (target == "integration" or "api" not in case["tags"]):
                    cases[name, target, frozenset(case["clauses"])].add(key)
    return cases


def candidates(state, review):
    """按本版已核验的索引找可查原件。只在专项回执实际引用时重读对应日志。"""
    eng = state.get("engineering", {})
    if (not enabled(state) or state["stage"] != "verification" or not state.get("impact_map")
            or review.get("result") != "passed" or not eng.get("trend") or not eng.get("reviews")
            or review["executor"] in _workers(state) or eng.get("concurrency")):
        return []
    current = eng["trend"][-1]
    binding = dict(revision=state["revision"], round=eng["round"], commit=state["build_commit"])
    if (not current.get("checked") or not binding.items() <= current.items()
            or not dict(binding, verdict="pass").items() <= eng["reviews"][-1].items()):
        return []
    cases = _eligible_cases(state)
    if not cases:
        return []
    modules = state["impact_map"]["modules"]
    runs, failed = {}, set()
    for index, run in enumerate(eng.get("tdd_runs", []), 1):
        if not binding.items() <= run.items() or run["phase"] not in ("verify", "diagnostic"):
            continue
        if (run["exit_code"] != 0 or run.get("interrupted") or run.get("unverified") or run.get("timed_out")
                or run["number"] != index or run["log"] != tdd_records._path(run)
                or run["requirement"] != state["requirement_id"]):
            failed.add(run["test"])
        elif run["phase"] == "verify":
            runs[run["test"]] = run
    result = []
    for item in current.get("tdd", []):
        run = runs.get(item["test"])
        if (not run or item["test"] in failed or item["test"] in current.get("reused", {})
                or item.get("layer") not in ("unit", "integration")
                or item.get("risk_ids") or item.get("instability") or item.get("integrations")
                or change_scope.protected_paths(modules, item["paths"])):
            continue
        direct, _, unknown = change_scope.affected(modules, item["paths"])
        if unknown or not direct or any(modules[name].get("risks") for name in direct):
            continue
        matched = set().union(*(cases.get((name, item["layer"], frozenset(item["clauses"])), ()) for name in direct))
        if matched:
            row = {key: run[key] for key in ("number", "test", "log", "sha256")}
            result.append(dict(row, layer=item["layer"], cases=sorted(matched)))
    return result


def check_refs(req, state, worker, refs, offers):
    if not isinstance(refs, list) or not refs or worker in _workers(state):
        raise ValueError("engineering_refs 须由独立 QA 逐项核对本版工程原件")
    by_number = {row["number"]: row for row in offers}
    seen, verified, setups = set(), set(), {}
    for ref in refs:
        if (not isinstance(ref, dict) or set(ref) != {"case", "number", "sha256", "basis"}
                or type(ref["number"]) is not int or ref["number"] not in by_number
                or ref["case"] not in by_number[ref["number"]]["cases"]
                or ref["sha256"] != by_number[ref["number"]]["sha256"] or not checked(ref["basis"])
                or (ref["case"], ref["number"]) in seen):
            raise ValueError("engineering_refs 须引用可复核的用例、执行序号、日志摘要并说明核对依据，不能重复")
        number = ref["number"]
        seen.add((ref["case"], number))
        if number not in verified:
            run = state["engineering"]["tdd_runs"][number - 1]
            if run["number"] != number or run["sha256"] != ref["sha256"]:
                raise ValueError("工程原件与执行索引不一致")
            tdd_records.check_output(run["test"], tdd_records.read(req, run, setups=setups), "verify", {})
            verified.add(number)
