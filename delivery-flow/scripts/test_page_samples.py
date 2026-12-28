"""供流程集成测试用的单页需求、设计和各轮实测记录。"""
import json
import zlib

import page_fidelity as fidelity
from test_evidence_media import png

PAGE = {"source": "prd.md", "quote": "超过保留期的照片进入清理", "clause": "4.1.1",
        "entry": "图库中的已删除入口", "data": "本机图库", "state": "包含到期和未到期照片",
        "journey": ["打开已删除", "查看到期记录"], "controls": ["恢复", "清理"],
        "facts": {"列表": "按删除时间排列"}}
INTENT = {"pages": {"P01": PAGE}, "assumptions": {"Q1": {"impact": "detail", "reason": "沿用原保留期"}}}
SPEC = {"controls": PAGE["controls"], "facts": PAGE["facts"], "anchor": "已删除页",
        "interaction": "点照片查看详情", "forbidden": "提前清除", "layout": "双列", "visual": "浅色底栏",
        "reference": "experience/references/deleted.png"}


def screen(req, path, shade):
    target = req / path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(png(zlib.compress(bytes([0, 11, 24, shade]))))


def stage_files(req, stage, action, files):
    if stage == "ux-design" and fidelity.CONTRACT not in files:
        source = next((p for p in action["inputs"] if p.startswith("sources/design/")),
                      fidelity.PROTOTYPE if action["visual_source"] == "skip" else fidelity.DESIGN)
        files[fidelity.CONTRACT] = json.dumps({"P01": dict(SPEC, source=source)})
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
    row = {key: PAGE[key] for key in ("entry", "data", "state", "journey", "controls", "facts")}
    row.update(build=commit, environment="emulator", location="Trash.open", case="TC-01",
               checks={key: {"result": "pass", "observation": f"{key} 已核对两类删除记录与控件"}
                       for key in action["fidelity"]["dimensions"]})
    if stage == "verification":
        archive = json.loads((req / "quality/evidence/manifest.json").read_text(encoding="utf-8"))
        row["screen"] = next(("quality/evidence/" + f["path"] for run in reversed(archive["runs"])
                              for f in run["files"] if f["kind"] == "screenshot"), "missing.png")
    else:
        row["screen"] = f"flow/screens/{action['revision']}/{commit}/{stage}/deleted.png"
        screen(req, row["screen"], 97 if stage == "ux-review" else 82)
    return {"P01": row}
