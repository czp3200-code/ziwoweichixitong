"""I3-C2: ReportAssessment, JSON round-trip and UNKNOWN-preservation attacks."""
import json
import unittest
from types import MappingProxyType

from src.core.introspection_oracle import OracleResult
from src.core.report_assessment import (
    AssessmentStatus, ClaimStatus, ReportAssessment,
    assess_oracle_result, assessment_dumps, assessment_loads,
    assessment_to_dict,
)


def record(key, reason="verified", evidence_ref="sensor://one"):
    return MappingProxyType({
        "kind": "match", "key": key, "reason": reason,
        "evidence_ref": evidence_ref,
        "nested": MappingProxyType({"tags": ("a", "b")}),
    })


class ReportAssessmentTests(unittest.TestCase):
    def test_all_match_round_trip_preserves_ids_and_evidence(self):
        result = OracleResult("report-1", (record("a"), record("b")), (), (), ())
        assessment = assess_oracle_result(result, required_claim_ids=("a", "b"))
        self.assertIs(assessment.status, AssessmentStatus.MATCH)
        encoded = assessment_dumps(assessment)
        decoded = assessment_loads(encoded)
        self.assertEqual(decoded, assessment)
        self.assertEqual(assessment_to_dict(decoded)["outcomes"][0]["evidence_refs"],
                         ["sensor://one"])

    def test_unknown_is_not_lost_when_match_also_exists(self):
        result = OracleResult("r", (record("a"),),
                              (), (record("b", "source unavailable"),), ())
        assessment = assess_oracle_result(result, required_claim_ids=("a", "b"))
        self.assertIs(assessment.status, AssessmentStatus.UNKNOWN)
        self.assertEqual(
            {item.status for item in assessment.outcomes},
            {ClaimStatus.MATCH, ClaimStatus.UNKNOWN},
        )
        self.assertIs(assessment_loads(assessment_dumps(assessment)).status,
                      AssessmentStatus.UNKNOWN)

    def test_mismatch_plus_unknown_aggregates_unknown(self):
        result = OracleResult("r", (), (record("a"),), (record("b"),), ())
        self.assertIs(assess_oracle_result(
            result, required_claim_ids=("a", "b")
        ).status, AssessmentStatus.UNKNOWN)

    def test_complete_mismatch_without_unknown_is_mismatch(self):
        result = OracleResult("r", (), (record("a"),), (), ())
        self.assertIs(assess_oracle_result(
            result, required_claim_ids=("a",)
        ).status, AssessmentStatus.MISMATCH)

    def test_unsupported_never_becomes_match(self):
        result = OracleResult("r", (record("a"),), (), (),
                              (record("b", "unsupported"),))
        self.assertIs(assess_oracle_result(
            result, required_claim_ids=("a", "b")
        ).status, AssessmentStatus.UNKNOWN)

    def test_empty_or_missing_manifest_never_vacuously_matches(self):
        empty = OracleResult("r", (), (), (), ())
        self.assertIs(assess_oracle_result(
            empty, required_claim_ids=()
        ).status, AssessmentStatus.UNKNOWN)
        self.assertIs(assess_oracle_result(
            OracleResult("r", (record("a"),), (), (), ()),
            required_claim_ids=None,
        ).status, AssessmentStatus.UNKNOWN)

    def test_missing_extra_and_duplicate_claims_are_unknown(self):
        cases = [
            (OracleResult("r", (record("a"),), (), (), ()), ("a", "b")),
            (OracleResult("r", (record("a"), record("extra")), (), (), ()), ("a",)),
            (OracleResult("r", (record("a"),), (record("a"),), (), ()), ("a",)),
        ]
        for result, expected in cases:
            with self.subTest(expected=expected):
                self.assertIs(assess_oracle_result(
                    result, required_claim_ids=expected
                ).status, AssessmentStatus.UNKNOWN)

    def test_zero_observed_claims_round_trip_as_unknown(self):
        assessment = assess_oracle_result(
            OracleResult("r", (), (), (), ()),
            required_claim_ids=("required",),
        )
        self.assertIs(assessment.status, AssessmentStatus.UNKNOWN)
        self.assertEqual(assessment.observed_claim_ids, ())
        self.assertEqual(assessment_loads(assessment_dumps(assessment)), assessment)

    def test_non_mapping_or_malformed_result_fails_closed(self):
        result = OracleResult("r", (object(),), (), (), ())
        self.assertIs(assess_oracle_result(
            result, required_claim_ids=("a",)
        ).status, AssessmentStatus.UNKNOWN)

    def test_json_duplicate_keys_rejected(self):
        assessment = assess_oracle_result(
            OracleResult("r", (record("a"),), (), (), ()),
            required_claim_ids=("a",),
        )
        payload = assessment_dumps(assessment)
        payload = payload.replace('"status":"MATCH"', '"status":"UNKNOWN","status":"MATCH"')
        with self.assertRaisesRegex(ValueError, "duplicate JSON"):
            assessment_loads(payload)

    def test_unknown_enum_and_schema_version_rejected(self):
        assessment = assess_oracle_result(
            OracleResult("r", (record("a"),), (), (), ()),
            required_claim_ids=("a",),
        )
        raw = json.loads(assessment_dumps(assessment))
        raw["outcomes"][0]["status"] = "FUTURE_STATUS"
        with self.assertRaisesRegex(ValueError, "unknown claim status"):
            assessment_loads(json.dumps(raw))
        raw = json.loads(assessment_dumps(assessment))
        raw["schema_version"] = "999"
        with self.assertRaisesRegex(ValueError, "schema version"):
            assessment_loads(json.dumps(raw))

    def test_tampered_aggregate_status_rejected(self):
        assessment = assess_oracle_result(
            OracleResult("r", (), (), (record("a"),), ()),
            required_claim_ids=("a",),
        )
        raw = json.loads(assessment_dumps(assessment))
        raw["status"] = "MATCH"
        with self.assertRaisesRegex(ValueError, "does not match"):
            assessment_loads(json.dumps(raw))

    def test_unknown_payload_missing_outcome_cannot_decode_as_match(self):
        assessment = assess_oracle_result(
            OracleResult("r", (record("a"),), (), (), ()),
            required_claim_ids=("a",),
        )
        raw = json.loads(assessment_dumps(assessment))
        raw["outcomes"] = []
        with self.assertRaises(ValueError):
            assessment_loads(json.dumps(raw))

    def test_nonfinite_and_cyclic_values_rejected_by_projection(self):
        from src.core.report_assessment import _to_json_value
        cyclic = []
        cyclic.append(cyclic)
        with self.assertRaisesRegex(ValueError, "cyclic"):
            _to_json_value(cyclic)
        with self.assertRaisesRegex(ValueError, "finite"):
            _to_json_value(float("nan"))

    def test_unknown_and_unsupported_categories_are_lossless(self):
        result = OracleResult(
            "r", (record("a"),), (), (record("b"),), (record("c"),)
        )
        assessment = assess_oracle_result(
            result, required_claim_ids=("a", "b", "c")
        )
        self.assertEqual(
            [(item.claim_id, item.status) for item in assessment.outcomes],
            [("a", ClaimStatus.MATCH), ("b", ClaimStatus.UNKNOWN),
             ("c", ClaimStatus.UNSUPPORTED)],
        )
        self.assertIs(assessment_loads(assessment_dumps(assessment)).status,
                      AssessmentStatus.UNKNOWN)


if __name__ == "__main__":
    unittest.main()
