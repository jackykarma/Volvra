"""阶段结论按产物路径定型。只为在途需求和入口评审保留旧文本解析。"""
import json
import re

from evidence_files import RELEASE

VERSION = 2
VERDICTS = ("pass", "fail", "needs-human")
KEYS = ("stage", "attempt", "owner", "verdict", "artifacts", "skipped", "human_decisions", "blocking_issues")


def structured(state):
    return state.get("receipt_version") == VERSION


def _unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"JSON 字段重复：{key}")
        result[key] = value
    return result


def read_receipt(path):
    return parse(path.read_bytes())


def parse(raw):
    return json.loads(raw.decode("utf-8-sig"), object_pairs_hook=_unique)


def options(cfg):
    return {rule["file"]: rule["codes"] for rule in cfg.get("conclusions", [])}


def mirror_error(text, rule, code):
    """报告可只写依据。显式保留结论字段时只接受一个与回执一致的完整枚举。"""
    values = []
    for line in text.splitlines():
        key, sep, value = line.lstrip(" \t>*-").replace("：", ":", 1).partition(":")
        if sep and key.strip("* \t") in rule["labels"]:
            values.append(value.strip("* \t"))
    if not values or values == [rule["codes"][code]]:
        return None
    if len(values) > 1:
        return f"{rule['file']} 中只能有一行{rule['labels'][0]}"
    hint = "模板选项未删除，" if any(" / " in v for v in values) else ""
    return f"{rule['file']} 的结论与回执不符或重复，{hint}请只保留「{rule['codes'][code]}」或另写理由"


def format_errors(req, cfg, receipt):
    if not isinstance(receipt, dict):
        return ["回执必须是 JSON 对象"]
    missing = [key for key in KEYS if key not in receipt]
    if missing:
        return [f"回执缺少字段：{', '.join(missing)}"]
    errors = []
    for field in ("stage", "owner"):
        if not isinstance(receipt[field], str) or not receipt[field].strip():
            errors.append(f"{field} 必须是非空字符串")
    if receipt["verdict"] not in VERDICTS:
        errors.append(f"verdict 必须是 {' / '.join(VERDICTS)} 之一")
    if type(receipt["attempt"]) is not int or type(receipt.get("revision", 0)) is not int:
        errors.append("attempt 和 revision 必须是整数")
    for key in ("skipped", "human_decisions", "blocking_issues"):
        if not isinstance(receipt[key], list) or not all(isinstance(x, dict) for x in receipt[key]):
            errors.append(f"{key} 必须是对象列表")
    if not isinstance(receipt["artifacts"], list) or not all(isinstance(x, str) for x in receipt["artifacts"]):
        errors.append("artifacts 必须是路径列表")
    if errors or receipt["verdict"] == "needs-human":
        return errors
    allowed = options(cfg)
    codes = receipt.get("conclusions", {})
    if not isinstance(codes, dict) or codes.keys() != allowed.keys():
        return [f"conclusions 必须逐项对应本轮产物：{list(allowed)}"]
    for rule in cfg.get("conclusions", []):
        name = rule["file"]
        code = codes[name]
        if not isinstance(code, str) or code not in allowed[name]:
            errors.append(f"conclusions[{name}] 应为 {list(allowed[name])} 之一")
            continue
        path = req / name
        if path.is_file():
            error = mirror_error(path.read_text(encoding="utf-8-sig"), rule, code)
            if error:
                errors.append(error)
    return errors


def check_results(codes, verdict, must_fail, test_statuses, *, tracked=False):
    errors = []
    if RELEASE in codes and "unverified" in test_statuses:
        if codes[RELEASE] == "pass" or (test_statuses == {"unverified"} and codes[RELEASE] != "fail"):
            errors.append("有未验证项不能直接建议放行，全部未验证时只能建议不放行")
    if codes and verdict != "needs-human":
        failed = "fail" in codes.values() or {"failed", "unstable"} & test_statuses or (tracked and must_fail)
        derived = "fail" if failed else "pass"
        if verdict != derived:
            errors.append(f"回执 verdict 为 {verdict}，但产物结论推出 {derived}")
    if must_fail and verdict == "pass":
        errors.append("存在未关闭的阻塞问题，verdict 不能为 pass")
    return errors


def evaluate_conclusion(path, rule, text=None):
    """旧协议允许结论后空格分隔构建号与备注，拒绝把句子前缀认作结论。"""
    if not path.is_file():
        return None, None, f"缺少 {path.name}"
    if text is None:
        text = path.read_text(encoding="utf-8-sig")
    matches = re.finditer(rule["pattern"], text, re.M)
    match = next(matches, None)
    if rule.get("unique") and next(matches, None):
        return None, None, f"{path.name} 中只能有一行{rule.get('label', '准出建议')}"
    if not match:
        return None, None, f"{path.name} 中找不到结论行"
    value = match.group(1).strip().strip("*").strip()
    if " / " in value:
        return None, value, f"{path.name} 的结论仍是模板选项：{value}"
    if "codes" in rule:
        choices = rule["codes"].items()
    else:
        choices = ((result, word) for result in ("pass", "fail") for word in rule[result])
    for code, word in choices:
        if value == word or (not rule.get("exact") and value.startswith((word + " ", word + "** ", word + "（"))):
            return ("fail" if code == "fail" else "pass"), value, None
    return None, value, f"{path.name} 的结论“{value}”不在允许的取值中"


def legacy_results(req, cfg):
    codes, errors = {}, []
    for rule in cfg.get("conclusions", []):
        name = rule["file"]
        result, value, error = evaluate_conclusion(req / name, rule)
        if error:
            errors.append(error)
        elif name == RELEASE and value.startswith("建议有条件放行"):
            codes[name] = "conditional"
        else:
            codes[name] = result
    return codes, errors
