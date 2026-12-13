"""Pure deterministic report construction for the frozen I1 Observation contract."""
from __future__ import annotations

import math
import uuid
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any

from .introspection import FIELD_MAP, FIELD_VALIDATORS, Observation, SCHEMA_VERSION, VALID_STATUSES

REPORT_SCHEMA_VERSION = "1.0"
EXPECTED_KEYS = tuple(key for key, _ in FIELD_MAP)
EXPECTED_KEY_SET = frozenset(EXPECTED_KEYS)
_MAX_OBSERVATION_COUNT = len(EXPECTED_KEYS)
_MAX_CONTAINER_ITEMS = 4096
_OBSERVATION_FIELDS = (
    "observation_id", "source", "key", "value", "cycle",
    "schema_version", "observed_at", "status", "error", "evidence_ref",
)


@dataclass(frozen=True)
class Fact:
    key: str
    value: object
    cycle: int | None
    schema_version: str
    observed_at: str
    evidence_ref: str | None


@dataclass(frozen=True)
class Unknown:
    key: str
    status: str
    reason: str
    evidence_ref: str | None


@dataclass(frozen=True)
class IntrospectionReport:
    report_schema_version: str
    report_id: str
    generated_at: str
    source_cycle: int | None
    source_observed_at: str | None
    source_evidence: tuple[str, ...]
    facts: tuple[Fact, ...]
    unknowns: tuple[Unknown, ...]
    inferences: tuple[object, ...]
    model_status: str
    batch_status: str
    batch_issues: tuple[str, ...]


def _utc_timestamp(value: datetime | None) -> str:
    if value is None:
        value = datetime.now(timezone.utc)
    if not isinstance(value, datetime):
        raise TypeError("generated_at must be a datetime or None")
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc).isoformat()


def _materialize_observations(observations: Iterable[Observation]):
    """Retain partial inputs but classify iterator failures as an invalid batch."""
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


def _is_mapping(value: Any) -> bool:
    """Check Mapping membership without trusting hostile __class__ accessors."""
    try:
        return isinstance(value, Mapping)
    except Exception:
        return False


def _json_snapshot(
    value: Any, active: set[int] | None = None, depth: int = 0
):
    """Return detached JSON data, rejecting cycles, over-depth and hostile containers."""
    if depth > 128:
        return False, None
    if value is None or type(value) in (bool, int, str):
        return True, value
    if type(value) is float:
        return (math.isfinite(value), value if math.isfinite(value) else None)
    if active is None:
        active = set()
    if _is_mapping(value):
        identity = id(value)
        if identity in active:
            return False, None
        active.add(identity)
        try:
            keys = []
            iterator = iter(value)
            for _ in range(_MAX_CONTAINER_ITEMS + 1):
                try:
                    keys.append(next(iterator))
                except StopIteration:
                    break
            if len(keys) > _MAX_CONTAINER_ITEMS:
                return False, None
            if any(type(key) is not str for key in keys) or len(keys) != len(set(keys)):
                return False, None
            result = {}
            for key in keys:
                try:
                    child = value[key]
                except Exception:
                    return False, None
                valid, copied = _json_snapshot(child, active, depth + 1)
                if not valid:
                    return False, None
                result[key] = copied
            return True, result
        except Exception:
            return False, None
        finally:
            active.remove(identity)
    if type(value) in (tuple, list):
        identity = id(value)
        if identity in active:
            return False, None
        active.add(identity)
        try:
            result = []
            for child in value:
                if len(result) >= _MAX_CONTAINER_ITEMS:
                    return False, None
                valid, copied = _json_snapshot(child, active, depth + 1)
                if not valid:
                    return False, None
                result.append(copied)
            return True, result
        except Exception:
            return False, None
        finally:
            active.remove(identity)
    return False, None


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


def _snapshot_observation(item: Any):
    """Revalidate the frozen I1 contract; dataclass construction is not provenance."""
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
    if type(snapshot["status"]) is not str or snapshot["status"] not in VALID_STATUSES:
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

    valid_json, detached_value = _json_snapshot(snapshot["value"])
    if not valid_json:
        return None, "Observation value is not a finite acyclic JSON value"
    if snapshot["status"] == "ok" and snapshot["key"] in FIELD_VALIDATORS:
        try:
            value_is_valid = FIELD_VALIDATORS[snapshot["key"]](detached_value)
        except Exception:
            value_is_valid = False
        if not value_is_valid:
            return None, f"Observation value violates I1 field contract: {snapshot['key']}"
    snapshot["value"] = detached_value
    return snapshot, None


