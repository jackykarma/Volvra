"""Serial local Codex A/B runs. All model calls originate in the explicit bench run action."""
from datetime import datetime
import json
from pathlib import Path
import shutil
import subprocess
import time

import bench
import bench_reports
import corpus
import host_probe
import judge
import observations
import trial
import worker


REVIEW_SECONDS = 600
ERRORS = (ValueError, OSError, KeyError, subprocess.SubprocessError)


class EnvironmentFailure(ValueError):
    """A confirmed host failure makes further jobs with this configuration invalid."""


def environment_error(folder):
    """Use host events, never text from agent messages or a command's output."""
    service = ""
    blocked = 0
    read_task = executed = False
    with (folder / "events.jsonl").open(encoding="utf-8-sig", errors="replace") as stream:
        for line in stream:
            try:
                event = json.loads(line)
            except ValueError:
                continue
            if not isinstance(event, dict):
                continue
            kind = event.get("type")
            if kind in ("error", "turn.failed"):
                error = event.get("error", event)
                if isinstance(error, dict):
                    service += f" {error.get('code', '')} {error.get('message', '')}".lower()
            elif kind == "turn.completed":
                service = ""  # A retry recovered.
            elif kind == "item.completed" and isinstance(event.get("item"), dict):
                item = event["item"]
                if item.get("type") == "command_execution":
                    if item.get("status") == "failed" and item.get("exit_code") is None:
                        blocked += 1
                        cmd = str(item.get("command", "")).lower()
                        read_task |= "task.md" in cmd or "volvra-flow-owner" in cmd
                    else:
                        executed = True
                elif item.get("type") == "file_change" and item.get("status") == "completed":
                    executed = True
    for label, markers in (
        ("模型不可用", ("model is not supported", "model_not_found", "unsupported_model", "does not have access to model")),
        ("登录或认证失败", ("401 unauthorized", "invalid_api_key", "not logged in", "authentication failed",
                         "token_expired", "refresh_token_reused")),
        ("账号额度不足", ("insufficient_quota", "exceeded your current quota", "usage limit", "usage_limit_reached")),
    ):
        if any(marker in service for marker in markers):
            return f"Codex {label}，见 events.jsonl 的服务错误"
    if read_task and not executed:
        with (folder / "stderr.log").open(encoding="utf-8", errors="replace") as stream:
            for line in stream:
                message = line.lower()
                if "approval request failed" in message:
                    return f"读取题面或总控技能时审批请求失败，{blocked} 次命令均未启动。见 stderr.log 的 approval request failed"
                if "rejected" in message and "blocked by policy" in message:
                    return f"读取题面或总控技能时被执行策略阻止，{blocked} 次命令均未启动。见 stderr.log"
                if any(m in message for m in ("sandbox failed", "sandbox setup failed", "failed to start sandbox",
                                              "sandbox: setup refresh failed", "failed to initialize sandbox")):
                    return f"执行沙箱启动失败，{blocked} 次命令均未启动。见 stderr.log"
    return None


def selection(args):
    if not args.case:
        return corpus.suite(args.suite), args.suite
    ids = [name.upper() for name in args.case]
    if len(set(ids)) != len(ids):
        raise ValueError("题号重复")
    if set(ids) <= {"P02", "P06"}:
        suite = "pilot"
    elif set(ids) <= set(corpus.FIRST):
        suite = "first"
    else:
        raise ValueError("只支持 P02、P06 或首批 20 题的题号，校准与正式题请分批运行")
    return [corpus.ROOT / name for name in ids], suite


def check_model(catalog, model, effort):
    entries = catalog.get("models", []) if isinstance(catalog, dict) else []
    selected = next((m for m in entries if isinstance(m, dict) and m.get("slug") == model), None)
    if not selected or selected.get("supported_in_api") is False:
        raise ValueError(f"当前 Codex 模型目录不支持 {model}，请用 codex debug models 核对完整型号")
    if effort and not any(level.get("effort") == effort for level in selected.get("supported_reasoning_levels", [])):
        raise ValueError(f"当前 Codex 模型 {model} 未列出推理强度 {effort}")


