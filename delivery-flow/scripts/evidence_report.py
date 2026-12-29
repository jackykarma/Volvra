"""从已归档的证据清单生成离线报告，所有附件路径相对于报告目录。"""

import base64
import hashlib
import re
from collections import Counter, defaultdict
from html import escape
from urllib.parse import quote


_STATUS = {"failed": "失败", "unstable": "不稳定", "unverified": "未验证",
           "passed": "通过", "history": "仅历史"}
_KINDS = {"screenshot": "截图", "recording": "录屏", "readback": "回读",
          "log": "日志", "result": "测试结果"}
_MEDIA = {"screenshot": ("png", "jpg", "jpeg"), "recording": ("mp4", "webm")}


def _badge(status):
    return f'<strong class="{status}">{_STATUS[status]}</strong>'


def _attachment(item):
    kind, path = item["kind"], item["path"]
    # 同时限制 URL 与本地文件名，防止浏览器把文本附件当作活动内容打开。
    if (kind not in _KINDS or not isinstance(path, str)
            or any(not re.fullmatch(r"[\w.-](?:[\w. -]*[\w-])?", s)
                   or s in (".", "..") for s in path.split("/"))
            or "." not in path.split("/")[-1]
            or path.rsplit(".", 1)[-1].lower() not in _MEDIA.get(kind, ("json", "txt", "log"))):
        return '<p class="failed">附件路径或格式不安全，已禁用。</p>'
    url = quote(path)
    label = f'{_KINDS[kind]}　{escape(path.split("/")[-1])}'
    preview = ""
    if kind == "screenshot":
        preview = f'<img loading="lazy" src="{url}" alt="{label}">'
    if kind == "recording":
        preview = f'<video controls preload="none" src="{url}" aria-label="{label}"></video>'
    return (f'<div class="file">{preview}<a href="{url}" target="_blank" rel="noopener noreferrer">'
            f'{label}</a><details><summary>SHA-256</summary><code>{escape(item["sha256"])}</code>'
            '</details></div>')


def _run(run, expanded):
    files = "".join(_attachment(f) for f in run["files"]) or "<p>本次执行没有附件。</p>"
    exit_code = f'　退出码 {int(run["exit_code"])}' if run.get("exit_code") is not None else ""
    definition = run.get("definition")
    plan = ""
    if definition:
        origin = {"command": "命令执行", "interrupted": "中断恢复"}.get(run.get("source"), "导入记录")
        device = f'　{escape(run["device"])}' if run.get("device") else ""
        plan = (f'<p class="meta">{origin}{device}　{escape(definition["title"])}'
                f'　{escape("、".join(definition["clauses"]))}</p>')
    return (f'<details class="run"{" open" if expanded else ""}><summary>'
            f'{_badge(run["status"])} 第 {int(run["run"])} 次　'
            f'<time>{escape(run["time"])}</time></summary>{plan}'
            f'<p class="note">{escape(run["summary"])}</p>'
            f'<p class="meta">环境　{escape(run["environment"])}{exit_code}</p>{files}</details>')


def _column(title, groups):
    blocks = []
    for (revision, build), runs in groups:
        runs = sorted(runs, key=lambda r: r["run"], reverse=True)
        content = "".join(_run(run, i == 0 and not blocks) for i, run in enumerate(runs))
        blocks.append(f'<p class="version">需求版本 {int(revision)}　<code>{escape(build)}</code></p>{content}')
    return f'<section><h3>{title}</h3>{"".join(blocks) or "<p>当前构建暂无执行记录。</p>"}</section>'


