"""Targeted I2 report-builder contract and side-effect tests."""
import unittest
from collections.abc import Mapping
from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
import uuid

from src.core import introspection
from src.core.introspection import FIELD_MAP, Observation
from src.core.introspection_report import build_report

NOW = datetime(2026, 12, 13, 0, 0, tzinfo=timezone.utc)
KEYS = [key for key, _ in FIELD_MAP]
VALUES = {
    "system.alive": True, "system.beats": 9,
    "boundary.present": ["disk"], "boundary.missing": [],
    "metabolism.disk_free_gb": 12.5, "metabolism.mem_available_mb": None,
    "metabolism.hungry": False, "drives.survival.level": 0.8,
    "drives.curiosity.level": 0.7, "drives.connection.level": 0.6,
    "needs": [], "pacemaker.interval_seconds": 1800,
    "pacemaker.load": "normal", "pacemaker.action": "cycle",
    "dependencies.solo": True, "identity.anchors_ok": True,
}


def batch(statuses=None):
    statuses = statuses or {}
    records = []
    for i, key in enumerate(KEYS):
        status, error = statuses.get(key, ("ok", None))
        value = VALUES[key] if status in {"ok", "stale"} else None
        records.append(Observation(
            schema_version="1.0",
            observation_id=str(uuid.UUID(int=i + 1, version=4)),
            observed_at="2026-12-13T00:00:00+00:00",
            cycle=9,
            source="loop.snapshot",
            key=key,
            value=value,
            status=status,
            error=error,
            evidence_ref="snapshot@2026-12-13T00:00:00Z",
        ))
    return tuple(records)