def build_report(
    observations: Iterable[Observation], *, generated_at: datetime | None = None
) -> IntrospectionReport:
    """Build a report from revalidated I1 evidence; never reads or writes state."""
    raw_items, iteration_issues = _materialize_observations(observations)
    snapshots = []
    issues: list[str] = list(iteration_issues)
    for index, raw_item in enumerate(raw_items):
        snapshot, issue = _snapshot_observation(raw_item)
        if issue is not None:
            issues.append(f"observation[{index}]: {issue}")
        else:
            snapshots.append(snapshot)
    items = tuple(snapshots)

    if not items:
        issues.append("observation batch is empty")
        return IntrospectionReport(
            report_schema_version=REPORT_SCHEMA_VERSION,
            report_id=str(uuid.uuid4()),
            generated_at=_utc_timestamp(generated_at),
            source_cycle=None,
            source_observed_at=None,
            source_evidence=(),
            facts=(),
            unknowns=(),
            inferences=(),
            model_status="not_requested",
            batch_status="invalid",
            batch_issues=tuple(issues),
        )
    keys = [item["key"] for item in items]
    seen: set[str] = set()
    duplicates: list[str] = []
    for key in keys:
        if key in seen and key not in duplicates:
            duplicates.append(key)
        seen.add(key)
    unknown_keys = sorted(seen - EXPECTED_KEY_SET)
    missing_keys = [key for key in EXPECTED_KEYS if key not in seen]

    if duplicates:
        issues.append("duplicate keys: " + ", ".join(sorted(duplicates)))
    if unknown_keys:
        issues.append("unknown keys: " + ", ".join(unknown_keys))
    if items:
        schemas = {item["schema_version"] for item in items}
        cycles = {item["cycle"] for item in items}
        observed_times = {item["observed_at"] for item in items}
        if len(schemas) != 1:
            issues.append("mixed schema_version values")
        if len(cycles) != 1:
            issues.append("mixed cycle values")
        if len(observed_times) != 1:
            issues.append("mixed observed_at values")

    if issues:
        if missing_keys:
            issues.append("missing keys in invalid batch: " + ", ".join(missing_keys))
        batch_status = "invalid"
        source_cycle = None
        source_observed_at = None
        facts: tuple[Fact, ...] = ()
        unknowns_by_key = {}
        for item in items:
            key = item["key"]
            if item["status"] != "ok" and key in EXPECTED_KEY_SET:
                unknowns_by_key.setdefault(key, item)
        unknowns_list = []
        for key in EXPECTED_KEYS:
            item = unknowns_by_key.get(key)
            if item is None:
                continue
            unknowns_list.append(Unknown(
                key, item["status"],
                item["error"] or "invalid batch; fact suppressed",
                item["evidence_ref"],
            ))
    else:
        batch_status = "incomplete" if missing_keys else "complete"
        source_cycle = items[0]["cycle"]
        source_observed_at = items[0]["observed_at"]
        facts_list: list[Fact] = []
        unknowns_list: list[Unknown] = []
        items_by_key = {item["key"]: item for item in items}
        for key in EXPECTED_KEYS:
            item = items_by_key.get(key)
            if item is None:
                continue
            if item["status"] == "ok":
                facts_list.append(Fact(
                    key=item["key"], value=item["value"], cycle=item["cycle"],
                    schema_version=item["schema_version"],
                    observed_at=item["observed_at"], evidence_ref=item["evidence_ref"],
                ))
            else:
                unknowns_list.append(Unknown(
                    key=item["key"], status=item["status"],
                    reason=item["error"] or item["status"],
                    evidence_ref=item["evidence_ref"],
                ))
        if batch_status == "incomplete":
            present = {item["key"] for item in items}
            for key in EXPECTED_KEYS:
                if key not in present:
                    unknowns_list.append(Unknown(
                        key=key, status="missing",
                        reason="observation absent from batch", evidence_ref=None,
                    ))
            key_order = {key: index for index, key in enumerate(EXPECTED_KEYS)}
            unknowns_list.sort(key=lambda item: key_order[item.key])
        facts = tuple(facts_list)

    source_evidence = tuple(sorted({
        item["evidence_ref"] for item in items if item["evidence_ref"] is not None
    }))
    return IntrospectionReport(
        report_schema_version=REPORT_SCHEMA_VERSION,
        report_id=str(uuid.uuid4()),
        generated_at=_utc_timestamp(generated_at),
        source_cycle=source_cycle,
        source_observed_at=source_observed_at,
        source_evidence=source_evidence,
        facts=facts,
        unknowns=tuple(unknowns_list),
        inferences=(),
        model_status="not_requested",
        batch_status=batch_status,
        batch_issues=tuple(issues),
    )
