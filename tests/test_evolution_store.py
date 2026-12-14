import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from src.core.evolution_store import (
    EvolutionStore,
    EvolutionStoreError,
    StoreCorruption,
    VersionConflict,
)


class EvolutionStoreTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name) / "evolution"
        self.store = EvolutionStore(self.root)

    def test_first_save_creates_version_one(self):
        saved = self.store.save_asset("skill-alpha", {"steps": ["a"]}, expected_version=0)
        self.assertEqual(saved["version"], 1)
        self.assertEqual(self.store.load_asset("skill-alpha")["payload"], {"steps": ["a"]})

    def test_versions_are_immutable_and_monotonic(self):
        self.store.save_asset("skill-alpha", {"v": 1}, expected_version=0)
        self.store.save_asset("skill-alpha", {"v": 2}, expected_version=1)
        versions = self.store.list_versions("skill-alpha")
        self.assertEqual([v["version"] for v in versions], [1, 2])
        self.assertEqual(self.store.load_asset("skill-alpha")["version"], 2)

    def test_immutable_record_cannot_be_replaced(self):
        path = self.root / "snapshots" / "fixed.json"
        self.store._write_immutable(path, b'{"v":1}')
        with self.assertRaises(VersionConflict):
            self.store._write_immutable(path, b'{"v":2}')
        self.assertEqual(path.read_bytes(), b'{"v":1}')

    def test_expected_version_prevents_stale_writer(self):
        self.store.save_asset("skill-alpha", {"v": 1}, expected_version=0)
        with self.assertRaises(VersionConflict):
            self.store.save_asset("skill-alpha", {"v": 2}, expected_version=0)
        self.assertEqual(self.store.load_asset("skill-alpha")["payload"], {"v": 1})

    def test_boolean_is_not_accepted_as_integer_version(self):
        with self.assertRaises(EvolutionStoreError):
            self.store.save_asset("skill-alpha", {"v": 1}, expected_version=True)
        self.assertFalse(self.root.exists())

    def test_invalid_asset_id_is_rejected(self):
        for value in ("../escape", "a/b", "", ".", "..", "a\\b"):
            with self.subTest(value=value), self.assertRaises(EvolutionStoreError):
                self.store.save_asset(value, {}, expected_version=0)

    def test_payload_must_be_json_object(self):
        with self.assertRaises(EvolutionStoreError):
            self.store.save_asset("skill-alpha", ["not", "an", "object"], expected_version=0)

    def test_non_finite_json_value_is_rejected_before_write(self):
        with self.assertRaises(EvolutionStoreError):
            self.store.save_asset("skill-alpha", {"score": float("nan")}, expected_version=0)
        self.assertFalse(self.root.exists())

    def test_load_missing_asset_raises(self):
        with self.assertRaises(FileNotFoundError):
            self.store.load_asset("missing")

    def test_all_persistence_writes_pass_existing_boundary_gate(self):
        with patch("src.core.evolution_store.boundary.can_write", return_value=(False, "blocked")):
            with self.assertRaises(EvolutionStoreError):
                self.store.save_asset("skill-alpha", {"v": 1}, expected_version=0)
        self.assertFalse(self.root.exists())

    def test_snapshot_and_rollback_create_new_monotonic_version(self):
        self.store.save_asset("skill-alpha", {"steps": ["old"]}, expected_version=0)
        snapshot = self.store.create_snapshot("skill-alpha")
        self.store.save_asset("skill-alpha", {"steps": ["new"]}, expected_version=1)
        restored = self.store.rollback_snapshot(snapshot["snapshot_id"], expected_current_version=2)
        self.assertEqual(restored["version"], 3)
        loaded = self.store.load_asset("skill-alpha")
        self.assertEqual(loaded["payload"], {"steps": ["old"]})
        self.assertEqual(loaded["provenance"]["operation"], "rollback")
        self.assertEqual(loaded["provenance"]["restored_from_version"], 1)

    def test_rollback_rejects_stale_expected_version(self):
        self.store.save_asset("skill-alpha", {"v": 1}, expected_version=0)
        snapshot = self.store.create_snapshot("skill-alpha")
        self.store.save_asset("skill-alpha", {"v": 2}, expected_version=1)
        with self.assertRaises(VersionConflict):
            self.store.rollback_snapshot(snapshot["snapshot_id"], expected_current_version=1)
        self.assertEqual(self.store.load_asset("skill-alpha")["payload"], {"v": 2})

    def test_snapshot_id_is_validated(self):
        with self.assertRaises(EvolutionStoreError):
            self.store.rollback_snapshot("../../outside", expected_current_version=0)

    def test_version_payload_tampering_is_detected(self):
        self.store.save_asset("skill-alpha", {"v": 1}, expected_version=0)
        version_file = self.root / "assets" / "skill-alpha" / "versions" / "version-00000001.json"
        record = json.loads(version_file.read_text(encoding="utf-8"))
        record["payload"]["v"] = 9
        version_file.write_text(json.dumps(record), encoding="utf-8")
        with self.assertRaises(StoreCorruption):
            self.store.load_asset("skill-alpha")

    def test_pointer_tampering_is_detected(self):
        self.store.save_asset("skill-alpha", {"v": 1}, expected_version=0)
        pointer = self.root / "assets" / "skill-alpha" / "current.json"
        record = json.loads(pointer.read_text(encoding="utf-8"))
        record["version"] = 2
        pointer.write_text(json.dumps(record), encoding="utf-8")
        with self.assertRaises(StoreCorruption):
            self.store.load_asset("skill-alpha")

    def test_duplicate_json_keys_are_rejected(self):
        self.store.save_asset("skill-alpha", {"v": 1}, expected_version=0)
        pointer = self.root / "assets" / "skill-alpha" / "current.json"
        pointer.write_text(
            '{"schema_version":1,"asset_id":"skill-alpha","version":1,'
            '"version":2,"digest":"bad","updated_at":"now"}',
            encoding="utf-8",
        )
        with self.assertRaises(StoreCorruption):
            self.store.load_asset("skill-alpha")

    def test_orphaned_version_is_not_reused(self):
        self.store.save_asset("skill-alpha", {"v": 1}, expected_version=0)
        orphan = self.root / "assets" / "skill-alpha" / "versions" / "version-00000009.json"
        orphan.parent.mkdir(parents=True, exist_ok=True)
        orphan.write_text("{}", encoding="utf-8")
        saved = self.store.save_asset("skill-alpha", {"v": 2}, expected_version=1)
        self.assertEqual(saved["version"], 10)

    def test_health_check_is_read_only_and_reports_corruption(self):
        self.store.save_asset("skill-alpha", {"v": 1}, expected_version=0)
        before = sorted(str(p.relative_to(self.root)) for p in self.root.rglob("*"))
        self.assertTrue(self.store.health_check()["ok"])
        after = sorted(str(p.relative_to(self.root)) for p in self.root.rglob("*"))
        self.assertEqual(before, after)
        version_file = self.root / "assets" / "skill-alpha" / "versions" / "version-00000001.json"
        version_file.write_text("{", encoding="utf-8")
        report = self.store.health_check()
        self.assertFalse(report["ok"])
        self.assertTrue(report["errors"])


if __name__ == "__main__":
    unittest.main()
