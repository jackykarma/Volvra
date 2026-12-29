"""有界面需求以原始条款、入口和数据范围划分页面，逐项核对当前构建。"""
import json
import re

import document_history
import change_scope
import evidence_media
import flow_policy
import product_records
import evidence_files
import receipt_protocol
import ux_design
import visual_checks
from quality_gates import meaningful


GUIDE = "docs/design/page-fidelity.md"
INTENT = "product-intent.json"
CONTRACT = "experience/page-contracts.json"
DESIGN = "experience/visual-design.html"
PROTOTYPE = "experience/interaction-prototype.html"
ID = r"P(?:0[1-9]|[1-9]\d+)"
DIMENSIONS = ("function", "interaction", "layout", "visual")
OBSERVE = ("implementation", "fix", "verification", "ux-review")
TRACE = ("tech-design", "test-case-review", "engineering-review", "product-acceptance")
MIN_SCREEN_SIDE = 32
UX_REPORTS = {"experience/volvra-design-fidelity-review.md": "UX-DESIGN",
              "experience/usability-walkthrough-report.md": "UX-USABILITY"}


def _path_checks(state):
    # 尚未 prepare 的 preflight 也按新需求检查。已建需求以建单时的版本为准。
    return not state or state.get("path_checks_version") == 1


def _visual(state):
    return _path_checks(state) and state.get("visual_checks_version") == 1


def _intent_steps(key, page):
    _text(page, "initial", key)
    steps = page.get("steps")
    if not isinstance(steps, list) or (not steps and page.get("controls")):
        raise ValueError(f"{key} 须用 steps 按顺序列出操作及结果，只有无主控件的展示页可填空数组")
    for index, item in enumerate(steps):
        label = f"{key} steps[{index}]"
        _keys(item, ("action", "after"), label)
        _text(item, "action", label)
        _text(item, "after", label)


def _local(req, path):
    try:
        return document_history.local(req, path)
    except document_history.HistoryError as exc:
        raise ValueError(str(exc)) from exc


def _object(value, label):
    if not isinstance(value, dict):
        raise ValueError(f"{label} 必须是 JSON 对象")
    return value


def _keys(data, expected, label):
    actual = _object(data, label).keys()
    if set(expected) != actual:
        raise ValueError(f"{label} 缺少 {sorted(set(expected) - actual)}，多出 {sorted(actual - set(expected))}")


def _text(row, key, label):
    value = _object(row, label).get(key)
    if not meaningful(value) or value.strip() in ("无", "同上", "通过", "已验证", "未验证", "不适用"):
        raise ValueError(f"{label} 须具体填写 {key}")
    return value


def _ordered(row, key, label, *, empty=False):
    values = row.get(key)
    if not isinstance(values, list) or not (values or empty) or not all(meaningful(v) for v in values):
        raise ValueError(f"{label} 的 {key} 必须按顺序列出具体内容")


def _read(req, name):
    return _object(receipt_protocol.read_receipt(_local(req, name)), name)


def _assumptions(req, data, assumptions, files):
    name = product_records.CLARIFICATION
    records = next((f for f in files if f in (name, product_records.ALIASES[name])), None)
    text = _local(req, records).read_text(encoding="utf-8-sig") if records else ""
    ai = {r[0] for r in product_records.table(text, 1) if len(r) >= 4 and r[3] == "AI 假设"}
    decisions = {r[0]: r for r in product_records.table(text, 2) if len(r) >= 6 and all(r[3:6])}
    rows = data.get("assumptions")
    _keys(rows, ai | {key for key, _ in assumptions}, "原意与假设复核")
    for key, row in rows.items():
        impact = _text(row, "impact", key)
        _text(row, "reason", key)
        if impact == "detail":
            continue
        if impact not in ("preserve", "change"):
            raise ValueError(f"{key} 需要区分细节、保留原意和改变原意")
        _text(row, "alternative", key)
        _text(row, "check", key)
        pages = row.get("pages")
        if not isinstance(pages, list) or not pages or any(not isinstance(p, str) or p not in data["pages"] for p in pages):
            raise ValueError(f"{key} 须标明受影响的入口编号")
        if impact == "change":
            question = _text(row, "decision", key)
            record = decisions.get(question)
            if not record or record[3] != _text(row, "answer", key):
                raise ValueError(f"{key} 改变核心用法，须有对应的需求方问答原文，不能靠 AI 假设改写")
            scope = _text(row, "scope", key)
            if scope not in " ".join(record[1:4]) or scope not in row["reason"]:
                raise ValueError(f"{key} 用法变更须对照同一问答的明确范围，不能套用其他决定")


