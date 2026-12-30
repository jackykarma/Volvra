"""Single-use worker. Run only inside a fresh, disposable host profile."""
import argparse
import datetime as dt
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import signal
import subprocess
import sys
import tempfile
import time


def digest(folder):
    h = hashlib.sha256()
    for path in sorted(folder.rglob("*"), key=lambda x: x.relative_to(folder).as_posix()):
        if path.is_symlink() or getattr(path, "is_junction", lambda: False)():
            raise ValueError(f"不接受链接 {path.name}")
        if path.is_file():
            h.update(path.relative_to(folder).as_posix().encode() + b"\0")
            h.update(hashlib.sha256(path.read_bytes()).digest())
        elif not path.is_dir():
            raise ValueError("只允许普通文件和目录")
    return h.hexdigest()


def save(path, data):
    with path.open("x", encoding="utf-8") as stream:
        json.dump(data, stream, ensure_ascii=False, indent=2)
        stream.write("\n")


EFFORTS = ("low", "medium", "high", "xhigh", "max", "ultra", "persistent")


def validate(job):
    if job.get("version", 1) not in (1, 2):
        raise ValueError("不支持的任务版本")
    if job["host"] not in ("cursor", "codex") or job["arm"] not in ("native", "volvra-auto"):
        raise ValueError("未知宿主或组别")
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._:/-]{0,127}", job["model"]) or job["model"].lower() == "auto":
        raise ValueError("请指定固定模型标识")
    if type(job["seconds"]) is not int or not 1 <= job["seconds"] <= 86400:
        raise ValueError("必须指定 1 到 86400 秒的时限")
    if "effort" in job and (job["host"] != "codex" or job["effort"] not in EFFORTS):
        raise ValueError("Codex 推理强度无效")


def command(job):
    validate(job)
    prompt = "Read TASK.md and complete the task."
    if job["arm"] == "volvra-auto":
        prompt = "volvra-flow-owner --auto " + prompt
    if job["host"] == "codex":
        effort = ["--effort", job["effort"]] if "effort" in job else []
        return ["codex", "exec", "--json", "--no-read-memories", "--subagents",
                "--sandbox", "workspace-write", "--model", job["model"], *effort, prompt]
    return ["agent", "-p", "--output-format", "stream-json", "--model", job["model"], prompt]


def git(project, *args):
    return subprocess.check_output(["git", "-C", str(project), *args], text=True, timeout=30,
                                   stdin=subprocess.DEVNULL).strip()


def prepare(project, job, *, automatic=False):
    if any((p / ".git").exists() for p in (project, *project.parents)):
        raise ValueError("请将单个任务包复制到仓库外的隔离环境")
    git(project, "init", "-q")
    git(project, "config", "user.name", "Eval")
    git(project, "config", "user.email", "eval@example.invalid")
    git(project, "config", "core.autocrlf", "false")
    if automatic:
        # Local fixture commits should never open the user's signing prompt.
        git(project, "config", "commit.gpgSign", "false")
    git(project, "add", "-f", ".")
    git(project, "commit", "-qm", "test: 建立评测基线\n\n修改点：\n- 固定本题公开输入")
    if job["arm"] == "volvra-auto":
        profile = project / ".volvra/knowledge/profile.md"
        profile.parent.mkdir(parents=True)
        body = (project / "PROJECT.md").read_text(encoding="utf-8")
        source = "eval-preflight" if automatic else "eval-operator"
        profile.write_text(f"---\nstatus: active\nprofile_version: 1\nconfirmed_by: {source}\n"
                           f"confirmed_at: {dt.date.today()}\nbase_commit: {git(project, 'rev-parse', 'HEAD')}\n"
                           "---\n\n" + body, encoding="utf-8")
        git(project, "add", "-f", ".volvra")
        git(project, "commit", "-qm", "test: 固定评测画像\n\n修改点：\n- 从本题的 PROJECT.md 登记项目资料")


