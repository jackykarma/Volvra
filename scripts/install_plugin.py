"""
/*********************************************************************************
 ** Copyright (C), 2019-2029, limao
 ** All rights reserved.
 **
 ** File: - install_plugin.py
 ** Description: 把插件安装到本机 Cursor 和 Codex。按 git 跟踪的文件复制并展开符号链接，把 Owner 装到 Cursor 用户级子代理目录，为 Codex 汇总技能目录、安装 Owner 的 TOML 入口并注册本地 marketplace。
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
import json
import os
import re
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
CODEX_AGENTS = ".codex/agents"
ALIAS_DIRS = {".claude", ".codebuddy", ".workbuddy"}
SKIP_NAMES = {".git", "__pycache__", ".pytest_cache"}
OWNER_PATTERN = re.compile(r"^volvra-[a-z]+-owner\.md$")
NOTE_MARKER = "插件安装说明："
NOTE = (
    "> " + NOTE_MARKER + "本文件中以 `teams/`、`.agents/`、`templates/`、`scripts/`、`docs/` 开头的相对路径，"
    "均以插件目录 `{root}` 为根解析；`workspace/` 和 `.volvra/` 仍指当前项目。"
)


class InstallError(Exception):
    """安装无法继续时抛出，main 会把它转成失败输出。"""


def tracked_files(root):
    """返回 git 跟踪的文件（相对路径），未提交的改动不会被安装。"""
    result = subprocess.run(["git", "-C", str(root), "ls-files", "-z"], capture_output=True, check=True)
    return [p for p in result.stdout.decode("utf-8").split("\0") if p]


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
    """把 files 复制到 dst，符号链接展开为实体内容，跳过链接别名目录和缓存。"""
    root, dst = Path(root), Path(dst)
    remove_tree(dst)
    dst.mkdir(parents=True)
    for rel in files:
        parts = Path(rel).parts
        if parts[0] in ALIAS_DIRS or SKIP_NAMES.intersection(parts):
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


def annotate_tree(plugin_dir):
    """为安装目录中的技能和 Owner 定义加上路径说明，返回处理的文件数。"""
    count = 0
    for path in Path(plugin_dir).rglob("*.md"):
        if path.name == "SKILL.md" or OWNER_PATTERN.match(path.name):
            with open(path, encoding="utf-8", newline="") as f:
                text = f.read()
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


def flatten_skills(plugin_dir, rel_dirs):
    """把分散的技能目录汇总到 plugin_dir/skills，技能重名时报错。返回技能数。"""
    plugin_dir = Path(plugin_dir)
    out = plugin_dir / "skills"
    if out.exists():
        raise InstallError(f"插件根目录已有 skills/，无法为 Codex 汇总技能：{out}")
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


def install_agents(src_dir, dst_dir, plugin_dir):
    """把 Owner 的 TOML 入口装到 Codex 用户目录，定义文件改为插件目录下的绝对路径。返回安装的名称。"""
    dst_dir = Path(dst_dir)
    dst_dir.mkdir(parents=True, exist_ok=True)
    plugin_posix = Path(plugin_dir).as_posix()
    note = NOTE.format(root=plugin_posix)
    names = set()
    for toml in sorted(Path(src_dir).glob("*.toml")):
        text = toml.read_text(encoding="utf-8")
        text = text.replace("仓库文件 ", "文件 ")
        text = re.sub(r"(?<![\w/:.-])(teams/[\w./-]+\.md)", lambda m: f"{plugin_posix}/{m.group(1)}", text)
        close = text.rfind('"""')
        if close < 0:
            raise InstallError(f"{toml.name} 缺少 developer_instructions 多行字符串")
        text = f"{text[:close].rstrip()}\n{note}\n{text[close:]}"
        (dst_dir / toml.name).write_text(text, encoding="utf-8")
        names.add(toml.name)
    for old in dst_dir.glob(f"{PLUGIN_NAME}-*.toml"):
        if old.name not in names:
            old.unlink()
    return sorted(names)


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


def install_cursor_agents(plugin_dir, dst_dir, rel_dir):
    """把 Owner 定义装到 Cursor 用户级子代理目录，所有项目都能使用。返回安装的名称。"""
    dst_dir = Path(dst_dir)
    dst_dir.mkdir(parents=True, exist_ok=True)
    names = set()
    for agent in sorted((Path(plugin_dir) / rel_dir).glob("*.md")):
        shutil.copy2(agent, dst_dir / agent.name)
        names.add(agent.name)
    for old in dst_dir.glob(f"{PLUGIN_NAME}-*.md"):
        if old.name not in names:
            old.unlink()
    return sorted(names)


def install_cursor(root, home, files):
    home = Path(home)
    dst = home / ".cursor" / "plugins" / "local" / PLUGIN_NAME
    materialize(root, dst, files)
    annotated = annotate_tree(dst)
    manifest = load_json(dst / CURSOR_MANIFEST)
    agents_rel = manifest.pop("agents", None)
    agents = []
    if agents_rel:
        agents = install_cursor_agents(dst, home / ".cursor" / "agents", agents_rel)
        write_json(dst / CURSOR_MANIFEST, manifest)
    return {"dir": str(dst), "annotated": annotated, "agents": agents}


def install_codex(root, home, files):
    home = Path(home)
    version = read_version(root)
    marketplace = home / f".{PLUGIN_NAME}" / "marketplace" / MARKETPLACE_NAME
    plugin_dir = marketplace / "plugins" / PLUGIN_NAME
    materialize(root, plugin_dir, files)
    skills = flatten_skills(plugin_dir, skill_dirs(root))
    annotated = annotate_tree(plugin_dir)

    manifest = load_json(plugin_dir / CODEX_MANIFEST)
    manifest["skills"] = "./skills/"
    manifest.setdefault("interface", {"displayName": "Volvra", "shortDescription": manifest.get("description", "")})
    write_json(plugin_dir / CODEX_MANIFEST, manifest)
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

    agents = install_agents(Path(root) / CODEX_AGENTS, home / ".codex" / "agents", plugin_dir)
    registered = register_config(home / ".codex" / "config.toml", marketplace)
    return {
        "dir": str(plugin_dir),
        "cache": str(cache_root / version),
        "skills": skills,
        "annotated": annotated,
        "agents": agents,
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
        result = {"version": read_version(args.root)}
        if args.target in ("all", "cursor"):
            result["cursor"] = install_cursor(args.root, args.home, files)
        if args.target in ("all", "codex"):
            result["codex"] = install_codex(args.root, args.home, files)
    except (InstallError, subprocess.CalledProcessError, OSError) as exc:
        print(f"安装失败：{exc}")
        return 1
    print(json.dumps(result, ensure_ascii=False, indent=2))
    print("安装完成。Cursor 执行 Developer: Reload Window，Codex 重启后生效。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