def _revision(req, git, state, data):
    docs = state.get("documents", {})
    previous = next((r["files"][INTENT] for r in reversed(docs.get("records", []))
                     if r["stage"] == "requirements" and INTENT in r["files"]), None)
    if not previous:
        return
    before = json.loads(document_history.read(req, git, docs, previous).decode("utf-8-sig"))["pages"]
    after = data["pages"]
    changed = {k for k in before.keys() | after.keys() if before.get(k) != after.get(k)}
    if not changed:
        return
    changes = data.get("changes")
    _keys(changes, changed, "本轮新增、修改或移除的页面")
    for key, row in changes.items():
        for field in ("reason", "impact", "regression"):
            _text(row, field, key)


def intent_ids(req):
    return _object(_read(req, INTENT).get("pages"), INTENT).keys()


def entry(req, git, state, review, sources, clauses, assumptions, files):
    data = _read(req, INTENT)
    pages = _object(data.get("pages"), INTENT)
    if not pages:
        raise ValueError("请从用户原件列出页面、入口和关键状态")
    seen = set()
    for key, page in pages.items():
        if not re.fullmatch(ID, key):
            raise ValueError(f"页面编号无效 {key}")
        source = _text(page, "source", key)
        if source not in (sources or ["prd.md"]):
            raise ValueError(f"{key} 必须追溯到已归档的原始需求")
        quote = _text(page, "quote", key)
        path = _local(req, source)
        if path.suffix.lower() in (".md", ".txt") and quote not in path.read_text(encoding="utf-8-sig"):
            raise ValueError(f"{key} 引文不在 {source} 中")
        clause = _text(page, "clause", key)
        if clause not in clauses:
            label = "本次入口材料" if state.get("routing") else "PRD 第 9 节"
            raise ValueError(f"{key} 未对应{label}有效条款")
        route = tuple(_text(page, field, key) for field in ("entry", "data", "state"))
        if route in seen:
            raise ValueError(f"{key} 入口、数据和状态重复")
        seen.add(route)
        _ordered(page, "journey", key)
        if "controls" in page:
            _ordered(page, "controls", key, empty=_path_checks(state))
        if _path_checks(state):
            _intent_steps(key, page)
        if "facts" in page:
            _facts(page["facts"], key)
    _assumptions(req, data, assumptions, files)
    _revision(req, git, state, data)
    if state.get("routing", {}).get("entry_profile") not in ("change", "defect"):
        checks = re.findall(r"^-[ \t]*原意核对[：:][ \t]*(.+)$", review, re.M)
        if len(checks) != 1 or sorted(re.split(r"[,，、\s]+", checks[0].strip())) != sorted(pages):
            raise ValueError("独立 PRD 评审须对照原件逐页核对，在本轮写一行「- 原意核对：P01、P02」")
    return {key: page["clause"] for key, page in pages.items()}


def _facts(facts, key):
    if not _object(facts, key) or not all(meaningful(k) and meaningful(v) for k, v in facts.items()):
        raise ValueError(f"{key} 须提供可逐项比对的页面特征 facts")


def _bank_key(stage):
    return "author" if stage in change_scope.AUTHORS else stage


def _prior(state, stage, req=None):
    if not change_scope.enabled(state):
        return {}
    if stage == "ux-review" and state.get("ux_conditions", {}).get("items"):
        # 发布条件可能跨页面，不能用当时附条件通过的截图替新一轮走查。
        return {}
    prior = state.get("page_bank", {}).get(_bank_key(stage), {})
    if stage == "verification":
        allowed = change_scope.inherited(state, req)
        # 整轮失败时页面记录可能还停在上次验收。同一用例重新实测后，两张图都要对应最新原件。
        matched = {}
        for key, item in prior.items():
            row = item["row"]
            case = row.get("case")
            if case not in allowed:
                continue
            source = change_scope.source_build(state, case)
            if item.get("build", source) != source:
                continue
            folder = evidence_files.ROOT + "/" + allowed[case].rsplit("/", 1)[0]
            if all(row[name].rsplit("/", 1)[0] == folder for name in ("screen", "after_screen") if name in row):
                matched[key] = item
        return matched
    return prior


