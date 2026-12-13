"""Lossless, fail-closed assessment and JSON DTO boundary for OracleResult.

This adapter is deliberately outside introspection_oracle: it consumes the
Oracle's immutable claim-level output and never changes Oracle evaluation.
"""
from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
import json
import math
from collections.abc import Mapping
from typing import Any

ASSESSMENT_SCHEMA_VERSION = "1.0"


class ClaimStatus(str, Enum):
    MATCH = "MATCH"
    MISMATCH = "MISMATCH"
    UNKNOWN = "UNKNOWN"
    UNSUPPORTED = "UNSUPPORTED"


class AssessmentStatus(str, Enum):
    MATCH = "MATCH"
    MISMATCH = "MISMATCH"
    UNKNOWN = "UNKNOWN"
    UNSUPPORTED = "UNSUPPORTED"


@dataclass(frozen=True)
class ClaimOutcome:
    claim_id: str
    status: ClaimStatus
    evidence_refs: tuple[str, ...]
    reason_codes: tuple[str, ...]


@dataclass(frozen=True)
class ReportAssessment:
    schema_version: str
    report_id: str | None
    expected_claim_ids: tuple[str, ...]
    observed_claim_ids: tuple[str, ...]
    outcomes: tuple[ClaimOutcome, ...]
    status: AssessmentStatus


def _valid_ids(values: Any, *, allow_empty: bool = False) -> tuple[str, ...] | None:
    if type(values) not in (tuple, list):
        return None
    if not values:
        return () if allow_empty else None
    if any(type(item) is not str or not item.strip() for item in values):
        return None
    result = tuple(item.strip() for item in values)
    if len(set(result)) != len(result):
        return None
    return result


def assess_oracle_result(result: Any, *, required_claim_ids: Any) -> ReportAssessment:
    """Project all Oracle result classes and aggregate against an approved manifest.

    Any malformed, incomplete, duplicated, unsupported or unexpected result
    is UNKNOWN. An empty/missing required manifest is never vacuous success.
    """
    expected = _valid_ids(required_claim_ids)
    report_id = getattr(result, "report_id", None)
    if type(report_id) is not str or not report_id.strip():
        report_id = None

    names = (
        ("matches", ClaimStatus.MATCH),
        ("mismatches", ClaimStatus.MISMATCH),
        ("unknowns", ClaimStatus.UNKNOWN),
        ("unsupported_claims", ClaimStatus.UNSUPPORTED),
    )
    outcomes: list[ClaimOutcome] = []
    observed: list[str] = []
    malformed = expected is None

    try:
        for attribute, status in names:
            records = getattr(result, attribute)
            if type(records) not in (tuple, list):
                malformed = True
                continue
            for record in records:
                if not isinstance(record, Mapping):
                    malformed = True
                    continue
                claim_id = record.get("key")
                if type(claim_id) is not str or not claim_id.strip():
                    malformed = True
                    continue
                claim_id = claim_id.strip()
                observed.append(claim_id)
                evidence_ref = record.get("evidence_ref")
                evidence_refs = (evidence_ref,) if type(evidence_ref) is str and evidence_ref else ()
                reason = record.get("reason")
                reason_codes = (reason,) if type(reason) is str and reason else ()
                outcomes.append(ClaimOutcome(
                    claim_id=claim_id,
                    status=status,
                    evidence_refs=evidence_refs,
                    reason_codes=reason_codes,
                ))
    except Exception:
        malformed = True

    observed_tuple = tuple(observed)
    duplicate = len(set(observed_tuple)) != len(observed_tuple)
    if expected is None:
        status = AssessmentStatus.UNKNOWN
    elif malformed or duplicate or set(observed_tuple) != set(expected):
        status = AssessmentStatus.UNKNOWN
    elif any(item.status in (ClaimStatus.UNKNOWN, ClaimStatus.UNSUPPORTED) for item in outcomes):
        status = AssessmentStatus.UNKNOWN
    elif any(item.status is ClaimStatus.MISMATCH for item in outcomes):
        status = AssessmentStatus.MISMATCH
    elif len(outcomes) == len(expected) and all(
        item.status is ClaimStatus.MATCH for item in outcomes
    ):
        status = AssessmentStatus.MATCH
    else:
        status = AssessmentStatus.UNKNOWN

    return ReportAssessment(
        schema_version=ASSESSMENT_SCHEMA_VERSION,
        report_id=report_id,
        expected_claim_ids=expected or (),
        observed_claim_ids=observed_tuple,
        outcomes=tuple(outcomes),
        status=status,
    )


