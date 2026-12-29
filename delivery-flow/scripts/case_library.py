"""质量团队的跨需求用例目录。只提供复用候选，不改变当前用例或证据判定。"""
import case_catalog
from case_import import snapshot
from case_resources import metadata
from case_store import cache_directory


def archive(req, state, stage, receipt):
    verdict = receipt["verdict"]
    if stage == "test-planning" and verdict == "pass":
        state.pop("case_assets", None)
        assets = metadata(receipt.get("case_assets", {}), state["evidence"]["plan"])
        if assets:
            state["case_assets"] = assets
        return
    if not (stage == "test-case-review" and verdict == "pass"
            or stage in ("verification", "release-gate") and verdict in ("pass", "fail")):
        return
    directory = cache_directory(req.parents[1])
    if not directory:
        return
    if not state.get("evidence", {}).get("plan"):
        return
    doc = snapshot(req, state, stage)
    case_catalog.update(req, state, doc, directory)


def recommend(req, state, git, stage):
    directory = cache_directory(req.parents[1])
    if not directory:
        return {"mode": "empty", "groups": []}
    return case_catalog.recommend(req, state, git, stage, directory)
