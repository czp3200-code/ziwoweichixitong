"""Adversarial tests for the independent I2 consistency checker."""
import io
import os
import sys
import unittest
import uuid
from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from src.core import introspection
from src.core.introspection import FIELD_MAP, Observation
from src.core.introspection_report import build_report
from src.core.introspection_consistency import check_report, _strict_equal

NOW = datetime(2026, 12, 13, tzinfo=timezone.utc)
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


def make_batch(statuses=None):
    statuses = statuses or {}
    result = []
    for index, key in enumerate(KEYS):
        status, error = statuses.get(key, ("ok", None))
        value = VALUES[key] if status in {"ok", "stale"} else None
        result.append(Observation(
            schema_version="1.0",
            observation_id=str(uuid.UUID(int=index + 1, version=4)),
            observed_at="2026-12-13T00:00:00+00:00",
            cycle=9, source="loop.snapshot", key=key, value=value,
            status=status, error=error,
            evidence_ref="snapshot@2026-12-13T00:00:00Z",
        ))
    return tuple(result)


from collections.abc import Mapping

class ExplodingMapping(Mapping):
    def __iter__(self):
        return iter(("facts", "unknowns"))

    def __len__(self):
        return 2

    def __getitem__(self, key):
        raise RuntimeError("mapping item access failed")

    def get(self, key, default=None):
        raise RuntimeError("mapping get failed")


class ExplodingIterator:
    def __init__(self, items=(), fail_after=0):
        self.items = tuple(items)
        self.index = 0
        self.fail_after = fail_after

    def __iter__(self):
        return self

    def __next__(self):
        if self.index < self.fail_after:
            item = self.items[self.index]
            self.index += 1
            return item
        raise RuntimeError("iterator failed")


class ExplodingIterable:
    def __iter__(self):
        raise RuntimeError("iter failed")


