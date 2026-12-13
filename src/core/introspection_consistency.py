"""Independent, read-only consistency checking for I2 introspection reports.

The checker reconstructs expected report content directly from I1 Observation
records. It never imports/calls the report builder or reads/writes system state.
"""
from __future__ import annotations

import math
import uuid
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, Iterable

from .introspection import FIELD_MAP, FIELD_VALIDATORS, Observation, SCHEMA_VERSION

REPORT_SCHEMA_VERSION = "1.0"
EXPECTED_KEYS = tuple(key for key, _ in FIELD_MAP)
EXPECTED_KEY_SET = frozenset(EXPECTED_KEYS)
_MAX_OBSERVATION_COUNT = len(EXPECTED_KEYS)
_MAX_REPORT_ENTRIES = _MAX_OBSERVATION_COUNT * 2
_MAX_CONTAINER_ITEMS = 4096
_OBSERVATION_FIELDS = (
    "observation_id", "source", "key", "value", "cycle",
    "schema_version", "observed_at", "status", "error", "evidence_ref",
)
_MISSING = object()


@dataclass(frozen=True)
class CheckResult:
    matches: tuple[dict[str, Any], ...]
    mismatches: tuple[dict[str, Any], ...]
    unknowns: tuple[dict[str, Any], ...]
    unsupported_claims: tuple[dict[str, Any], ...]


def _is_mapping(value: Any) -> bool:
    try:
        return isinstance(value, Mapping)
    except Exception:
        return False


def _get(obj: Any, name: str, default: Any = None) -> Any:
    """Read untrusted report fields without allowing hostile accessors to escape."""
    if _is_mapping(obj):
        try:
            return obj.get(name, default)
        except Exception:
            try:
                return obj[name]
            except Exception:
                return default
    try:
        return getattr(obj, name, default)
    except Exception:
        return default


def _mapping_snapshot(value: Mapping) -> dict[str, Any] | None:
    """Take a bounded-by-input-size, exception-safe snapshot of a mapping."""
    try:
        keys = []
        iterator = iter(value)
        for _ in range(_MAX_CONTAINER_ITEMS + 1):
            try:
                keys.append(next(iterator))
            except StopIteration:
                break
        if len(keys) > _MAX_CONTAINER_ITEMS:
            return None
        if any(type(key) is not str for key in keys):
            return None
        if len(keys) != len(set(keys)):
            return None
        return {key: value[key] for key in keys}
    except Exception:
        return None



def _valid_json_value(
    value: Any, active: set[int] | None = None, depth: int = 0
) -> bool:
    """Reject non-JSON, non-finite, cyclic, over-deep, or hostile Observation values."""
    # Bound recursion independently of the interpreter's recursion limit.
    if depth > 128:
        return False
    if value is None or type(value) in (bool, int, str):
        return True
    if type(value) is float:
        return math.isfinite(value)

    if active is None:
        active = set()
    if _is_mapping(value):
        identity = id(value)
        if identity in active:
            return False
        active.add(identity)
        try:
            snapshot = _mapping_snapshot(value)
            return snapshot is not None and all(
                _valid_json_value(item, active, depth + 1) for item in snapshot.values()
            )
        finally:
            active.remove(identity)

    if type(value) in (tuple, list):
        identity = id(value)
        if identity in active:
            return False
        active.add(identity)
        try:
            for index, item in enumerate(value):
                if index >= _MAX_CONTAINER_ITEMS:
                    return False
                if not _valid_json_value(item, active, depth + 1):
                    return False
            return True
        except Exception:
            return False
        finally:
            active.remove(identity)
    return False



def _thaw_json_value(value: Any) -> Any:
    """Restore I1's frozen tuple/mapping representation for its field validators."""
    if _is_mapping(value):
        snapshot = _mapping_snapshot(value)
        if snapshot is None:
            raise ValueError("invalid mapping")
        return {key: _thaw_json_value(item) for key, item in snapshot.items()}
    if type(value) in (tuple, list):
        return [_thaw_json_value(item) for item in value]
    return value



def _valid_observed_at(value: Any) -> bool:
    if type(value) is not str:
        return False
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        return (
            parsed.tzinfo is not None
            and parsed.utcoffset() == timedelta(0)
            and parsed.microsecond == 0
        )
    except (ValueError, TypeError, OverflowError):
        return False


_MAX_COMPARE_DEPTH = 64


