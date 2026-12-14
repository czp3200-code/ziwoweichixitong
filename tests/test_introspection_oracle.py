"""I3-T01 .. I3-T40: independent Oracle provenance, comparison, and isolation."""
import unittest
from dataclasses import FrozenInstanceError, replace
from datetime import datetime, timedelta, timezone
from types import MappingProxyType
from unittest.mock import patch

from src.core import introspection, loop
from src.core.introspection import SCHEMA_VERSION
from src.core.introspection_oracle import OracleEvidence, evaluate_oracle
from src.core.introspection_report import (
    Fact, IntrospectionReport, REPORT_SCHEMA_VERSION, Unknown,
)


NOW = datetime(2026, 12, 13, 12, 0, tzinfo=timezone.utc)
STAMP = "2026-12-13T11:59:00+00:00"


def report(value=True, *, key="system.alive", batch_status="complete", facts=None):
    if facts is None:
        facts = (
            Fact(
                key=key, value=value, cycle=1, schema_version=SCHEMA_VERSION,
                observed_at=STAMP, evidence_ref="state/snapshot.json@2026-12-13T11:59:00+00:00",
            ),
        )
    return IntrospectionReport(
        report_schema_version=REPORT_SCHEMA_VERSION,
        report_id="00000000-0000-4000-8000-000000000003",
        generated_at=STAMP,
        source_cycle=1,
        source_observed_at=STAMP,
        source_evidence=("state/snapshot.json@2026-12-13T11:59:00+00:00",),
        facts=tuple(facts),
        unknowns=(),
        inferences=(),
        model_status="not_requested",
        batch_status=batch_status,
        batch_issues=(),
    )


# TEST-ONLY helper: this verifier checks a caller-provided source_id string.
# It does not create or validate a signature and must never be treated as a
# production authenticity implementation.
def evidence(value=True, *, key="system.alive", evidence_id="e-1",
             source_id="independent.sensor", observed_at=STAMP,
             evidence_ref="sensor://device-a/reading/1"):
    return OracleEvidence(
        evidence_id=evidence_id,
        source_id=source_id,
        observed_at=observed_at,
        key=key,
        value=value,
        evidence_ref=evidence_ref,
    )


class ExplodingIterable:
    def __iter__(self):
        raise RuntimeError("evidence source unavailable")


