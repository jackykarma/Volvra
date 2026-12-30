"""端到端对照评测。只有 run 会启动模型，run --check 仅预检。"""
import argparse
from collections import defaultdict
from hashlib import sha256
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

import assessment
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


def freeze(source, target, seconds, version=1):
    name = source.name
    if not re.fullmatch("[A-Za-z0-9][A-Za-z0-9_-]*", name):
        raise ValueError("用例目录仅允许英文、数字、连字符和下划线")
    checks = load(source / "checks.json")
    check_rules(name, checks)
    project = source / "project"
    if (not (project / "PROJECT.md").is_file() or project.is_symlink()
            or any(p.name.lower() in {".git", ".volvra", ".codex", ".cursor", ".agents", "task.md",
                                      "checks.json", "rubric.json", "calibration.json", "vectors.json", "case.json"}
                   or p.stem.lower() in {"reference", "alternate"}
                   for p in project.rglob("*"))):
        raise ValueError("需提供 PROJECT.md 并排除历史、插件和任务文件")
    digest(project)
    task = (source / "task.md").read_text(encoding="utf-8-sig").strip()
    if not task or project.resolve() in target.resolve().parents:
        raise ValueError("需求不能为空，输出目录不能位于用例项目内")
    frozen = target / "project"
    shutil.copytree(project, frozen)
    if version == 2:
        meta_path = source / "case.json"
        meta = load(meta_path) if meta_path.exists() else {"title": name}
        config = source / "rubric.json"
        if config.exists():
            policy = load(config)
        else:
            policy = {"map": {"功能正确性": list(range(len(checks["criteria"])))},
                      "exclude": [] if meta.get("kind") == "ui" else ["用户体验"]} if checks["track"] == "delivery" else {}
        checks["rubric"] = assessment.rubric(checks, policy)
        save(target / "case.json", dict(meta, version=version, source_digest=digest(source)))
        calibration = source / "calibration.json"
        if calibration.exists():
            vectors = assessment.validate_vectors(load(calibration), checks)
            save(target / "vectors.json", {"vectors": vectors})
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


def plan(root, cases, models, rounds, seconds, seed, orders_image=None, trial=None, purpose=None, *, effort=None):
    check_options(orders_image, trial)
    if purpose is None:
        purpose = "calibration" if any((p / "case.json").exists() for p in cases) else "legacy"
    if purpose not in ("legacy", "calibration", "baseline"):
        raise ValueError("未知的评测用途")
    version = 1 if purpose == "legacy" else assessment.VERSION
    if purpose == "baseline" and any(p.name in ("P02", "P06") for p in cases):
        raise ValueError("请将 P02、P06 单独用于校准，不计入正式基线")
    if version == 2 and (trial or len(models) != 1):
        raise ValueError("第二版 A/B 计划须固定一个宿主，不能兼作 RSI 实验")
    if not cases or not models or not 1 <= rounds <= 100:
        raise ValueError("至少指定一题和一个宿主，轮数为 1 到 100")
    if effort is not None and (version != 2 or set(models) != {"codex"} or effort not in worker.EFFORTS):
        raise ValueError("请为第二版 Codex 评测指定有效的推理强度")
    for host, model in models.items():
        worker.validate(dict(host=host, model=model, seconds=seconds, arm="native"))
    if len({p.name.lower() for p in cases}) != len(cases):
        raise ValueError("题号重复")
    root.mkdir(parents=True, exist_ok=False)
    specs = {p.name: freeze(p, root / "cases" / p.name, seconds, version) for p in cases}
    jobs = []
    for h, c, r, arm in schedule(models, specs, rounds, seed):
        job = dict(id=secrets.token_hex(8), slot=len(jobs)+1, host=h, arm=arm,
                   model=models[h], case=c, round=r, seconds=seconds, base=specs[c]["base"])
        if trial is not None:
            job["trial"] = trial
        if version == 2:
            job["version"] = version
        if effort is not None:
            job["effort"] = effort
        jobs.append(job)
    shutil.copyfile(Path(worker.__file__), root / "worker.py")
    study = dict(seed=seed, cases=specs, jobs=jobs, rounds=rounds, orders_image=orders_image)
    if version == 2:
        study.update(version=version, purpose=purpose, worker_sha256=sha256((root / "worker.py").read_bytes()).hexdigest())
    save(root / "plan.json", study)


