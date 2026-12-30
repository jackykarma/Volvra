"""用验收编号连接技术选择、实际差异、工程反例与独立验收，不复制用例或另建台账。"""
from pathlib import PurePosixPath

import engineering_slices
import slice_plan

from quality_gates import CLAUSE_PATTERN, specific


GUIDE = "docs/design/engineering-trace.md"
QA_STAGES = ("verification", "ux-review", "product-acceptance", "quality-review",
             "release-gate", "knowledge-capture")


def enabled(state):
    return state.get("engineering", {}).get("trace_version") == 1 and bool(state.get("entry_clauses"))


def _references(decision):
    return {ref for text in decision["spec_refs"] for ref in CLAUSE_PATTERN.findall(text)}


def check_design(state, decisions):
    """保留对其他规格章节的引用，但每项选择至少要能回到一条现行验收条款。"""
    valid = set(state["entry_clauses"])
    missing = [d["id"] for d in decisions if not valid.intersection(_references(d))]
    if missing:
        raise ValueError(f"{missing} 的 spec_refs 须引用本版验收条款，见 entry_clauses")


def _rounds(state):
    return [row for row in state["engineering"]["trend"] if row["revision"] == state["revision"]]


def _files(paths):
    return {p for p in paths if not p.startswith(("workspace/", ".volvra/"))}


def _guards(state, paths):
    # 同一文件可能先后承担多条规则。沿用本次修订全部历史，避免第二次局部修复丢掉原约束。
    guards = {}
    for row in _rounds(state):
        for item in row["tdd"]:
            for path in paths.intersection(item["paths"]):
                guards.setdefault(path, set()).update(item["clauses"])
    return {path: sorted(refs) for path, refs in sorted(guards.items())}


def _coverage(state, paths):
    guards = _guards(state, paths)
    required = ({ref for refs in guards.values() for ref in refs} if _rounds(state)
                else set(state["entry_clauses"]))
    return dict(required=sorted(required), by_file=guards)


def context(state, changed=()):
    valid = set(state["entry_clauses"])
    links = {}
    for d in state.get("technical_decisions", {}).get("decisions", []):
        current = d["revisions"][-1] if d.get("revisions") else d
        links[d["id"]] = sorted(valid.intersection(_references(current)))
    return dict(guide=GUIDE, version=1, **_coverage(state, _files(changed or [])),
                blocking=sorted(k for k, v in state.get("entry_criteria", {}).items() if v["blocking"]),
                decisions=links, fields=["clauses", "paths", "counterexample"])


def _values(item, name, label):
    values = item.get(name)
    if (not isinstance(values, list) or not values
            or not all(isinstance(v, str) and v and v == v.strip() for v in values)
            or len(set(values)) != len(values)):
        raise ValueError(f"{label} 的 {name} 须为非空、无重复的字符串列表")
    return set(values)


def _paths(item, label):
    paths = _values(item, "paths", label)
    for path in paths:
        p = PurePosixPath(path)
        if (not p.parts or p.is_absolute() or ".." in p.parts or str(p) != path
                or any(c in path for c in "\\:*?\0") or p.parts[0] in (".git", ".volvra", "workspace")):
            raise ValueError(f"{label} 请列出仓库相对文件路径，不能引用目录、流程材料或外部路径：{path}")
    return paths


def _regressions(state, fixes, tests):
    ledger = state["quality"]
    affected = set()
    cases = {c["id"]: c["clauses"] for c in state["evidence"].get("plan", {}).get("cases", [])}
    for fix in fixes:
        key, name = fix.get("id"), fix.get("regression")
        if not isinstance(key, str) or key not in ledger["defects"] or not isinstance(name, str) or name not in tests:
            raise ValueError("fixes 须逐项关联已登记的缺陷和本轮回归测试")
        bug = ledger["defects"][key]
        if key == "BUG-1" and ledger.get("reproduction"):
            # 独立缺陷的后两条用例还覆盖同源变体与相邻行为，不能替代原始反例。
            refs = set(ledger["reproduction"]["clause_ids"])
            valid = refs <= tests[name]
        elif bug["history"][0]["revision"] == state["revision"]:
            refs = {ref for case in bug["cases"] for ref in cases.get(case, [])}
            valid = not refs or bool(refs.intersection(tests[name]))
        else:
            continue  # 条款或用例可能已改号，修订后的映射由独立复验核对。
        if not valid:
            raise ValueError(f"{key} 回归测试 {name} 未覆盖原缺陷对应条款")
        affected.update(refs)
    return affected


