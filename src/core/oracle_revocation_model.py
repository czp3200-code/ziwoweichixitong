"""Pure in-memory reference model for revocation monotonicity.

This module is deliberately NOT a production trust registry, durable ledger,
signature verifier, consensus protocol, or independent trust anchor. It models
state-transition invariants only. Callers must not use its results to authorize
production evidence or Nora/runtime actions.
"""
from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json
from typing import FrozenSet


class StateTransitionError(ValueError):
    """A proposed registry transition violates a model invariant."""


class SnapshotRejected(ValueError):
    """A snapshot cannot be accepted as the current anchored state."""


def _digest_payload(payload: dict) -> str:
    encoded = json.dumps(
        payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


@dataclass(frozen=True)
class RegistryState:
    registry_id: str
    sequence: int
    previous_digest: str
    active_ids: FrozenSet[str]
    revoked_ids: FrozenSet[str]
    seen_ids: FrozenSet[str]
    digest: str

    def payload(self) -> dict:
        return {
            "registry_id": self.registry_id,
            "sequence": self.sequence,
            "previous_digest": self.previous_digest,
            "active_ids": sorted(self.active_ids),
            "revoked_ids": sorted(self.revoked_ids),
            "seen_ids": sorted(self.seen_ids),
        }

    def integrity_ok(self) -> bool:
        return (
            bool(self.registry_id)
            and self.sequence >= 0
            and self.active_ids.isdisjoint(self.revoked_ids)
            and self.active_ids.issubset(self.seen_ids)
            and self.revoked_ids.issubset(self.seen_ids)
            and self.digest == _digest_payload(self.payload())
        )


def create_genesis(registry_id: str, initial_active_ids=()) -> RegistryState:
    active = frozenset(initial_active_ids)
    if not registry_id or any(not isinstance(x, str) or not x for x in active):
        raise ValueError("registry_id and lifecycle IDs must be non-empty strings")
    payload = {
        "registry_id": registry_id,
        "sequence": 0,
        "previous_digest": "",
        "active_ids": sorted(active),
        "revoked_ids": [],
        "seen_ids": sorted(active),
    }
    return RegistryState(
        registry_id=registry_id,
        sequence=0,
        previous_digest="",
        active_ids=active,
        revoked_ids=frozenset(),
        seen_ids=active,
        digest=_digest_payload(payload),
    )


def apply_transition(
    current: RegistryState,
    *,
    sequence: int,
    previous_digest: str,
    activate_ids=(),
    revoke_ids=(),
) -> RegistryState:
    """Apply one contiguous transition; lifecycle IDs are never reusable."""
    if not current.integrity_ok():
        raise StateTransitionError("current state integrity check failed")
    if sequence != current.sequence + 1:
        raise StateTransitionError("global sequence must advance by exactly one")
    if previous_digest != current.digest:
        raise StateTransitionError("previous-state digest does not match")
    activate = frozenset(activate_ids)
    revoke = frozenset(revoke_ids)
    if any(not isinstance(x, str) or not x for x in activate | revoke):
        raise StateTransitionError("lifecycle IDs must be non-empty strings")
    if activate & revoke:
        raise StateTransitionError("one transition cannot activate and revoke an ID")
    if activate & current.revoked_ids:
        raise StateTransitionError("revoked lifecycle IDs cannot be reactivated")
    if revoke - current.active_ids:
        raise StateTransitionError("only currently active IDs can be revoked")

    active = (current.active_ids - revoke) | activate
    revoked = current.revoked_ids | revoke
    seen = current.seen_ids | activate | revoke
    payload = {
        "registry_id": current.registry_id,
        "sequence": sequence,
        "previous_digest": current.digest,
        "active_ids": sorted(active),
        "revoked_ids": sorted(revoked),
        "seen_ids": sorted(seen),
    }
    result = RegistryState(
        registry_id=current.registry_id,
        sequence=sequence,
        previous_digest=current.digest,
        active_ids=frozenset(active),
        revoked_ids=frozenset(revoked),
        seen_ids=frozenset(seen),
        digest=_digest_payload(payload),
    )
    if not result.integrity_ok():
        raise StateTransitionError("constructed state failed integrity check")
    return result


def validate_snapshot_against_anchor(
    snapshot: RegistryState, *, anchor_sequence: int, anchor_digest: str
) -> str:
    """Only an exact anchor match is accepted; no chain proof is modeled."""
    if not snapshot.integrity_ok():
        raise SnapshotRejected("snapshot integrity check failed")
    if snapshot.sequence < anchor_sequence:
        raise SnapshotRejected("snapshot is behind the anchored high-watermark")
    if snapshot.sequence > anchor_sequence:
        raise SnapshotRejected("forward continuity proof is unavailable")
    if snapshot.digest != anchor_digest:
        raise SnapshotRejected("same-sequence digest conflict (split-view)")
    return "ANCHOR_MATCH"


def compare_instance_to_authority(
    instance: RegistryState, authority: RegistryState, *, authority_reachable=True
) -> str:
    """Compare a local instance view with the currently supplied authority view."""
    if not authority_reachable:
        return "UNKNOWN_AUTHORITY_UNAVAILABLE"
    if not authority.integrity_ok() or not instance.integrity_ok():
        return "UNKNOWN_STATE_INTEGRITY"
    if instance.registry_id != authority.registry_id:
        return "UNKNOWN_REGISTRY_IDENTITY"
    if instance.sequence < authority.sequence:
        return "UNKNOWN_STALE_HIGH_WATERMARK"
    if instance.sequence > authority.sequence:
        return "UNKNOWN_UNPROVEN_AHEAD"
    if instance.digest != authority.digest:
        return "SPLIT_VIEW"
    return "CURRENT_MODEL_MATCH"