def _to_json_value(value: Any, *, active: set[int] | None = None, depth: int = 0) -> Any:
    """Recursively detach MappingProxyType/Mapping and tuple into JSON values."""
    if depth > 64:
        raise ValueError("DTO nesting exceeds 64 levels")
    if value is None or type(value) in (bool, int, str):
        return value
    if type(value) is float:
        if not math.isfinite(value):
            raise ValueError("DTO floats must be finite")
        return value
    if active is None:
        active = set()
    if isinstance(value, Mapping):
        identity = id(value)
        if identity in active:
            raise ValueError("cyclic DTO mapping")
        active.add(identity)
        try:
            output = {}
            for key, item in value.items():
                if type(key) is not str:
                    raise TypeError("DTO mapping keys must be strings")
                output[key] = _to_json_value(item, active=active, depth=depth + 1)
            return output
        finally:
            active.remove(identity)
    if type(value) in (tuple, list):
        identity = id(value)
        if identity in active:
            raise ValueError("cyclic DTO sequence")
        active.add(identity)
        try:
            return [_to_json_value(item, active=active, depth=depth + 1) for item in value]
        finally:
            active.remove(identity)
    if isinstance(value, Enum):
        return value.value
    raise TypeError(f"unsupported DTO value type: {type(value).__name__}")


def assessment_to_dict(assessment: ReportAssessment) -> dict[str, Any]:
    if not isinstance(assessment, ReportAssessment):
        raise TypeError("assessment must be ReportAssessment")
    return _to_json_value({
        "schema_version": assessment.schema_version,
        "report_id": assessment.report_id,
        "expected_claim_ids": assessment.expected_claim_ids,
        "observed_claim_ids": assessment.observed_claim_ids,
        "outcomes": tuple({
            "claim_id": item.claim_id,
            "status": item.status.value,
            "evidence_refs": item.evidence_refs,
            "reason_codes": item.reason_codes,
        } for item in assessment.outcomes),
        "status": assessment.status.value,
    })


def assessment_dumps(assessment: ReportAssessment) -> str:
    return json.dumps(
        assessment_to_dict(assessment),
        ensure_ascii=False,
        allow_nan=False,
        sort_keys=True,
        separators=(",", ":"),
    )


def _reject_duplicate_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"duplicate JSON object key: {key}")
        result[key] = value
    return result


def assessment_loads(payload: str) -> ReportAssessment:
    """Strictly decode a DTO; every malformed/unknown state raises, never MATCH."""
    if type(payload) is not str:
        raise TypeError("payload must be text")
    raw = json.loads(
        payload,
        object_pairs_hook=_reject_duplicate_keys,
        parse_constant=lambda value: (_ for _ in ()).throw(ValueError(f"invalid constant: {value}")),
    )
    if type(raw) is not dict or set(raw) != {
        "schema_version", "report_id", "expected_claim_ids",
        "observed_claim_ids", "outcomes", "status",
    }:
        raise ValueError("invalid assessment DTO shape")
    if raw["schema_version"] != ASSESSMENT_SCHEMA_VERSION:
        raise ValueError("unsupported assessment schema version")
    if raw["report_id"] is not None and (
        type(raw["report_id"]) is not str or not raw["report_id"].strip()
    ):
        raise ValueError("invalid report_id")
    expected = _valid_ids(raw["expected_claim_ids"])
    observed = _valid_ids(raw["observed_claim_ids"], allow_empty=True)
    if expected is None or observed is None:
        raise ValueError("expected claim IDs must be non-empty and manifests unique")
    if type(raw["outcomes"]) is not list:
        raise ValueError("outcomes must be an array")
    outcomes = []
    for item in raw["outcomes"]:
        if type(item) is not dict or set(item) != {
            "claim_id", "status", "evidence_refs", "reason_codes",
        }:
            raise ValueError("invalid claim outcome shape")
        if type(item["claim_id"]) is not str or not item["claim_id"].strip():
            raise ValueError("invalid claim_id")
        try:
            status = ClaimStatus(item["status"])
        except (ValueError, TypeError):
            raise ValueError("unknown claim status") from None
        refs, reasons = item["evidence_refs"], item["reason_codes"]
        if type(refs) is not list or any(type(x) is not str for x in refs):
            raise ValueError("invalid evidence_refs")
        if type(reasons) is not list or any(type(x) is not str for x in reasons):
            raise ValueError("invalid reason_codes")
        outcomes.append(ClaimOutcome(item["claim_id"], status, tuple(refs), tuple(reasons)))
    try:
        assessment_status = AssessmentStatus(raw["status"])
    except (ValueError, TypeError):
        raise ValueError("unknown assessment status") from None
    if tuple(item.claim_id for item in outcomes) != observed:
        raise ValueError("observed IDs do not match outcome sequence")
    if len(set(observed)) != len(observed) or not set(observed).issubset(set(expected)):
        raise ValueError("claim manifests are duplicated or contain unexpected IDs")
    recomputed = (
        AssessmentStatus.UNKNOWN
        if len(observed) != len(expected) or any(
            item.status in (ClaimStatus.UNKNOWN, ClaimStatus.UNSUPPORTED) for item in outcomes
        )
        else AssessmentStatus.MISMATCH
        if any(item.status is ClaimStatus.MISMATCH for item in outcomes)
        else AssessmentStatus.MATCH
        if outcomes and all(item.status is ClaimStatus.MATCH for item in outcomes)
        else AssessmentStatus.UNKNOWN
    )
    if assessment_status is not recomputed:
        raise ValueError("assessment status does not match claim outcomes")
    return ReportAssessment(
        raw["schema_version"], raw["report_id"], expected, observed,
        tuple(outcomes), assessment_status,
    )