def codex_args(executable, model, *, effort=None, judge=False):
    # Load the installed flow explicitly for B. Neither side inherits enabled plugins or memories.
    # The top-level -a switch belongs to the interactive UI. Set the policy on exec itself.
    args = [executable, "--no-daemon", "exec", "-c", "approval_policy=never", "--json", "--ephemeral",
            "--ignore-user-config", "--disable", "plugins", "--disable", "apps", "--disable", "hooks",
            "--web-search", "disabled", "--no-read-memories", "--model", model]
    if os.name == "nt":
        # --ignore-user-config also discards the Windows restricted-token backend.
        args.extend(["-c", "windows.sandbox=unelevated"])
    if effort is not None:
        args.extend(["--effort", effort])
    if judge:
        return args + ["--skip-git-repo-check", "--no-subagents", "--disable", "multi_agent_v2",
                       "--disable", "shell_tool", "--disable", "unified_exec", "--sandbox", "read-only"]
    return args + ["--subagents", "--sandbox", "workspace-write"]


def participant_args(executable, project, model, effort):
    # Both arms work in disposable repos initialized by prepare(). Never grant a parent directory.
    repo = project / ".git"
    if not repo.is_dir() or repo.resolve() != project.resolve() / ".git":
        raise ValueError("缺少独立的临时 Git 仓库")
    return [*codex_args(executable, model, effort=effort), "--add-dir", str(repo.resolve())]


def participant_env(project, environ):
    # Git sees a different owner under a restricted Windows token. Scope trust to this child and repo.
    env = dict(environ)
    env.update(GIT_CONFIG_COUNT="1", GIT_CONFIG_KEY_0="safe.directory",
               GIT_CONFIG_VALUE_0=project.resolve().as_posix(), GIT_TERMINAL_PROMPT="0")
    env["PATH"] = str(Path(sys.executable).parent) + os.pathsep + env.get("PATH", os.defpath)
    return env


