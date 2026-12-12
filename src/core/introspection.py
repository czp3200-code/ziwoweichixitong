"""Read-only, traceable observations of the last completed system cycle.

I1 deliberately reads the persisted snapshot only. It never runs a cycle,
resource ledger, pacemaker decision, self-model writer, or any state mutation.
"""
from __future__ import annotations

import math
import uuid
from dataclasses import dataclass, fields
from datetime import datetime, timedelta, timezone
from types import MappingProxyType
from typing import Any, Callable, Mapping

from .state import SNAPSHOT_FILE, load_json

SCHEMA_VERSION = "1.0"
SNAPSHOT_MAX_AGE = timedelta(minutes=45)  # heartbeat is 30 min; 1.5 cycles (志鹏 2026-12-12)


# (source key, snapshot path). Paths are frozen against loop.cycle()'s schema.
FIELD_MAP = (
    ("system.alive", ("alive",)),
    ("system.beats", ("beats",)),
    ("boundary.present", ("boundary", "present")),
    ("boundary.missing", ("boundary", "missing")),
    ("metabolism.disk_free_gb", ("metabolism", "resources", "disk_free_gb")),
    ("metabolism.mem_available_mb", ("metabolism", "resources", "mem_available_mb")),
    ("metabolism.hungry", ("metabolism", "resources", "hungry")),
    ("drives.survival.level", ("drives", "survival", "level")),
    ("drives.curiosity.level", ("drives", "curiosity", "level")),
    ("drives.connection.level", ("drives", "connection", "level")),
    ("needs", ("needs",)),
    ("pacemaker.interval_seconds", ("pacemaker", "interval_seconds")),
    ("pacemaker.load", ("pacemaker", "load")),
    ("pacemaker.action", ("pacemaker", "action")),
    ("dependencies.solo", ("dependencies", "solo")),
    ("identity.anchors_ok", ("anchors_ok",)),
)
VALID_STATUSES = frozenset({"ok", "missing", "error", "unsupported", "stale"})


class UnsupportedValueError(TypeError):
    """Raised when injected snapshot data is outside the JSON value domain."""


def _is_number(value: Any) -> bool:
    """JSON number: int/finite float, explicitly excluding bool."""
    return type(value) in (int, float) and (
        type(value) is int or math.isfinite(value)
    )


def _is_nonnegative_number(value: Any) -> bool:
    return _is_number(value) and value >= 0


def _is_drive_level(value: Any) -> bool:
    return _is_number(value) and 0 <= value <= 1


def _is_string_list(value: Any) -> bool:
    return isinstance(value, list) and all(type(item) is str for item in value)


def _is_nonnegative_int(value: Any) -> bool:
    return type(value) is int and value >= 0


def _is_positive_int(value: Any) -> bool:
    return type(value) is int and value > 0


# Field-level contracts mirror values actually emitted by loop.cycle().
# None is explicitly valid for mem_available_mb when the platform probe fails.
FIELD_VALIDATORS: Mapping[str, Callable[[Any], bool]] = MappingProxyType({
    "system.alive": lambda value: type(value) is bool,
    "system.beats": _is_nonnegative_int,
    "boundary.present": _is_string_list,
    "boundary.missing": _is_string_list,
    "metabolism.disk_free_gb": _is_nonnegative_number,
    "metabolism.mem_available_mb": lambda value: value is None or _is_nonnegative_number(value),
    "metabolism.hungry": lambda value: type(value) is bool,
    "drives.survival.level": _is_drive_level,
    "drives.curiosity.level": _is_drive_level,
    "drives.connection.level": _is_drive_level,
    "needs": _is_string_list,
    "pacemaker.interval_seconds": _is_positive_int,
    "pacemaker.load": lambda value: type(value) is str and value in {"light", "normal", "heavy"},
    "pacemaker.action": lambda value: type(value) is str and value in {"cycle", "rest", "sleep"},
    "dependencies.solo": lambda value: type(value) is bool,
    "identity.anchors_ok": lambda value: type(value) is bool,
})