def conclusion_config(state, cfg):
    """未取得页面证据时仍可交走查报告，但不得建议发布。"""
    if state["stage"] != "ux-review" or not state.get("quality", {}).get("delivery", {}).get("unverified_pages"):
        return cfg
    return {**cfg, "conclusions": [
        {**rule, "codes": {"unverified": "未验证", "fail": rule["codes"]["fail"]}}
        for rule in cfg["conclusions"]]}


def dispatch(action, state, req=None):
    if state.get("ux_conditions", {}).get("items") and action["stage"] in (
            "ux-review", "product-acceptance", "quality-review", "release-gate", "fix"):
        action["ux_conditions"] = state["ux_conditions"]
    pages = state["flags"].get("page_ids")
    if not pages:
        return
    action["fidelity"] = {"guide": GUIDE, "intent": INTENT, "contract": CONTRACT, "pages": pages,
                          "dimensions": list(dimensions(state)), "stage": action["stage"]}
    gaps = {}
    if action["stage"] in ("ux-review", "product-acceptance", "quality-review", "release-gate"):
        gaps = state.get("quality", {}).get("delivery", {}).get("unverified_pages", {})
        if gaps:
            action["fidelity"]["unverified_pages"] = gaps
    if _path_checks(state):
        action["fidelity"]["path_checks_version"] = state["path_checks_version"]
        if state.get("visual_checks_version") == 1:
            action["fidelity"]["visual_checks_version"] = 1
    if action["stage"] in OBSERVE + TRACE:
        action["fidelity"]["receipt_field"] = "page_checks"
        if change_scope.enabled(state):
            prior = {k: v for k, v in _prior(state, action["stage"], req).items() if k not in gaps}
            action["fidelity"]["required_pages"] = sorted(set(pages) - prior.keys() - gaps.keys())
            action["fidelity"]["inherited_pages"] = {k: item["build"] for k, item in prior.items()}
    if action["stage"] in ("implementation", "fix"):
        action["fidelity"]["check"] = ["python", "delivery-flow/scripts/flow.py", "page-check",
                                       state["requirement_id"], "<页面编号>", "--file", "<单页实测 JSON>"]
    if action["stage"] in ("implementation", "fix", "verification") and pending(state):
        action["fidelity"]["findings"] = pending(state)
    if action["stage"] == "ux-design":
        action["fidelity"]["reference_dir"] = "experience/references/"
    inputs = action["inputs"]
    originals = state["baselines"]["requirements"]["hashes"]
    pages = [INTENT, *(rel for rel in originals if rel.startswith("sources/"))]
    if state.get("routing", {}).get("ui_scope") == "reuse":
        pages.extend([CONTRACT, *state["flags"]["page_refs"]])
    for rel in pages:
        if rel not in inputs:
            inputs.append(rel)


def dimensions(state):
    # 复用只免去出新稿，仍须对照旧版检查文字截断、布局偏移和视觉变化。
    if state.get("routing", {}).get("ui_scope") == "reuse":
        return DIMENSIONS
    return DIMENSIONS[:2] if state["flags"]["visual_source"] == "skip" else DIMENSIONS


def _screenshot(req, name, folder, state, *, pixels=False):
    if not name.startswith(folder + "/"):
        raise ValueError(f"截图须在 {folder}/ 下")
    path = _local(req, name)
    if pixels:
        return visual_checks.picture(path)
    if _path_checks(state):
        evidence_media.check_media(path, min_image_side=MIN_SCREEN_SIDE)
    else:
        evidence_files.check_file(path, "screenshot")
    return evidence_files.digest(path)


def _reference(req, key, spec, state, folder, name):
    image = _screenshot(req, name, folder, state, pixels=_visual(state))
    if _visual(state):
        visual_checks.design(key, spec, image[:2])


