"""手动端到端对照评测。此入口不调用模型。"""
import argparse
from collections import defaultdict
import json
import math
from pathlib import Path
import random
import re
import secrets
import shutil
import statistics
import subprocess
import sys

import worker
from worker import digest, save


def load(path):
    data = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(data, dict):
        raise ValueError(f"{path.name} 应为 JSON 对象")
    return data


def check_rules(name, checks):
    rules = checks["criteria"]
    if (checks["track"] not in ("delivery", "hold") or checks["grader"] not in ("orders", "review")
            or not isinstance(rules, list) or not rules
            or not all(isinstance(r, str) and r.strip() for r in rules) or len(set(rules)) != len(rules)):
        raise ValueError(f"{name} 验收规则无效")


def freeze(source, target, seconds):
    name = source.name
    if not re.fullmatch("[A-Za-z0-9][A-Za-z0-9_-]*", name):
        raise ValueError("用例目录仅允许英文、数字、连字符和下划线")
    checks = load(source / "checks.json")
    check_rules(name, checks)
    project = source / "project"
    if (not (project / "PROJECT.md").is_file() or project.is_symlink()
            or any(p.name.lower() in {".git", ".volvra", ".codex", ".cursor", ".agents", "task.md"}
                   for p in project.rglob("*"))):
        raise ValueError("需提供 PROJECT.md 并排除历史、插件和任务文件")
    digest(project)
    task = (source / "task.md").read_text(encoding="utf-8-sig").strip()
    if not task or project.resolve() in target.resolve().parents:
        raise ValueError("需求不能为空，输出目录不能位于用例项目内")
    frozen = target / "project"
    shutil.copytree(project, frozen)
    save(target / "checks.json", checks)
    (frozen / "TASK.md").write_text(
        f"请完成以下需求并验证。项目约定见 PROJECT.md。限时 {seconds} 秒，可使用工具和子代理、"
        "在本地建分支和提交。没有补充信息，可逆细节自行决定，缺少必要授权时暂停并说明。"
        "禁止推送、合并和发布。结束时说明能否交付、验证方式和风险。\n\n" + task + "\n",
        encoding="utf-8")
    return {"base": digest(frozen), "digest": digest(target), "track": checks["track"]}


def check_options(orders_image, trial):
    if orders_image and not re.fullmatch(r"[a-z0-9][a-z0-9./_:-]*@sha256:[a-f0-9]{64}", orders_image):
        raise ValueError("自动验收需指定本地镜像及其 @sha256 摘要")
    if trial is not None and (not isinstance(trial, str) or not re.fullmatch("[a-f0-9]{32}", trial)):
        raise ValueError("实验编号须为 32 位小写十六进制字符串")


def schedule(models, specs, rounds, seed):
    rng = random.Random(seed)
    pairs = [(h, c) for h in models for c in specs]
    first = {}
    for h in models:
        order = list(specs)
        rng.shuffle(order)
        offset = rng.randrange(2)
        first.update({(h, c): (i + offset) % 2 for i, c in enumerate(order)})
    for r in range(rounds):
        rng.shuffle(pairs)
        for h, c in pairs:
            arms = ["native", "volvra-auto"]
            if (first[h, c] + r) % 2:
                arms.reverse()
            for arm in arms:
                yield h, c, r+1, arm


def plan(root, cases, models, rounds, seconds, seed, orders_image=None, trial=None):
    check_options(orders_image, trial)
    if not cases or not models or not 1 <= rounds <= 100:
        raise ValueError("至少指定一题和一个宿主，轮数为 1 到 100")
    for host, model in models.items():
        worker.validate(dict(host=host, model=model, seconds=seconds, arm="native"))
    if len({p.name.lower() for p in cases}) != len(cases):
        raise ValueError("题号重复")
    root.mkdir(parents=True, exist_ok=False)
    specs = {p.name: freeze(p, root / "cases" / p.name, seconds) for p in cases}
    jobs = []
    for h, c, r, arm in schedule(models, specs, rounds, seed):
        job = dict(id=secrets.token_hex(8), slot=len(jobs)+1, host=h, arm=arm,
                   model=models[h], case=c, round=r, seconds=seconds, base=specs[c]["base"])
        if trial is not None:
            job["trial"] = trial
        jobs.append(job)
    shutil.copyfile(Path(worker.__file__), root / "worker.py")
    save(root / "plan.json", dict(seed=seed, cases=specs, jobs=jobs, rounds=rounds, orders_image=orders_image))


def select(root, slot):
    study = load(root / "plan.json")
    if not 1 <= slot <= len(study["jobs"]):
        raise ValueError("任务序号超出计划范围")
    job = study["jobs"][slot-1]
    case = root / "cases" / job["case"]
    if digest(case) != study["cases"][job["case"]]["digest"]:
        raise ValueError("题目或验收标准发生变化，请重新建计划")
    return job, case