FIELD_EXPECTATIONS: Mapping[str, str] = MappingProxyType({
    "system.alive": "bool",
    "system.beats": "non-negative int (bool excluded)",
    "boundary.present": "list[str]",
    "boundary.missing": "list[str]",
    "metabolism.disk_free_gb": "finite non-negative number (bool excluded)",
    "metabolism.mem_available_mb": "None or finite non-negative number (bool excluded)",
    "metabolism.hungry": "bool",
    "drives.survival.level": "finite number in [0, 1] (bool excluded)",
    "drives.curiosity.level": "finite number in [0, 1] (bool excluded)",
    "drives.connection.level": "finite number in [0, 1] (bool excluded)",
    "needs": "list[str]",
    "pacemaker.interval_seconds": "positive int (bool excluded)",
    "pacemaker.load": "one of light/normal/heavy",
    "pacemaker.action": "one of cycle/rest/sleep",
    "dependencies.solo": "bool",
    "identity.anchors_ok": "bool",
})


@dataclass(frozen=True)
class Observation:
    schema_version: str
    observation_id: str
    observed_at: str
    cycle: int | None
    source: str
    key: str
    value: Any
    status: str
    error: str | None
    evidence_ref: str | None

    def __post_init__(self) -> None:
        """Enforce metadata types and deep-freeze values at construction."""
        string_fields = (
            self.schema_version, self.observation_id, self.observed_at,
            self.source, self.key, self.status,
        )
        if any(type(value) is not str for value in string_fields):
            raise TypeError("Observation metadata fields must be strings")
        if self.cycle is not None and not _is_nonnegative_int(self.cycle):
            raise TypeError("Observation.cycle must be a non-negative int or None")
        if self.error is not None and type(self.error) is not str:
            raise TypeError("Observation.error must be str or None")
        if self.evidence_ref is not None and type(self.evidence_ref) is not str:
            raise TypeError("Observation.evidence_ref must be str or None")
        if self.schema_version != SCHEMA_VERSION:
            raise ValueError(f"unsupported Observation.schema_version: {self.schema_version}")
        if self.source != "loop.snapshot":
            raise ValueError(f"unsupported Observation.source: {self.source}")
        try:
            observation_uuid = uuid.UUID(self.observation_id)
        except (ValueError, AttributeError, TypeError) as exc:
            raise ValueError("Observation.observation_id must be a UUID") from exc
        if not isinstance(self.observed_at, str):
            raise TypeError("Observation.observed_at must be a string")
        try:
            observed_time = datetime.fromisoformat(self.observed_at.replace("Z", "+00:00"))
        except ValueError as exc:
            raise ValueError("Observation.observed_at must be a valid ISO-8601 timestamp") from exc
        if (
            observed_time.tzinfo is None
            or observed_time.utcoffset() != timedelta(0)
            or observed_time.microsecond != 0
        ):
            raise ValueError("Observation.observed_at must be UTC with second precision")
        if self.status not in VALID_STATUSES:
            raise ValueError(f"invalid Observation.status: {self.status}")
        if self.key not in FIELD_VALIDATORS:
            raise ValueError(f"unknown Observation.key: {self.key}")
        if self.status == "ok":
            if self.error is not None:
                raise ValueError("ok Observation.error must be None")
            if not FIELD_VALIDATORS[self.key](self.value):
                raise TypeError(f"Observation.value violates field contract: {self.key}")
        else:
            if not self.error:
                raise ValueError(f"{self.status} Observation.error must be non-empty")
            if self.status in {"missing", "error", "unsupported"} and self.value is not None:
                raise ValueError(f"{self.status} Observation.value must be None")
        object.__setattr__(self, "value", _freeze(self.value))


