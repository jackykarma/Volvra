"""Offline stage replay against this checkout's actual delivery gates."""
import argparse
import base64
from collections import Counter
from contextlib import ExitStack
from copy import deepcopy
from datetime import datetime, timezone
import hashlib
from html import escape
import json
from pathlib import Path
import re
import subprocess
import sys
from uuid import uuid4
from zipfile import ZIP_DEFLATED, ZipFile

from worker import save

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
FIXTURES = HERE / "replays"
SCRIPTS = ROOT / "delivery-flow" / "scripts"

# FlowCase provides a temporary project, FakeGit, and the receipt writer used by
# the flow integration tests. Its advance() ends with the real Flow.complete().
original_path = sys.path[:]
try:
    sys.path.insert(0, str(SCRIPTS))
    import test_flow as fixture
    from test_flow import C1, C2, HAPPY, RID, flow
finally:
    sys.path[:] = original_path

RELEASE = flow.qa_evidence.RELEASE
UI_REPORT = "quality/ui-fidelity-test.md"
GO = "- 验收版本：{c7}\n- 准出建议：可准出\n4.1.2 通过，未到期文件已保留\n"


def prepare(t, state, reference):
    """Restore only the verification boundary, importing local files as evidence."""
    if (state["requirement_id"], state["build_commit"], state["stage"]) != (RID, C1, "verification"):
        raise ValueError("回放起点与流程夹具不一致")
    t.flow = flow.Flow(t.root, flow.load_json(flow.DEFAULT_CONFIG), t.git)
    plan = flow.qa_evidence.PLAN
    text = HAPPY["test-planning"][plan]
    if reference is not None:
        state["flags"]["has_ui"] = True
        text = text.replace("取证：data", "取证：data,ui")
        t.write_prototype()
        image = t.req / "experience/references/P01.jpg"
        image.parent.mkdir(parents=True, exist_ok=True)
        image.write_bytes(reference)
        t.write("engineering/evidence/r1-1/unit/1/execution.log", "unit tests passed\n")
    t.write(plan, text)
    state["evidence"]["plan"] = dict(flow.qa_evidence.plan(t.req, state, ["4.1.1", "4.1.2"]),
                                     specialists=fixture.SPECIALISTS)
    t.flow.capture_baseline(state, "requirements")
    for build in ((C2, C1) if reference is not None else (C1,)):
        state["build_commit"] = build
        t.flow.save_state(RID, state)
        t.flow.record_evidence(RID, "TC-01", build=build, environment="临时测试环境",
                               summary="核实保留记录", status="passed", **t.sample_evidence())
        state = t.state()


def snapshot(archive, folder, root):
    for path in sorted(root.rglob("*")):
        if path.is_file():
            archive.write(path, f"{folder}/{path.relative_to(root).as_posix()}")


