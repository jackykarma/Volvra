"""
/*********************************************************************************
 ** Copyright (C), 2019-2029, limao
 ** All rights reserved.
 **
 ** File: - install_plugin.py
 ** Description: 为 Cursor 和 Codex 安装 Volvra，汇总公共、流程和团队技能，为 Codex 注册本地 marketplace。
 ** Version: 1.1
 ** Date: 2026/12/25
 ** Author: limao
 **
 ** ------------------------------- Revision History: ----------------------------
 ** <author> <date> <version> <desc>
 ** ------------------------------------------------------------------------------
 ** limao 2026/12/25 1.0 INIT
 ** limao 2026/12/25 1.1 Owner 改装到 ~/.cursor/agents/，安装副本的 Cursor 清单去掉 agents 避免重复注册
 *********************************************************************************/
"""

import argparse
import ast
import json
import os
import shutil
import stat
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PLUGIN_NAME = "volvra"
MARKETPLACE_NAME = "volvra-local"
CURSOR_MANIFEST = ".cursor-plugin/plugin.json"
CODEX_MANIFEST = ".codex-plugin/plugin.json"
INIT_SKILLS = {"volvra-project-init", "volvra-product-reconstruction", "volvra-app-exploration",
               "volvra-ux-reconstruction", "volvra-design-system-extraction"}
INIT_RESOURCES = (
    "delivery-flow/skills/volvra-project-init/references/questions.md",
    "delivery-flow/skills/volvra-project-init/references/survey.md",
    "delivery-flow/skills/volvra-project-init/references/tools.md",
    "delivery-flow/scripts/project_tools.py", "delivery-flow/scripts/android_ui.py",
    "delivery-flow/scripts/project_init.py", "delivery-flow/scripts/project_survey.py",
    "delivery-flow/scripts/survey_html.py", "delivery-flow/scripts/evidence_media.py",
)
LEGACY_ROLES = ("flow", "product", "ux", "dev", "qa", "data")
SKIP_ROOT_DIRS = {".codebuddy", ".workbuddy", "eval", "workspace"}
SKIP_NAMES = {".git", ".gitkeep", "__pycache__", ".pytest_cache"}
NOTE_MARKER = "插件安装说明："
LEGACY_NOTE = (
    "> " + NOTE_MARKER + "本文件中以 `teams/`、`.agents/`、`templates/`、`scripts/`、`docs/` 开头的相对路径，"
    "均以插件目录 `{root}` 为根解析；`workspace/` 和 `.volvra/` 仍指当前项目。"
)
NOTE = (
    "> " + NOTE_MARKER + "以 `teams/`、`delivery-flow/`、`.agents/`、`scripts/`、`docs/` 开头的路径"
    "相对于插件目录 `{root}`。`workspace/` 和 `.volvra/` 仍指当前项目。"
)


class InstallError(Exception):
    """安装无法继续时抛出，main 会把它转成失败输出。"""


def tracked_files(root):
    """返回 Git 跟踪的相对路径，复制时读取工作区中的文件。"""
    result = subprocess.run(["git", "-C", str(root), "ls-files", "-z"], capture_output=True, check=True)
    return [p for p in result.stdout.decode("utf-8").split("\0") if p]


