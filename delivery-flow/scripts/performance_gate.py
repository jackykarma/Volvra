"""把性能目标固定在用例中。首轮预检描述测量条件，只有本版实测能支持放行。"""
import json
import math
import operator
import re

import document_history
from quality_gates import meaningful


OPS = {"<=": operator.le, "<": operator.lt, ">=": operator.ge, ">": operator.gt}


def _number(value):
    return type(value) is int or type(value) is float and math.isfinite(value)


def validate_spec(label, spec):
    """入口条款和测试用例共用同一套测量条件。"""
    if (not isinstance(spec, dict)
            or set(spec) != {"metric", "unit", "op", "target", "environment", "samples"}
            or not all(meaningful(spec[k]) for k in ("metric", "unit"))
            or not isinstance(spec["op"], str) or spec["op"] not in OPS or not _number(spec["target"])
            or type(spec["samples"]) is not int or spec["samples"] < 1
            or spec["environment"] not in ("physical", "emulator", "host")):
        raise ValueError(f"{label} 请核对性能指标、单位、比较符、目标值、环境和测量次数")


def criterion(case, body, files):
    lines = re.findall(r"^-[ \t]*性能[：:][ \t]*(.*)$", body, re.M)
    if not lines:
        return None
    try:
        line, = lines
        spec = json.loads(line)
    except ValueError:
        raise ValueError(f"{case} 性能条件须为单行 JSON，见 docs/design/routing-facts.md") from None
    validate_spec(case, spec)
    if "readback" not in files:
        raise ValueError(f"{case} 性能用例需要回读，按实际情况选择 data、api 或 device 取证")
    return spec


def resources_for(spec, device, resources):
    """按性能用例收窄选机范围，不改变已经登记的限制。"""
    required = spec["environment"]
    if required == "host":
        if device is not None:
            raise ValueError("主机性能用例不能绑定移动设备")
        return resources
    if device is None or resources.get("devices", "auto") not in ("auto", required):
        raise ValueError("请按性能计划绑定对应测试设备，设备不在允许范围内时登记未验证")
    if required == "physical":
        device.physical_only = True
    elif device.physical_only:
        raise ValueError("限真机用例不能使用模拟器")
    return {**resources, "devices": required}


def compare(state, spec, path):
    """缺测与测出超限分开。前者抛 ValueError，后者返回 False，失败不能被后续重试抹掉。"""
    data = json.loads(path.read_text(encoding="utf-8-sig"))
    result = data.get("performance") if isinstance(data, dict) else None
    if (not isinstance(result, dict) or result.get("build") != state["build_commit"]
            or any(result.get(k) != spec[k] for k in ("metric", "unit"))):
        raise ValueError("readback.json 的 performance 须与当前构建、指标和单位一致")
    route = state["routing"]
    groups = ["candidate"]
    if route["existing_code"]:
        baseline = route.get("baseline_commit")
        if not baseline or result.get("baseline_build") != baseline or baseline == result["build"]:
            raise ValueError("存量性能对比须绑定入口基准提交和本次提测提交")
        groups.append("baseline")
    for key in groups:
        values = result.get(key)
        if not isinstance(values, list) or len(values) != spec["samples"] or not all(map(_number, values)):
            raise ValueError(f"性能回读 {key} 须按计划次数给出有限数值")
    return all(OPS[spec["op"]](value, spec["target"]) for value in result["candidate"])


def measured(state, spec, run, path):
    scripts = state.get("case_assets", {}).get(run["case"], {}).get("scripts", [])
    if (run["source"] != "command" or run["exit_code"] != 0
            or run.get("script_run", {}).get("script") not in scripts):
        raise ValueError("性能达标须由 --exec 直接执行用例已登记的测量脚本，不能手工导入")
    environment = run.get("device_kind") or ("host" if not run.get("device") else None)
    if environment != spec["environment"]:
        raise ValueError("性能测量环境与计划不符，不能代替目标环境")
    return compare(state, spec, path)


def check_release(req, state, evidence):
    """在 QA 清单及原件校验后复核，不接受旧版、手工填写或没有规划指标的通过结论。"""
    if "performance" not in state.get("routing", {}):
        return
    cases = [c for c in evidence["cases"] if "performance" in c]
    if not cases:
        raise ValueError("未规划性能指标，不能建议放行。请修订测试计划并实测，或建议不放行")
    current = {r["case"]: r for r in evidence["runs"] if not r.get("superseded")
               and (r["revision"], r["build"]) == (state["revision"], state["build_commit"])}
    for case in cases:
        key = case["id"]
        run = current.get(key)
        if (case["status"] != "passed" or case.get("inherited_from") or not run or run["status"] != "passed"):
            raise ValueError(f"{key} 缺少本构建的性能通过证据，不能建议放行")
        files = [f["path"] for f in run["files"] if f["kind"] == "readback"]
        if len(files) != 1:
            raise ValueError(f"{key} 需要本次测量的 readback.json")
        try:
            path = document_history.local(req, "quality/evidence/" + files[0])
        except document_history.HistoryError as exc:
            raise ValueError(f"{key} 性能回读路径无效") from exc
        if not measured(state, case["performance"], run, path):
            raise ValueError(f"{key} 性能实测未达标，不能建议放行")