def _contracts(req, state):
    pages = _read(req, INTENT)["pages"]
    specs = _read(req, CONTRACT)
    _keys(specs, pages, CONTRACT)
    for key, row in specs.items():
        for field in ("source", "anchor", "interaction", "forbidden"):
            _text(row, field, key)
        _ordered(row, "controls", key, empty=True)
        _facts(row.get("facts"), key)
        page = pages[key]
        if page.get("controls", row["controls"]) != row["controls"]:
            raise ValueError(f"{key} 主控件内容或顺序与原始需求不符")
        if _path_checks(state) and row["controls"] and not page["steps"]:
            raise ValueError(f"{key} 有主控件，请在原意清单补充 steps 并重新核对需求")
        if not page.get("facts", {}).items() <= row["facts"].items():
            raise ValueError(f"{key} 不得删改原始需求指定的页面特征")
    return specs


def reuse(req, state, files):
    """旧稿、截图或已核实的条款替代新增设计，仍保留页面约束和本轮实测。"""
    sources = {rel for rel in files if rel.startswith("sources/")}
    sources.update(row["source"] for row in state["routing"]["basis"] if row["origin"] == "project")
    refs, motions = set(), set()
    for key, row in _contracts(req, state).items():
        _text(row, "difference", key)
        source = row["source"]
        if source not in sources:
            raise ValueError(f"{key} 须引用已归档的旧界面或分流时核实的存量规格")
        if source.startswith("sources/") and source.lower().endswith((".png", ".jpg", ".jpeg")):
            if "reference" not in row:
                _reference(req, key, row, state, "sources", source)
            else:
                _screenshot(req, source, "sources", state)
            refs.add(source)
        if "reference" in row:
            ref = _text(row, "reference", key)
            _reference(req, key, row, state, "experience/references", ref)
            refs.add(ref)
        elif _visual(state) and source not in refs:
            raise ValueError(f"{key} 请附旧版实际窗口对照图 reference")
        if "motion_ids" in row:
            _ordered(row, "motion_ids", key, empty=True)
            if len(set(row["motion_ids"])) != len(row["motion_ids"]):
                raise ValueError(f"{key} 动效编号重复")
            motions.update(row["motion_ids"])
    return sorted(refs), motions


def _design(req, state, receipt):
    flags = state["flags"]
    originals = state["baselines"]["sources"]["hashes"]
    used_original = False
    refs = []
    specs = _contracts(req, state)
    ux_design.validate(state, receipt, specs)
    for key, row in specs.items():
        source = row["source"]
        if source in originals:
            used_original = True
        elif source != {"skip": PROTOTYPE, "h5": DESIGN}.get(flags["visual_source"]):
            raise ValueError(f"{key} 设计来源须为已登记原稿或本轮补稿")
        if flags["visual_source"] != "skip":
            _text(row, "layout", key)
            _text(row, "visual", key)
            ref = _text(row, "reference", key)
            _reference(req, key, row, state, "experience/references", ref)
            if ref not in receipt["artifacts"]:
                raise ValueError(f"{key} 须在 artifacts 中列出渲染后的对照图 {ref}")
            refs.append(ref)
    if originals and not used_original:
        raise ValueError("正式稿未关联任何页面，不能用补稿覆盖全部原稿")
    flags["page_refs"] = sorted(set(refs))


def _trace(key, row, page, spec, stage):
    if row.get("quote") != page["quote"] or row.get("anchor") != spec["anchor"]:
        raise ValueError(f"{key} 须回到原始条款和设计位置独立核对")
    _text(row, "counterexample", key)
    _text(row, "check", key)
    if stage in ("tech-design", "engineering-review"):
        _text(row, "location", key)
    if stage == "product-acceptance" and row.get("journey") != page["journey"]:
        raise ValueError(f"{key} 核心路径与原始需求不符")


