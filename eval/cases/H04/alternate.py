import json
import re
import sys


def relative(prefix, url):
    if url.startswith(("/", "#", "?")) or re.match("[A-Za-z][A-Za-z0-9+.-]*:", url):
        return url
    path = url.partition("#")[0].partition("?")[0]
    result = []
    for segment in (prefix + "/" + path).split("/"):
        if segment in ("", "."):
            continue
        if segment == ".." and result and result[-1] != "..":
            result.pop()
        else:
            result.append(segment)
    tail = "/" if path.endswith("/") else ""
    return ("/".join(result) or ".") + tail + url[len(path):]


def solve(data):
    result = {key: {"urls": [], "chars": 0} for key in ("current", "history")}
    for url in data["urls"]:
        for key, info in result.items():
            target = relative(data[key], url)
            info["urls"].append(target)
            info["chars"] += len(target)
    return result


if __name__ == "__main__":
    print(json.dumps(solve(json.load(sys.stdin))))