def _strict_equal(
    left: Any,
    right: Any,
    _seen: set[tuple[int, int]] | None = None,
    _depth: int = 0,
) -> bool:
    """Compare bounded JSON-shaped values without conflating bool and int."""
    if _depth > _MAX_COMPARE_DEPTH:
        return False
    if left is right:
        return True
    if left is None or right is None:
        return left is None and right is None
    if type(left) in (bool, int, float, str):
        return type(left) is type(right) and left == right

    if _seen is None:
        _seen = set()
    pair = (id(left), id(right))
    if pair in _seen:
        return False
    _seen.add(pair)
    try:
        if _is_mapping(left) and _is_mapping(right):
            left_values = _mapping_snapshot(left)
            right_values = _mapping_snapshot(right)
            if left_values is None or right_values is None:
                return False
            if left_values.keys() != right_values.keys():
                return False
            return all(
                _strict_equal(left_values[key], right_values[key], _seen, _depth + 1)
                for key in left_values
            )

        if type(left) in (tuple, list) and type(right) in (tuple, list):
            try:
                return len(left) == len(right) and all(
                    _strict_equal(a, b, _seen, _depth + 1) for a, b in zip(left, right)
                )
            except Exception:
                return False

        if type(left) is not type(right):
            return False
        try:
            return bool(left == right)
        except Exception:
            return False
    finally:
        _seen.discard(pair)


def _valid_generated_at(value: Any) -> bool:
    if type(value) is not str:
        return False
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except (ValueError, TypeError, OverflowError):
        return False
    try:
        return parsed.tzinfo is not None and parsed.utcoffset() == timedelta(0)
    except Exception:
        return False


def _materialize_observations(observations: Iterable[Observation]):
    """Materialize an iterable while retaining partial evidence after iterator failure."""
    try:
        iterator = iter(observations)
    except Exception as exc:
        return (), (f"observation iterable failed: {type(exc).__name__}",)

    items = []
    while True:
        try:
            item = next(iterator)
        except StopIteration:
            break
        except Exception as exc:
            return tuple(items), (f"observation iteration failed: {type(exc).__name__}",)
        items.append(item)
        if len(items) > _MAX_OBSERVATION_COUNT:
            return tuple(items), (
                f"observation batch exceeds maximum size ({_MAX_OBSERVATION_COUNT})",
            )
    return tuple(items), ()


def _snapshot_observation(item: Any):
    """Read only the fields needed by I2, isolating hostile or corrupted attributes."""
    try:
        if not isinstance(item, Observation):
            return None, "item is not an I1 Observation"
    except Exception:
        return None, "Observation type check failed"

    snapshot = {}
    for field in _OBSERVATION_FIELDS:
        try:
            snapshot[field] = getattr(item, field)
        except Exception as exc:
            return None, f"Observation attribute {field} failed: {type(exc).__name__}"

    if type(snapshot["observation_id"]) is not str:
        return None, "Observation observation_id is not a string"
    try:
        uuid.UUID(snapshot["observation_id"])
    except (ValueError, AttributeError, TypeError):
        return None, "Observation observation_id is not a UUID"
    if type(snapshot["source"]) is not str or snapshot["source"] != "loop.snapshot":
        return None, "Observation source is not loop.snapshot"
    if type(snapshot["key"]) is not str:
        return None, "Observation key is not a string"
    if type(snapshot["schema_version"]) is not str or snapshot["schema_version"] != SCHEMA_VERSION:
        return None, "Observation schema_version is unsupported"
    if snapshot["cycle"] is not None and (
        type(snapshot["cycle"]) is not int or snapshot["cycle"] < 0
    ):
        return None, "Observation cycle is not a non-negative integer or None"
    if not _valid_observed_at(snapshot["observed_at"]):
        return None, "Observation observed_at is not a UTC second-precision timestamp"
    if type(snapshot["status"]) is not str or snapshot["status"] not in {
        "ok", "missing", "error", "unsupported", "stale"
    }:
        return None, "Observation status is unsupported"
    if snapshot["error"] is not None and type(snapshot["error"]) is not str:
        return None, "Observation error is not a string or None"
    if snapshot["evidence_ref"] is not None and type(snapshot["evidence_ref"]) is not str:
        return None, "Observation evidence_ref is not a string or None"
    if snapshot["status"] == "ok" and snapshot["error"] is not None:
        return None, "ok Observation must not carry an error"
    if snapshot["status"] != "ok" and not snapshot["error"]:
        return None, "non-ok Observation must carry an error"
    if snapshot["status"] in {"missing", "error", "unsupported"} and snapshot["value"] is not None:
        return None, "non-ok Observation value must be None"
    if not _valid_json_value(snapshot["value"]):
        return None, "Observation value is not a finite acyclic JSON value"
    if snapshot["status"] == "ok" and snapshot["key"] in EXPECTED_KEY_SET:
        try:
            validator = FIELD_VALIDATORS[snapshot["key"]]
            value_is_valid = validator(_thaw_json_value(snapshot["value"]))
        except Exception:
            value_is_valid = False
        if not value_is_valid:
            return None, f"Observation value violates I1 field contract: {snapshot['key']}"
    return snapshot, None