class OracleTests(unittest.TestCase):
    def evaluate(self, target=None, records=None, **kwargs):
        policy = {
            "trusted_source_ids": {"independent.sensor"},
            "evidence_verifier": lambda item: item.source_id == "independent.sensor",
            "now": NOW,
            "max_age": timedelta(minutes=5),
            "max_report_age": timedelta(minutes=5),
        }
        policy.update(kwargs)
        return evaluate_oracle(
            target or report(),
            [evidence()] if records is None else records,
            **policy,
        )

    def test_i3_t01_independent_matching_evidence_matches(self):
        result = self.evaluate()
        self.assertEqual(len(result.matches), 1)
        self.assertEqual(result.matches[0]["kind"], "match")
        self.assertEqual(result.matches[0]["report_id"], "00000000-0000-4000-8000-000000000003")
        self.assertFalse(result.mismatches)
        self.assertFalse(result.unknowns)

    def test_i3_t02_independent_conflicting_evidence_mismatches(self):
        result = self.evaluate(records=[evidence(False)])
        self.assertEqual(len(result.mismatches), 1)
        self.assertEqual(result.mismatches[0]["kind"], "mismatch")
        self.assertFalse(result.matches)

    def test_i3_t03_snapshot_sources_never_become_independent(self):
        records = [
            evidence(source_id="loop.snapshot"),
        ]
        result = self.evaluate(records=records,
                               trusted_source_ids={"loop.snapshot", "independent.sensor"})
        self.assertFalse(result.matches)
        self.assertTrue(any("reuses the supervised snapshot source" in item["reason"]
                            for item in result.unknowns))

        copied = evidence(evidence_ref="state/snapshot.json@2026-12-13T11:59:00+00:00")
        result = self.evaluate(records=[copied])
        self.assertFalse(result.matches)
        self.assertTrue(result.unknowns)

    def test_i3_t04_unregistered_source_is_unknown(self):
        result = self.evaluate(records=[evidence(source_id="unregistered.sensor")])
        self.assertFalse(result.matches)
        self.assertTrue(result.unknowns)

    def test_i3_t05_missing_or_empty_source_registry_fails_closed(self):
        for registry in (None, set()):
            with self.subTest(registry=registry):
                result = self.evaluate(trusted_source_ids=registry)
                self.assertFalse(result.matches)
                self.assertTrue(result.unknowns)

    def test_i3_t06_expired_evidence_is_unknown(self):
        old = (NOW - timedelta(minutes=6)).isoformat()
        result = self.evaluate(records=[evidence(observed_at=old)])
        self.assertFalse(result.matches)
        self.assertTrue(any("expired" in item["reason"] for item in result.unknowns))

    def test_i3_t07_future_evidence_is_unknown(self):
        future = (NOW + timedelta(seconds=1)).isoformat()
        result = self.evaluate(records=[evidence(observed_at=future)])
        self.assertFalse(result.matches)
        self.assertTrue(any("future" in item["reason"] for item in result.unknowns))

    def test_i3_t08_naive_evidence_timestamp_is_rejected(self):
        with self.assertRaises(ValueError):
            evidence(observed_at="2026-12-13T11:59:00")

    def test_i3_t09_duplicate_evidence_ids_are_unknown(self):
        records = [
            evidence(evidence_id="duplicate"),
            evidence(False, evidence_id="duplicate"),
        ]
        result = self.evaluate(records=records)
        self.assertFalse(result.matches)
        self.assertFalse(result.mismatches)
        self.assertEqual(len(result.unknowns), 2)
        self.assertTrue(all("duplicate evidence_id" in item["reason"]
                            for item in result.unknowns))

    def test_i3_t10_conflicting_independent_sources_are_unknown(self):
        records = [
            evidence(True, evidence_id="e-1", source_id="independent.sensor"),
            evidence(False, evidence_id="e-2", source_id="independent.sensor"),
        ]
        result = self.evaluate(records=records)
        self.assertFalse(result.matches)
        self.assertFalse(result.mismatches)
        self.assertEqual(len(result.unknowns), 2)
        self.assertTrue(all("conflicts" in item["reason"] for item in result.unknowns))

    def test_i3_t11_invalid_report_bool_int_claim_is_unsupported(self):
        result = self.evaluate(target=report(1), records=[evidence(True)])
        self.assertFalse(result.matches)
        self.assertFalse(result.mismatches)
        self.assertEqual(len(result.unsupported_claims), 1)

    def test_i3_t12_array_order_is_significant(self):
        fact = Fact(
            key="boundary.present", value=["disk", "memory"], cycle=1,
            schema_version=SCHEMA_VERSION, observed_at=STAMP,
            evidence_ref="state/snapshot.json@2026-12-13T11:59:00+00:00",
        )
        target = report(facts=(fact,))
        record = evidence(
            ["memory", "disk"], key="boundary.present",
            evidence_ref="sensor://inventory/reading/1",
        )
        result = self.evaluate(target=target, records=[record])
        self.assertFalse(result.matches)
        self.assertEqual(len(result.mismatches), 1)

    def test_i3_t13_incomplete_report_never_matches(self):
        result = self.evaluate(target=report(batch_status="incomplete"))
        self.assertFalse(result.matches)
        self.assertTrue(result.unknowns)

    def test_i3_t14_unsupported_report_claim_is_separated(self):
        target = report(key="invented.fact")
        result = self.evaluate(target=target)
        self.assertFalse(result.matches)
        self.assertEqual(len(result.unsupported_claims), 1)
        self.assertEqual(result.unsupported_claims[0]["kind"], "unsupported_claim")

    def test_i3_t15_missing_policy_or_unavailable_evidence_fails_closed(self):
        result = evaluate_oracle(report(), [evidence()])
        self.assertFalse(result.matches)
        self.assertTrue(result.unknowns)

        result = evaluate_oracle(
            report(), ExplodingIterable(),
            trusted_source_ids={"independent.sensor"},
            now=NOW, max_age=timedelta(minutes=5),
        )
        self.assertFalse(result.matches)
        self.assertTrue(result.unknowns)

    def test_i3_t16_oracle_does_not_read_files_collect_observations_or_run_cycle(self):
        with (
            patch("builtins.open", side_effect=AssertionError("file access forbidden")),
            patch("io.open", side_effect=AssertionError("file access forbidden")),
            patch("os.open", side_effect=AssertionError("file access forbidden")),
            patch.object(introspection, "collect_observations",
                         side_effect=AssertionError("I1 recollection forbidden")),
            patch.object(loop, "cycle",
                         side_effect=AssertionError("supervisor cycle forbidden")),
        ):
            result = self.evaluate()
        self.assertEqual(len(result.matches), 1)

    def test_i3_t17_report_unknowns_remain_unknown(self):
        target = replace(
            report(),
            unknowns=(
                Unknown(
                    key="metabolism.mem_available_mb", status="stale",
                    reason="source snapshot expired", evidence_ref="state/snapshot.json",
                ),
            ),
        )
        result = self.evaluate(target=target)
        self.assertEqual(len(result.matches), 1)
        self.assertTrue(any(
            item["key"] == "metabolism.mem_available_mb"
            and item["kind"] == "unknown"
            and "expired" in item["reason"]
            for item in result.unknowns
        ))

    def test_i3_t18_stale_report_generation_is_unknown(self):
        stale_time = (NOW - timedelta(minutes=6)).isoformat()
        target = replace(report(), generated_at=stale_time)
        result = self.evaluate(target=target)
        self.assertFalse(result.matches)
        self.assertTrue(any("report is expired" in item["reason"]
                            for item in result.unknowns))

    def test_i3_t19_stale_report_fact_is_unknown(self):
        stale_time = (NOW - timedelta(minutes=6)).isoformat()
        fact = Fact(
            key="system.alive", value=True, cycle=1,
            schema_version=SCHEMA_VERSION, observed_at=stale_time,
            evidence_ref="state/snapshot.json@2026-12-13T11:54:00+00:00",
        )
        result = self.evaluate(target=report(facts=(fact,)))
        self.assertFalse(result.matches)
        self.assertTrue(any("report fact is expired" in item["reason"]
                            for item in result.unknowns))

    def test_i3_t20_duplicate_report_facts_are_unknown(self):
        target = report(facts=report().facts + report().facts)
        result = self.evaluate(target=target)
        self.assertFalse(result.matches)
        self.assertTrue(any("duplicate facts" in item["reason"]
                            for item in result.unknowns))

    def test_i3_t21_unvalidated_report_object_is_unknown(self):
        result = evaluate_oracle(
            {"report_id": "forged", "batch_status": "complete", "facts": []},
            [evidence()], trusted_source_ids={"independent.sensor"},
            now=NOW, max_age=timedelta(minutes=5),
        )
        self.assertFalse(result.matches)
        self.assertTrue(result.unknowns)

    def test_i3_t22_report_fact_reference_must_be_in_source_evidence(self):
        fact = replace(report().facts[0], evidence_ref="sensor://unlisted/reference")
        target = report(facts=(fact,))
        result = self.evaluate(target=target)
        self.assertFalse(result.matches)
        self.assertTrue(any("absent from report source_evidence" in item["reason"]
                            for item in result.unknowns))

    def test_i3_t23_report_fact_cycle_must_match_report_cycle(self):
        fact = replace(report().facts[0], cycle=2)
        result = self.evaluate(target=report(facts=(fact,)))
        self.assertFalse(result.matches)
        self.assertTrue(any("cycle differs" in item["reason"]
                            for item in result.unknowns))

    def test_i3_t24_report_fact_time_must_match_report_source_time(self):
        changed = (NOW - timedelta(minutes=2)).isoformat()
        fact = replace(report().facts[0], observed_at=changed)
        result = self.evaluate(target=report(facts=(fact,)))
        self.assertFalse(result.matches)
        self.assertTrue(any("observed_at differs" in item["reason"]
                            for item in result.unknowns))

    def test_i3_t25_invalid_report_uuid_fails_closed(self):
        target = replace(report(), report_id="not-a-uuid")
        result = self.evaluate(target=target)
        self.assertFalse(result.matches)
        self.assertTrue(result.unknowns)

    def test_i3_t26_known_key_with_invalid_value_is_unsupported(self):
        fact = replace(report().facts[0], value="yes")
        result = self.evaluate(target=report(facts=(fact,)))
        self.assertFalse(result.matches)
        self.assertEqual(len(result.unsupported_claims), 1)

    def test_i3_t27_frozen_report_array_matches_independent_array(self):
        fact = Fact(
            key="boundary.present", value=("disk", "memory"), cycle=1,
            schema_version=SCHEMA_VERSION, observed_at=STAMP,
            evidence_ref="state/snapshot.json@2026-12-13T11:59:00+00:00",
        )
        record = evidence(
            ["disk", "memory"], key="boundary.present",
            evidence_ref="sensor://inventory/reading/3",
        )
        result = self.evaluate(target=report(facts=(fact,)), records=[record])
        self.assertEqual(len(result.matches), 1)
        self.assertFalse(result.unsupported_claims)

    def test_i3_t28_int_and_float_are_not_equal(self):
        fact = Fact(
            key="metabolism.disk_free_gb", value=1, cycle=1,
            schema_version=SCHEMA_VERSION, observed_at=STAMP,
            evidence_ref="state/snapshot.json@2026-12-13T11:59:00+00:00",
        )
        record = evidence(
            1.0, key="metabolism.disk_free_gb",
            evidence_ref="sensor://storage/reading/1",
        )
        result = self.evaluate(target=report(facts=(fact,)), records=[record])
        self.assertFalse(result.matches)
        self.assertEqual(len(result.mismatches), 1)

    def test_i3_t29_missing_authenticity_verifier_fails_closed(self):
        result = evaluate_oracle(
            report(), [evidence()],
            trusted_source_ids={"independent.sensor"},
            now=NOW, max_age=timedelta(minutes=5),
            max_report_age=timedelta(minutes=5),
        )
        self.assertFalse(result.matches)
        self.assertTrue(any("authenticity verifier is unavailable" in item["reason"]
                            for item in result.unknowns))

    def test_i3_t30_rejected_authenticity_verification_is_unknown(self):
        result = self.evaluate(evidence_verifier=lambda item: False)
        self.assertFalse(result.matches)
        self.assertTrue(any("authenticity was not verified" in item["reason"]
                            for item in result.unknowns))

    def test_i3_t44_verifier_requires_exact_boolean_true(self):
        class Truthy:
            def __bool__(self):
                return True

        for accepted in (1, "true", Truthy()):
            with self.subTest(accepted_type=type(accepted).__name__):
                result = self.evaluate(evidence_verifier=lambda item, value=accepted: value)
                self.assertFalse(result.matches)
                self.assertTrue(any(
                    "authenticity was not verified" in item["reason"]
                    for item in result.unknowns
                ))

    def test_i3_t45_untrusted_source_is_rejected_before_verifier_call(self):
        calls = []
        result = self.evaluate(
            records=[evidence(source_id="unregistered.sensor")],
            evidence_verifier=lambda item: calls.append(item) or True,
        )
        self.assertFalse(result.matches)
        self.assertEqual(calls, [])
        self.assertTrue(result.unknowns)

    def test_i3_t31_authenticity_verifier_exception_is_unknown(self):
        def broken_verifier(item):
            raise RuntimeError("verifier unavailable")
        result = self.evaluate(evidence_verifier=broken_verifier)
        self.assertFalse(result.matches)
        self.assertTrue(any("authenticity verification failed" in item["reason"]
                            for item in result.unknowns))

    def test_i3_t32_report_and_evidence_freshness_limits_are_independent(self):
        report_age = timedelta(minutes=20)
        evidence_age = timedelta(minutes=2)
        result = evaluate_oracle(
            report(), [evidence()],
            trusted_source_ids={"independent.sensor"},
            evidence_verifier=lambda item: True,
            now=NOW, max_age=evidence_age, max_report_age=report_age,
        )
        self.assertEqual(len(result.matches), 1)

        expired_evidence = evidence(observed_at=(NOW - timedelta(minutes=3)).isoformat())
        result = evaluate_oracle(
            report(), [expired_evidence],
            trusted_source_ids={"independent.sensor"},
            evidence_verifier=lambda item: True,
            now=NOW, max_age=evidence_age, max_report_age=report_age,
        )
        self.assertFalse(result.matches)
        self.assertTrue(result.unknowns)

    def test_i3_t33_same_report_key_cannot_be_fact_and_unknown(self):
        target = replace(
            report(),
            unknowns=(
                Unknown(
                    key="system.alive", status="stale",
                    reason="same key marked unknown", evidence_ref="state/snapshot.json",
                ),
            ),
        )
        result = self.evaluate(target=target)
        self.assertFalse(result.matches)
        self.assertTrue(any("both fact and unknown" in item["reason"]
                            for item in result.unknowns))

    def test_i3_t34_normalized_snapshot_aliases_are_rejected(self):
        alias = evidence(source_id=" LOOP.SNAPSHOT ")
        result = self.evaluate(
            records=[alias],
            trusted_source_ids={" LOOP.SNAPSHOT ", "independent.sensor"},
        )
        self.assertFalse(result.matches)
        self.assertTrue(result.unknowns)

        encoded = evidence(
            evidence_ref="sensor://device-a/state%252Fsnapshot.json%2540latest",
        )
        result = self.evaluate(records=[encoded])
        self.assertFalse(result.matches)
        self.assertTrue(result.unknowns)

    def test_i3_t35_embedded_snapshot_source_alias_is_rejected(self):
        alias = evidence(source_id="vendor.loop.snapshot.mirror")
        result = self.evaluate(
            records=[alias],
            trusted_source_ids={"vendor.loop.snapshot.mirror", "independent.sensor"},
        )
        self.assertFalse(result.matches)
        self.assertTrue(result.unknowns)

    def test_i3_t46_supervised_evidence_is_rejected_before_verifier_call(self):
        cases = (
            evidence(source_id="loop.snapshot"),
            evidence(evidence_ref="sensor://device-a/state%252Fsnapshot.json%2540latest"),
        )
        for candidate in cases:
            calls = []
            result = self.evaluate(
                records=[candidate],
                trusted_source_ids={"loop.snapshot", "independent.sensor"},
                evidence_verifier=lambda item: calls.append(item) or True,
            )
            with self.subTest(source_id=candidate.source_id, evidence_ref=candidate.evidence_ref):
                self.assertFalse(result.matches)
                self.assertEqual(calls, [])
                self.assertTrue(any(
                    "reuses the supervised snapshot source" in item["reason"]
                    for item in result.unknowns
                ))

    def test_i3_t47_deeply_encoded_snapshot_reference_is_rejected_before_verifier_call(self):
        # Seven decoding layers previously left a residual escape after the
        # five-pass normalizer, allowing the snapshot marker to evade detection.
        candidate = evidence(
            evidence_ref="sensor://device-a/%25252525252573napshot%2525252525252Ejson",
        )
        calls = []
        result = self.evaluate(
            records=[candidate],
            evidence_verifier=lambda item: calls.append(item) or True,
        )
        self.assertFalse(result.matches)
        self.assertEqual(calls, [])
        self.assertTrue(any(
            "reuses the supervised snapshot source" in item["reason"]
            for item in result.unknowns
        ))

    def test_i3_t36_complete_report_with_batch_issues_is_unknown(self):
        target = replace(report(), batch_issues=("inconsistent batch metadata",))
        result = self.evaluate(target=target)
        self.assertFalse(result.matches)
        self.assertTrue(any("contains batch_issues" in item["reason"]
                            for item in result.unknowns))

    def test_i3_t37_all_stale_report_produces_only_unknowns(self):
        stale_keys = (
            "system.alive", "system.beats", "boundary.present", "boundary.missing",
            "metabolism.disk_free_gb", "metabolism.mem_available_mb",
            "metabolism.hungry", "drives.survival.level", "drives.curiosity.level",
            "drives.connection.level", "needs", "pacemaker.interval_seconds",
            "pacemaker.load", "pacemaker.action", "dependencies.solo",
            "identity.anchors_ok",
        )
        stale_unknowns = tuple(
            Unknown(
                key=key, status="stale",
                reason="snapshot source expired", evidence_ref="state/snapshot.json",
            )
            for key in stale_keys
        )
        target = replace(report(), facts=(), unknowns=stale_unknowns)
        result = self.evaluate(target=target)
        self.assertFalse(result.matches)
        self.assertFalse(result.mismatches)
        self.assertEqual(len(result.unknowns), 16)

    def test_i3_t38_malformed_fact_container_fails_closed(self):
        target = replace(report(), facts=[])
        result = self.evaluate(target=target)
        self.assertFalse(result.matches)
        self.assertTrue(any("Fact tuple contract" in item["reason"]
                            for item in result.unknowns))

    def test_i3_t39_malformed_unknown_container_fails_closed(self):
        target = replace(report(), unknowns=({},))
        result = self.evaluate(target=target)
        self.assertFalse(result.matches)
        self.assertTrue(any("Unknown tuple contract" in item["reason"]
                            for item in result.unknowns))

    def test_i3_t40_evidence_value_is_detached_and_immutable(self):
        source = ["disk", "memory"]
        item = evidence(source, key="boundary.present",
                        evidence_ref="sensor://inventory/reading/2")
        source.append("mutated")
        self.assertEqual(item.value, ("disk", "memory"))
        with self.assertRaises(AttributeError):
            item.value.append("forbidden")

    def test_i3_t41_all_oracle_result_categories_are_deeply_immutable(self):
        results = (
            self.evaluate(),
            self.evaluate(records=[evidence(False)]),
            self.evaluate(evidence_verifier=lambda item: False),
            self.evaluate(target=report(key="invented.fact")),
        )
        categories = ("matches", "mismatches", "unknowns", "unsupported_claims")
        for result, category in zip(results, categories):
            with self.subTest(category=category):
                entries = getattr(result, category)
                self.assertTrue(entries)
                self.assertIsInstance(entries[0], MappingProxyType)
                with self.assertRaises(TypeError):
                    entries[0]["kind"] = "forged"
                with self.assertRaises(TypeError):
                    entries[0]["new_field"] = "forged"
                with self.assertRaises(TypeError):
                    entries[0] = {}

    def test_i3_t42_report_unknown_entries_are_immutable(self):
        target = replace(
            report(),
            unknowns=(
                Unknown(
                    key="metabolism.mem_available_mb",
                    status="stale",
                    reason="independent source unavailable",
                    evidence_ref="state/snapshot.json",
                ),
            ),
        )
        result = self.evaluate(target=target)
        entry = next(
            item for item in result.unknowns
            if item["key"] == "metabolism.mem_available_mb"
        )
        self.assertIsInstance(entry, MappingProxyType)
        with self.assertRaises(TypeError):
            entry["reason"] = "rewritten"
        with self.assertRaises(FrozenInstanceError):
            result.report_id = "00000000-0000-4000-8000-000000000099"
        with self.assertRaises(TypeError):
            result.unknowns[0] = entry

    def test_i3_t43_oracle_result_entry_annotation_is_read_only_mapping(self):
        from typing import get_type_hints
        from src.core.introspection_oracle import OracleResult

        hints = get_type_hints(OracleResult)
        for field in ("matches", "mismatches", "unknowns", "unsupported_claims"):
            with self.subTest(field=field):
                self.assertIn("Mapping", str(hints[field]))


    def test_i3_t48_stale_or_future_evidence_never_reaches_verifier(self):
        for observed_at, expected_reason in (
            ((NOW - timedelta(minutes=6)).isoformat(), "evidence is expired"),
            ((NOW + timedelta(minutes=1)).isoformat(), "evidence timestamp is in the future"),
        ):
            calls = []
            candidate = evidence(observed_at=observed_at)
            result = self.evaluate(
                records=[candidate],
                evidence_verifier=lambda item: calls.append(item) or True,
            )
            with self.subTest(observed_at=observed_at):
                self.assertFalse(result.matches)
                self.assertEqual(calls, [])
                self.assertTrue(any(
                    expected_reason in item["reason"] for item in result.unknowns
                ))

    def test_i3_t49_verifier_mutation_cannot_change_compared_evidence(self):
        candidate = evidence(True)

        def mutating_verifier(item):
            object.__setattr__(item, "value", False)
            return True

        result = self.evaluate(
            records=[candidate],
            evidence_verifier=mutating_verifier,
        )
        self.assertFalse(result.matches)
        self.assertFalse(result.mismatches)
        self.assertTrue(any(
            item["reason"] == "evidence changed during authenticity verification"
            for item in result.unknowns
        ))

    def test_i3_t50_verifier_mutation_of_each_authenticated_field_is_rejected(self):
        mutations = (
            ("evidence_id", "e-forged"),
            ("source_id", "other.sensor"),
            ("observed_at", "2026-12-13T11:58:00+00:00"),
            ("key", "invented.key"),
            ("value", False),
            ("evidence_ref", "sensor://device-a/forged"),
        )
        for field, replacement in mutations:
            candidate = evidence(True)

            def mutating_verifier(item, field=field, replacement=replacement):
                object.__setattr__(item, field, replacement)
                return True

            result = self.evaluate(
                records=[candidate],
                evidence_verifier=mutating_verifier,
            )
            with self.subTest(field=field):
                self.assertFalse(result.matches)
                self.assertFalse(result.mismatches)
                self.assertTrue(any(
                    item["reason"] == "evidence changed during authenticity verification"
                    for item in result.unknowns
                ))

    def test_i3_t51_verifier_cannot_mutate_later_candidate_before_snapshot(self):
        first = evidence(True, evidence_id="e-first")
        second = evidence(False, evidence_id="e-second")
        verifier_inputs = []

        def mutating_verifier(item):
            verifier_inputs.append((item.evidence_id, item.value))
            if item.evidence_id == "e-first":
                object.__setattr__(second, "value", True)
            return True

        result = self.evaluate(
            records=[first, second],
            evidence_verifier=mutating_verifier,
        )
        self.assertEqual(verifier_inputs, [
            ("e-first", True),
            ("e-second", False),
        ])
        self.assertTrue(second.value)
        self.assertFalse(result.matches)
        self.assertFalse(result.mismatches)
        self.assertTrue(any(
            item["reason"] == "independent evidence conflicts for this key"
            for item in result.unknowns
        ))

    def test_i3_t52_verifier_cannot_mutate_later_report_fact(self):
        first = report().facts[0]
        later = Fact(
            key="identity.anchors_ok", value=True, cycle=1,
            schema_version=SCHEMA_VERSION, observed_at=STAMP,
            evidence_ref="state/snapshot.json@2026-12-13T11:59:00+00:00",
        )
        target = report(facts=(first, later))
        second_evidence = evidence(
            True, key="identity.anchors_ok", evidence_id="e-identity",
            evidence_ref="sensor://identity/reading/1",
        )

        def mutating_verifier(item):
            if item.key == "system.alive":
                object.__setattr__(later, "value", False)
            return True

        result = self.evaluate(
            target=target,
            records=[evidence(True), second_evidence],
            evidence_verifier=mutating_verifier,
        )
        self.assertTrue(later.value is False)
        self.assertEqual(
            [item["key"] for item in result.matches],
            ["system.alive", "identity.anchors_ok"],
        )
        self.assertFalse(result.mismatches)
        self.assertFalse(result.unknowns)

    def test_i3_t54_malformed_report_unknown_cannot_leak_mutable_values(self):
        external_ref = ["mutable", "reference"]
        malformed = Unknown(
            key=["mutable", "key"], status="stale",
            reason="source unavailable", evidence_ref=external_ref,
        )
        target = replace(report(), unknowns=(malformed,))
        result = self.evaluate(target=target)
        entry = next(item for item in result.unknowns
                     if item["reason"] == "source unavailable")
        external_ref.append("changed")
        self.assertIsNone(entry["key"])
        self.assertIsNone(entry["evidence_ref"])
        self.assertNotIn("changed", repr(entry))

    def test_i3_t53_verifier_cannot_mutate_report_metadata(self):
        first = report().facts[0]
        later = Fact(
            key="identity.anchors_ok", value=True, cycle=1,
            schema_version=SCHEMA_VERSION, observed_at=STAMP,
            evidence_ref="state/snapshot.json@2026-12-13T11:59:00+00:00",
        )
        target = report(facts=(first, later))
        records = [
            evidence(True),
            evidence(True, key="identity.anchors_ok", evidence_id="e-identity",
                     evidence_ref="sensor://identity/reading/1"),
        ]

        def mutating_verifier(item):
            if item.key == "system.alive":
                object.__setattr__(target, "source_evidence", ())
                object.__setattr__(target, "source_cycle", 99)
                object.__setattr__(target, "source_observed_at", "invalid")
            return True

        result = self.evaluate(
            target=target, records=records,
            evidence_verifier=mutating_verifier,
        )
        self.assertEqual(
            [item["key"] for item in result.matches],
            ["system.alive", "identity.anchors_ok"],
        )
        self.assertFalse(result.mismatches)
        self.assertFalse(result.unknowns)


if __name__ == "__main__":
    unittest.main()
