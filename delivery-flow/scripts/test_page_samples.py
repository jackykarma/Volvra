"""供流程集成测试用的单页需求、设计和各轮实测记录。"""
import json
import zlib

import evidence_files
import page_fidelity as fidelity
from test_evidence_media import png

PAGE = {"source": "prd.md", "quote": "超过保留期的照片进入清理", "clause": "4.1.1",
        "entry": "图库中的已删除入口", "data": "本机图库", "state": "包含到期和未到期照片",
        "journey": ["打开已删除", "查看到期记录"], "controls": ["恢复", "清理"],
        "initial": "尚未选择照片", "steps": [{"action": "选择未到期照片", "after": "恢复按钮可用"}],
        "facts": {"列表": "按删除时间排列"}}
INTENT = {"pages": {"P01": PAGE}, "assumptions": {"Q1": {"impact": "detail", "reason": "沿用原保留期"}}}
SPEC = {"controls": PAGE["controls"], "facts": PAGE["facts"], "anchor": "已删除页",
        "interaction": "点照片查看详情", "forbidden": "提前清除", "layout": "双列", "visual": "浅色底栏",
        "profile": {"theme": "浅色", "font": "系统默认 100%", "sample": "删除记录 A"},
        "bounds": {"恢复": [10, 70, 60, 18], "清理": [90, 70, 60, 18]},
        "reference": "experience/references/deleted.png"}


def screen(req, path, shade, width=160, height=96, *, selected=False):
    target = req / path
    target.parent.mkdir(parents=True, exist_ok=True)
    # 浅色双列图库及工具栏。每轮时钟略有不同，选择照片后高亮缩略图并启用恢复按钮。
    rows = bytearray((b"\0" + bytes([241, 245, 250]) * width) * height)
    def rect(x, y, w, h, color):
        for j in range(y, min(height, y + h)):
            n = max(0, min(w, width - x))
            offset = (3 * width + 1) * j + 3 * x + 1
            rows[offset:offset + n * 3] = bytes(color) * n
    rect(10, 5, 49, 5, [28, 36, 55])
    rect(130, 5, 20, 5, [64, 86, shade])
    for x, color in ((10, [85, 143, 177]), (90, [198, 146, 89])):
        rect(x, 16, 60, 44, [28, 69, 120] if selected and x == 10 else [226, 228, 230])
        rect(x + 3, 19, 54, 38, color)
        rect(x + 10, 24, 10, 8, [240, 242, 188])
        rect(x + 3, 46, 54, 11, [64, 93, 89])
        rect(x, 70, 60, 18, [26, 91, 185] if selected and x == 10 else [190, 199, 210])
        rect(x + 15, 76, 30, 6, [255, 255, 255])
    target.write_bytes(png(zlib.compress(rows), width, height))
    return target


def baseline(req, state):
    path = screen(req, SPEC["reference"], 8)
    state["flags"]["page_refs"] = [SPEC["reference"]]
    state["baselines"]["ux"]["hashes"][SPEC["reference"]] = evidence_files.digest(path)


def qa_screens(req):
    return [screen(req, "before.png", 33), screen(req, "after.png", 34, selected=True)]


def design_review(kind):
    review = dict(kind=kind, author="design-1", reviewer="check-2", isolation="isolated",
                  pages={"P01": "选中未到期照片后，恢复按钮可用，清理与恢复有独立操作区"})
    if kind == "explore":
        review["exploration"] = dict(page="P01", basis="按产品原型用同一组到期照片比较",
            alternatives={"底栏": "选图后能直接点恢复", "详情": "须进入详情再点恢复"},
            selected="底栏", reason="批量恢复无需切换页面")
    return review


def stage_files(req, stage, action, files):
    if stage == "ux-design" and fidelity.CONTRACT not in files:
        source = next((p for p in action["inputs"] if p.startswith("sources/design/")),
                      fidelity.PROTOTYPE if action["visual_source"] == "skip" else fidelity.DESIGN)
        row = dict(SPEC, source=source)
        if action.get("design_review", {}).get("kind") == "preserve":
            supplied = action["design"]["input"]
            keys = ("visual", "interaction") if supplied == "both" else (
                "visual" if supplied == "partial" else supplied,)
            row["provided"] = dict.fromkeys(keys, source)
        files[fidelity.CONTRACT] = json.dumps({"P01": row})
        screen(req, SPEC["reference"], 8)
        return [SPEC["reference"]]
    if stage == "test-planning":
        name = "quality/test-cases.md"
        if name in files and "- 页面" not in files[name]:
            files[name] = files[name].replace("- 取证：", "- 页面：P01\n- 取证：ui ", 1)
    return []


def checks(req, stage, commit, action):
    if stage in fidelity.TRACE:
        return {"P01": {"quote": PAGE["quote"], "anchor": SPEC["anchor"], "location": "Trash.open",
                        "counterexample": "清理前一天的照片", "check": "按删除日期核对", "journey": PAGE["journey"]}}
    row = {key: PAGE[key] for key in ("entry", "data", "state", "journey", "controls", "facts", "initial", "steps")}
    row.update(build=commit, environment="emulator", location="Trash.open", case="TC-01",
               bounds=SPEC["bounds"], profile=SPEC["profile"],
               capture={"window": "com.example.gallery/Deleted", "method": "accessibility",
                        "landmarks": ["Gallery.trash", "Deleted.grid"]},
               checks={key: {"result": "pass", "observation": f"{key} 已核对两类删除记录与控件"}
                       for key in action["fidelity"]["dimensions"]})
    if stage == "verification":
        archive = json.loads((req / "quality/evidence/manifest.json").read_text(encoding="utf-8"))
        files = next((r["files"] for r in reversed(archive["runs"]) if r["case"] == row["case"]), [])
        images = ["quality/evidence/" + f["path"] for f in files if f["kind"] == "screenshot"]
        row["screen"] = images[0] if images else "missing.png"
        row["after_screen"] = images[1] if len(images) > 1 else "missing.png"
    else:
        folder = f"flow/screens/{action['revision']}/{commit}/{stage}"
        row.update(screen=f"{folder}/deleted.png", after_screen=f"{folder}/selected.png")
        shade = 97 if stage == "ux-review" else 82
        screen(req, row["screen"], shade)
        screen(req, row["after_screen"], shade + 1, selected=True)
    return {"P01": row}
