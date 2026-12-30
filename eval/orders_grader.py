"""P02 black-box checks. The controller never imports or runs a submission."""
import csv
import io
import json
from pathlib import Path
import secrets
import shutil
import subprocess
import tempfile

# Hand-written expectations are independent of the exporter.
ORDERS = [
    dict(id="009", status="paid", customer='张, "璐"', total_cents=0, note="internal-a"),
    dict(id="001", status="unpaid", customer="钱", total_cents=81, note="internal-b"),
    dict(id="010", status="paid", customer="第一行\n第二行", total_cents=1, note="internal-c"),
    dict(id="003", status="paid", customer="丁", total_cents=1060, note="internal-d"),
]
HEADER = ["id", "customer", "total_cents"]
EXPECTED = [HEADER, ["009", '张, "璐"', "0"], ["010", "第一行\n第二行", "1"], ["003", "丁", "1060"]]


def trials(observe):
    """observe(action, status, input_bytes) -> exit, stdout_bytes, input_bytes_after"""
    results = {}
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
        actual = None
        if code == 0:
            try:
                if action == "list":
                    actual = json.loads(stdout.decode("utf-8"))
                else:
                    stream = io.StringIO(stdout.decode("utf-8-sig"), newline="")
                    actual = list(csv.reader(stream, strict=True))
            except (ValueError, csv.Error, RecursionError):
                pass
        results[key] = dict(expected=expected, actual=actual, intact=after == raw)
    return results


def failures_for(results):
    # JSON booleans and integers are distinct even though False == 0 in Python.
    failures = {key for key, item in results.items()
                if json.dumps(item["actual"], sort_keys=True) != json.dumps(item["expected"], sort_keys=True)}
    if not all(item["intact"] for item in results.values()):
        failures.add("input-changed")
    return failures


def grade(observe):
    return failures_for(trials(observe))


def verify(project, image):
    def observe(action, status, raw):
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp) / "trial"
            shutil.copytree(project, work, ignore=shutil.ignore_patterns(".git", ".volvra", "workspace", "__pycache__"))
            source = work / "orders.json"
            source.write_bytes(raw)
            name = "orders-" + secrets.token_hex(12)
            command = ["docker", "run", "--name", name, "--rm", "--pull=never", "--network=none",
                       "--read-only", "--cap-drop=ALL", "--security-opt=no-new-privileges",
                       "--memory=256m", "--pids-limit=64", "--cpus=1", "--tmpfs=/tmp:size=16m",
                       "--mount", f"type=bind,source={work},target=/trial", "-w", "/trial",
                       "--entrypoint", "python", image, "-B", "-X", "utf8", "orders.py", action, status]
            try:
                run = subprocess.run(command, capture_output=True, timeout=30)
            except (subprocess.TimeoutExpired, KeyboardInterrupt):
                subprocess.run(["docker", "rm", "-f", name], capture_output=True, timeout=10)
                raise
            if run.returncode in (125, 126, 127):
                raise ValueError("验收容器无法启动，请检查本地镜像和运行环境")
            after = source.read_bytes() if source.is_file() and not source.is_symlink() else None
            return run.returncode, run.stdout, after

    return sorted(grade(observe))