def validate(state, items, changed=None, *, planning=False, fixes=()):
    if not isinstance(items, list) or not items:
        raise ValueError("请在 tdd 中按可观察行为列出测试切片")
    if not planning and changed is None:
        raise ValueError("无法核对实现差异，请检查提交与基线的关系")
    tests, files = {}, {}
    for i, item in enumerate(items, 1):
        if not isinstance(item, dict):
            raise ValueError(f"tdd 第 {i} 项必须是对象")
        test = item.get("test")
        if not specific(test) or test in tests:
            raise ValueError(f"tdd 第 {i} 项缺少测试标识或重复")
        behavior, counter = item.get("behavior"), item.get("counterexample")
        if (not all(map(specific, (behavior, counter)))
                or counter.strip() in (behavior.strip(), test.strip(), item.get("failure"))):
            raise ValueError(f"{test} 要写明 behavior 和可区分错误实现的 counterexample，不能照抄断言")
        tests[test] = _values(item, "clauses", test)
        for path in _paths(item, test):
            files.setdefault(path, set()).update(tests[test])
    paths = set(files)
    refs = set().union(*tests.values())
    actual = paths if planning else _files(changed)
    coverage = _coverage(state, actual)
    if fixes:
        affected = _regressions(state, fixes, tests)
        if slice_plan.enabled(state):
            coverage["required"] = sorted(affected.union(coverage["required"]))
    gaps = {"无效条款": refs - set(state["entry_clauses"]), "漏测条款": set(coverage["required"]) - refs,
            "未关联的改动文件": actual - paths, "本轮未改动的文件": paths - actual}
    errors = [f"{name} {sorted(values)}" for name, values in gaps.items() if values]
    for path, previous in coverage["by_file"].items():
        if missing := set(previous) - files.get(path, set()):
            errors.append(f"{path} 漏列复验条款 {sorted(missing)}")
    if errors:
        raise ValueError("，".join(errors))
    if slice_plan.enabled(state):
        coverage.update(engineering_slices.validate(state, items, coverage["required"], planning=planning))
    return coverage


def report(state, cases):
    """返回按提交分开的历史关联。QA 进入验证后才公开用例号和归档引用。"""
    links = context(state)["decisions"]
    clauses = {ref: dict(decisions=[k for k, refs in links.items() if ref in refs], tests=[])
               for ref in state["entry_clauses"]}
    files = {}
    logs = {(r["round"], r["test"]): r["log"] for r in state["engineering"].get("tdd_runs", [])
            if r["revision"] == state["revision"] and r.get("commit") and r.get("phase") != "diagnostic"}
    for row in _rounds(state):
        for item in row["tdd"]:
            for path in item["paths"]:
                files.setdefault(path, set()).update(item["clauses"])
            entry = dict(commit=row["commit"], test=item["test"], behavior=item["behavior"], paths=item["paths"],
                         counterexample=item["counterexample"], log=logs.get((row["round"], item["test"])))
            if slice_plan.enabled(state):
                entry.update(slice=item["slice"], points=item["points"], integrations=item.get("integrations", []))
            if state["engineering"].get("efficiency_version") == 1 and "layer" in item:
                entry["layer"] = item["layer"]
            if source := row.get("reused", {}).get(item["test"]):
                entry["reused_from"] = source
            if item.get("risk_ids"):
                entry["risk_ids"] = item["risk_ids"]
            if item.get("instability"):
                entry["instability"] = item["instability"]
            if extra := row.get("diagnostic_logs", {}).get(item["test"]):
                entry["diagnostic_logs"] = extra
            for ref in item["clauses"]:
                clauses[ref]["tests"].append(entry)
    for case in cases:
        result = {k: case[k] for k in ("id", "status", "latest", "inherited_from") if k in case}
        if case.get("integration"):
            result["integration"] = case["integration"]
        for ref in case["clauses"]:
            clauses[ref].setdefault("qa", []).append(result)
    result = dict(revision=state["revision"], build=state.get("build_commit"), clauses=clauses,
                  files={k: sorted(v) for k, v in files.items()})
    if slice_plan.enabled(state) and state["engineering"].get("slice_plan"):
        result["slices"] = engineering_slices.context(state)
    return result
