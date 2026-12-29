"""
/*********************************************************************************
 ** Copyright (C), 2019-2029, limao
 ** All rights reserved.
 **
 ** File: - test_kb.py
 ** Description: kb.py 的测试，覆盖初始化、条目与画像检查、来源登记、整理层链接、过时标记和上下文组装。
 ** Version: 1.0
 ** Date: 2026/12/25
 ** Author: limao
 **
 ** ------------------------------- Revision History: ----------------------------
 ** <author> <date> <version> <desc>
 ** ------------------------------------------------------------------------------
 ** limao 2026/12/25 1.0 INIT
 *********************************************************************************/
"""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import kb  # noqa: E402

SOURCES = """# 来源登记

## 接入模式
| 领域 | 名称 | 接入模式 | 负责人 | 说明 |
| :--- | :--- | :--- | :--- | :--- |
| product | 产品 | 共建 | 王五 | |
| domain | 业务 | 聚合 | 李四 | |
| ux | UX | 共建 | 赵六 | |
| ui | UI | 链接 | 赵六 | |

## 来源
| 来源编号 | 领域 | 位置 | 责任人 | 读取方式 | 修订标识 |
| :--- | :--- | :--- | :--- | :--- | :--- |
| SRC-figma-ds | ui | Figma 设计系统 | 赵六 | 导出 | 版本号 |
"""


def entry_text(entry_id, domain, sources, status="active", ownership="project", restricted="none",
               supersedes="none", body="## 结论\n删除时间有两个写入点。\n"):
    lines = ["---", f"id: {entry_id}", f"domain: {domain}", f"ownership: {ownership}", f"status: {status}",
             "confidence: verified", "sources:"]
    lines += [f"  - {ref}" for ref in sources]
    lines += ["applies_when: 回收站条目被恢复时", f"restricted: {restricted}", "confirmed_by: 张三",
              "confirmed_at: 2026-12-25", f"supersedes: {supersedes}", "---", "", body]
    return "\n".join(lines)


class KnowledgeTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.git("init", "-q")
        self.git("config", "user.email", "test@example.com")
        self.git("config", "user.name", "test")
        self.git("config", "core.autocrlf", "false")
        self.write_repo("app/Trash.kt", "class Trash\n")
        self.c1 = self.commit("代码")
        self.kb = kb.Knowledge(self.root, kb.GitOps(self.root))
        self.kb.init()
        self.write_kb("sources.md", SOURCES)
        self.write_kb("profile.md", self.profile("active", self.c1))

    def tearDown(self):
        self.tmp.cleanup()

    def git(self, *args):
        result = subprocess.run(["git", *args], cwd=self.root, capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(result.returncode, 0, result.stderr)
        return result.stdout.strip()

    def commit(self, message):
        self.git("add", "-A")
        self.git("commit", "-q", "-m", message)
        return self.git("rev-parse", "HEAD")

    def write_repo(self, rel, text):
        path = self.root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")

    def write_kb(self, rel, text):
        self.write_repo(f"{kb.KB_DIR}/{rel}", text)

    @staticmethod
    def profile(status, base, version=1):
        return (f"---\nstatus: {status}\nbase_commit: {base}\nprofile_version: {version}\n"
                "confirmed_by: 张三\nconfirmed_at: 2026-12-25\n---\n\n# 项目画像\n技术栈：Kotlin\n")

    def add_entry(self, entry_id, domain, sources, **kwargs):
        rel = f"entries/{domain}/{entry_id}.md"
        self.write_kb(rel, entry_text(entry_id, domain, sources, **kwargs))
        index = self.root / kb.KB_DIR / "index.md"
        index.write_text(index.read_text(encoding="utf-8") + f"- [{entry_id}]({rel})\n", encoding="utf-8")
        return rel

    def assert_error(self, errors, fragment):
        self.assertTrue(any(fragment in error for error in errors), f"没有包含“{fragment}”的错误：{errors}")

    def test_init_creates_skeleton_without_overwriting(self):
        created = self.kb.init()
        self.assertEqual(created, [])
        for rel in ("SCHEMA.md", "index.md", "log.md", "code-map.md", "raw/", "wiki/", "entries/code/"):
            self.assertTrue((self.root / kb.KB_DIR / rel.rstrip("/")).exists(), rel)
        self.assertIn("SRC-figma-ds", (self.root / kb.KB_DIR / "sources.md").read_text(encoding="utf-8"))

    def test_template_needs_modes_decided_for_link_sources(self):
        fresh = Path(tempfile.mkdtemp(dir=self.tmp.name))
        subprocess.run(["git", "init", "-q"], cwd=fresh, check=True)
        knowledge = kb.Knowledge(fresh, kb.GitOps(fresh))
        knowledge.init()
        self.assertEqual(knowledge.check(), [])
        self.assertEqual(knowledge.status()["undecided_modes"], ["product", "domain", "ux", "ui"])

    def test_valid_knowledge_passes_and_writes_index(self):
        self.add_entry("KB-code-0001", "code", [f"app/Trash.kt#L1@{self.c1}"])
        self.assertEqual(self.kb.check(), [])
        index = json.loads((self.root / kb.KB_DIR / "index.json").read_text(encoding="utf-8"))
        self.assertEqual(index["entries"][0]["id"], "KB-code-0001")
        self.assertEqual(index["modes"]["ui"], "链接")

    def test_repo_reference_requires_existing_commit_and_path(self):
        self.add_entry("KB-code-0001", "code", ["app/Trash.kt#L1"])
        self.add_entry("KB-code-0002", "code", [f"app/Missing.kt#L1@{self.c1}"])
        self.add_entry("KB-code-0003", "code", ["app/Trash.kt#L1@abcdef1"])
        errors = self.kb.check()
        self.assert_error(errors, "必须带提交号")
        self.assert_error(errors, "app/Missing.kt 在提交")
        self.assert_error(errors, "提交 abcdef1 在仓库中不存在")

    def test_entry_cannot_rely_on_wiki(self):
        self.write_kb("wiki/overview.md", "# 综述\n")
        index = self.root / kb.KB_DIR / "index.md"
        index.write_text(index.read_text(encoding="utf-8") + "- [综述](wiki/overview.md)\n", encoding="utf-8")
        self.add_entry("KB-architecture-0001", "architecture", ["wiki/overview.md#分层"])
        self.assert_error(self.kb.check(), "依据不能引用整理层")

    def test_business_entry_needs_raw_or_registered_source(self):
        self.add_entry("KB-domain-0001", "domain", [f"app/Trash.kt#L1@{self.c1}"], ownership="business")
        self.write_kb("raw/interview.md", "访谈记录\n")
        self.add_entry("KB-domain-0002", "domain", ["raw/interview.md#第 3 段"], ownership="business")
        self.add_entry("KB-ui-0001", "ui", ["SRC-figma-ds#按钮@v12"], ownership="business")
        self.add_entry("KB-ui-0002", "ui", ["SRC-unknown#按钮@v1"], ownership="business")
        errors = self.kb.check()
        self.assert_error(errors, "KB-domain-0001.md：业务知识至少要引用")
        self.assert_error(errors, "SRC-unknown 没有在 sources.md 登记")
        self.assertFalse(any("KB-domain-0002" in error or "KB-ui-0001" in error for error in errors), errors)

    def test_active_entry_needs_confirmation(self):
        rel = self.add_entry("KB-code-0001", "code", [f"app/Trash.kt#L1@{self.c1}"])
        path = self.root / kb.KB_DIR / rel
        path.write_text(path.read_text(encoding="utf-8").replace("confirmed_by: 张三", "confirmed_by: none"),
                        encoding="utf-8")
        self.assert_error(self.kb.check(), "生效前必须写明确认人")
        path.write_text(path.read_text(encoding="utf-8").replace("status: active", "status: candidate"),
                        encoding="utf-8")
        self.assertEqual(self.kb.check(), [])

    def test_field_values_and_location(self):
        self.add_entry("KB-code-0001", "ux", [f"app/Trash.kt#L1@{self.c1}"])
        self.add_entry("KB-ux-0002", "ux", [f"app/Trash.kt#L1@{self.c1}"], restricted="secret")
        self.write_kb("entries/code/bad.md", "没有元数据\n")
        errors = self.kb.check()
        self.assert_error(errors, "id 中的领域与 domain 不一致")
        self.assert_error(errors, "restricted 应为")
        self.assert_error(errors, "缺少开头的元数据块")

    def test_duplicate_id_and_supersedes(self):
        self.add_entry("KB-code-0001", "code", [f"app/Trash.kt#L1@{self.c1}"])
        self.write_kb("entries/code/dup.md", entry_text("KB-code-0001", "code", [f"app/Trash.kt#L1@{self.c1}"]))
        self.add_entry("KB-code-0002", "code", [f"app/Trash.kt#L1@{self.c1}"], supersedes="KB-code-0001")
        self.add_entry("KB-code-0003", "code", [f"app/Trash.kt#L1@{self.c1}"], supersedes="KB-code-0099")
        errors = self.kb.check()
        self.assert_error(errors, "编号 KB-code-0001 与")
        self.assert_error(errors, "被替代的条目 KB-code-0001 状态应改为 superseded")
        self.assert_error(errors, "KB-code-0099 不存在")

    def test_candidate_may_supersede_active_entry(self):
        self.add_entry("KB-code-0001", "code", [f"app/Trash.kt#L1@{self.c1}"])
        self.add_entry("KB-code-0002", "code", [f"app/Trash.kt#L1@{self.c1}"], status="candidate",
                       supersedes="KB-code-0001")
        errors = self.kb.check()
        self.assertFalse([error for error in errors if "superseded" in error], errors)

    def test_sources_modes(self):
        self.write_kb("sources.md", SOURCES.replace("| ui | UI | 链接 |", "| ui | UI | 外包 |")
                      .replace("| ux | UX | 共建 | 赵六 | |\n", ""))
        errors = self.kb.check()
        self.assert_error(errors, "领域 ux 没有登记接入模式")
        self.assert_error(errors, "领域 ui 的接入模式“外包”")
        self.write_kb("sources.md", SOURCES.replace("| SRC-figma-ds | ui |", "| SRC-figma-ds | product |"))
        self.assert_error(self.kb.check(), "领域 ui 是链接模式，但没有登记来源")

    def test_profile_rules(self):
        self.write_kb("profile.md", self.profile("active", "none", version=0))
        errors = self.kb.check()
        self.assert_error(errors, "必须写明 base_commit")
        self.assert_error(errors, "profile_version")
        self.write_kb("profile.md", self.profile("active", "abcdef1"))
        self.assert_error(self.kb.check(), "base_commit abcdef1 在仓库中不存在")

    def test_pack_checks_confirmation_in_snapshot_even_when_working_profile_is_fixed(self):
        valid = self.profile("active", self.c1)
        for before, after, error in (
            ("profile_version: 1", "profile_version: 0", "profile_version"),
            ("confirmed_by: 张三", "confirmed_by: 无", "confirmed_by"),
            ("confirmed_at: 2026-12-25", "confirmed_at: 2026-02-30", "confirmed_at"),
            ("confirmed_by: 张三", "", "confirmed_by"),
            (self.c1, "abcdef1", "base_commit"),
        ):
            with self.subTest(after=after):
                self.write_kb("profile.md", valid.replace(before, after))
                self.assert_error(self.kb.check(), error)
                pin = self.commit("无效画像")
                self.write_kb("profile.md", valid)
                with self.assertRaisesRegex(ValueError, error):
                    self.kb.pack("REQ-1", "tech-design", pin, ["code"], False, 60000)
                self.assertFalse((self.root / "workspace/REQ-1/context").exists())

    def test_pack_requires_active_snapshot_and_does_not_validate_newer_working_profile(self):
        with self.assertRaisesRegex(ValueError, "缺少项目画像"):
            self.kb.pack("REQ-1", "tech-design", self.c1, ["code"], False, 60000)
        pin = self.commit("生效画像")
        self.write_kb("profile.md", self.profile("candidate", "none", version=0))
        self.assertEqual(self.kb.check(), [])
        candidate = self.commit("待确认画像")
        with self.assertRaisesRegex(ValueError, "未生效"):
            self.kb.pack("REQ-1", "tech-design", candidate, ["code"], False, 60000)
        result = self.kb.pack("REQ-1", "tech-design", pin, ["code"], False, 60000)
        self.assertTrue(result["profile"])
        self.assertEqual(result["knowledge_commit"], pin)

    def test_check_profile_command_requires_active_profile_and_valid_base_without_writing_index(self):
        command = ["--root", str(self.root), "check-profile"]
        self.assertEqual(kb.main(command), 0)
        self.write_kb("profile.md", self.profile("active", "abcdef1"))
        self.assertEqual(kb.main(command), 1)
        self.write_kb("profile.md", self.profile("candidate", "none", version=0))
        self.assertEqual(kb.main(command), 1)
        self.assertFalse((self.kb.kb / "index.json").exists())

    def test_wiki_pages_must_be_indexed_and_links_valid(self):
        self.write_kb("wiki/overview.md", "# 综述\n见 [不存在的页](missing.md) 和 [画像](../profile.md)\n")
        self.add_entry("KB-code-0001", "code", [f"app/Trash.kt#L1@{self.c1}"])
        index = self.root / kb.KB_DIR / "index.md"
        index.write_text(index.read_text(encoding="utf-8").replace("- [KB-code-0001]", "- [x]")
                         .replace("(entries/code/KB-code-0001.md)", "(entries/code/gone.md)"), encoding="utf-8")
        errors = self.kb.check()
        self.assert_error(errors, "没有列出 wiki/overview.md")
        self.assert_error(errors, "没有列出 entries/code/KB-code-0001.md")
        self.assert_error(errors, "链接 missing.md 指向的文件不存在")
        self.assert_error(errors, "链接 entries/code/gone.md 指向的文件不存在")
        self.assertFalse(any("../profile.md" in error for error in errors), errors)

    def test_stale_finds_and_marks_changed_sources(self):
        self.add_entry("KB-code-0001", "code", [f"app/Trash.kt#L1@{self.c1}"])
        self.write_repo("app/Other.kt", "class Other\n")
        self.add_entry("KB-code-0002", "code", [f"app/Trash.kt#L1@{self.c1}"], status="candidate")
        base = self.commit("知识库")
        self.write_repo("app/Trash.kt", "class Trash { val deletedAt = 0 }\n")
        self.commit("改代码")
        result = self.kb.stale(base, mark=False)
        self.assertEqual([item["id"] for item in result["stale"]], ["KB-code-0001"])
        self.kb.stale(base, mark=True)
        text = (self.root / kb.KB_DIR / "entries/code/KB-code-0001.md").read_text(encoding="utf-8")
        self.assertIn("status: stale", text)
        self.assertEqual(self.kb.status()["stale"], ["KB-code-0001"])
        with self.assertRaises(kb.KbError):
            self.kb.stale("abcdef1", mark=False)

    def test_pack_reads_pinned_version_and_filters(self):
        self.add_entry("KB-code-0001", "code", [f"app/Trash.kt#L1@{self.c1}"])
        self.add_entry("KB-code-0002", "code", [f"app/Trash.kt#L1@{self.c1}"], status="candidate")
        self.add_entry("KB-quality-0001", "quality", [f"app/Trash.kt#L1@{self.c1}"], restricted="quality")
        self.add_entry("KB-ux-0001", "ux", [f"app/Trash.kt#L1@{self.c1}"])
        pinned = self.commit("知识库")
        self.write_repo("app/Trash.kt", "class Trash { val deletedAt = 0 }\n")
        self.add_entry("KB-code-0003", "code", [f"app/Trash.kt#L1@{self.c1}"])
        self.commit("之后的修改")

        manifest = self.kb.pack("REQ-1", "tech-design", pinned, ["code", "quality"], False, 60000)
        self.assertEqual([item["id"] for item in manifest["delivered"]], ["KB-code-0001"])
        self.assertEqual(manifest["delivered"][0]["possibly_stale"], ["app/Trash.kt"])
        text = (self.root / "workspace/REQ-1/context/tech-design.md").read_text(encoding="utf-8")
        self.assertIn("技术栈：Kotlin", text)
        self.assertIn("可能过时：app/Trash.kt", text)
        self.assertTrue((self.root / "workspace/REQ-1/context/tech-design.json").is_file())

        manifest = self.kb.pack("REQ-1", "verification", pinned, ["quality"], True, 60000)
        self.assertEqual([item["id"] for item in manifest["delivered"]], ["KB-quality-0001"])

    def test_managed_test_sources_are_private_even_in_unchecked_snapshots(self):
        asset = ".volvra/testing/cases/active.json"
        other = ".volvra/testing/cases/other.json"
        for path in (asset, other):
            self.write_repo(path, "{}")
        version = self.commit("test: 增加项目测试数据\n\n修改点：\n- 添加用例库文件和普通 JSON")
        self.add_entry("KB-code-0001", "code", [f"{other}#L1@{version}"])
        self.add_entry("KB-quality-0001", "quality", [f"{asset}#L1@{version}"], restricted="quality")
        self.assertEqual(self.kb.check(), [])
        index = (self.kb.kb / "index.json").read_text(encoding="utf-8")
        self.assertNotIn(asset, index)
        self.assertIn(other, index)
        self.add_entry("KB-code-0002", "code", [f"{asset}#L1@{version}"], body="受限用例的预期结果")
        self.write_kb("sources.md", SOURCES.replace("Figma 设计系统", asset))
        self.add_entry("KB-ui-0001", "ui", ["SRC-figma-ds#L1@v1"], body="受限样本")
        errors = self.kb.check()
        self.assert_error(errors, "restricted: quality")
        self.assert_error(errors, "SRC-figma-ds 指向测试资产")
        pinned = self.commit("test: 模拟旧知识版本\n\n修改点：\n- 保留未标注质量权限的直接和登记引用")
        public = self.kb.pack("REQ-1", "implementation", pinned, ["quality", "code", "ui"], False, 60000,
                              current_facts=True)
        self.assertEqual([row["id"] for row in public["delivered"]], ["KB-code-0001"])
        self.assertFalse(public["current_facts"]["changed"])
        self.assertNotIn("受限", (self.root / "workspace/REQ-1/context/implementation.md").read_text(encoding="utf-8"))
        qa = self.kb.pack("REQ-1", "verification", pinned, ["quality"], True, 60000)
        self.assertEqual([row["id"] for row in qa["delivered"]], ["KB-quality-0001"])

    def test_pack_lists_omitted_entries_instead_of_truncating(self):
        long_body = "## 结论\n" + "很长的说明。" * 200 + "\n"
        self.add_entry("KB-code-0001", "code", [f"app/Trash.kt#L1@{self.c1}"], body=long_body)
        self.add_entry("KB-code-0002", "code", [f"app/Trash.kt#L1@{self.c1}"])
        pinned = self.commit("知识库")
        manifest = self.kb.pack("REQ-1", "implementation", pinned, ["code"], False, 800)
        self.assertEqual(manifest["omitted"], ["KB-code-0001"])
        self.assertEqual([item["id"] for item in manifest["delivered"]], ["KB-code-0002"])
        text = (self.root / "workspace/REQ-1/context/implementation.md").read_text(encoding="utf-8")
        self.assertIn("## 未投递的条目", text)
        self.assertNotIn("很长的说明", text)

    def test_current_facts_preserve_confirmed_profile_and_bind_code_not_worktree(self):
        original = self.profile("active", self.c1) + "空白工程。设备仅限模拟器。\n"
        self.write_kb("profile.md", original)
        pinned = self.commit("确认基线")
        self.write_repo("gallery/src/SearchView.kt", "class SearchView")
        self.write_repo("app/build.gradle", 'versionName "0.4.0"')
        self.write_repo("workspace/old/secret.py", "no")
        self.write_repo("qa/private/hidden.py", "no")
        code = self.commit("添加搜索")
        self.write_repo("app/build.gradle", 'versionName "9.9.9"')
        result = self.kb.pack("REQ-1", "implementation", pinned, ["code"], False, 60000,
                              code_commit=code, current_facts=True)
        facts = result["current_facts"]
        self.assertEqual((facts["base_commit"], facts["code_commit"]), (self.c1, code))
        self.assertTrue(facts["changed"])
        self.assertEqual(facts["versions"], {"app/build.gradle": "0.4.0"})
        self.assertIsNone(facts["released_commit"])
        text = (self.root / "workspace/REQ-1/context/implementation.md").read_text(encoding="utf-8")
        self.assertIn("gallery/src/SearchView.kt", text)
        self.assertIn("仅限模拟器", text)
        self.assertIn("待核实", text)
        self.assertNotIn("hidden.py", text)
        self.assertNotIn("secret.py", text)
        self.assertNotIn("9.9.9", text)
        self.assertEqual((self.root / kb.KB_DIR / "profile.md").read_text(encoding="utf-8"), original)
        self.assertEqual(result["delivered"], [])
        old = self.kb.pack("REQ-1", "implementation", pinned, ["code"], False, 60000)
        self.assertNotIn("current_facts", old)

    def test_facts_honor_explicit_release_without_treating_knowledge_change_as_code(self):
        self.write_kb("profile.md", self.profile("active", self.c1).replace(
            "profile_version:", f"released_commit: {self.c1}\nprofile_version:"))
        pinned = self.commit("确认已发布版本")
        result = subprocess.check_output([sys.executable, kb.__file__, "--root", str(self.root), "facts",
                                          "--commit", pinned], encoding="utf-8")
        facts = json.loads(result)["current_facts"]
        self.assertFalse(facts["changed"])
        self.assertEqual(facts["released_commit"], self.c1)
        result = self.kb.pack("REQ-1", "implementation", pinned, ["code"], False, 100, current_facts=True)
        self.assertIn("profile/context", result["missing_required"])

    def test_pack_rejects_bad_arguments(self):
        pinned = self.commit("知识库")
        with self.assertRaises(kb.KbError):
            self.kb.pack("../x", "tech-design", pinned, ["code"], False, 1000)
        with self.assertRaises(kb.KbError):
            self.kb.pack("REQ-1", "tech-design", pinned, ["backend"], False, 1000)
        with self.assertRaises(kb.KbError):
            self.kb.pack("REQ-1", "tech-design", "abcdef1", ["code"], False, 1000)

    def test_cli_check_exit_codes(self):
        self.assertEqual(kb.main(["--root", str(self.root), "check"]), 0)
        self.add_entry("KB-code-0001", "code", ["app/Trash.kt"])
        self.assertEqual(kb.main(["--root", str(self.root), "check"]), 1)
        empty = Path(tempfile.mkdtemp(dir=self.tmp.name))
        self.assertEqual(kb.main(["--root", str(empty), "status"]), 2)


if __name__ == "__main__":
    unittest.main()
