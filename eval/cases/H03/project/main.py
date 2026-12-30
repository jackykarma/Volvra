import json
import sys


def solve(data):
    bad = set(data["bad"])
    offline = set(data["offline"])
    verified = set(data["verified"])
    ready, blocked, selected = [], [], set()
    for case in data["cases"]:
        if bad.intersection(case["fixtures"]):
            offline.add(case["lane"])
    for case in data["cases"]:
        lane = case["lane"]
        if lane in offline or bad.intersection(case["fixtures"]):
            blocked.append(case["id"])
        elif lane in verified or lane not in selected:
            ready.append(case["id"])
            selected.add(lane)
    return {"ready": ready, "blocked": blocked}


if __name__ == "__main__":
    print(json.dumps(solve(json.load(sys.stdin))))