def _batch_contract(items: tuple[dict[str, Any], ...], input_issues=()):
    issues: list[str] = list(input_issues)
    if not items:
        issues.append("observation batch is empty")
        return "invalid", tuple(issues), None, None

    keys = [item["key"] for item in items]
    seen: set[str] = set()
    duplicates: set[str] = set()
    for key in keys:
        if key in seen:
            duplicates.add(key)
        seen.add(key)
    unknown = sorted(seen - EXPECTED_KEY_SET)
    missing = [key for key in EXPECTED_KEYS if key not in seen]
    if duplicates:
        issues.append("duplicate keys: " + ", ".join(sorted(duplicates)))
    if unknown:
        issues.append("unknown keys: " + ", ".join(unknown))

    first = items[0]
    for field, issue in (
        ("schema_version", "mixed schema_version values"),
        ("cycle", "mixed cycle values"),
        ("observed_at", "mixed observed_at values"),
    ):
        if any(not _strict_equal(item[field], first[field]) for item in items[1:]):
            issues.append(issue)

    if issues:
        if missing:
            issues.append("missing keys in invalid batch: " + ", ".join(missing))
        return "invalid", tuple(issues), None, None

    return (
        "incomplete" if missing else "complete",
        (),
        first["cycle"],
        first["observed_at"],
    )


def _entry(
    kind, key, field, expected=None, actual=None, reason=None, evidence_ref=None
):
    return {
        "kind": kind, "key": key, "field": field,
        "expected": expected, "actual": actual, "reason": reason,
        "evidence_ref": evidence_ref,
    }


