"""在临时项目中验证来源同步、受权试读和批量起草。"""

import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import tempfile
import unittest

import kb
import kb_intake


class IntakeTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.knowledge = kb.Knowledge(self.root, kb.GitOps(self.root))
        self.knowledge.init()
        self.base = self.knowledge.kb
        self.parser = argparse.ArgumentParser()
        kb_intake.register(self.parser.add_subparsers(dest="command"))
        self.source = dict(id="SRC-ui", domain="ui", location="figma:controls", owner="设计组",
                           method="MCP", revision="v3", anchor="Button", status="available")
        self.link = dict(modes={"ui": {"mode": "链接", "owner": "设计组"}}, sources=[self.source])

    def call(self, *args, payload=None):
        if payload is not None:
            path = self.root / "test.json"
            path.write_text(json.dumps(payload), encoding="utf-8")
            args = (*args, "--input", str(path))
        return kb_intake.dispatch(self.knowledge, self.parser.parse_args(args))

    def sync(self, **payload):
        return self.call("source-sync", payload=payload)

    def read(self, rel):
        return (self.base / rel).read_text(encoding="utf-8")

    def snapshot(self):
        return {p: p.read_bytes() for p in self.base.rglob("*") if p.is_file()}

    def record(self):
        return kb_intake.source_records(self.read("sources.md"))["SRC-ui"]

    def test_upgrade_preserves_legacy_rows_handwritten_notes_and_replays(self):
        original = self.read("sources.md").partition("| 来源编号")[0]
        (self.base / "sources.md").write_text(
            original + "| 来源编号 | 领域 | 位置 | 责任人 | 读取方式 | 修订标识 | 备注 |\n"
            "| --- | --- | --- | --- | --- | --- | --- |\n"
            "| SRC-old | product | 旧文档 | 李四 | MCP | 页版本 | 特殊约定 |\n\n手写说明\n",
            encoding="utf-8")
        self.sync(**self.link)
        records = kb_intake.source_records(self.read("sources.md"))
        self.assertEqual(records["SRC-old"]["status"], "unknown")
        self.assertEqual(records["SRC-old"]["revision"], "")
        self.assertEqual(records["SRC-ui"]["revision"], "v3")
        self.assertIn("特殊约定", self.read("sources.md"))
        self.assertTrue(self.read("sources.md").endswith("手写说明\n"))
        before = self.snapshot()
        self.sync(**self.link)
        self.assertEqual(self.snapshot(), before)
        for bad in ({"modes": {"ui": {"mode": "共建", "owner": "新人"}}},
                    {"sources": [dict(self.source, owner="新人")]},
                    {"sources": [self.source, self.source]}):
            with self.assertRaises(ValueError):
                self.sync(**bad)
            self.assertEqual(self.snapshot(), before)

    def test_external_changes_compare_and_keep_last_verified_revision_on_failure(self):
        self.sync(**self.link)
        change = self.sync(sources=[dict(self.source, revision="v4")])
        self.assertEqual(change["sources"][0]["previous_revision"], "v3")
        self.assertTrue(change["sources"][0]["changed"])
        for status in ("unavailable", "unlocated", "denied", "revoked"):
            self.sync(sources=[{"id": "SRC-ui", "status": status, "revision": "v5"}])
            self.assertEqual(self.record()["revision"], "v4")
            self.assertEqual(self.record()["status"], status)
            with self.assertRaises(ValueError):
                self.call("source-read", "SRC-ui", "--anchor", "Button", payload=self.source)

    def test_external_read_needs_matching_authorized_host_result(self):
        self.sync(**self.link)
        args = ("source-read", "SRC-ui", "--anchor", "Button")
        for invalid in (None, dict(self.source, anchor="Other"), dict(self.source, id="SRC-other"),
                        dict(self.source, status="denied"), dict(self.source, quote="蓝色"),
                        dict(self.source, quote="蓝" * 201, quote_allowed=True)):
            with self.assertRaises(ValueError):
                self.call(*args, payload=invalid)
        result = self.call(*args, payload=dict(self.source, quote="蓝色", quote_allowed=True))
        self.assertEqual(result["fragment"], "蓝色")
        self.assertNotIn("蓝色", self.read("sources.md"))
        self.assertNotIn("蓝色", self.read("log.md"))

    def test_raw_pins_content_and_rejects_out_of_bounds_and_missing_locations(self):
        original = b"first\nsecond\nthird\n"
        path = self.base / "raw/doc"
        path.write_bytes(original)
        raw = dict(self.source, method="raw", location="raw/doc", anchor="L1-L2")
        del raw["revision"]
        self.sync(sources=[raw])
        args = ("source-read", "SRC-ui", "--anchor")
        self.assertEqual(self.call(*args, "L1-L2")["fragment"], "first\nsecond")
        self.assertEqual(self.record()["revision"], hashlib.sha256(original).hexdigest())
        with self.assertRaises(ValueError):
            self.call(*args, "L4")
        path.write_bytes(b"replacement")
        with self.assertRaises(ValueError):
            self.call(*args, "L1")
        for bad in ("raw/../log.md", "raw/..\\log.md", "raw/C:/foo", "/etc/hosts", "raw//doc"):
            with self.assertRaises(ValueError):
                self.sync(sources=[dict(raw, id="SRC-x", location=bad)])

    def test_git_uses_pinned_object_even_if_working_file_changed(self):
        def git(*args):
            return subprocess.check_output(["git", *args], text=True, cwd=self.root).strip()

        git("init", "-q")
        path = self.root / "rules.md"
        path.write_text("# 示例\n允许恢复\n", encoding="utf-8")
        git("add", "rules.md")
        git("-c", "user.name=test", "-c", "user.email=test@example.org", "commit", "-qm", "fixture")
        revision = git("rev-parse", "HEAD")
        path.write_text("禁止恢复", encoding="utf-8")
        self.sync(sources=[dict(self.source, location="rules.md", method="git", revision=revision, anchor="示例")])
        result = self.call("source-read", "SRC-ui", "--anchor", "L2")
        self.assertEqual(result["fragment"], "允许恢复")
        self.assertEqual(result["revision"], revision)
        self.assertEqual(self.sync(sources=[{"id": "SRC-ui", "anchor": "L5", "revision": revision}])
                         ["sources"][0]["status"], "unlocated")

    def ingest(self, *entries, questions=None):
        return self.call("intake", payload={"entries": entries, "questions": questions or []})

    def test_link_candidate_keeps_only_pinned_reference_and_permitted_quote(self):
        self.sync(**self.link)
        item = dict(id="KB-ui-0001", applies_when="创建主按钮", sources=["SRC-ui#Button@v3"])
        host = dict(self.source, quote="使用品牌色", quote_allowed=True)
        for bad in (dict(item, conclusion="用户一定喜欢蓝色"), dict(item, status="active"),
                    dict(item, sources=["SRC-ui#Button@v1"]), dict(item, sources=["SRC-ui#Other@v3"]),
                    dict(item, evidence=[dict(host, quote_allowed=False)])):
            before = self.snapshot()
            with self.assertRaises(ValueError):
                self.ingest(bad)
            self.assertEqual(self.snapshot(), before)
        self.ingest(dict(item, evidence=[host], level="L2", modules=["Design"], required=True))
        text = self.read("entries/ui/KB-ui-0001.md")
        meta, body = kb.parse_front_matter(text)
        self.assertEqual(meta["status"], "candidate")
        self.assertEqual(meta["reference"], "true")
        self.assertEqual(meta["confirmed_by"], "none")
        self.assertEqual(meta["modules"], ["Design"])
        self.assertEqual(meta["required"], "true")
        self.assertIn("使用品牌色", body)
        self.assertNotIn("使用品牌色", self.read("index.md") + self.read("log.md") + self.read("sources.md"))
        self.assertEqual(self.knowledge.check(), [])

    def test_aggregate_preserves_conflicting_observations_and_records_gaps_without_facts(self):
        self.sync(modes={"domain": {"mode": "聚合", "owner": "李四"}})
        for name, text in (("A", "允许恢复"), ("B", "禁止恢复")):
            (self.base / f"raw/{name}").write_text(text, encoding="utf-8")
        item = dict(id="KB-domain-0001", applies_when="跨账号恢复", sources=["raw/A#L1", "raw/B#L1"],
                    conclusion="两个版本对跨账号恢复的约束不一致", positive="原账号可恢复",
                    negative="无权账号必须拒绝", verification="复核访谈记录并交业务方裁定",
                    evidence=[dict(source="raw/A#L1", observed_at="2026-10-01", quote="允许恢复", quote_allowed=True),
                              dict(source="raw/B#L1", observed_at="2026-10-02", observation="接口禁止恢复")])
        missing = dict(id="KB-domain-0002", question="换账号后恢复吗？", owner="李四")
        result = self.ingest(item, missing)
        self.assertEqual(result["created"], [item["id"]])
        text = self.read("entries/domain/KB-domain-0001.md")
        for word in ("允许恢复", "禁止恢复", "2026-10-01", "2026-10-02", "ownership: business"):
            self.assertIn(word, text)
        self.assertIn("换账号后恢复吗？", self.read("wiki/open-questions.md"))
        self.assertIn("KB-domain-0001", self.read("wiki/domain.md"))
        self.assertIn("KB-domain-0001", self.read("index.md"))
        self.assertNotIn("KB-domain-0002", self.read("index.md"))
        before = self.snapshot()
        self.ingest(item, missing)
        self.assertEqual(self.snapshot(), before)
        with self.assertRaises(ValueError):
            self.ingest(dict(item, conclusion="无条件允许"))
        self.assertEqual(self.snapshot(), before)

    def test_co_creation_rejects_misquotation_and_unsupported_confirmation(self):
        self.sync(modes={"product": {"mode": "共建", "owner": "产品组"}})
        (self.base / "raw/a").write_text("在原设备可恢复", encoding="utf-8")
        evidence = dict(source="raw/a#L1", quote="可恢复", quote_allowed=True)
        item = dict(id="KB-product-0001", applies_when="跨设备恢复", sources=["raw/a#L1"],
                    conclusion="换设备可能不能恢复", inference="只验证了原设备", verification="补跨设备测试",
                    evidence=[evidence])
        for bad in (dict(item, evidence=[dict(evidence, quote="允许全部恢复")]),
                    dict(item, confidence="verified"), dict(item, confirmed_by="产品组"),
                    dict(item, sources=["raw/../log.md#L1"]), dict(item, applies_when="x\nstatus: active")):
            with self.assertRaises(ValueError):
                self.ingest(bad)
        self.ingest(item)
        self.assertIn("confidence: inferred", self.read("entries/product/KB-product-0001.md"))

    def test_bad_batch_rolls_back_on_check_and_preserves_index_and_questions(self):
        self.assertEqual(self.knowledge.check(), [])
        (self.base / "raw/a").write_text("线索", encoding="utf-8")
        before = self.snapshot()
        item = dict(id="KB-code-0001", applies_when="恢复", sources=["raw/a#L1"],
                    conclusion="存在恢复接口", verification="检查样例")
        with self.assertRaisesRegex(ValueError, "supersedes"):
            self.ingest(item, dict(item, id="KB-code-0002", supersedes="KB-code-0009"),
                        questions=[dict(domain="ux", owner="赵六", question="怎样提示？")])
        self.assertEqual(self.snapshot(), before)

    def test_capture_accepts_complete_candidate_only_from_project_and_preserves_restriction(self):
        folder = self.root / "workspace/REQ-1"
        path = folder / "knowledge/candidates.md"
        path.parent.mkdir(parents=True)
        (folder / "report.md").write_text("# 复盘\n仅质量可见", encoding="utf-8")
        sample = """# 经验回流
~~~markdown
---
id: KB-quality-0001
domain: quality
ownership: project
status: candidate
confidence: unknown
sources:
  - workspace/REQ-1/report.md#复盘
applies_when: 样本检查
restricted: quality
confirmed_by: none
confirmed_at: none
supersedes: none
---
## 结论
仅质量可见
## 例外与反例
需按版本核实
## 怎样核实
复核报告
~~~
""".replace("~~~", chr(96) * 3)
        for bad in (sample.replace("candidate", "active"), sample.replace("none", "张三"), sample[:-3],
                    sample.replace("KB-quality-0001", "../../out"), sample.replace("status:", "status: active\nstatus:")):
            path.write_text(bad, encoding="utf-8")
            with self.assertRaises(ValueError):
                self.call("intake", "--candidates", str(path))
        path.write_text(sample, encoding="utf-8")
        result = self.call("intake", "--candidates", str(path))
        self.assertEqual(result["created"], ["KB-quality-0001"])
        self.assertIn("restricted: quality", self.read("entries/quality/KB-quality-0001.md"))
        self.assertNotIn("仅质量可见", self.read("index.md") + self.read("wiki/quality.md"))
        self.assertEqual(self.call("intake", "--candidates", str(path))["created"], [])
        with self.assertRaises(ValueError):
            self.call("intake", "--candidates", str(self.base / "log.md"))

    def test_atomic_sync_builds_reference_and_revision_replacement_only_as_candidates(self):
        first = dict(self.source, reference_id="KB-ui-0001", applies_when="创建主按钮")
        before = self.snapshot()
        with self.assertRaises(ValueError):
            self.sync(modes=self.link["modes"], sources=[dict(first, supersedes="KB-ui-0009")])
        self.assertEqual(self.snapshot(), before)
        result = self.sync(modes=self.link["modes"], sources=[first])
        self.assertEqual(result["created"], ["KB-ui-0001"])
        meta, _ = kb.parse_front_matter(self.read("entries/ui/KB-ui-0001.md"))
        self.assertEqual(meta["status"], "candidate")
        self.assertEqual(meta["ownership"], "business")
        self.assertEqual(meta["sources"], ["SRC-ui#Button@v3"])
        before = self.snapshot()
        self.assertEqual(self.sync(sources=[first])["created"], [])
        self.assertEqual(self.snapshot(), before)
        next_ref = dict(first, reference_id="KB-ui-0002", supersedes="KB-ui-0001",
                        revision="v4", quote="新版本", quote_allowed=True)
        self.sync(sources=[next_ref])
        meta, body = kb.parse_front_matter(self.read("entries/ui/KB-ui-0002.md"))
        self.assertEqual(meta["status"], "candidate")
        self.assertEqual(meta["sources"], ["SRC-ui#Button@v4"])
        self.assertIn("新版本", body)
        self.assertIn("SRC-ui#Button@v3", self.read("entries/ui/KB-ui-0001.md"))

    def test_no_implicit_reauthorization_or_link_on_unknown_revision(self):
        self.sync(**self.link)
        self.sync(sources=[dict(id="SRC-ui", status="revoked")])
        self.sync(sources=[dict(id="SRC-ui")])
        self.assertEqual(self.record()["status"], "revoked")
        with self.assertRaises(ValueError):
            self.sync(sources=[dict(id="SRC-ui", status="available", revision="v5", anchor="Foo")])
        self.sync(sources=[dict(self.source, revision="latest")])
        self.assertNotEqual(self.record()["status"], "available")
        with self.assertRaises(ValueError):
            self.sync(sources=[dict(self.source, revision="", reference_id="KB-ui-0003", applies_when="创建按钮")])

    def test_sync_never_silently_replaces_an_immutable_snapshot(self):
        path = self.base / "raw/a"
        path.write_text("first", encoding="utf-8")
        source = dict(id="SRC-x", owner="李四", domain="product", method="raw", location="raw/a", anchor="L1")
        self.sync(sources=[source])
        before = self.snapshot()
        path.write_text("changed", encoding="utf-8")
        with self.assertRaises(ValueError):
            self.sync(sources=[source])
        self.assertEqual(before[self.base / "sources.md"], (self.base / "sources.md").read_bytes())

    def test_duplicate_permission_fields_and_concurrent_writer_fail_without_writes(self):
        path = self.root / "duplicate.json"
        path.write_text('{"sources": [{"id":"SRC-ui","quote_allowed":false,"quote_allowed":true}]}',
                        encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "重复"):
            self.call("source-sync", "--input", str(path))
        (self.base / ".write.lock").touch()
        before = self.snapshot()
        with self.assertRaisesRegex(ValueError, "正在写入|write.lock"):
            self.sync(**self.link)
        self.assertEqual(before, self.snapshot())

    def test_registered_aggregate_can_reference_prior_verified_anchor_without_quoting(self):
        self.sync(modes={"product": {"mode": "聚合", "owner": "产品组"}},
                  sources=[dict(self.source, domain="product")])
        ref = "SRC-ui#Button@v3"
        item = dict(id="KB-product-0001", sources=[ref], applies_when="创建主按钮",
                    evidence=[dict(source=ref, observation="页面按钮使用品牌色")],
                    conclusion="页面已有标题按钮", verification="对照设计系统")
        self.ingest(item)
        self.assertIn("页面按钮使用品牌色", self.read("entries/product/KB-product-0001.md"))

    def test_malformed_reserved_ids_dates_and_paths_do_not_write(self):
        (self.base / "raw/a").write_text("样例", encoding="utf-8")
        before = self.snapshot()
        item = dict(id="KB-code-0001", sources=["raw/a#L1"], applies_when="编译", conclusion="代码中有样例",
                    verification="看样例")
        for invalid in (dict(item, id="KB-../../evil-1234"), dict(item, review_on="2026-02-29"),
                        dict(item, required="yes"), dict(item, sources=["wiki/a#L1"]),
                        dict(item, sources=["raw//a#L1"]), dict(item, aliases=[None])):
            with self.assertRaises(ValueError):
                self.ingest(invalid)
            self.assertEqual(before, self.snapshot())
