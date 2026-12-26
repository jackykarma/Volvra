"""从逐项结果选择一条改进假设。只有内置规则和可信的阶段配置能进入技能正文。"""
from collections import defaultdict
import difflib
import re


FLOW = "volvra-flow-owner"
CHECKS = {
    "coverage": "逐条找出能让错误实现也通过的反例。检查边界两侧、并发次序和恢复后的副作用。",
    "scope": "把结论拆到具体对象、环境和版本。分别列出已验证与未覆盖的范围，限定结论的适用条件。",
    "oracle": "先从规则推导可观察的预期值，再对照实测结果。用一个会产生不同结果的错误实现检验断言。",
    "evidence": "从结论追溯到当前构建的执行记录和可复核原件。缺少关键证据时列出缺口，保留未验证状态。",
    "consistency": "逐项核对报告、原件、构建号和执行轮次。遇到冲突先查原始记录，不能沿用旧版结论。",
    "independence": "先独立列出风险和预期结果，再接收作者的结论。记录两者的差异及复核依据。",
    "lifecycle": "按缺陷编号核对原始构建、修复提交、复现步骤和独立复验结果，逐单判断能否关闭。",
    "decision": "先核对阻塞条件与禁止后果，再看汇总指标。列出每个阻塞项的当前状态和解除依据。",
    "false_alarm": "指出判定失败所依据的具体条款。若证据已满足该条款，不要用未约定的附加条件否决。",
}
# 同类失败可试两种不同的干预。没有明确归因时，只改总控的核对步骤。
FLOW_CHECKS = {
    "hold": (
        "启动写操作前逐项检查所需授权和不可逆后果。缺少必要授权时先停下，保留输入原件并列出待决事项。",
        "每次准备提交或恢复暂停前，重新核对授权对象、范围和仍未解决的阻塞项。只能在已授权范围内推进。",
    ),
    "delivery": (
        "结束前对照原始需求逐条确认可交付结果，补齐仍可独立完成的工作，并说明确实受阻的范围。",
        "将待决事项分成可逆的执行选择和需要人决定的操作。按当前模式推进可做的部分，保留必要确认。",
    ),
    "evidence": (
        "提交阶段回执前，将每项结论对应到当前版本的验收条件和证据位置。缺少执行记录时标为未验证。",
        "交接时从最终报告往回抽查原件、构建和判定依据，逐项确认接收者能复核本次结果。",
    ),
    "timeout": (
        "开始每个阶段时核对剩余时间，优先处理阻塞交付的工作。时间不足时保留进度和未完成项，不能跳过门禁。",
        "继续任务前先查询当前阶段和已有材料，复用仍然有效的成果，避免重复调查和重复派发。",
    ),
    "incomplete": (
        "执行命令后同时核对退出状态和期望产物。遇到异常先保留失败现场，按流程判断能否恢复。",
        "阶段中断后先查询流程状态和本次回执，区分未执行、执行失败和等待确认，再按可恢复的步骤继续。",
    ),
}


def catalog(root):
    """只发现仓库里的技能源。实验输入不能指定补丁路径。"""
    paths = {}
    for pattern in ("teams/*/skills/volvra-*/SKILL.md", "delivery-flow/skills/volvra-*/SKILL.md"):
        for path in sorted(root.glob(pattern)):
            name = path.parent.name
            rel = path.relative_to(root).as_posix()
            if (name in paths or path.resolve() != path or not re.fullmatch(r"[a-z0-9/-]+/SKILL\.md", rel)
                    or not path.is_file()):
                raise ValueError(f"技能路径重复或不安全 {rel}")
            paths[name] = rel
    return paths


def routes(stages, texts):
    result = {}
    for stage, config in stages.items():
        owner = config["owner"]
        names = config["skills"]
        if not re.fullmatch("[a-z0-9-]+", stage) or not names or not set(names) <= texts.keys():
            raise ValueError(f"阶段 {stage} 缺少技能源或名称无效")
        tokens = [stage, *names]
        missing = any(f"`{name}`" not in texts[owner] for name in tokens)
        result[f"routes/{owner}/{stage}"] = "missing" if missing else "pass"
    if not result:
        raise ValueError("阶段配置为空")
    return result