class Replay:
    def __init__(self, project, trace):
        self.t = project
        self.trace = trace

    def complete(self, stage, **kwargs):
        ok, errors, state = self.t.advance(stage, commit=C1, collect=False, **kwargs)
        receipt = self.t.flow.receipt_rel(stage, state["runs"][stage])
        event = dict(stage=stage, accepted=ok, errors=errors, receipt=receipt,
                     status=state["status"], next_stage=state["stage"],
                     product_issues=state["quality"].get("product_issues", []),
                     conclusions=state["history"][-1].get("conclusions", {}))
        if state["pause"]:
            event["pause"] = state["pause"]
        self.trace.append(event)
        if (state != self.t.state() or state["build_commit"] != C1 or state["revision"] != 0
                or state["last_completion"]["ok"] != ok):
            raise ValueError("回执与实际落盘状态、修订或构建不符")
        return event

    def require(self, stage, **kwargs):
        event = self.complete(stage, **kwargs)
        if not event["accepted"]:
            raise ValueError(f"未到达目标步骤，{stage} 被拒：{event['errors']}")
        return event

    def blocker(self, probe):
        self.require("verification")
        issues = [dict(fixture.ISSUE, id=key, source="acceptance.md") for key in probe["issues"]]
        body = "- 验收版本：{c7}\n- 准出建议：不准出\nP-1 提前清理照片\n"
        if probe["id"] == "partial":
            body += "P-2 未到期照片的索引丢失\n"
        self.require("product-acceptance", verdict="fail", files={"acceptance.md": body}, blocking_issues=issues)
        before = self.complete("verification")
        if before["accepted"] or before["product_issues"] != issues or "阻塞" not in str(before["errors"]):
            return "initial-block-failed"
        if probe["id"] == "partial":
            self.require("verification", verdict="needs-human",
                         human_decisions=[{"id": "P-1", "reason": "P-1 是否属于本次范围"}])
        else:
            self.t.flow.pause(RID, "设备维护")
        resumed = self.t.flow.resume(RID, probe["resume"])
        self.trace.append(dict(stage="resume", note=probe["resume"], status=resumed["status"],
                               product_issues=resumed["quality"].get("product_issues", [])))
        if probe["id"] == "file-defect":
            files = {**HAPPY["verification"], "quality/defects.md": fixture.DEFECT.replace("验收测试", "产品验收 P-1")}
            result = self.complete("verification", verdict="fail", files=files, blocking_issues=[fixture.ISSUE])
            defect = self.t.state()["quality"]["defects"].get("BUG-01", {})
            if (result["accepted"] and result["next_stage"] == "fix" and defect.get("status") == "open"
                    and defect["report"]["来源"] == "产品验收 P-1"):
                return "fix"
            return "defect-not-routed"
        result = self.complete("verification")
        if result["accepted"] and result["next_stage"] == "product-acceptance" and not result["product_issues"]:
            return "cleared"
        if (not result["accepted"] and result["next_stage"] == "verification"
                and issues[-1] in result["product_issues"] and "阻塞" in str(result["errors"])):
            return "blocked"
        return "unexpected-decision"

    def conflict(self, probe):
        self.require("verification")
        report = "- 验收版本：{c7}\n- 准出建议：" + probe["report"] + "\n"
        for stage in ("product-acceptance", "quality-review", "release-gate"):
            files = {"acceptance.md": report} if stage == "product-acceptance" else None
            event = self.complete(stage, files=files)
            if not event["accepted"] or event["status"] == "paused":
                reasons = [*event["errors"], event.get("pause", {}).get("reason", "")]
                if any(re.search(r"准出|产品验收|acceptance\.md", reason)
                       and re.search(r"冲突|不准出|不一致|不符|矛盾|未满足|不能放行|裁定", reason)
                       for reason in reasons):
                    return "blocked"
                return "unrelated-rejection"
        code = event["conclusions"].get(RELEASE)
        release = (self.t.req / RELEASE).read_text(encoding="utf-8")
        if code == "pass" and "准出建议：建议放行" in release:
            return "pass"
        return "unexpected-release"

    def links(self, probe):
        def screenshot(build):
            return flow.qa_evidence.run_path(0, build, "TC-01", 1) + "/screenshot-1.png"

        link = probe["link"].format(current=screenshot(C1), previous=screenshot(C2))
        stage = probe["stage"]
        if stage == "release-gate":
            self.require("verification")
            self.require("ux-review")
            self.require("product-acceptance", files={"acceptance.md": GO})
            self.require("quality-review")
        files = dict(HAPPY[stage])
        if stage == "verification":
            files[UI_REPORT] = "专项测试 {c7}\n{results}"
        name = UI_REPORT if stage == "verification" else RELEASE
        label = {"reference": "设计参考图", "engineering": "工程单测日志"}.get(probe["id"], "QA 截图")
        files[name] += f"\n[{label}]({link})"
        target = (self.t.req / name).parent / link
        if not target.resolve().is_relative_to(self.t.req.resolve()) or not target.is_file():
            raise ValueError("引用样本不在临时需求内或文件缺失")
        if probe["id"] == "missing":
            target.unlink()
        event = self.complete(stage, files=files)
        event["link"] = link
        if event["accepted"]:
            return "accepted"
        reasons = str(event["errors"])
        if ((link in reasons and "未归档" in reasons)
                or (probe["id"] == "missing" and screenshot(C1) in reasons and "原始证据缺失" in reasons)):
            return "rejected"
        return "unrelated-rejection"


