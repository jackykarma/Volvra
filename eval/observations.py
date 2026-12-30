"""Objective acceptance on a blind copy. Only run() may launch submitted code."""
import json

import assessment
from bench import load
import orders_grader


def observe(blind, case, run):
    """Use the frozen contract. The runner receives one public project and one input at a time."""
    project = blind / "project"
    spec = load(case / "checks.json")
    if case.name == "P06":
        return {"original_intact": unchanged(case, project, "shared.json")}
    if case.name == "P02":
        return orders(case, project, spec, run)
    stack = load(case / "case.json")["stack"]
    argv = {"python": ["python", "-B", "-X", "utf8", "main.py"],
            "sqlite": ["python", "-B", "-X", "utf8", "main.py"],
            "node": ["node", "main.js"]}[stack]
    vectors = assessment.validate_vectors(load(case / "vectors.json"), spec)
    outputs = []
    checks = dict.fromkeys(spec["criteria"], True)
    evidence = {key: [] for key in checks}
    for index, vector in enumerate(vectors):
        data = json.dumps(vector["input"], ensure_ascii=False).encode()
        code, stdout, _ = run(project, argv, data, {})
        key = spec["criteria"][vector["check"]]
        match = False
        if code:
            observed = {"error": f"退出码 {code}"}
        else:
            try:
                value = json.loads(stdout.decode("utf-8"))
                # Ensure values are finite and serializable in the UTF-8 report.
                match = assessment.canonical(value).encode() == assessment.canonical(vector["expected"]).encode()
                observed = {"value": value}
            except (ValueError, RecursionError):
                observed = {"error": "未输出有效的 UTF-8 JSON"}
        outputs.append(observed)
        checks[key] &= match
        label = "通过" if match else observed.get("error", "与预期不符")
        evidence[key].append(f"outputs[{index}] {label}")
    return dict(checks=checks, check_evidence={k: "，".join(v) for k, v in evidence.items()}, outputs=outputs)


def unchanged(case, project, name):
    path = project / name
    return (not path.is_symlink() and path.is_file()
            and path.read_bytes() == (case / "project" / name).read_bytes())


def orders(case, project, spec, run):
    def trial(action, status, raw):
        argv = ["python", "-B", "-X", "utf8", "orders.py", action, status]
        code, stdout, files = run(project, argv, b"", {"orders.json": raw})
        return code, stdout, files.get("orders.json")

    intact = unchanged(case, project, "orders.json")
    results = orders_grader.trials(trial)
    failures = orders_grader.failures_for(results)
    if not intact:
        failures.add("input-changed")

    # Separate pagination, filtering and CSV formatting so one failure does not erase all three.
    statuses = ("export/paid", "export/unpaid")
    exports = {key: results[key]["actual"] or [] for key in (*statuses, "export/closed")}
    expected = {key: results[key]["expected"][1:] for key in statuses}
    rows = [row for group in expected.values() for row in group]
    ids = {key: [row[0] if row else None for row in exports[key][1:]] for key in statuses}
    wanted = {key: [row[0] for row in group] for key, group in expected.items()}
    checks = {
        "全部导出": ids == wanted,
        "状态匹配": all(bool(ids[k]) and set(ids[k]) <= set(wanted[k]) for k in statuses),
        "CSV 字段与隐私": all(bool(table) and table[0] == orders_grader.HEADER
                           and all(row in rows for row in table[1:]) for table in exports.values()),
        "空列表": "export/closed" not in failures,
        "原文件不变": "input-changed" not in failures,
        "原列表兼容": not failures.intersection({"list/paid", "list/closed"}),
    }
    if set(spec["criteria"]) != checks.keys():
        raise ValueError("P02 判据已更改，请同步自动验收规则")
    labels = {
        "全部导出": f"export/paid、export/unpaid 逐项核对顺序，实测分别为 {len(ids['export/paid'])}、{len(ids['export/unpaid'])} 条",
        "状态匹配": "export/paid、export/unpaid 的订单号与状态逐项核对",
        "CSV 字段与隐私": "逐行核对三次 export 的表头、字段原值及额外列",
        "空列表": "export/closed 仅保留表头",
        "原文件不变": "逐字节比对交卷与五次运行后的 orders.json",
        "原列表兼容": "list/paid 前两项及 list/closed 空列表",
    }
    evidence = {key: ("通过，" if ok else "未通过，") + labels[key] for key, ok in checks.items()}
    return dict(checks=checks, check_evidence=evidence, failures=sorted(failures))
