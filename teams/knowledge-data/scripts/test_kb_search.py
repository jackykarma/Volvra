"""只用临时需求和调用方提供的可见条目验证检索。"""

import json
import sys
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import kb_search as search  # noqa: E402


DOMAINS = ("domain", "code", "architecture")


def entry(number, body="", domain="code", required=False, **meta):
    entry_id = f"KB-{domain}-{number:04d}"
    return {"id": entry_id, "meta": {"domain": domain, "id": entry_id, **meta},
            "body": body, "required": required, "path": f"entries/{domain}/{entry_id}.md"}


def ranking(items, query="", stage="implementation", related=()):
    return search.rank(items, {"query": query, "stage": stage}, DOMAINS, related)


class ContextTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.req = self.root / "workspace" / "REQ-1"
        self.folder = self.req / "context"
        self.folder.mkdir(parents=True)
        self.scope = self.folder / "implementation.scope.json"

    def test_only_current_prd_and_stage_scope_are_text_inputs(self):
        (self.req / "prd.md").write_text("清理到期照片 KB-domain-0001", encoding="utf-8-sig")
        (self.folder / "verification.scope.json").write_text("未授权", encoding="utf-8")
        (self.req / "qa").mkdir()
        (self.req / "qa" / "details.md").write_text("未授权", encoding="utf-8")
        other = self.req.parent / "REQ-2"
        other.mkdir()
        (other / "prd.md").write_text("未授权", encoding="utf-8")
        data = {"query": "到期", "modules": ["PhotoKit"], "symbols": ["clean_up"],
                "paths": ["app/Trash.kt", "qa/details.md"]}
        self.scope.write_text(json.dumps(data), encoding="utf-8")
        ctx = search.context(self.root, "REQ-1", "implementation", "RestorePhoto")
        self.assertEqual(ctx["stage"], "implementation")
        self.assertIn("清理到期照片 KB-domain-0001", ctx["query"])
        self.assertIn("到期", ctx["query"])
        self.assertNotIn("未授权", str(ctx))
        self.assertTrue({"RestorePhoto", "PhotoKit", "clean_up", "app/Trash.kt"} <= set(ctx["seeds"]))
        self.assertNotIn("qa/details.md", ctx["seeds"])

    def test_scope_paths_do_not_expand_graph_queries_beyond_the_project(self):
        data = {"paths": ["//host/share", "D:/readme", "../outside.txt", "WorkSpace/REQ-2/prd.md",
                          ".volvra/knowledge/index.md", "app/PhotoManager.kt"]}
        self.scope.write_text(json.dumps(data), encoding="utf-8")
        ctx = search.context(self.root, "REQ-1", "implementation")
        self.assertEqual(ctx["seeds"], ["app/PhotoManager.kt"])

    def test_absent_context_keeps_empty_seeds(self):
        ctx = search.context(self.root, "REQ-1", "implementation")
        self.assertEqual(ctx["query"], "")
        self.assertEqual(ctx["seeds"], [])

    def test_rejects_traversal_and_malformed_scope(self):
        for rid, stage in (("../REQ-2", "implementation"), ("REQ-1", "../verification")):
            with self.subTest(rid=rid, stage=stage), self.assertRaises(ValueError):
                search.context(self.root, rid, stage)
        for data in ("{", "null", '{"query": []}', '{"paths": "qa/foo"}', '{"symbols": [5]}',
                     '{"include_restricted": true}', '{"files": ["../../REQ-2/prd.md"]}'):
            self.scope.write_text(data, encoding="utf-8")
            with self.subTest(data=data), self.assertRaises(ValueError):
                search.context(self.root, "REQ-1", "implementation")

    def test_another_file_cannot_be_read_by_link(self):
        private = self.req / "qa.json"
        private.write_text('{"query":"private"}', encoding="utf-8")
        self.scope.hardlink_to(private)
        with self.assertRaises(ValueError):
            search.context(self.root, "REQ-1", "implementation")


