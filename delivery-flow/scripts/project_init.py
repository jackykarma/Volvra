"""项目初始化的只读盘点和问答进度。不安装工具，不代替确认或预检。"""
import argparse
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile

from project_tools import TOOL_CHOICES, discover, tool_questions

TOOLS = {
    "android": "java adb emulator gradle", "ios": "xcodebuild xcrun swift",
    "web": "node npm", "windows": "dotnet", "macos": "xcodebuild swift",
    "linux": "gcc make", "miniprogram": "node npm", "server": "python java node go docker",
    "cli": "python node", "other": "",
}
DOMAINS = {"product", "domain", "ux", "ui"}
SOURCE_MODES = ("链接", "聚合", "共建", "待定")
STEPS = {
    "project": ("kind", "platforms"),
    "scope": ("baseline", "scope", "method"),
    "knowledge": ("storage", "sources", "content"),
    "engineering": ("stack", "constraints", "architecture"),
    "verification": ("environment", "tests", "missing", "isolation", "base", "commits"),
    "confirm": ("decision",),
}
OPTIONS = {
    "kind": ("new", "existing"), "method": ("code", "docs", "capture", "full", "provided", "defer"),
    "storage": ("git", "repo", "external", "site", "hybrid"),
    "content": ("templates", "draft", "import", "gradual", "custom"),
    "site": ("vitepress", "docusaurus", "mkdocs", "internal"),
    "missing": ("local", "assist", "guide", "defer"),
    "isolation": ("branch", "worktree", "project", "custom"),
    "commits": ("local", "ask", "manual", "project"),
    "decision": ("execute", "knowledge", "survey", "pause", "tools"),
    "graph": TOOL_CHOICES, "artemis": TOOL_CHOICES,
}
IGNORED = {".git", ".volvra", "workspace", "node_modules", ".gradle", ".venv", "__pycache__",
           ".idea", "build", "dist", "target", "vendor", "Pods"}
MARKERS = {"AndroidManifest.xml": "android", "project.pbxproj": "ios", "index.html": "web",
           "app.wxss": "miniprogram", "go.mod": "server", "pom.xml": "server"}
CODE = {".kt", ".java", ".js", ".jsx", ".ts", ".tsx", ".vue", ".swift", ".m", ".mm", ".dart", ".py",
        ".go", ".rs", ".c", ".cpp", ".cs", ".rb", ".php", ".svelte", ".html", ".sh", ".ps1"}


def git(root, *args):
    result = subprocess.run(["git", *args], cwd=root, capture_output=True, encoding="utf-8", errors="replace")
    return result.stdout.strip() if result.returncode == 0 else ""


def inspect(root):
    top = git(root, "rev-parse", "--show-toplevel")
    if top and Path(top).resolve() != root:
        raise ValueError(f"目标位于其他仓库内，请先核对根目录 {top}")
    if not top and any((p / ".git").exists() for p in (root, *root.parents)):
        raise ValueError("无法读取 Git 根目录，请核对访问权限")
    platforms, samples, docs, manifests = set(), [], [], []
    for directory, dirs, files in os.walk(root):
        dirs[:] = sorted(d for d in dirs if d not in IGNORED
                         and (Path(directory) / d).resolve() == Path(directory) / d)
        for file in sorted(files):
            path = Path(directory) / file
            rel = path.relative_to(root).as_posix()
            if (set(path.relative_to(root).parts[:-1]) & {"docs", "prototype", "prototypes"}
                    or path.suffix.lower() in (".md", ".pdf", ".docx")):
                if len(docs) < 20:
                    docs.append(rel)
                continue
            if file in MARKERS:
                platforms.add(MARKERS[file])
            if file in MARKERS or file in ("package.json", "pubspec.yaml", "build.gradle", "build.gradle.kts",
                                           "Cargo.toml", "pyproject.toml", "Package.swift", "gradlew"):
                if len(manifests) < 30:
                    manifests.append(rel)
            if path.suffix.lower() in CODE and len(samples) < 20:
                samples.append(rel)
    return {"kind": "existing" if samples or manifests else "new", "platforms": sorted(platforms),
            "source_examples": samples, "documents": docs, "manifests": manifests,
            "head": git(root, "rev-parse", "--verify", "HEAD") if top else "",
            "branch": git(root, "branch", "--show-current") if top else "",
            "has_profile": (root / ".volvra/knowledge/profile.md").is_file()}


