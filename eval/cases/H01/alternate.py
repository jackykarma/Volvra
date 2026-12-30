import json
from pathlib import PurePosixPath
import sys


def included(path):
    root, *tail = PurePosixPath(path).parts
    if root in (".codebuddy", ".workbuddy", "eval", "workspace"):
        return False
    ignored = (".git", ".gitkeep", "__pycache__", ".pytest_cache")
    return not any(part in ignored for part in [root, *tail])


def solve(data):
    return list(filter(included, data["files"]))


if __name__ == "__main__":
    print(json.dumps(solve(json.load(sys.stdin))))