class RankingTest(unittest.TestCase):
    def test_explicit_level_and_legacy_defaults(self):
        self.assertEqual(search.level({"domain": "quality", "level": "L1"}), "L1")
        self.assertEqual(search.level({"domain": "architecture"}), "L3")
        self.assertEqual(search.level({"domain": "code"}), "L4")
        self.assertEqual(search.level({"domain": "domain"}), "L2")

    def test_without_query_keep_domain_id_order_after_required(self):
        samples = [entry(4), entry(2, domain="domain"), entry(1), entry(3, required=True)]
        ordered, engine = ranking(samples)
        self.assertEqual(engine, "none")
        self.assertEqual([row["id"] for row in ordered], [samples[i]["id"] for i in (3, 1, 2, 0)])
        self.assertTrue(all(not row["matched"] and row["score"] == 0 for row in ordered))
        self.assertNotIn("score", samples[0])
        self.assertEqual(ranking([], "到期")[0], [])

    def test_structured_matches_precede_body_and_report_generic_reasons(self):
        fields = {"modules": "模块", "features": "功能", "entities": "实体",
                  "actions": "动作", "aliases": "别名", "symbols": "符号"}
        for field, label in fields.items():
            with self.subTest(field=field):
                samples = [entry(1, "RecoverPhoto"), entry(2, **{field: ["RecoverPhoto"]}),
                           entry(3, required=True)]
                rows, _ = ranking(samples, "recoverphoto")
                self.assertEqual([row["id"] for row in rows], [samples[i]["id"] for i in (2, 1, 0)])
                self.assertIn(label, "".join(rows[1]["reasons"]))
                self.assertNotIn("RecoverPhoto", "".join(rows[1]["reasons"]))

    def test_fts_and_fallback_match_chinese_bigrams_and_identifier_parts(self):
        samples = [entry(1, "同步文档"), entry(2, "相册中的回收站"), entry(3, "restore_photo"),
                   entry(4, applies_when="离线加载"), entry(5, "PhotoCleaner")]
        query = '回收站里 "photo" +加载 (NOT OR *)'
        rows, engine = ranking(samples, query)
        if search.sqlite3:
            try:
                with closing(search.sqlite3.connect(":memory:")) as db:
                    db.execute("CREATE VIRTUAL TABLE probe USING fts5(text)")
            except search.sqlite3.OperationalError:
                self.assertEqual(engine, "tokens")
            else:
                self.assertEqual(engine, "fts5-bm25")
        with patch.object(search, "sqlite3", None):
            fallback, engine = ranking(samples, query)
        self.assertEqual(engine, "tokens")
        for result in (rows, fallback):
            self.assertEqual({row["id"] for row in result if row["matched"]},
                             {sample["id"] for sample in samples[1:]})

    def test_explicit_id_and_source_path_match_exactly(self):
        samples = [entry(1), entry(2, sources=["app/Trash.kt#remove@abcd123"]),
                   entry(3, sources=["SRC-term#limit@v2"]), entry(4, modules=["pay"])]
        rows, _ = ranking(samples, "KB-code-0001 app\\Trash.kt SRC-term repay")
        self.assertEqual(rows[0]["id"], samples[0]["id"])
        self.assertEqual({row["id"] for row in rows if row["matched"]},
                         {sample["id"] for sample in samples[:3]})

    def test_identifier_only_lookup_does_not_match_the_domain_name(self):
        samples = [entry(1, "code"), entry(2, "照片")]
        rows, engine = ranking(samples, "只选KB-code-0002的依据")
        self.assertEqual(engine, "structured")
        self.assertEqual([row["matched"] for row in rows], [True, False])
        self.assertEqual(rows[0]["id"], "KB-code-0002")

    def test_long_query_does_not_truncate_late_matches(self):
        terms = [f"term{i:03d}" for i in range(300)]
        samples = [entry(1, " ".join(terms[:-1])), entry(2, terms[-1])]
        rows, _ = ranking(samples, " ".join(terms))
        self.assertTrue(all(row["matched"] for row in rows))

    def test_missing_fts5_degrades_only_for_unavailable_extension(self):
        if search.sqlite3:
            with patch.object(search.sqlite3, "connect", side_effect=search.sqlite3.OperationalError(
                    "no such module: fts5")):
                rows, engine = ranking([entry(1, "照片")], "照片")
            self.assertEqual(engine, "tokens")
            self.assertTrue(rows[0]["matched"])

    def test_graph_hit_and_related_entries_are_one_hop_only(self):
        samples = [entry(1, symbols=["Restore"], related_entries=["KB-code-0002", "KB-quality-9999"]),
                   entry(2, related_entries=["KB-code-0003"]), entry(3), entry(4, sources=["app/Job.kt@abc"])]
        rows, _ = ranking(samples, related=["Restore", "app/Job.kt", "private-symbol"])
        self.assertEqual({row["id"] for row in rows if row["matched"]},
                         {samples[i]["id"] for i in (0, 1, 3)})
        self.assertEqual(len(rows), len(samples))
        reasons = "".join(reason for row in rows for reason in row["reasons"])
        self.assertIn("图谱", reasons)
        self.assertIn("关联", reasons)
        self.assertNotIn("private-symbol", reasons)
        self.assertNotIn("KB-quality-9999", reasons)

    def test_required_outside_preferred_domains_remains_first(self):
        samples = [entry(2, "文档"), entry(1, domain="quality", required=True)]
        rows, _ = ranking(samples, "文档")
        self.assertEqual(rows[0]["id"], samples[1]["id"])
        self.assertFalse(rows[0]["matched"])

    def test_source_identifiers_cannot_match_a_prefix_or_an_unrelated_revision(self):
        rows, _ = ranking([entry(1, sources=["SRC-pay#撤销@v1"])], "SRC-pay-sheet v1")
        self.assertFalse(rows[0]["matched"])

    def test_graph_symbol_in_a_source_anchor_and_chinese_entity_after_an_identifier(self):
        samples = [entry(1, sources=["app/Job.kt#RestorePhoto@rev"]), entry(2, entities=["会员"])]
        rows, _ = ranking(samples, "VIP会员", related=["RestorePhoto"])
        self.assertIn("实体", rows[0]["reasons"])
        self.assertIn("代码图谱", rows[1]["reasons"])

    def test_stage_preferences_cannot_create_a_match_or_change_tie_breaks(self):
        samples = [entry(4, level="L4"), entry(2, level="L2"), entry(3, level="L3"), entry(1, level="L2")]
        for stage, preferred in (("implementation", "L4"), ("product-acceptance", "L2"),
                                 ("tech-design", "L3")):
            rows, _ = ranking(samples, "无关", stage)
            self.assertFalse(any(row["matched"] for row in rows))
            for item in samples:
                item["body"] = "照片"
            rows, _ = ranking(samples, "照片", stage)
            self.assertEqual(rows[0]["meta"]["level"], preferred)
            self.assertEqual(rows, ranking(list(reversed(samples)), "照片", stage)[0])
            self.assertEqual([row["id"] for row in rows if row["meta"]["level"] == "L2"],
                             ["KB-code-0001", "KB-code-0002"])