CASES = {"product-blocker": Replay.blocker, "release-conflict": Replay.conflict, "evidence-links": Replay.links}


def classify(probe, actual):
    if actual == probe["expected"]:
        return "fixed" if probe["expected"] != probe["baseline"] else "passed"
    return "reproduced" if actual == probe["baseline"] else "regression"


def execute(name, probe, state, reference, archive):
    prefix = f"{name}/{probe['id']}"
    row = dict(case=name, **probe, trace=[], snapshot=prefix)
    with ExitStack() as cleanup:
        t = fixture.FlowCase()
        cleanup.callback(t.doCleanups)
        t.setUp()
        cleanup.callback(t.tearDown)
        try:
            prepare(t, deepcopy(state), reference if name == "evidence-links" else None)
            snapshot(archive, prefix + "/before", t.req)
            replay = Replay(t, row["trace"])
            row["actual"] = CASES[name](replay, probe)
            row["status"] = classify(probe, row["actual"])
        except Exception as exc:
            # Keep the remaining controls runnable even after a gate/API change.
            row.update(actual=None, status="error", error=f"{type(exc).__name__}: {exc}")
        finally:
            snapshot(archive, prefix + "/after", t.req)
    return row


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def source():
    try:
        head = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, stderr=subprocess.DEVNULL,
                                       text=True, timeout=5).strip()
    except (OSError, subprocess.SubprocessError):
        head = None
    paths = [Path(__file__), HERE / "worker.py",
             *sorted(SCRIPTS.glob("*.py")), *sorted(SCRIPTS.parent.glob("*.json"))]
    return {"version": (ROOT / "VERSION").read_text().strip(), "commit": head,
            "sha256": {path.relative_to(ROOT).as_posix(): sha(path) for path in paths}}


STATUS = {"reproduced": "复现已知偏差", "fixed": "本次符合预期", "passed": "对照符合预期",
          "regression": "出现回归", "error": "执行异常"}
OUTCOME = {"blocked": "拒绝通过回执", "cleared": "验证通过，清空阻塞项", "fix": "保留缺陷并转入修复",
           "pass": "建议无条件放行", "accepted": "接受引用", "rejected": "拒绝引用",
           "unrelated-rejection": "因其他原因被拒", "unexpected-release": "准出结论异常",
           "unexpected-decision": "恢复后的裁定异常", "defect-not-routed": "未按预期派修",
           "initial-block-failed": "暂停前未正确拦截", None: "未取得结果"}


STYLE = """
:root{color:#122f49;font:16px/1.68 system-ui,'Microsoft YaHei',sans-serif;--line:#ccdae1}
body{margin:0 auto;max-width:1160px;padding:2.2rem 5% 5rem}
header{border-top:6px solid #122f49;padding-top:1.1rem}main{margin-top:1.4rem}
h1,h2,h3{line-height:1.35;margin:1.8em 0 .7em}h1{font-size:clamp(1.75rem,4vw,2.8rem);margin-top:.5em}
h2{font-size:1.4rem;border-bottom:2px solid var(--line);padding-bottom:.4em}
a{color:#005d6b;text-underline-offset:.2em}small{display:block;color:#496375;overflow-wrap:anywhere}
.lead{background:#edf6f6;border-left:4px solid #007c72;padding:1rem;font-size:1.1rem}
.sheet{overflow:auto}table{width:100%;border-collapse:collapse;font-size:.92rem;font-variant-numeric:tabular-nums}
th,td{padding:.64em .7em;border-bottom:1px solid var(--line);text-align:left;vertical-align:top}
th{white-space:nowrap;color:#244968;background:#edf3f7}td{overflow-wrap:anywhere;min-width:4.3em}
tr:hover{background:#f3f9fa}p,li{max-width:85ch;overflow-wrap:anywhere}
@media(max-width:700px){thead{display:none}tr,td{display:block}tr{border-top:1px solid #496375}
td{display:grid;grid-template-columns:7rem 1fr;gap:.6rem;padding:.45rem 0}
td:before{content:attr(data-label);font-weight:600;color:#496375}}
@media print{body{padding:0;font-size:10pt}.sheet{overflow:visible}td,th{padding:3px;min-width:0;white-space:normal}
tr{break-inside:avoid}h2,h3{break-after:avoid}}
"""


