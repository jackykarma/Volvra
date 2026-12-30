"""在任意宿主模拟受限令牌和目录权限失败，确保不会污染项目或吞掉执行错误。"""
import stat
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import case_store
import evidence_files


class WorkingDirectoryTest(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.restricted = self.enterContext(patch.object(evidence_files, "restricted_windows", return_value=True))

    def test_normal_process_keeps_standard_private_directory(self):
        self.restricted.return_value = False
        with patch.object(tempfile, "TemporaryDirectory", wraps=tempfile.TemporaryDirectory) as standard:
            with evidence_files.temporary_directory(self.root) as tmp:
                self.assertEqual(tmp.parent, self.root)
            standard.assert_called_once()
            self.assertFalse(tmp.exists())

    def test_only_refused_private_acl_uses_inheritance_and_no_retry_on_body_error(self):
        modes = []
        mkdir = Path.mkdir

        def restricted(path, mode=0o777, **kwargs):
            modes.append(mode)
            if mode == 0o700:
                raise PermissionError("private ACL")
            mkdir(path, mode, **kwargs)

        with patch.object(Path, "mkdir", restricted):
            with self.assertRaisesRegex(PermissionError, "body"):
                with evidence_files.temporary_directory(fallback=self.root) as tmp:
                    self.assertEqual(tmp.parent, self.root)
                    (tmp / "object").write_bytes(b"temporary")
                    (tmp / "object").chmod(stat.S_IREAD)
                    raise PermissionError("body")
        self.assertEqual(modes, [0o700, 0o777])
        self.assertFalse(tmp.exists())

    def test_collision_never_adopts_or_removes_existing_directory(self):
        original = self.root / "volvra-existing"
        original.mkdir()
        (original / "keep").touch()
        with patch("evidence_files.secrets.token_hex", return_value="existing"), self.assertRaises(FileExistsError):
            with evidence_files.temporary_directory(self.root):
                self.fail("collision")
        self.assertTrue((original / "keep").exists())

    def test_cache_keeps_existing_file_when_directory_or_replace_fails(self):
        target = self.root / "cases.json"
        target.write_bytes(b"original")
        for method in ("mkdir", "replace"):
            with self.subTest(method=method), patch.object(Path, method, side_effect=PermissionError), \
                    self.assertRaises(PermissionError):
                case_store.write_cache(target, {"cases": []})
            self.assertEqual(target.read_bytes(), b"original")
            self.assertEqual(list(self.root.iterdir()), [target])
