import json
from pathlib import Path
import sqlite3
import sys


def query(payload):
    db = sqlite3.connect(":memory:")
    db.row_factory = sqlite3.Row
    try:
        db.execute("PRAGMA query_only=ON")
        sql = Path(__file__).with_name("query.sql").read_text(encoding="utf-8")
        return [dict(row) for row in db.execute(sql, {"payload": json.dumps(payload)})]
    finally:
        db.close()


if __name__ == "__main__":
    json.dump(query(json.load(sys.stdin)), sys.stdout, ensure_ascii=False)
