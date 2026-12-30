import json
import posixpath
import re
import sys


def rebase(url, prefix):
    if re.match(r"^(?:[a-zA-Z][a-zA-Z0-9+.-]*:|[/#?])", url):
        return url
    path = re.split("[?#]", url, 1)[0]
    target = posixpath.normpath(posixpath.join(prefix, path))
    if path.endswith("/"):
        target += "/"
    return target + url[len(path):]


def pack(urls, prefix):
    targets = [rebase(url, prefix) for url in urls]
    return {"urls": targets, "chars": sum(map(len, targets))}


def solve(data):
    current = pack(data["urls"], data["current"])
    history = pack(data["urls"], data["history"])
    return {"current": current, "history": history}


if __name__ == "__main__":
    print(json.dumps(solve(json.load(sys.stdin))))
