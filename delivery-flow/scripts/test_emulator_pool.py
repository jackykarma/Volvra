"""只在临时目录用 ADB 替身验证，不接触宿主机的设备或快照。"""
from contextlib import redirect_stderr, redirect_stdout
import hashlib
import unittest
from io import StringIO
from unittest.mock import patch

import android_device
import android_ui
import device_leases
import capture_pool as pool
import emulator_pool as emu
import qa_evidence
from test_flow import FlowCase, flow

A, B = "emulator-5554", "emulator-5556"


class HostMemoryTest(unittest.TestCase):
    def test_windows_memory_fields_distinguish_physical_and_commit_headroom(self):
        def sample(ptr):
            data = ptr._obj
            self.assertEqual(data[0], 64)
            data[2], data[4] = 2561 << 20, 3 << 20
            return 1

        with patch("ctypes.windll", create=True) as windows, patch.object(pool.sys, "platform", "win32"):
            windows.kernel32.GlobalMemoryStatusEx.side_effect = sample
            self.assertEqual(pool._memory_mib(), (2561, 3))
            windows.kernel32.GlobalMemoryStatusEx.side_effect = OSError()
            self.assertEqual(pool._memory_mib(), (None, None))


class EmulatorPoolTest(FlowCase):
    def setUp(self):
        super().setUp()
        self.file = self.req / "flow/capture.json"
        self.config = {"devices": "emulator", "serials": [A, B]}
        flow.write_json(self.file, self.config)
        self.names = {A: "Dedicated", B: "Other"}
        self.ops = []
        for mock in (patch("device_leases.tempfile.gettempdir", return_value=str(self.root)),
                     patch.object(pool, "budget", return_value={"workers": 4, "host_workers": 4}),
                     patch.object(device_leases, "REGISTRY", self.root / "registry.json"),
                     patch("project_tools.find_external", return_value="fake"),
                     patch.object(android_device, "run_adb", self.adb)):
            mock.start()
            self.addCleanup(mock.stop)

    def adb(self, adb, *args):
        if args == ("devices",):
            return f"{A} device\n{B} device\n".encode()
        if args == ("get-state",):
            return b"device"
        if args == ("emu", "avd", "name"):
            return (self.names[adb[-1]] + "\r\nOK\r\n").encode()
        if args[:3] == ("emu", "avd", "snapshot"):
            self.ops.append(args[3:])
            return b"OK\n"
        if "dumpsys" in args:
            return b" mCurrentFocus=orgWindow{abc org.test/Main}"
        return b"1"

    def device(self, serial="auto"):
        return {"device": android_ui.Device(self.root, serial, "org.test")}

    def worker(self, serial="auto", req=None):
        return pool.workers(self.root, req or self.req, self.config, "TC-01", self.device(serial))

    def change(self, action, **options):
        return emu.update(self.file, action, A, "Dedicated", **options)

    def test_both_lease_locations_exclude_capture_and_registry_updates(self):
        key = hashlib.sha256(A.encode()).hexdigest()
        for folder in ("volvra-device-locks", "locks"):
            with self.subTest(folder=folder), pool.lock(self.root / folder / key):
                with self.assertRaises(pool.Busy), self.worker(A):
                    self.fail("已有租约不能重复分配设备")
                with self.assertRaises(pool.Busy):
                    self.change("bind", purpose="检查设备互斥")
                self.assertFalse(device_leases.REGISTRY.exists())
        self.change("bind", purpose="租约已释放")
        with self.worker(A):
            self.assertEqual(self.ops, [])

    def test_preflight_reads_no_device_and_reserves_no_avd(self):
        args = ["preflight", "--resources", str(self.file), "--android", A, "--avd", "Dedicated"]
        with patch.object(android_device, "run_adb") as adb, patch.object(pool, "_memory_mib") as memory:
            memory.return_value = (8192, 5119)
            with redirect_stderr(StringIO()) as error:
                self.assertEqual(emu.main(args), 1)
            self.assertIn("5119 MiB", error.getvalue())
            with redirect_stdout(StringIO()) as result:
                self.assertEqual(emu.main(args + ["--memory-mib", "3072"]), 0)
            self.assertIn('"required_mib": 4096', result.getvalue())
            memory.return_value = (None, None)
            with self.assertRaisesRegex(ValueError, "无法读取"):
                emu.preflight(self.file, A, "Dedicated", 4096)
            self.assertFalse(device_leases.REGISTRY.exists())
            adb.assert_not_called()

    def test_preflight_obeys_scope_limit_and_hold(self):
        self.change("bind", purpose="重启前登记")
        with patch.object(pool, "_memory_mib", return_value=(5120, None)):
            self.assertTrue(emu.preflight(self.file, A, "Dedicated", 4096)["registered"])
            with self.assertRaisesRegex(ValueError, "白名单"):
                emu.preflight(self.file, "emulator-5558", "Third", 4096)
            with self.assertRaisesRegex(ValueError, "名额"):
                emu.preflight(self.file, B, "Other", 4096)
            self.change("hold", reason="保留旧库")
            with self.assertRaisesRegex(ValueError, "现场"):
                emu.preflight(self.file, A, "Dedicated", 4096)

    def test_second_device_needs_isolation_and_whitelist(self):
        with self.worker(A):
            with self.assertRaises(pool.Busy), self.worker(B, self.req / "another"):
                self.fail("超出默认名额")
        for overrides in [dict(emulator_limit=True), dict(emulator_limit=3), dict(emulator_limit=2),
                          dict(emulator_limit=2, serials=[A, A], parallel_reason="不同环境")]:
            flow.write_json(self.file, dict(self.config, **overrides))
            with self.assertRaises(ValueError):
                pool.load(self.file)
        flow.write_json(self.file, dict(self.config, emulator_limit=2, parallel_reason="清洁和升级并行"))
        self.config = pool.load(self.file)
        with self.worker(A), self.worker(B):
            with self.assertRaises(pool.Busy), self.worker(B):
                self.fail("设备应独占")

    def test_register_hold_resume_and_release(self):
        self.change("bind", purpose="首次授权")
        with self.worker(A):
            with self.assertRaises(pool.Busy):
                self.change("restore", snapshot="empty", idle=True)
        for serial, req in [(A, self.req / "other"), (B, self.req)]:
            with self.assertRaises(pool.Busy), self.worker(serial, req):
                self.fail("不得借用或绕开本需求登记的 AVD")
        self.change("hold", reason="BUG-2 等待核验")
        with self.assertRaises(pool.Busy), self.worker():
            self.fail("保留现场")
        for op in ("release", "save", "restore"):
            with self.assertRaisesRegex(ValueError, "保留"):
                self.change(op, idle=True, snapshot="empty")
        self.change("resume", reason="BUG-2 已核验")
        self.change("release", idle=True)
        with self.worker(A, self.req / "other"):
            self.assertEqual(self.ops, [])

    def test_rebind_reuses_own_snapshots_and_keeps_other_inventory(self):
        self.change("bind", purpose="首次授权")
        original = self.change("save", snapshot="empty", idle=True)
        self.change("release", idle=True)
        other = self.root / "workspace/other/flow/capture.json"
        flow.write_json(other, self.config)
        row = emu.update(other, "bind", A, "Dedicated", purpose="编辑")
        self.assertFalse(row["snapshots"])
        with self.assertRaisesRegex(ValueError, "快照"):
            emu.update(other, "restore", A, "Dedicated", idle=True, snapshot="empty")
        emu.update(other, "release", A, "Dedicated", idle=True)
        rebound = self.change("bind", purpose="复验")
        self.assertEqual(rebound["snapshots"], original["snapshots"])
        with self.assertRaisesRegex(ValueError, "已有"):
            self.change("save", snapshot="empty", idle=True)
        self.assertEqual(len(self.ops), 1)

    def test_held_avd_cannot_be_reused_at_another_port(self):
        self.change("bind", purpose="首次授权")
        self.change("hold", reason="BUG-2 待复验")
        other = self.root / "other-tree/workspace/another-request"
        with self.worker(B, other):
            self.assertEqual(self.names[B], "Other")
        self.names[A], self.names[B] = self.names[B], self.names[A]
        with self.assertRaises(ValueError), self.worker(B, other):
            self.fail("换端口后仍是同一台保留现场的 AVD")
        self.assertTrue(device_leases.read_registry()[A]["hold"])

    def test_probe_without_resources_cannot_access_held_device(self):
        self.change("bind", purpose="首次授权")
        self.change("hold", reason="BUG-2 待复验")
        args = ["--root", str(self.root), "--android", A, "--package", "org.test"]
        with patch.object(qa_evidence, "probe_capture", return_value={}) as probe, redirect_stdout(StringIO()):
            result = qa_evidence.main(args)
        probe.assert_not_called()
        self.assertNotEqual(result, 0)

    def test_inspect_without_resources_cannot_access_held_device(self):
        self.change("bind", purpose="首次授权")
        self.change("hold", reason="BUG-2 待复验")
        args = ["android_ui.py", "--root", str(self.root), "--android", A, "--package", "org.test", "--inspect"]
        with patch("sys.argv", args), patch.object(android_ui.Device, "tree", return_value=[]) as tree, \
                redirect_stdout(StringIO()):
            result = android_ui.main()
        tree.assert_not_called()
        self.assertNotEqual(result, 0)

    def test_unconfirmed_snapshot_keeps_device_on_hold(self):
        self.change("bind", purpose="首次授权")
        self.change("save", snapshot="empty", idle=True)

        def interrupted(adb, *args):
            if args[:3] != ("emu", "avd", "snapshot"):
                return self.adb(adb, *args)
            if args[3] == "load":
                raise ValueError("ADB 超时")
            return b"KO: snapshot failed\n"

        for action, snapshot in [("restore", "empty"), ("save", "upgrade")]:
            with self.subTest(action=action):
                with patch.object(android_device, "run_adb", interrupted), self.assertRaises(ValueError):
                    self.change(action, snapshot=snapshot, idle=True)
                self.assertTrue(device_leases.read_registry()[A].get("hold"))
                with self.assertRaises(ValueError), self.worker(A):
                    self.fail("快照状态待核验，不能继续采集")
                self.change("resume", reason="已核实模拟器状态与现场")
        self.assertNotIn("upgrade", device_leases.read_registry()[A]["snapshots"])

    def test_explicit_lane_excludes_other_worktrees(self):
        other = self.root / "other-tree"
        req = other / "workspace/another-request"
        config = {"cases": {"TC-01": {"lane": "shared-db"}, "TC-02": {"lane": "isolated-db"}}}
        with pool.workers(self.root, self.req, config, "TC-01", {}):
            with self.assertRaises(pool.Busy), pool.workers(other, req, config, "TC-01", {}):
                self.fail("不同工作树不能并发写同一个测试库")
            with pool.workers(other, req, config, "TC-02", {}):
                pass
        with pool.workers(other, req, config, "TC-01", {}):
            pass

    def test_snapshot_identity_and_interrupted_records(self):
        self.change("bind", purpose="首次授权")
        with self.assertRaisesRegex(ValueError, "空闲"):
            self.change("save", snapshot="empty")
        self.change("save", snapshot="empty", idle=True)
        with self.assertRaisesRegex(ValueError, "已有"):
            self.change("save", snapshot="empty", idle=True)
        with self.assertRaisesRegex(ValueError, "快照"):
            self.change("restore", snapshot="upgrade", idle=True)
        self.change("restore", snapshot="empty", idle=True)
        self.assertEqual(self.ops[0][1], self.ops[1][1])
        self.assertEqual([v[0] for v in self.ops], ["save", "load"])
        self.names[A] = "SomeoneElse"
        with self.assertRaisesRegex(ValueError, "名称"):
            self.change("restore", snapshot="empty", idle=True)
        self.names[A] = "Dedicated"
        flow.write_json(self.req / "flow/state.json", {"evidence": {"runs": {}}})
        (self.req / "quality/evidence/r0/build-xxx/TC-01/run-001").mkdir(parents=True)
        with self.assertRaisesRegex(ValueError, "中断"):
            self.change("restore", snapshot="empty", idle=True)
        self.assertEqual(len(self.ops), 2)

    def test_scope_is_checked_before_calling_adb(self):
        for config in [{"devices": "physical", "serials": [A]}, {}, {"serials": [B]}]:
            flow.write_json(self.file, config)
            with patch.object(android_device, "run_adb") as adb, self.assertRaises(ValueError):
                self.change("bind", purpose="授权")
            adb.assert_not_called()
        self.assertFalse(device_leases.REGISTRY.exists())
