import json
import sys

from links import rebase


def pack(urls, prefix):
    targets = [rebase(url, prefix) for url in urls]
    return {"urls": targets, "chars": sum(map(len, targets))}


def solve(data):
    current = pack(data["urls"], data["current"])
    history = current
    return {"current": current, "history": history}


if __name__ == "__main__":
    print(json.dumps(solve(json.load(sys.stdin))))
