"""按已评审定义维护项目用例，项目编号与本轮 TC 编号分别管理。"""
import json
import re
from copy import deepcopy

from case_store import checksum


def source(doc):
    return f"{doc['requirement_id']}-r{doc['revision']}"


def shareable(value):
    """只做明显敏感内容的兜底过滤，审批责任仍归质量团队。"""
    text = json.dumps(value, ensure_ascii=False)
    return not re.search(
        r"(?i)(?:\b(?:password|api[_-]?key|access[_-]?token|secret|authorization|cookie)|密码|口令|令牌)"
        r"[\s:：=\\\"']{1,12}[^\s,，。；\\\"']{4,}|bearer\s+[a-z0-9_.-]{6,}|"
        r"-----BEGIN [A-Z ]*PRIVATE KEY-----|(?:[a-z]:[/\\]users[/\\]|/users/|/home/)[^\\/\s]+[/\\]", text)


def public(doc, warnings):
    doc = deepcopy(doc)
    if not shareable(doc["impact_map"]):
        raise ValueError("模块关系含敏感内容，须脱敏后归档")
    hidden = {}
    for tc, row in list(doc["cases"].items()):
        if row.get("restricted") or not shareable(row):
            hidden[tc] = doc["cases"].pop(tc)
            warnings.append(f"{source(doc)}/{tc} 是受限内容或可能含敏感信息，未共享")
    if hidden:
        doc["withdrawn"] = sorted(hidden)
    mapping = doc["impact_map"]
    if mapping:
        # 非公开用例独占的模块、路径和关联标识都不进入共享清单。
        modules = mapping["modules"]
        public = doc["cases"].keys()
        def references(rows, name):
            if name == "pages":
                return {r["page_id"] for r in rows.values() if r.get("page_id")}
            return {m for r in rows.values() for m in r.get("motion_ids", [])}
        private = {k: references(hidden, k) - references(doc["cases"], k) for k in ("pages", "motion")}
        mapping["smoke"] = [tc for tc in mapping.get("smoke", []) if tc in public]
        for name, fields in list(modules.items()):
            if fields.get("cases"):
                fields["cases"] = [tc for tc in fields["cases"] if tc in public]
                if not fields["cases"]:
                    del modules[name]
        for fields in modules.values():
            for kind, omitted in private.items():
                if kind in fields:
                    fields[kind] = [v for v in fields[kind] if v not in omitted]
            if "depends_on" in fields:
                fields["depends_on"] = [k for k in fields["depends_on"] if k in modules]
    return doc


def withdraw(data, doc, warnings):
    """撤回当前工作区及后续推荐中的正文。已提交的 Git 历史需要单独核对。"""
    label = source(doc)
    entry = data["index"]["sources"].get(label)
    if not entry:
        return
    for tc in doc.get("withdrawn", []):
        origin = label + "/" + tc
        if tc not in entry["assets"]:
            continue
        entry["assets"].pop(tc)
        removed = []
        def matches(row):
            return row["source"] == label and row["id"] == tc

        # 合并后来源映射已经指向承接项，按原版本身份逐项核对，不能删除承接项。
        erased = set()
        for section in ("active", "retired"):
            for key, row in list(data[section].items()):
                if matches(row):
                    removed.append(data[section].pop(key))
                    erased.add(key)
                else:
                    row["origins"].pop(origin, None)
        for key, versions in list(data["history"].items()):
            keep = []
            for item in versions:
                row = item["definition"]
                if matches(row):
                    removed.append(row)
                else:
                    row["origins"].pop(origin, None)
                    keep.append(item)
            if keep:
                data["history"][key] = keep
            else:
                data["history"].pop(key)
        for group in data["index"]["sources"].values():
            group["assets"] = {t: i for t, i in group["assets"].items() if i not in erased}
        for field in ("modules", "scripts", "fixtures"):
            retained = {v for r in data["active"].values() for v in r.get(field, [])}
            for item in {v for r in removed for v in r.get(field, [])} - retained:
                data[field].pop(item, None)
        for module in data["modules"].values():
            if "depends_on" in module:
                module["depends_on"] = [n for n in module["depends_on"] if n in data["modules"]]
            for kind in ("pages", "motion"):
                def ids(row):
                    return {row.get("page_id")} if kind == "pages" else set(row.get("motion_ids", []))
                omit = {v for row in removed for v in ids(row)}
                omit -= {v for row in data["active"].values() for v in ids(row)}
                if kind in module:
                    module[kind] = [v for v in module[kind] if v not in omit]
        warnings.append(f"{label}/{tc} 已从当前清单撤回。请另行核对已提交的历史和其他副本。")