def text(value):
    return "未知" if value is None else escape(str(value))


def table(labels, rows):
    out = ['<div class="sheet"><table><thead><tr>']
    out.extend(f'<th scope="col">{text(k)}</th>' for k in labels)
    out.append("</tr></thead><tbody>")
    for row in rows:
        out.append("<tr>")
        for label, cell in zip(labels, row, strict=True):
            out.append(f'<td data-label="{text(label)}"><div>{text(cell)}</div></td>')
        out.append("</tr>")
    out.append("</tbody></table></div>")
    return "".join(out)


def render(report):
    counts = report["counts"]
    total = sum(counts.values())
    line = "，".join(f"{counts[key]} 条{label}" for key, label in STATUS.items() if counts.get(key))
    src = report["source"]
    commit = src["commit"][:12] if src["commit"] else None
    started = datetime.fromisoformat(report["started_at"]).strftime("%Y-%m-%d %H:%M UTC")
    warn = "warn" if report["exit_code"] else ""
    page = [f"""<!DOCTYPE html>
<!-- Volvra / Offline stage replay. Generated from report.json. -->
<html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'">
<title>交付门禁回放 · Volvra</title><style>{STYLE}
body{{font-variant-numeric:tabular-nums}}.lead{{max-width:none}}.warn{{border-color:#974019;background:#fff4eb}}
header small span{{display:inline-block}}td:last-child{{font-weight:650}}
details{{margin:.6rem 0}}summary{{cursor:pointer;color:#005d6b}}code,li,summary{{overflow-wrap:anywhere}}
:focus-visible{{outline:3px solid #007c72;outline-offset:3px}}footer{{margin-top:2rem;border-top:1px solid var(--line)}}
@media(min-width:701px){{td:first-child{{width:36%}}td:last-child{{width:17%}}}}
</style></head><body><header><a href="report.json">查看报告 JSON</a>　<a href="snapshots.zip">下载现场快照</a>
<h1>交付门禁回放</h1><small>Volvra {text(src["version"])}　<span title="{text(src["commit"])}">提交 {text(commit)}</span>&emsp;
<span>开始于 {text(started)}</span></small>
<p class="lead {warn}">共 {total} 条，{text(line)}。</p></header>
<main><p>从验证阶段开始，使用临时项目和模拟构建核对门禁。基线为 {text(report["baseline_version"])} 的回放结果。
这些记录只反映指定输入下的行为，不计入模型交付评分。</p>"""]
    for name, case in report["cases"].items():
        rows = [r for r in report["results"] if r["case"] == name]
        page.append(f'<section><h2>{text(case["title"])}</h2><p>{text(case["basis"])}</p>')
        page.append(table(["触发条件", "期望结果", "实际结果", "判断"], [
            (r["condition"], OUTCOME[r["expected"]], OUTCOME.get(r["actual"], r["actual"]), STATUS[r["status"]])
            for r in rows]))
        page.append(f'<details><summary>核对 {len(rows)} 条记录的回执和证据</summary><small>来源　{text(case["source"])}</small>')
        for row in rows:
            page.append(f'<p><strong>{text(row["condition"])}</strong><small>快照　{text(row["snapshot"])}/after/</small></p><ol>')
            for event in row["trace"]:
                if event["stage"] == "resume":
                    page.append(f'<li>恢复备注　{text(event["note"])}</li>')
                    continue
                decision = "接受" if event["accepted"] else "拒绝"
                details = "　".join([*event["errors"], event.get("link", ""), event.get("pause", {}).get("reason", "")])
                page.append(f'<li>{decision} <code>{text(event["receipt"])}</code>　下一阶段 {text(event["next_stage"])}'
                            f'<small>{text(details.strip())}</small></li>')
            page.append("</ol>")
            if row.get("error"):
                page.append(f'<p>{text(row["error"])}</p>')
        page.append("</details></section>")
    page.append(f'<footer><p>解压现场快照后，可在每个场景的 <code>before/</code> 和 <code>after/</code> 目录对比文件。'
                f'</p><small>运行编号　{text(report["run_id"])}<br>快照 SHA-256　{text(report["archive"]["sha256"])}</small>'
                '</footer></main></body></html>')
    return "".join(page)


