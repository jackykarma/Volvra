"""同一轮内沿用较早切片的实测。只索引原件，不复制日志或补造最终提交的运行记录。"""
import json
import os
import platform
import re
import shutil
import sys
from functools import lru_cache
from pathlib import Path, PurePosixPath

import change_scope
import engineering_stability as stability
import evidence_files
import slice_plan
from quality_gates import specific

MANIFEST = "engineering/reuse-inputs.json"
LAYERS = ("unit", "integration", "ui")
ENVIRONMENT = ("LANG", "LC_ALL", "TZ", "PATH", "PYTHONPATH", "PYTHONHOME", "PYTHONOPTIMIZE", "PYTEST_ADDOPTS",
               "NODE_ENV", "NODE_OPTIONS", "JAVA_HOME", "JAVA_TOOL_OPTIONS", "GRADLE_OPTS", "ANDROID_HOME",
               "ANDROID_SERIAL", "ANDROID_SDK_ROOT", "CI")
GLOBAL = re.compile(r"(^|/)(?:settings\.gradle|gradle\.properties|gradlew|pom\.xml|pyproject\.toml|"
                    r"requirements[^/]*\.txt|go\.(?:mod|sum)|Cargo\.toml|tsconfig.*\.json|"
                    r"[^/]*\.gradle(?:\.kts)?|[^/]*\.lock|\.env)(?:$|[.])", re.I)


def enabled(state):
    return (state.get("engineering", {}).get("efficiency_version") == 1 and slice_plan.enabled(state)
            and stability.enabled(state) and change_scope.enabled(state))


def _file(root, name):
    if not isinstance(name, str) or not name or any(ch in name for ch in ":\\\0*?"):
        raise ValueError("请提供仓库内的相对文件名")
    rel = PurePosixPath(name)
    path = root.absolute() / rel
    if (not rel.parts or rel.is_absolute() or str(rel) != name or ".." in rel.parts
            or rel.parts[0] in (".git", "workspace", ".volvra") or path.resolve() != path or not path.is_file()):
        raise ValueError("输入文件不在项目内、缺失或含链接")
    return evidence_files.digest(path)


def _snapshot(req, state):
    """每次决策只读一次共同输入。环境说明由项目取证工具刷新，原值不进入日志。"""
    root = req.parent.parent
    info = evidence_files.local(req, MANIFEST)
    spec = json.loads(info.read_bytes())
    if (not isinstance(spec, dict) or set(spec) != {"config", "data", "environment"}
            or not specific(spec["environment"]) or not all(isinstance(spec[k], list) and all(
                isinstance(p, str) and p for p in spec[k]) for k in ("config", "data"))):
        raise ValueError("请列出配置、测试数据和实际环境")
    tracked = set(spec["config"] + spec["data"])
    files = lru_cache(maxsize=None)(lambda name: _file(root, name))
    common = dict(manifest=change_scope.digest(spec),
                  files={p: files(p) for p in tracked}, impact=change_scope.digest(state.get("impact_map")),
                  plan=state["engineering"]["slice_registration"]["plan_sha256"],
                  platform=[sys.platform, platform.release(), platform.machine(), sys.version],
                  env={k: os.environ.get(k) for k in ENVIRONMENT})
    base = change_scope.digest(common)

    @lru_cache(maxsize=None)
    def runner(exe):
        path = shutil.which(exe)
        if not path:
            raise ValueError("无法确认测试执行程序")
        return evidence_files.digest(Path(path))

    def fingerprint(entry):
        reg = state["engineering"]["slice_registration"]
        name = entry["test"]
        paths = reg["paths"][name]
        command = entry["command"]
        setup = entry.get("batch", {}).get("command", [])
        return change_scope.digest(dict(common=base, test=reg["tests"][name], command=command, setup=setup,
                                        runner=runner(command[0]), builder=runner(setup[0]) if setup else None,
                                        inputs={p: files(p) for p in paths}))

    return tracked, fingerprint


def capture(req, state, entry):
    """非必需的复用快照不可用时，仍可在最终提交按原流程验证。"""
    if entry["phase"] != "verify" or not enabled(state):
        return None
    reg = state["engineering"].get("slice_registration", {})
    if reg.get("tests", {}).get(entry["test"], {}).get("layer") not in LAYERS:
        return None
    try:
        return _snapshot(req, state)[1](entry)
    except (OSError, ValueError, KeyError, RuntimeError):
        return None


def _protected(row, cases, mandatory):
    if row.get("layer") not in LAYERS or row.get("risk_ids") or row.get("integrations"):
        return "未登记可复用层、设计风险或跨片联测"
    refs = set(row["points"])
    linked = [c for c in cases if refs.intersection(c.get("clauses", ()))]
    if not refs <= {ref for c in linked for ref in c.get("clauses", ())}:
        return "条款缺少质量映射"
    if any(c["id"] in mandatory or c.get("integration") for c in linked):
        return "冒烟、P0、红线、保护决策、必测场景或联测"
    return None


