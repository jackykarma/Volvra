"""按主责、共享状态和需求依赖检查实现计划。"""
import json
import unittest
from copy import deepcopy
from unittest.mock import patch

import slice_plan


def behavior(key, *refs):
    return dict(id=key, goal="从入口操作并核对结果", owns=list(refs), depends_on=[],
                protects=[], shared=[], verify="用隔离样本回读状态", rollback="关闭入口并恢复原逻辑")


def integration(key, participants, clauses):
    return dict(id=key, slices=participants, clauses=clauses,
                scenario="拖动后切换视频，再释放旧回调", expected="新视频仍停留在首帧")


class SlicePlanTest(unittest.TestCase):
    def setUp(self):
        self.state = dict(revision=2, engineering={"slice_version": 1},
                          entry_clauses=["4.1.1", "4.1.2", "4.1.3"])
        self.first = behavior("S1", "4.1.1", "4.1.2")
        self.second = behavior("S2", "4.1.3")
        self.second["depends_on"] = ["S1"]
        self.link = integration("I1", ["S1", "S2"], ["4.1.1", "4.1.3"])
        self.plan = dict(slices=[self.first, self.second], integrations=[])

    def build(self):
        return slice_plan.build(self.state, self.plan)

    def test_opt_in_and_assertions_come_from_entry(self):
        self.assertTrue(slice_plan.enabled(self.state))
        self.assertFalse(slice_plan.enabled(dict(self.state, engineering={})))
        self.assertFalse(slice_plan.enabled(dict(self.state, entry_clauses=[])))
        self.assertEqual(slice_plan.required_points(self.state, "4.1.1"), {"then"})
        self.state["entry_criteria"] = {"4.1.1": {"blocking": False}, "4.1.2": {"performance": {}}}
        checks = {"then", "forbidden", "boundary", "exception"}
        self.assertEqual(slice_plan.required_points(self.state, "4.1.1"), checks)
        self.assertEqual(slice_plan.required_points(self.state, "4.1.2"), checks | {"performance"})

    def test_one_behavior_can_cover_a_whole_requirement(self):
        self.plan["slices"] = [behavior("S1", *self.state["entry_clauses"])]
        original = deepcopy(self.plan)
        saved = self.build()
        self.assertEqual(json.loads(json.dumps(saved)), dict(original, revision=2))
        self.assertEqual(self.plan, original)
        self.assertEqual(slice_plan.build(self.state, saved), saved)
        self.plan["slices"][0]["owns"].clear()
        self.assertEqual(saved["slices"], original["slices"])

    def test_owner_is_unique_and_cannot_be_replaced_by_regression(self):
        self.first["owns"].remove("4.1.2")
        self.second["protects"] = ["4.1.2"]
        with self.assertRaisesRegex(ValueError, "4.1.2"):
            self.build()
        self.second["owns"].extend(["4.1.1", "4.1.2"])
        self.second["protects"] = []
        with self.assertRaisesRegex(ValueError, "4.1.1"):
            self.build()

    def test_dependency_order_does_not_imply_an_integration(self):
        self.build()
        for refs in (["S2"], ["S1"], ["S3"]):
            with self.subTest(refs=refs), self.assertRaisesRegex(ValueError, "depends_on"):
                with patch.dict(self.first, depends_on=refs):
                    self.build()

    def test_compatibility_step_must_feed_a_following_slice(self):
        step = dict(behavior("S01"), kind="prerequisite")
        self.plan["slices"].insert(0, step)
        with self.assertRaisesRegex(ValueError, "S01"):
            self.build()
        self.first["depends_on"] = ["S01"]
        self.build()
        with patch.dict(step, owns=["4.1.1"]), self.assertRaises(ValueError):
            self.build()
        with patch.dict(step, kind="behavior"), self.assertRaises(ValueError):
            self.build()

    def test_shared_state_requires_every_affected_pair_including_three_way(self):
        self.first["owns"] = ["4.1.1"]
        self.plan["slices"].append(behavior("S3", "4.1.2"))
        for row in self.plan["slices"]:
            row["shared"] = ["播放位置"]
        self.plan["integrations"].append(self.link)
        with self.assertRaisesRegex(ValueError, "S3"):
            self.build()
        self.link["slices"].append("S3")
        self.link["clauses"].append("4.1.2")
        self.build()

    def test_protection_must_check_the_protected_clause(self):
        self.second["protects"] = ["4.1.2"]
        self.plan["integrations"].append(self.link)
        with self.assertRaisesRegex(ValueError, "4.1.2"):
            self.build()
        self.link["clauses"].append("4.1.2")
        self.build()

    def test_dependencies_are_undirected_and_cannot_use_unrelated_clauses(self):
        self.state["slice_dependencies"] = {"4.1.1": ["4.1.2"], "4.1.2": ["4.1.1"]}
        self.build()
        self.state["slice_dependencies"]["4.1.3"] = ["4.1.2"]
        self.plan["integrations"].append(self.link)
        with self.assertRaisesRegex(ValueError, "4.1.2"):
            self.build()
        self.link["clauses"][0] = "4.1.2"
        self.build()

    def test_unknown_dependency_references_require_rechecking_the_matrix(self):
        self.state["slice_dependencies"] = {"4.1.1": ["4.1.9"]}
        with self.assertRaisesRegex(ValueError, "4.1.9"):
            self.build()

    def test_unrelated_owner_cannot_stand_in_for_a_participant(self):
        self.first["owns"] = ["4.1.1"]
        self.plan["slices"].append(behavior("S3", "4.1.2"))
        self.plan["integrations"].append(self.link)
        self.build()
        self.link["clauses"].append("4.1.2")
        with self.assertRaisesRegex(ValueError, "I1"):
            self.build()

    def test_reject_invalid_records(self):
        for raw in (None, [], {}, {"slices": []}, dict(self.plan, revision=True),
                    dict(self.plan, revision=1), dict(self.plan, slices=[]),
                    dict(self.plan, integrations={}), dict(self.plan, slices=[None])):
            with self.subTest(raw=raw), self.assertRaises(ValueError):
                slice_plan.build(self.state, raw)
        for key, value in (("goal", "待补充"), ("goal", "TBD"), ("verify", None), ("rollback", "同上"), ("shared", ["-"]),
                           ("shared", ["进度", "进度"]), ("kind", "database"), ("id", "S1"),
                           ("id", ["S3"]), ("id", "I1"), ("protects", ["4.1.3"]), ("owns", ["4.1.9"]),
                           ("protects", ["4.1.8"]), ("depends_on", ["S1", "S1"]), ("owns", [["4.1.3"]])):
            with self.subTest(key=key, value=value), patch.dict(self.second, {key: value}):
                with self.assertRaises(ValueError):
                    self.build()

    def test_reject_unrelated_or_incomplete_integration(self):
        self.plan["integrations"].append(self.link)
        for key, value in (("slices", ["S1"]), ("slices", ["S1", "S3"]), ("slices", ["S1", "S1"]),
                           ("id", "S1"), ("scenario", "todo"), ("expected", " "),
                           ("clauses", ["4.1.1", "4.1.2"]), ("clauses", ["4.1.1", "4.1.3", "4.1.4"])):
            with self.subTest(key=key, value=value), patch.dict(self.link, {key: value}):
                with self.assertRaises(ValueError):
                    self.build()
        self.plan["integrations"].append(deepcopy(self.link))
        with self.assertRaisesRegex(ValueError, "I1"):
            self.build()