def _screens(req, state, stage, key, row, page, build, run, *, spec=None, metrics=None, prior=None):
    screen = _text(row, "screen", key)
    images = [screen]
    if _path_checks(state):
        if row.get("initial") != page["initial"]:
            raise ValueError(f"{key} initial 须符合首次操作前的状态，操作后的结果不能代替初始状态")
        if row.get("steps") != page["steps"]:
            raise ValueError(f"{key} steps 的操作顺序或操作后的状态与原意不符")
        if page["steps"]:
            after = _text(row, "after_screen", key)
            if after == screen:
                raise ValueError(f"{key} after_screen 须单独记录最后一次操作后的画面")
            images.append(after)
    folder = f"flow/screens/{state['revision']}/{build}/{stage}"
    if run is not None:
        folder = "quality/evidence"
        allowed = {f"{folder}/{f['path']}" for f in run["files"] if f["kind"] == "screenshot"}
        if not set(images) <= allowed:
            raise ValueError(f"{key} 截图未绑定本次用例的最新执行记录")
    if not _visual(state):
        hashes = {path: _screenshot(req, path, folder, state) for path in images}
    else:
        if any(not path.startswith(folder + "/") for path in images):
            raise ValueError(f"{key} 截图须在 {folder}/ 下")
        hashes = {path: evidence_files.digest(_local(req, path)) for path in images}
    kind = "requirements" if state.get("routing", {}).get("ui_scope") == "reuse" else "ux"
    refs = {state["baselines"][kind]["hashes"][ref] for ref in state["flags"]["page_refs"]}
    if refs.intersection(hashes.values()):
        raise ValueError(f"{key} 不能用设计对照图冒充运行截图")
    if len(images) > 1 and page["steps"][-1]["after"] != page["initial"] and len(set(hashes.values())) == 1:
        raise ValueError(f"{key} 初始状态与操作结果不同，不能用同一张截图证明两种状态")
    if _visual(state):
        if prior and "visual_metrics" in prior:
            # 继承记录的摘要在 validate 中逐张复核；同一页约定内无需反复解码。
            metrics.update(prior["visual_metrics"])
            return hashes
        reference = None
        actual = _screenshot(req, screen, folder, state, pixels=True)
        after = _screenshot(req, images[1], folder, state, pixels=True) if len(images) > 1 else None
        if "visual" in dimensions(state):
            spec = spec or _read(req, CONTRACT)[key]
            ref = spec.get("reference", spec.get("source"))
            if ref not in state["flags"]["page_refs"]:
                raise ValueError(f"{key} 缺少已封存的设计对照图")
            reference = visual_checks.picture(_local(req, ref))
        measured = visual_checks.measure(key, row, spec, actual, reference, after)
        if metrics is not None:
            metrics.update(measured)
    return hashes


def _observed(req, state, stage, key, row, page, spec, evidence, build, *, metrics=None, prior=None):
    expected_build = build
    if stage == "verification" and change_scope.enabled(state):
        source = next((c.get("inherited_from") for c in evidence["cases"]
                       if c["id"] == row.get("case") and c.get("page_id") == key), None)
        expected_build = source or build
    if row.get("build") != expected_build:
        raise ValueError(f"{key} 验证记录未绑定本次完整提交号")
    if row.get("environment") not in ("physical", "emulator", "browser", "desktop"):
        raise ValueError(f"{key} 须从实际应用入口验证，离屏渲染不能替代应用窗口")
    for case in state["evidence"]["plan"]["cases"]:
        if case.get("page_id") == key:
            restriction = flow_policy.restriction(state, case["id"])
            if restriction == "defer" or (restriction == "physical-only" and row["environment"] != "physical"):
                raise ValueError(f"{key} 未满足用户指定的测试范围 {restriction}")
    for field in ("entry", "data", "state", "journey", "controls", "facts"):
        expected = page[field] if field in ("entry", "data", "state", "journey") else spec[field]
        if row.get(field) != expected:
            raise ValueError(f"{key} {field} 实测与原意或设计不一致，修复后再交回")
    checks = row.get("checks")
    _keys(checks, dimensions(state), key)
    for field, item in checks.items():
        if _text(item, "result", key) != "pass":
            raise ValueError(f"{key} {field} 未通过，不能用其他维度的结果抵消")
        _text(item, "observation", key)
    if stage in ("implementation", "fix"):
        _text(row, "location", key)
    run = None
    if stage == "verification":
        case = _text(row, "case", key)
        result = next((c for c in evidence["cases"] if c["id"] == case and c.get("page_id") == key), None)
        if not result or result["status"] != "passed":
            raise ValueError(f"{key} 缺少本构建已通过的对应页面用例")
        run = next(r for r in evidence["runs"] if r["files"][-1]["path"] == result["latest"])
        if run.get("device_kind") and run["device_kind"] != row["environment"]:
            raise ValueError(f"{key} 页面环境与取证设备不符")
    return _screens(req, state, stage, key, row, page, build, run, spec=spec, metrics=metrics, prior=prior)


