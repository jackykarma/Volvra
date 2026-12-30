"""把已审定的技术方案关联到每轮测试。计划不随取证改写，进度从本轮日志推导。"""
import json
from collections import defaultdict

import change_scope
import engineering_stability as stability
import slice_plan
import tdd_records


PATH = "engineering/slice-plan.json"
GUIDE = "docs/design/slice-plan.md"


def render(state):
    plan = state.get("engineering", {}).get("slice_plan")
    if not plan:
        return {}
    return {PATH: (json.dumps(plan, ensure_ascii=False, indent=2) + "\n").encode()}


def _plan(state):
    plan = state["engineering"].get("slice_plan")
    if not plan or plan.get("revision") != state["revision"]:
        raise ValueError("缺少本修订的 slice_plan，请核对技术方案")
    return plan


def review(state, receipt, checked):
    plan = _plan(state)
    required = {row["id"] for row in plan["slices"] + plan["integrations"]}
    findings = receipt.get("slice_review")
    if (not isinstance(findings, dict) or findings.keys() != required
            or not all(checked(v) for v in findings.values())):
        raise ValueError(f"slice_review 须逐项说明切片与联测的核查依据 {sorted(required)}")


def _references(item, rows, links, consumers, first):
    test, sid = item["test"], item.get("slice")
    if not isinstance(sid, str) or sid not in rows:
        raise ValueError(f"{test} 缺少有效的 slice")
    refs = set(item["clauses"])
    ids = item.get("integrations", [])
    if (not isinstance(ids, list) or not all(isinstance(i, str) and i in links for i in ids)
            or len(set(ids)) != len(ids)):
        raise ValueError(f"{test} 的 integrations 须为本方案不重复的联测编号")
    allowed = set(rows[sid]["owns"] + rows[sid]["protects"])
    if not rows[sid]["owns"]:
        allowed.update(consumers[sid])
    for key in ids:
        link = links[key]
        if first and sid != next(s for s in reversed(rows) if s in link["slices"]):
            raise ValueError(f"{test} 首轮联测 {key} 须归属最后一个参与切片")
        if sid not in link["slices"] or not refs.issuperset(link["clauses"]):
            raise ValueError(f"{test} 须归属 {key} 的参与切片，且覆盖联测全部条款")
        allowed.update(link["clauses"])
    if refs - allowed:
        raise ValueError(f"{test} 含 {sid} 无关条款 {sorted(refs - allowed)}")
    return sid, ids


def _points(state, item):
    points = item.get("points")
    if not isinstance(points, dict) or set(points) != set(item["clauses"]):
        raise ValueError(f"{item['test']} 的 points 须逐条对应 clauses")
    for ref, values in points.items():
        valid = slice_plan.required_points(state, ref)
        if (not isinstance(values, list) or not values
                or not all(isinstance(v, str) and v in valid for v in values) or len(values) != len(set(values))):
            raise ValueError(f"{item['test']} 条款 {ref} 的 points 须从 {sorted(valid)} 中列出实际断言")
    return points


def _consumers(plan):
    # 兼容前置片只可借用依赖它的业务条款，不替代业务片本身的验证。
    consumers = defaultdict(set)
    for row in reversed(plan["slices"]):
        for dep in row["depends_on"]:
            consumers[dep].update(row["owns"] or consumers[row["id"]])
    return consumers


def _bindings(state, items):
    # paths 在计划中是预计路径，交付时由追溯门禁用真实差异核实。
    risks = design_risks(state)
    tests = {}
    for item in items:
        binding = {key: item[key] for key in ("slice", "points", "behavior", "counterexample")}
        binding.update(integrations=sorted(item.get("integrations", [])),
                       kind=item.get("kind", "behavior"), reason=item.get("reason"))
        if risks and item.get("risk_ids"):
            binding["risk_ids"] = sorted(item["risk_ids"])
        if state["engineering"].get("efficiency_version") == 1 and "layer" in item:
            binding["layer"] = item["layer"]
        tests[item["test"]] = binding
    return tests


def design_risks(state):
    if state["engineering"].get("review_evidence_version") == 1:
        return state.get("review_cycle", {}).get("design", {}).get("risks", {})
    return {}


