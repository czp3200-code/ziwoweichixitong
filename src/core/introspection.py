"""Read-only, traceable observations of the last completed system cycle.

I1 deliberately reads the persisted snapshot only. It never runs a cycle,
resource ledger, pacemaker decision, self-model writer, or any state mutation.
"""
from __future__ import annotations

import copy
import uuid
from dataclasses import dataclass, fields
from datetime import datetime, timedelta, timezone
from types import MappingProxyType
from typing import Any, Mapping

from .state import SNAPSHOT_FILE, load_json

SCHEMA_VERSION = "1.0"
SNAPSHOT_MAX_AGE = timedelta(minutes=5)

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


def _freeze(value: Any) -> Any:
    """Recursively freeze JSON-shaped values for genuinely read-only records."""
    if isinstance(value, Mapping):
        return MappingProxyType({key: _freeze(item) for key, item in value.items()})
    if isinstance(value, (list, tuple)):
        return tuple(_freeze(item) for item in value)
    return value


def _thaw(value: Any) -> Any:
    """Return ordinary JSON-shaped containers from an immutable observation value."""
    if isinstance(value, Mapping):
        return {key: _thaw(item) for key, item in value.items()}
    if isinstance(value, tuple):
        return [_thaw(item) for item in value]
    return copy.deepcopy(value)


def _normalize_time(value: datetime) -> datetime:
    """Interpret naive injected times as UTC; normalize aware times to UTC."""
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
        if not isinstance(current, Mapping) or part not in current:
            return False, None
        current = current[part]
    return True, current


def _record(key: str, cycle: int | None, value: Any, status: str,
            error: str | None, evidence_ref: str | None, observed_at: str) -> Observation:
    detached_value = copy.deepcopy(value)
    return Observation(
        schema_version=SCHEMA_VERSION,
        observation_id=str(uuid.uuid4()),
        observed_at=observed_at,
        cycle=cycle,
        source="loop.snapshot",
        key=key,
        value=_freeze(detached_value),
        status=status,
        error=error,
        evidence_ref=evidence_ref,
    )


def collect_observations(
    snapshot: Mapping[str, Any] | None = None,
    *,
    now: datetime | None = None,
) -> tuple[Observation, ...]:
    """Collect the frozen I1 field map without causing system side effects.

    When snapshot is omitted, only state/snapshot.json is read. An explicitly
    supplied snapshot is treated as caller-provided evidence, not mislabelled
    as a file read. Each field is isolated: absent fields stay missing, and one
    malformed source cannot prevent other fields from being represented.
    """
    collected_at = _normalize_time(now if now is not None else datetime.now(timezone.utc))
    observed_at = collected_at.isoformat(timespec="seconds")
    source_ref = "state/snapshot.json" if snapshot is None else "provided.snapshot"
    try:
        data = snapshot if snapshot is not None else load_json(SNAPSHOT_FILE, None)
    except Exception as exc:  # read/JSON errors become evidence, not control flow
        message = f"{type(exc).__name__}: {exc}"
        return tuple(
            _record(key, None, None, "error", message, source_ref, observed_at)
            for key, _ in FIELD_MAP
        )

    if data is None:
        return tuple(
            _record(key, None, None, "missing", "snapshot not found", source_ref, observed_at)
            for key, _ in FIELD_MAP
        )
    if not isinstance(data, Mapping):
        message = f"snapshot must be a mapping, got {type(data).__name__}"
        return tuple(
            _record(key, None, None, "error", message, source_ref, observed_at)
            for key, _ in FIELD_MAP
        )

    cycle_value = data.get("beats")
    cycle = cycle_value if isinstance(cycle_value, int) and not isinstance(cycle_value, bool) else None
    snapshot_time = _parse_time(data.get("time"))
    stale_reason = None
    if snapshot_time is None:
        stale_reason = "snapshot time missing or invalid"
    elif collected_at - snapshot_time > SNAPSHOT_MAX_AGE:
        stale_reason = f"snapshot older than {int(SNAPSHOT_MAX_AGE.total_seconds())} seconds"
    elif snapshot_time - collected_at > timedelta(seconds=60):
        stale_reason = "snapshot timestamp is more than 60 seconds in the future"

    evidence = source_ref
    if isinstance(data.get("time"), str):
        evidence = f"{source_ref}@{data['time']}"

    results = []
    for key, path in FIELD_MAP:
        try:
            found, value = _lookup(data, path)
            if stale_reason is not None:
                results.append(_record(key, cycle, value if found else None, "stale",
                                        stale_reason, evidence, observed_at))
            elif not found:
                results.append(_record(key, cycle, None, "missing",
                                        "field absent from snapshot", evidence, observed_at))
            else:
                results.append(_record(key, cycle, value, "ok", None, evidence, observed_at))
        except Exception as exc:
            results.append(_record(key, cycle, None, "error",
                                   f"{type(exc).__name__}: {exc}", evidence, observed_at))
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