class ReportTests(unittest.TestCase):
    def test_complete_batch_moves_only_ok_to_facts_and_preserves_values(self):
        records = batch({KEYS[0]: ("stale", "old snapshot")})
        report = build_report(records, generated_at=NOW)
        self.assertEqual(report.batch_status, "complete")
        self.assertEqual(len(report.facts), 15)
        self.assertEqual(report.unknowns[0].status, "stale")
        self.assertEqual(report.unknowns[0].reason, "old snapshot")
        self.assertEqual(report.inferences, ())
        self.assertEqual(report.model_status, "not_requested")
        fact = next(item for item in report.facts if item.key == "system.beats")
        self.assertEqual(fact.value, 9)
        self.assertEqual(fact.cycle, 9)
        self.assertEqual(fact.evidence_ref, records[1].evidence_ref)

    def test_all_non_ok_states_remain_unknown(self):
        statuses = {
            KEYS[0]: ("missing", "field absent"),
            KEYS[1]: ("error", "read failed"),
            KEYS[2]: ("unsupported", "wrong type"),
            KEYS[3]: ("stale", "snapshot expired"),
        }
        report = build_report(batch(statuses), generated_at=NOW)
        self.assertEqual(len(report.facts), 12)
        self.assertEqual(
            {item.status for item in report.unknowns},
            {"missing", "error", "unsupported", "stale"},
        )

    def test_incomplete_batch_adds_missing_unknowns_but_keeps_valid_facts(self):
        report = build_report(batch()[:-1], generated_at=NOW)
        self.assertEqual(report.batch_status, "incomplete")
        self.assertEqual(len(report.facts), 15)
        missing = [
            item for item in report.unknowns
            if item.reason == "observation absent from batch"
        ]
        self.assertEqual([item.key for item in missing], [KEYS[-1]])

    def test_empty_batch_invalid_and_has_no_facts(self):
        report = build_report((), generated_at=NOW)
        self.assertEqual(report.batch_status, "invalid")
        self.assertEqual(report.facts, ())
        self.assertTrue(report.batch_issues)

    def test_duplicate_key_invalid_and_suppresses_all_facts(self):
        records = batch()
        report = build_report(records[:-1] + (records[0],), generated_at=NOW)
        self.assertEqual(report.batch_status, "invalid")
        self.assertEqual(report.facts, ())
        self.assertTrue(any("duplicate keys" in issue for issue in report.batch_issues))

    def test_hostile_class_accessor_value_is_rejected_without_raising(self):
        class HostileClass:
            @property
            def __class__(self):
                raise RuntimeError("class access failed")

        records = batch()
        corrupted = records[0]
        object.__setattr__(corrupted, "value", HostileClass())
        report = build_report((corrupted,) + records[1:], generated_at=NOW)
        self.assertEqual(report.batch_status, "invalid")
        self.assertEqual(report.facts, ())
        self.assertTrue(any("JSON value" in issue for issue in report.batch_issues))

    def test_oversized_json_array_is_rejected_by_container_limit(self):
        records = batch()
        corrupted = records[2]
        object.__setattr__(corrupted, "value", ["disk"] * 4097)
        report = build_report(
            records[:2] + (corrupted,) + records[3:],
            generated_at=NOW,
        )
        self.assertEqual(report.batch_status, "invalid")
        self.assertEqual(report.facts, ())
        self.assertTrue(any("JSON value" in issue for issue in report.batch_issues))

    def test_unbounded_mapping_key_iterator_is_rejected_without_hanging(self):
        class InfiniteMapping(Mapping):
            def __iter__(self):
                index = 0
                while True:
                    yield f"key-{index}"
                    index += 1

            def __len__(self):
                return 1

            def __getitem__(self, key):
                return None

        records = batch()
        corrupted = records[0]
        object.__setattr__(corrupted, "value", InfiniteMapping())
        report = build_report((corrupted,) + records[1:], generated_at=NOW)
        self.assertEqual(report.batch_status, "invalid")
        self.assertEqual(report.facts, ())
        self.assertTrue(any("JSON value" in issue for issue in report.batch_issues))

    def test_unbounded_observation_iterable_is_stopped_at_contract_limit(self):
        first = batch()[0]

        def endless():
            while True:
                yield first

        report = build_report(endless(), generated_at=NOW)
        self.assertEqual(report.batch_status, "invalid")
        self.assertEqual(report.facts, ())
        self.assertTrue(any("maximum size" in issue for issue in report.batch_issues))

    def test_deeply_nested_list_value_is_rejected_by_json_depth_limit(self):
        records = batch()
        corrupted = records[0]
        deeply_nested = True
        for _ in range(129):
            deeply_nested = [deeply_nested]
        object.__setattr__(corrupted, "value", deeply_nested)
        report = build_report((corrupted,) + records[1:], generated_at=NOW)
        self.assertEqual(report.batch_status, "invalid")
        self.assertEqual(report.facts, ())
        self.assertTrue(any("JSON value" in issue for issue in report.batch_issues))

    def test_deeply_nested_mapping_value_is_rejected_as_invalid_batch(self):
        records = batch()
        corrupted = records[0]
        deeply_nested = {}
        for _ in range(1200):
            deeply_nested = {"nested": deeply_nested}
        object.__setattr__(corrupted, "value", deeply_nested)
        report = build_report((corrupted,) + records[1:], generated_at=NOW)
        self.assertEqual(report.batch_status, "invalid")
        self.assertEqual(report.facts, ())
        self.assertTrue(any("JSON value" in issue for issue in report.batch_issues))

    def test_duplicate_key_ok_then_non_ok_emits_first_non_ok_unknown(self):
        records = list(batch())
        first = records[0]
        duplicate = Observation(
            schema_version=first.schema_version,
            observation_id=str(uuid.UUID(int=101, version=4)),
            observed_at=first.observed_at,
            cycle=first.cycle,
            source=first.source,
            key=first.key,
            value=first.value,
            status="stale",
            error="later stale evidence",
            evidence_ref="later-evidence",
        )
        report = build_report(tuple(records) + (duplicate,), generated_at=NOW)
        matching = [item for item in report.unknowns if item.key == KEYS[0]]
        self.assertEqual(len(matching), 1)
        self.assertEqual(matching[0].status, "stale")
        self.assertEqual(matching[0].reason, "later stale evidence")

    def test_duplicate_non_ok_key_emits_only_one_unknown(self):
        records = list(batch())
        first = records[0]
        duplicate = Observation(
            schema_version=first.schema_version,
            observation_id=str(uuid.UUID(int=100, version=4)),
            observed_at=first.observed_at,
            cycle=first.cycle,
            source=first.source,
            key=first.key,
            value=None,
            status="stale",
            error="duplicate stale evidence",
            evidence_ref="duplicate-evidence",
        )
        object.__setattr__(first, "status", "stale")
        object.__setattr__(first, "error", "original stale evidence")
        object.__setattr__(first, "value", VALUES[KEYS[0]])
        report = build_report(tuple(records) + (duplicate,), generated_at=NOW)
        self.assertEqual(report.batch_status, "invalid")
        self.assertEqual(report.facts, ())
        matching = [item for item in report.unknowns if item.key == KEYS[0]]
        self.assertEqual(len(matching), 1)
        self.assertEqual(matching[0].reason, "original stale evidence")

    def test_unknown_key_invalid_and_suppresses_all_facts(self):
        records = list(batch())
        object.__setattr__(records[0], "key", "invented.fact")
        report = build_report(records, generated_at=NOW)
        self.assertEqual(report.batch_status, "invalid")
        self.assertEqual(report.facts, ())
        self.assertTrue(any("unknown keys" in issue for issue in report.batch_issues))

    def test_mixed_cycle_schema_and_observed_at_are_invalid(self):
        records = list(batch())
        object.__setattr__(records[0], "schema_version", "2.0")
        object.__setattr__(records[1], "cycle", 10)
        object.__setattr__(records[2], "observed_at", "2026-12-13T00:00:01+00:00")
        report = build_report(records, generated_at=NOW)
        self.assertEqual(report.batch_status, "invalid")
        self.assertEqual(report.facts, ())
        self.assertTrue(any("Observation schema_version is unsupported" in issue
                            for issue in report.batch_issues))
        self.assertEqual(
            len([item for item in report.batch_issues if item.startswith("mixed ")]),
            2,
        )

    def test_cycle_none_is_valid_if_uniform(self):
        records = list(batch())
        for item in records:
            object.__setattr__(item, "cycle", None)
        report = build_report(records, generated_at=NOW)
        self.assertEqual(report.batch_status, "complete")
        self.assertIsNone(report.source_cycle)

    def test_fact_order_is_canonical_not_input_order(self):
        report = build_report(tuple(reversed(batch())), generated_at=NOW)
        self.assertEqual([item.key for item in report.facts], KEYS)

    def test_generated_at_normalizes_offset_to_utc_and_report_id_is_unique(self):
        local = datetime(
            2026, 12, 13, 8, 0, tzinfo=timezone(timedelta(hours=8))
        )
        first = build_report(batch(), generated_at=local)
        second = build_report(batch(), generated_at=local)
        self.assertEqual(first.generated_at, "2026-12-13T00:00:00+00:00")
        self.assertNotEqual(first.report_id, second.report_id)

    def test_naive_generated_at_is_interpreted_as_utc(self):
        report = build_report(
            batch(), generated_at=datetime(2026, 12, 13, 0, 0)
        )
        self.assertEqual(report.generated_at, "2026-12-13T00:00:00+00:00")

    def test_input_observations_are_not_mutated_and_no_file_or_i1_reads_occur(self):
        records = batch()
        before = tuple(
            (item.key, item.value, item.status, item.error, item.evidence_ref)
            for item in records
        )
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            before_files = sorted(
                path.relative_to(root).as_posix() for path in root.rglob("*")
            )
            with (
                patch("builtins.open", side_effect=AssertionError("file open forbidden")),
                patch.object(
                    introspection, "collect_observations",
                    side_effect=AssertionError("I1 recollection forbidden"),
                ),
                patch.object(
                    introspection, "load_json",
                    side_effect=AssertionError("snapshot read forbidden"),
                ),
            ):
                report = build_report(records, generated_at=NOW)
            after_files = sorted(
                path.relative_to(root).as_posix() for path in root.rglob("*")
            )
        after = tuple(
            (item.key, item.value, item.status, item.error, item.evidence_ref)
            for item in records
        )
        self.assertEqual(before, after)
        self.assertEqual(before_files, after_files)
        self.assertEqual(len(report.facts), 16)

    def test_invalid_generated_at_type_is_rejected(self):
        with self.assertRaises(TypeError):
            build_report(batch(), generated_at="2026-12-13T00:00:00Z")


    def test_non_ok_value_and_error_semantics_follow_i1_contract(self):
        invalid_cases = (
            ("missing", True, "missing value must be None"),
            ("error", True, "error value must be None"),
            ("unsupported", True, "unsupported value must be None"),
            ("stale", True, None),
            ("ok", True, "ok cannot carry an error"),
        )
        for status, value, error in invalid_cases:
            with self.subTest(status=status, error=error):
                records = batch()
                corrupted = records[0]
                object.__setattr__(corrupted, "status", status)
                object.__setattr__(corrupted, "value", value)
                object.__setattr__(corrupted, "error", error)
                report = build_report((corrupted,) + records[1:], generated_at=NOW)
                self.assertEqual(report.batch_status, "invalid")
                self.assertEqual(report.facts, ())

        records = batch()
        stale = records[0]
        object.__setattr__(stale, "status", "stale")
        object.__setattr__(stale, "error", "stale but valued")
        report = build_report(records, generated_at=NOW)
        self.assertEqual(report.batch_status, "complete")
        self.assertEqual(len(report.facts), len(KEYS) - 1)
        self.assertEqual(sum(item.key == KEYS[0] for item in report.unknowns), 1)

    def test_error_and_evidence_ref_type_corruption_invalidates_batch(self):
        for field, value in (("error", 123), ("evidence_ref", [])):
            with self.subTest(field=field):
                records = batch()
                corrupted = records[0]
                object.__setattr__(corrupted, field, value)
                report = build_report((corrupted,) + records[1:], generated_at=NOW)
                self.assertEqual(report.batch_status, "invalid")
                self.assertEqual(report.facts, ())
                self.assertTrue(any("Observation " in issue for issue in report.batch_issues))

    def test_corrupted_observation_contract_is_invalid_and_suppresses_all_facts(self):
        corruptions = []
        for field, value in (
            ("schema_version", "9.9"),
            ("status", "invented"),
            ("source", "forged.source"),
            ("observation_id", "not-a-uuid"),
            ("observed_at", "2026-12-13T00:00:01+01:00"),
            ("cycle", True),
            ("value", "true"),
        ):
            item = batch()[0]
            object.__setattr__(item, field, value)
            corruptions.append((field, item))

        for field, item in corruptions:
            with self.subTest(field=field):
                records = (item,) + batch()[1:]
                report = build_report(records, generated_at=NOW)
                self.assertEqual(report.batch_status, "invalid")
                self.assertEqual(report.facts, ())
                self.assertTrue(any("observation[0]:" in issue for issue in report.batch_issues))

    def test_corrupted_value_cycle_and_hostile_mapping_are_invalid_not_exceptions(self):
        cyclic = batch()[0]
        cycle = []
        cycle.append(cycle)
        object.__setattr__(cyclic, "value", cycle)

        class HostileMapping(dict):
            def __iter__(self):
                raise RuntimeError("iteration failed")

        hostile = batch()[0]
        object.__setattr__(hostile, "value", HostileMapping({"bad": True}))

        for item in (cyclic, hostile):
            with self.subTest(value_type=type(item.value).__name__):
                report = build_report((item,) + batch()[1:], generated_at=NOW)
                self.assertEqual(report.batch_status, "invalid")
                self.assertEqual(report.facts, ())
                self.assertTrue(any("Observation value" in issue for issue in report.batch_issues))

    def test_observation_attribute_failure_is_classified_without_raising(self):
        item = batch()[0]
        original_getattribute = Observation.__getattribute__

        def hostile_getattribute(instance, name):
            if instance is item and name == "key":
                raise RuntimeError("corrupted attribute")
            return original_getattribute(instance, name)

        with patch.object(Observation, "__getattribute__", hostile_getattribute):
            report = build_report((item,) + batch()[1:], generated_at=NOW)
        self.assertEqual(report.batch_status, "invalid")
        self.assertEqual(report.facts, ())
        self.assertTrue(any("attribute key failed" in issue for issue in report.batch_issues))

    def test_non_observation_and_iterator_failure_are_invalid_not_exceptions(self):
        report = build_report((object(),) + batch()[1:], generated_at=NOW)
        self.assertEqual(report.batch_status, "invalid")
        self.assertEqual(report.facts, ())
        self.assertTrue(any("not an I1 Observation" in issue for issue in report.batch_issues))

        class BrokenIterator:
            def __iter__(self):
                return self

            def __next__(self):
                raise RuntimeError("iterator failed")

        failed = build_report(BrokenIterator(), generated_at=NOW)
        self.assertEqual(failed.batch_status, "invalid")
        self.assertEqual(failed.facts, ())
        self.assertTrue(any("observation iteration failed" in issue
                            for issue in failed.batch_issues))


if __name__ == "__main__":
    unittest.main()