def _risk_bindings(state, items, active, first, owners):
    risks = design_risks(state)
    allowed = {"behavior"} if first else {"behavior", "regression"}
    covered = defaultdict(set)
    for item in items:
        ids = item.get("risk_ids", [])
        if (not isinstance(ids, list) or any(not isinstance(key, str) or key not in risks for key in ids)
                or len(ids) != len(set(ids))):
            raise ValueError(f"{item['test']} 的 risk_ids 须为当前设计阻塞编号，不能重复")
        for key in ids:
            # 只采信本片承担的条款。首版不得借用后续切片的保护测试。
            refs = set(risks[key]["clauses"]).intersection(item["clauses"], owners[item["slice"]]["owns"])
            if not refs or item.get("kind", "behavior") not in allowed:
                raise ValueError(f"{item['test']} 须用 {key} 所属切片的行为测试绑定风险")
            covered[key].update(refs)
    gaps = {key: sorted(missing) for key, row in risks.items()
            if (missing := active.intersection(row["clauses"]) - covered[key])}
    if gaps:
        raise ValueError(f"请在主责测试的 risk_ids 中绑定设计阻塞项及受影响条款 {gaps}")


def validate(state, items, required, *, planning):
    plan = _plan(state)
    rows = {row["id"]: row for row in plan["slices"]}
    links = {link["id"]: link for link in plan["integrations"]}
    consumers = _consumers(plan)
    first = not any(t["revision"] == state["revision"] for t in state["engineering"]["trend"])
    covered, seen, tested = defaultdict(set), set(), set()
    for item in items:
        tdd_records.phases(item)
        if (state["engineering"].get("efficiency_version") == 1 and "layer" in item
                and item["layer"] not in ("unit", "integration", "ui", "device")):
            raise ValueError(f"{item['test']} 的 layer 只接受 unit、integration、ui 或 device")
        sid, ids = _references(item, rows, links, consumers, first)
        seen.add(sid)
        tested.update(ids)
        for ref, points in _points(state, item).items():
            if ref in rows[sid]["owns"]:
                if first and item.get("kind") == "regression":
                    continue
                covered[ref].update(points)

    # 首版每片须有独立证据。返工只复查历史文件关联及本次触及的主责和联测。
    if not any(item.get("kind") != "regression" for item in items):
        raise ValueError("不能只登记旧行为保护测试，请补本次改动的测试")
    active = set(required) | set(covered)
    pending = stability.obligations(state["engineering"], state["revision"])
    by_test = {item["test"]: item for item in items}
    for name, task in pending.items():
        test = by_test.get(name, {})
        if (test.get("kind", "behavior") not in ("behavior", "regression")
                or not set(task["clauses"]) <= set(test.get("clauses", []))):
            raise ValueError(f"专项复验须保留 {name} 的原条款和反例 {task}")
    if state["engineering"].get("review_evidence_version") == 1:
        _risk_bindings(state, items, active, first, rows)
    affected = {sid for sid, row in rows.items() if active.intersection(row["owns"])}
    affected.update(seen)
    if first:
        affected.update(rows)
    missing = [f"{sid} 无测试" for sid in sorted(affected - seen)]
    for ref in sorted(active):
        if gap := slice_plan.required_points(state, ref) - covered[ref]:
            missing.append(f"{ref} 主责片缺 {sorted(gap)}")
    for key, link in links.items():
        if key not in tested and affected.intersection(link["slices"]):
            missing.append(f"缺联测 {key}")
    if missing:
        raise ValueError("切片未覆盖：" + "，".join(missing))
    if not planning and _registered(state)["tests"] != _bindings(state, items):
        raise ValueError("回执与本轮登记的测试、切片、断言或反例不一致，请核对 trace --register")
    return {"slices": [sid for sid in rows if sid in seen], "integrations": sorted(tested)}


def _scope(state):
    return dict(revision=state["revision"], stage=state["stage"], round=state["engineering"]["round"] + 1,
                plan_sha256=change_scope.digest(_plan(state)))


def registered(state):
    return _scope(state).items() <= state["engineering"].get("slice_registration", {}).items()


def _registered(state):
    if not registered(state):
        raise ValueError("取证和交回前须先用 trace --register 登记本轮切片测试")
    record = state["engineering"]["slice_registration"]
    last = next((e for e in reversed(state["history"]) if e.get("result") == "slices-registered"), {})
    if last.get("sha256") != change_scope.digest(record):
        raise ValueError("切片测试与最近登记记录不一致，请恢复原始状态")
    return record


def _runs(state):
    eng = state["engineering"]
    return [r for r in eng.get("tdd_runs", []) if r["round"] == eng["round"] + 1
            and r["revision"] == state["revision"]]