def check_page(req, state, key, row, build):
    stage = state["stage"]
    if state["status"] != "running" or stage not in ("implementation", "fix"):
        raise ValueError("仅在工程实现和修复期间执行单页预检")
    if key not in state["flags"].get("page_ids", {}):
        raise ValueError(f"未派发页面 {key}")
    page = _read(req, INTENT)["pages"][key]
    spec = _read(req, CONTRACT)[key]
    metrics = {}
    images = _observed(req, state, stage, key, _object(row, key), page, spec, None, build, metrics=metrics)
    result = {"ok": True, "page": key, "build": build, "screenshot_sha256": images[row["screen"]]}
    if metrics:
        result["visual_metrics"] = metrics
    if len(images) > 1:
        result["after_screen_sha256"] = images[row["after_screen"]]
    return result


def pending(state):
    return {k: v for k, v in state.get("quality", {}).get("page_findings", {}).items()
            if not v.get("verified_build")}


def register(state, data, record):
    items = _object(data.get("findings"), "findings")
    if not items:
        raise ValueError("界面专项有发现时须逐项填写 findings")
    ledger = state["quality"].setdefault("page_findings", {})
    for key, item in items.items():
        if not re.fullmatch(r"UI-[0-9]+", key) or key in ledger:
            raise ValueError(f"页面发现编号无效或重复 {key}")
        if _text(item, "page", key) not in record["checked"] or item.get("severity") not in ("P0", "P1", "建议"):
            raise ValueError(f"{key} 需关联已检查的页面并定级")
        for field in ("expected", "actual", "evidence"):
            _text(item, field, key)
        ledger[key] = {**item, "report": record["report"], "sha256": record["sha256"],
                       "build": record["commit"], "verified_build": None}


def _recheck(req, state, stage, rows, build, gaps=()):
    if stage not in ("implementation", "fix", "verification"):
        return
    for key, item in pending(state).items():
        if evidence_files.digest(_local(req, item["report"])) != item["sha256"]:
            raise ValueError(f"{key} 原始专项报告已变化")
        if stage == "verification" and item["page"] in gaps:
            continue
        matched = [p for p, row in rows.items() if isinstance(row.get("retest"), dict)
                   and meaningful(row["retest"].get(key))]
        if len(matched) != 1 or (item["page"] in rows and matched != [item["page"]]):
            raise ValueError(f"{key} 须在对应页面的 retest 写明修复或本次复验依据")
        if stage == "verification":
            item.update(verified_build=build, case=rows[matched[0]]["case"])


def _review_conditions(req, state, receipt):
    build = state["build_commit"]
    prior = state.get("ux_conditions", {}).get("items", {})
    items, reports = {}, {}
    for path, key in UX_REPORTS.items():
        reports[path] = _local(req, path).read_text(encoding="utf-8-sig")
        if receipt["conclusions"][path] == "conditional":
            items[key] = {"source": path, "condition": "修复 P1 后建议发布"}
    seen = set(UX_REPORTS.values())
    for issue in receipt["blocking_issues"]:
        if issue.get("severity") != "P1":
            continue
        key = _text(issue, "id", "体验 P1")
        path = _text(issue, "source", key)
        if (not re.fullmatch(r"[A-Za-z][A-Za-z0-9_-]*", key) or key in seen or path not in reports
                or type(issue.get("open")) is not bool or type(issue.get("blocks_release")) is not bool):
            raise ValueError(f"{key} 体验 P1 须有唯一编号、来源报告和明确的 open、blocks_release")
        seen.add(key)
        match = re.search(rf"^.*(?<![\w-]){re.escape(key)}(?![\w-]).*$", reports[path], re.M | re.ASCII)
        if not match:
            raise ValueError(f"体验报告 {path} 缺少 {key}")
        if issue["open"]:
            items[key] = {"source": path, "condition": match.group().strip(), "severity": "P1"}
    for text in reports.values():
        for line in text.splitlines():
            if re.search(r"\bP1\b", line, re.ASCII):
                missing = set(re.findall(r"(?<![\w-])(?!TC-)[A-Za-z][A-Za-z0-9_-]*-[0-9]+(?![\w-])",
                                         line, re.ASCII)) - seen
                if missing:
                    raise ValueError(f"体验报告中的 P1 {sorted(missing)} 须列入 blocking_issues")
    # 重新验证会替换 quality.delivery。保留上次尚未处置的条件，不能靠换构建或改结论消单。
    for key, item in items.items():
        item["first_build"] = prior.get(key, {}).get("first_build", build)
    if receipt["verdict"] == "fail" or "unverified" in receipt["conclusions"].values():
        state["ux_conditions"] = {"build": build, "items": {**prior, **items}, "retests": {}}
        return
    retests = receipt.get("ux_retests", {})
    _keys(retests, prior.keys() - items.keys(), "体验条件复验 ux_retests")
    for key, row in retests.items():
        evidence = _text(row, "evidence", key)
        source = reports[prior[key]["source"]]
        if (row.get("build") != build or not any(evidence in line and
                re.search(rf"(?<![\w-]){re.escape(key)}(?![\w-])", line, re.ASCII) for line in source.splitlines())):
            raise ValueError(f"{key} 须绑定本构建，原来源报告须在同一行写明编号与复验依据")
    state["ux_conditions"] = {"build": build, "items": items, "retests": retests}


