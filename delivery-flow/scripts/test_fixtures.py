"""流程测试共用的主机隔离和 TDD 日志样例。"""
import runpy
import sys
import tempfile
from pathlib import Path
from unittest import mock

import tdd_records as records


def isolate_host(test, folder):
    """每个临时项目独占模拟资源，避免并行测试读取用户登记表或占用实际任务名额。"""
    for patcher in (mock.patch("device_leases.REGISTRY", folder / "registry.json"),
                    mock.patch("capture_pool._memory_mib", return_value=(8192, None))):
        patcher.start()
        test.addCleanup(patcher.stop)


def isolated_cli(script):
    """子进程不会继承父进程的 mock。临时样例也须使用独立的登记表和模拟主机余量。"""
    return [sys.executable, "-B", __file__, str(script)]


HEAD = "1" * 40
TEST = "test_keeping_recently_deleted"
FAILURE = "AssertionError: 29 != 30"


def seed_tdd(req, state, receipt):
    tests = {fix["regression"] for fix in receipt.get("fixes", []) if isinstance(fix, dict)
             and isinstance(fix.get("regression"), str)} or {TEST}
    slices = []
    for test in sorted(tests):
        slices.append({"behavior": "保留未到期的照片", "test": test, "failure": FAILURE})
        for phase in ("red", "green", "verify"):
            output = f"{test} ... {FAILURE if phase == 'red' else 'ok'}\n".encode()
            records.record(req, state, phase, test, ["python", "-m", "unittest", "-v", test],
                           receipt.get("commit", HEAD), output, int(phase == "red"))
    receipt.setdefault("tdd", slices)


if __name__ == "__main__":
    sys.argv.pop(0)
    with (tempfile.TemporaryDirectory() as folder,
          mock.patch("device_leases.REGISTRY", Path(folder) / "registry.json"),
          mock.patch("capture_pool._memory_mib", return_value=(8192, None))):
        runpy.run_path(sys.argv[0], run_name="__main__")