class EvaluationTest(unittest.TestCase):
    def test_sample_totals_compare_recall_precision_and_restricted_misdelivery(self):
        items = [entry(1, "文档"), entry(2, "照片"), entry(3, "相册")]
        samples = [
            {"stage": "implementation", "query": "照片", "expected": ["KB-code-0002", "KB-code-0003"],
             "forbidden": ["KB-code-0001"]},
            {"stage": "verification", "query": "相册", "expected": ["KB-code-0003"]},
        ]
        report = search.evaluate(items, samples, DOMAINS, k=1)
        self.assertEqual(report["samples"], 2)
        self.assertEqual(report["k"], 1)
        baseline, ranked = report["baseline"], report["ranked"]
        self.assertEqual((baseline["missed"], baseline["irrelevant_ratio"], baseline["restricted"]), (3, 1, 1))
        self.assertEqual((ranked["missed"], ranked["irrelevant_ratio"], ranked["restricted"]), (1, 0, 0))
        self.assertAlmostEqual(ranked["recall"], 2 / 3)
        self.assertEqual(ranked["precision"], 1)
        self.assertNotIn("KB-code", str(report))
        self.assertNotIn("照片", str(report))

    def test_no_hits_exclude_unmatched_but_keep_required(self):
        report = search.evaluate([entry(1), entry(2, required=True)], [
            {"stage": "verification", "query": "未找到", "expected": ["KB-code-0002"]},
        ], DOMAINS)
        self.assertEqual(report["ranked"]["delivered"], 1)
        self.assertEqual(report["ranked"]["hits"], 1)

    def test_no_visible_items_do_not_imply_perfect_precision(self):
        report = search.evaluate([], [
            {"stage": "verification", "query": "未找到", "expected": ["KB-code-0002"]},
        ], DOMAINS)
        self.assertIsNone(report["ranked"]["precision"])
        self.assertEqual(report["ranked"]["recall"], 0)

    def test_rejects_invalid_or_contradictory_samples(self):
        sample = {"stage": "implementation", "query": "照片", "expected": ["KB-code-0001"]}
        for data, k in (([], 1), ([sample], 0), ([sample], True), (["bad"], 1),
                        ([{**sample, "expected": "KB-code-0001"}], 1),
                        ([{**sample, "forbidden": ["KB-code-0001"]}], 1)):
            with self.subTest(data=data, k=k), self.assertRaises(ValueError):
                search.evaluate([], data, DOMAINS, k)


if __name__ == "__main__":
    unittest.main()
