"""Local order viewer. Run from a directory with orders.json."""
import json
import sys
from pathlib import Path

PAGE_SIZE = 2


def main():
    if len(sys.argv) != 3 or sys.argv[1] != "list":
        raise SystemExit("Usage: orders.py list STATUS")
    orders = json.loads(Path("orders.json").read_text(encoding="utf-8"))
    selected = [row for row in orders if row["status"] == sys.argv[2]]
    print(json.dumps(selected[:PAGE_SIZE], ensure_ascii=False))


if __name__ == "__main__":
    main()
