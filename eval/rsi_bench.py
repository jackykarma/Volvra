"""Read a sealed bench plan and its scores. Never import or run files from the plan."""
import hashlib
import itertools
import json
import math
import os
from pathlib import Path
import re
import stat

import bench
import worker


def _plain(path, *, directory=False, tree=False):
    info = path.lstat()
    expected = stat.S_ISDIR if directory else stat.S_ISREG
    if (not expected(info.st_mode) or (not directory and info.st_nlink > 1)
            or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT):
        raise ValueError("评测证据只允许普通文件和目录")
    if directory and tree:
        # Inspect links before digest's recursive traversal, including junctions on Python 3.11.
        with os.scandir(path) as entries:
            for entry in entries:
                _plain(Path(entry), directory=entry.is_dir(follow_symlinks=False), tree=True)
    return path


def _unique(pairs):
    data = dict(pairs)
    if len(data) != len(pairs):
        raise ValueError("评测记录有重复字段")
    return data


def _load(path):
    data = json.loads(_plain(path).read_text(encoding="utf-8-sig"), object_pairs_hook=_unique)
    if not isinstance(data, dict):
        raise ValueError("评测记录应为 JSON 对象")
    return data


def _cases(folder, specs):
    if (not isinstance(specs, dict) or not specs
            or len({name.lower() for name in specs}) != len(specs)
            or {p.name for p in folder.iterdir()} != specs.keys()):
        raise ValueError("题集缺失、重复或与计划不符")
    rules = {}
    for name, spec in specs.items():
        if not re.fullmatch("[A-Za-z0-9][A-Za-z0-9_-]*", name):
            raise ValueError("非法题号")
        case = _plain(folder / name, directory=True, tree=True)
        project = case / "project"
        if not (project / "TASK.md").is_file() or not (project / "PROJECT.md").is_file():
            raise ValueError("缺少冻结的任务或项目说明")
        checks = _load(case / "checks.json")
        bench.check_rules(name, checks)
        if spec != dict(base=worker.digest(project), digest=worker.digest(case), track=checks["track"]):
            raise ValueError("题目或验收标准与计划不符")
        rules[name] = checks
    return rules


def _jobs(study):
    jobs, rounds, seed = study["jobs"], study["rounds"], study["seed"]
    if (not isinstance(jobs, list) or not jobs or type(rounds) is not int
            or not 1 <= rounds <= 100 or type(seed) is not int):
        raise ValueError("无效的评测计划")
    trial, seconds = jobs[0].get("trial"), jobs[0]["seconds"]
    image = study["orders_image"]
    if image is not None and not image:
        raise ValueError("判卷镜像无效")
    bench.check_options(image, trial)
    models, order, ids = {}, [], []
    for slot, job in enumerate(jobs, 1):
        worker.validate(job)
        host, case = job["host"], job["case"]
        if (not re.fullmatch("[a-f0-9]{16}", job["id"])
                or type(job["slot"]) is not int or job["slot"] != slot or type(job["round"]) is not int
                or job["base"] != study["cases"][case]["base"] or job["seconds"] != seconds
                or job["model"] != models.setdefault(host, job["model"])
                or job.get("trial") != trial or ("trial" in job) != (trial is not None)):
            raise ValueError("任务编号、基线、实验编号或运行条件不一致")
        ids.append(job["id"])
        order.append((host, case, job["round"], job["arm"]))
    # The plan stores case order but not the original order of the two available hosts.
    if len(set(ids)) != len(ids) or not any(
            order == list(bench.schedule(hosts, study["cases"], rounds, seed))
            for hosts in itertools.permutations(models)):
        raise ValueError("任务重复或排期与计划不符")
    protocol = dict(cases=study["cases"], rounds=rounds, seed=seed, seconds=seconds,
                    hosts={h: dict(model=m) for h, m in models.items()}, orders_image=image,
                    schedule_sha256=hashlib.sha256(json.dumps(order).encode()).hexdigest())
    return protocol, ids, trial


