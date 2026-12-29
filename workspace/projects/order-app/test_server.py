import json
from tempfile import TemporaryDirectory
from threading import Thread
import unittest
from urllib.error import HTTPError
from urllib.request import urlopen

from server import make_server


class WebTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder = TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.server = make_server(folder.name)
        cls.addClassCleanup(cls.server.server_close)
        cls.url = f"http://127.0.0.1:{cls.server.server_port}"
        worker = Thread(target=cls.server.serve_forever, args=(0.05,), daemon=True)
        worker.start()
        cls.addClassCleanup(worker.join)
        cls.addClassCleanup(cls.server.shutdown)

    def read(self, path):
        with urlopen(self.url + path, timeout=5) as response:
            return response.read().decode()

    def test_orders(self):
        rows = json.loads(self.read("/api/orders"))["orders"]
        self.assertEqual([row["id"] for row in rows], [f"QY-{n}" for n in range(1024, 1000, -1)])
        self.assertEqual({r["status"] for r in rows}, {"待配送", "配送中", "已完成"})
        self.assertTrue(all(type(r["total_cents"]) is int for r in rows))
        self.assertEqual(rows, json.loads(self.read("/api/orders"))["orders"])

    def test_web_assets(self):
        home = self.read("/")
        for asset in ("/static/app.js", "/static/style.css"):
            self.assertIn(asset, home)
            self.assertTrue(self.read(asset))

    def test_unknown_route(self):
        with self.assertRaises(HTTPError) as err:
            self.read("/unknown")
        with err.exception as response:
            self.assertEqual(response.code, 404)


if __name__ == "__main__":
    unittest.main()
