import json
import re
import sys


AUTHOR = re.compile(r"(?:[Aa]uthors?(?![a-z])|AUTHORS?(?![a-zA-Z]))")


def risky(path):
    return re.search(r"auth|permissions|schema", AUTHOR.sub("_", path), re.I)


def solve(data):
    if any(risky(path) for path in data["paths"]):
        return {"level": "high-risk", "scope": "full"}
    return {"level": "small", "scope": "delta"}


if __name__ == "__main__":
    print(json.dumps(solve(json.load(sys.stdin))))