def workspace(root):
    directory = root / "workspace/project-init"
    if directory.resolve() != directory:
        raise ValueError("初始化工作目录不能经过链接重定向")
    return directory


def write_text(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False, mode="w", encoding="utf-8") as f:
        tmp = Path(f.name)
        f.write(text)
    try:
        tmp.replace(path)
    finally:
        tmp.unlink(missing_ok=True)


def single(value):
    return isinstance(value, str) and value.isprintable() and bool(value.strip())


def suggestions(detected, answers, missing):
    """只给当前待答项的建议，不代填，也不从工具是否存在推导授权。"""
    existing = detected["kind"] == "existing"
    hints = {"kind": (detected["kind"], "找到了源码或构建入口" if existing else "尚未发现源码和构建入口")}
    if detected["platforms"]:
        hints["platforms"] = (detected["platforms"], "依据仓库入口文件推测，请核对实际发布平台")
    if detected["head"]:
        hints["baseline"] = (detected["head"], "当前提交可复查，不包含未提交的改动")
    if set(answers.get("platforms", [])) - {"server", "cli", "other"}:
        hints["method"] = (("full" if detected["documents"] else "capture"), "有界面可核对，走查前需确认隔离环境")
    else:
        hints["method"] = ("docs" if detected["documents"] else "code", "先沿入口核对实现和可用资料")
    if not detected["has_profile"]:
        hints["storage"] = ("git", "可在当前仓库维护 Markdown，按提交追溯变更")
        hints["isolation"] = ("branch", "单个需求可在当前目录开发，并行开发可改选独立工作树")
    return {key: {"value": hints[key][0], "reason": hints[key][1]} for key in missing if key in hints}


def update(previous, patch, detected, root):
    if not isinstance(patch, dict) or not isinstance(previous, dict):
        raise ValueError("回答必须是 JSON 对象")
    steps = dict(STEPS)
    if patch.get("kind", previous.get("kind")) == "new":
        steps.pop("scope")
    if patch.get("storage", previous.get("storage")) == "site":
        steps["knowledge"] += ("site",)
    platforms = patch.get("platforms", previous.get("platforms"))
    optional = {"knowledge": "graph"}
    if isinstance(platforms, list) and "android" in platforms:
        optional["verification"] = "artemis"
    # 兼容 3.1.0 的进度和批量输入。旧 goal 不参与提问、推荐或步骤重置。
    fields = {key for keys in steps.values() for key in keys} | {"goal"} | set(optional.values())
    if patch.keys() - fields:
        raise ValueError("当前步骤不接受这些字段：" + ", ".join(sorted(patch.keys() - fields)))
    saved = {k: v for k, v in previous.items() if k in fields}
    for group, keys in steps.items():
        if any(k in patch and k in previous and previous[k] != patch[k] for k in keys):
            for later in list(steps)[list(steps).index(group) + 1:]:
                for key in steps[later]:
                    saved.pop(key, None)
            break
    if patch.keys() - {"decision", "goal"}:
        saved.pop("decision", None)
    if isinstance(saved.get("sources"), dict) and isinstance(patch.get("sources"), dict):
        patch = {**patch, "sources": {**saved["sources"], **patch["sources"]}}
    saved.update(patch)
    for key, value in saved.items():
        if key == "platforms":
            if not isinstance(value, list) or not value or any(not single(v) or v not in TOOLS for v in value):
                raise ValueError("请提供目标平台列表")
        elif key == "sources":
            if (not isinstance(value, dict) or value.keys() - DOMAINS
                    or any(v not in SOURCE_MODES for v in value.values())):
                raise ValueError("产品、业务、UX、UI 各选一种接入模式")
        elif not single(value) or (key in OPTIONS and value not in OPTIONS[key]):
            raise ValueError(f"无效选项 {key}")
    if saved.get("kind") == "new" and detected["kind"] == "existing" and previous.get("kind") != "new":
        raise ValueError("已发现工程文件，请先核对项目类型，不能覆盖已有实现")
    if saved.get("decision") == "survey" and saved.get("kind") != "existing":
        raise ValueError("专项调查需要已有工程")
    if saved.get("decision") == "tools":
        if not all(key in saved for key in steps["project"]):
            raise ValueError("仅配置工具须确认项目类型、平台及本轮工具选项")
        if not saved.keys() & set(optional.values()):
            raise ValueError("请选择要配置的工具")
        return saved, "tools-only", []
    if "baseline" in saved and (not re.fullmatch("[0-9a-f]{40}|[0-9a-f]{64}", saved["baseline"])
                                or git(root, "rev-parse", "--verify", saved["baseline"] + "^{commit}") != saved["baseline"]):
        raise ValueError("请选择仓库内可核实的完整基线提交号")
    for step, keys in steps.items():
        if step == "knowledge" and saved.get("decision") == "survey":
            return saved, "survey-only", []
        if step == "engineering" and saved.get("decision") == "knowledge":
            return saved, "knowledge-only", []
        missing = [key for key in keys if key not in saved or (key == "sources" and saved[key].keys() != DOMAINS)]
        if missing:
            if saved.get("decision") in ("execute", "knowledge", "survey"):
                raise ValueError(f"确认前需补齐 {step} 的配置")
            return saved, step, missing
        # 主问题答完后再询问该组工具。兼容已确认的旧进度，不从缺省值推导安装许可。
        tool = optional.get(step)
        if tool and tool not in saved and saved.get("decision") not in ("knowledge", "execute"):
            return saved, step, [tool]
    return saved, "execute" if saved["decision"] == "execute" else "confirm", []