def register(state, items):
    tests = _bindings(state, items)
    started = {run["test"] for run in _runs(state) if run["exit_code"] is not None
               or run.get("timed_out") or run.get("interrupted")}
    if started:
        prior = _registered(state)["tests"]
        for name in sorted(started):
            if name not in tests or prior.get(name) != tests[name]:
                raise ValueError(f"不能移除或改绑已经启动的测试 {name}，请保留原测试并补测")
    record = dict(**_scope(state), tests=tests)
    if state["engineering"].get("efficiency_version") == 1:
        # 预计路径可在交回时修正。与取证前登记不一致的测试只接受最终提交实测。
        old = state["engineering"].get("slice_registration", {}).get("paths", {})
        record["paths"] = {item["test"]: old[item["test"]] if item["test"] in started
                           else sorted(item["paths"]) for item in items}
    return record


def _progress(state, tests):
    # 只显示准备情况。最终判断仍须检查命令、阶段次序、失败原文、日志摘要和提交。
    latest = {r["test"]: r for r in _runs(state) if r["phase"] != "diagnostic"}
    pending = tdd_records.pending_tests(state, state["engineering"]["round"] + 1)
    grouped = defaultdict(list)
    for name, row in tests.items():
        run = latest.get(name, {})
        phase = run.get("phase")
        passed = (name not in pending and not run.get("unverified") and run.get("exit_code") == 0
                  and phase in ("green", "baseline", "verify", "alternative"))
        grouped[row["slice"]].append(passed)
    return {sid: ("tested" if all(results) else "pending") for sid, results in grouped.items()}


def before_capture(state, test, phase):
    if not slice_plan.enabled(state):
        return
    tests = _registered(state)["tests"]
    if test not in tests:
        raise ValueError(f"{test} 尚未登记，请用 trace --register 补充测试计划")
    if phase == "diagnostic" and state["engineering"].get("stability_version") == 1:
        return
    if phase not in tdd_records.phases(tests[test]):
        raise ValueError(f"{test} 不能用 {phase} 替代已登记的测试步骤")
    if phase == "verify" or phase == "baseline" and tests[test]["kind"] == "regression":
        return
    if phase in ("green", "alternative"):
        successes = {r["test"]: r for r in _runs(state) if r["phase"] == "baseline"}
        pending = tdd_records.pending_tests(state, state["engineering"]["round"] + 1, phase="baseline")
        for name, row in tests.items():
            previous = successes.get(name, {})
            if row["kind"] == "regression" and (name in pending or previous.get("exit_code") != 0
                                                or previous.get("unverified")):
                raise ValueError(f"请先记录改动前的回归基线 {name}")
    progress = _progress(state, tests)
    for row in _plan(state)["slices"]:
        if row["id"] == tests[test]["slice"]:
            break
        if progress.get(row["id"]) == "pending":
            raise ValueError(f"请先完成前序切片 {row['id']} 的测试")


def context(state):
    info = dict(version=1, guide=GUIDE, path=PATH,
                points={ref: sorted(slice_plan.required_points(state, ref)) for ref in state["entry_clauses"]})
    if state["stage"] == "tech-design":
        return dict(**info, field="slice_plan", dependencies=state.get("slice_dependencies", {}))
    plan = _plan(state)
    info["order"] = [row["id"] for row in plan["slices"]]
    if state["stage"] == "tech-review":
        info["review_field"] = "slice_review"
    if state["stage"] == "engineering-review" and design_risks(state):
        # 只交接本轮绑定的设计依据，不把用例、作者自审或前轮代码评审交给独立评审者。
        current = {key for item in state["engineering"]["trend"][-1]["tdd"] for key in item.get("risk_ids", [])}
        info["design_risks"] = {key: {k: row[k] for k in ("stage", "clauses", "basis")}
                                for key, row in design_risks(state).items() if key in current}
    if state["stage"] in change_scope.AUTHORS:
        if risks := design_risks(state):
            info["design_risks"] = risks
            info["risk_field"] = "tdd[].risk_ids"
        info["registered"] = registered(state)
        tests = _registered(state)["tests"] if info["registered"] else {}
        info["progress"] = _progress(state, tests)
        info["tests"] = tests
        info["current"] = next((sid for sid in info["order"] if info["progress"].get(sid) == "pending"), None)
    else:
        info["progress"] = {item["slice"]: "submitted" for row in state["engineering"]["trend"]
                            if row["revision"] == state["revision"] for item in row["tdd"]}
    return info
