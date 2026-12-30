import json
import re
import sys


def is_author(word):
    for name in ("author", "Author", "AUTHOR"):
        for token in (name, name + ("S" if name.isupper() else "s")):
            if word.startswith(token):
                rest = word[len(token):]
                if not rest or not rest[0].isascii() or not rest[0].isalpha():
                    return True
                if not name.isupper() and rest[0].isupper():
                    return True
    return False


def solve(data):
    for path in data["paths"]:
        for match in re.finditer("schema|permissions|auth", path, re.I):
            if not is_author(path[match.start():]):
                return {"level": "high-risk", "scope": "full"}
    return {"level": "small", "scope": "delta"}


if __name__ == "__main__":
    print(json.dumps(solve(json.load(sys.stdin))))