class CheckerTests(unittest.TestCase):
    def setUp(self):
        self.observations = make_batch()
        self.report = build_report(self.observations, generated_at=NOW)

    def test_clean_report_matches_without_mismatches_or_unsupported_claims(self):
        result = check_report(self.observations, self.report)
        self.assertTrue(result.matches)
        self.assertEqual(result.mismatches, ())
        self.assertEqual(result.unknowns, ())
        self.assertEqual(result.unsupported_claims, ())

    def test_bool_int_value_tampering_is_detected(self):
        facts = list(self.report.facts)
        index = next(i for i, fact in enumerate(facts) if fact.key == "system.alive")
        facts[index] = replace(facts[index], value=1)
        result = check_report(self.observations, replace(self.report, facts=tuple(facts)))
        self.assertTrue(any(x["key"] == "system.alive" and x["field"] == "value"
                            for x in result.mismatches))

    def test_value_cycle_schema_observed_at_and_evidence_ref_tampering(self):
        mutations = (
            ("value", False), ("cycle", 10), ("schema_version", "9.9"),
            ("observed_at", "2026-12-13T00:00:01+00:00"),
            ("evidence_ref", "forged://evidence"),
        )
        for field, value in mutations:
            with self.subTest(field=field):
                facts = list(self.report.facts)
                facts[0] = replace(facts[0], **{field: value})
                result = check_report(self.observations,
                                      replace(self.report, facts=tuple(facts)))
                self.assertTrue(any(
                    x["field"] == field
                    and x["evidence_ref"] == self.observations[0].evidence_ref
                    for x in result.mismatches
                ))

    def test_forged_fact_key_is_unsupported(self):
        forged = replace(self.report.facts[0], key="invented.fact")
        result = check_report(self.observations,
                              replace(self.report, facts=(forged,) + self.report.facts[1:]))
        self.assertTrue(any(x["field"] == "fact.key" for x in result.unsupported_claims))

    def test_fact_without_original_observation_is_unsupported(self):
        partial = self.observations[:-1]
        report = build_report(partial, generated_at=NOW)
        fabricated = replace(report.facts[0], key=KEYS[-1])
        result = check_report(partial, replace(report, facts=(fabricated,) + report.facts[1:]))
        self.assertTrue(any(x["key"] == KEYS[-1] for x in result.unsupported_claims))

    def test_stale_missing_error_and_unsupported_cannot_be_facts(self):
        for status in ("stale", "missing", "error", "unsupported"):
            with self.subTest(status=status):
                records = make_batch({KEYS[0]: (status, "source not established")})
                report = build_report(records, generated_at=NOW)
                forged = replace(report.facts[0], key=KEYS[0], value=VALUES[KEYS[0]])
                result = check_report(records, replace(report, facts=(forged,) + report.facts))
                self.assertTrue(any(x["key"] == KEYS[0] for x in result.unsupported_claims))
                source_unknown = [
                    x for x in result.unknowns if x["key"] == KEYS[0]
                ]
                self.assertEqual(len(source_unknown), 1)
                self.assertEqual(
                    source_unknown[0]["evidence_ref"],
                    records[0].evidence_ref,
                )

    def test_observation_schema_uses_i1_version_not_report_version(self):
        with patch("src.core.introspection_consistency.REPORT_SCHEMA_VERSION", "2.0"):
            result = check_report(self.observations, self.report)
        self.assertFalse(any(
            item["field"] == "observation.input" for item in result.unknowns
        ))
        self.assertFalse(any(
            item["field"] == "batch_status" for item in result.mismatches
        ))
        self.assertTrue(any(
            item["field"] == "report_schema_version" for item in result.mismatches
        ))
        self._assert_result_groups_are_well_formed(result)

    def test_report_metadata_tampering_is_detected(self):
        mutations = {
            "report_schema_version": "2.0", "source_cycle": 10,
            "source_observed_at": "2026-12-13T00:00:01+00:00",
            "source_evidence": ("fake",), "batch_status": "invalid",
            "batch_issues": ("fabricated",), "inferences": ("claim",),
            "model_status": "generated",
        }
        for field, value in mutations.items():
            with self.subTest(field=field):
                result = check_report(self.observations,
                                      replace(self.report, **{field: value}))
                self.assertTrue(any(x["field"] == field for x in result.mismatches))

    def test_invalid_observation_batch_cannot_support_any_fact(self):
        invalid_batch = self.observations[:-1] + (self.observations[0],)
        report = build_report(invalid_batch, generated_at=NOW)
        forged = replace(self.report.facts[0], key=KEYS[1])
        result = check_report(invalid_batch, replace(report, facts=(forged,)))
        self.assertTrue(any(x["reason"] == "invalid Observation batch cannot establish facts"
                            for x in result.unsupported_claims))

    def test_non_ok_observation_is_returned_as_unknown(self):
        records = make_batch({KEYS[0]: ("stale", "too old")})
        report = build_report(records, generated_at=NOW)
        result = check_report(records, report)
        self.assertTrue(any(x["key"] == KEYS[0] and x["expected"] == "stale"
                            for x in result.unknowns))
        self.assertFalse(any(x["key"] == KEYS[0] for x in result.unsupported_claims))

    def test_report_id_must_be_uuid_v4_not_merely_a_valid_uuid(self):
        non_v4 = str(uuid.uuid5(uuid.NAMESPACE_DNS, "report-id-not-v4"))
        result = check_report(
            self.observations,
            replace(self.report, report_id=non_v4),
        )
        self.assertTrue(any(
            item["field"] == "report_id.format"
            and item["expected"] == "UUIDv4"
            for item in result.mismatches
        ))
        self._assert_result_groups_are_well_formed(result)

    def test_invalid_report_id_and_generated_at_formats_are_detected(self):
        result = check_report(self.observations,
                              replace(self.report, report_id="not-a-uuid",
                                      generated_at="2026-12-13T00:00:00"))
        fields = {x["field"] for x in result.mismatches}
        self.assertIn("report_id.format", fields)
        self.assertIn("generated_at.format", fields)

    def test_checker_does_not_mutate_inputs_read_state_or_touch_files(self):
        before = tuple((x.key, x.value, x.status, x.error, x.evidence_ref)
                       for x in self.observations)
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            before_files = sorted(p.relative_to(root).as_posix() for p in root.rglob("*"))
            with (
                patch("builtins.open", side_effect=AssertionError("file access forbidden")),
                patch("io.open", side_effect=AssertionError("file access forbidden")),
                patch("os.open", side_effect=AssertionError("file access forbidden")),
                patch.object(Path, "open", side_effect=AssertionError("file access forbidden")),
                patch.object(introspection, "collect_observations",
                             side_effect=AssertionError("recollection forbidden")),
                patch.object(introspection, "load_json",
                             side_effect=AssertionError("state read forbidden")),
            ):
                result = check_report(self.observations, self.report)
            after_files = sorted(p.relative_to(root).as_posix() for p in root.rglob("*"))
        after = tuple((x.key, x.value, x.status, x.error, x.evidence_ref)
                      for x in self.observations)
        self.assertEqual(before, after)
        self.assertEqual(before_files, after_files)
        self.assertFalse(result.mismatches)

    def _assert_result_groups_are_well_formed(self, result):
        for group_name, expected_kind in (
            ("matches", "match"),
            ("mismatches", "mismatch"),
            ("unknowns", "unknown"),
            ("unsupported_claims", "unsupported_claim"),
        ):
            for entry in getattr(result, group_name):
                self.assertEqual(entry["kind"], expected_kind)
                self.assertIn("evidence_ref", entry)

    def test_exception_mapping_report_and_entries_never_escape(self):
        report_result = check_report(self.observations, ExplodingMapping())
        self.assertTrue(report_result.mismatches)
        self._assert_result_groups_are_well_formed(report_result)

        hostile_fact_report = replace(
            self.report, facts=(ExplodingMapping(),) + self.report.facts[1:]
        )
        fact_result = check_report(self.observations, hostile_fact_report)
        self.assertTrue(any(x["field"] == "fact.key" for x in fact_result.unsupported_claims))
        self._assert_result_groups_are_well_formed(fact_result)

    def test_hostile_class_accessor_value_is_classified_without_raising(self):
        class HostileClass:
            @property
            def __class__(self):
                raise RuntimeError("class access failed")

        corrupted = replace(self.observations[0])
        object.__setattr__(corrupted, "value", HostileClass())
        result = check_report((corrupted,) + self.observations[1:], self.report)
        self.assertTrue(any(
            item["field"] == "observation.input" for item in result.unknowns
        ))
        self._assert_result_groups_are_well_formed(result)

    def test_oversized_json_array_is_rejected_by_container_limit(self):
        corrupted = self.observations[2]
        object.__setattr__(corrupted, "value", ["disk"] * 4097)
        result = check_report(
            self.observations[:2] + (corrupted,) + self.observations[3:],
            self.report,
        )
        self.assertTrue(any(
            item["field"] == "observation.input" and "JSON value" in item["reason"]
            for item in result.unknowns
        ))
        self._assert_result_groups_are_well_formed(result)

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

        corrupted = replace(self.observations[0])
        object.__setattr__(corrupted, "value", InfiniteMapping())
        result = check_report((corrupted,) + self.observations[1:], self.report)
        self.assertTrue(any(
            item["field"] == "observation.input" and "JSON value" in item["reason"]
            for item in result.unknowns
        ))
        self._assert_result_groups_are_well_formed(result)

    def test_exception_mapping_nested_value_is_a_mismatch_not_a_crash(self):
        hostile_fact = replace(self.report.facts[0], value=ExplodingMapping())
        hostile_report = replace(self.report, facts=(hostile_fact,) + self.report.facts[1:])
        result = check_report(self.observations, hostile_report)
        self.assertTrue(any(
            x["key"] == self.report.facts[0].key and x["field"] == "value"
            for x in result.mismatches
        ))
        self._assert_result_groups_are_well_formed(result)

    def test_iterator_failure_after_partial_batch_is_invalid_and_preserves_partial_evidence(self):
        iterator = ExplodingIterator(self.observations, fail_after=1)
        result = check_report(iterator, self.report)
        self.assertTrue(any(
            x["field"] == "batch_status" and x["expected"] == "invalid"
            for x in result.mismatches
        ))
        self.assertTrue(any(x["field"] == "observation.input" for x in result.unknowns))
        self.assertTrue(result.unsupported_claims)
        self._assert_result_groups_are_well_formed(result)

    def test_unbounded_observation_iterable_is_stopped_at_contract_limit(self):
        def endless():
            while True:
                yield self.observations[0]

        report = build_report(endless(), generated_at=NOW)
        result = check_report(endless(), report)
        self.assertEqual(report.batch_status, "invalid")
        self.assertTrue(any("maximum size" in issue for issue in report.batch_issues))
        self.assertEqual(result.mismatches, ())
        self.assertEqual(result.unsupported_claims, ())
        self.assertTrue(any(
            item["field"] == "observation.input" and "maximum size" in item["reason"]
            for item in result.unknowns
        ))
        self._assert_result_groups_are_well_formed(result)

    def test_iter_creation_failure_is_classified_without_raising(self):
        result = check_report(ExplodingIterable(), self.report)
        self.assertTrue(any(
            x["field"] == "batch_status" and x["expected"] == "invalid"
            for x in result.mismatches
        ))
        self.assertTrue(any(x["field"] == "observation.input" for x in result.unknowns))
        self._assert_result_groups_are_well_formed(result)

    def test_observation_attribute_failure_is_classified_without_raising(self):
        source = self.observations[0]
        hostile = replace(source)
        original_getattribute = Observation.__getattribute__

        def hostile_getattribute(instance, name):
            if instance is hostile and name == "key":
                raise RuntimeError("key accessor failed after construction")
            return original_getattribute(instance, name)

        with patch.object(Observation, "__getattribute__", hostile_getattribute):
            result = check_report((hostile,) + self.observations[1:], self.report)
        self.assertTrue(any(
            x["field"] == "batch_status" and x["expected"] == "invalid"
            for x in result.mismatches
        ))
        self.assertTrue(any(x["field"] == "observation.input" for x in result.unknowns))
        self._assert_result_groups_are_well_formed(result)

    def test_corrupted_unhashable_observation_key_is_invalid_not_an_exception(self):
        corrupted = replace(self.observations[0])
        object.__setattr__(corrupted, "key", [])
        records = (corrupted,) + self.observations[1:]
        result = check_report(records, self.report)
        self.assertTrue(any(
            x["field"] == "batch_status" and x["expected"] == "invalid"
            for x in result.mismatches
        ))
        self.assertTrue(any(x["field"] == "observation.input" for x in result.unknowns))
        self._assert_result_groups_are_well_formed(result)

    def test_duplicate_observation_key_is_invalid_and_missing_key_is_recorded(self):
        duplicate_batch = self.observations[:-1] + (
            replace(self.observations[-1], key=self.observations[0].key),
        )
        duplicate_report = build_report(duplicate_batch, generated_at=NOW)
        duplicate_result = check_report(duplicate_batch, duplicate_report)
        self.assertEqual(duplicate_result.mismatches, ())
        self.assertEqual(duplicate_result.unsupported_claims, ())
        self.assertTrue(any(
            x["field"] == "batch_status" and x["expected"] == "invalid"
            for x in duplicate_result.matches
        ))
        self.assertTrue(any(
            x["field"] == "batch_issues" and "duplicate keys" in x["expected"][0]
            for x in duplicate_result.matches
        ))
        self._assert_result_groups_are_well_formed(duplicate_result)

        incomplete_batch = self.observations[:-1]
        incomplete_report = build_report(incomplete_batch, generated_at=NOW)
        incomplete_result = check_report(incomplete_batch, incomplete_report)
        self.assertEqual(incomplete_result.mismatches, ())
        self.assertEqual(incomplete_result.unsupported_claims, ())
        self.assertEqual(
            sum(x["key"] == self.observations[-1].key for x in incomplete_result.unknowns),
            1,
        )
        self._assert_result_groups_are_well_formed(incomplete_result)

    def test_duplicate_report_claim_is_not_double_classified(self):
        duplicated = self.report.facts + (self.report.facts[0],)
        result = check_report(self.observations, replace(self.report, facts=duplicated))
        duplicate_entries = [
            x for x in result.mismatches
            if x["key"] == self.report.facts[0].key and x["field"] == "fact.key"
        ]
        self.assertEqual(len(duplicate_entries), 1)
        self.assertFalse(any(
            x["key"] == self.report.facts[0].key and x["field"] == "fact.key"
            for x in result.unsupported_claims
        ))
        self._assert_result_groups_are_well_formed(result)

    def test_all_four_result_groups_keep_their_distinct_contracts(self):
        records = make_batch({KEYS[0]: ("stale", "expired")})
        report = build_report(records, generated_at=NOW)
        forged_unknown = {"key": "invented.key", "status": "stale",
                          "reason": "forged", "evidence_ref": None}
        changed_unknown = replace(report.unknowns[0], reason="tampered reason")
        tampered_unknown = replace(
            report, unknowns=(changed_unknown,) + report.unknowns[1:] + (forged_unknown,)
        )
        result = check_report(records, tampered_unknown)
        self.assertTrue(result.matches)
        self.assertTrue(result.mismatches)
        self.assertTrue(result.unknowns)
        self.assertTrue(result.unsupported_claims)
        self._assert_result_groups_are_well_formed(result)

    def test_incomplete_unknowns_keep_expected_key_order_across_statuses(self):
        records = list(self.observations)
        records = [item for item in records if item.key != KEYS[0]]
        stale = next(item for item in records if item.key == KEYS[5])
        object.__setattr__(stale, "status", "stale")
        object.__setattr__(stale, "error", "stale evidence")
        report = build_report(tuple(records), generated_at=NOW)
        self.assertEqual(report.batch_status, "incomplete")
        self.assertEqual(
            [item.key for item in report.unknowns],
            [KEYS[0], KEYS[5]],
        )
        result = check_report(tuple(records), report)
        self.assertEqual(
            [item["key"] for item in result.unknowns if item["field"] == "source_status"],
            [KEYS[0], KEYS[5]],
        )
        self.assertEqual(result.mismatches, ())
        self._assert_result_groups_are_well_formed(result)

    def test_invalid_batch_unknowns_are_stable_under_input_reordering(self):
        records = list(self.observations)
        for index, key in ((0, KEYS[0]), (5, KEYS[5])):
            item = records[index]
            object.__setattr__(item, "status", "stale")
            object.__setattr__(item, "error", f"stale evidence for {key}")
        unknown_key = replace(records[0], observation_id=str(uuid.UUID(int=202, version=4)))
        object.__setattr__(unknown_key, "key", "invented.order")
        first_batch = tuple(records) + (unknown_key,)
        second_batch = tuple(reversed(first_batch))
        first_report = build_report(first_batch, generated_at=NOW)
        second_report = build_report(second_batch, generated_at=NOW)
        self.assertEqual(first_report.unknowns, second_report.unknowns)
        self.assertEqual(
            [item.key for item in first_report.unknowns],
            [KEYS[0], KEYS[5]],
        )
        first_result = check_report(first_batch, first_report)
        second_result = check_report(second_batch, second_report)
        first_status_keys = [
            item["key"] for item in first_result.unknowns
            if item["field"] == "source_status"
        ]
        second_status_keys = [
            item["key"] for item in second_result.unknowns
            if item["field"] == "source_status"
        ]
        self.assertEqual(
            [key for key in first_status_keys if key in KEYS],
            [KEYS[0], KEYS[5]],
        )
        self.assertEqual(first_status_keys, second_status_keys)
        self.assertEqual(first_result.mismatches, ())
        self.assertEqual(second_result.mismatches, ())
        self._assert_result_groups_are_well_formed(first_result)
        self._assert_result_groups_are_well_formed(second_result)

    def test_duplicate_key_ok_then_non_ok_keeps_first_non_ok_evidence(self):
        duplicate = replace(
            self.observations[0],
            observation_id=str(uuid.UUID(int=101, version=4)),
            status="stale",
            error="later stale evidence",
        )
        records = self.observations + (duplicate,)
        report = build_report(records, generated_at=NOW)
        matching = [item for item in report.unknowns if item.key == KEYS[0]]
        self.assertEqual(len(matching), 1)
        self.assertEqual(matching[0].status, "stale")
        self.assertEqual(matching[0].reason, "later stale evidence")
        result = check_report(records, report)
        self.assertEqual(result.mismatches, ())
        self.assertEqual(result.unsupported_claims, ())
        self.assertEqual(sum(item["key"] == KEYS[0] for item in result.unknowns), 1)
        self._assert_result_groups_are_well_formed(result)

    def test_duplicate_non_ok_observation_key_matches_checker_deduplication(self):
        first = replace(self.observations[0], status="stale",
                        value=self.observations[0].value,
                        error="original stale evidence")
        duplicate = replace(first, observation_id=str(uuid.UUID(int=100, version=4)),
                            error="duplicate stale evidence",
                            evidence_ref="duplicate-evidence")
        records = (first,) + self.observations[1:] + (duplicate,)
        report = build_report(records, generated_at=NOW)
        matching = [item for item in report.unknowns if item.key == KEYS[0]]
        self.assertEqual(len(matching), 1)
        self.assertEqual(matching[0].reason, "original stale evidence")
        result = check_report(records, report)
        self.assertEqual(result.mismatches, ())
        self.assertEqual(result.unsupported_claims, ())
        self.assertEqual(sum(item["key"] == KEYS[0] for item in result.unknowns), 1)
        self._assert_result_groups_are_well_formed(result)

    def test_invalid_batch_variants_are_consistently_reconstructed(self):
        empty = ()
        unknown_key_item = replace(self.observations[-1])
        object.__setattr__(unknown_key_item, "key", "invented.key")
        unknown_key = self.observations[:-1] + (unknown_key_item,)
        mixed_cycle_item = replace(self.observations[0])
        object.__setattr__(mixed_cycle_item, "cycle", mixed_cycle_item.cycle + 1)
        mixed_cycle = (mixed_cycle_item,) + self.observations[1:]

        mixed_schema_item = replace(self.observations[0])
        object.__setattr__(mixed_schema_item, "schema_version", "9.9")
        mixed_schema = (mixed_schema_item,) + self.observations[1:]

        mixed_time_item = replace(self.observations[0])
        object.__setattr__(mixed_time_item, "observed_at", "2026-12-13T00:00:01+00:00")
        mixed_time = (mixed_time_item,) + self.observations[1:]

        for name, records in (
            ("empty", empty),
            ("unknown_key", unknown_key),
            ("mixed_cycle", mixed_cycle),
            ("mixed_schema", mixed_schema),
            ("mixed_observed_at", mixed_time),
        ):
            with self.subTest(batch=name):
                report = build_report(records, generated_at=NOW)
                result = check_report(records, report)
                self.assertTrue(any(
                    x["field"] == "batch_status" and x["expected"] == "invalid"
                    for x in result.matches
                ))
                if name == "unknown_key":
                    source_key_claims = [
                        item for item in result.unsupported_claims
                        if item["field"] == "observation.key"
                    ]
                    self.assertEqual(len(source_key_claims), 1)
                    self.assertEqual(
                        source_key_claims[0]["evidence_ref"],
                        self.observations[-1].evidence_ref,
                    )
                    self.assertFalse(any(
                        item["field"] == "source_status" for item in result.unknowns
                    ))
                else:
                    self.assertEqual(result.unsupported_claims, ())
                self.assertEqual(result.mismatches, ())
                self._assert_result_groups_are_well_formed(result)

        stale_unknown_item = replace(self.observations[-1], status="stale",
                                     error="unknown key stale evidence")
        object.__setattr__(stale_unknown_item, "key", "invented.stale")
        stale_unknown_batch = self.observations[:-1] + (stale_unknown_item,)
        stale_unknown_report = build_report(stale_unknown_batch, generated_at=NOW)
        self.assertFalse(any(
            item.key == "invented.stale" for item in stale_unknown_report.unknowns
        ))
        stale_unknown_result = check_report(stale_unknown_batch, stale_unknown_report)
        self.assertEqual(stale_unknown_result.mismatches, ())
        self.assertTrue(any(
            item["key"] == "invented.stale" and item["field"] == "source_status"
            and item["evidence_ref"] == stale_unknown_item.evidence_ref
            for item in stale_unknown_result.unknowns
        ))
        self.assertTrue(any(
            item["key"] == "invented.stale" and item["field"] == "observation.key"
            and item["evidence_ref"] == stale_unknown_item.evidence_ref
            for item in stale_unknown_result.unsupported_claims
        ))
        self._assert_result_groups_are_well_formed(stale_unknown_result)

    def test_report_entry_collections_are_bounded_before_classification(self):
        entry_limit = 2 * len(KEYS)

        boundary_facts = (self.report.facts[0],) * entry_limit
        boundary_facts_report = replace(self.report, facts=boundary_facts)
        boundary_facts_result = check_report(self.observations, boundary_facts_report)
        self.assertFalse(any(
            item["field"] == "facts.count" for item in boundary_facts_result.mismatches
        ))

        oversized_facts = list(self.report.facts) + [self.report.facts[0]] * (len(KEYS) + 3)
        facts_report = replace(self.report, facts=tuple(oversized_facts))
        facts_result = check_report(self.observations, facts_report)
        self.assertTrue(any(
            item["field"] == "facts.count" for item in facts_result.mismatches
        ))

        stale = replace(self.observations[0], status="stale", error="stale evidence")
        stale_observations = (stale,) + self.observations[1:]
        stale_report = build_report(stale_observations, generated_at=NOW)

        boundary_unknowns = (stale_report.unknowns[0],) * entry_limit
        boundary_unknowns_report = replace(stale_report, unknowns=boundary_unknowns)
        boundary_unknowns_result = check_report(stale_observations, boundary_unknowns_report)
        self.assertFalse(any(
            item["field"] == "unknowns.count"
            for item in boundary_unknowns_result.mismatches
        ))

        oversized_unknowns = list(stale_report.unknowns) + [stale_report.unknowns[0]] * (2 * len(KEYS) + 3)
        unknowns_report = replace(stale_report, unknowns=tuple(oversized_unknowns))
        unknowns_result = check_report(stale_observations, unknowns_report)
        self.assertTrue(any(
            item["field"] == "unknowns.count" for item in unknowns_result.mismatches
        ))

    def test_report_value_comparison_has_an_independent_depth_limit(self):
        nested_list_left = True
        nested_list_right = False
        nested_mapping_left = "leaf"
        nested_mapping_right = "other"
        for _ in range(256):
            nested_list_left = [nested_list_left]
            nested_list_right = [nested_list_right]
            nested_mapping_left = {"nested": nested_mapping_left}
            nested_mapping_right = {"nested": nested_mapping_right}

        previous_limit = sys.getrecursionlimit()
        try:
            sys.setrecursionlimit(150)
            self.assertFalse(_strict_equal(nested_list_left, nested_list_right))
            self.assertFalse(_strict_equal(nested_mapping_left, nested_mapping_right))
        finally:
            sys.setrecursionlimit(previous_limit)

    def test_deeply_nested_list_value_is_rejected_by_json_depth_limit(self):
        corrupted = replace(self.observations[0])
        deeply_nested = True
        for _ in range(129):
            deeply_nested = [deeply_nested]
        object.__setattr__(corrupted, "value", deeply_nested)
        result = check_report((corrupted,) + self.observations[1:], self.report)
        self.assertTrue(any(
            item["field"] == "observation.input" and "JSON value" in item["reason"]
            for item in result.unknowns
        ))
        self._assert_result_groups_are_well_formed(result)

    def test_deeply_nested_mapping_value_is_classified_without_recursion_escape(self):
        corrupted = replace(self.observations[0])
        deeply_nested = {}
        for _ in range(1200):
            deeply_nested = {"nested": deeply_nested}
        object.__setattr__(corrupted, "value", deeply_nested)
        previous_limit = sys.getrecursionlimit()
        try:
            sys.setrecursionlimit(150)
            result = check_report((corrupted,) + self.observations[1:], self.report)
        finally:
            sys.setrecursionlimit(previous_limit)
        self.assertTrue(any(
            x["field"] == "observation.input" and "JSON value" in x["reason"]
            for x in result.unknowns
        ))
        self.assertTrue(any(
            x["field"] == "batch_status" and x["expected"] == "invalid"
            for x in result.mismatches
        ))
        self._assert_result_groups_are_well_formed(result)

    def test_non_ok_value_and_error_semantics_match_i1_contract(self):
        invalid_cases = (
            ("missing", True, "missing value must be None"),
            ("error", True, "error value must be None"),
            ("unsupported", True, "unsupported value must be None"),
            ("stale", True, None),
            ("ok", True, "ok cannot carry an error"),
        )
        for status, value, error in invalid_cases:
            with self.subTest(status=status, error=error):
                corrupted = replace(self.observations[0])
                object.__setattr__(corrupted, "status", status)
                object.__setattr__(corrupted, "value", value)
                object.__setattr__(corrupted, "error", error)
                records = (corrupted,) + self.observations[1:]
                report = build_report(records, generated_at=NOW)
                result = check_report(records, report)
                self.assertTrue(any(
                    item["field"] == "observation.input" for item in result.unknowns
                ))
                self.assertTrue(any(
                    item["field"] == "batch_status" and item["expected"] == "invalid"
                    for item in result.matches
                ))
                self.assertEqual(result.mismatches, ())
                self._assert_result_groups_are_well_formed(result)

        stale = replace(self.observations[0], status="stale", error="stale but valued")
        stale_records = (stale,) + self.observations[1:]
        stale_report = build_report(stale_records, generated_at=NOW)
        stale_result = check_report(stale_records, stale_report)
        self.assertEqual(stale_report.batch_status, "complete")
        self.assertEqual(stale_result.mismatches, ())
        self.assertEqual(stale_result.unsupported_claims, ())
        self.assertEqual(sum(
            item["key"] == KEYS[0] for item in stale_result.unknowns
        ), 1)
        self._assert_result_groups_are_well_formed(stale_result)

    def test_error_and_evidence_ref_type_corruption_matches_report_builder(self):
        for field, value in (("error", 123), ("evidence_ref", [])):
            with self.subTest(field=field):
                corrupted = replace(self.observations[0])
                object.__setattr__(corrupted, field, value)
                records = (corrupted,) + self.observations[1:]
                report = build_report(records, generated_at=NOW)
                result = check_report(records, report)
                self.assertTrue(any(
                    item["field"] == "observation.input" for item in result.unknowns
                ))
                self.assertTrue(any(
                    item["field"] == "batch_status" and item["expected"] == "invalid"
                    for item in result.matches
                ))
                self.assertEqual(result.mismatches, ())
                self.assertEqual(result.unsupported_claims, ())
                self._assert_result_groups_are_well_formed(result)

    def test_corrupted_observation_status_schema_and_values_make_batch_invalid(self):
        corruptions = []

        invalid_status = replace(self.observations[0])
        object.__setattr__(invalid_status, "status", [])
        corruptions.append(("status", invalid_status))

        invalid_schema = replace(self.observations[0])
        object.__setattr__(invalid_schema, "schema_version", "9.9")
        corruptions.append(("schema_version", invalid_schema))

        cyclic_value = replace(self.observations[0])
        cycle = []
        cycle.append(cycle)
        object.__setattr__(cyclic_value, "value", cycle)
        corruptions.append(("cyclic_value", cyclic_value))

        hostile_value = replace(self.observations[0])
        object.__setattr__(hostile_value, "value", ExplodingMapping())
        corruptions.append(("exception_mapping_value", hostile_value))

        wrong_field_type = replace(self.observations[0])
        object.__setattr__(wrong_field_type, "value", "true")
        corruptions.append(("wrong_field_type", wrong_field_type))

        invalid_source = replace(self.observations[0])
        object.__setattr__(invalid_source, "source", "forged.source")
        corruptions.append(("source", invalid_source))

        invalid_id = replace(self.observations[0])
        object.__setattr__(invalid_id, "observation_id", "not-a-uuid")
        corruptions.append(("observation_id", invalid_id))

        for name, corrupted in corruptions:
            with self.subTest(corruption=name):
                records = (corrupted,) + self.observations[1:]
                report = build_report(records, generated_at=NOW)
                result = check_report(records, report)
                self.assertTrue(any(
                    x["field"] == "batch_status" and x["expected"] == "invalid"
                    for x in result.matches
                ))
                self.assertTrue(any(x["field"] == "observation.input" for x in result.unknowns))
                self.assertEqual(result.mismatches, ())
                self.assertEqual(result.unsupported_claims, ())
                self._assert_result_groups_are_well_formed(result)


if __name__ == "__main__":
    unittest.main()
