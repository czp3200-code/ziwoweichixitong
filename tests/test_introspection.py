"""I1-T01 .. I1-T10: contract, mapping, freshness, and failure isolation."""
import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

from src.core import introspection


NOW = datetime(2026, 12, 12, 0, 0, tzinfo=timezone.utc)


def fresh_snapshot():
    return {
        "time": (NOW - timedelta(seconds=10)).isoformat(),
        "beats": 7,
        "alive": True,
        "boundary": {"present": ["disk", "memory"], "missing": []},
        "metabolism": {"resources": {
            "disk_free_gb": 12.5, "mem_available_mb": 2048.0, "hungry": False,
        }},
        "drives": {
            "survival": {"level": 1.0},
            "curiosity": {"level": 0.8},
            "connection": {"level": 0.9},
        },
        "needs": [],
        "pacemaker": {"interval_seconds": 30, "load": "normal", "action": "cycle"},
        "dependencies": {"solo": False},
        "anchors_ok": True,
    }


class IntrospectionContractTests(unittest.TestCase):
    def test_i1_t01_schema_and_immutable_record(self):
        records = introspection.collect_observations(fresh_snapshot(), now=NOW)
        item = records[0]
        self.assertEqual(item.schema_version, "1.0")
        self.assertEqual(item.status, "ok")
        self.assertEqual(item.source, "loop.snapshot")
        self.assertTrue(item.observation_id)
        self.assertEqual(item.evidence_ref, "provided.snapshot")
        with self.assertRaises((AttributeError, TypeError)):
            item.status = "error"

    def test_i1_t02_frozen_field_mapping(self):
        records = introspection.collect_observations(fresh_snapshot(), now=NOW)
        by_key = {item.key: item for item in records}
        self.assertEqual(len(records), len(introspection.FIELD_MAP))
        self.assertEqual(by_key["system.beats"].value, 7)
        self.assertEqual(by_key["metabolism.disk_free_gb"].value, 12.5)
        self.assertEqual(by_key["drives.curiosity.level"].value, 0.8)
        self.assertEqual(by_key["pacemaker.action"].value, "cycle")
        self.assertTrue(all(item.status == "ok" for item in records))

    def test_i1_t03_missing_snapshot_is_explicit(self):
        with patch.object(introspection, "load_json", return_value=None):
            records = introspection.collect_observations(now=NOW)
        self.assertTrue(records)
        self.assertTrue(all(item.status == "missing" for item in records))
        self.assertTrue(all(item.value is None for item in records))
        self.assertTrue(all(item.evidence_ref == "state/snapshot.json" for item in records))

    def test_i1_t04_missing_field_never_defaults_to_zero(self):
        snapshot = fresh_snapshot()
        del snapshot["metabolism"]["resources"]["mem_available_mb"]
        records = introspection.collect_observations(snapshot, now=NOW)
        item = next(x for x in records if x.key == "metabolism.mem_available_mb")
        self.assertEqual(item.status, "missing")
        self.assertIsNone(item.value)

    def test_i1_t05_expired_snapshot_is_stale(self):
        snapshot = fresh_snapshot()
        snapshot["time"] = (NOW - timedelta(minutes=6)).isoformat()
        records = introspection.collect_observations(snapshot, now=NOW)
        self.assertTrue(all(item.status == "stale" for item in records))
        self.assertIn("older than", records[0].error)

    def test_i1_t06_invalid_source_timestamp_is_stale(self):
        snapshot = fresh_snapshot()
        snapshot["time"] = "not-a-timestamp"
        records = introspection.collect_observations(snapshot, now=NOW)
        self.assertTrue(all(item.status == "stale" for item in records))
        self.assertIn("missing or invalid", records[0].error)

    def test_i1_t07_values_are_detached_from_source(self):
        snapshot = fresh_snapshot()
        records = introspection.collect_observations(snapshot, now=NOW)
        present = next(x for x in records if x.key == "boundary.present")
        snapshot["boundary"]["present"].append("mutated-after-collection")
        self.assertNotIn("mutated-after-collection", present.value)

    def test_i1_t08_read_failure_is_captured_without_raising(self):
        with patch.object(introspection, "load_json", side_effect=OSError("denied")):
            records = introspection.collect_observations(now=NOW)
        self.assertTrue(all(item.status == "error" for item in records))
        self.assertTrue(all("OSError" in item.error for item in records))

    def test_i1_t09_nested_observation_values_are_immutable(self):
        records = introspection.collect_observations(fresh_snapshot(), now=NOW)
        present = next(x for x in records if x.key == "boundary.present")
        with self.assertRaises(AttributeError):
            present.value.append("forbidden")
        needs = next(x for x in records if x.key == "needs")
        self.assertIsInstance(needs.value, tuple)

    def test_i1_t10_serialization_returns_plain_detached_containers(self):
        snapshot = fresh_snapshot()
        values = introspection.observations_as_dicts(snapshot)
        present = next(x for x in values if x["key"] == "boundary.present")
        self.assertIsInstance(present["value"], list)
        present["value"].append("serializer-copy")
        self.assertNotIn("serializer-copy", snapshot["boundary"]["present"])

    def test_i1_t11_naive_injected_now_is_interpreted_as_utc(self):
        snapshot = fresh_snapshot()
        naive_now = datetime(2026, 12, 12, 0, 0)
        records = introspection.collect_observations(snapshot, now=naive_now)
        self.assertEqual(records[0].observed_at, "2026-12-12T00:00:00+00:00")


if __name__ == "__main__":
    unittest.main()
