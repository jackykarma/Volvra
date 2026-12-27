"""项目可选工具。盘点和预览只读，安装及实测必须分别明确授权。"""
import argparse
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys

COMMANDS = {"graph": "code-review-graph", "artemis": "artemis"}
ANDROID_FALLBACK = ("uiautomator", "adb", "manual")
TOOL_CHOICES = ("install", "existing", "guide", "skip", "later")
ARTEMIS_URL = "https://github.com/google/artemis.git"
GRAPH_LANGUAGES = {".py", ".kt", ".java", ".js", ".jsx", ".ts", ".tsx", ".swift",
                   ".go", ".rs", ".c", ".cpp", ".cs", ".rb", ".php", ".html"}


def executable(env, name):
    return env / "Scripts" / (name + ".exe") if os.name == "nt" else env / "bin" / name


def outside(root, path):
    if (not path.is_absolute() or str(path).startswith(("//", "\\\\"))
            or path.is_relative_to(root) or path.resolve().is_relative_to(root)):
        raise ValueError("请使用目标仓库外的本机绝对路径")
    return path.resolve()


def managed(root, name):
    path = Path.home().resolve() / ".volvra" / "tools" / COMMANDS[name]
    if outside(root, path) != path:
        raise ValueError("工具安装目录不能经过重定向")
    return path


def find_external(root, command):
    path = shutil.which(command)
    if path:
        try:
            return str(outside(root, Path(path)))
        except (OSError, ValueError):
            pass
    return None


def discover(root, names):
    """只检查文件位置。命令同名、工具存在或有旧授权均不代表当前可用。"""
    found = {}
    for name in names:
        cmd = COMMANDS[name]
        paths = []
        on_path = find_external(root, cmd)
        if on_path:
            paths.append(on_path)
        try:
            base = managed(root, name)
            for folder in sorted(base.glob("*")):
                candidate = executable(folder / ".venv", cmd)
                if candidate.is_file() and outside(root, candidate) == candidate:
                    paths.append(str(candidate))
        except (OSError, ValueError):
            pass
        found[name] = list(dict.fromkeys(paths))
    return found


def tool_questions(answers, detected, found):
    questions = {}
    for name, paths in found.items():
        graph = name == "graph"
        if name in answers:
            choice, reason = answers[name], "沿用已保存的选择，实际操作仍需核对本次许可"
        elif paths:
            choice, reason = "existing", "发现候选路径，核对来源和版本后可复用"
        elif graph:
            known = any(Path(file).suffix.lower() in GRAPH_LANGUAGES for file in detected["source_examples"])
            if known:
                choice, reason = "install", "可辅助查找调用方和变更影响，须核对所选版本对项目语言的支持"
            else:
                choice, reason = "later", "待核对项目语言和解析支持后再启用，期间使用源码搜索和 Git"
        else:
            choice, reason = "later", "没有可用模型时可先用 UI Automator 和 ADB，无需为测试单独申请密钥"
        questions[name] = {
            "tool": COMMANDS[name], "step": "knowledge" if graph else "verification",
            "owner": "volvra-data-owner" if graph else "volvra-qa-owner",
            "question": "是否为知识库启用代码图谱？" if graph else "是否配置 Android 测试工具 Artemis？",
            "paths": paths, "selected": answers.get(name),
            "suggestion": {"value": choice, "reason": reason},
        }
        if not graph:
            questions[name]["fallback"] = ANDROID_FALLBACK
    return questions


def run(args, cwd, timeout=60):
    # 不把命令输出、诊断详情或凭据写入向导、终端与共享画像。
    env = {k: v for k, v in os.environ.items() if not k.startswith(("GIT_", "PYTHON", "UV_"))}
    env.update(GIT_TERMINAL_PROMPT="0", PYTHONSAFEPATH="1", PYTHONUTF8="1", UV_NO_PYTHON_DOWNLOADS="1")
    if Path(args[0]).stem.lower() == "artemis":
        env["ARTEMIS_HELPER_AUTO_INSTALL"] = "false"
    result = subprocess.run(args, cwd=cwd, env=env, stdin=subprocess.DEVNULL, capture_output=True,
                            timeout=timeout, encoding="utf-8", errors="replace")
    if result.returncode and not (args[1:] == ["doctor", "--json"] and result.stdout):
        if "Microsoft Visual C++" in result.stderr and args[1] == "sync":
            raise ValueError("依赖编译需要 C++ 工具链，可改用已有的兼容 Python（如 --python 3.12）重新安装")
        raise ValueError(f"{Path(args[0]).name} 执行失败，退出码 {result.returncode}。请核对环境和安装来源")
    return result.stdout.strip(), result.returncode


