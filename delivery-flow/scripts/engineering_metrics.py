"""工程度量按方案基线比较。评审者用稳定编号跟踪阻塞项和可延期的技术债。"""
import json
import math
import re

import engineering_stability as stability
from evidence_files import local
from quality_gates import specific


def numbers(data, label):
    if not isinstance(data, dict) or not data or not all(
        re.fullmatch(r"[\w.-]+", k) and type(v) in (float, int) and 0 <= v < math.inf
        for k, v in data.items()
    ):
        raise ValueError(f"{label} 须至少有一项具名的非负有限度量")
    return data


def check_limits(plan):
    baseline = numbers(plan.get("baseline"), "baseline")
    limits = numbers(plan.get("limits"), "limits")
    if limits.keys() != baseline.keys():
        raise ValueError("工程基线与上限必须使用相同的指标")
    sources = plan.get("measure_from", {})
    if (not isinstance(sources, dict) or sources.keys() - limits.keys()
            or not all(isinstance(k, str) and k in plan["commands"] for k in sources.values())):
        raise ValueError("measure_from 必须将已登记指标映射到实际检查命令")


def verify_sources(req, eng, results):
    """项目适配器可在真实检查输出中给出指标，避免将作者手填值误当成工具测量值。"""
    values = eng["trend"][-1]["values"]
    sources = eng["measure_from"]
    for kind in set(sources.values()):
        with local(req, results[kind]["log"]).open(encoding="utf-8", errors="replace") as log:
            rows = [line.removeprefix("VOLVRA_METRICS ") for line in log if line.startswith("VOLVRA_METRICS ")]
        if len(rows) != 1:
            raise ValueError(f"{kind} 需输出一行 VOLVRA_METRICS 和度量 JSON")
        measured = numbers(json.loads(rows[0]), kind)
        for name, source in sources.items():
            if source == kind and measured.get(name) != values[name]:
                raise ValueError(f"{kind} 实测 {name} 与实现回执不一致")


def measure(state, receipt):
    eng = state["engineering"]
    baseline, limits = eng["baseline"], eng["limits"]
    values = numbers(receipt.get("measurements"), "measurements")
    if values.keys() != baseline.keys():
        raise ValueError("实测指标与本轮方案的工程基线不一致")
    # 混合工程只允许旧代码的指标沿用存量基线，新增模块使用零基线。
    delta = {k: values[k] - v for k, v in baseline.items()}
    worse = [k for k in values if values[k] > limits[k] and
             (eng["scope"] == "new" or k.startswith("new.") or delta[k] > 0)]
    if worse:
        raise ValueError(f"工程指标超过项目上限且无存量豁免：{worse}")
    eng["trend"].append({
        "revision": state["revision"], "round": eng["round"], "commit": receipt["commit"],
        "baseline": baseline, "limits": limits, "values": values, "delta": delta,
        "sources": eng["measure_from"], "checked": False,
    })


def open_items(eng):
    return {k: v for k, v in eng["issues"].items() if "resolution" not in v}


def review(eng, receipt, report):
    """只有独立评审者可确认修复。未解决的阻塞项跨提交、跨修订保留。"""
    fixes = receipt.get("resolved", {})
    findings = receipt.get("findings")
    if not isinstance(findings, list) or not isinstance(fixes, dict):
        raise ValueError("独立工程评审须提交 findings 列表，resolved 为编号与复验证据的映射")
    pending = open_items(eng)
    references = set(re.findall(r"(?<![A-Za-z0-9_-])ENG-[0-9]+(?![A-Za-z0-9_-])", report))
    for key, evidence in fixes.items():
        if key not in pending or not specific(evidence) or key not in references:
            raise ValueError(f"{key} 未登记、已处理或缺少报告引用及复验证据")
        pending[key]["resolution"] = {"commit": receipt["commit"], "evidence": evidence}
    for item in findings:
        if not isinstance(item, dict) or item.get("level") not in ("blocker", "debt"):
            raise ValueError("工程发现须分为 blocker 或 debt")
        key = item.get("id")
        if (not isinstance(key, str) or not re.fullmatch(r"ENG-[0-9]+", key)
                or key in eng["issues"] or key not in references):
            raise ValueError("新发现须有唯一 ENG-数字 编号，且在评审报告中引用")
        required = {"location", "evidence", "change", "benefit", "risk", "verify"}
        if eng.get("stability_version") == 1 and "stability" in item:
            stability.bind_finding(eng, item)
            required.add("stability")
        if item["level"] == "debt":
            required.update(("owner", "trigger"))
        if not all(specific(item.get(k)) for k in required - {"stability"}) or set(item) - required - {"id", "level"}:
            raise ValueError(f"{key} 需填写 {sorted(required)}，不能添加自定义处理状态")
        eng["issues"][key] = {**item, "commit": receipt["commit"], "round": eng["round"]}
    blockers = [k for k, v in open_items(eng).items() if v["level"] == "blocker"]
    if receipt["verdict"] == "pass" and blockers:
        raise ValueError(f"工程评审仍有阻塞项 {blockers}，请逐项复验")
    if set(blockers) - references or references - eng["issues"].keys():
        raise ValueError("工程报告需逐项引用未结阻塞项，且不能出现未登记的发现编号")
    if receipt["verdict"] == "fail" and not blockers:
        raise ValueError("工程评审退回须给出可复核的阻塞项")


def summary(eng):
    pending = open_items(eng)
    return {"trend": eng["trend"], "reviews": eng["reviews"], "issues": eng["issues"],
            "open_debt": [k for k, v in pending.items() if v["level"] == "debt"],
            "blockers": [k for k, v in pending.items() if v["level"] == "blocker"],
            "checks": eng.get("results", {})}


def report(eng):
    lines = ["", "## 工程质量"]
    for entry in eng["trend"]:
        measured = "、".join(f"{name} {value}（比基线 {entry['delta'][name]:+g}，上限 {entry['limits'][name]}）"
                             for name, value in entry["values"].items())
        lines.append(f"- 第 {entry['round']} 轮 {entry['commit'][:7]}，{measured}")
    for item in eng["reviews"]:
        result = "通过" if item["verdict"] == "pass" else "退回"
        lines.append(f"- 独立工程评审 {item['commit'][:7]} {result}")
    for key, item in eng["issues"].items():
        label = "阻塞" if item["level"] == "blocker" else f"技术债（{item['owner']}，{item['trigger']}）"
        if "resolution" in item:
            label = f"已复验 {item['resolution']['commit'][:7]}"
        lines.append(f"- {key} {label} {item['location']}，{item['change']}")
    for name, result in eng.get("results", {}).items():
        lines.append(f"- {name} {result['status']}，{result['log']}")
    return lines
