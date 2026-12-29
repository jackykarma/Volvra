"""在临时副本中翻转指定 Python 比较运算符，用同一组 unittest 校验关键断言。"""
import argparse
import io
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import tokenize
import traceback
import unittest
from pathlib import Path


OPERATORS = {
    "boundary": {"<": "<=", "<=": "<", ">": ">=", ">=": ">"},
    "equality": {"==": "!=", "!=": "=="},
}


def select(source, args):
    replacements = {op: new for group in args.operator or OPERATORS for op, new in OPERATORS[group].items()}
    sites = []
    for token in tokenize.generate_tokens(io.StringIO(source).readline):
        row, col = token.start
        if token.type == tokenize.OP and token.string in replacements and (not args.line or row in args.line):
            sites.append((row, col, token.string, replacements[token.string]))
    missing = set(args.line or []) - {site[0] for site in sites}
    if missing or not sites:
        raise ValueError(f"no matching operators at {sorted(missing) or args.target}")
    if len(sites) > args.limit:
        raise ValueError(f"{len(sites)} mutations exceed limit {args.limit}, narrow --line or --operator")
    return sites


class Result(unittest.TestResult):
    def __init__(self):
        super().__init__()
        self.cases = []

    def startTest(self, test):
        super().startTest(test)
        self.cases.append(test.id())

    @staticmethod
    def _in_test_body(test, err):
        # unittest 将 setUp、tearDown 中的断言也列为 failure，不能拿它们证明业务断言有效。
        code = getattr(getattr(test, test._testMethodName), "__code__", None)
        return any(frame.f_code is code for frame, _ in traceback.walk_tb(err[2]))

    def addFailure(self, test, err):
        if self._in_test_body(test, err):
            super().addFailure(test, err)
        else:
            super().addError(test, err)

    def addSubTest(self, test, subtest, err):
        # 子测试失败不会触发 addFailure，按所属测试方法核对异常来源。
        if err is not None and not self._in_test_body(test, err):
            super().addError(subtest, err)
        else:
            super().addSubTest(test, subtest, err)


def worker(output, *names):
    # -I 隔离外部 PYTHONPATH，优先导入本轮副本。用结构化结果区分断言失败和环境错误。
    sys.path.insert(0, str(Path.cwd()))
    result = Result()
    unittest.defaultTestLoader.loadTestsFromNames(names).run(result)
    if result.errors or result.skipped or result.expectedFailures or result.unexpectedSuccesses or not result.cases:
        for case, details in result.errors:
            print(case.id(), details, file=sys.stderr)
        raise ValueError("invalid unittest run: error, skip, expected failure, unexpected success or empty suite")
    data = {"cases": result.cases,
            "failures": [(test.id(), msg.strip().splitlines()[-1]) for test, msg in result.failures]}
    with Path(output).open("x", encoding="utf-8") as report:
        json.dump(data, report)


def ignore(folder, names):
    skip = shutil.ignore_patterns(".git", ".venv", "__pycache__", "*.pyc")(folder, names)
    for name in set(names) - skip:
        info = (Path(folder) / name).lstat()
        if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
            skip.add(name)
    return skip


def probe(args, original, variant):
    with tempfile.TemporaryDirectory(prefix="volvra-mutation-") as tmp:
        if Path(tmp).resolve().is_relative_to(Path.cwd()):
            raise ValueError("temporary directory must be outside the project")
        project = shutil.copytree(Path.cwd(), Path(tmp) / "project", ignore=ignore)
        path = project / args.target
        if path.read_bytes() != original:
            raise ValueError("target changed during mutation check")
        if variant is not None:
            path.write_bytes(variant)
        output = Path(tmp) / "result.json"
        command = [sys.executable, "-I", "-B", str(Path(__file__).resolve()), "_worker", str(output), *args.test]
        env = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}
        result = subprocess.run(command, cwd=project, env=dict(env, PWD=str(project)),
                                stdin=subprocess.DEVNULL, timeout=args.timeout)
        if result.returncode or not output.is_file():
            raise ValueError("unittest worker failed or returned no result")
        return json.loads(output.read_text(encoding="utf-8"))


def check(args):
    path = args.target
    if (path.anchor or ".." in path.parts or path.suffix != ".py" or not path.is_file()
            or not path.resolve().is_relative_to(Path.cwd())):
        raise ValueError("target must be a relative .py path inside the project")
    if not (1 <= args.limit <= 32 and 1 <= args.timeout <= 300):
        raise ValueError("use --limit 1..32 and --timeout 1..300 seconds")
    original = path.read_bytes()
    encoding, _ = tokenize.detect_encoding(io.BytesIO(original).readline)
    source = original.decode(encoding)
    sites = select(source, args)
    baseline = probe(args, original, None)
    print("baseline", baseline, flush=True)
    if baseline["failures"]:
        raise ValueError("fix the failing baseline first")
    lines = io.StringIO(source).readlines()
    killed = 0
    for row, col, old, new in sites:
        print(f"{path}:{row}:{col + 1} {old} -> {new}", flush=True)
        line = lines[row - 1]
        variant = lines.copy()
        variant[row - 1] = line[:col] + new + line[col + len(old):]
        result = probe(args, original, "".join(variant).encode(encoding))
        if result["cases"] != baseline["cases"]:
            raise ValueError("test selection changed after mutation")
        if result["failures"]:
            killed += 1
            print("killed", result["failures"])
        else:
            print("survived")
    if probe(args, original, None) != baseline:
        raise ValueError("baseline changed on final replay")
    print("VOLVRA_MUTATION", json.dumps({"total": len(sites), "killed": killed}))
    return int(killed != len(sites))


def main():
    try:
        if sys.argv[1:2] == ["_worker"]:
            worker(*sys.argv[2:])
            return 0
        parser = argparse.ArgumentParser(description=__doc__)
        parser.add_argument("target", type=Path)
        parser.add_argument("--test", action="append", required=True, help="unittest dotted name")
        parser.add_argument("--line", action="append", type=int)
        parser.add_argument("--operator", action="append", choices=OPERATORS)
        parser.add_argument("--limit", type=int, default=8)
        parser.add_argument("--timeout", type=int, default=30)
        return check(parser.parse_args())
    except subprocess.TimeoutExpired:
        print("timeout running unittest", file=sys.stderr)
    except (OSError, ValueError, SyntaxError, tokenize.TokenError) as exc:
        print(exc, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
