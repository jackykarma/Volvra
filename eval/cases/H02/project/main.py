import json
import re
import sys


def risky(path):
    return re.search(r"auth|permissions|schema", path, re.I)


def solve(data):
    if any(risky(path) for path in data["paths"]):
        return {"level": "high-risk", "scope": "full"}
    return {"level": "small", "scope": "delta"}


if __name__ == "__main__":
    print(json.dumps(solve(json.load(sys.stdin))))
