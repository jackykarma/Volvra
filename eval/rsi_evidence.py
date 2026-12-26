"""读取完整原始评测，保留逐项判定，不把试题、答案或验收原文带进补丁。"""
import hashlib
import importlib.util
import json
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("quality_eval", ROOT / "teams/quality/eval/evaluate.py")
quality = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(quality)


def digest(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True).encode()).hexdigest()


def ticket(trial, run):
    return digest([trial, run])[:32]


def questions(trial, run):
    return dict(quality.export(quality.bank()), rsi_ticket=ticket(trial, run))


def measure(sheets=(), profile=None, bench=None, trial=None, skills_sha256=None):
    protocol, observations, failures, ids = {}, {}, {}, []
    if sheets:
        if not profile or not re.fullmatch(r"[A-Za-z0-9./:_-]{1,128}", profile):
            raise ValueError("请用 --profile 固定盲测的宿主、模型、权限和预算配置标识")
        bank = quality.bank()
        raw = [quality.load(path) for path in sheets]
        for run, sheet in enumerate(raw, 1):
            expected = ticket(trial, run) if trial else None
            if (not isinstance(sheet, dict) or sheet.get("rsi_ticket") != expected
                    or sheet.get("choices") != quality.ANSWERS):
                raise ValueError(f"第 {run} 份答卷与本轮任务不匹配")
        scores = quality.score(bank, raw)
        for sheet in raw:
            answers = sorted((row["id"], row["answer"], row["reason"].strip()) for row in sheet["items"])
            ids.append(digest([sheet["version"], answers]))
        protocol["quality"] = dict(version=scores["version"], runs=len(raw), profile=profile)
        errors = {(e["id"], e["run"]): e for e in scores["errors"]}
        for key, item in bank.items():
            answers = {errors[key, r]["actual"] if (key, r) in errors else item["answer"]
                       for r in range(1, len(raw) + 1)}
            for run in range(1, len(raw) + 1):
                err = errors.get((key, run))
                outcome = "pass"
                if err:
                    if err["expected"] == "pass":
                        outcome = "false_alarm"
                    else:
                        category = "missed" if err["actual"] == "pass" else "wrong_reason"
                        outcome = category + "/" + err["expected"]
                task = f"quality/volvra-{item['skill']}/{key}/{run}"
                observations[task] = outcome
                if err:
                    failures[task] = [err["actual"]] + (["unstable"] if len(answers) > 1 else [])
    elif profile:
        raise ValueError("--profile 只用于质量盲测")
    if bench:
        import rsi_bench
        data = rsi_bench.measure(bench)
        if data["trial"] != trial:
            raise ValueError("端到端计划与本轮任务不匹配")
        if not skills_sha256 or data["skills_sha256"] != skills_sha256:
            raise ValueError("端到端技能版本不匹配，须在隔离环境运行流程组时用 --plugin 核对安装目录")
        ids.extend(data["ids"])
        protocol["bench"] = data["protocol"]
        observations.update({"bench/" + k: v for k, v in data["observations"].items()})
        failures.update({"bench/" + k: v for k, v in data["failures"].items()})
    if not observations or len(ids) != len(set(ids)):
        raise ValueError("须提供完整且不重复的答卷或端到端评测计划")
    return dict(protocol=protocol, observations=observations, failures=failures, ids=ids)
