"""
/*********************************************************************************
 ** Copyright (C), 2019-2029, OPLUS Mobile Comm Corp., Ltd
 ** All rights reserved.
 **
 ** File: - plugin_version.py
 ** Description: 插件版本管理脚本。以 VERSION 为唯一来源，校验各宿主插件清单与 CHANGELOG 的一致性，并执行升版。
 ** Version: 1.0
 ** Date: 2026/12/25
 ** Author: limao2@Apps.Gallery
 **
 ** ------------------------------- Revision History: ----------------------------
 ** <author> <date> <version> <desc>
 ** ------------------------------------------------------------------------------
 ** limao2@Apps.Gallery 2026/12/25 1.0 INIT
 *********************************************************************************/
"""

import argparse
import json
import re
import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
VERSION_FILE = "VERSION"
CHANGELOG_FILE = "CHANGELOG.md"
MANIFESTS = (
    ".cursor-plugin/plugin.json",
    ".claude-plugin/plugin.json",
    ".codex-plugin/plugin.json",
)
PARTS = ("major", "minor", "patch")
SEMVER_PATTERN = re.compile(r"^(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)$")
UNRELEASED_HEADING = "## [Unreleased]"
SECTION_PATTERN = re.compile(r"^## \[", re.MULTILINE)


class VersionError(Exception):
    """版本命令无法执行时抛出，main 会把它转成失败输出。"""


def parse(version):
    match = SEMVER_PATTERN.match(version)
    if not match:
        raise VersionError(f"版本号不符合 MAJOR.MINOR.PATCH：{version!r}")
    return tuple(int(n) for n in match.groups())


def bumped(version, part):
    major, minor, patch = parse(version)
    if part == "major":
        return f"{major + 1}.0.0"
    if part == "minor":
        return f"{major}.{minor + 1}.0"
    return f"{major}.{minor}.{patch + 1}"


def read_version(root):
    path = Path(root) / VERSION_FILE
    if not path.is_file():
        raise VersionError(f"缺少 {VERSION_FILE}")
    version = path.read_text(encoding="utf-8").strip()
    parse(version)
    return version


def load_manifest(root, rel):
    path = Path(root) / rel
    if not path.is_file():
        raise VersionError(f"缺少插件清单 {rel}")
    return json.loads(path.read_text(encoding="utf-8"))


def write_manifest(root, rel, data):
    text = json.dumps(data, ensure_ascii=False, indent=2) + "\n"
    (Path(root) / rel).write_text(text, encoding="utf-8")


def unreleased_body(changelog):
    """返回 [Unreleased] 标题之后、下一个版本标题之前的内容。"""
    start = changelog.find(UNRELEASED_HEADING)
    if start < 0:
        raise VersionError(f"{CHANGELOG_FILE} 缺少 {UNRELEASED_HEADING} 标题")
    body_start = start + len(UNRELEASED_HEADING)
    following = SECTION_PATTERN.search(changelog, body_start)
    body_end = following.start() if following else len(changelog)
    return body_start, body_end, changelog[body_start:body_end]


def check(root):
    """返回不一致问题列表，空列表表示通过。"""
    problems = []
    try:
        version = read_version(root)
    except VersionError as exc:
        return [str(exc)]

    names = set()
    for rel in MANIFESTS:
        try:
            data = load_manifest(root, rel)
        except (VersionError, json.JSONDecodeError) as exc:
            problems.append(f"{rel}：{exc}")
            continue
        names.add(data.get("name"))
        if data.get("version") != version:
            problems.append(f"{rel} 的 version 为 {data.get('version')!r}，与 {VERSION_FILE} 的 {version} 不一致")
    if len(names) > 1:
        problems.append(f"各插件清单的 name 不一致：{sorted(str(n) for n in names)}")

    changelog_path = Path(root) / CHANGELOG_FILE
    if not changelog_path.is_file():
        problems.append(f"缺少 {CHANGELOG_FILE}")
    else:
        changelog = changelog_path.read_text(encoding="utf-8")
        if UNRELEASED_HEADING not in changelog:
            problems.append(f"{CHANGELOG_FILE} 缺少 {UNRELEASED_HEADING} 标题")
        if f"## [{version}]" not in changelog:
            problems.append(f"{CHANGELOG_FILE} 缺少当前版本 {version} 的条目")
    return problems


def bump(root, part, today=None):
    """升版并同步清单和 CHANGELOG，返回新版本号。"""
    problems = check(root)
    if problems:
        raise VersionError("升版前校验未通过：\n" + "\n".join(f"- {p}" for p in problems))

    changelog_path = Path(root) / CHANGELOG_FILE
    changelog = changelog_path.read_text(encoding="utf-8")
    body_start, body_end, body = unreleased_body(changelog)
    if not body.strip():
        raise VersionError(f"{UNRELEASED_HEADING} 下没有条目，先记录本次变更再升版")

    new_version = bumped(read_version(root), part)
    released = (today or date.today()).isoformat()
    section = f"\n\n## [{new_version}] - {released}\n\n{body.strip()}\n\n"
    changelog = changelog[:body_start] + section + changelog[body_end:].lstrip("\n")
    changelog_path.write_text(changelog.rstrip("\n") + "\n", encoding="utf-8")

    for rel in MANIFESTS:
        data = load_manifest(root, rel)
        data["version"] = new_version
        write_manifest(root, rel, data)
    (Path(root) / VERSION_FILE).write_text(new_version + "\n", encoding="utf-8")
    return new_version


def main(argv=None):
    parser = argparse.ArgumentParser(description="Volvra 插件版本管理")
    parser.add_argument("--root", default=str(ROOT), help="仓库根目录")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("show", help="输出当前版本号")
    sub.add_parser("check", help="校验清单与 CHANGELOG 是否与 VERSION 一致")
    bump_parser = sub.add_parser("bump", help="升版并同步清单和 CHANGELOG")
    bump_parser.add_argument("part", choices=PARTS)
    args = parser.parse_args(argv)

    try:
        if args.command == "show":
            print(read_version(args.root))
        elif args.command == "check":
            problems = check(args.root)
            if problems:
                print("版本校验未通过：")
                for problem in problems:
                    print(f"- {problem}")
                return 1
            print(f"版本校验通过：{read_version(args.root)}")
        else:
            new_version = bump(args.root, args.part)
            print(f"已升版到 {new_version}，提交后打 tag：git tag v{new_version}")
    except VersionError as exc:
        print(exc)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