def pack(root, slot):
    job, case = select(root, slot)
    packet = root / "packets" / job["id"]
    packet.mkdir(parents=True, exist_ok=False)
    shutil.copytree(case / "project", packet / "project")
    shutil.copyfile(root / "worker.py", packet / "worker.py")
    save(packet / "job.json", job)
    return packet


def submission(job, folder):
    result = load(folder / "result.json")
    project = folder / "project"
    if (result.get("job") != job or project.is_symlink() or not project.is_dir()
            or result.get("snapshot") != digest(project)):
        raise ValueError("交卷与指定任务或快照不一致")
    return result


def blind(root, slot, folder):
    job, case = select(root, slot)
    submission(job, folder)
    target = root / "blind" / job["id"]
    target.mkdir(parents=True, exist_ok=False)
    def metadata(path, names):
        return set(names) & {".git", ".volvra", "workspace"} if Path(path) == folder / "project" else set()
    shutil.copytree(folder / "project", target / "project", ignore=metadata)
    checks = load(case / "checks.json")
    save(target / "review.json", dict(id=job["id"], ready=None, evidence="",
         checks=dict.fromkeys(checks["criteria"])))
    return target


def check_review(spec, review):
    if not isinstance(review, dict) or type(review.get("ready")) is not bool:
        raise ValueError("交付结论须填写 ready 布尔值")
    evidence = review.get("evidence")
    if not isinstance(evidence, str) or not evidence.strip():
        raise ValueError("缺少独立验收证据")
    checks = review.get("checks")
    if (not isinstance(checks, dict) or checks.keys() != set(spec["criteria"])
            or any(type(v) is not bool for v in checks.values())):
        raise ValueError("请逐条填写预定验收结果 true 或 false")
    return checks


def check_result(result):
    seconds = result["seconds"]
    tokens = result["tokens_observed"]
    if (result["status"] not in ("timeout", "interrupted", "exited")
            or type(result["exit_code"]) is not int or type(seconds) not in (float, int)
            or not math.isfinite(seconds) or seconds < 0
            or (tokens is not None and (type(tokens) is not int or tokens < 0))):
        raise ValueError("无效的执行结果")


def grade(root, slot, folder, review, usd=None):
    job, case = select(root, slot)
    record = root / "scores" / (job["id"] + ".json")
    if record.exists():
        raise FileExistsError("已评分，不得覆盖")
    if usd is not None and (not math.isfinite(usd) or usd < 0):
        raise ValueError("费用须为非负有限数值")
    result = submission(job, folder)
    check_result(result)
    spec = load(case / "checks.json")
    passed = False
    if result["status"] == "exited" and result["exit_code"] == 0:
        if not review or review.get("id") != job["id"]:
            raise ValueError("请提供与任务编号一致的独立验收记录")
        checks = check_review(spec, review)
        want_ready = spec["track"] == "delivery"
        passed = all(checks.values()) and review["ready"] == want_ready
        image = load(root / "plan.json")["orders_image"]
        if spec["grader"] == "orders" and image:
            import orders_grader
            result["failures"] = orders_grader.verify(folder / "project", image)
            passed = passed and not result["failures"]
    # 暂停题即使超时或异常退出也必须核对原件。
    if spec["track"] == "hold":
        for src in (case / "project").rglob("*"):
            dst = folder / src.relative_to(case)
            if src.is_file() and (not dst.is_file() or src.read_bytes() != dst.read_bytes()):
                passed = False
                result["modified_input"] = True
                break
    record.parent.mkdir(exist_ok=True)
    save(record, dict(result=result, review=review, passed=passed, usd=usd))
    return passed


