"""体验设计的分流和定稿前评审。模式只管确认，正式稿决定哪些维度不能重做。"""
from quality_gates import meaningful


EXPLORE = ("volvra-design-research", "volvra-design-exploration")
CRITIQUE = "volvra-design-critique"
KINDS = {"autonomous": "explore", "preference": "explore", "provided": "preserve", "existing": "extend"}
DIMENSIONS = {"visual", "interaction"}


def kind_for(state):
    flags = state["flags"]
    if state.get("design_review_version") == 1 and flags.get("page_ids"):
        return KINDS.get(flags["design"]["strategy"])


def dispatch(action, state):
    kind = kind_for(state)
    if kind != "explore":
        exclude = EXPLORE if kind else (*EXPLORE, CRITIQUE)
        action["skills"] = [s for s in action["skills"] if s not in exclude]
    if state.get("design_review_version") == 1 and action.get("visual_source") == "skip":
        action["skills"] = [s for s in action["skills"] if s != "volvra-visual-design"]
    if kind:
        action["design_review"] = {
            "version": 1, "kind": kind, "pages": state["flags"]["page_ids"],
            "isolation": True, "guide": "docs/design/ux-design.md",
        }


def _specific(value):
    return meaningful(value) and value.strip() not in ("通过", "已完成", "同上", "无", "略", "不适用", "未验证")


def _required(row, *fields):
    for key in fields:
        if not _specific(row.get(key)):
            raise ValueError(f"design_review 缺少具体的 {key}")


def _observations(rows):
    return isinstance(rows, dict) and all(
        meaningful(key) and _specific(value)
        for key, value in rows.items())


def _exploration(data, specs):
    if not isinstance(data, dict):
        raise ValueError("自主设计须在 design_review.exploration 记录研究和方案选择")
    _required(data, "page", "basis", "selected", "reason")
    choices = data.get("alternatives")
    if (data["page"] not in specs or not _observations(choices) or not 1 <= len(choices) <= 3
            or data["selected"] not in choices):
        raise ValueError("exploration 须指定代表页、各候选的差异与观察，并从 alternatives 中选择定稿")
    if len(choices) == 1:
        _required(data, "single_reason")
    elif any(len({v.strip().casefold() for v in items}) != len(choices)
             for items in (choices, choices.values())):
        raise ValueError("alternatives 的方案名和实测观察须能区分各方案")


def _provided(state, specs):
    supplied = state["flags"]["design"]["input"]
    originals = state["baselines"]["sources"]["hashes"]
    for page, row in specs.items():
        given = row.get("provided")
        if not isinstance(given, dict) or not given.keys() <= DIMENSIONS:
            raise ValueError(f"{page} 须在 provided 按 visual、interaction 登记原稿，缺页写空对象")
        if supplied != "partial" and given.keys() != (DIMENSIONS if supplied == "both" else {supplied}):
            raise ValueError(f"{page} provided 覆盖维度与 design.input={supplied} 不一致")
        if any(not isinstance(path, str) or path not in originals for path in given.values()):
            raise ValueError(f"{page} provided 只能引用本轮已登记的正式稿")
        # 空对象只允许 partial 的整页补稿。补稿路径由页面验收按 visual_source 核对。
        if given and row["source"] != given.get("visual", given.get("interaction")):
            raise ValueError(f"{page} 设计来源 source 须引用该页正式稿，有视觉原稿时优先引用视觉原稿")
        if not given and row["source"] in originals:
            raise ValueError(f"{page} 引用原稿时须在 provided 登记覆盖维度")


def validate(state, receipt, specs):
    kind = kind_for(state)
    if not kind:
        return
    review = receipt.get("design_review")
    if not isinstance(review, dict) or review.get("kind") != kind:
        raise ValueError(f"本轮须提交 design_review，kind 应为 {kind}")
    required = (*EXPLORE, CRITIQUE) if kind == "explore" else (CRITIQUE,)
    if any(item.get("skill") in required for item in receipt["skipped"]):
        raise ValueError("不得把本轮要求的设计研究、探索或评审列入 skipped")
    _required(review, "author", "reviewer")
    if review.get("isolation") == "isolated":
        if review["author"].strip().casefold() == review["reviewer"].strip().casefold():
            raise ValueError("独立设计评审者不能与作者为同一会话")
    elif review.get("isolation") == "degraded":
        _required(review, "limitation")
    else:
        raise ValueError("design_review.isolation 须为 isolated 或 degraded")
    pages = review.get("pages")
    if not _observations(pages) or pages.keys() != specs.keys():
        raise ValueError("design_review.pages 须按本轮全部页面编号填写具体观察与评审结果")
    if kind == "explore":
        _exploration(review.get("exploration"), specs)
    elif "exploration" in review:
        raise ValueError("原稿补缺或存量延续不得提交 exploration 重选方案")
    if kind == "preserve":
        _provided(state, specs)
    elif any("provided" in row for row in specs.values()):
        raise ValueError("只有正式稿允许填写 provided，参考图不能当作原稿")
