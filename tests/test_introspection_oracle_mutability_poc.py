"""Exploit PoCs for known I3 shallow-immutability gaps.

IMPORTANT: These tests are intentionally written to PASS only while the
reported mutation paths are reproducible. A passing PoC means the weakness
was reproduced; it is NOT a security pass. When the implementation is fixed,
replace these assertions with negative regression tests that require mutation
to be rejected or detached.
"""
import unittest
from datetime import datetime, timedelta, timezone

from src.core.introspection import SCHEMA_VERSION
from src.core.introspection_oracle import OracleEvidence, evaluate_oracle
from src.core.introspection_report import (
    Fact, IntrospectionReport, REPORT_SCHEMA_VERSION,
)


NOW = datetime(2026, 12, 13, 12, 0, tzinfo=timezone.utc)
STAMP = "2026-12-13T11:59:00+00:00"
REPORT_ID = "00000000-0000-4000-8000-000000000003"
SNAPSHOT_REF = "state/snapshot.json@2026-12-13T11:59:00+00:00"


def make_report(*, value=True, inferences=()):
    fact = Fact(
        key="system.alive",
        value=value,
        cycle=1,
        schema_version=SCHEMA_VERSION,
        observed_at=STAMP,
        evidence_ref=SNAPSHOT_REF,
    )
    return IntrospectionReport(
        report_schema_version=REPORT_SCHEMA_VERSION,
        report_id=REPORT_ID,
        generated_at=STAMP,
        source_cycle=1,
        source_observed_at=STAMP,
        source_evidence=(SNAPSHOT_REF,),
        facts=(fact,),
        unknowns=(),
        inferences=tuple(inferences),
        model_status="not_requested",
        batch_status="complete",
        batch_issues=(),
    )


class OracleMutabilityExploitPoC(unittest.TestCase):
    def test_poc_fact_value_changes_through_original_nested_reference(self):
        original = {"nested": {"items": ["before"]}}
        report = make_report(value=original)

        original["nested"]["items"].append("after")

        # This assertion deliberately confirms the current vulnerability.
        self.assertEqual(report.facts[0].value["nested"]["items"],
                         ["before", "after"])

    def test_poc_report_inferences_changes_through_original_reference(self):
        inference = {"signals": ["before"]}
        report = make_report(inferences=(inference,))

        inference["signals"].append("after")

        # This assertion deliberately confirms the current vulnerability.
        self.assertEqual(report.inferences[0]["signals"], ["before", "after"])

    def test_poc_oracle_result_entry_can_be_rewritten_after_return(self):
        report = make_report(value=True)
        evidence = OracleEvidence(
            evidence_id="poc-evidence-1",
            source_id="independent.sensor",
            observed_at=STAMP,
            key="system.alive",
            value=True,
            evidence_ref="sensor://poc/device-a/reading-1",
        )
        result = evaluate_oracle(
            report,
            [evidence],
            trusted_source_ids={"independent.sensor"},
            evidence_verifier=lambda item: True,
            now=NOW,
            max_age=timedelta(minutes=5),
            max_report_age=timedelta(minutes=5),
        )
        self.assertEqual(len(result.matches), 1)

        result.matches[0]["kind"] = "forged"
        result.matches[0]["source_id"] = "attacker-controlled"

        # These assertions deliberately confirm the current vulnerability.
        self.assertEqual(result.matches[0]["kind"], "forged")
        self.assertEqual(result.matches[0]["source_id"], "attacker-controlled")


if __name__ == "__main__":
    unittest.main()
