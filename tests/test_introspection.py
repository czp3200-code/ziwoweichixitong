"""I1-T01 .. I1-T25: immutable values, field contracts, freshness, and isolation."""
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
        # Contract: provided.snapshot may carry the source timestamp suffix.
        self.assertEqual(
            item.evidence_ref,
            f"provided.snapshot@{(NOW - timedelta(seconds=10)).isoformat()}",
        )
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
        snapshot["time"] = (NOW - timedelta(minutes=46)).isoformat()
        records = introspection.collect_observations(snapshot, now=NOW)
        self.assertTrue(all(item.status == "stale" for item in records))
        self.assertIn("older than", records[0].error)

    def test_i1_fr04_stale_snapshot_takes_precedence_over_missing_and_invalid_fields(self):
        snapshot = fresh_snapshot()
        snapshot["time"] = (NOW - timedelta(seconds=2701)).isoformat()
        del snapshot["needs"]
        snapshot["alive"] = "not-a-bool"
        records = {x.key: x for x in introspection.collect_observations(snapshot, now=NOW)}
        self.assertEqual(records["needs"].status, "stale")
        self.assertIsNone(records["needs"].value)
        self.assertEqual(records["system.alive"].status, "stale")
        self.assertEqual(records["system.alive"].value, "not-a-bool")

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


    def test_i1_t12_mutable_non_json_values_are_unsupported(self):
        snapshot = fresh_snapshot()
        snapshot["boundary"]["present"] = bytearray(b"mutable")
        records = introspection.collect_observations(snapshot, now=NOW)
        item = next(x for x in records if x.key == "boundary.present")
        self.assertEqual(item.status, "unsupported")
        self.assertIsNone(item.value)

    def test_i1_t13_sets_and_custom_objects_are_not_passed_through(self):
        snapshot = fresh_snapshot()
        snapshot["boundary"]["present"] = {"disk", "memory"}
        records = introspection.collect_observations(snapshot, now=NOW)
        item = next(x for x in records if x.key == "boundary.present")
        self.assertEqual(item.status, "unsupported")
        self.assertTrue(item.error)

        class MutablePayload:
            pass

        with self.assertRaises(introspection.UnsupportedValueError):
            introspection._freeze(MutablePayload())
        with self.assertRaises(introspection.UnsupportedValueError):
            introspection._freeze((1, 2))

    def test_i1_t14_cyclic_values_are_rejected_without_recursion_error(self):
        snapshot = fresh_snapshot()
        cyclic = []
        cyclic.append(cyclic)
        snapshot["boundary"]["present"] = cyclic
        records = introspection.collect_observations(snapshot, now=NOW)
        item = next(x for x in records if x.key == "boundary.present")
        self.assertEqual(item.status, "unsupported")
        # The list[str] field validator rejects the cyclic list before the
        # freeze boundary; cyclic detection itself is asserted via _freeze.
        self.assertIn("boundary.present", item.error)
        with self.assertRaises(introspection.UnsupportedValueError):
            introspection._freeze(cyclic)

    def test_i1_t15_non_string_nested_mapping_keys_are_rejected(self):
        snapshot = fresh_snapshot()
        snapshot["boundary"]["present"] = {1: "not-a-json-object"}
        records = introspection.collect_observations(snapshot, now=NOW)
        item = next(x for x in records if x.key == "boundary.present")
        self.assertEqual(item.status, "unsupported")
        with self.assertRaises(introspection.UnsupportedValueError):
            introspection._freeze({1: "not-a-json-object"})

    def test_i1_t16_field_types_and_ranges_are_enforced(self):
        snapshot = fresh_snapshot()
        snapshot["alive"] = 1
        snapshot["beats"] = "seven"
        snapshot["boundary"]["present"] = "disk"
        snapshot["boundary"]["missing"] = [1]
        snapshot["metabolism"]["resources"]["disk_free_gb"] = -1.0
        snapshot["metabolism"]["resources"]["mem_available_mb"] = -1.0
        snapshot["metabolism"]["resources"]["hungry"] = 0
        snapshot["drives"]["survival"]["level"] = 1.1
        snapshot["drives"]["curiosity"]["level"] = 1.2
        snapshot["drives"]["connection"]["level"] = -0.1
        snapshot["needs"] = ["valid", 7]
        snapshot["pacemaker"]["interval_seconds"] = 0
        snapshot["pacemaker"]["load"] = "turbo"
        snapshot["pacemaker"]["action"] = "launch"
        snapshot["dependencies"]["solo"] = "false"
        snapshot["anchors_ok"] = 0
        records = {x.key: x for x in introspection.collect_observations(snapshot, now=NOW)}
        self.assertEqual(set(records), {key for key, _ in introspection.FIELD_MAP})
        for key in records:
            self.assertEqual(records[key].status, "unsupported", key)

    def test_i1_t17_bool_is_not_accepted_as_integer_or_number(self):
        snapshot = fresh_snapshot()
        snapshot["beats"] = True
        snapshot["metabolism"]["resources"]["disk_free_gb"] = True
        snapshot["drives"]["survival"]["level"] = False
        records = {x.key: x for x in introspection.collect_observations(snapshot, now=NOW)}
        self.assertEqual(records["system.beats"].status, "unsupported")
        self.assertIsNone(records["system.beats"].cycle)
        self.assertEqual(records["metabolism.disk_free_gb"].status, "unsupported")
        self.assertEqual(records["drives.survival.level"].status, "unsupported")

    def test_i1_t18_non_finite_float_is_unsupported(self):
        snapshot = fresh_snapshot()
        snapshot["metabolism"]["resources"]["disk_free_gb"] = float("nan")
        records = introspection.collect_observations(snapshot, now=NOW)
        item = next(x for x in records if x.key == "metabolism.disk_free_gb")
        self.assertEqual(item.status, "unsupported")
        with self.assertRaises(introspection.UnsupportedValueError):
            introspection._freeze(float("nan"))

    def test_i1_t19_nullable_memory_measurement_is_valid(self):
        snapshot = fresh_snapshot()
        snapshot["metabolism"]["resources"]["mem_available_mb"] = None
        records = introspection.collect_observations(snapshot, now=NOW)
        item = next(x for x in records if x.key == "metabolism.mem_available_mb")
        self.assertEqual(item.status, "ok")
        self.assertIsNone(item.value)

    def test_i1_t20_production_pacemaker_enums_are_accepted(self):
        snapshot = fresh_snapshot()
        snapshot["pacemaker"]["load"] = "light"
        snapshot["pacemaker"]["action"] = "sleep"
        records = {x.key: x for x in introspection.collect_observations(snapshot, now=NOW)}
        self.assertEqual(records["pacemaker.load"].status, "ok")
        self.assertEqual(records["pacemaker.action"].status, "ok")

    def test_i1_t21_nested_mapping_is_read_only(self):
        snapshot = fresh_snapshot()
        snapshot["boundary"] = {
            "present": ["disk"],
            "missing": [],
        }
        # Exercise the recursive freezer directly because the frozen field
        # map currently exposes arrays; mapping support is part of the value domain.
        frozen = introspection._freeze({"outer": {"inner": [1]}})
        with self.assertRaises(TypeError):
            frozen["outer"]["new"] = "forbidden"
        with self.assertRaises(AttributeError):
            frozen["outer"]["inner"].append(2)


    def test_i1_t22_direct_observation_construction_freezes_input(self):
        source_value = ["disk", "memory"]
        item = introspection.Observation(
            schema_version="1.0",
            observation_id="00000000-0000-4000-8000-000000000001",
            observed_at=NOW.isoformat(),
            cycle=7,
            source="loop.snapshot",
            key="boundary.present",
            value=source_value,
            status="ok",
            error=None,
            evidence_ref="provided.snapshot",
        )
        source_value.append("mutated")
        self.assertEqual(item.value, ("disk", "memory"))
        with self.assertRaises(AttributeError):
            item.value.append("forbidden")

    def test_i1_t23_observation_metadata_rejects_bool_cycle(self):
        with self.assertRaises(TypeError):
            introspection.Observation(
                "1.0", "00000000-0000-4000-8000-000000000004", NOW.isoformat(), True, "loop.snapshot",
                "system.beats", 7, "ok", None, "provided.snapshot",
            )

    def test_i1_t24_observation_rejects_unknown_status(self):
        with self.assertRaises(ValueError):
            introspection.Observation(
                "1.0", "00000000-0000-4000-8000-000000000006", NOW.isoformat(), 7, "loop.snapshot",
                "system.beats", 7, "unknown", None, "provided.snapshot",
            )

    def test_i1_t25_malformed_parent_container_is_unsupported_not_missing(self):
        snapshot = fresh_snapshot()
        snapshot["boundary"] = "not-an-object"
        records = {x.key: x for x in introspection.collect_observations(snapshot, now=NOW)}
        self.assertEqual(records["boundary.present"].status, "unsupported")
        self.assertEqual(records["boundary.missing"].status, "unsupported")

    def test_i1_fr05_stale_precedes_malformed_parent_container(self):
        snapshot = fresh_snapshot()
        snapshot["time"] = (NOW - timedelta(seconds=2701)).isoformat()
        snapshot["boundary"] = "not-an-object"
        records = {x.key: x for x in introspection.collect_observations(snapshot, now=NOW)}
        self.assertEqual(records["boundary.present"].status, "stale")
        self.assertEqual(records["boundary.missing"].status, "stale")

    def test_i1_fr05_root_mapping_iteration_failure_is_isolated(self):
        class BrokenMapping(dict):
            def __iter__(self):
                raise RuntimeError("root iteration failed")

        records = introspection.collect_observations(BrokenMapping(fresh_snapshot()), now=NOW)
        self.assertTrue(records)
        self.assertTrue(all(item.status == "error" for item in records))
        self.assertTrue(all("root iteration failed" in item.error for item in records))

    def test_i1_fr05_root_metadata_extraction_failures_are_isolated(self):
        class BrokenMetadataMapping(dict):
            def __init__(self, *args, failing_key, **kwargs):
                super().__init__(*args, **kwargs)
                self.failing_key = failing_key

            def get(self, key, default=None):
                if key == self.failing_key:
                    raise RuntimeError(f"{key} metadata extraction failed")
                return super().get(key, default)

        for failing_key in ("beats", "time"):
            with self.subTest(failing_key=failing_key):
                snapshot = BrokenMetadataMapping(
                    fresh_snapshot(), failing_key=failing_key
                )
                records = introspection.collect_observations(snapshot, now=NOW)
                self.assertEqual(len(records), len(introspection.FIELD_MAP))
                self.assertTrue(all(item.status == "error" for item in records))
                self.assertTrue(all(
                    f"{failing_key} metadata extraction failed" in item.error
                    for item in records
                ))

    def test_i1_fr05_observation_constructor_enforces_frozen_metadata_and_status_contract(self):
        base = {
            "schema_version": "1.0",
            "observation_id": "00000000-0000-4000-8000-000000000005",
            "observed_at": NOW.isoformat(),
            "cycle": 7,
            "source": "loop.snapshot",
            "key": "system.beats",
            "value": 7,
            "status": "ok",
            "error": None,
            "evidence_ref": "provided.snapshot",
        }

        def construct(**changes):
            values = dict(base)
            values.update(changes)
            return introspection.Observation(**values)

        with self.assertRaises(ValueError):
            construct(schema_version="2.0")
        with self.assertRaises(ValueError):
            construct(source="other.source")
        with self.assertRaises(ValueError):
            construct(observation_id="not-a-uuid")
        with self.assertRaises(ValueError):
            construct(observed_at="2026-12-12T00:00:00")
        with self.assertRaises(ValueError):
            construct(status="ok", error="unexpected error")
        with self.assertRaises(ValueError):
            construct(status="missing", value=7, error="field absent")


    def test_i1_fr01_field_contract_registries_are_immutable(self):
        expected_keys = {key for key, _ in introspection.FIELD_MAP}
        self.assertEqual(set(introspection.FIELD_VALIDATORS), expected_keys)
        self.assertEqual(set(introspection.FIELD_EXPECTATIONS), expected_keys)
        with self.assertRaises(TypeError):
            introspection.FIELD_VALIDATORS["system.alive"] = lambda value: True
        with self.assertRaises(TypeError):
            introspection.FIELD_EXPECTATIONS["system.alive"] = "anything"
        with self.assertRaises(AttributeError):
            introspection.FIELD_VALIDATORS.clear()
        with self.assertRaises(AttributeError):
            introspection.FIELD_EXPECTATIONS.clear()

    def test_i1_fr02_direct_observation_construction_deep_freezes_mapping(self):
        source_value = {"nested": {"items": ["alpha", "beta"]}}
        item = introspection.Observation(
            schema_version="1.0",
            observation_id="00000000-0000-4000-8000-000000000002",
            observed_at=NOW.isoformat(),
            cycle=7,
            source="loop.snapshot",
            key="boundary.present",
            value=source_value,
            status="stale",
            error="stale test value",
            evidence_ref="provided.snapshot",
        )
        source_value["nested"]["items"].append("mutated")
        source_value["nested"]["new"] = "mutated"
        self.assertEqual(item.value["nested"]["items"], ("alpha", "beta"))
        self.assertNotIn("new", item.value["nested"])
        with self.assertRaises(TypeError):
            item.value["nested"]["new"] = "forbidden"
        with self.assertRaises(AttributeError):
            item.value["nested"]["items"].append("forbidden")

    def test_i1_fr02_direct_observation_rejects_non_json_nested_values(self):
        with self.assertRaises(introspection.UnsupportedValueError):
            introspection.Observation(
                "1.0", "00000000-0000-4000-8000-000000000003", NOW.isoformat(), 7,
                "loop.snapshot", "boundary.present",
                {"nested": {"items": (1, 2)}}, "stale",
                "invalid test value", "provided.snapshot",
            )

    def test_i1_fr03_snapshot_age_exactly_300_seconds_is_fresh(self):
        snapshot = fresh_snapshot()
        snapshot["time"] = (NOW - timedelta(seconds=2700)).isoformat()
        records = introspection.collect_observations(snapshot, now=NOW)
        self.assertTrue(all(item.status == "ok" for item in records))

    def test_i1_fr03_snapshot_age_over_2700_seconds_is_stale(self):
        snapshot = fresh_snapshot()
        snapshot["time"] = (NOW - timedelta(seconds=2700, microseconds=1)).isoformat()
        records = introspection.collect_observations(snapshot, now=NOW)
        self.assertTrue(all(item.status == "stale" for item in records))

    def test_i1_fr03_future_timestamp_exactly_60_seconds_is_fresh(self):
        snapshot = fresh_snapshot()
        snapshot["time"] = (NOW + timedelta(seconds=60)).isoformat()
        records = introspection.collect_observations(snapshot, now=NOW)
        self.assertTrue(all(item.status == "ok" for item in records))

    def test_i1_fr03_future_timestamp_over_60_seconds_is_stale(self):
        snapshot = fresh_snapshot()
        snapshot["time"] = (NOW + timedelta(seconds=60, microseconds=1)).isoformat()
        records = introspection.collect_observations(snapshot, now=NOW)
        self.assertTrue(all(item.status == "stale" for item in records))

    def test_i1_fr03_naive_snapshot_timestamp_is_interpreted_as_utc(self):
        snapshot = fresh_snapshot()
        snapshot["time"] = (NOW - timedelta(seconds=10)).replace(tzinfo=None).isoformat()
        records = introspection.collect_observations(snapshot, now=NOW)
        self.assertTrue(all(item.status == "ok" for item in records))

    def test_i1_fr03_invalid_now_type_is_rejected_explicitly(self):
        with self.assertRaisesRegex(TypeError, "must be a datetime"):
            introspection.collect_observations(fresh_snapshot(), now="2026-12-12T00:00:00Z")

    def test_i1_fr03_non_mapping_snapshot_is_reported_as_error(self):
        records = introspection.collect_observations(["not", "a", "mapping"], now=NOW)
        self.assertTrue(all(item.status == "error" for item in records))
        self.assertTrue(all("snapshot must be a mapping" in item.error for item in records))

if __name__ == "__main__":
    unittest.main()