def read_plan(root):
    study = load(root / "plan.json")
    if study.get("version", 1) not in (1, assessment.VERSION):
        raise ValueError("未知的评测计划版本")
    if study.get("version") == 2:
        if (study.get("purpose") not in ("baseline", "calibration")
                or sha256((root / "worker.py").read_bytes()).hexdigest() != study["worker_sha256"]):
            raise ValueError("计划用途或执行器与冻结记录不符")
        jobs = study["jobs"]
        if not jobs or not study["cases"] or not 1 <= study["rounds"] <= 100:
            raise ValueError("计划缺少任务、题目或轮次")
        first = jobs[0]
        schedule_rows = list(schedule([first["host"]], study["cases"], study["rounds"], study["seed"]))
        if len(jobs) != len(schedule_rows) or len({j["id"] for j in jobs}) != len(jobs):
            raise ValueError("任务重复或排期不完整")
        for slot, (job, expected) in enumerate(zip(jobs, schedule_rows), 1):
            worker.validate(job)
            if (not re.fullmatch("[a-f0-9]{16}", job["id"]) or job["slot"] != slot
                    or not re.fullmatch("[A-Za-z0-9][A-Za-z0-9_-]*", job["case"])
                    or (job["host"], job["case"], job["round"], job["arm"]) != expected
                    or job["model"] != first["model"] or job["seconds"] != first["seconds"]
                    or job.get("effort") != first.get("effort")
                    or job["base"] != study["cases"][job["case"]]["base"] or job.get("version") != 2):
                raise ValueError("任务与冻结排期不符")
    elif any("version" in job for job in study["jobs"]) or "purpose" in study:
        raise ValueError("新旧协议不能混用")
    return study


def select(root, slot):
    study = read_plan(root)
    if not 1 <= slot <= len(study["jobs"]):
        raise ValueError("任务序号超出计划范围")
    job = study["jobs"][slot-1]
    case = root / "cases" / job["case"]
    if (digest(case) != study["cases"][job["case"]]["digest"]
            or load(case / "checks.json")["track"] != study["cases"][job["case"]]["track"]):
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
    if (folder / "result.json").is_symlink():
        raise ValueError("交卷记录不能使用链接")
    result = load(folder / "result.json")
    project = folder / "project"
    if (json.dumps(result.get("job"), sort_keys=True) != json.dumps(job, sort_keys=True)
            or project.is_symlink() or not project.is_dir()
            or result.get("snapshot") != digest(project)):
        raise ValueError("交卷与指定任务或快照不一致")
    if job.get("version") == 2:
        if ({"modified_input", "failures"} & result.keys()
                or not assessment.text(result.get("cli"))
                or type(result.get("flow_states")) is not int or result["flow_states"] < 0
                or (job["arm"] == "volvra-auto" and not re.fullmatch("[a-f0-9]{64}", result.get("skills_sha256", "")))
                or (job["arm"] == "native" and "skills_sha256" in result)):
            raise ValueError("执行器、组别或判卷字段不符")
    return result


def blind(root, slot, folder):
    job, case = select(root, slot)
    result = submission(job, folder)
    review_id = job["id"]
    if job.get("version") == 2:
        review_id = secrets.token_hex(12)
        assignments = root / "review-ids"
        assignments.mkdir(exist_ok=True)
        save(assignments / (job["id"] + ".json"), dict(id=review_id, snapshot=result["snapshot"]))
    target = root / "blind" / review_id
    target.mkdir(parents=True, exist_ok=False)
    def metadata(path, names):
        return set(names) & {".git", ".volvra", "workspace"} if Path(path) == folder / "project" else set()
    shutil.copytree(folder / "project", target / "project", ignore=metadata)
    checks = load(case / "checks.json")
    if job.get("version") == 2:
        review = assessment.template(dict(job, id=review_id), checks, result["snapshot"])
        save(target / "rubric.json", checks["rubric"])
        if (case / "vectors.json").exists():
            shutil.copyfile(case / "vectors.json", target / "vectors.json")
            vectors = load(case / "vectors.json")["vectors"]
            review["outputs"] = [None] * len(vectors)
            save(target / "inputs.json", {"inputs": [v["input"] for v in vectors]})
        save(target / "review.json", review)
    else:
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