def _case(case, builds, active, first):
    status = case["status"]
    title = escape(case["title"])
    clauses = " ".join(f'<span>{escape(c)}</span>' for c in case["clauses"])
    if case.get("page_id"):
        clauses += f' <span>{escape(case["page_id"])}</span>'
    if case.get("motion_ids"):
        clauses += " " + " ".join(f'<span>{escape(key)}</span>' for key in case["motion_ids"])
    required = "、".join(_KINDS[k] for k in case["requires"])
    fresh = [r for r in builds.get(active, []) if not r.get("superseded")]
    older = [r for r in builds.get(active, []) if r.get("superseded") and not r.get("retained")]
    retained = [r for r in builds.get(active, []) if r.get("retained")]
    current = _column("当前构建", [(active, fresh)] if fresh else [])
    history = [(key, runs) for key, runs in reversed(list(builds.items())) if key != active]
    columns = "" if status == "history" else current
    if retained:
        columns += _column("独立复核后沿用的同构建记录", [(active, retained)])
    if older:
        columns += _column("同一构建的旧计划，不计入本轮", [(active, older)])
    if history:
        columns += _column("历史构建", history)
    note = f'<p class="meta">所需证据　{required}</p>' if required else ""
    if case.get("inherited_from"):
        note += f'<p class="meta">继承 {escape(case["inherited_from"])} 的已核实记录，本构建未重跑。</p>'
    if status == "unstable":
        note += '<p class="meta unstable">同一构建曾执行失败，重试通过后仍判为未通过。</p>'
    return (f'<details class="case" data-status="{status}"{" open" if first else ""}>'
            f'<summary><code>{escape(case["id"])}</code> <b>{title}</b>'
            f'<span class="clauses">{clauses}</span>{_badge(status)}</summary>'
            f'{note}<div class="columns">{columns}</div></details>')


def _hash(source):
    return base64.b64encode(hashlib.sha256(source.encode()).digest()).decode()


def render(manifest: dict) -> str:
    """只用当前用例的判定做汇总，同一用例的历次执行按需求版本与提交归组。"""
    active = manifest["revision"], manifest["build"]
    runs = defaultdict(lambda: defaultdict(list))
    for run in manifest["runs"]:
        runs[run["case"]][run["revision"], run["build"]].append(run)
    cases = {case["id"]: case for case in manifest["cases"]}
    total = len(cases)
    counts = Counter(case["status"] for case in cases.values())
    if counts["failed"] or counts["unstable"]:
        verdict = "未通过"
    elif counts["unverified"]:
        verdict = "有用例未验证"
    else:
        verdict = "全部通过" if total else "暂无测试用例"
    for name in runs:
        if name not in cases:
            cases[name] = dict(id=name, title="历史用例", clauses=[], requires=[], status="history")
    counts["history"] = len(cases) - total
    buttons = "".join(f'<button type="button" value="{s}" aria-pressed="false">{label} {counts[s]}</button>'
                      for s, label in _STATUS.items() if s != "history" or counts[s])
    clauses = sorted({c for case in cases.values() for c in case["clauses"]})
    options = "".join(f"<option>{escape(c)}</option>" for c in clauses)
    rows = "".join(_case(case, runs[name], active, i == 0)
                   for i, (name, case) in enumerate(cases.items()))
    req = escape(manifest["requirement_id"])
    return f"""<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; base-uri 'none';
  form-action 'none'; style-src 'sha256-{_hash(_STYLE)}'; script-src 'sha256-{_hash(_SCRIPT)}';
  img-src 'self' file:; media-src 'self' file:">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{req} 测试证据</title><style>{_STYLE}</style></head>
<body><header><div class="wrap">
<h1>测试证据</h1><b>{req}</b>
<p>需求版本 {int(active[0])}　当前构建 <code>{escape(active[1])}</code></p>
<p class="verdict">{verdict}　<span>当前 {total} 个用例</span></p>
</div></header>
<main class="wrap">
<div class="toolbar">
<input id="search" type="search" placeholder="搜索用例编号、标题或条款" aria-label="搜索用例编号、标题或条款">
<select id="clause" aria-label="需求条款"><option value="">全部条款</option>{options}</select>
<button type="button" id="reset">重置</button>
</div>
<div id="filters" aria-label="筛选用例" role="group">
<button type="button" value="" aria-pressed="true">全部</button>{buttons}
</div>
<p id="count" role="status"></p>
{rows}</main><script>{_SCRIPT}</script></body></html>
""".replace("\r\n", "\n").replace("\r", "\n")


_SCRIPT = """
const search = document.querySelector('#search'), clause = document.querySelector('#clause');
const filters = document.querySelectorAll('#filters button'), rows = document.querySelectorAll('.case');
function filter(selected = document.querySelector('[aria-pressed="true"]')) {
  filters.forEach(b => b.setAttribute('aria-pressed', b === selected));
  const query = search.value.trim().toLowerCase();
  let count = 0;
  rows.forEach(row => {
    const match = (!selected.value || selected.value === row.dataset.status)
      && row.querySelector('summary').textContent.toLowerCase().includes(query)
      && (!clause.value || Array.from(row.querySelectorAll('.clauses span')).some(c => c.textContent === clause.value));
    row.hidden = !match;
    if (match) count++;
    else row.querySelectorAll('video').forEach(v => v.pause());
  });
  document.querySelector('#count').textContent = !rows.length ? '' : count
    ? '显示 ' + count + ' 个用例' : '没有匹配的用例，请调整筛选条件。';
}
filters.forEach(b => b.onclick = () => filter(b));
search.oninput = clause.onchange = () => filter();
document.querySelector('#reset').onclick = () => {
  search.value = clause.value = '';
  filter(filters[0]);
};
document.addEventListener('toggle', e => {
  if (!e.target.open) e.target.querySelectorAll('video').forEach(v => v.pause());
}, true);
filter();
"""


