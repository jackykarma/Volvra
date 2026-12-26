"""导出盲测题，按固定题集比较一组或两组独立答卷。"""
import argparse
import hashlib
import json
import sys
from pathlib import Path

TYPES = ("正例", "反例", "边界", "迷惑性错误")
ANSWERS = {
    "pass": "本题所述判断或处置成立", "coverage": "漏掉条件、边界或错误实现",
    "scope": "验证范围与实际影响或结论范围不符", "oracle": "判定规则或断言有误",
    "evidence": "缺少能证明结论的执行材料", "consistency": "报告、版本与原件不一致",
    "independence": "未独立判断", "lifecycle": "缺陷登记或复验流转错误", "decision": "风险或放行决策错误",
}


def load(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def bank():
    result = {}
    for skill, rows in load(Path(__file__).with_name("cases.json")).items():
        for category, (prompt, answer, basis) in zip(TYPES, rows, strict=True):
            key = digest([skill, prompt])[:12]
            if key in result or answer not in ANSWERS or not basis.strip():
                raise ValueError(f"{skill} 存在重复题目、无效答案或缺少依据")
            result[key] = dict(skill=skill, prompt=prompt, type=category, answer=answer, basis=basis)
    return result


def export(cases):
    return {"version": digest([ANSWERS, cases]), "choices": ANSWERS,
            "items": [dict(id=key, skill=c["skill"], prompt=c["prompt"], answer="", reason="")
                      for key, c in sorted(cases.items())]}


def read_answers(cases, sheet, version):
    if not isinstance(sheet, dict) or sheet.get("version") != version or not isinstance(sheet.get("items"), list):
        raise ValueError("答卷格式或题集版本不匹配")
    rows = {}
    for row in sheet["items"]:
        key = row.get("id") if isinstance(row, dict) else None
        if not isinstance(key, str) or key not in cases or key in rows:
            raise ValueError(f"未知或重复题号 {key}")
        if (not isinstance(row.get("answer"), str) or row["answer"] not in ANSWERS
                or not isinstance(row.get("reason"), str) or not row["reason"].strip()
                or any(row.get(k) != cases[key][k] for k in ("skill", "prompt"))):
            raise ValueError(f"核对题目、答案和依据 {key}")
        rows[key] = row
    if rows.keys() != cases.keys():
        raise ValueError("缺少题目，不能比较不完整的答卷")
    return rows


def measure(cases, runs):
    expected = [k for k, c in cases.items() if c["answer"] != "pass"]
    positives = len(expected) * len(runs)
    total = len(cases) * len(runs)
    missed = sum(run[k]["answer"] == "pass" for k in expected for run in runs)
    alarms = sum(run[k]["answer"] != "pass" for k in cases if k not in expected for run in runs)
    wrong = sum(run[k]["answer"] not in ("pass", cases[k]["answer"]) for k in expected for run in runs)
    unstable = sum(len({run[k]["answer"] for run in runs}) > 1 for k in cases)
    return {"total": total, "risks": positives, "missed": missed, "false_alarms": alarms, "wrong_reason": wrong,
            "recall": (positives - missed) / positives if positives else None,
            "false_alarm_rate": alarms / (total - positives) if positives < total else None,
            "accuracy": (total - missed - alarms - wrong) / total,
            "unstable": unstable if len(runs) > 1 else None,
            "stability": (len(cases) - unstable) / len(cases) if len(runs) > 1 else None}


def score(cases, sheets):
    if not sheets:
        raise ValueError("至少需要一份答卷")
    version = export(cases)["version"]
    runs = [read_answers(cases, s, version) for s in sheets]
    result = {"version": version, "runs": len(runs), "overall": measure(cases, runs)}
    for field in ("skill", "type"):
        result["by_" + field] = {
            name: measure({k: c for k, c in cases.items() if c[field] == name}, runs)
            for name in sorted({c[field] for c in cases.values()})}
    result["errors"] = [dict(id=k, run=n, skill=c["skill"], expected=c["answer"], basis=c["basis"],
                             actual=run[k]["answer"], reason=run[k]["reason"])
                        for n, run in enumerate(runs, 1) for k, c in cases.items() if run[k]["answer"] != c["answer"]]
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("export").add_argument("path", type=Path)
    compare = commands.add_parser("score")
    compare.add_argument("sheets", type=Path, nargs="+")
    compare.add_argument("--before", type=Path, nargs="+")
    args = parser.parse_args()
    try:
        cases = bank()
        if args.command == "export":
            with args.path.open("x", encoding="utf-8") as file:
                json.dump(export(cases), file, ensure_ascii=False, indent=2)
            return
        paths = [p.resolve() for p in args.sheets + (args.before or [])]
        if len(paths) != len(set(paths)):
            raise ValueError("不能重复使用同一份答卷")
        result = score(cases, [load(p) for p in args.sheets])
        if args.before:
            if len(args.before) != len(args.sheets):
                raise ValueError("前后应使用相同轮数")
            before = score(cases, [load(p) for p in args.before])
            delta = {k: v - before["overall"][k] for k, v in result["overall"].items() if v is not None}
            result = {"before": before, "after": result, "delta": delta}
        print(json.dumps(result, ensure_ascii=False, indent=2))
    except (OSError, ValueError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main()
