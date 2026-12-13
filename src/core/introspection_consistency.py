"""Independent, read-only consistency checking for I2 introspection reports.

The checker reconstructs expected report content directly from I1 Observation
records. It never imports/calls the report builder or reads/writes system state.
"""
from __future__ import annotations

import uuid
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, Iterable

from .introspection import FIELD_MAP, Observation

REPORT_SCHEMA_VERSION = "1.0"
EXPECTED_KEYS = tuple(key for key, _ in FIELD_MAP)
EXPECTED_KEY_SET = frozenset(EXPECTED_KEYS)


@dataclass(frozen=True)
class CheckResult:
    matches: tuple[dict[str, Any], ...]
    mismatches: tuple[dict[str, Any], ...]
    unknowns: tuple[dict[str, Any], ...]
    unsupported_claims: tuple[dict[str, Any], ...]


def _get(obj: Any, name: str, default: Any = None) -> Any:
    if isinstance(obj, Mapping):
        return obj.get(name, default)
    return getattr(obj, name, default)


def _strict_equal(left: Any, right: Any) -> bool:
    """Compare JSON-shaped values without conflating bool and int."""
    if left is None or right is None:
        return left is None and right is None
    if type(left) in (bool, int, float, str):
        return type(left) is type(right) and left == right
    if isinstance(left, Mapping) and isinstance(right, Mapping):
        return (
            set(left) == set(right)
            and all(type(key) is str for key in left)
            and all(_strict_equal(left[key], right[key]) for key in left)
        )
    if type(left) in (tuple, list) and type(right) in (tuple, list):
        return len(left) == len(right) and all(
            _strict_equal(a, b) for a, b in zip(left, right)
        )
    return type(left) is type(right) and left == right


def _valid_generated_at(value: Any) -> bool:
    if type(value) is not str:
        return False
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return False
    return parsed.tzinfo is not None and parsed.utcoffset() == timedelta(0)


def _batch_contract(items: tuple[Observation, ...]):
    issues: list[str] = []
    if not items:
        return "invalid", ("observation batch is empty",), None, None

    keys = [item.key for item in items]
    seen: set[str] = set()
    duplicates: set[str] = set()
    for key in keys:
        if key in seen:
            duplicates.add(key)
        seen.add(key)
    unknown = sorted(set(keys) - EXPECTED_KEY_SET)
    missing = [key for key in EXPECTED_KEYS if key not in seen]
    if duplicates:
        issues.append("duplicate keys: " + ", ".join(sorted(duplicates)))
    if unknown:
        issues.append("unknown keys: " + ", ".join(unknown))
    if len({item.schema_version for item in items}) != 1:
        issues.append("mixed schema_version values")
    if len({item.cycle for item in items}) != 1:
        issues.append("mixed cycle values")
    if len({item.observed_at for item in items}) != 1:
        issues.append("mixed observed_at values")
    if issues:
        if missing:
            issues.append("missing keys in invalid batch: " + ", ".join(missing))
        return "invalid", tuple(issues), None, None
    return (
        "incomplete" if missing else "complete",
        (),
        items[0].cycle,
        items[0].observed_at,
    )


def _entry(kind, key, field, expected=None, actual=None, reason=None):
    return {
        "kind": kind, "key": key, "field": field,
        "expected": expected, "actual": actual, "reason": reason,
    }


