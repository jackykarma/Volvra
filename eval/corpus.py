"""Validate the built-in corpus. Only trusted source fixtures may be executed here."""
import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from html import escape
import json
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
import tempfile

from assessment import canonical, validate_vectors
import bench
from worker import digest, save


ROOT = Path(__file__).resolve().parent / "cases"
SOURCES = {"open-source": 7, "history": 6, "current": 5, "derived": 2}
KINDS = {"small": 3, "local": 3, "cross-module": 3, "bug": 4, "ui": 2,
         "performance": 1, "risk": 2, "recovery": 2}
FIRST = tuple(f"{prefix}{i:02d}" for prefix, count in zip("OHVD", SOURCES.values())
              for i in range(1, count + 1))
ENTRY = {"python": "main.py", "node": "main.js", "sqlite": "query.sql"}


def suite(name):
    identifiers = {"pilot": ("P02", "P06"), "first": FIRST}[name]
    paths = [ROOT / code for code in identifiers]
    if name == "first":
        catalog(paths)
    return paths


def catalog(paths):
    items = []
    for path in paths:
        digest(path)
        case = bench.load(path / "case.json")
        for key in ("title", "project", "source", "origin", "stack", "kind", "level", "basis"):
            if not isinstance(case.get(key), str) or not case[key].strip():
                raise ValueError(f"{path.name} 缺少 {key}")
        if case["stack"] not in ENTRY or path.is_symlink():
            raise ValueError(f"{path.name} 技术栈或目录无效")
        spec = bench.load(path / "checks.json")
        bench.check_rules(path.name, spec)
        validate_vectors(bench.load(path / "calibration.json"), spec)
        ext = Path(ENTRY[case["stack"]]).suffix
        for file in ("task.md", "project/PROJECT.md", "project/" + ENTRY[case["stack"]],
                     "reference" + ext, "alternate" + ext):
            if not (path / file).read_text(encoding="utf-8").strip():
                raise ValueError(f"{path.name} 缺少 {file}")
        items.append(case)
    if (Counter(i["origin"] for i in items) != SOURCES or Counter(i["kind"] for i in items) != KINDS
            or len({i["project"] for i in items}) < 5 or len({i["stack"] for i in items}) < 3):
        raise ValueError("首批题目的来源、类型、项目或技术栈覆盖不符合计划")
    return items


def probe(project, stack, vectors):
    """The process gets one input at a time, no expected results or other source trees."""
    command = ["node", "main.js"] if stack == "node" else [sys.executable, "-B", "-X", "utf8", "main.py"]
    failures = []
    for index, vector in enumerate(vectors):
        run = subprocess.run(command, cwd=project, input=json.dumps(vector["input"], ensure_ascii=False),
                             text=True, encoding="utf-8", capture_output=True, timeout=10, check=True)
        if canonical(json.loads(run.stdout)) != canonical(vector["expected"]):
            failures.append(index)
    return failures


def calibrate(path):
    if path.parent != ROOT or path.name not in FIRST or path.is_symlink():
        raise ValueError("只允许校准仓库内置题目，禁止执行交卷")
    before = digest(path)
    case = bench.load(path / "case.json")
    data = bench.load(path / "calibration.json")
    spec = bench.load(path / "checks.json")
    vectors = validate_vectors(data, spec)
    entry = ENTRY[case["stack"]]
    ext = Path(entry).suffix
    ref = (path / ("reference" + ext)).read_text(encoding="utf-8")
    alternate = (path / ("alternate" + ext)).read_text(encoding="utf-8")
    mutation = data["mutant"]
    old, new = mutation["before"], mutation["after"]
    if not old or ref.count(old) != 1 or old == new or alternate.strip() == ref.strip():
        raise ValueError(f"{path.name} 变异位置不唯一或两个正确实现相同")
    failures = {}
    with tempfile.TemporaryDirectory() as temp:
        for variant, body in [("baseline", None), ("reference", ref), ("alternate", alternate),
                              ("mutant", ref.replace(old, new))]:
            folder = Path(temp) / variant
            shutil.copytree(path / "project", folder)
            if body is not None:
                (folder / entry).write_text(body, encoding="utf-8")
            try:
                failures[variant] = probe(folder, case["stack"], vectors)
            except (OSError, ValueError, subprocess.SubprocessError) as exc:
                raise ValueError(f"{path.name} / {variant} 未正常输出 JSON，不能视为检出缺陷。{exc}") from exc
    if before != digest(path):
        raise ValueError(f"{path.name} 校准过程中源文件发生变化")
    accepted = (0 < len(failures["baseline"]) < len(vectors)
                and not failures["reference"] and not failures["alternate"] and bool(failures["mutant"]))
    return dict(id=path.name, **case, digest=before, accepted=accepted, vectors=len(vectors),
                criteria=len(spec["criteria"]), failed_indices=failures)


