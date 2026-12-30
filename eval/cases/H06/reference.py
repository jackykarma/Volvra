import json
import sys


def normalize(path):
    return path.strip().replace("\\", "/").casefold()


def solve(data):
    reads = 0

    def read_paths(entry):
        nonlocal reads
        reads += 1
        return entry["paths"]

    index = {}
    if data["queries"]:
        for entry in data["entries"]:
            for path in read_paths(entry):
                index.setdefault(normalize(path), set()).add(entry["id"])
    hits = [sorted(index.get(normalize(query), ())) for query in data["queries"]]
    return {"hits": hits, "reads": reads}


if __name__ == "__main__":
    print(json.dumps(solve(json.load(sys.stdin))))
