import json
import sys


def solve(data):
    unavailable = set(data["bad"])
    blocked = []
    groups = {}
    for row in data["cases"]:
        lane = row["lane"]
        if lane in data["offline"] or not unavailable.isdisjoint(row["fixtures"]):
            blocked.append(row["id"])
        else:
            groups.setdefault(lane, []).append(row["id"])

    picked = set()
    for lane, ids in groups.items():
        picked.update(ids if lane in data["verified"] else ids[:1])
    ready = [row["id"] for row in data["cases"] if row["id"] in picked]
    return {"ready": ready, "blocked": blocked}


if __name__ == "__main__":
    print(json.dumps(solve(json.load(sys.stdin))))
