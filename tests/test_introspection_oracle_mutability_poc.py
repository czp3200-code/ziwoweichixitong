"""Regression tests ensuring I3 report and result values resist mutation."""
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
    def test_fact_value_is_detached_and_recursively_immutable(self):
        original = {"nested": {"items": ["before"]}}
        report = make_report(value=original)

        original["nested"]["items"].append("after")

        self.assertEqual(report.facts[0].value["nested"]["items"], ("before",))
        with self.assertRaises(TypeError):
            report.facts[0].value["nested"]["forged"] = True
        with self.assertRaises(AttributeError):
            report.facts[0].value["nested"]["items"].append("forbidden")

    def test_report_inferences_are_detached_and_recursively_immutable(self):
        inference = {"signals": ["before"]}
        report = make_report(inferences=(inference,))

        inference["signals"].append("after")

        self.assertEqual(report.inferences[0]["signals"], ("before",))
        with self.assertRaises(TypeError):
            report.inferences[0]["forged"] = True
        with self.assertRaises(AttributeError):
            report.inferences[0]["signals"].append("forbidden")

    def test_oracle_result_entries_cannot_be_rewritten_after_return(self):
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

        with self.assertRaises(TypeError):
            result.matches[0]["kind"] = "forged"
        with self.assertRaises(TypeError):
            result.matches[0]["source_id"] = "attacker-controlled"
        self.assertEqual(result.matches[0]["kind"], "match")
        self.assertEqual(result.matches[0]["source_id"], "independent.sensor")

    def test_fact_quarantines_cycles_and_non_json_python_objects(self):
        from src.core.introspection_report import InvalidJSONValue
        cyclic = []
        cyclic.append(cyclic)
        self.assertIsInstance(make_report(value=cyclic).facts[0].value, InvalidJSONValue)
        self.assertIsInstance(make_report(value=object()).facts[0].value, InvalidJSONValue)

    def test_report_inferences_reject_non_json_python_objects(self):
        with self.assertRaises(ValueError):
            make_report(inferences=(object(),))


if __name__ == "__main__":
    unittest.main()