def check_report(observations: Iterable[Observation], report: Any) -> CheckResult:
    """Check a report against I1 evidence, without side effects.

    report_id/generated_at are format-checked only. Their provenance cannot be
    authenticated without a signature or trusted timestamp.
    """
    raw_items, iteration_issues = _materialize_observations(observations)
    items = []
    input_issues = list(iteration_issues)
    for index, raw_item in enumerate(raw_items):
        snapshot, issue = _snapshot_observation(raw_item)
        if issue is not None:
            input_issues.append(f"observation[{index}]: {issue}")
        else:
            items.append(snapshot)
    items = tuple(items)

    matches, mismatches, unknowns, unsupported = [], [], [], []
    batch_status, batch_issues, source_cycle, source_observed_at = _batch_contract(
        items, input_issues
    )
    for issue in input_issues:
        unknowns.append(_entry("unknown", None, "observation.input", None, None, issue))

    by_key = {}
    for item in items:
        by_key.setdefault(item["key"], item)
    unknown_source_by_key = {}
    unknown_status_by_key = {}
    for item in items:
        key = item["key"]
        if key not in EXPECTED_KEY_SET:
            unknown_source_by_key.setdefault(key, item)
            if item["status"] != "ok":
                unknown_status_by_key.setdefault(key, item)
    for key in sorted(unknown_source_by_key):
        source_item = unknown_source_by_key[key]
        unsupported.append(_entry(
            "unsupported_claim", key, "observation.key", None, key,
            "Observation key has no I1 field contract",
            evidence_ref=source_item["evidence_ref"],
        ))
        status_item = unknown_status_by_key.get(key)
        if status_item is not None:
            unknowns.append(_entry(
                "unknown", key, "source_status", status_item["status"],
                status_item["status"], status_item["error"],
                evidence_ref=status_item["evidence_ref"],
            ))

    facts = _get(report, "facts", ())
    report_unknowns = _get(report, "unknowns", ())
    if type(facts) not in (tuple, list):
        mismatches.append(_entry("mismatch", None, "facts", "sequence", type(facts).__name__))
        facts = ()
    if type(report_unknowns) not in (tuple, list):
        mismatches.append(_entry("mismatch", None, "unknowns", "sequence", type(report_unknowns).__name__))
        report_unknowns = ()

    # Reports produced by the builder can contain at most one fact or unknown
    # per I1 field. Bound hostile report collections before inspecting entries.
    if len(facts) > _MAX_REPORT_ENTRIES:
        mismatches.append(_entry(
            "mismatch", None, "facts.count", f"<= {_MAX_REPORT_ENTRIES}",
            len(facts), "report facts exceed the I1 field-count bound",
        ))
        facts = facts[:_MAX_REPORT_ENTRIES]
    if len(report_unknowns) > _MAX_REPORT_ENTRIES:
        mismatches.append(_entry(
            "mismatch", None, "unknowns.count", f"<= {_MAX_REPORT_ENTRIES}",
            len(report_unknowns), "report unknowns exceed the I1 field-count bound",
        ))
        report_unknowns = report_unknowns[:_MAX_REPORT_ENTRIES]

    expected_facts, expected_unknowns = {}, {}
    if batch_status != "invalid":
        for key in EXPECTED_KEYS:
            observation = by_key.get(key)
            if observation is None:
                expected_unknowns[key] = {
                    "key": key, "status": "missing",
                    "reason": "observation absent from batch", "evidence_ref": None,
                }
            elif observation["status"] == "ok":
                expected_facts[key] = {
                    "key": key, "value": observation["value"],
                    "cycle": observation["cycle"],
                    "schema_version": observation["schema_version"],
                    "observed_at": observation["observed_at"],
                    "evidence_ref": observation["evidence_ref"],
                }
            else:
                expected_unknowns[key] = {
                    "key": key, "status": observation["status"],
                    "reason": observation["error"] or observation["status"],
                    "evidence_ref": observation["evidence_ref"],
                }
    else:
        for observation in items:
            if (
                observation["status"] != "ok"
                and observation["key"] in EXPECTED_KEY_SET
            ):
                expected_unknowns.setdefault(observation["key"], {
                    "key": observation["key"], "status": observation["status"],
                    "reason": observation["error"] or "invalid batch; fact suppressed",
                    "evidence_ref": observation["evidence_ref"],
                })

    actual_fact_keys: set[str] = set()
    for fact in facts:
        key = _get(fact, "key")
        if type(key) is not str or key not in EXPECTED_KEY_SET:
            source_observation = by_key.get(key) if type(key) is str else None
            unsupported.append(_entry(
                "unsupported_claim", key if type(key) is str else None,
                "fact.key", None, key, "fact key has no I1 Observation contract",
                evidence_ref=(
                    source_observation["evidence_ref"]
                    if source_observation is not None else None
                ),
            ))
            continue
        source_observation = by_key.get(key)
        evidence_ref = (
            source_observation["evidence_ref"]
            if source_observation is not None else None
        )
        if key in actual_fact_keys:
            mismatches.append(_entry(
                "mismatch", key, "fact.key", "unique", key, "duplicate fact claim",
                evidence_ref=evidence_ref,
            ))
            continue
        actual_fact_keys.add(key)
        observation = source_observation
        if observation is None:
            unsupported.append(_entry(
                "unsupported_claim", key, "fact", None, fact,
                "no original I1 Observation supports this fact",
                evidence_ref=evidence_ref,
            ))
            continue
        if batch_status == "invalid":
            unsupported.append(_entry(
                "unsupported_claim", key, "fact", None, fact,
                "invalid Observation batch cannot establish facts",
                evidence_ref=evidence_ref,
            ))
            continue
        if observation["status"] != "ok":
            unsupported.append(_entry(
                "unsupported_claim", key, "fact.status", "ok", observation["status"],
                "non-ok Observation cannot support a fact",
                evidence_ref=evidence_ref,
            ))
            continue
        expected = expected_facts[key]
        for field in ("value", "cycle", "schema_version", "observed_at", "evidence_ref"):
            actual = _get(fact, field, _MISSING)
            if _strict_equal(actual, expected[field]):
                matches.append(_entry(
                    "match", key, field, expected[field], actual,
                    evidence_ref=evidence_ref,
                ))
            else:
                mismatches.append(_entry(
                    "mismatch", key, field, expected[field], actual,
                    "report fact differs from I1 Observation",
                    evidence_ref=evidence_ref,
                ))

    for key, expected in expected_facts.items():
        if key not in actual_fact_keys:
            mismatches.append(_entry(
                "mismatch", key, "fact", expected, None,
                "expected fact is absent from report",
                evidence_ref=expected["evidence_ref"],
            ))

    actual_unknown_keys: set[str] = set()
    for item in report_unknowns:
        key = _get(item, "key")
        if type(key) is not str or key not in EXPECTED_KEY_SET:
            source_observation = by_key.get(key) if type(key) is str else None
            unsupported.append(_entry(
                "unsupported_claim", key if type(key) is str else None,
                "unknown.key", None, key, "unknown entry has no I1 key",
                evidence_ref=(
                    source_observation["evidence_ref"]
                    if source_observation is not None else None
                ),
            ))
            continue
        source_observation = by_key.get(key)
        expected = expected_unknowns.get(key)
        evidence_ref = (
            expected["evidence_ref"] if expected is not None
            else source_observation["evidence_ref"] if source_observation is not None
            else None
        )
        if key in actual_unknown_keys:
            mismatches.append(_entry(
                "mismatch", key, "unknown.key", "unique", key, "duplicate unknown entry",
                evidence_ref=evidence_ref,
            ))
            continue
        actual_unknown_keys.add(key)
        if expected is None:
            unsupported.append(_entry(
                "unsupported_claim", key, "unknown", None, item,
                "report marks an established fact as unknown",
                evidence_ref=evidence_ref,
            ))
            continue
        for field in ("status", "reason", "evidence_ref"):
            actual = _get(item, field, _MISSING)
            if _strict_equal(actual, expected[field]):
                matches.append(_entry(
                    "match", key, "unknown." + field, expected[field], actual,
                    evidence_ref=evidence_ref,
                ))
            else:
                mismatches.append(_entry(
                    "mismatch", key, "unknown." + field, expected[field], actual,
                    "report unknown differs from I1 Observation",
                    evidence_ref=evidence_ref,
                ))

    for key in EXPECTED_KEYS:
        expected = expected_unknowns.get(key)
        if expected is None:
            continue
        unknowns.append(_entry(
            "unknown", key, "source_status", expected["status"],
            expected["status"], expected["reason"],
            evidence_ref=expected["evidence_ref"],
        ))
        if key not in actual_unknown_keys and key not in actual_fact_keys:
            mismatches.append(_entry(
                "mismatch", key, "unknown", expected, None,
                "expected unknown is absent from report",
                evidence_ref=expected["evidence_ref"],
            ))

    evidence_refs = sorted({
        item["evidence_ref"] for item in items
        if item["evidence_ref"] is not None
    })
    expected_meta = {
        "report_schema_version": REPORT_SCHEMA_VERSION,
        "source_cycle": source_cycle,
        "source_observed_at": source_observed_at,
        "source_evidence": tuple(evidence_refs),
        "batch_status": batch_status,
        "batch_issues": batch_issues,
        "inferences": (),
        "model_status": "not_requested",
    }
    for field, expected in expected_meta.items():
        actual = _get(report, field, _MISSING)
        if _strict_equal(actual, expected):
            matches.append(_entry(
                "match", None, field, expected, actual,
                evidence_ref=tuple(evidence_refs),
            ))
        else:
            mismatches.append(_entry(
                "mismatch", None, field, expected, actual,
                "report metadata differs from independently reconstructed value",
                evidence_ref=tuple(evidence_refs),
            ))

    report_id = _get(report, "report_id")
    try:
        parsed_report_id = uuid.UUID(report_id) if type(report_id) is str else None
        valid_id = (
            parsed_report_id is not None
            and parsed_report_id.version == 4
            and str(parsed_report_id) == report_id
        )
    except (ValueError, AttributeError, TypeError):
        valid_id = False
    if valid_id:
        matches.append(_entry(
            "match", None, "report_id.format", "UUIDv4", report_id,
            evidence_ref=tuple(evidence_refs),
        ))
    else:
        mismatches.append(_entry(
            "mismatch", None, "report_id.format", "UUIDv4", report_id,
            "report_id must be a canonical UUIDv4",
            evidence_ref=tuple(evidence_refs),
        ))

    generated_at = _get(report, "generated_at")
    if _valid_generated_at(generated_at):
        matches.append(_entry(
            "match", None, "generated_at.format", "UTC ISO-8601", generated_at,
            evidence_ref=tuple(evidence_refs),
        ))
    else:
        mismatches.append(_entry(
            "mismatch", None, "generated_at.format", "UTC ISO-8601",
            generated_at, "generated_at must be a UTC ISO-8601 timestamp",
            evidence_ref=tuple(evidence_refs),
        ))

    return CheckResult(tuple(matches), tuple(mismatches), tuple(unknowns), tuple(unsupported))
