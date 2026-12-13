"""Unit tests for the portable I2 runtime state-audit helpers."""
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from reports.audit_i2_runtime import (
    _decode_output, _entry, _is_junction, diff_manifests, manifest,
)


class I2RuntimeAuditHelperTests(unittest.TestCase):
    def test_timeout_output_accepts_text_bytes_and_missing_streams(self):
        self.assertEqual(_decode_output("text"), "text")
        self.assertEqual(_decode_output(b"\xff"), "\ufffd")
        self.assertEqual(_decode_output(None), "")

    def test_manifest_hashes_files_and_uses_relative_posix_paths(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            nested = root / "nested"
            nested.mkdir()
            (root / "root.txt").write_text("root", encoding="utf-8")
            (nested / "child.txt").write_text("child", encoding="utf-8")

            result = manifest(root)

            self.assertEqual(list(result), ["nested/child.txt", "root.txt"])
            self.assertEqual(result["root.txt"]["kind"], "file")
            self.assertEqual(len(result["root.txt"]["sha256"]), 64)

    def test_diff_reports_add_remove_content_mtime_and_mode_changes(self):
        before = {
            "kept.txt": {
                "kind": "file", "size": 1, "sha256": "a",
                "mtime_ns": 10, "mode": 0o600,
            },
            "content.txt": {
                "kind": "file", "size": 1, "sha256": "b",
                "mtime_ns": 10, "mode": 0o600,
            },
            "time.txt": {
                "kind": "file", "size": 1, "sha256": "c",
                "mtime_ns": 10, "mode": 0o600,
            },
            "mode.txt": {
                "kind": "file", "size": 1, "sha256": "d",
                "mtime_ns": 10, "mode": 0o600,
            },
            "kind.txt": {
                "kind": "file", "size": 1, "sha256": "e",
                "mtime_ns": 10, "mode": 0o600,
            },
        }
        after = {
            "kept.txt": dict(before["kept.txt"]),
            "content.txt": {
                "kind": "file", "size": 2, "sha256": "changed",
                "mtime_ns": 11, "mode": 0o600,
            },
            "time.txt": {
                "kind": "file", "size": 1, "sha256": "c",
                "mtime_ns": 11, "mode": 0o600,
            },
            "mode.txt": {
                "kind": "file", "size": 1, "sha256": "d",
                "mtime_ns": 10, "mode": 0o644,
            },
            "kind.txt": {
                "kind": "symlink", "size": 1, "sha256": "e",
                "mtime_ns": 10, "mode": 0o600,
            },
            "added.txt": {
                "kind": "file", "size": 1, "sha256": "f",
                "mtime_ns": 10, "mode": 0o600,
            },
        }

        result = diff_manifests(before, after)

        self.assertEqual(result["added"], ["added.txt"])
        self.assertEqual(result["removed"], [])
        self.assertEqual(result["hash_changed"], ["content.txt"])
        self.assertEqual(result["mtime_only_changed"], ["time.txt"])
        self.assertEqual(result["mode_changed"], ["mode.txt"])
        self.assertEqual(result["kind_changed"], ["kind.txt"])

    def test_entry_fails_closed_when_path_is_replaced_before_open(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            inspected = root / "inspected.txt"
            outside = root / "outside.txt"
            inspected.write_text("inside", encoding="utf-8")
            outside.write_text("outside", encoding="utf-8")
            real_open = os.open

            def open_different_file(_path, flags):
                return real_open(outside, flags)

            with patch("reports.audit_i2_runtime.os.open", side_effect=open_different_file):
                with self.assertRaisesRegex(RuntimeError, "File identity changed"):
                    _entry(inspected)

    def test_manifest_rejects_a_linked_inventory_root(self):
        with tempfile.TemporaryDirectory() as temporary:
            base = Path(temporary)
            real_root = base / "real"
            real_root.mkdir()
            (real_root / "inside.txt").write_text("inside", encoding="utf-8")
            linked_root = base / "linked"
            try:
                linked_root.symlink_to(real_root, target_is_directory=True)
            except (OSError, NotImplementedError):
                self.skipTest("directory symlink creation is not available on this host")

            with self.assertRaisesRegex(RuntimeError, "real directory"):
                manifest(linked_root)

    def test_manifest_fails_closed_when_directory_walk_reports_error(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            def failing_walk(path, *, topdown, followlinks, onerror):
                onerror(PermissionError("permission denied"))
                return iter(())

            with patch("reports.audit_i2_runtime.os.walk", side_effect=failing_walk):
                with self.assertRaisesRegex(RuntimeError, "Cannot completely inventory"):
                    manifest(root)

    def test_junction_detection_fails_closed_when_lstat_is_denied(self):
        path = Path("inaccessible-directory")
        with patch.object(Path, "lstat", side_effect=PermissionError("access denied")):
            with self.assertRaisesRegex(RuntimeError, "Cannot determine whether path is a junction"):
                _is_junction(path)

    def test_manifest_does_not_follow_file_symlinks(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary) / "root"
            outside = Path(temporary) / "outside.txt"
            root.mkdir()
            outside.write_text("outside", encoding="utf-8")
            link = root / "link.txt"
            try:
                link.symlink_to(outside)
            except (OSError, NotImplementedError):
                self.skipTest("symlink creation is not available on this host")

            result = manifest(root)

            self.assertEqual(result["link.txt"]["kind"], "symlink")
            self.assertNotEqual(
                result["link.txt"]["sha256"],
                manifest(Path(temporary))["outside.txt"]["sha256"],
            )


if __name__ == "__main__":
    unittest.main()