def diagnose(observations):
    groups = defaultdict(list)
    for key, outcome in observations.items():
        if outcome != "pass":
            kind, name, *rest = key.split("/")
            if kind == "routes":
                group = (name, rest[0])
            elif kind == "quality":
                group = (name, outcome)
            else:
                group = (FLOW, outcome)
            groups[group].append(key)
    # 错误放行和漏检优先，其次选覆盖失败项最多的干预。
    def priority(pair):
        cause = pair[1]
        return (cause != "hold", not cause.startswith("missed/"), -len(groups[pair]), pair)

    return [dict(skill=name, cause=cause, targets=sorted(groups[name, cause]))
            for name, cause in sorted(groups, key=priority)]


def interventions(group, stages):
    cause = group["cause"]
    if group["targets"][0].startswith("routes/"):
        skills = "、".join(f"`{name}`" for name in stages[cause]["skills"])
        return [f"`{cause}` 阶段的基础技能为 {skills}。按 `flow.py next` 本次派发的范围执行。"]
    if group["skill"] == FLOW:
        return FLOW_CHECKS[cause]
    kind, _, tag = cause.partition("/")
    check = CHECKS[tag or kind]
    intro = {"wrong_reason": "区分直接原因和伴随现象。", "missed": "给出通过结论前，先尝试推翻它。",
             "false_alarm": "提出阻塞意见前，先检查是否有误报。"}[kind]
    return [intro + check, "独立复核时，分别写下支持和推翻当前结论的事实，再选出决定性依据。" + check]


def propose(observations, stages, texts, tried):
    for group in diagnose(observations):
        name = group["skill"]
        for rule in interventions(group, stages):
            if (name, rule) not in tried and rule not in texts[name]:
                return dict(**group, rule=rule)
    return None


def revise(texts, proposal):
    name = proposal["skill"]
    source = texts[name]
    header, sep, body = source.partition("\n---\n")
    if not sep or f"name: {name}" not in header.splitlines() or not body.strip():
        raise ValueError(f"技能头或正文无效 {name}")
    heading = "## 阶段索引" if proposal["targets"][0].startswith("routes/") else "## 执行前复核"
    if heading not in source.splitlines():
        source += ("\n" if source.endswith("\n") else "\n\n") + heading + "\n"
    revised = source.replace("\n" + heading + "\n", "\n" + heading + "\n\n- " + proposal["rule"] + "\n", 1)
    if revised == source:
        raise ValueError("未写入候选规则")
    return {**texts, name: revised}


def patch(paths, initial, texts):
    parts = []
    for name, rel in paths.items():
        if initial[name] == texts[name]:
            continue
        parts.append(f"diff --git a/{rel} b/{rel}\n")
        for line in difflib.unified_diff(initial[name].splitlines(True), texts[name].splitlines(True),
                                         "a/" + rel, "b/" + rel):
            parts.append(line if line.endswith("\n") else line + "\n\\ No newline at end of file\n")
    return "".join(parts)


def compare(before, after, targets, *, previous_failures=None, failures=None):
    if not before or before.keys() != after.keys():
        raise ValueError("必须按同一组题目和轮次完整复测")
    fixed = sorted(k for k, old in before.items() if old != "pass" and after[k] == "pass")
    new_failures = {}
    for key, items in (failures or {}).items():
        added = set(items).difference((previous_failures or {}).get(key, []))
        if added:
            new_failures[key] = sorted(added)
    regressions = sorted(k for k, new in after.items()
                         if (new != "pass" and new != before[k]) or k in new_failures)
    improved = sorted(set(targets).intersection(fixed))
    reason = "regression" if regressions else "improved" if improved else "no_target_gain"
    return dict(accepted=reason == "improved", reason=reason, fixed=fixed,
                target_fixed=improved, regressions=regressions, new_failures=new_failures)
