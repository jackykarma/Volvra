"""上下文和历史副本中的 Markdown 链接、投递清单与撤权。"""

import hashlib
import json
import re
import unittest
from unittest.mock import patch

import kb
import kb_delivery
import kb_links
import test_kb


class LinkTest(unittest.TestCase):
    def test_relative_destinations_only(self):
        text = ('[目录](./wiki/) ![图](raw/a(1).png "样本") [条款](<../制度 1.md?x=y#例外>)\n'
                '[条款别名][id]\n[id]: wiki/文档%20记录.md#细节 "版本"\n')
        self.assertEqual(kb_links.rebase(text, "../../knowledge"),
                         '[目录](../../knowledge/wiki/) ![图](../../knowledge/raw/a(1).png "样本") '
                         '[条款](<../../制度 1.md?x=y#例外>)\n'
                         '[条款别名][id]\n[id]: ../../knowledge/wiki/文档%20记录.md#细节 "版本"\n')

    def test_anchors_external_links_code_and_comments(self):
        plain = ('[节](#步骤) [页](?n=3) [根](/src) [站点](//example.org) [文档](https://example.org/a#b)\n'
                 '[信箱](mailto:test@example.org) [页](file:///D:/docs) [盘](D:/docs) \\[例](./demo)\n'
                 '`[例](one.md)` 和 ``a`[例](two.md)``\n'
                 '<!-- [例](three.md)\n[例](four.md) -->\n\n    [例](five.md)\n'
                 '````md\n```\n[例](six.md)\n````\n~~~\n[例](seven.md)\n~~~~\n')
        self.assertEqual(kb_links.rebase(plain + '[正文](a.md)', ".."), plain + '[正文](../a.md)')


class PackLinkTest(unittest.TestCase):
    def setUp(self):
        self.fx = test_kb.KnowledgeTest()
        self.fx.setUp()
        self.addCleanup(self.fx.tearDown)
        self.db = self.fx.kb
        self.req = self.fx.root / "workspace/REQ-1"
        self.current = self.req / "context/ux-design.md"
        self.profile = self.fx.profile("active", self.fx.c1)
        self.entry = self.fx.add_entry("KB-ui-0001", "ui", ["SRC-figma-ds#button@v1"], ownership="business",
                                       body="[实现](../../../../app/Trash.kt#L1) [约定](../../index.md)\n")
        self.fx.write_kb("profile.md", self.profile + '[模块](./code-map.md?mode=a#模块 "地图")\n')
        self.pin = self.fx.commit("固定相对链接")

    def pack(self, budget=60000, **kwargs):
        return self.db.pack("REQ-1", "ux-design", self.pin, ["ui"], False, budget, **kwargs)

    def test_current_and_archive_resolve_to_same_files_at_pinned_version(self):
        self.fx.write_kb("profile.md", self.profile + "[新画像](later.md)")
        self.fx.write_kb(self.entry, "工作区草稿")
        result = self.pack(current_facts=True)
        archive = self.req / result["archive"]
        original = {k: v for k, v in result.items() if k != "archive"}
        self.assertEqual(archive.name, hashlib.sha256(json.dumps(original, sort_keys=True).encode()).hexdigest())
        for path, manifest in [(self.current, self.current.with_suffix(".json")),
                               (archive / "context.md", archive / "manifest.json")]:
            body = path.read_bytes()
            text = body.decode()
            info = json.loads(kb.read_text(manifest))
            self.assertEqual(info["sha256"], hashlib.sha256(body).hexdigest())
            self.assertEqual(info["chars"], len(text))
            self.assertEqual(info["delivered"], result["delivered"])
            self.assertIn('?mode=a#模块 "地图")', text)
            self.assertIn('Trash.kt#L1)', text)
            self.assertNotIn('later.md', text)
            self.assertNotIn('工作区草稿', text)
            links = re.findall(r"\]\(([^?# )]+)", text)
            self.assertEqual([(path.parent / url).resolve() for url in links],
                             [self.db.kb / "code-map.md", self.fx.root / "app/Trash.kt", self.db.kb / "index.md"])
            self.assertTrue(all(url.startswith("../") for url in links))
        self.assertEqual(result, json.loads(kb.read_text(self.current.with_suffix(".json"))))
        self.assertEqual(kb.read_text(self.db.kb / self.entry), "工作区草稿")

    def test_budget_includes_longer_archive_links(self):
        result = self.pack(required=["KB-ui-0001"])
        history_chars = len(kb.read_text(self.req / result["archive"] / "context.md"))
        self.assertGreater(history_chars, result["chars"])
        self.assertEqual(self.pack(history_chars, required=["KB-ui-0001"])["missing_required"], [])
        failed = self.pack(history_chars - 1, required=["KB-ui-0001"])
        self.assertEqual(failed["missing_required"], ["KB-ui-0001"])
        self.assertEqual(failed["delivered"], [])
        self.assertNotIn("Trash.kt", kb.read_text(self.req / failed["archive"] / "context.md"))

    def test_rerun_preserves_history_and_revocation_handles_both_layouts(self):
        # 旧版归档与当前包逐字相同，两份清单也相同。
        with patch.object(kb_delivery, "_history_text", side_effect=lambda text: text):
            old = self.pack()
        previous = self.req / old["archive"] / "context.md"
        before = previous.read_bytes()
        result = self.pack(current_facts=True)
        self.assertEqual(previous.read_bytes(), before)
        archive = self.req / result["archive"] / "context.md"
        text = kb.read_text(self.current)
        self.assertNotEqual(archive.read_bytes(), text.encode())
        stamp = archive.stat().st_mtime_ns
        kb_delivery.write_pack(self.db, "REQ-1", "ux-design", text, result, kb.atomic_write, kb.write_json)
        self.assertEqual(archive.stat().st_mtime_ns, stamp)
        revoked = kb_delivery.revoke_cached(self.fx.root, {"SRC-figma-ds"}, kb.atomic_write)
        self.assertEqual(revoked, {"invalidated": 3, "manual_review": []})
        with self.assertRaisesRegex(ValueError, "保留原件"):
            kb_delivery.write_pack(self.db, "REQ-1", "ux-design", text, result, kb.atomic_write, kb.write_json)
        for path in (self.current, previous, archive):
            self.assertIn("撤回", kb.read_text(path))

    def test_failure_does_not_expose_partial_archive_or_replace_current(self):
        self.pack()
        folder = self.current.parent
        before = {p: p.read_bytes() for p in folder.rglob("*") if p.is_file()}
        with patch.object(kb, "write_json", side_effect=OSError("写入失败")):
            with self.assertRaisesRegex(OSError, "写入失败"):
                self.pack(current_facts=True)
        self.assertEqual(before, {p: p.read_bytes() for p in folder.rglob("*") if p.is_file()})
