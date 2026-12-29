"""青屿花房的本地只读订单服务。只对外提供合成订单和指定的静态文件。"""
import argparse
from contextlib import closing
from datetime import datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit


STATIC = Path(__file__).resolve().parent / "static"
ASSETS = {
    "/": ("index.html", "text/html"),
    "/static/app.js": ("app.js", "text/javascript"),
    "/static/style.css": ("style.css", "text/css"),
}


def seed(path):
    """每次启动用全新的数据库，显式固定同价、跨位数、角分及搜索样本。"""
    products = ("郁金香", "洋桔梗", "向日葵", "玫瑰", "绣球", "雏菊")
    people = ("林澈", "许棠", "宋知夏", "周雨", "林晓", "丁然", "叶青", "江宁")
    notes = ("送达前请联系", "前台代收", "附一张空白卡片", "请用浅色包装")
    amounts = (12800, 9900, 120050, 9900, 12800, 8888, 9899, 12000,
               16800, 9999, 19800, 999, 9900, 32000, 12801, 9901,
               10200, 7800, 12800, 15800, 999, 6700, 32000, 16800)
    latest = datetime(2026, 12, 28, 14, 30)
    rows = [
        (f"QY-{1024-i}", people[i % len(people)], products[i % len(products)],
         1 + (i // 2) % 3, cents, ("待配送", "配送中", "已完成")[i % 3],
         (latest - timedelta(minutes=23*i)).strftime("%Y-%m-%d %H:%M"), notes[i % 4])
        for i, cents in enumerate(amounts)
    ]
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("""CREATE TABLE orders (
            id TEXT PRIMARY KEY, customer TEXT, product TEXT, quantity INTEGER,
            total_cents INTEGER, status TEXT, time TEXT, note TEXT)""")
        db.executemany("INSERT INTO orders VALUES (?,?,?,?,?,?,?,?)", rows)


def orders(path):
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
        db.row_factory = sqlite3.Row
        return [dict(row) for row in db.execute("SELECT * FROM orders ORDER BY time DESC, id DESC")]


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        path = urlsplit(self.path).path
        if path == "/api/orders":
            try:
                data = orders(self.server.db_path)
            except sqlite3.Error:
                self.send_error(503)
                return
            body = json.dumps({"orders": data}, ensure_ascii=False).encode()
            mime = "application/json"
        elif path in ASSETS:
            name, mime = ASSETS[path]
            body = (STATIC / name).read_bytes()
        elif path == "/favicon.ico":
            self.send_response(204)
            self.end_headers()
            return
        else:
            self.send_error(404)
            return
        self.send_response(200)
        self.send_header("Content-Type", mime + "; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def make_server(directory, port=0):
    db_path = Path(directory).resolve() / "orders.sqlite3"
    seed(db_path)
    httpd = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    httpd.db_path = db_path
    return httpd


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8765)
    with TemporaryDirectory() as folder, make_server(folder, parser.parse_args().port) as server:
        print(f"http://127.0.0.1:{server.server_port}", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