def _freeze(value: Any, active: set[int] | None = None) -> Any:
    """Detach and recursively freeze only JSON-compatible values.

    Mapping keys must be strings; arrays are lists; numbers must be finite.
    An active recursion stack detects cycles without rejecting shared subtrees.
    Unknown/custom mutable objects are rejected, never passed through.
    """
    if value is None or type(value) in (bool, int, str):
        return value
    if type(value) is float:
        if not math.isfinite(value):
            raise UnsupportedValueError("non-finite float is not valid JSON")
        return value

    if active is None:
        active = set()

    if isinstance(value, Mapping):
        identity = id(value)
        if identity in active:
            raise UnsupportedValueError("cyclic mapping is not valid JSON")
        active.add(identity)
        try:
            frozen = {}
            for key, item in value.items():
                if type(key) is not str:
                    raise UnsupportedValueError("mapping keys must be strings")
                frozen[key] = _freeze(item, active)
            return MappingProxyType(frozen)
        finally:
            active.remove(identity)

    if type(value) is list:
        identity = id(value)
        if identity in active:
            raise UnsupportedValueError("cyclic array is not valid JSON")
        active.add(identity)
        try:
            return tuple(_freeze(item, active) for item in value)
        finally:
            active.remove(identity)

    raise UnsupportedValueError(
        f"unsupported JSON value type: {type(value).__name__}"
    )


def _thaw(value: Any) -> Any:
    """Return ordinary JSON-shaped containers from an immutable observation value."""
    if isinstance(value, Mapping):
        return {key: _thaw(item) for key, item in value.items()}
    if isinstance(value, tuple):
        return [_thaw(item) for item in value]
    return value


def _normalize_time(value: datetime) -> datetime:
    """Interpret naive injected times as UTC; normalize aware times to UTC."""
    if not isinstance(value, datetime):
        raise TypeError("time value must be a datetime")
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _parse_time(value: Any) -> datetime | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        return _normalize_time(parsed)
    except (TypeError, ValueError):
        return None


def _lookup(data: Mapping[str, Any], path: tuple[str, ...]) -> tuple[bool, Any]:
    current: Any = data
    for part in path:
        if not isinstance(current, Mapping):
            raise UnsupportedValueError(f"expected an object before path segment: {part}")
        if part not in current:
            return False, None
        current = current[part]
    return True, current