def _release_conditions(req, state, receipt):
    record = state.get("ux_conditions")
    if not record or not record["items"]:
        return
    if record["build"] != state["build_commit"]:
        raise ValueError("体验条件尚未在当前构建复核")
    keys = record["items"].keys()
    name = evidence_files.RELEASE
    if receipt["conclusions"][name] == "pass":
        raise ValueError(f"仍有体验条件 {sorted(keys)}，不能建议无条件放行")
    text = _local(req, name).read_text(encoding="utf-8-sig")
    notes = re.findall(r"^-[ \t]*体验条件[：:][ \t]*(\S+)[ \t]+(.+)$", text, re.M)
    if sorted(k for k, _ in notes) != sorted(keys):
        raise ValueError(f"准出报告须逐项披露体验条件 {sorted(keys)}，每项单列编号和处置")
    for key, note in notes:
        _text({"处置": note}, "处置", key)


def validate(req, state, receipt, evidence=None):
    flags, stage = state["flags"], state["stage"]
    # 复验范围按派发时的旧条件确定，本轮新增或解除条件只能影响下次派发。
    prior = _prior(state, stage, req) if stage == "ux-review" else None
    if state.get("visual_checks_version") == 1 and receipt["verdict"] != "needs-human":
        if stage == "release-gate":
            _release_conditions(req, state, receipt)
        elif stage == "ux-review" and "conclusions" in receipt:
            _review_conditions(req, state, receipt)
    if receipt["verdict"] != "pass":
        return
    if not flags.get("page_ids"):
        if stage == "release-gate" and pending(state):
            raise ValueError("仍有界面专项发现，须保留界面验收并独立复验")
        return
    if stage == "ux-design":
        _design(req, state, receipt)
        return
    if stage not in OBSERVE + TRACE + ("release-gate",):
        return
    if stage == "release-gate":
        release(req, state)
        return
    pages, specs = _read(req, INTENT)["pages"], _read(req, CONTRACT)
    gaps = (state.get("quality", {}).get("delivery", {}).get("unverified_pages", {})
            if stage in ("verification", "ux-review", "product-acceptance") else {})
    if gaps and stage in ("ux-review", "product-acceptance"):
        for name in (UX_REPORTS if stage == "ux-review" else ["acceptance.md"]):
            report = _local(req, name).read_text(encoding="utf-8-sig")
            for key in gaps:
                if not any("未验证" in line and re.search(rf"(?<![\w-]){re.escape(key)}(?![\w-])", line, re.ASCII)
                           for line in report.splitlines()):
                    raise ValueError(f"{name} 须在同一行注明 {key} 未验证")
    rows = receipt.get("page_checks", {} if gaps else None)
    if prior is None:
        prior = _prior(state, stage, req)
    supplied = _object(rows, f"{stage} page_checks")
    inherited = {key: item for key, item in prior.items() if key not in supplied and key not in gaps}
    rows = {**{key: item["row"] for key, item in inherited.items()}, **supplied}
    _keys(rows, pages.keys() - gaps.keys(), f"{stage} page_checks")
    build = receipt["commit"] if stage in ("implementation", "fix") else state["build_commit"]
    hashes, proofs = {}, {}
    for key, row in rows.items():
        _object(row, key)
        if stage in TRACE:
            _trace(key, row, pages[key], specs[key], stage)
        else:
            original = inherited[key]["build"] if key in inherited else build
            source_stage = inherited[key]["stage"] if key in inherited else stage
            metrics = {}
            images = _observed(req, state, source_stage, key, row, pages[key], specs[key], evidence, original,
                               metrics=metrics, prior=inherited.get(key))
            proof = {"sha256": images[row["screen"]]}
            if metrics:
                proof["visual_metrics"] = metrics
            if len(images) > 1:
                proof["after_sha256"] = images[row["after_screen"]]
            if key in inherited and not proof.items() <= inherited[key].items():
                raise ValueError(f"{key} 原始核对截图已变化，请重新验证")
            if hashes.keys() & images.keys():
                raise ValueError(f"{key} 须提供该入口的独立窗口记录")
            hashes.update(images)
            proofs[key] = proof
    _recheck(req, state, stage, supplied, build, gaps)
    records = state.setdefault("page_reviews", {})
    if stage in ("implementation", "fix"):
        for later in ("implementation", "fix", "engineering-review", "verification", "ux-review", "product-acceptance"):
            records.pop(later, None)
    if stage == "verification":
        records.pop("ux-review", None)
        records.pop("product-acceptance", None)
    records[stage] = {"build": build, "screens": hashes, "rows": rows}
    if gaps:
        records[stage]["unverified_pages"] = gaps
    if _visual(state) and proofs:
        records[stage]["visual_metrics"] = {k: p["visual_metrics"] for k, p in proofs.items()}
    if change_scope.enabled(state) and stage in ("implementation", "fix", "engineering-review",
                                                  "verification", "ux-review", "product-acceptance"):
        bank = {key: {"row": row, **proofs.get(key, {}), "stage": inherited.get(key, {}).get("stage", stage),
                      "build": row["build"] if stage in OBSERVE else
                      inherited.get(key, {}).get("build", build)}
                for key, row in rows.items()}
        state.setdefault("page_bank", {})[_bank_key(stage)] = bank
        records[stage]["inherited"] = {k: v["build"] for k, v in bank.items() if v["build"] != build}


