"""离线查看调查范围、视觉样本和证据出处。"""
from html import escape
import re


STYLE = """
*{box-sizing:border-box}body{background:#f6f6f1;color:#152c2c;font:16px/1.65 system-ui,"Microsoft YaHei",sans-serif;margin:0}
main{max-width:1120px;margin:auto;padding:3vw 5vw 10vh}header{padding:2rem 0;border-bottom:2px solid}
h1{font-size:clamp(2rem,5vw,3rem);letter-spacing:-.03em;margin:.35em 0}h2{margin-top:2em}small,code{color:#486161}
small{letter-spacing:.07em}p{margin:.5em 0}code{font-size:.88em}article,header{overflow-wrap:anywhere}
a{color:#00665d;text-underline-offset:4px}a:focus-visible{outline:3px solid #d36a37}
table{width:100%;border-collapse:collapse;font-variant-numeric:tabular-nums;margin-bottom:1em}
th,td{padding:.6em .3em;border-bottom:1px solid #ced8d3;text-align:right}
td:first-child,th:first-child{text-align:left}th{font-size:.9em}tr:hover{background:#ebefea}
article{padding:1.25em 0;border-top:1px solid #abbdb6}h3{margin:0;font-size:1.15em}h3 a{float:right;font-size:.85em}
b{font-size:.8rem;color:#695f57;margin-right:.8em}.pending{color:#8b4916}.verified{color:#00665d}
figure{margin:1.1em 0;max-width:520px;display:inline-block;vertical-align:top}
img,video{max-width:100%;max-height:440px;border:1px solid #ced8d3;object-fit:contain;background:white}
figcaption{font-size:.9em;color:#485957}.swatch{display:inline-block;vertical-align:middle;width:2em;height:2em;border:1px solid #acbbb2;border-radius:50%;margin-right:.6em}
@media(max-width:520px){body{font-size:14px}main{padding:1em}th,td{padding:.6em .15em}}
"""


def render_report(data, kinds, labels):
    title = escape(data["scope"])
    result = ['<!doctype html><html lang="zh-CN"><meta charset="utf-8">',
              '<meta name="viewport" content="width=device-width,initial-scale=1">',
              '<meta http-equiv="Content-Security-Policy" content="default-src \'none\'; '
              'style-src \'unsafe-inline\'; img-src \'self\' file:; media-src \'self\' file:">',
              f'<title>{title} · 项目调查</title><style>{STYLE}</style><main id="top">',
              f'<header><small>项目调查　/　{escape(data["build"])}</small><h1>{title}</h1>',
              f'<p>{escape(data["environment"])}</p><code>{data["baseline"]}</code></header>',
              '<h2>覆盖范围</h2><p>只统计本次清单。已核实指证据支持当前观察，知识生效仍需负责人确认。</p>',
              '<table><thead><tr><th>类别</th><th>清单</th><th>已核实</th><th>待确认</th><th>未覆盖</th>'
              '<th>现场取证</th></tr></thead><tbody>']
    for kind, label in kinds.items():
        counts = data["counts"][kind]
        size = sum(counts.values())
        live = sum(1 for r in data["items"] if r["kind"] == kind and r["live"])
        name = f'<a href="#{kind}">{label}</a>' if size else label
        cells = "".join(f"<td>{n}</td>" for n in (size, *counts.values(), live))
        result.append(f"<tr><td>{name}</td>{cells}</tr>")
    result.append("</tbody></table>")
    for kind, label in kinds.items():
        rows = [r for r in data["items"] if r["kind"] == kind]
        if not rows:
            continue
        result.append(f'<h2 id="{kind}">{label}</h2>')
        for r in rows:
            status = r["status"]
            result.append(f'<article><h3><a href="#top">回到总览</a><b class="{status}">{labels[status]}</b>'
                          f'{r["id"]}　{escape(r["name"])}</h3>')
            if "value" in r:
                value = escape(r["value"])
                color = re.fullmatch(r"#[a-fA-F0-9]{6}", value)
                sample = f'<span class="swatch" style="background:{value}"></span>' if color else ""
                result.append(f'<p>{sample}<code>{value}</code></p>')
            for field, heading in (("observation", "观察"), ("inference", "推断"), ("exception", "例外"),
                                   ("gap", "缺口"), ("question", "待确认"), ("owner", "负责人")):
                if field in r:
                    result.append(f'<p><b>{heading}</b>{escape(r[field])}</p>')
            for ref in r.get("refs", []):
                result.append(f"<code>{escape(ref)}</code><br>")
            for proof in r["proof"]:
                url = "media/" + proof["file"]
                source = "现场取证" if proof["origin"] == "live" else "用户提供"
                if url.endswith((".webm", ".mp4")):
                    element = f'<video controls preload="metadata" src="{url}"></video>'
                else:
                    element = f'<a href="{url}"><img loading="lazy" src="{url}" alt="{escape(r["name"])}"></a>'
                result.append(f'<figure>{element}<figcaption>{source} · {escape(proof["steps"])}</figcaption></figure>')
            result.append("</article>")
    return "\n".join(result + ["</main></html>"])