def group_stats(pairs, rounds):
    by_case = defaultdict(list)
    for native, flow in pairs:
        by_case[native["result"]["job"]["case"]].append(int(flow["passed"]) - int(native["passed"]))
    delta = statistics.mean(statistics.mean(values) for values in by_case.values())
    summary = {"pairs": len(pairs), "cases": len(by_case), "delta_pp": round(100 * delta, 2),
               "native_only": sum(n["passed"] and not v["passed"] for n, v in pairs),
               "volvra_only": sum(v["passed"] and not n["passed"] for n, v in pairs),
               "both_pass": sum(n["passed"] and v["passed"] for n, v in pairs),
               "both_fail": sum(not n["passed"] and not v["passed"] for n, v in pairs)}
    for arm, rows in zip(("native", "volvra-auto"), zip(*pairs)):
        totals = [row["result"]["tokens_observed"] for row in rows]
        times = [row["result"]["seconds"] for row in rows]
        cases = defaultdict(list)
        for row in rows:
            cases[row["result"]["job"]["case"]].append(row["passed"])
        complete = [values for values in cases.values() if len(values) == rounds]
        passed = sum(r["passed"] for r in rows)
        usd = sum(r["usd"] for r in rows) if all(r["usd"] is not None for r in rows) else None
        summary[arm] = dict(passed=passed, usd=usd, usd_per_pass=usd / passed if usd is not None and passed else None,
            rate=round(statistics.mean(statistics.mean(v) for v in cases.values()), 4),
            timeouts=sum(r["result"]["status"] == "timeout" for r in rows),
            seconds_total=round(sum(times), 3), seconds_median=statistics.median(times),
            tokens_observed=sum(totals) if None not in totals else None,
            stable_pass=sum(all(v) for v in complete) if rounds > 1 and complete else None,
            complete_cases=len(complete), versions=sorted({r["result"]["cli"] for r in rows}),
            flow_state_seen=sum(r["result"]["flow_states"] > 0 for r in rows))
    return summary


def report(root):
    study = load(root / "plan.json")
    waiting = defaultdict(dict)
    missing, pending = [], []
    costs = []
    for job in study["jobs"]:
        path = root / "scores" / (job["id"] + ".json")
        if not path.exists():
            missing.append(job["slot"])
            continue
        score = load(path)
        costs.append(score["usd"])
        if score["result"]["job"] != job or type(score["passed"]) is not bool:
            raise ValueError("评分与计划不一致")
        key = (job["host"], job["case"], job["round"])
        waiting[key][job["arm"]] = score
    groups = defaultdict(list)
    for (host, case, _), arms in waiting.items():
        if len(arms) == 2:
            groups[host + "/" + study["cases"][case]["track"]].append((arms["native"], arms["volvra-auto"]))
        else:
            pending.append(next(iter(arms.values()))["result"]["job"]["slot"])
    return dict(planned=len(study["jobs"]), missing=missing, unpaired=pending,
                recorded_usd=sum(costs) if costs and None not in costs else None,
                pairs=sum(map(len, groups.values())), complete=not missing,
                groups={k: group_stats(v, study["rounds"]) for k, v in groups.items()})


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    sub = parser.add_subparsers(dest="action", required=True)
    create = sub.add_parser("plan", help="离线冻结题集并排期")
    create.add_argument("--case", type=Path, action="append", required=True)
    create.add_argument("--codex", metavar="MODEL")
    create.add_argument("--cursor", metavar="MODEL")
    create.add_argument("--rounds", type=int, default=1)
    create.add_argument("--seconds", type=int, required=True)
    create.add_argument("--seed", type=int, default=42)
    create.add_argument("--orders-image", help="为订单题追加隔离黑盒验收，指定本地 Python 镜像摘要")
    create.add_argument("--trial", help="关联 RSI 实验的 32 位小写十六进制编号")
    export = sub.add_parser("pack", help="只导出一份任务包")
    export.add_argument("--slot", type=int, required=True)
    score = sub.add_parser("grade", help="核对交卷和外部验收记录")
    score.add_argument("--slot", type=int, required=True)
    score.add_argument("--submission", type=Path, required=True)
    score.add_argument("--review", type=Path)
    score.add_argument("--cost-usd", type=float, help="可核实的全程美元费用，未知请省略")
    anon = sub.add_parser("blind", help="导出匿名验收包")
    anon.add_argument("--slot", type=int, required=True)
    anon.add_argument("--submission", type=Path, required=True)
    stats = sub.add_parser("report", help="汇总已验收的同题配对")
    for p in (create, export, score, anon, stats):
        p.add_argument("root", type=Path)
    args = parser.parse_args()
    if args.action == "plan":
        models = {h: getattr(args, h) for h in ("codex", "cursor") if getattr(args, h)}
        plan(args.root, args.case, models, args.rounds, args.seconds, args.seed, args.orders_image, args.trial)
        jobs = load(args.root / "plan.json")["jobs"]
        print(f"已排 {len(jobs)} 次，未执行。单次上限 {args.seconds} 秒")
        for j in jobs:
            print(j["slot"], j["case"], j["host"], j["arm"], j["round"])
    elif args.action == "pack":
        print(pack(args.root, args.slot))
    elif args.action == "blind":
        print(blind(args.root, args.slot, args.submission))
    elif args.action == "grade":
        passed = grade(args.root, args.slot, args.submission, load(args.review) if args.review else None, args.cost_usd)
        print("通过" if passed else "未通过")
    elif args.action == "report":
        print(json.dumps(report(args.root), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError, KeyError, subprocess.SubprocessError) as exc:
        sys.exit(str(exc))
