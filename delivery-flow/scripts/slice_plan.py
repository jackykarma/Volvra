"""校验技术方案的有序实现切片，以及需要联合验证的行为。"""
import re
from collections import defaultdict
from copy import deepcopy
from itertools import combinations

from quality_gates import specific


def enabled(state):
    return state.get("engineering", {}).get("slice_version") == 1 and bool(state.get("entry_clauses"))


def required_points(state, clause):
    criteria = state.get("entry_criteria", {})
    if clause not in criteria:
        return {"then"}
    points = {"then", "forbidden", "boundary", "exception"}
    if "performance" in criteria[clause]:
        points.add("performance")
    return points


def _concrete(value):
    return specific(value) and value.strip().lower() not in ("待确认", "tbd", "n/a")


def _records(raw, field, prefix, text_fields, reference_fields, optional=()):
    rows = raw.get(field)
    if not isinstance(rows, list) or (field == "slices" and not rows):
        raise ValueError(f"slice_plan.{field} 须为数组，至少安排一个实现切片")
    allowed = {"id", *text_fields, *reference_fields, *optional}
    seen = set()
    for index, row in enumerate(rows, 1):
        key = row.get("id") if isinstance(row, dict) else None
        if not isinstance(key, str) or not re.fullmatch(prefix + r"0*[1-9][0-9]*", key):
            raise ValueError(f"{field} 第 {index} 项须有 {prefix} 加正整数的 id")
        if key in seen:
            raise ValueError(f"{key} 编号重复")
        if extra := row.keys() - allowed:
            raise ValueError(f"{key} 含未定义字段 {sorted(extra)}")
        seen.add(key)
        for name in text_fields:
            if not _concrete(row.get(name)):
                raise ValueError(f"{key} 缺少具体的 {name}")
        for name in reference_fields:
            values = row.get(name)
            if (not isinstance(values, list) or not all(_concrete(v) and v == v.strip() for v in values)
                    or len(set(values)) != len(values)):
                raise ValueError(f"{key}.{name} 须为无重复的字符串数组")
        yield key, row


def _ownership(raw, clauses):
    owners, previous, used = {}, set(), set()
    for key, row in _records(raw, "slices", "S", ("goal", "verify", "rollback"),
                             ("owns", "depends_on", "protects", "shared"), ("kind",)):
        kind = row.get("kind", "behavior")
        if kind not in ("behavior", "prerequisite") or (kind == "behavior") != bool(row["owns"]):
            raise ValueError(f"{key} 行为片须有主责条款，只有兼容前置片 prerequisite 的 owns 必须为空")
        if unknown := set(row["depends_on"]) - previous:
            raise ValueError(f"{key}.depends_on 只能引用前序切片，需调整 {sorted(unknown)}")
        if invalid := (set(row["owns"]) | set(row["protects"])) - clauses:
            raise ValueError(f"{key} 引用了无效条款 {sorted(invalid)}")
        if repeated := (set(row["owns"]) & owners.keys()) | (set(row["owns"]) & set(row["protects"])):
            raise ValueError(f"{key} 主责重复，或把主责条款填入本片 protects {sorted(repeated)}")
        owners.update(dict.fromkeys(row["owns"], key))
        previous.add(key)
        used.update(row["depends_on"])
    if missing := clauses - owners.keys():
        raise ValueError(f"未分配主责切片的验收条款 {sorted(missing)}")
    if orphaned := previous - set(owners.values()) - used:
        raise ValueError(f"前置片 {sorted(orphaned)} 没有后续切片依赖")
    return owners


def _coverage(raw, owners):
    slices = {row["id"]: row for row in raw["slices"]}
    coverage = defaultdict(list)
    for key, row in _records(raw, "integrations", "I", ("scenario", "expected"), ("slices", "clauses")):
        participants, refs = set(row["slices"]), set(row["clauses"])
        if len(participants) < 2 or participants - slices.keys():
            raise ValueError(f"{key} 联测至少涉及两个已登记的切片")
        # 每个参与的业务片都须贡献主责条款，兼容前置片可参与但没有主责。
        business = {sid for sid in participants if slices[sid]["owns"]}
        if not refs or {owners.get(ref) for ref in refs} != business:
            raise ValueError(f"{key}.clauses 须逐片覆盖参与者的主责条款，不能引用无关条款")
        for pair in combinations(sorted(participants), 2):
            coverage[pair].append(refs)
    return coverage


def _links(rows, owners, dependencies):
    shared = defaultdict(list)
    for row in rows:
        for name in row["shared"]:
            for other in shared[name]:
                yield other, row["id"], set(), f"共享 {name}"
            shared[name].append(row["id"])
        for ref in row["protects"]:
            yield row["id"], owners[ref], {ref}, f"保护 {ref}"
    # 产品条款的影响关系可双向声明，不当作实现先后次序。
    for ref, related in dependencies.items():
        if invalid := {ref, *related} - owners.keys():
            raise ValueError(f"条款依赖引用了失效编号 {sorted(invalid)}")
        for other in related:
            if owners[ref] != owners[other]:
                yield owners[ref], owners[other], {ref, other}, "关联条款 " + "、".join(sorted((ref, other)))


def build(state, raw):
    if not isinstance(raw, dict) or raw.keys() - {"revision", "slices", "integrations"}:
        raise ValueError("请用 slice_plan 对象提交 slices 和 integrations")
    revision = raw.get("revision", state["revision"])
    if type(revision) is not int or revision != state["revision"]:
        raise ValueError("slice_plan 修订号与当前需求不一致")
    owners = _ownership(raw, set(state["entry_clauses"]))
    coverage = _coverage(raw, owners)
    missing = set()
    for left, right, refs, reason in _links(raw["slices"], owners, state.get("slice_dependencies", {})):
        pair = tuple(sorted((left, right)))
        if not any(refs <= covered for covered in coverage[pair]):
            missing.add(f"{pair[0]} 与 {pair[1]}（{reason}）")
    if missing:
        raise ValueError("缺少跨片联测 " + "、".join(sorted(missing)))
    return dict(deepcopy(raw), revision=revision)