def destination(root, name, version, python=None):
    pattern = r"[0-9]+(?:\.[0-9]+){1,5}" if name == "graph" else r"[0-9a-f]{40}"
    if not version or not re.fullmatch(pattern, version):
        raise ValueError("请指定批准的数字版本号或 Artemis 上游的完整 Git 提交号")
    if python and (name != "artemis" or not re.fullmatch(r"3\.\d{1,2}", python)):
        raise ValueError("只有 Artemis 可以指定本机 Python 版本，例如 3.12")
    folder = managed(root, name) / (version + ("-py" + python if python else ""))
    if folder.resolve() != folder:
        raise ValueError("工具版本目录不能经过重定向")
    return folder


def plan(root, name, version=None, python=None):
    folder = destination(root, name, version, python) if version or python else managed(root, name)
    report = {"tool": COMMANDS[name], "directory": str(folder), "version": version,
              "paths": discover(root, [name])[name], "source": ARTEMIS_URL if name == "artemis"
              else "https://pypi.org/project/code-review-graph/", "host_integration": False}
    if name == "artemis":
        report["prerequisites"] = {cmd: find_external(root, cmd) for cmd in ("git", "uv", "adb")}
        report["python"] = python or "由 uv 从本机选择"
        report["fallback"] = ANDROID_FALLBACK
        report["uiautomator"] = "not_probed"
    return report


def install(root, name, version, python=None):
    folder = destination(root, name, version, python)
    env = folder / ".venv"
    if name == "graph":
        steps = [
            [outside(root, Path(sys.executable)), "-I", "-m", "venv", env],
            [executable(env, "python"), "-I", "-m", "pip", "--isolated", "install", "--no-input",
             "--index-url", "https://pypi.org/simple", f"code-review-graph=={version}"],
        ]
    else:
        git, uv = (find_external(root, cmd) for cmd in ("git", "uv"))
        if not git or not uv:
            raise ValueError("请先核对 Git、uv 和兼容的 Python 环境，未安装 Artemis")
        steps = [[git, "init", "--quiet", "--template="],
                 [git, "fetch", "--no-tags", "--depth=1", ARTEMIS_URL, version],
                 [git, "checkout", "--detach", version],
                 [uv, "sync", "--frozen", "--no-dev", "--no-python-downloads"]]
        if python:
            steps[-1].extend(["--python", python])
    if folder.exists():
        raise ValueError("版本目录已存在，请核对后复用。残留的未完成安装需另行处理")
    folder.mkdir(parents=True, exist_ok=False)
    for step in steps:
        run(step, folder, timeout=600)
    tool = executable(env, COMMANDS[name])
    if not tool.is_file():
        raise ValueError("未找到预期的命令行入口，请核对安装结果")
    return {"status": "installed", "path": str(outside(root, tool)), "version": version}