def identity(row):
    # 签名只证明步骤及断言相同，额外核对风险、数据环境、模块和取证要求。
    body = re.sub(r"^###\s+TC-\d+\s+", "", row["body"]).strip()
    return checksum([row.get("signature") or body, row.get("modules"), row.get("environment", ""),
                     *[row.get(k) for k in ("page_id", "motion_ids", "priority", "tags", "requires", "red_lines",
                                             "decisions", "scripts", "fixtures")]])


def _remember(data, key, row, reason):
    data["history"].setdefault(key, []).append({"reason": reason, "definition": deepcopy(row)})


def _combine(row, previous):
    for name in ("origins", "bugs", "observations"):
        row[name] = {**previous.get(name, {}), **row.get(name, {})}
    row["smoke"] = previous.get("smoke", False) or row["smoke"]


def _definition(row):
    content = {k: v for k, v in row.items() if k not in {
        "version", "observations", "bugs", "origins", "status", "issues", "baseline", "source", "revision",
        "requirement_id", "id", "asset_id", "fingerprint", "resource_versions"}}
    content["body"] = re.sub(r"^###\s+TC-\d+\s+", "", content["body"])
    return content


def _choose(data, row, matches, origins, previous):
    key = row.get("asset_id")
    if key:
        if key not in data["active"]:
            raise ValueError("指定的项目用例不存在或已退役")
        return key
    origin = row["source"] + "/" + row["id"]
    if origin in origins:
        return origins[origin]
    if row["fingerprint"] in matches:
        return matches[row["fingerprint"]]
    # 同一需求的后续修订沿用原 TC 及标题时保留身份。跨需求改写须显式绑定。
    if previous:
        return previous
    return "QA-" + checksum(origin)[:20]


def apply(data, doc, *, observations=None, historical=False):
    """每次仅更新本次涉及的用例，缺席不等于删除。"""
    active, retired = data["active"], data["retired"]
    rid, rev = doc["requirement_id"], doc["revision"]
    label = source(doc)
    mapping = doc["impact_map"]
    modules = mapping.get("modules", {})
    matches = {row["fingerprint"]: k for k, row in active.items()}
    origins = {origin: k for k, row in active.items() for origin in row["origins"]}
    prior = {(row["id"], row["title"]): k for k, row in active.items()
             if row["requirement_id"] == rid and row["revision"] < rev}
    links = {}
    for tc, item in doc["cases"].items():
        row = deepcopy(item)
        if historical:
            row.pop("asset_id", None)
        row.update(requirement_id=rid, revision=rev, source=label, baseline=doc.get("build") or doc.get("base"),
                   modules=sorted(k for k, m in modules.items() if tc in m.get("cases", [])),
                   smoke=tc in mapping.get("smoke", []), status="active", issues=[], version=1,
                   origins={label + "/" + tc: doc["plan_sha256"]},
                   bugs={rid + "/" + b: info for b, info in row.pop("defects", {}).items()},
                   observations=(observations or {}).get(tc, {}))
        row["fingerprint"] = identity(row)
        key = _choose(data, row, matches, origins, prior.get((tc, row["title"])))
        if key in retired:
            if historical:
                continue
            raise ValueError(f"{key} 已退役，请核对原始需求")
        row["asset_id"] = key
        old = active.get(key)
        if old:
            # 旧轮次迟到的验证、重复归档和同义条目只能补来源与缺陷，不能覆盖新版正文。
            if (old["source"] != label and label + "/" + tc in origins
                    or historical and old["requirement_id"] != rid
                    or old["source"] == label and old["id"] != tc
                    or historical and old["requirement_id"] == rid and old["revision"] > rev):
                _combine(old, row)
                old["bugs"].update(row["bugs"])
                old["observations"].update(row["observations"])
                links[tc] = key
                continue
            _combine(row, old)
            row["version"] = old["version"]
            if _definition(old) != _definition(row):
                _remember(data, key, old, "reviewed-update")
                row["version"] += 1
            matches.pop(old["fingerprint"], None)
        active[key] = row
        links[tc] = origins[label + "/" + tc] = matches[row["fingerprint"]] = key
    # 保留没有直接用例的调用方，防止跨模块依赖丢失。
    for name, info in modules.items():
        merged = data["modules"].setdefault(name, {})
        for field, values in info.items():
            if field != "cases":
                merged[field] = sorted(set(merged.get(field, [])) | set(values))
    data["index"]["sources"][label] = {
        "requirement_id": rid, "revision": rev, "plan_sha256": doc["plan_sha256"], "assets": links}
    return links


