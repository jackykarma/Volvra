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

    hits = []
    for query in data["queries"]:
        found = set()
        for entry in data["entries"]:
            for path in read_paths(entry):
                if normalize(path) == normalize(query):
                    found.add(entry["id"])
        hits.append(sorted(found))
    return {"hits": hits, "reads": reads}


if __name__ == "__main__":
    print(json.dumps(solve(json.load(sys.stdin))))
