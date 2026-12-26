"""Volvra 递归自我改进。只在实验目录生成和选择补丁，不启动模型或修改安装。"""
import argparse
import json
from pathlib import Path
import secrets
import sys
import tempfile

from rsi_evidence import ROOT, digest, measure, questions
import rsi_policy as policy
from worker import skill_digest


def source():
    paths = policy.catalog(ROOT)
    texts = {name: (ROOT / path).read_text(encoding="utf-8") for name, path in paths.items()}
    stages = json.loads((ROOT / "delivery-flow/stages.json").read_text(encoding="utf-8"))["stages"]
    files = {}
    for pattern in ("delivery-flow/*.json", "delivery-flow/scripts/*.py", "teams/*/scripts/*.py",
                    "teams/quality/eval/*.py", "teams/quality/eval/cases.json", "eval/*.py", "VERSION"):
        for path in ROOT.glob(pattern):
            if not path.name.startswith("test_"):
                files[path.relative_to(ROOT).as_posix()] = digest(path.read_text(encoding="utf-8"))
    return paths, texts, stages, digest([paths, texts, files])


def local(stages, texts):
    return dict(protocol={"routes": 1}, observations=policy.routes(stages, texts), ids=[])


def score(observations):
    return {"passed": sum(v == "pass" for v in observations.values()), "total": len(observations)}


def json_text(obj):
    return json.dumps(obj, ensure_ascii=False, indent=2, sort_keys=True) + "\n"


class Experiment:
    """每次操作追加一个目录。重放原始判定推导当前最佳版本，不读取可编辑的最佳指针。"""

    def __init__(self, root):
        self.root = root
        self.paths, self.initial, self.stages, self.source_id = source()
        self.versions = [self.initial]
        self.history = []
        self.best = self.stale = 0
        self.ids = set()
        self.tried = set()
        self.pending = self.stop = None
        self.previous = ""

    def open(self):
        folders = sorted(d for d in self.root.iterdir() if not d.name.startswith(".tmp-"))
        if not folders or self.root.is_symlink():
            raise ValueError("找不到 RSI 实验记录")
        for index, folder in enumerate(folders):
            if folder.name != f"{index:03d}" or folder.resolve() != self.root.resolve() / folder.name:
                raise ValueError("实验记录不连续或目录指向外部")
            event = json.loads((folder / "event.json").read_text(encoding="utf-8"))
            artifacts = self.replay(event)
            for path, text in artifacts.items():
                stored = folder / path
                if stored.resolve() != folder.resolve() / path or stored.read_bytes() != text.encode():
                    raise ValueError(f"实验记录或候选已改变 {stored}")
        return self

    def append(self, event):
        event["previous"] = self.previous
        index = len(self.history)
        artifacts = self.replay(event)
        with tempfile.TemporaryDirectory(dir=self.root, prefix=".tmp-") as tmp:
            for path, text in artifacts.items():
                dest = Path(tmp) / path
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_bytes(text.encode())
            # 同一父版本下只允许一个提交者成功。故障时保留上一份完整记录。
            Path(tmp).rename(self.root / f"{index:03d}")

    def replay(self, event):
        if event["previous"] != self.previous:
            raise ValueError("实验记录与上一轮不匹配")
        index = len(self.history)
        op = event["op"]
        record = {"step": index, "op": op, "parent": self.best}
        if not index:
            if op != "start" or event["source"] != self.source_id:
                raise ValueError("实验基线与当前源码不一致，请恢复原版本或另建实验")
            self.config = event["config"]
            self.protocol = event["measurement"]["protocol"]
            self.offline = "routes" in self.protocol
        elif op == "rollback":
            if not self.best and not self.pending:
                raise ValueError("已在基线且没有待测候选")
            self.best = self.history[self.best]["parent"]
            self.stop = "rolled_back"
            self.pending = None
        elif op != "advance" or not self.pending or event["trial"] != self.pending["trial"]:
            raise ValueError("没有匹配的待测候选")

        if op != "rollback":
            data = event["measurement"]
            if data["protocol"] != self.protocol or self.ids.intersection(data["ids"]):
                raise ValueError("评测条件已改变或使用了旧结果")
            self.ids.update(data["ids"])
            observations = data["observations"]
            record.update(observations=observations, score=score(observations), failures=data.get("failures", {}))
            if index:
                proposal = self.pending["proposal"]
                parent = self.history[self.best]
                decision = policy.compare(parent["observations"], observations, proposal["targets"],
                                          previous_failures=parent["failures"], failures=record["failures"])
                record.update(decision=decision, trial=self.pending["trial"], candidate=proposal["skill"])
                if decision["accepted"]:
                    self.best = index
                    self.stale = 0
                else:
                    self.stale += 1
            if self.offline and data != local(self.stages, self.versions[index]):
                raise ValueError("本地路由测量无法重现")
        self.history.append(record)
        self.previous = digest(event)
        self.pending = None
        artifacts = {"event.json": json_text(event)}
        if not self.stop:
            self.prepare(artifacts)
        artifacts["report.json"] = json_text(self.report())
        return artifacts

    def prepare(self, artifacts):
        step = len(self.history) - 1
        observations = self.history[self.best]["observations"]
        texts = self.versions[self.best]
        proposal = policy.propose(observations, self.stages, texts, self.tried)
        if all(v == "pass" for v in observations.values()):
            self.stop = "all_passed"
        elif step >= self.config["limit"]:
            self.stop = "limit"
        elif self.stale >= self.config["patience"]:
            self.stop = "stalled"
        elif not proposal:
            self.stop = "exhausted"
        else:
            self.tried.add((proposal["skill"], proposal["rule"]))
            changed = policy.revise(texts, proposal)
            self.versions.append(changed)
            diff = policy.patch(self.paths, self.initial, changed)
            version = skill_digest(changed)
            trial = digest([self.previous, diff])[:16] + version[:16]
            self.pending = dict(trial=trial, parent=self.best, proposal=proposal,
                                skills_sha256=version, patch=f"{step:03d}/candidate.patch")
            artifacts["candidate.patch"] = diff
            for name in changed:
                if changed[name] != self.initial[name]:
                    artifacts[f"skills/{name}/SKILL.md"] = changed[name]
            for run in range(1, self.protocol.get("quality", {}).get("runs", 0) + 1):
                # 维持原评分器导出的题目与选项顺序。
                artifacts[f"questions/{run}.json"] = json.dumps(questions(trial, run), ensure_ascii=False, indent=2)

    def report(self):
        best = self.history[self.best]
        timeline = [{k: v for k, v in item.items() if k not in {"observations", "failures"}}
                    for item in self.history]
        return dict(source=self.source_id, revision=self.previous, status=self.stop or "awaiting_evidence",
                    mode="routes" if self.offline else "evaluation", limit=self.config["limit"],
                    patience=self.config["patience"], protocols=sorted(self.protocol),
                    best=self.best, best_patch=f"{self.best - 1:03d}/candidate.patch" if self.best else None,
                    score=best["score"], findings=policy.diagnose(best["observations"]),
                    pending=self.pending, history=timeline)


