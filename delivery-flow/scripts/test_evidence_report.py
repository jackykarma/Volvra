"""离线报告的版本对照、筛选和附件安全边界。"""

import unittest
from copy import deepcopy
from urllib.parse import quote

from evidence_report import render


CASE = {"id": "TC-01", "title": "切换目录", "clauses": ["4.1", "4.2"],
        "requires": ["screenshot", "readback"], "status": "passed"}
RUN = {"case": "TC-01", "revision": 1, "build": "abc1234", "run": 1,
       "time": "2026-12-26T09:21:00+08:00", "environment": "Windows 11",
       "status": "passed", "summary": "目录已更新", "files": []}
MANIFEST = {"requirement_id": "REQ-001", "revision": 1, "build": "abc1234",
            "cases": [CASE], "runs": [RUN]}


class EvidenceReportTest(unittest.TestCase):
    def test_current_verdict_keeps_failed_attempts_and_compares_both_revision_and_build(self):
        manifest = dict(MANIFEST, cases=[dict(CASE, status="unstable")], runs=[
            dict(RUN, summary="同一提交的旧需求", revision=0),
            dict(RUN, run=2, summary="重试成功"),
            dict(RUN, status="failed", summary="首次失败"),
            dict(RUN, build="1234567", status="failed", summary="修复前失败"),
        ])
        before = deepcopy(manifest)
        page = render(manifest)
        self.assertEqual(manifest, before)
        self.assertEqual(page, render(manifest))
        self.assertIn('data-status="unstable"', page)
        self.assertIn("不稳定", page)
        self.assertIn("重试通过", page)
        self.assertIn("未通过", page)
        self.assertIn("第 2 次", page)
        current, history = page.split("<h3>历史构建</h3>")
        self.assertLess(current.index("重试成功"), current.index("首次失败"))
        self.assertIn("同一提交的旧需求", history)
        self.assertIn("修复前失败", history)
        self.assertIn("1234567", history)
        self.assertIn("Windows 11", current)
        self.assertIn(RUN["time"], current)

    def test_previous_failure_does_not_block_a_passing_build(self):
        previous = dict(RUN, build="fedcba9", status="failed", summary="打开失败")
        page = render(dict(MANIFEST, runs=[previous, RUN]))
        self.assertIn("全部通过", page)
        self.assertIn("打开失败", page)
        self.assertIn('data-status="passed"', page)

    def test_windows_multiline_summary_survives_text_round_trip(self):
        run = dict(RUN, summary="打开目录\r\n结果为空")
        page = render(dict(MANIFEST, runs=[run]))
        self.assertIn("打开目录\n结果为空", page)
        self.assertNotIn("\r", page)

    def test_history_only_cases_do_not_count_as_current_results(self):
        page = render(dict(MANIFEST, cases=[dict(CASE, status="unverified")],
                           runs=[dict(RUN, case="TC-99", revision=0)]))
        self.assertIn("当前构建暂无执行记录", page)
        self.assertIn("TC-99", page)
        self.assertIn('data-status="history"', page)
        self.assertIn("未验证", page)
        self.assertNotIn("全部通过", page)
        empty = render(dict(MANIFEST, cases=[], runs=[]))
        self.assertIn("暂无测试用例", empty)
        self.assertNotIn("全部通过", empty)

    def test_search_and_clause_filter_use_case_fields_and_escape_untrusted_text(self):
        attack = '"><script>alert(1)</script><img src=x>'
        case = dict(CASE, title=attack, clauses=["4.2", attack])
        run = dict(RUN, environment=attack, summary=attack)
        page = render(dict(MANIFEST, cases=[case], runs=[run], requirement_id=attack))
        self.assertIn('type="search"', page)
        self.assertIn('<option>4.2</option>', page)
        self.assertIn("&lt;script&gt;alert(1)&lt;/script&gt;", page)
        self.assertNotIn(attack, page)
        self.assertNotIn("<img src=x>", page)
        self.assertNotIn("innerHTML", page)
        self.assertIn("default-src 'none'", page)

    def test_relative_previews_and_links_cover_all_evidence_kinds(self):
        files = [{"kind": kind, "path": "r1/build-abc1234/TC-01/run-001/" + name, "sha256": "f" * 64}
                 for kind, name in [("screenshot", "截图 1.png"), ("recording", "screen.webm"),
                                    ("log", "app.log"), ("readback", "read.txt"), ("result", "result.json")]]
        page = render(dict(MANIFEST, runs=[dict(RUN, files=files)]))
        for item in files:
            path = quote(item["path"])
            self.assertIn(f'href="{path}"', page)
            if item["kind"] in ("screenshot", "recording"):
                self.assertIn(f'src="{path}"', page)
        self.assertIn("<img ", page)
        self.assertIn("<video controls", page)
        self.assertIn("f" * 64, page)

    def test_untrusted_paths_and_active_content_never_become_links_or_previews(self):
        for path in ("../x.png", "a/../x.png", "/x.png", "//host/x.png", "https://host/x.png",
                     "file:/tmp/x.png", "javascript:alert(1).png", "C:/x.png", r"a\..\x.png",
                     "%2e%2e/x.png", "a/.. /x.png", "x.html", "x.svg", "x.html#.png",
                     'x.png" onerror="alert(1).png', "x\n.png"):
            with self.subTest(path=path):
                files = [{"kind": "screenshot", "path": path, "sha256": "0" * 64}]
                page = render(dict(MANIFEST, runs=[dict(RUN, files=files)]))
                self.assertNotIn("<img ", page)
                self.assertNotIn("href=", page)
                self.assertIn("已禁用", page)