def top_level_imports(path):
    """总控脚本的顶层依赖限于标准库和同目录模块。安装时不执行工作区代码。"""
    try:
        tree = ast.parse(path.read_bytes(), filename=str(path))
    except SyntaxError as exc:
        raise InstallError(f"无法解析总控脚本 {path.name}：{exc}") from exc
    for node in tree.body:
        if isinstance(node, ast.Import):
            yield from (alias.name.partition(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            yield node.module.partition(".")[0]


def check_flow_imports(root, files):
    """沿 flow.py 的顶层导入逐个核对 Git 清单和工作区。"""
    entry = Path("delivery-flow/scripts/flow.py")
    tracked = set(files)
    if entry.as_posix() not in tracked or not (root / entry).is_file():
        raise InstallError(f"缺少总控入口 {entry.as_posix()}，请检查 Git 跟踪的文件")
    pending = [entry]
    seen = {entry}
    missing = []
    while pending:
        for name in top_level_imports(root / pending.pop()):
            if name in sys.stdlib_module_names:
                continue
            rel = entry.with_name(f"{name}.py")
            if rel in seen:
                continue
            seen.add(rel)
            if rel.as_posix() not in tracked or not (root / rel).is_file():
                missing.append(rel.as_posix())
            else:
                pending.append(rel)
    if missing:
        raise InstallError("总控依赖缺失或未纳入 Git 跟踪：" + "、".join(sorted(missing)))


def remove_tree(path):
    def make_writable(func, target, _exc):
        os.chmod(target, stat.S_IWRITE)
        func(target)

    path = Path(path)
    if path.is_symlink():
        path.unlink()
    elif path.exists():
        if sys.version_info >= (3, 12):
            shutil.rmtree(path, onexc=make_writable)
        else:
            shutil.rmtree(path, onerror=make_writable)


def materialize(root, dst, files):
    """排除仓库根目录的评测和工作记录，保留团队技能引用的同名资源目录。"""
    root, dst = Path(root), Path(dst)
    remove_tree(dst)
    dst.mkdir(parents=True)
    for rel in files:
        parts = Path(rel).parts
        if parts[0] in SKIP_ROOT_DIRS or SKIP_NAMES.intersection(parts):
            continue
        src, target = root / rel, dst / rel
        if src.is_symlink() and not src.exists():
            raise InstallError(f"符号链接无法解析：{rel}。Windows 需开启开发者模式并以 core.symlinks=true 检出")
        if src.is_dir():
            shutil.copytree(src, target, dirs_exist_ok=True, ignore=shutil.ignore_patterns(*SKIP_NAMES))
        elif src.is_file():
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, target)


def annotate(text, plugin_dir):
    """在 front matter 之后插入相对路径的解析说明，已有说明时原样返回。"""
    if NOTE_MARKER in text:
        return text
    note = NOTE.format(root=Path(plugin_dir).as_posix())
    if text.startswith("---"):
        end = text.find("\n---", 3)
        if end >= 0:
            line_end = text.find("\n", end + 4)
            if line_end < 0:
                return f"{text}\n\n{note}\n"
            return f"{text[:line_end + 1]}\n{note}\n{text[line_end + 1:]}"
    return f"{note}\n\n{text}"


def annotate_tree(plugin_dir, *, cursor=False):
    """为每份技能标明插件目录和目标项目目录，返回处理的文件数。"""
    count = 0
    for path in Path(plugin_dir).rglob("SKILL.md"):
        with open(path, encoding="utf-8", newline="") as f:
            text = f.read()
        # Codex 从 agents/openai.yaml 读取主动调用限制，Cursor 从技能头读取。
        if cursor and path.parent.name in {"volvra-eval", "volvra-rsi"}:
            text = text.replace("---", "---\ndisable-model-invocation: true", 1)
        with open(path, "w", encoding="utf-8", newline="") as f:
            f.write(annotate(text, plugin_dir))
        count += 1
    return count


def load_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def write_json(path, data):
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def skill_dirs(root):
    """技能目录以 Cursor 清单的 skills 为准。"""
    skills = load_json(Path(root) / CURSOR_MANIFEST).get("skills", [])
    return [skills] if isinstance(skills, str) else list(skills)


def check_entry_sources(root, files, directories):
    """覆盖旧安装之前，确认两个流程入口和各阶段的 Owner 都在待安装文件中。"""
    stages = load_json(root / "delivery-flow/stages.json")["stages"]
    required = INIT_SKILLS | {"volvra-flow-owner"} | {stage["owner"] for stage in stages.values()}
    tracked = set(files)
    for name in sorted(required):
        entries = [Path(directory) / name / "SKILL.md" for directory in directories]
        matches = [path for path in entries if path.as_posix() in tracked and (root / path).is_file()]
        if not matches:
            raise InstallError(f"缺少 {name}，请检查插件清单的 skills 路径和 Git 跟踪的文件")
        if len(matches) > 1:
            raise InstallError(f"技能重名：{name}（{' 与 '.join(str(path) for path in matches)}）")
        header, sep, _ = (root / matches[0]).read_text(encoding="utf-8").partition("\n---\n")
        fields = header.splitlines()
        has_description = any(line.startswith("description:") and line.partition(":")[2].strip() for line in fields)
        if not header.startswith("---\n") or not sep or f"name: {name}" not in fields or not has_description:
            raise InstallError(f"{matches[0]} 缺少有效的技能名称或描述")
    for rel in INIT_RESOURCES:
        if rel not in tracked or not (root / rel).is_file():
            raise InstallError(f"缺少初始化资源 {rel}，请检查 Git 跟踪的文件")


def flatten_skills(plugin_dir, rel_dirs):
    """把分散的技能目录汇总到 plugin_dir/skills，技能重名时报错。返回技能数。"""
    plugin_dir = Path(plugin_dir)
    out = plugin_dir / "skills"
    if out.exists():
        raise InstallError(f"插件根目录已有 skills/，无法汇总技能：{out}")
    seen = {}
    for rel in rel_dirs:
        base = (plugin_dir / rel).resolve()
        if not base.is_dir():
            raise InstallError(f"清单中的技能目录不存在：{rel}")
        for skill in sorted(base.iterdir()):
            if not (skill / "SKILL.md").is_file():
                continue
            if skill.name in seen:
                raise InstallError(f"技能重名：{skill.name}（{seen[skill.name]} 与 {rel}）")
            seen[skill.name] = rel
            shutil.copytree(skill, out / skill.name)
    return len(seen)


def retire_legacy_agents(home, host, plugin_dir):
    """只迁出旧安装器标记的六个入口，保留原文件供用户找回本地改动。"""
    suffix = {"cursor": ".md", "codex": ".toml"}[host]
    agents = home / f".{host}" / "agents"
    backup = home / ".volvra" / "legacy-agents" / host
    note = LEGACY_NOTE.format(root=plugin_dir.as_posix())
    retired = []
    for role in LEGACY_ROLES:
        path = agents / f"volvra-{role}-owner{suffix}"
        if path.is_symlink() or not path.is_file():
            continue
        if note not in path.read_text(encoding="utf-8", errors="replace").splitlines():
            continue
        backup.mkdir(parents=True, exist_ok=True)
        target = backup / path.name
        index = 1
        while target.exists() or target.is_symlink():
            target = backup / f"{path.name}.{index}"
            index += 1
        path.rename(target)
        retired.append(str(target))
    return retired


def toml_path(path):
    raw = "\\\\?\\" + str(path) if os.name == "nt" else Path(path).as_posix()
    return raw.replace("\\", "\\\\")


def register_config(config_path, marketplace_dir):
    """在 Codex config.toml 中注册本地 marketplace 并启用插件，已注册时不改动。返回是否写入。"""
    config_path = Path(config_path)
    text = config_path.read_text(encoding="utf-8") if config_path.is_file() else ""
    blocks = []
    if f"[marketplaces.{MARKETPLACE_NAME}]" not in text:
        blocks.append(
            f"[marketplaces.{MARKETPLACE_NAME}]\nsource_type = \"local\"\nsource = \"{toml_path(marketplace_dir)}\"\n"
        )
    if f'[plugins."{PLUGIN_NAME}@{MARKETPLACE_NAME}"]' not in text:
        blocks.append(f'[plugins."{PLUGIN_NAME}@{MARKETPLACE_NAME}"]\nenabled = true\n')
    if not blocks:
        return False
    if config_path.is_file():
        shutil.copy2(config_path, config_path.with_name(config_path.name + ".volvra-bak"))
    config_path.parent.mkdir(parents=True, exist_ok=True)
    prefix = text.rstrip("\n") + "\n\n" if text.strip() else ""
    config_path.write_text(prefix + "\n".join(blocks), encoding="utf-8")
    return True


def read_version(root):
    return (Path(root) / "VERSION").read_text(encoding="utf-8").strip()


def prepare_plugin(root, plugin_dir, files, manifest_path):
    """两个宿主都从安装副本的 skills/ 发现技能，原目录保留给流程脚本和技能间引用。"""
    directories = skill_dirs(root)
    check_entry_sources(Path(root), files, directories)
    materialize(root, plugin_dir, files)
    annotated = annotate_tree(plugin_dir, cursor=manifest_path == CURSOR_MANIFEST)
    skills = flatten_skills(plugin_dir, directories)
    manifest = load_json(plugin_dir / manifest_path)
    manifest["skills"] = "./skills/"
    if manifest_path == CODEX_MANIFEST:
        manifest.setdefault("interface", {"displayName": "Volvra", "shortDescription": manifest.get("description", "")})
    write_json(plugin_dir / manifest_path, manifest)
    return {"dir": str(plugin_dir), "skills": skills, "annotated": annotated}


def install_cursor(root, home, files):
    home = Path(home)
    dst = home / ".cursor" / "plugins" / "local" / PLUGIN_NAME
    result = prepare_plugin(root, dst, files, CURSOR_MANIFEST)
    result["retired_agents"] = retire_legacy_agents(home, "cursor", dst)
    return result


def install_codex(root, home, files):
    home = Path(home)
    version = read_version(root)
    marketplace = home / f".{PLUGIN_NAME}" / "marketplace" / MARKETPLACE_NAME
    plugin_dir = marketplace / "plugins" / PLUGIN_NAME
    result = prepare_plugin(root, plugin_dir, files, CODEX_MANIFEST)
    write_json(marketplace / ".agents" / "plugins" / "marketplace.json", {
        "name": MARKETPLACE_NAME,
        "plugins": [{
            "name": PLUGIN_NAME,
            "source": {"source": "local", "path": f"./plugins/{PLUGIN_NAME}"},
            "policy": {"installation": "AVAILABLE", "authentication": "ON_INSTALL"},
            "category": "Productivity",
        }],
    })

    cache_root = home / ".codex" / "plugins" / "cache" / MARKETPLACE_NAME / PLUGIN_NAME
    if cache_root.is_dir():
        for old in cache_root.iterdir():
            remove_tree(old)
    shutil.copytree(plugin_dir, cache_root / version)

    registered = register_config(home / ".codex" / "config.toml", marketplace)
    return {
        **result,
        "cache": str(cache_root / version),
        "retired_agents": retire_legacy_agents(home, "codex", plugin_dir),
        "config_updated": registered,
    }


def main(argv=None):
    sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description="把 Volvra 插件安装到本机 Cursor 和 Codex")
    parser.add_argument("--root", type=Path, default=ROOT, help="仓库根目录")
    parser.add_argument("--home", type=Path, default=Path.home(), help="用户目录（默认当前用户）")
    parser.add_argument("--target", choices=("all", "cursor", "codex"), default="all")
    args = parser.parse_args(argv)
    try:
        files = tracked_files(args.root)
        check_flow_imports(args.root, files)
        result = {"version": read_version(args.root)}
        if args.target in ("all", "cursor"):
            result["cursor"] = install_cursor(args.root, args.home, files)
        if args.target in ("all", "codex"):
            result["codex"] = install_codex(args.root, args.home, files)
    except (InstallError, subprocess.CalledProcessError, OSError) as exc:
        print(f"安装失败：{exc}")
        return 1
    print(json.dumps(result, ensure_ascii=False, indent=2))
    if "cursor" in result:
        print("Cursor 执行 Developer: Reload Window。首次接入用 /volvra-project-init，交付需求用 /volvra-flow-owner。")
    if "codex" in result:
        print("重启 Codex，在新会话输入 $volvra。首次接入选 volvra:volvra-project-init，交付需求选 volvra:volvra-flow-owner。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