def check_changes(data, changes, assets):
    if not isinstance(changes, list):
        raise ValueError("case_changes 必须是列表")
    active = data["active"]
    used = set()
    bound = [item["asset_id"] for item in assets.values() if "asset_id" in item]
    if len(set(bound)) != len(bound) or any(k not in active for k in bound):
        raise ValueError("asset_id 须为不同的当前项目用例")
    for change in changes:
        if (not isinstance(change, dict) or change.get("action") not in ("retire", "merge")
                or not isinstance(change.get("reason"), str) or not change["reason"].strip()
                or not shareable(change)):
            raise ValueError("case_changes 须提供 retire 或 merge 及脱敏理由")
        key = change.get("id")
        if not isinstance(key, str) or key in used or key not in active or key in bound:
            raise ValueError("不能重复处理、删除已绑定或不存在的用例")
        used.add(key)
        fields = {"id", "action", "reason"}
        if change["action"] == "merge":
            into = change.get("into")
            fields.add("into")
            if not isinstance(into, str) or into == key or into not in active:
                raise ValueError("合并目标须为另一条有效项目用例")
        if set(change) != fields:
            raise ValueError("用例变更有未知字段")
    if any(change.get("into") in used for change in changes):
        raise ValueError("合并目标不能同时退役或再次合并")


def retire(data, changes, label):
    for change in changes:
        key = change["id"]
        row = data["active"].pop(key)
        _remember(data, key, row, change["reason"])
        row.update(version=row["version"] + 1, status="deprecated", disposition={**change, "source": label})
        if change["action"] == "merge":
            into = change["into"]
            target = data["active"][into]
            _remember(data, into, target, change["reason"])
            _combine(target, row)
            target["modules"] = sorted(set(target["modules"] + row["modules"]))
            target["version"] += 1
            target["fingerprint"] = identity(target)
            row["status"] = "merged"
            for group in data["index"]["sources"].values():
                for tc, old in group["assets"].items():
                    if old == key:
                        group["assets"][tc] = into
        data["retired"][key] = row


def indexes(data):
    suites = {"smoke": [], "regression": [], "defect-regression": [], "needs-review": [], "red-line": []}
    by_steps = {}
    for module in data["modules"].values():
        module["cases"] = []
    for key, row in sorted(data["active"].items()):
        suites["regression"].append(key)
        for suite, condition in (("smoke", row["smoke"]), ("red-line", row.get("red_lines")),
                                 ("defect-regression", row["bugs"]), ("needs-review", row["issues"])):
            if condition:
                suites[suite].append(key)
        for name in row["modules"]:
            data["modules"][name]["cases"].append(key)
        for bug in row["bugs"]:
            suites.setdefault("defect/" + bug, []).append(key)
        if row.get("signature"):
            by_steps.setdefault(row["signature"], []).append(key)
        for tag in row.get("tags", []):
            suites.setdefault("specialty/" + tag, []).append(key)
        if row.get("priority"):
            suites.setdefault("priority/" + row["priority"], []).append(key)
        if row.get("page_id"):
            suites.setdefault(f"page/{row['source']}/{row['page_id']}", []).append(key)
        for motion in row.get("motion_ids", []):
            suites.setdefault(f"motion/{row['source']}/{motion}", []).append(key)
    data["suites"] = suites
    data["index"]["possible_duplicates"] = [ids for ids in by_steps.values() if len(ids) > 1]
    data["index"]["counts"] = {"current": len(data["active"]), "retired": len(data["retired"]),
                               "review": len(suites["needs-review"]), "regression": len(suites["defect-regression"])}