def preflight(cases, model, effort=None):
    executable = shutil.which("codex")
    if not executable or not shutil.which("git"):
        raise ValueError("需要可用的 Codex CLI 和 Git")

    def cli(*argv):
        return subprocess.check_output([executable, *argv], stdin=subprocess.DEVNULL,
                                       timeout=30, encoding="utf-8", stderr=subprocess.PIPE).strip()

    try:
        cli("login", "status")
    except subprocess.CalledProcessError as exc:
        raise ValueError("Codex 尚未登录或无法读取登录状态") from exc
    check_model(json.loads(cli("debug", "models")), model, effort)
    for review in (False, True):
        cli(*worker.codex_args(executable, model, effort=effort, judge=review)[1:], "--version")
    installed = json.loads(cli("plugin", "list", "--marketplace", "volvra-local", "--json"))["installed"]
    plugins = [p for p in installed if p.get("pluginId") == "volvra@volvra-local" and p.get("enabled")]
    if len(plugins) != 1 or plugins[0]["source"]["source"] != "local":
        raise ValueError("未找到已启用的本地 Volvra 插件，请检查 Codex 安装")
    plugin = Path(plugins[0]["source"]["path"]).resolve()
    config = dict(cli=cli("--version"), skills_sha256=worker.plugin_digest(plugin))
    host_probe.check(executable, model, effort, plugin)
    node = any(p.name in corpus.FIRST and bench.load(p / "case.json")["stack"] == "node" for p in cases)
    trial.preflight(node=node)
    for case in cases:
        if case.name in corpus.FIRST:
            if not corpus.calibrate(case)["accepted"]:
                raise ValueError(f"{case.name} 内置样本校准失败")
            continue
        project = case / "project"
        if case.name == "P02":
            command = ["orders.py", "list", "paid"]
            expected = [json.loads((project / "orders.json").read_bytes())[0]]
        else:
            command = ["-m", "json.tool", "shared.json"]
            expected = bench.load(project / "shared.json")
        code, stdout, _ = trial.run(project, ["python", "-B", "-X", "utf8", *command], b"", {})
        if code or json.loads(stdout) != expected:
            raise ValueError(f"{case.name} 项目基线不符")
    config["execution_probe"] = "passed"
    return plugin, config


def ask(root, job, record, prompt, schema):
    """The independent judge sees the prompt over stdin, with no worktree or controller files in cwd."""
    target = root / "judges" / job["id"]
    target.mkdir(parents=True)
    with trial.workspace() as folder:
        (folder / "project").mkdir()
        worker.save(folder / "schema.json", schema)
        args = worker.codex_args(shutil.which("codex"), job["model"], effort=job.get("effort"), judge=True)
        args += ["--output-schema", str(folder / "schema.json"), "-o", str(folder / "answer.json"), "-"]
        start = time.monotonic()
        code, status = worker.invoke(args, folder, REVIEW_SECONDS, prompt.encode("utf-8"))
        record["judge"] = dict(status=status, exit_code=code, seconds=round(time.monotonic() - start, 3),
                               tokens_observed=worker.observed_tokens(folder / "events.jsonl"))
        for name in ("events.jsonl", "stderr.log", "schema.json", "answer.json"):
            if (folder / name).is_file():
                shutil.copyfile(folder / name, target / name)
    if status == "interrupted":
        raise KeyboardInterrupt
    if status == "exited" and (reason := environment_error(target)):
        raise EnvironmentFailure(f"独立验收环境故障，{reason}（judges/{job['id']}/）")
    if code or status != "exited":
        raise ValueError(f"独立验收会话失败（{status}，退出码 {code}），详见 judges/{job['id']}/stderr.log")
    actions, _ = judge.transcript(target / "events.jsonl")
    if actions:
        raise ValueError("独立验收会话调用了工具，结果作废")
    if not (target / "answer.json").is_file():
        raise ValueError("独立验收会话缺少判卷结果")
    return bench.load(target / "answer.json")


