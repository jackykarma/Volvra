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

    keys = [normalize(query) for query in data["queries"]]
    wanted = {key: [] for key in keys}
    if wanted:
        for entry in sorted(data["entries"], key=lambda item: item["id"]):
            paths = {normalize(path) for path in read_paths(entry)}
            for path in paths.intersection(wanted):
                wanted[path].append(entry["id"])
    return {"hits": [wanted[key] for key in keys], "reads": reads}


if __name__ == "__main__":
    print(json.dumps(solve(json.load(sys.stdin))))