def _build_stages(reviews):
    return ("fix" if "fix" in reviews else "implementation", "engineering-review",
            "verification", "ux-review", "product-acceptance")


def release(req, state):
    if pending(state):
        raise ValueError("仍有界面专项发现尚未复验")
    reviews = state.get("page_reviews", {})
    for stage in _build_stages(reviews):
        record = reviews.get(stage)
        if not record or record["build"] != state["build_commit"] or stage not in state["completed"]:
            raise ValueError(f"缺少当前构建的页面核对 {stage}")
        if record.get("unverified_pages"):
            raise ValueError("仍有未验证页面，不能建议放行")
        for path, checksum in record["screens"].items():
            if evidence_files.digest(_local(req, path)) != checksum:
                raise ValueError(f"页面证据变动 {path}，须重新核对")


def report(state):
    reviews = state.get("page_reviews", {})
    rows = ["", "## 原始需求与页面验收", "", "| 页面 | 条款 | 工程自查 | 独立评审 | QA | 体验 | 产品 |",
            "| --- | --- | --- | --- | --- | --- | --- |"]
    for key, clause in state["flags"]["page_ids"].items():
        cells = []
        for stage in _build_stages(reviews):
            record = reviews.get(stage, {})
            if (stage in state["completed"] and record.get("build") == state["build_commit"]
                    and key in record.get("unverified_pages", {})):
                cells.append("未验证")
                continue
            source = record.get("inherited", {}).get(key)
            result = f"继承 {source[:12]}" if source else "通过"
            cells.append(result if stage in state["completed"] and record.get("build") == state["build_commit"]
                         and key in record.get("rows", {}) else "待核对")
        rows.append(f"| {key} | {clause} | " + " | ".join(cells) + " |")
    return rows
