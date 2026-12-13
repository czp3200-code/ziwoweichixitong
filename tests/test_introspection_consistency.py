"""Adversarial tests for the independent I2 consistency checker."""
import io
import os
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
from src.core.introspection_consistency import check_report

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
                self.assertTrue(any(x["field"] == field for x in result.mismatches))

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
                self.assertTrue(any(x["key"] == KEYS[0] for x in result.unknowns))
                self.assertEqual(sum(x["key"] == KEYS[0] for x in result.unknowns), 1)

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


if __name__ == "__main__":
    unittest.main()