_STYLE = """
*{box-sizing:border-box}
body{margin:0;background:#eef3f7;color:#102e45;font:15px/1.6 "PingFang SC","Microsoft YaHei",sans-serif;
  overflow-wrap:anywhere;font-variant-numeric:tabular-nums}
.wrap{width:min(1160px,93%);margin:auto}
header{background:#102e45;color:white}
header .wrap{display:grid;grid-template-columns:auto 1fr auto;align-items:center;gap:6px 20px;padding:30px 0}
h1,h3,p{margin:0}h1{font-size:28px}
header b,header p{color:#c8dcf0}header p{grid-column:1/3}
.verdict{grid-column:3;grid-row:1/3;color:white;font-weight:bold;font-size:21px}
.verdict span{font-size:15px;font-weight:400}
code{font:14px/1.6 Consolas,monospace}
.toolbar,#filters{display:flex;gap:8px;flex-wrap:wrap}
.toolbar{margin:24px 0 12px}
button,input,select{border:1px solid #bcceda;border-radius:6px;background:white;font:inherit;color:inherit;
  padding:7px 13px;min-width:0;max-width:100%}
input{flex:1}select{flex:0 1 220px}
button,summary,select{cursor:pointer}
#filters button{border-color:transparent;background:transparent;font-weight:600}
#filters [aria-pressed=true]{background:#1454a3;color:white}
button:hover,#filters button:hover{border-color:#1454a3}
:focus-visible{outline:3px solid #146bc8;outline-offset:2px}
#count,.meta,time,.version,.file summary{color:#4a6376;font-size:14px}
#count{margin:12px 0}
main{padding-bottom:40px}
.case{background:white;border:1px solid #cfdee8;border-radius:8px;margin-bottom:12px}
.case>summary{display:grid;grid-template-columns:14px minmax(80px,auto) 1fr auto auto;align-items:center;
  padding:16px 20px;gap:14px}
.case>summary::before{content:"";width:7px;height:7px;border:solid #1454a3;border-width:0 2px 2px 0;transform:rotate(-45deg)}
.case[open]>summary::before{transform:rotate(45deg)}
summary:hover{background:#f4f8fb}
.case>summary b{font-size:17px}
.clauses{display:flex;flex-wrap:wrap;gap:8px;color:#4a6376}
.clauses span{background:#eef3f7;padding:1px 7px;border-radius:3px;font-size:14px}
strong{color:#4a6376}.passed{color:#0d765c}.failed{color:#a72b3e}.unstable{color:#985810}
.case>.meta{padding:0 20px 14px}
.columns{display:grid;grid-auto-flow:column;grid-auto-columns:1fr;border-top:1px solid #dbe5ed}
section{min-width:0;padding:16px 20px}
section+section{background:#f6f9fb;border-left:1px solid #dbe5ed}
h3{font-size:16px}h3+p{margin-top:4px}
.version{margin:8px 0}
.run{border-top:1px solid #dbe5ed}
.run>summary{padding:10px 0}
.run strong{margin-right:8px}
.note{white-space:pre-wrap;margin-bottom:6px}
.run>.meta{margin-bottom:12px}
.file{padding:9px 0;display:flex;gap:6px 15px;flex-wrap:wrap;justify-content:space-between}
a{color:#1454a3;text-underline-offset:3px}
video,img{display:block;width:100%;max-height:380px;object-fit:contain;background:#eef3f7}
@media(max-width:740px){
  header .wrap{display:flex;align-items:start;flex-direction:column;padding:18px 0}
  input{flex-basis:100%}select{flex:1}
  #filters{gap:3px}#filters button{padding:7px}
  .case>summary{grid-template-columns:14px 1fr auto;gap:6px;padding:12px}
  .case>summary b,.clauses{grid-column:2/-1}
  .case>summary strong{grid-row:1;grid-column:3}
  .columns{display:block}section{padding:12px}section+section{border:0}
}
"""