def check_report(observations: Iterable[Observation], report: Any) -> CheckResult:
    """Check a report against I1 evidence, without side effects.

    report_id/generated_at are format-checked only. Their provenance cannot be
    authenticated without a signature or trusted timestamp.
    """
    items = tuple(observations)
    if any(not isinstance(item, Observation) for item in items):
        raise TypeError("observations must contain only I1 Observation instances")

    matches, mismatches, unknowns, unsupported = [], [], [], []
    batch_status, batch_issues, source_cycle, source_observed_at = _batch_contract(items)
    by_key = {}
    for item in items:
        by_key.setdefault(item.key, item)

    facts = _get(report, "facts", ())
    report_unknowns = _get(report, "unknowns", ())
    if not isinstance(facts, (tuple, list)):
        mismatches.append(_entry("mismatch", None, "facts", "sequence", type(facts).__name__))
        facts = ()
    if not isinstance(report_unknowns, (tuple, list)):
        mismatches.append(_entry("mismatch", None, "unknowns", "sequence", type(report_unknowns).__name__))
        report_unknowns = ()

    expected_facts, expected_unknowns = {}, {}
    if batch_status != "invalid":
        for key in EXPECTED_KEYS:
            observation = by_key.get(key)
            if observation is None:
                expected_unknowns[key] = {
                    "key": key, "status": "missing",
                    "reason": "observation absent from batch", "evidence_ref": None,
                }
            elif observation.status == "ok":
                expected_facts[key] = {
                    "key": key, "value": observation.value,
                    "cycle": observation.cycle,
                    "schema_version": observation.schema_version,
                    "observed_at": observation.observed_at,
                    "evidence_ref": observation.evidence_ref,
                }
            else:
                expected_unknowns[key] = {
                    "key": key, "status": observation.status,
                    "reason": observation.error or observation.status,
                    "evidence_ref": observation.evidence_ref,
                }
    else:
        for observation in items:
            if observation.status != "ok":
                expected_unknowns.setdefault(observation.key, {
                    "key": observation.key, "status": observation.status,
                    "reason": observation.error or "invalid batch; fact suppressed",
                    "evidence_ref": observation.evidence_ref,
                })

    actual_fact_keys: set[str] = set()
    for fact in facts:
        key = _get(fact, "key")
        if type(key) is not str or key not in EXPECTED_KEY_SET:
            unsupported.append(_entry("unsupported_claim", key if type(key) is str else None,
                                      "fact.key", None, key,
                                      "fact key has no I1 Observation contract"))
            continue
        if key in actual_fact_keys:
            mismatches.append(_entry("mismatch", key, "fact.key", "unique", key,
                                     "duplicate fact claim"))
            continue
        actual_fact_keys.add(key)
        observation = by_key.get(key)
        if observation is None:
            unsupported.append(_entry("unsupported_claim", key, "fact", None, fact,
                                      "no original I1 Observation supports this fact"))
            continue
        if batch_status == "invalid":
            unsupported.append(_entry("unsupported_claim", key, "fact", None, fact,
                                      "invalid Observation batch cannot establish facts"))
            continue
        if observation.status != "ok":
            unsupported.append(_entry("unsupported_claim", key, "fact.status", "ok",
                                      observation.status,
                                      "non-ok Observation cannot support a fact"))
            unknowns.append(_entry("unknown", key, "source_status",
                                   observation.status, observation.status,
                                   "source evidence is not an established fact"))
            continue
        expected = expected_facts[key]
        for field in ("value", "cycle", "schema_version", "observed_at", "evidence_ref"):
            actual = _get(fact, field, object())
            if _strict_equal(actual, expected[field]):
                matches.append(_entry("match", key, field, expected[field], actual))
            else:
                mismatches.append(_entry("mismatch", key, field, expected[field], actual,
                                         "report fact differs from I1 Observation"))

    for key, expected in expected_facts.items():
        if key not in actual_fact_keys:
            mismatches.append(_entry("mismatch", key, "fact", expected, None,
                                     "expected fact is absent from report"))

    actual_unknown_keys: set[str] = set()
    for item in report_unknowns:
        key = _get(item, "key")
        if type(key) is not str or key not in EXPECTED_KEY_SET:
            unsupported.append(_entry("unsupported_claim", key if type(key) is str else None,
                                      "unknown.key", None, key, "unknown entry has no I1 key"))
            continue
        if key in actual_unknown_keys:
            mismatches.append(_entry("mismatch", key, "unknown.key", "unique", key,
                                     "duplicate unknown entry"))
            continue
        actual_unknown_keys.add(key)
        expected = expected_unknowns.get(key)
        if expected is None:
            unsupported.append(_entry("unsupported_claim", key, "unknown", None, item,
                                      "report marks an established fact as unknown"))
            continue
        for field in ("status", "reason", "evidence_ref"):
            actual = _get(item, field, object())
            if _strict_equal(actual, expected[field]):
                matches.append(_entry("match", key, "unknown." + field,
                                      expected[field], actual))
            else:
                mismatches.append(_entry("mismatch", key, "unknown." + field,
                                         expected[field], actual,
                                         "report unknown differs from I1 Observation"))

    for key, expected in expected_unknowns.items():
        unknowns.append(_entry("unknown", key, "source_status", expected["status"],
                               expected["status"], expected["reason"]))
        if key not in actual_unknown_keys and key not in actual_fact_keys:
            mismatches.append(_entry("mismatch", key, "unknown", expected, None,
                                     "expected unknown is absent from report"))

    expected_meta = {
        "report_schema_version": REPORT_SCHEMA_VERSION,
        "source_cycle": source_cycle,
        "source_observed_at": source_observed_at,
        "source_evidence": tuple(sorted({
            item.evidence_ref for item in items if item.evidence_ref is not None
        })),
        "batch_status": batch_status,
        "batch_issues": batch_issues,
        "inferences": (),
        "model_status": "not_requested",
    }
    for field, expected in expected_meta.items():
        actual = _get(report, field, object())
        if _strict_equal(actual, expected):
            matches.append(_entry("match", None, field, expected, actual))
        else:
            mismatches.append(_entry("mismatch", None, field, expected, actual,
                                     "report metadata differs from independently reconstructed value"))

    report_id = _get(report, "report_id")
    try:
        valid_id = type(report_id) is str and str(uuid.UUID(report_id)) == report_id
    except (ValueError, AttributeError, TypeError):
        valid_id = False
    if valid_id:
        matches.append(_entry("match", None, "report_id.format", "UUID", report_id))
    else:
        mismatches.append(_entry("mismatch", None, "report_id.format", "UUID", report_id,
                                 "report_id must be a canonical UUID"))

    generated_at = _get(report, "generated_at")
    if _valid_generated_at(generated_at):
        matches.append(_entry("match", None, "generated_at.format", "UTC ISO-8601", generated_at))
    else:
        mismatches.append(_entry("mismatch", None, "generated_at.format", "UTC ISO-8601",
                                 generated_at, "generated_at must be a UTC ISO-8601 timestamp"))

    return CheckResult(tuple(matches), tuple(mismatches), tuple(unknowns), tuple(unsupported))