def _scope(state, name, modules, cases, corrected):
    """沿切片依赖和质量条款取并集。不能只凭作者选择的单个文件排除真实影响。"""
    reg = state["engineering"]["slice_registration"]
    row = reg["tests"][name]
    paths = reg["paths"][name]
    owned, _, unknown = change_scope.affected(modules, paths)
    if (not modules or not state["impact_map"].get("smoke") or unknown or not owned
            or change_scope.protected_paths(modules, paths)
            or not any(change_scope._owners(modules, p)[1] for p in paths)
            or not any(change_scope._owners(modules, p)[0] and not change_scope.TEST_FILE.search(p) for p in paths)):
        return set()
    slices = {row["slice"]}
    refs = set(row["points"])
    for part in reversed(state["engineering"]["slice_plan"]["slices"]):
        if part["id"] in slices:
            slices.update(part["depends_on"])
            refs.update(part["owns"] + part["protects"])
    for key, item in reg["tests"].items():
        if item["slice"] in slices:
            if key in corrected:
                return set()
            direct, _, missing = change_scope.affected(modules, reg["paths"][key])
            if missing:
                return set()
            owned.update(direct)
    linked = {c["id"] for c in cases if refs.intersection(c.get("clauses", ()))}
    mapped = set()
    for key, mod in modules.items():
        if hits := linked.intersection(mod.get("cases", ())):
            mapped.update(hits)
            owned.add(key)
    if linked - mapped or any(modules[key].get("risks") for key in owned):
        return set()
    return owned


def _changes(git, modules, source, head):
    paths = change_scope.changed(git, source, head)
    if not paths or change_scope.protected_paths(modules, paths) or any(GLOBAL.search(p) for p in paths):
        return None
    _, touched, unknown = change_scope.affected(modules, paths)
    if unknown or any(modules[m].get("risks") for m in touched):
        return None
    return touched, paths


class Decision:
    """预检和正式门禁共用。只在发现跨提交候选时读取 Git 与工作区。"""

    def __init__(self, req, state, git, head, *, items=()):
        self.state = state
        self.reg = state["engineering"]["slice_registration"]
        self.corrected = {it["test"] for it in items if sorted(it["paths"]) != self.reg["paths"][it["test"]]}
        self.modules = state.get("impact_map", {}).get("modules", {})
        self.cases = state["evidence"]["plan"]["cases"]
        self.required = stability.obligations(state["engineering"], state["revision"])
        # 这里只筛工程组合。blocking 的最终构建取证仍由 QA 全量执行，禁止用工程原件替代。
        self.mandatory = set().union(*change_scope._required_cases(state, cross_build=False).values())
        self.changes = lru_cache(maxsize=None)(lambda source: _changes(git, self.modules, source, head))
        self.files = lru_cache(maxsize=1)(lambda: git.tracked_inputs(head))
        self.snapshot = lru_cache(maxsize=1)(lambda: _snapshot(req, state))

    def reason(self, run, runs, diagnostics, paths):
        name = run["test"]
        row = self.reg["tests"][name]
        if run["phase"] != "verify" or name in self.required or self.state["stage"] == "fix":
            return "缺陷、专项或替代验证须在当前提交执行"
        if (any(r["phase"] == "diagnostic" or r["phase"] == "verify" and
                (r["exit_code"] != 0 or r.get("unverified")) for r in runs)
                or any(log["failed"] for log in diagnostics.values())):
            return "已有失败、波动或补充诊断"
        if self.state["engineering"].get("concurrency"):
            return "并发与时序须在当前提交验证"
        if reason := _protected(row, self.cases, self.mandatory):
            return reason
        if sorted(paths) != self.reg["paths"][name]:
            return "实交路径与登记不一致"
        scope = _scope(self.state, name, self.modules, self.cases, self.corrected)
        if not scope:
            return "代码、测试或依赖归属缺失或有调整，或涉及风险模块"
        if not run.get("inputs_sha256"):
            return "原实测缺少输入摘要"
        changes = self.changes(run["commit"])
        if not changes:
            return "无法确认增量，或变更涉及全局、敏感、未归属文件"
        touched, changed = changes
        if scope & touched:
            return "本片或依赖受到影响"
        try:
            extra, fingerprint = self.snapshot()
            if (not (extra | set(paths)) <= self.files() or extra.intersection(changed)
                    or fingerprint(run) != run["inputs_sha256"]):
                return "代码、测试、配置、数据或环境已变更"
        except (OSError, ValueError, KeyError, RuntimeError):
            return "无法核对输入或环境"
        return None


def source(run):
    return {k: run[k] for k in ("number", "commit", "log", "sha256", "inputs_sha256")}