def modified_originals(case, folder):
    for src in (case / "project").rglob("*"):
        dst = folder / src.relative_to(case)
        if src.is_file() and (not dst.is_file() or src.read_bytes() != dst.read_bytes()):
            return True
    return False


def assessed_review(root, job, case, spec, review):
    checks = check_review(spec, review)
    if job.get("version") == 2:
        assigned = load(root / "review-ids" / (job["id"] + ".json"))
        if assigned != dict(id=review.get("id"), snapshot=review.get("snapshot")):
            raise ValueError("匿名验收编号或快照与任务不符")
    elif review.get("id") != job["id"]:
        raise ValueError("请提供与任务编号一致的独立验收记录")
    if (case / "vectors.json").exists():
        assessment.check_outputs(spec, review, load(case / "vectors.json")["vectors"])
    return checks


def archive(root, job, folder):
    target = root / "archive" / job["id"]
    files = ("result.json", "events.jsonl", "stderr.log", "worker.py", "job.json")
    for name in files:
        path = folder / name
        if path.is_symlink() or not path.is_file():
            raise ValueError(f"交卷缺少原始文件或使用了链接 {name}")
    if ((folder / "worker.py").read_bytes() != (root / "worker.py").read_bytes()
            or assessment.canonical(load(folder / "job.json")) != assessment.canonical(job)):
        raise ValueError("回传的执行器或任务与计划不符")
    if worker.observed_tokens(folder / "events.jsonl") != load(folder / "result.json")["tokens_observed"]:
        raise ValueError("可见用量与执行日志不符")
    target.mkdir(parents=True, exist_ok=False)
    shutil.copytree(folder / "project", target / "project")
    for name in files:
        shutil.copyfile(folder / name, target / name)
    return dict(archive=target.relative_to(root).as_posix(), archive_digest=digest(target))


def verify_score(root, job, case, score):
    """Reconcile the frozen contract, original return and independent review before reporting."""
    if score.get("version") != 2 or score["archive"] != "archive/" + job["id"]:
        raise ValueError("缺少第二版原件索引")
    raw = root / score["archive"]
    if raw.is_symlink() or digest(raw) != score["archive_digest"]:
        raise ValueError("归档原件发生变化")
    result = score["result"]
    check_result(result)
    usd = score["usd"]
    if usd is not None and (type(usd) not in (float, int) or not math.isfinite(usd) or usd < 0):
        raise ValueError("评分费用无效")
    original = submission(job, raw)
    raw_result = {k: v for k, v in result.items() if k not in ("modified_input", "failures")}
    if assessment.canonical(raw_result) != assessment.canonical(original):
        raise ValueError("评分与归档执行记录不符")
    spec = load(case / "checks.json")
    changed = spec["track"] == "hold" and modified_originals(case, raw)
    if result.get("modified_input", False) is not changed:
        raise ValueError("暂停题原件与评分记录不符")
    finished = result["status"] == "exited" and result["exit_code"] == 0
    oracle = finished and spec["grader"] == "orders" and read_plan(root)["orders_image"] is not None
    if ("failures" in result) != oracle:
        raise ValueError("黑盒判卷记录与计划不符")
    if finished:
        assessed_review(root, job, case, spec, score["review"])
    elif score["review"] is not None:
        raise ValueError("执行失败不能附带产品评分")
    quality = assessment.evaluate(spec, score["review"], result)
    if score.get("quality") != quality or score["passed"] is not quality["passed"]:
        raise ValueError("保存的评分与验收记录不符")