def advance(experiment, trial, **inputs):
    if not experiment.pending or trial != experiment.pending["trial"]:
        raise ValueError("没有匹配的待测候选")
    if experiment.offline:
        if any(inputs.values()):
            raise ValueError("路由实验不接收外部评测")
        data = local(experiment.stages, experiment.versions[-1])
    else:
        data = measure(trial=trial, skills_sha256=experiment.pending["skills_sha256"], **inputs)
    experiment.append(dict(op="advance", trial=trial, measurement=data))


def start(root, offline=False, limit=6, patience=2, **inputs):
    if not 1 <= limit <= 20 or not 1 <= patience <= 20:
        raise ValueError("limit 和 patience 必须在 1 到 20 之间")
    exp = Experiment(root)
    data = local(exp.stages, exp.initial) if offline else measure(skills_sha256=skill_digest(exp.initial), **inputs)
    root.mkdir(parents=True, exist_ok=False)
    exp.append(dict(op="start", source=exp.source_id, measurement=data,
                    config=dict(limit=limit, patience=patience, nonce=secrets.token_hex(16))))
    while offline and exp.pending:
        advance(exp, exp.pending["trial"])
    return exp


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    sub = parser.add_subparsers(dest="op", required=True)
    for op, help_text in [
        ("routes", "离线检查各阶段的 Owner 引用并自动迭代"),
        ("start", "按基线答卷或端到端计划建立实验"),
        ("advance", "复测当前候选，择优保留并自动生成下一轮"),
        ("report", "检查历史、最佳补丁和待测任务"),
        ("rollback", "撤销最近一次保留，取消待测任务并停止实验"),
    ]:
        cmd = sub.add_parser(op, help=help_text, allow_abbrev=False)
        cmd.add_argument("root", type=Path, help="实验目录")
        if op in ("start", "routes"):
            cmd.add_argument("--limit", type=int, default=6, help="最多评测多少个候选")
            cmd.add_argument("--patience", type=int, default=2, help="连续未改善几轮后停止")
        if op in ("start", "advance"):
            cmd.add_argument("--sheets", type=Path, nargs="+", help="按轮次排列的完整质量答卷")
            cmd.add_argument("--profile", help="固定的质量盲测环境标识")
            cmd.add_argument("--bench", type=Path, help="完整已评分的端到端计划目录")
        if op == "advance":
            cmd.add_argument("--trial", required=True, help="当前待测任务标识")
    args = vars(parser.parse_args())
    op, root = args.pop("op"), args.pop("root")
    try:
        if op in ("start", "routes"):
            exp = start(root, offline=op == "routes", **args)
        else:
            exp = Experiment(root).open()
            if op == "advance":
                advance(exp, **args)
            elif op == "rollback":
                exp.append(dict(op="rollback"))
        print(json_text(exp.report()), end="")
    except (OSError, ValueError, KeyError, IndexError, TypeError, AttributeError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main()
