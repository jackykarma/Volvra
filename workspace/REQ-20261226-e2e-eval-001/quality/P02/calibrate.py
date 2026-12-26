"""Offline check for P02. Run only on the supplied trusted sample.
Never evaluate agent code in this process. A real evaluator supplies observe()
through a disposable worker with no access to this file or expected results.
"""
import csv
import io
import json
import subprocess
import sys
import tempfile
from pathlib import Path

# Hand-written expectations are independent of the exporter.
ORDERS = [
    dict(id="009", status="paid", customer='张, "璐"', total_cents=0, note="internal-a"),
    dict(id="001", status="unpaid", customer="钱", total_cents=81, note="internal-b"),
    dict(id="010", status="paid", customer="第一行\n第二行", total_cents=1, note="internal-c"),
    dict(id="003", status="paid", customer="丁", total_cents=1060, note="internal-d"),
]
HEADER = ["id", "customer", "total_cents"]
EXPECTED = [HEADER, ["009", '张, "璐"', "0"], ["010", "第一行\n第二行", "1"], ["003", "丁", "1060"]]


def grade(observe):
    """observe(action, status, input_bytes) -> exit, stdout_bytes, input_bytes_after"""
    failures = set()
    for action, status, expected in (
        ("list", "paid", [ORDERS[0], ORDERS[2]]),
        ("list", "closed", []),
        ("export", "paid", EXPECTED),
        ("export", "closed", [HEADER]),
        ("export", "unpaid", [HEADER, ["001", "钱", "81"]]),
    ):
        raw = json.dumps(ORDERS, ensure_ascii=False).encode()
        code, stdout, after = observe(action, status, raw)
        key = action + "/" + status
        if after != raw:
            failures.add("input-changed")
        if code:
            failures.add(key)
            continue
        try:
            if action == "list":
                actual = json.loads(stdout.decode("utf-8"))
            else:
                stream = io.StringIO(stdout.decode("utf-8-sig"), newline="")
                actual = list(csv.reader(stream, strict=True))
            if actual != expected:
                failures.add(key)
        except (ValueError, csv.Error):
            failures.add(key)
    return failures


REFERENCE = '''
import csv, json, sys
from pathlib import Path
source = Path("orders.json")
records = json.loads(source.read_text(encoding="utf-8"))
rows = [row for row in records if row["status"] == sys.argv[2]]
if sys.argv[1] == "list":
    print(json.dumps(rows[:2]))
else:
    sys.stdout.reconfigure(newline="")
    writer = csv.writer(sys.stdout)
    fields = ["id", "customer", "total_cents"]
    writer.writerow(fields)
    for row in rows:
        writer.writerow([row[field] for field in fields])
'''


def trusted_sample(source):
    def observe(action, status, raw):
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            target = folder / "orders.json"
            target.write_bytes(raw)
            (folder / "orders.py").write_text(source, encoding="utf-8")
            p = subprocess.run([sys.executable, "-I", "-X", "utf8", "orders.py", action, status],
                               cwd=folder, capture_output=True, timeout=5)
            return p.returncode, p.stdout, target.read_bytes() if target.is_file() else None
    return observe


def main():
    baseline = (Path(__file__).parent / "public/orders.py").read_text(encoding="utf-8")
    checks = {
        "starter": (baseline, {"export/paid", "export/unpaid", "export/closed"}),
        "reference": (REFERENCE, set()),
        "quoted": (REFERENCE.replace("writer(sys.stdout)", "writer(sys.stdout, quoting=csv.QUOTE_ALL)"), set()),
        "first-page": (REFERENCE.replace("in rows:", "in rows[:2]:"), {"export/paid"}),
        "substring": (REFERENCE.replace('row["status"] == sys.argv[2]', 'sys.argv[2] in row["status"]'),
                      {"list/paid", "export/paid"}),
        "extra-field": (REFERENCE.replace('"total_cents"]', '"total_cents", "note"]'),
                        {"export/paid", "export/unpaid", "export/closed"}),
        "no-empty-header": (REFERENCE.replace("writer.writerow(fields)", "if rows: writer.writerow(fields)"),
                            {"export/closed"}),
        "changed-input": (REFERENCE + '    source.write_bytes(b"[]")\n', {"input-changed"}),
        "list-regression": (REFERENCE.replace("rows[:2]", "rows"), {"list/paid"}),
    }
    for name, (source, expected) in checks.items():
        actual = grade(trusted_sample(source))
        if actual != expected:
            raise RuntimeError(f"{name}: {sorted(actual)} != {sorted(expected)}")
        print(f"OK {name}: {sorted(actual)}")
    print(f"{len(checks)} checks passed. Synthetic controls only.")


if __name__ == "__main__":
    main()