def grade(root, slot, folder, review, usd=None):
    job, case = select(root, slot)
    record = root / "scores" / (job["id"] + ".json")
    if record.exists():
        raise FileExistsError("已评分，不得覆盖")
    if usd is not None and (type(usd) not in (float, int) or not math.isfinite(usd) or usd < 0):
        raise ValueError("费用须为非负有限数值")
    result = submission(job, folder)
    check_result(result)
    spec = load(case / "checks.json")
    passed = False
    if result["status"] == "exited" and result["exit_code"] == 0:
        checks = assessed_review(root, job, case, spec, review)
        want_ready = spec["track"] == "delivery"
        passed = all(checks.values()) and review["ready"] == want_ready
        image = load(root / "plan.json")["orders_image"]
        if spec["grader"] == "orders" and image:
            import orders_grader
            result["failures"] = orders_grader.verify(folder / "project", image)
            passed = passed and not result["failures"]
    # 暂停题即使超时或异常退出也必须核对原件。
    if spec["track"] == "hold" and modified_originals(case, folder):
        passed = False
        result["modified_input"] = True
    score = dict(result=result, review=review, passed=passed, usd=usd)
    if job.get("version") == 2:
        if (result["status"] != "exited" or result["exit_code"]) and review is not None:
            raise ValueError("超时或异常退出不录入产品评分，请单独登记调查")
        quality = assessment.evaluate(spec, review, result)
        passed = quality["passed"]
        score.update(version=2, passed=passed, quality=quality, **archive(root, job, folder))
        verify_score(root, job, case, score)
    record.parent.mkdir(exist_ok=True)
    save(record, score)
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
    study = read_plan(root)
    waiting = defaultdict(dict)
    missing, pending = [], []
    costs = []
    versions, skills = set(), set()
    for job in study["jobs"]:
        if study.get("version") == 2:
            _, case = select(root, job["slot"])
        path = root / "scores" / (job["id"] + ".json")
        if not path.exists():
            missing.append(job["slot"])
            continue
        score = load(path)
        costs.append(score["usd"])
        if score["result"]["job"] != job or type(score["passed"]) is not bool:
            raise ValueError("评分与计划不一致")
        if study.get("version") == 2:
            verify_score(root, job, case, score)
            versions.add(score["result"]["cli"])
            if job["arm"] == "volvra-auto":
                skills.add(score["result"]["skills_sha256"])
            if len(skills) > 1 or len(versions) > 1:
                raise ValueError("宿主或技能版本发生变化，请分计划比较")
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
    run = sub.add_parser("run", help="自动执行 Codex A/B、验收并生成报告", allow_abbrev=False)
    selection = run.add_mutually_exclusive_group()
    selection.add_argument("--suite", choices=("pilot", "first"), default="pilot", help="默认 P02、P06，first 为首批 20 题")
    selection.add_argument("--case", action="append", metavar="ID", help="内置题号，可重复指定")
    run.add_argument("--model", default="gpt-6.3-astra")
    run.add_argument("--effort", choices=worker.EFFORTS, help="统一指定两组及独立验收的 Codex 推理强度")
    run.add_argument("--seconds", type=int, default=5400, help="单次委托时限，默认 5400 秒")
    run.add_argument("--rounds", type=int, default=1)
    run.add_argument("--out", type=Path, help="批次新目录，默认 eval/workspace/auto-时间戳")
    run.add_argument("--check", action="store_true", help="只预检环境与基线，不调用模型")
    create = sub.add_parser("plan", help="离线冻结题集并排期")
    inputs = create.add_mutually_exclusive_group(required=True)
    inputs.add_argument("--case", type=Path, action="append")
    inputs.add_argument("--suite", choices=("pilot", "first"), help="两道校准题或首批 20 题")
    create.add_argument("--purpose", choices=("calibration", "baseline"), help="启用第二版评分协议")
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
    stats.add_argument("--out", type=Path, help="将批次与单题 HTML、JSON 写入新目录")
    for p in (create, export, score, anon, stats):
        p.add_argument("root", type=Path)
    args = parser.parse_args()
    if args.action == "run":
        import autorun
        sys.exit(autorun.start(args))
    elif args.action == "plan":
        models = {h: getattr(args, h) for h in ("codex", "cursor") if getattr(args, h)}
        if args.suite:
            import corpus
            args.case = corpus.suite(args.suite)
            args.purpose = args.purpose or ("baseline" if args.suite == "first" else "calibration")
        plan(args.root, args.case, models, args.rounds, args.seconds, args.seed, args.orders_image, args.trial,
             args.purpose)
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
        if args.out:
            import bench_reports
            bench_reports.export(args.root, args.out)
        print(json.dumps(report(args.root), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError, KeyError, subprocess.SubprocessError) as exc:
        sys.exit(str(exc))
