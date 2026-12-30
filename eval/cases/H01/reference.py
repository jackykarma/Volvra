import json
import sys


ROOT_DIRS = {".codebuddy", ".workbuddy", "eval", "workspace"}
SKIP = {".git", ".gitkeep", "__pycache__", ".pytest_cache"}


def solve(data):
    paths = []
    for path in data["files"]:
        parts = path.split("/")
        if parts[0] not in ROOT_DIRS and SKIP.isdisjoint(parts):
            paths.append(path)
    return paths


if __name__ == "__main__":
    print(json.dumps(solve(json.load(sys.stdin))))