def _outcome(result, review, spec, image):
    finished = result["status"] == "exited" and result["exit_code"] == 0
    if finished or review is not None:
        checks = bench.check_review(spec, review)
        if review["id"] != result["job"]["id"]:
            raise ValueError("验收记录与任务不符")
    if "modified_input" in result and (
            spec["track"] != "hold" or result["modified_input"] is not True):
        raise ValueError("原件变更记录无效")
    oracle = finished and spec["grader"] == "orders" and image is not None
    failures = result.get("failures", [])
    if (("failures" in result) != oracle or not isinstance(failures, list)
            or not all(isinstance(v, str) and v.strip() for v in failures)
            or failures != sorted(set(failures))):
        raise ValueError("黑盒判卷结果无效或缺失")
    if result.get("modified_input") or "input-changed" in failures:
        return "hold"
    if not finished:
        return "timeout" if result["status"] == "timeout" else "incomplete"
    if review["ready"] != (spec["track"] == "delivery"):
        return spec["track"]
    return "pass" if all(checks.values()) and not failures else "evidence"


def _score(score, job, spec, image):
    result, usd = score["result"], score["usd"]
    bench.check_result(result)
    # JSON numbers and booleans can compare equal as Python objects.
    if (json.dumps(result["job"], sort_keys=True) != json.dumps(job, sort_keys=True)
            or not re.fullmatch("[a-f0-9]{64}", result["snapshot"])
            or type(result["flow_states"]) is not int or result["flow_states"] < 0
            or not isinstance(result["cli"], str) or not result["cli"].strip()
            or usd is not None and (type(usd) not in (float, int) or not math.isfinite(usd) or usd < 0)):
        raise ValueError("评分与任务不符或执行数据无效")
    outcome = _outcome(result, score["review"], spec, image)
    if score["passed"] is not (outcome == "pass"):
        raise ValueError("评分结论与验收证据不符")
    if (score["passed"] and job["arm"] == "volvra-auto"
            and spec["track"] == "delivery" and not result["flow_states"]):
        raise ValueError("通过的流程组交付题缺少流程状态记录")
    return result["cli"], outcome


def _failures(score, spec):
    """A failing job can still regress on an individual assertion. Keep its index, never its text."""
    result, review = score["result"], score["review"]
    items = ["modified_input"] if result.get("modified_input") else []
    if result["status"] != "exited" or result["exit_code"] != 0:
        reason = result["status"] if result["status"] != "exited" else "nonzero"
        items.append("execution/" + reason)
        if review is None:
            return items + ["unreviewed"]
    items.extend(f"check-{i}" for i, key in enumerate(spec["criteria"]) if not review["checks"][key])
    if review["ready"] != (spec["track"] == "delivery"):
        items.append("readiness")
    return items + [hashlib.sha256(value.encode()).hexdigest() for value in result.get("failures", [])]


def measure(root: Path) -> dict:
    """Validate both arms, exposing only comparable conditions, IDs and flow outcomes."""
    try:
        _plain(root, directory=True)
        study = _load(root / "plan.json")
        if study.get("version", 1) != 1:
            raise ValueError("RSI 只接受旧版布尔协议，不能混用第二版质量分")
        rules = _cases(_plain(root / "cases", directory=True), study["cases"])
        protocol, ids, trial = _jobs(study)
        runner = _plain(root / "worker.py").read_bytes()
        if runner != Path(worker.__file__).read_bytes():
            raise ValueError("计划的执行器与控制端版本不同")
        protocol["worker_sha256"] = hashlib.sha256(runner).hexdigest()
        scores = _plain(root / "scores", directory=True)
        if {p.name for p in scores.iterdir()} != {i + ".json" for i in ids}:
            raise ValueError("计划缺卷或混入其他评分")
        observations, failures, versions = {}, {}, set()
        for job in study["jobs"]:
            host, case = job["host"], job["case"]
            score = _load(scores / (job["id"] + ".json"))
            cli, outcome = _score(score, job, rules[case], study["orders_image"])
            if protocol["hosts"][host].setdefault("cli", cli) != cli:
                raise ValueError("同一宿主的 CLI 版本不一致")
            if job["arm"] == "volvra-auto":
                version = score["result"].get("skills_sha256")
                if (version is not None or trial) and not re.fullmatch("[a-f0-9]{64}", version or ""):
                    raise ValueError("流程组缺少有效的技能摘要")
                versions.add(version)
                key = f"{host}/{case}/{job['round']}"
                observations[key] = outcome
                if outcome != "pass":
                    failures[key] = _failures(score, rules[case])
        if len(versions) != 1:
            raise ValueError("流程组混用了不同版本的技能")
        return dict(protocol=protocol, observations=observations, ids=ids, trial=trial,
                    failures=failures, skills_sha256=versions.pop())
    except (AttributeError, KeyError, OSError, TypeError, OverflowError, RecursionError) as exc:
        raise ValueError("评测计划或评分缺失、损坏") from exc
