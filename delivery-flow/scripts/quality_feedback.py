"""对人工核实的上线反馈做分组统计。保留每份快照，不改变流程结论或缺陷状态。"""
from datetime import date
from pathlib import Path

from quality_gates import meaningful
from red_lines import RULES

LABELS = {"detection": "已知缺陷发现率", "escape": "缺陷逃逸率", "audit_failure": "验证结论抽检失败率",
          "false_alarm": "缺陷误报率", "reopen": "缺陷重开率", "risk_miss": "风险遗漏率",
          "regression_protection": "回归保护率"}
SKILLS = {p.parent.name.removeprefix("volvra-") for p in
          (Path(__file__).resolve().parents[2] / "teams/quality/skills").glob("volvra-*/SKILL.md")} - {"qa-owner"}


def require(row, *names):
    for key in names:
        if not meaningful(row.get(key)) or row[key].strip() == "无":
            raise ValueError(f"{row.get('id', '反馈')} 缺少 {key}")


def flags(row, *names):
    for key in names:
        if type(row.get(key)) is not bool:
            raise ValueError(f"{row['id']} 的 {key} 应为布尔值")


def check_defect(row, ledger, cases):
    flags(row, "confirmed")
    key = row["id"]
    tracked = ledger["defects"].get(key)
    if tracked and tracked.get("red_lines") and row.get("red_line") not in tracked["red_lines"]:
        raise ValueError(f"{key} 须保留台账关联的红线编号 {tracked['red_lines']}")
    phase = row.get("discovery")
    category = row.get("classification")
    if phase not in ("pre", "post") or (tracked and (phase != "pre" or tracked["severity"] != row["severity"])):
        raise ValueError(f"{key} 发现阶段或级别与缺陷台账不符")
    if not row["confirmed"]:
        if category or phase != "pre" or (tracked and tracked["status"] in ("closed", "deferred")):
            raise ValueError(f"{key} 误报不能同时作为已确认缺陷")
        return
    flags(row, "fixed", "closed", "reopened")
    if tracked and tracked["status"] == "closed" and not row["closed"]:
        raise ValueError(f"{key} 已有独立关单记录")
    if row["reopened"] and not row["closed"]:
        raise ValueError(f"{key} 从未关闭不能计入重开")
    if "protection" not in row or (row["protection"] is not None and not row["fixed"]):
        raise ValueError(f"{key} 仅已修复缺陷可登记回归保护，未保护填 null")
    if row["protection"] is not None:
        require(row, "protection")
    if phase == "post":
        if category not in ("verified", "gap", "missed"):
            raise ValueError(f"{key} 需区分验证过的场景、已声明缺口和未识别风险")
        if category in ("verified", "gap"):
            require(row, "case")
            status = "passed" if category == "verified" else "unverified"
            if cases.get(row["case"]) != status:
                raise ValueError(f"{key} 用例与当前构建的验证结果不符")
    elif category is not None:
        if category != "deferred" or not tracked or tracked["status"] != "deferred":
            raise ValueError(f"{key} 已知延期必须对应准出前的延期单")
    if row["severity"] == "P0":
        require(row, "review", "action", "owner")


def append(state, data, cases, now):
    if not isinstance(data, dict) or data.get("build") != state["build_commit"]:
        raise ValueError("反馈须绑定当前构建")
    require(data, "version", "released_on", "through")
    if date.fromisoformat(data["through"]) < date.fromisoformat(data["released_on"]):
        raise ValueError("观察截止日期早于上线日期")
    ledger = state["quality"]
    history = ledger.get("feedback", [])
    rows = data.get("records")
    if not isinstance(rows, list) or not rows:
        raise ValueError("records 应为非空列表")
    current = {}
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError("每条反馈应为对象")
        require(row, "id", "kind", "skill", "evidence")
        key = row["id"]
        if key != key.strip() or key in current or row["skill"] not in SKILLS or row.get("severity") not in ("P0", "P1", "P2"):
            raise ValueError(f"{key} 编号重复或不规范，或专业技能、级别无效")
        if state["flags"].get("red_line_scope") and "red_line" in row:
            require(row, "red_line")
            if row["red_line"] not in RULES or row["severity"] != "P0":
                raise ValueError(f"{key} 红线记录须使用 R01 至 R08 和 P0")
            if row["kind"] == "defect" and row.get("confirmed") is True:
                flags(row, "false_clearance")
        if (state["flags"].get("red_line_scope") and "false_clearance" in row
                and ("red_line" not in row or row["kind"] != "defect" or row.get("confirmed") is not True)):
            raise ValueError("错误放行判定须关联已确认的红线缺陷")
        if row["kind"] == "injection":
            flags(row, "detected")
        elif row["kind"] == "audit":
            flags(row, "passed")
            require(row, "case")
            if row["case"] not in cases:
                raise ValueError(f"{key} 未指向本版用例")
            if not row["passed"]:
                require(row, "action")
        elif row["kind"] == "defect":
            check_defect(row, ledger, cases)
        else:
            raise ValueError(f"{key} 反馈种类无效")
        current[key] = row
    missing = [k for k, bug in ledger["defects"].items() if bug["status"] != "suggestion"
               and current.get(k, {}).get("kind") != "defect"]
    if missing:
        raise ValueError(f"反馈缺少准出前缺陷 {missing}")
    if history:
        last = history[-1]
        if (any(last[k] != data[k] for k in ("version", "released_on"))
                or date.fromisoformat(data["through"]) <= date.fromisoformat(last["through"])):
            raise ValueError("同一需求只追加相同版本、上线日期且观察期更长的快照")
        immutable = ("kind", "skill", "discovery", "confirmed", "case", "detected", "passed",
                     "red_line", "false_clearance")
        for prev in last["records"]:
            row = current.get(prev["id"])
            if (not row or any(row.get(k) != prev.get(k) for k in immutable)
                    or any(prev.get(k) and prev[k] != row.get(k) for k in ("closed", "reopened", "classification"))):
                raise ValueError(f"不能遗漏历史编号或改写发现、抽检和注入记录 {prev['id']}")
    ledger.setdefault("feedback", []).append(dict(data, recorded_at=now))


def ratio(rows, field, expected=True):
    n = sum(row[field] == expected for row in rows)
    return {"numerator": n, "denominator": len(rows), "rate": round(n / len(rows), 6) if rows else None}


def rates(rows):
    reports = [r for r in rows if r["kind"] == "defect"]
    known = [r for r in reports if r["confirmed"]]
    online = [r for r in known if r["discovery"] == "post" or r.get("classification") == "deferred"]
    return {
        "detection": ratio([r for r in rows if r["kind"] == "injection"], "detected"),
        "escape": ratio(known, "discovery", "post"),
        "audit_failure": ratio([r for r in rows if r["kind"] == "audit"], "passed", False),
        "false_alarm": ratio(reports, "confirmed", False),
        "reopen": ratio([r for r in known if r["closed"]], "reopened"),
        "risk_miss": ratio(online, "classification", "missed"),
        "regression_protection": ratio([{"covered": bool(r["protection"])} for r in known if r["fixed"]], "covered"),
    }


def summary(state):
    data = state["quality"]["feedback"][-1]
    rows = data["records"]
    result = {k: data[k] for k in ("version", "build", "released_on", "through")}
    result["rates"] = rates(rows)
    for field in ("severity", "skill"):
        result["by_" + field] = {key: rates([r for r in rows if r[field] == key])
                                 for key in sorted({r[field] for r in rows})}
    result["actions"] = [{k: r[k] for k in ("id", "owner", "action", "review") if k in r}
                         for r in rows if meaningful(r.get("action"))]
    return result
