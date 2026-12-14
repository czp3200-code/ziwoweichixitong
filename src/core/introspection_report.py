"""Pure deterministic report construction for the frozen I1 Observation contract."""
from __future__ import annotations

import math
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from types import MappingProxyType
from typing import Iterable

from .introspection import FIELD_MAP, Observation

REPORT_SCHEMA_VERSION = "1.0"
EXPECTED_KEYS = tuple(key for key, _ in FIELD_MAP)
EXPECTED_KEY_SET = frozenset(EXPECTED_KEYS)


def freeze_json_value(value: object, active: set[int] | None = None) -> object:
    """Detach and recursively freeze the closed JSON value domain."""
    if value is None or type(value) in (bool, int, str):
        return value
    if type(value) is float:
        if not math.isfinite(value):
            raise ValueError("JSON numeric values must be finite")
        return value
    if active is None:
        active = set()
    if type(value) is dict or isinstance(value, MappingProxyType):
        identity = id(value)
        if identity in active:
            raise ValueError("cyclic JSON mapping is not supported")
        active.add(identity)
        try:
            frozen: dict[str, object] = {}
            for key, item in value.items():
                if type(key) is not str:
                    raise ValueError("JSON object keys must be strings")
                frozen[key] = freeze_json_value(item, active)
            return MappingProxyType(frozen)
        finally:
            active.remove(identity)
    if type(value) in (list, tuple):
        identity = id(value)
        if identity in active:
            raise ValueError("cyclic JSON array is not supported")
        active.add(identity)
        try:
            return tuple(freeze_json_value(item, active) for item in value)
        finally:
            active.remove(identity)
    raise ValueError(f"unsupported JSON value type: {type(value).__name__}")


@dataclass(frozen=True)
class InvalidJSONValue:
    """Detached marker for a value that cannot enter the JSON evidence domain."""
    reason: str


@dataclass(frozen=True)
class Fact:
    key: str
    value: object
    cycle: int | None
    schema_version: str
    observed_at: str
    evidence_ref: str | None

    def __post_init__(self) -> None:
        try:
            frozen = freeze_json_value(self.value)
        except (TypeError, ValueError) as exc:
            # Keep report construction total for corrupted observations while
            # ensuring no caller-owned mutable object survives in the Fact.
            frozen = InvalidJSONValue(str(exc))
        object.__setattr__(self, "value", frozen)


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

    def __post_init__(self) -> None:
        if type(self.inferences) not in (tuple, list):
            raise TypeError("inferences must be a sequence of JSON values")
        object.__setattr__(
            self, "inferences",
            tuple(freeze_json_value(item) for item in self.inferences),
        )


def _utc_timestamp(value: datetime | None) -> str:
    if value is None:
        value = datetime.now(timezone.utc)
    if not isinstance(value, datetime):
        raise TypeError("generated_at must be a datetime or None")
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc).isoformat()


def build_report(
    observations: Iterable[Observation], *, generated_at: datetime | None = None
) -> IntrospectionReport:
    """Build an in-memory report; never reads files, calls models, or writes state."""
    items = tuple(observations)
    issues: list[str] = []

    if not items:
        issues.append("observation batch is empty")
        batch_status = "invalid"
        source_cycle = None
        source_observed_at = None
    else:
        if any(not isinstance(item, Observation) for item in items):
            raise TypeError("observations must contain only I1 Observation instances")

        keys = [item.key for item in items]
        if any(type(key) is not str for key in keys):
            raise TypeError("I1 Observation.key values must be strings")
        seen: set[str] = set()
        duplicates: list[str] = []
        for key in keys:
            if key in seen and key not in duplicates:
                duplicates.append(key)
            seen.add(key)
        unknown_keys = sorted(set(keys) - EXPECTED_KEY_SET)
        missing_keys = [key for key in EXPECTED_KEYS if key not in seen]

        if duplicates:
            issues.append("duplicate keys: " + ", ".join(sorted(duplicates)))
        if unknown_keys:
            issues.append("unknown keys: " + ", ".join(unknown_keys))

        schemas = {item.schema_version for item in items}
        cycles = {item.cycle for item in items}
        observed_times = {item.observed_at for item in items}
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
        else:
            batch_status = "incomplete" if missing_keys else "complete"
            source_cycle = items[0].cycle
            source_observed_at = items[0].observed_at

    if batch_status == "invalid":
        facts: tuple[Fact, ...] = ()
        unknowns_list = [
            Unknown(
                item.key, item.status,
                item.error or "invalid batch; fact suppressed", item.evidence_ref,
            )
            for item in items
            if isinstance(item, Observation) and item.status != "ok"
        ]
    else:
        facts_list: list[Fact] = []
        unknowns_list: list[Unknown] = []
        items_by_key = {item.key: item for item in items}
        for key in EXPECTED_KEYS:
            item = items_by_key.get(key)
            if item is None:
                continue
            if item.status == "ok":
                facts_list.append(Fact(
                    key=item.key, value=item.value, cycle=item.cycle,
                    schema_version=item.schema_version, observed_at=item.observed_at,
                    evidence_ref=item.evidence_ref,
                ))
            else:
                unknowns_list.append(Unknown(
                    key=item.key, status=item.status,
                    reason=item.error or item.status, evidence_ref=item.evidence_ref,
                ))
        if batch_status == "incomplete":
            present = {item.key for item in items}
            for key in EXPECTED_KEYS:
                if key not in present:
                    unknowns_list.append(Unknown(
                        key=key, status="missing",
                        reason="observation absent from batch", evidence_ref=None,
                    ))
        facts = tuple(facts_list)

    source_evidence = tuple(sorted({
        item.evidence_ref for item in items
        if isinstance(item, Observation) and item.evidence_ref is not None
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