def verify(root, name, path, version):
    if not path:
        raise ValueError("请明确指定获准的工具路径")
    path = outside(root, path)
    if not path.is_file() or path.name.lower() not in (COMMANDS[name], COMMANDS[name] + ".exe"):
        raise ValueError("工具路径或文件名不匹配")
    if name == "graph":
        output, _ = run([path, "--version"], path.parent)
        match = re.fullmatch(r"code-review-graph (\d[\w.+-]{0,63})", output)
        if not match or (version and version != match[1]):
            raise ValueError("图谱版本无法核对或与授权不符")
        return {"status": "version-checked", "version": match[1], "path": str(path)}
    cwd = path.parents[2] if path.parent.parent.name == ".venv" else path.parent
    outside(root, cwd)
    revision = None
    if (cwd / ".git").is_dir():
        git = find_external(root, "git")
        if git:
            revision, _ = run([git, "rev-parse", "--verify", "HEAD"], cwd)
            if not re.fullmatch("[0-9a-f]{40}", revision):
                raise ValueError("无法核实 Artemis 源码版本")
    if version and version != revision:
        raise ValueError("Artemis 源码提交与批准版本不符或无法核实")
    output, code = run([path, "doctor", "--json"], cwd, timeout=120)
    data = json.loads(output)
    if not isinstance(data, dict) or data.get("verdict") not in ("ready", "blocked", "degraded"):
        raise ValueError("无法核实 Artemis 诊断结果")
    checks = data.get("checks")
    if not isinstance(checks, list) or not checks or any(not isinstance(c, dict) for c in checks):
        raise ValueError("Artemis 诊断缺少检查项")
    failed = [c for c in checks if c.get("status") != "pass"]
    status = data["verdict"]
    if code or any(c.get("required") is not False for c in failed):
        status = "blocked"
    # 该探针检查所有模型供应商。OCR 密钥是另一项可选检查。只返回枚举，不传递诊断原文。
    credential = next((c for c in checks if c.get("id") == "gemini_api_key"), None)
    model = "unknown"
    if credential:
        model = "configured" if credential.get("status") == "pass" else "unavailable"
        if model == "unavailable":
            status = "blocked"
    return {"status": status, "version": revision, "checked": len(checks), "not_passed": len(failed),
            "model": model}


def execute(args):
    root = args.root.resolve(strict=True)
    name = args.tool
    if args.action == "plan":
        return plan(root, name, args.version, args.python)
    if not args.confirm:
        raise ValueError("请先核对路径、版本及操作影响，取得本次授权后才可使用 --confirm")
    state = root / "workspace/project-init/wizard.json"
    if state.resolve() != state:
        raise ValueError("向导进度不能经过链接重定向")
    saved = json.loads(state.read_text(encoding="utf-8-sig"))
    answers = saved.get("answers") if isinstance(saved, dict) else None
    allowed = ("install",) if args.action == "install" else ("install", "existing")
    if (not isinstance(answers, dict) or answers.get("decision") not in ("execute", "tools")
            or answers.get(name) not in allowed):
        raise ValueError("本轮向导没有选择该工具操作或尚未确认执行")
    scope = saved.get("tool_scope")
    if answers["decision"] == "tools" and (not isinstance(scope, list) or name not in scope):
        raise ValueError("此工具不在本轮单独配置范围内")
    if name == "artemis" and (not isinstance(answers.get("platforms"), list) or "android" not in answers["platforms"]):
        raise ValueError("Artemis 只用于 Android 测试环境")
    if args.action == "install":
        if args.path:
            raise ValueError("安装使用独立版本目录，不接受已有工具路径")
        return install(root, name, args.version, args.python)
    return verify(root, name, args.path, args.version)


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--root", type=Path, default=Path.cwd())
    cli.add_argument("tool", choices=COMMANDS)
    cli.add_argument("action", choices=("plan", "install", "verify"), default="plan", nargs="?")
    cli.add_argument("--version", help="图谱包精确版本或 Artemis 上游 Git 提交号")
    cli.add_argument("--path", type=Path, help="本次授权核对的 CLI 绝对路径")
    cli.add_argument("--python", help="Artemis 使用的本机 Python 版本，如 3.12")
    cli.add_argument("--confirm", action="store_true", help="已获得用户对此次安装或检查的明确授权")
    try:
        result = execute(cli.parse_args())
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return int(result.get("status") in ("blocked", "degraded"))
    except (ValueError, OSError, subprocess.SubprocessError) as exc:
        message = str(exc) if isinstance(exc, ValueError) else "操作未完成，请检查工具路径、授权和网络条件"
        print(json.dumps({"error": message}, ensure_ascii=False))
        return 1


if __name__ == "__main__":
    sys.exit(main())
