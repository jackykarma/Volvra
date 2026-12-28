"""只从指定提交提取可核验的文件和版本，不修改画像、确认记录或业务条目。"""

import json
import re
from pathlib import PurePosixPath

from kb_git import COMMIT_PATTERN, KbError


def _public(path):
    # 工程观察不能把其他需求、质量材料、隐藏目录或凭据文件名带给非质量角色。
    return (len(path) <= 240 and re.fullmatch(r"[\w./+@ ()-]+", path)
            and not re.search(r"(?:^|/)(?:secrets?|credentials?|passwords?|private|token)(?:[./_-]|$)", path, re.I)
            and not any(part.startswith(".") or part.casefold() in {
                "workspace", "qa", "quality", "secrets", "credentials", "private", "node_modules", "vendor"
            } for part in path.split("/")))


def _version(name, text):
    if name == "VERSION":
        value = text.strip()
    elif name == "package.json":
        try:
            value = json.loads(text).get("version")
        except (AttributeError, ValueError, RecursionError):
            return None
    else:
        match = re.search(r'(?m)^\s*versionName\s*=?\s*["\x27]([^"\x27]+)["\x27]', text)
        value = match[1] if match else None
    if isinstance(value, str) and re.fullmatch(r"v?\d[\w.+-]{0,60}", value):
        return value


def snapshot(kb, profile, code_commit):
    meta, _ = kb.parse_front_matter(profile)
    base = kb.git.resolve_commit(meta["base_commit"])
    commit = kb.git.resolve_commit(code_commit or kb.git.head())
    published = meta.get("released_commit")
    release = (kb.git.resolve_commit(published) if isinstance(published, str)
               and COMMIT_PATTERN.fullmatch(published) and kb.git.commit_exists(published) else None)
    paths = kb.git._run("ls-tree", "-rz", commit)
    if paths.returncode:
        raise KbError("无法核对工程文件清单")
    files = {}
    for row in paths.stdout.rstrip("\0").split("\0"):
        info, _, path = row.partition("\t")
        if info.startswith("100") and _public(path):
            files[path] = info.split()[-1]
    diff = kb.git.changed_files(base, commit)
    changed = sorted(path for path in diff if _public(path))
    versions = {}
    names = ("VERSION", "package.json", "build.gradle", "build.gradle.kts")
    builds = sorted((p for p in files if PurePosixPath(p).name in names),
                    key=lambda p: (p.count("/"), p))
    for path in builds[:8]:
        result = kb.git._run("cat-file", "-s", files[path])
        if result.returncode or int(result.stdout) > 262144:
            continue
        version = _version(PurePosixPath(path).name, kb.git.show(commit, path))
        if version:
            versions[path] = version
    entry = re.compile(r"(?i)(?:^|/)(?:app|index|main|MainActivity|AppDelegate|AndroidManifest)\.\w+$")
    modules = sorted({name.split("/")[0] for name in files if "/" in name})
    return {"base_commit": base, "code_commit": commit, "released_commit": release,
            "changed": any(not p.startswith(("workspace/", ".volvra/")) for p in diff),
            "changed_count": len(changed), "paths": changed[:32], "modules": modules[:24],
            "entry_files": sorted(p for p in files if entry.search(p))[:16], "versions": versions}


def annotate(profile, facts):
    release = facts["released_commit"] or "未登记，不能用开发分支或标签推定"
    checks = ("画像基线后工程已变更。使用下方历史画像中的模块、版本和功能说明前，先核对本次提交。"
              if facts["changed"] else "与画像基线相比，未发现工程差异。")
    lines = ["### 本次工程核对", "", f"- 已发布提交为 {release}。",
             f"- 开发中提交为 {facts['code_commit']}，画像基线为 {facts['base_commit']}。",
             f"- 待核实的业务结论需回到需求和实测记录。{checks}",
             "- 没有投递条目时，不能凭旧画像推定当前行为。原有授权限制继续有效。"]
    for label, values in (("版本声明", [f"{path} {v}" for path, v in facts["versions"].items()]),
                          ("工程目录", facts["modules"]), ("入口文件候选", facts["entry_files"]),
                          (f"工程差异共 {facts['changed_count']} 个可列文件，最多列 32 个", facts["paths"])):
        if values:
            lines.append(f"- {label}　" + "、".join(f"`{item}`" for item in values))
    return "\n".join([*lines, "", "### 已确认的原始画像与授权", "", profile])