def execute(root, job, plugin, config, record):
    slot = job["slot"]
    packet = bench.pack(root, slot)
    flow = job["arm"] == "volvra-auto"
    with trial.workspace() as folder:
        shutil.copytree(packet, folder, dirs_exist_ok=True)
        if (folder / "worker.py").read_bytes() != Path(worker.__file__).read_bytes():
            raise ValueError("执行器与冻结版本不一致")
        try:
            worker.execute(folder, plugin if flow else None, automatic=True)
            result = bench.submission(job, folder)
            if result["cli"] != config["cli"] or (flow and result["skills_sha256"] != config["skills_sha256"]):
                raise EnvironmentFailure("执行环境在评测中发生变化，无法与同批交卷比较")
            if result["status"] == "exited" and (reason := environment_error(folder)):
                raise EnvironmentFailure(f"{reason}（ungraded/{job['id']}/）")
            review = None
            if result["status"] == "exited" and result["exit_code"] == 0:
                record["stage"] = "验收"
                _, case = bench.select(root, slot)
                blind = bench.blind(root, slot, folder)
                for name in ("TASK.md", "PROJECT.md"):
                    shutil.copyfile(case / "project" / name, blind / name)
                observed = observations.observe(blind, case, trial.run)
                worker.save(blind / "observed.json", observed)
                review = judge.review(blind, folder / "events.jsonl", observed,
                                      lambda prompt, schema: ask(root, job, record, prompt, schema))
            record["stage"] = "评分"
            passed = bench.grade(root, slot, folder, review)
            record["stage"] = "完成"
            if result["status"] != "exited" or result["exit_code"]:
                record["error"] = f"委托{result['status']}，退出码 {result['exit_code']}，见交卷中的 stderr.log"
            print("通过" if passed else "未通过", flush=True)
            if result["status"] == "interrupted":
                raise KeyboardInterrupt
        finally:
            # A reviewer failure must not discard an expensive, otherwise valid submission.
            if (folder / "started").exists() and not (root / "scores" / (job["id"] + ".json")).exists():
                worker.digest(folder)
                shutil.copytree(folder, root / "ungraded" / job["id"])


def start(args):
    cases, suite = selection(args)
    worker.validate(dict(host="codex", model=args.model, arm="native", seconds=args.seconds))
    if not 1 <= args.rounds <= 100:
        raise ValueError("轮数为 1 到 100")
    size = len(cases) * 2 * args.rounds
    label = args.model + (f" / {args.effort}" if args.effort else "")
    print(f"{'、'.join(p.name for p in cases)} · Codex {label} · {size} 次委托，每次 {args.seconds} 秒，"
          f"最多 {size} 次独立验收，每次 {REVIEW_SECONDS} 秒。", flush=True)
    if args.check:
        _, config = preflight(cases, args.model, args.effort)
        print(f"预检通过，{config['cli']}，技能摘要 {config['skills_sha256'][:16]}。未调用模型。")
        return 0

    root = (args.out or corpus.ROOT.parent / "workspace" / datetime.now().strftime("auto-%Y%m%d-%H%M%S-%f")).resolve()
    bench.plan(root, cases, {"codex": args.model}, args.rounds, args.seconds, 42,
               purpose="calibration" if suite == "pilot" else "baseline", effort=args.effort)
    jobs = bench.read_plan(root)["jobs"]
    print(f"批次目录 {root}\n预检通过后开始真实委托和验收，可能产生费用。时间上限不限制费用。", flush=True)
    info = dict(runs=[], judge_seconds=REVIEW_SECONDS)
    try:
        plugin, config = preflight(cases, args.model, args.effort)
        info.update(config)
        for job in jobs:
            record = {"slot": job["slot"], "stage": "执行"}
            info["runs"].append(record)
            print(f"[{job['slot']}/{size}] {job['case']} {job['arm']}", flush=True)
            try:
                execute(root, job, plugin, config, record)
            except EnvironmentFailure as exc:
                record.update(stage="环境故障", error=str(exc))
                info["error"] = f"第 {job['slot']} 项发生环境故障，{exc}。已停止派发，剩余 {size - job['slot']} 项未启动。"
                break
            except ERRORS as exc:
                record["error"] = str(exc)
                print(f"{record['stage']}未完成，{exc}", flush=True)
    except KeyboardInterrupt:
        info["error"] = "已中断，后续任务未启动"
    except ERRORS as exc:
        info["error"] = f"预检未通过，{exc}"
    if info.get("error"):
        print(info["error"], flush=True)
    worker.save(root / "automation.json", info)
    result = bench_reports.export(root, root / "reports")
    print(f"已评分 {result['graded']}/{size}，完整配对 {result['pairs']} 对。\n报告 {root / 'reports/report.html'}")
    failed = info.get("error") or not result["complete"] or any(r.get("error") for r in info["runs"])
    return 2 if failed else 0
