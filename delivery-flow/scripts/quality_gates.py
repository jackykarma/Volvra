"""质量交付物中的必填字段、用例对照表和独立评审。"""
import re


REVIEW = "quality/test-cases-review.md"
# 中文可紧邻条款号，四级编号和更长的数字不能匹配成三级编号。
CLAUSE_PATTERN = re.compile(r"(?<![\d.])\d+\.\d+\.\d+(?!\d|\.\d)")
CASE_FIELDS = ("优先级", "前置条件与数据构造", "步骤", "预期结果（应发生）", "预期结果（不应发生）")
REVIEW_FIELDS = ("用例版本", "独立风险", "条款与异常分支", "错误实现", "边界与时序", "数据与断言",
                 "副作用", "重复与缺口", "评审结论")


def meaningful(value):
    return (isinstance(value, str) and value.strip().lower() not in
            ("", "-", "—", "待填", "待补充", "待定", "todo", "正常", "成功", "功能正常")
            and not re.fullmatch(r"<[^>]*>", value.strip()))


def specific(value):
    return meaningful(value) and value.strip() not in ("无", "略", "同上", "通过", "不适用")


def checked(value):
    """通过依据不能同时声明未检查。失败报告仍可如实写明未执行项。"""
    # “撤权后未执行写入”可以是正确的观察，只对检查本身的执行状态作判断。
    return specific(value) and not re.search(
        r"(?:未|没有|无法|待)(?:实际|进行|完成|做)?(?:核查|核对|检查|评审|复验|实测|验证|自测|测试)"
        r"|(?:^|[\s，,。；;：:]|流程|路径|场景|检查|自测|测试|用例|回归|冒烟)"
        r"(?:尚|仍|暂|都|均)?(?:未|没有|无法|待)(?:实际|完成)?(?:执行|运行)"
        r"|\bnot (?:checked|reviewed|run|executed|tested|verified)\b", value, re.I)


def fields(text, names, label):
    """只识别行首字段。禁止同名字段覆盖前一条结论。"""
    result = {}
    for name in names:
        values = re.findall(rf"^(?:-[ \t]*)?{re.escape(name)}[：:][ \t]*(.*)$", text, re.M)
        if len(values) != 1 or not meaningful(values[0]):
            raise ValueError(f"{label} 需填写一行有效的「{name}」")
        result[name] = values[0].strip()
    return result


def check_case(case, body):
    data = fields(body, CASE_FIELDS, case)
    if data["优先级"] not in ("P0", "P1", "P2"):
        raise ValueError(f"{case} 优先级须为 P0、P1 或 P2")
    if any(value == "无" for value in data.values()):
        raise ValueError(f"{case} 请写明测试操作、应发生和不应发生的结果")
    return data["优先级"]


def check_matrix(text, ids):
    conclusions = re.findall(r"^-[ \t]*结论[：:][ \t]*(.*)$", text, re.M)
    if conclusions and (len(conclusions) != 1 or conclusions[0].strip() not in ("可交出", "修改后交出")):
        raise ValueError("测试用例结论未通过，请先解决阻塞项")
    sections = re.split(r"^##[ \t]+(?:[二2]、)?错误实现对照[ \t]*$", text, flags=re.M)
    if len(sections) != 2:
        raise ValueError("请按用例设计模板填写「错误实现对照」表")
    body = re.split(r"^#{1,3}\s", sections[1], maxsplit=1, flags=re.M)[0]
    rules = {}
    for line in body.splitlines():
        if not line.strip().startswith("|"):
            continue
        row = [cell.strip() for cell in line.strip().strip("|").split("|")]
        if row == ["规则", "可能的错误实现", "区分用例"] or re.fullmatch(r":?-+:?", row[0]):
            continue
        if len(row) != 3 or not all(map(meaningful, row)):
            raise ValueError("错误实现对照需列出规则、可能的错误实现和区分用例")
        rule, mistake, refs = row
        unknown = set(re.split(r"[,，、\s]+", refs)) - ids
        if unknown:
            raise ValueError(f"错误实现对照引用了未登记的用例 {sorted(unknown)}")
        rules.setdefault(rule, set()).add(mistake)
    incomplete = [name for name, mistakes in rules.items() if len(mistakes) < 2]
    if not rules or incomplete:
        raise ValueError("每条关键规则至少列出两种不同的错误实现及区分用例 " + "、".join(incomplete))
    return {"rules": len(rules), "faults": sum(map(len, rules.values()))}


def check_review(req, state, receipt):
    if receipt.get("isolation") != "isolated":
        raise ValueError("用例评审须隔离设计者上下文，无法隔离时请提交 needs-human")
    text = (req / REVIEW).read_text(encoding="utf-8-sig")
    structured = state.get("receipt_version") == 2
    names = REVIEW_FIELDS[:-1] if structured else REVIEW_FIELDS
    data = fields(text, names, REVIEW)
    if structured:
        data["评审结论"] = "通过" if receipt["conclusions"][REVIEW] == "pass" else "需修改"
    if data["用例版本"] != state["evidence"]["plan"]["sha256"]:
        raise ValueError("用例评审版本与本轮规划不一致")
    if data["评审结论"] not in ("通过", "需修改"):
        raise ValueError("评审结论只能填通过或需修改")
    if data["评审结论"] == "通过":
        if any(data[name] == "无" for name in REVIEW_FIELDS if name != "重复与缺口"):
            raise ValueError("请逐项说明独立风险和用例覆盖依据")
        cases = state["evidence"]["plan"]["cases"]
        ids = {c["id"] for c in cases}
        refs = set(re.findall(r"TC-[0-9]+", data["条款与异常分支"]))
        if not refs or refs - ids:
            raise ValueError("请在「条款与异常分支」引用本轮登记的用例")
        links = {(c["integration"], c["id"]) for c in cases if c.get("integration")}
        if links:
            reviewed = set(re.findall(r"(?<![\w-])(I\d+)\s*=\s*(TC-\d+)(?![\w-])", data["边界与时序"], re.ASCII))
            if links != reviewed:
                raise ValueError(f"「边界与时序」须按 I1=TC-01 核对联测用例，差异 {sorted(links ^ reviewed)}")


def api_changed(state):
    return "api" in state.get("routing", {}).get("facts", {}).get("changes", [])


def check_api_cases(state, cases):
    if api_changed(state) and not any("api" in c["tags"] for c in cases):
        raise ValueError("入口含 api 改动，须补充标注 api 的可执行接口用例，重新规划并独立评审")


def reports(state):
    tags = {t for case in state["evidence"]["plan"]["cases"] for t in case["tags"]}
    paths = []
    if state["flags"]["has_ui"]:
        paths.append("quality/ui-fidelity-test.md")
    if "device" in tags:
        paths.append("quality/device-test.md")
    if "api" in tags or api_changed(state):
        paths.append("quality/integration-test.md")
    return paths