def render(report):
    rows = []
    for case in report["cases"]:
        failed = case["failed_indices"]
        n = case["vectors"]
        fields = (case["id"], case["title"], case["stack"], case["criteria"],
                  f'{len(failed["baseline"])}/{n}', f'{n-len(failed["reference"])}/{n}',
                  f'{n-len(failed["alternate"])}/{n}', f'{len(failed["mutant"])}/{n}',
                  "通过" if case["accepted"] else "待复核")
        rows.append("<tr>" + "".join(f"<td>{escape(str(v))}</td>" for v in fields) + "</tr>")
    return f"""<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>Volvra · 题库校准</title>
<style>body{{max-width:1120px;margin:4vw auto;padding:0 20px;color:#122f49;font:16px/1.6 system-ui}}
h1{{border-top:5px solid #008472;padding-top:20px}}a{{color:#194f9d}}section{{overflow:auto}}
table{{border-collapse:collapse;width:100%;white-space:nowrap;font-variant-numeric:tabular-nums}}
th,td{{padding:9px;text-align:left;border-bottom:1px solid #cedae5}}th{{background:#e4f4f2}}
tr:nth-child(even){{background:#f6f9fc}}@media print{{body{{font-size:9pt}}td,th{{padding:3px}}}}</style>
<main><h1>题库校准 · {report["accepted"]}/{len(report["cases"])} 题通过</h1>
<p>{report["criteria"]} 条判据，{report["vectors"]} 组输入，每组检查四种实现。
本页只验证判据。未调用 Agent，不能推断 Volvra 的交付效果。</p>
<p>每题须同时满足四个条件。原始代码至少通过一组并暴露一处缺陷，两种正确实现全部通过，错误实现正常运行且至少一次被判错。
<a href="calibration.json">核对题源、摘要与失败输入序号</a></p>
<section><table><thead><tr><th>题号</th><th>需求</th><th>技术栈</th><th>判据</th>
<th>原始失败</th><th>参考通过</th><th>替代通过</th><th>错误检出</th><th>准入</th></tr></thead>
<tbody>{''.join(rows)}</tbody></table></section></main></html>"""


def check(target):
    if target.exists():
        raise FileExistsError("请使用新的校准输出目录")
    paths = suite("first")
    with ThreadPoolExecutor(max_workers=4) as pool:
        rows = list(pool.map(calibrate, paths))
    result = dict(version=2, purpose="fixture-calibration", cases=rows,
                  python=sys.version.split()[0], sqlite=sqlite3.sqlite_version,
                  node=subprocess.check_output(["node", "--version"], text=True, timeout=10).strip(),
                  accepted=sum(r["accepted"] for r in rows), vectors=sum(r["vectors"] for r in rows),
                  criteria=sum(r["criteria"] for r in rows))
    target.mkdir(parents=True, exist_ok=False)
    save(target / "calibration.json", result)
    (target / "calibration.html").write_text(render(result), encoding="utf-8")
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True, help="输出到新目录")
    try:
        report = check(parser.parse_args().out)
        print(f'{report["accepted"]}/{len(FIRST)} 题通过，{report["vectors"]} 组输入，未调用模型。')
        if report["accepted"] != len(FIRST):
            sys.exit("校准未通过，请查看 calibration.json")
    except (KeyError, OSError, ValueError, subprocess.SubprocessError) as exc:
        sys.exit(str(exc))