def collect_observations(
    snapshot: Mapping[str, Any] | None = None,
    *,
    now: datetime | None = None,
) -> tuple[Observation, ...]:
    """Collect the frozen I1 field map without causing system side effects.

    When snapshot is omitted, only state/snapshot.json is read. An explicitly
    supplied snapshot is treated as caller-provided evidence, not mislabelled
    as a file read. Missing fields remain missing; invalid values are
    unsupported; read/processing failures are error; freshness is stale.
    """
    collected_at = _normalize_time(now if now is not None else datetime.now(timezone.utc))
    observed_at = collected_at.isoformat(timespec="seconds")
    source_ref = "state/snapshot.json" if snapshot is None else "provided.snapshot"
    try:
        data = snapshot if snapshot is not None else load_json(SNAPSHOT_FILE, None)
    except Exception as exc:  # read/JSON errors become evidence, not control flow
        message = f"{type(exc).__name__}: {exc}"
        return tuple(
            Observation(SCHEMA_VERSION, str(uuid.uuid4()), observed_at, None,
                        "loop.snapshot", key, None, "error", message, source_ref)
            for key, _ in FIELD_MAP
        )

    if data is None:
        return tuple(
            Observation(SCHEMA_VERSION, str(uuid.uuid4()), observed_at, None,
                        "loop.snapshot", key, None, "missing",
                        "snapshot not found", source_ref)
            for key, _ in FIELD_MAP
        )
    if not isinstance(data, Mapping):
        message = f"snapshot must be a mapping, got {type(data).__name__}"
        return tuple(
            Observation(SCHEMA_VERSION, str(uuid.uuid4()), observed_at, None,
                        "loop.snapshot", key, None, "error", message, source_ref)
            for key, _ in FIELD_MAP
        )
    try:
        invalid_root_keys = any(type(key) is not str for key in data)
    except Exception as exc:
        message = f"{type(exc).__name__}: {exc}"
        return tuple(
            Observation(SCHEMA_VERSION, str(uuid.uuid4()), observed_at, None,
                        "loop.snapshot", key, None, "error", message, source_ref)
            for key, _ in FIELD_MAP
        )
    if invalid_root_keys:
        message = "snapshot mapping keys must be strings"
        return tuple(
            Observation(SCHEMA_VERSION, str(uuid.uuid4()), observed_at, None,
                        "loop.snapshot", key, None, "unsupported", message, source_ref)
            for key, _ in FIELD_MAP
        )

    try:
        cycle_value = data.get("beats")
        raw_snapshot_time = data.get("time")
        snapshot_time = _parse_time(raw_snapshot_time)
    except Exception as exc:
        message = f"{type(exc).__name__}: {exc}"
        return tuple(
            Observation(SCHEMA_VERSION, str(uuid.uuid4()), observed_at, None,
                        "loop.snapshot", key, None, "error", message, source_ref)
            for key, _ in FIELD_MAP
        )

    cycle = cycle_value if _is_nonnegative_int(cycle_value) else None
    stale_reason = None
    if snapshot_time is None:
        stale_reason = "snapshot time missing or invalid"
    elif collected_at - snapshot_time > SNAPSHOT_MAX_AGE:
        stale_reason = f"snapshot older than {int(SNAPSHOT_MAX_AGE.total_seconds())} seconds"
    elif snapshot_time - collected_at > timedelta(seconds=60):
        stale_reason = "snapshot timestamp is more than 60 seconds in the future"

    evidence = source_ref
    if isinstance(raw_snapshot_time, str):
        evidence = f"{source_ref}@{raw_snapshot_time}"

    results = []
    for key, path in FIELD_MAP:
        try:
            found, value = _lookup(data, path)
            if stale_reason is not None:
                # Staleness takes precedence over missing fields and schema
                # validation. Present values still pass the JSON freeze boundary.
                results.append(Observation(
                    SCHEMA_VERSION, str(uuid.uuid4()), observed_at, cycle,
                    "loop.snapshot", key, value if found else None,
                    "stale", stale_reason, evidence,
                ))
                continue

            if not found:
                results.append(Observation(
                    SCHEMA_VERSION, str(uuid.uuid4()), observed_at, cycle,
                    "loop.snapshot", key, None, "missing",
                    "field absent from snapshot", evidence,
                ))
                continue

            validator = FIELD_VALIDATORS[key]
            if not validator(value):
                expected = FIELD_EXPECTATIONS[key]
                results.append(Observation(
                    SCHEMA_VERSION, str(uuid.uuid4()), observed_at, cycle,
                    "loop.snapshot", key, None, "unsupported",
                    f"value violates {key} type/value contract ({expected})",
                    evidence,
                ))
                continue

            results.append(Observation(
                SCHEMA_VERSION, str(uuid.uuid4()), observed_at, cycle,
                "loop.snapshot", key, value, "ok", None, evidence,
            ))
        except UnsupportedValueError as exc:
            if stale_reason is not None:
                results.append(Observation(
                    SCHEMA_VERSION, str(uuid.uuid4()), observed_at, cycle,
                    "loop.snapshot", key, None, "stale", stale_reason, evidence,
                ))
            else:
                results.append(Observation(
                    SCHEMA_VERSION, str(uuid.uuid4()), observed_at, cycle,
                    "loop.snapshot", key, None, "unsupported", str(exc), evidence,
                ))
        except Exception as exc:
            results.append(Observation(
                SCHEMA_VERSION, str(uuid.uuid4()), observed_at, cycle,
                "loop.snapshot", key, None, "error",
                f"{type(exc).__name__}: {exc}", evidence,
            ))
    return tuple(results)


def observations_as_dicts(snapshot: Mapping[str, Any] | None = None) -> list[dict[str, Any]]:
    """Serialize observations to detached, ordinary dict/list values."""
    return [
        {
            field.name: _thaw(getattr(item, field.name))
            if field.name == "value" else getattr(item, field.name)
            for field in fields(item)
        }
        for item in collect_observations(snapshot)
    ]