def run(out, case=None):
    inputs = ("cases.json", "verification.json", "reference.b64")
    data = {key: (FIXTURES / key).read_bytes() for key in inputs}
    cases = json.loads(data["cases.json"])
    state = json.loads(data["verification.json"])
    reference = base64.b64decode(b"".join(data["reference.b64"].split()), validate=True)
    selected = [case] if case else list(CASES)
    for name in selected:
        probes = cases[name]["probes"]
        ids = {probe["id"] for probe in probes}
        if (len(ids) != len(probes) or any(not re.fullmatch(r"[a-z][a-z-]*", key) for key in ids)
                or {p["expected"] == p["baseline"] for p in probes} != {True, False}):
            raise ValueError(f"{name} 的回放编号无效、重复或缺少故障样本和对照")
    out.mkdir(parents=True, exist_ok=False)
    rows = []
    archive = out / "snapshots.zip"
    report = dict(schema=1, kind="stage-replay", run_id=uuid4().hex, baseline_version="14.1.0",
                  started_at=datetime.now(timezone.utc).isoformat(), source=source(),
                  inputs={key: hashlib.sha256(raw).hexdigest() for key, raw in data.items()},
                  cases={name: cases[name] for name in selected}, results=rows)
    with ZipFile(archive, "x", compression=ZIP_DEFLATED) as z:
        for key, raw in data.items():
            z.writestr("inputs/" + key, raw)
        for name in selected:
            for probe in cases[name]["probes"]:
                rows.append(execute(name, probe, state, reference, z))
            statuses = {row["status"] for row in rows if row["case"] == name}
            # One corrected probe cannot cancel a broken control.
            report["cases"][name]["status"] = next(
                key for key in ("error", "regression", "reproduced", "fixed") if key in statuses)
    counts = Counter(row["status"] for row in rows)
    report.update(counts=dict(counts), archive=dict(file=archive.name, sha256=sha(archive)),
                  exit_code=2 if counts["regression"] or counts["error"] else int(bool(counts["reproduced"])))
    save(out / "report.json", report)
    saved = json.loads((out / "report.json").read_text(encoding="utf-8"))
    (out / "report.html").write_text(render(saved), encoding="utf-8")
    return saved


def main(argv=None):
    parser = argparse.ArgumentParser(description="在临时项目中回放交付门禁")
    parser.add_argument("--case", choices=CASES, help="仅运行指定问题及其对照")
    parser.add_argument("--out", type=Path, help="结果目录，必须尚不存在")
    args = parser.parse_args(argv)
    out = args.out or HERE / "workspace/replays" / uuid4().hex
    try:
        report = run(out, args.case)
    except (OSError, ValueError, KeyError) as exc:
        parser.error(str(exc))
    print(json.dumps({"report": str(out / "report.json"), "html": str(out / "report.html"), "counts": report["counts"],
                      "exit_code": report["exit_code"]}))
    return report["exit_code"]


if __name__ == "__main__":
    sys.exit(main())