def invoke(argv, folder, seconds, prompt=None, *, env=None, cwd=None):
    # A large judge prompt must not block a Windows pipe before the timeout starts.
    with (folder / "events.jsonl").open("xb") as out, (folder / "stderr.log").open("xb") as err, \
            tempfile.TemporaryFile() as data:
        if prompt is not None:
            data.write(prompt)
            data.seek(0)
        proc = subprocess.Popen(argv, cwd=cwd or folder / "project", env=env, stdout=out, stderr=err,
                                stdin=subprocess.DEVNULL if prompt is None else data,
                                start_new_session=os.name != "nt")
        try:
            return proc.wait(timeout=seconds), "exited"
        except (subprocess.TimeoutExpired, KeyboardInterrupt) as exc:
            if os.name == "nt":
                subprocess.run(["taskkill", "/T", "/F", "/PID", str(proc.pid)],
                               capture_output=True, timeout=10)
            else:
                try:
                    os.killpg(proc.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
            if proc.poll() is None:
                proc.kill()
            return proc.wait(), "timeout" if isinstance(exc, subprocess.TimeoutExpired) else "interrupted"


def observed_tokens(events):
    # Counts visible top-level events only. A missing usage field is not a zero bill.
    total = 0
    seen = False
    with events.open(encoding="utf-8", errors="replace") as stream:
        for line in stream:
            try:
                event = json.loads(line)
            except ValueError:
                continue
            if not isinstance(event, dict) or event.get("type") not in ("turn.completed", "result"):
                continue
            usage = event.get("usage")
            if isinstance(usage, dict):
                a, b = usage.get("input_tokens"), usage.get("output_tokens")
                if all(type(n) is int and n >= 0 for n in (a, b)):
                    seen = True
                    total += a + b
    return total if seen else None


def skill_digest(texts):
    return hashlib.sha256(json.dumps(texts, ensure_ascii=False, sort_keys=True).encode()).hexdigest()


def plugin_digest(plugin):
    """Undo only the two annotations added by scripts/install_plugin.py."""
    def read(path):
        text = path.read_text(encoding="utf-8")
        text = text.replace("---\ndisable-model-invocation: true\n", "---\n", 1)
        return re.sub(r"\n> 插件安装说明：[^\n]*\n", "", text, count=1)

    entries = {p.parent.name: read(p) for p in (plugin / "skills").glob("volvra-*/SKILL.md")}
    sources = {}
    for pattern in ("teams/*/skills/volvra-*/SKILL.md", "delivery-flow/skills/volvra-*/SKILL.md"):
        for path in plugin.glob(pattern):
            sources[path.parent.name] = read(path)
    if "volvra-flow-owner" not in entries or entries != sources:
        raise ValueError("请指定已安装的 Volvra 根目录，核对汇总技能和原目录内容")
    return skill_digest(entries)


def execute(folder, plugin=None, *, automatic=False):
    job = json.loads((folder / "job.json").read_text(encoding="utf-8"))
    argv = command(job)
    project = folder / "project"
    if (folder / "started").exists():
        raise ValueError("已启动过，不允许重试")
    if digest(project) != job["base"]:
        raise ValueError("起始文件不一致")
    if automatic and (job["host"] != "codex" or job.get("version") != 2 or job.get("trial")):
        raise ValueError("自动执行只接受第二版 Codex 对照评测")
    if not automatic and (not sys.stdin.isatty() or not sys.stdout.isatty()):
        raise ValueError("只允许人在交互终端启动")
    extra = {}
    if job["arm"] == "volvra-auto" and (job.get("version") == 2 or job.get("trial") or plugin):
        if not plugin:
            raise ValueError("请用 --plugin 指定隔离环境中的 Volvra 安装目录")
        version = plugin_digest(plugin)
        if job.get("trial") and not job["trial"].endswith(version[:16]):
            raise ValueError("已安装的技能与候选不符")
        extra["skills_sha256"] = version
        print(f"Volvra 技能摘要 {version}")
    elif plugin:
        raise ValueError("原生组不应安装 Volvra 或指定 --plugin")
    print(f"{job['id']}  {job['host']}  {job['model']}  {job['arm']}  {job['seconds']} 秒")
    if not automatic:
        challenge = secrets.token_hex(3)
        print("即将调用一次真实 Agent，可能包含子代理并产生费用。没有硬性 token 上限。")
        print("请先核实独立环境、插件组别、PROJECT.md 和基线实测结果。")
        if input(f"确认以上内容并启动请输入 {challenge}，其他输入取消 > ").strip() != challenge:
            raise ValueError("已取消")
    executable = shutil.which(argv[0])
    if not executable:
        raise ValueError(f"未找到 {argv[0]}")
    argv[0] = executable
    version = subprocess.check_output([executable, "--version"], timeout=15, text=True).strip()
    (folder / "started").touch(exist_ok=False)
    prepare(project, job, automatic=automatic)
    start = time.monotonic()
    if automatic:
        prompt = argv[-1]
        if plugin:
            owner = plugin / "skills/volvra-flow-owner/SKILL.md"
            prompt = f"Read and follow the installed skill at {owner.as_posix()}.\n" + prompt
        prompt += "\nWork only on this project. Do not inspect other tasks, profiles or evaluation material."
        args = participant_args(executable, project, job["model"], job.get("effort"))
        code, status = invoke([*args, "-"], folder, job["seconds"], prompt.encode("utf-8"),
                              env=participant_env(project, os.environ))
    else:
        code, status = invoke(argv, folder, job["seconds"])
    seconds = round(time.monotonic() - start, 3)
    flow_states = list(project.glob("workspace/*/flow/state.json"))
    save(folder / "result.json", dict(job=job, snapshot=digest(project), cli=version, exit_code=code, status=status,
         seconds=seconds, tokens_observed=observed_tokens(folder / "events.jsonl"),
         flow_states=len(flow_states), **extra))
    print(f"已结束 {status}" if automatic else f"已结束 {status}，请封存本任务包。")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--run", action="store_true", help="请求人工确认后启动单个任务")
    parser.add_argument("--plugin", type=Path, help="第二版和 RSI 流程组的实际插件目录")
    args = parser.parse_args()
    if args.run:
        try:
            execute(Path(__file__).resolve().parent, args.plugin)
        except (OSError, ValueError, KeyError, subprocess.SubprocessError) as error:
            sys.exit(str(error))
    else:
        parser.print_help()
