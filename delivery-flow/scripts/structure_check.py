"""只解析目标项目的 Python 源码，为工程检查提供结构指标。"""
import argparse
import ast
import json
import os
import sys
from importlib.util import resolve_name
from pathlib import Path


def sources(root, exclude):
    def failed(error):
        raise error  # 不把目录读取失败当作没有代码

    def included(path):
        relative = path.relative_to(root)
        if any(relative.match(pattern) for pattern in exclude):
            return False
        if path.resolve(strict=True) != path:
            raise ValueError(f"请排除链接后核对实际代码位置 {relative}")
        return True

    root = root.resolve(strict=True)
    if not root.is_relative_to(Path.cwd().resolve()) or not root.is_dir():
        raise ValueError("--root 须为当前工作区内的 Python 导入根目录")
    paths = []
    for folder, dirs, files in os.walk(root, onerror=failed):
        dirs[:] = [d for d in dirs if d not in (".git", "__pycache__") and included(Path(folder, d))]
        for name in files:
            path = Path(folder, name)
            if path.suffix == ".py" and included(path):
                paths.append(path.relative_to(root))
    if not paths:
        raise ValueError("扫描范围内没有 Python 源文件")
    for path in sorted(paths):
        yield path, ast.parse((root / path).read_bytes(), filename=path.as_posix())


FUNCTIONS = (ast.FunctionDef, ast.AsyncFunctionDef)
BRANCHES = (ast.If, ast.IfExp, ast.For, ast.AsyncFor, ast.While, ast.ExceptHandler, ast.match_case)


def functions(files):
    for path, tree in files:
        for node in ast.walk(tree):
            if isinstance(node, FUNCTIONS):
                yield f"{path.as_posix()}:{node.lineno} {node.name}", node


def complexity(files):
    def count(node):
        if isinstance(node, (*FUNCTIONS, ast.ClassDef, ast.Lambda)):
            return 0
        return int(isinstance(node, BRANCHES)) + sum(count(child) for child in ast.iter_child_nodes(node))

    scores = [(sum(count(item) for item in fn.body), where) for where, fn in functions(files)]
    if not scores:
        raise ValueError("扫描范围内没有函数")
    maximum = max(score for score, _ in scores)
    for score, where in scores:
        if score == maximum and score:
            print(f"{where} branches={score}", file=sys.stderr)
    return {"max_branches": maximum}


def duplication(files, minimum):
    seen = {}
    duplicates = 0
    for where, fn in functions(files):
        body = fn.body[1:] if ast.get_docstring(fn) is not None else fn.body
        if len(body) < minimum:
            continue
        key = tuple(ast.dump(item) for item in body)
        if key in seen:
            duplicates += 1
            print(f"{where} = {seen[key]}", file=sys.stderr)
        else:
            seen[key] = where
    return {"duplicate_bodies": duplicates}


def imports(tree, package):
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                yield alias.name, None
        elif isinstance(node, ast.ImportFrom):
            base = resolve_name("." * node.level + (node.module or ""), package)
            for alias in node.names:
                yield base, alias.name


def postorder(graph, start, visited):
    stack = [(start, False)]
    while stack:
        name, done = stack.pop()
        if done:
            yield name
        elif name not in visited:
            visited.add(name)
            stack.append((name, True))
            stack.extend((other, False) for other in sorted(graph[name] - visited))


def cyclic_modules(graph):
    # 两次深度优先遍历求强连通分量，避免把依赖环的上游也算进环。
    reverse = {name: set() for name in graph}
    visited = set()
    order = []
    for name, targets in graph.items():
        for target in targets:
            reverse[target].add(name)
        order.extend(postorder(graph, name, visited))
    visited.clear()
    for name in reversed(order):
        group = list(postorder(reverse, name, visited))
        if group and (len(group) > 1 or name in graph[name]):
            print("cycle:", ", ".join(sorted(group)), file=sys.stderr)
            yield from group


def matches(name, prefix):
    return name == prefix or name.startswith(prefix + ".")


def forbidden_edges(modules, rules):
    forbidden = []
    for rule in rules:
        source, _, target = rule.partition(":")
        if not all(part.isidentifier() for part in (source + "." + target).split(".")):
            raise ValueError(f"规则须指定两个模块或包 {rule!r}")
        if not any(matches(name, source) for name in modules):
            raise ValueError(f"未找到规则的源模块 {source!r}")
        forbidden.append((source, target))
    return forbidden


def architecture(files, rules):
    modules = {}
    for path, tree in files:
        package = ".".join(path.parent.parts)
        name = package if path.name == "__init__.py" else ".".join(path.with_suffix("").parts)
        if name in modules or not name:
            raise ValueError(f"模块名重复或为空，请核对导入根目录 {path}")
        modules[name] = set(imports(tree, package))
    forbidden = forbidden_edges(modules, rules)
    graph = {}
    violations = 0
    for name, refs in modules.items():
        # from pkg import sub 优先解析为已扫描的子模块，否则按 pkg 的成员处理。
        targets = {f"{base}.{item}" if item and f"{base}.{item}" in modules else base for base, item in refs}
        graph[name] = {target for target in targets if target in modules}
        for target in sorted(targets):
            if any(matches(name, src) and matches(target, dst) for src, dst in forbidden):
                print(f"forbidden: {name} -> {target}", file=sys.stderr)
                violations += 1
    return {"cyclic_modules": sum(1 for _ in cyclic_modules(graph)), "forbidden_imports": violations}


def check(args):
    files = sources(args.root, args.exclude)
    if args.kind == "architecture":
        return architecture(files, args.forbid)
    if args.kind == "duplication":
        if args.min_statements < 1:
            raise ValueError("--min-statements 须为正整数")
        return duplication(files, args.min_statements)
    return complexity(files)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="kind", required=True)
    for name in ("complexity", "duplication", "architecture"):
        command = commands.add_parser(name)
        command.add_argument("--root", type=Path, required=True)
        command.add_argument("--exclude", action="append", default=[], metavar="GLOB")
        command.add_argument("--limit", action="append", default=[], metavar="METRIC=N")
        if name == "architecture":
            command.add_argument("--forbid", action="append", default=[], metavar="FROM:TO")
        if name == "duplication":
            command.add_argument("--min-statements", type=int, default=3)
    args = parser.parse_args()
    try:
        values = check(args)
        limits = {}
        for rule in args.limit:
            key, _, number = rule.partition("=")
            if key not in values or key in limits or not number.isdecimal():
                raise ValueError(f"上限须为当项指标和非负整数，不可重复 {rule!r}")
            limits[key] = int(number)
    except (OSError, ValueError, SyntaxError, ImportError) as exc:
        parser.error(str(exc))
    print("VOLVRA_METRICS", json.dumps(values))
    exceeded = [key for key, limit in limits.items() if values[key] > limit]
    for key in exceeded:
        print(f"{key} {values[key]} > {limits[key]}", file=sys.stderr)
    return int(bool(exceeded))


if __name__ == "__main__":
    sys.exit(main())