def wizard(root, mode=None, patch=None):
    detected = inspect(root)
    state = workspace(root) / "wizard.json"
    if state.resolve() != state:
        raise ValueError("配置文件不能指向其他位置")
    prior = json.loads(state.read_text(encoding="utf-8-sig")) if state.exists() else {}
    if not isinstance(prior, dict) or prior.get("mode", "recommended") not in ("recommended", "custom", "quick"):
        raise ValueError("向导进度格式错误，请核对 wizard.json")
    mode = mode or prior.get("mode", "recommended")
    answers, step, missing = update(prior.get("answers", {}), patch if patch is not None else {}, detected, root)
    result = {"mode": mode, "answers": answers}
    if step == "tools-only":
        # 明确限制单独配置的范围，防止之前选过的其他工具也被本轮执行。
        scope = prior.get("tool_scope", []) if not patch else sorted({"graph", "artemis"} & patch.keys())
        if not isinstance(scope, list) or not scope or any(k not in ("graph", "artemis") or k not in answers for k in scope):
            raise ValueError("请在本轮明确选择要配置的工具")
        result["tool_scope"] = scope
    if patch is not None:
        write_text(state, json.dumps(result, ensure_ascii=False, indent=2) + "\n")
    names = {name for p in answers.get("platforms", []) for name in TOOLS[p].split()}
    if "platforms" in answers and "flutter" in answers.get("stack", "").lower():
        names.update(("flutter", "dart"))
    tools = {name: shutil.which(name) for name in sorted(names)}
    extras = {}
    if answers.get("kind") and answers.get("platforms") and step not in ("scope", "survey-only", "knowledge-only"):
        platforms = [] if step in ("knowledge", "engineering") else answers["platforms"]
        extras = tool_questions(answers, detected, discover(root, platforms))
        if step == "tools-only":
            extras = {k: extras[k] for k in result["tool_scope"]}
    remaining = DOMAINS - answers.get("sources", {}).keys()
    choices = {**OPTIONS, "platforms": tuple(TOOLS), "sources": {k: SOURCE_MODES for k in sorted(remaining)}}
    # 专项工具配置由独立请求触发，不挤入常规初始化的最终确认选项。
    choices["decision"] = tuple(v for v in OPTIONS["decision"] if v != "tools"
                                and (v != "survey" or answers.get("kind") == "existing"))
    hints = suggestions(detected, answers, missing)
    hints.update({k: v["suggestion"] for k, v in extras.items() if k in missing})
    return {**result, "next": step, "missing": missing, "detected": detected, "tools": tools,
            "optional_tools": extras, "suggestions": hints,
            "choices": {key: choices[key] for key in missing if key in choices}}


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path.cwd())
    parser.add_argument("--mode", choices=("recommended", "custom", "quick"))
    inputs = parser.add_mutually_exclusive_group()
    inputs.add_argument("--answers", help="仅保存已回答字段，使用 JSON 对象")
    inputs.add_argument("--input", type=Path, help="本轮回答文件")
    args = parser.parse_args()
    try:
        data = args.input.read_text(encoding="utf-8-sig") if args.input else args.answers
        result = wizard(args.root.resolve(strict=True), args.mode, json.loads(data) if data is not None else None)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0
    except (ValueError, OSError) as exc:
        print(json.dumps({"error": str(exc)}, ensure_ascii=False))
        return 1


if __name__ == "__main__":
    sys.exit(main())
