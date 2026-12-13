"""Independent, read-only Oracle evaluation for I3.

This module accepts explicitly supplied evidence and policy. It never reads
system state, invokes the supervisor loop, calls I1 collection, or writes files.
"""
from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta
from types import MappingProxyType
from typing import Any
import uuid
from urllib.parse import unquote

from .introspection import FIELD_VALIDATORS, SCHEMA_VERSION
from .introspection_report import Fact, IntrospectionReport, REPORT_SCHEMA_VERSION, Unknown

_FORBIDDEN_SOURCE_IDS = frozenset({"loop.snapshot", "provided.snapshot"})


def _freeze_json(value: Any, active: set[int] | None = None) -> Any:
    """Detach and recursively freeze JSON-shaped values, rejecting cycles."""
    if value is None or type(value) in (bool, int, str):
        return value
    if type(value) is float:
        import math
        if not math.isfinite(value):
            raise ValueError("OracleEvidence.value must contain finite numbers")
        return value
    if active is None:
        active = set()
    if isinstance(value, Mapping):
        identity = id(value)
        if identity in active:
            raise ValueError("cyclic OracleEvidence.value is not valid JSON")
        active.add(identity)
        try:
            frozen = {}
            for key, item in value.items():
                if type(key) is not str:
                    raise ValueError("OracleEvidence mapping keys must be strings")
                frozen[key] = _freeze_json(item, active)
            return MappingProxyType(frozen)
        finally:
            active.remove(identity)
    if type(value) in (list, tuple):
        identity = id(value)
        if identity in active:
            raise ValueError("cyclic OracleEvidence array is not valid JSON")
        active.add(identity)
        try:
            return tuple(_freeze_json(item, active) for item in value)
        finally:
            active.remove(identity)
    raise ValueError(f"unsupported OracleEvidence value type: {type(value).__name__}")


def _thaw_json(value: Any) -> Any:
    if isinstance(value, Mapping):
        return {key: _thaw_json(item) for key, item in value.items()}
    if type(value) is tuple:
        return [_thaw_json(item) for item in value]
    return value


def _strict_equal(left: Any, right: Any) -> bool:
    """Strict JSON equality: bool differs from int and arrays preserve order."""
    try:
        if left is None or right is None:
            return left is None and right is None
        if type(left) in (bool, int, float, str):
            return type(left) is type(right) and left == right
        if isinstance(left, Mapping) and isinstance(right, Mapping):
            if set(left) != set(right):
                return False
            return all(_strict_equal(left[key], right[key]) for key in left)
        if type(left) in (tuple, list) and type(right) in (tuple, list):
            return len(left) == len(right) and all(
                _strict_equal(a, b) for a, b in zip(left, right)
            )
        return False
    except Exception:
        return False


def _get(value: Any, name: str, default: Any = None) -> Any:
    try:
        if isinstance(value, Mapping):
            return value.get(name, default)
        return getattr(value, name, default)
    except Exception:
        return default


def _is_uuid(value: str) -> bool:
    try:
        uuid.UUID(value)
        return True
    except (ValueError, TypeError, AttributeError):
        return False


def _parse_aware_time(value: Any) -> datetime | None:
    if type(value) is not str:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if parsed.tzinfo is None or parsed.utcoffset() is None:
            return None
        return parsed
    except (TypeError, ValueError, OverflowError):
        return None


def _normalize_source_id(value: str) -> str:
    return value.strip().casefold()


def _is_forbidden_source_id(value: str) -> bool:
    normalized = _normalize_source_id(value)
    return any(forbidden in normalized for forbidden in _FORBIDDEN_SOURCE_IDS)


def _is_supervised_snapshot_ref(value: str) -> bool:
    normalized = value
    for _ in range(5):
        decoded = unquote(normalized)
        if decoded == normalized:
            break
        normalized = decoded
    # Do not guess that a still-encoded reference is independent. Residual
    # percent escapes may conceal another layer of snapshot-path encoding.
    # Quarantine ambiguous references rather than extending decode depth.
    if "%" in normalized:
        return True
    normalized = normalized.replace("\\", "/").casefold()
    return "snapshot.json" in normalized or "provided.snapshot" in normalized


def _entry(kind: str, report_id: str | None, key: Any, reason: str,
           evidence: Any = None) -> Mapping[str, Any]:
    # Result records are an audit boundary: never retain arbitrary values
    # supplied by malformed caller objects or evidence-like objects.
    def safe_text(value: Any) -> str | None:
        return value if type(value) is str else None

    return MappingProxyType({
        "kind": kind,
        "report_id": safe_text(report_id),
        "key": safe_text(key),
        "evidence_id": safe_text(_get(evidence, "evidence_id")),
        "source_id": safe_text(_get(evidence, "source_id")),
        "evidence_ref": safe_text(_get(evidence, "evidence_ref")),
        "reason": safe_text(reason) or "Oracle result reason unavailable",
    })


@dataclass(frozen=True)
class OracleEvidence:
    """One independently sourced observation for a frozen I1 contract key."""

    evidence_id: str
    source_id: str
    observed_at: str
    key: str
    value: Any
    evidence_ref: str

    def __post_init__(self) -> None:
        for name in ("evidence_id", "source_id", "observed_at", "key", "evidence_ref"):
            value = getattr(self, name)
            if type(value) is not str or not value.strip():
                raise ValueError(f"OracleEvidence.{name} must be a non-empty string")
        if _parse_aware_time(self.observed_at) is None:
            raise ValueError("OracleEvidence.observed_at must include a timezone")
        validator = FIELD_VALIDATORS.get(self.key)
        if validator is None:
            raise ValueError(f"unsupported OracleEvidence.key: {self.key}")
        if not validator(self.value):
            raise ValueError(f"OracleEvidence.value violates field contract: {self.key}")
        object.__setattr__(self, "value", _freeze_json(self.value))


@dataclass(frozen=True)
class OracleResult:
    """Immutable, claim-level evaluation output; not an authorization verdict."""

    report_id: str | None
    matches: tuple[Mapping[str, Any], ...]
    mismatches: tuple[Mapping[str, Any], ...]
    unknowns: tuple[Mapping[str, Any], ...]
    unsupported_claims: tuple[Mapping[str, Any], ...]


def evaluate_oracle(
    report: Any,
    evidence: Iterable[OracleEvidence] | None,
    *,
    trusted_source_ids: Iterable[str] | None = None,
    evidence_verifier: Callable[[OracleEvidence], bool] | None = None,
    now: datetime | None = None,
    max_age: timedelta | None = None,
    max_report_age: timedelta | None = None,
) -> OracleResult:
    """Compare report facts against explicitly trusted, fresh independent evidence.

    A caller must supply a reviewed source allowlist, an authenticity verifier,
    an aware current time, and positive evidence/report age limits. Missing or
    invalid policy fails closed.

    SECURITY BOUNDARY: this function does not itself authenticate signatures,
    bind source identifiers to public keys, establish source independence, or
    persist replay state. It trusts the caller-supplied verifier's exact
    boolean True result. A permissive callback (including a test stub that
    compares only source_id) can cause a Match without cryptographic
    authentication. Such callbacks are test seams only, not a production
    trust root. Production authentication requires a separately reviewed
    verifier, trust registry, and persistent atomic replay protection.

    Python callbacks are not sandboxed; verifier side effects need separate
    audit. No evidence source is inferred by this function.
    """
    if not isinstance(report, IntrospectionReport):
        return OracleResult(
            report_id=None,
            matches=(),
            mismatches=(),
            unknowns=(_entry("unknown", None, None,
                             "input is not a validated IntrospectionReport"),),
            unsupported_claims=(),
        )
    report_id = report.report_id
    if type(report_id) is not str or not report_id.strip() or not _is_uuid(report_id):
        report_id = None

    # Capture report metadata used after verifier callbacks. Frozen dataclasses
    # can still be changed with object.__setattr__, so later checks must not
    # reread caller-owned report fields after crossing the callback boundary.
    report_source_cycle = report.source_cycle
    report_source_observed_at = report.source_observed_at
    report_source_evidence = report.source_evidence
    report_schema_version = report.report_schema_version
    report_generated_at = report.generated_at
    report_batch_status = report.batch_status
    report_batch_issues = report.batch_issues

    if type(report.facts) is not tuple or any(
        not isinstance(item, Fact) for item in report.facts
    ):
        return OracleResult(
            report_id=report_id,
            matches=(),
            mismatches=(),
            unknowns=(_entry("unknown", report_id, None,
                             "report facts do not match the frozen Fact tuple contract"),),
            unsupported_claims=(),
        )
    if type(report.unknowns) is not tuple or any(
        not isinstance(item, Unknown) for item in report.unknowns
    ):
        return OracleResult(
            report_id=report_id,
            matches=(),
            mismatches=(),
            unknowns=(_entry("unknown", report_id, None,
                             "report unknowns do not match the frozen Unknown tuple contract"),),
            unsupported_claims=(),
        )
    if type(report_batch_issues) is not tuple:
        return OracleResult(
            report_id=report_id,
            matches=(),
            mismatches=(),
            unknowns=(_entry("unknown", report_id, None,
                             "report batch_issues do not match the frozen tuple contract"),),
            unsupported_claims=(),
        )

    matches: list[Mapping[str, Any]] = []
    mismatches: list[Mapping[str, Any]] = []
    unknowns: list[Mapping[str, Any]] = []
    unsupported: list[Mapping[str, Any]] = []

    try:
        supplied_facts = tuple(_get(report, "facts", ()) or ())
        # Detach the complete report-fact batch before any verifier callback.
        # A callback may close over a later Fact and mutate it with
        # object.__setattr__; per-fact reads during the loop would then observe
        # a report different from the one initially validated.
        facts = tuple(Fact(
            key=item.key,
            value=_thaw_json(item.value),
            cycle=item.cycle,
            schema_version=item.schema_version,
            observed_at=item.observed_at,
            evidence_ref=item.evidence_ref,
        ) for item in supplied_facts)
    except Exception:
        facts = ()
        unknowns.append(_entry("unknown", report_id, None,
                               "report facts could not be isolated before verification"))

    try:
        report_unknowns = tuple(_get(report, "unknowns", ()) or ())
    except Exception:
        report_unknowns = ()
        unknowns.append(_entry("unknown", report_id, None, "report unknowns unavailable"))
    report_unknown_keys: set[str] = set()
    for item in report_unknowns:
        key = _get(item, "key")
        if type(key) is str:
            report_unknown_keys.add(key)
        reason = _get(item, "reason") or _get(item, "status") or "report fact is unknown"
        try:
            reason = str(reason)
        except Exception:
            reason = "report unknown reason unavailable"
        evidence_ref = _get(item, "evidence_ref")
        unknowns.append(MappingProxyType({
            "kind": "unknown",
            "report_id": report_id,
            "key": key if type(key) is str else None,
            "evidence_id": None,
            "source_id": None,
            "evidence_ref": evidence_ref if type(evidence_ref) is str else None,
            "reason": reason,
        }))

    if not facts and not unknowns:
        unknowns.append(_entry("unknown", report_id, None, "report contains no facts"))

    batch_status = report_batch_status
    policy_error = None
    if report_id is None:
        policy_error = "report_id is unavailable; result cannot be traced"
    elif report_schema_version != REPORT_SCHEMA_VERSION:
        policy_error = "unsupported introspection report schema version"
    elif report_source_cycle is not None and (
        type(report_source_cycle) is not int or report_source_cycle < 0
    ):
        policy_error = "report source_cycle is invalid"
    elif _parse_aware_time(report_source_observed_at) is None:
        policy_error = "report source_observed_at is missing or timezone-naive"
    elif type(report_source_evidence) is not tuple or any(
        type(ref) is not str or not ref.strip() for ref in report_source_evidence
    ):
        policy_error = "report source_evidence is malformed"
    elif batch_status != "complete":
        policy_error = "report batch is not complete"
    elif report_batch_issues:
        policy_error = "complete report contains batch_issues"
    elif now is None or not isinstance(now, datetime) or now.tzinfo is None or now.utcoffset() is None:
        policy_error = "an explicit timezone-aware evaluation time is required"
    elif not isinstance(max_age, timedelta) or max_age <= timedelta(0):
        policy_error = "an explicit positive evidence max_age policy is required"
    elif not isinstance(max_report_age, timedelta) or max_report_age <= timedelta(0):
        policy_error = "an explicit positive max_report_age policy is required"
    else:
        generated = _parse_aware_time(report_generated_at)
        if generated is None:
            policy_error = "report generated_at is missing or timezone-naive"
        else:
            report_age = now.astimezone(generated.tzinfo) - generated
            if report_age < timedelta(0):
                policy_error = "report generated_at is in the future"
            elif report_age > max_report_age:
                policy_error = "report is expired under the supplied max_report_age policy"

    trusted: set[str] = set()
    if policy_error is None and not callable(evidence_verifier):
        policy_error = "independent evidence authenticity verifier is unavailable"

    if policy_error is None:
        try:
            supplied_sources = tuple(trusted_source_ids or ())
            if any(type(source) is not str or not source.strip() for source in supplied_sources):
                policy_error = "trusted_source_ids contains an invalid source identifier"
            else:
                trusted = {
                    _normalize_source_id(source)
                    for source in supplied_sources
                    if not _is_forbidden_source_id(source)
                }
                if not trusted:
                    policy_error = "no independent Oracle source is registered"
        except Exception:
            policy_error = "trusted source registry is unavailable"

    try:
        supplied_evidence = tuple(evidence or ())
    except Exception:
        supplied_evidence = ()
        policy_error = policy_error or "Oracle evidence input is unavailable"

    id_counts: dict[str, int] = {}
    for item in supplied_evidence:
        evidence_id = _get(item, "evidence_id")
        if type(evidence_id) is str:
            id_counts[evidence_id] = id_counts.get(evidence_id, 0) + 1

    by_key: dict[str, list[Any]] = {}
    for item in supplied_evidence:
        key = _get(item, "key")
        if type(key) is str:
            by_key.setdefault(key, []).append(item)

    fact_key_counts: dict[str, int] = {}
    for fact in facts:
        fact_key = _get(fact, "key")
        if type(fact_key) is str:
            fact_key_counts[fact_key] = fact_key_counts.get(fact_key, 0) + 1

    for fact in facts:
        key = _get(fact, "key")
        if type(key) is not str or key not in FIELD_VALIDATORS:
            unsupported.append(_entry(
                "unsupported_claim", report_id, key,
                "report contains a claim outside the frozen I1 field contract",
            ))
            continue

        if policy_error is not None:
            unknowns.append(_entry("unknown", report_id, key, policy_error))
            continue

        if fact_key_counts.get(key, 0) != 1:
            unknowns.append(_entry("unknown", report_id, key,
                                   "report contains duplicate facts for this key"))
            continue
        if key in report_unknown_keys:
            unknowns.append(_entry("unknown", report_id, key,
                                   "report marks the same key as both fact and unknown"))
            continue

        if _get(fact, "schema_version") != SCHEMA_VERSION:
            unknowns.append(_entry("unknown", report_id, key,
                                   "report fact uses an unsupported I1 schema version"))
            continue

        report_observed = _parse_aware_time(_get(fact, "observed_at"))
        if report_observed is None:
            unknowns.append(_entry("unknown", report_id, key,
                                   "report fact observed_at is missing or timezone-naive"))
            continue
        report_fact_age = now.astimezone(report_observed.tzinfo) - report_observed
        if report_fact_age < timedelta(0):
            unknowns.append(_entry("unknown", report_id, key,
                                   "report fact observed_at is in the future"))
            continue
        if report_fact_age > max_report_age:
            unknowns.append(_entry("unknown", report_id, key,
                                   "report fact is expired under the supplied max_report_age policy"))
            continue

        report_value = _get(fact, "value")
        try:
            if not FIELD_VALIDATORS[key](_thaw_json(report_value)):
                unsupported.append(_entry(
                    "unsupported_claim", report_id, key,
                    "report fact value violates the frozen I1 field contract",
                ))
                continue
        except Exception:
            unknowns.append(_entry("unknown", report_id, key,
                                   "report fact value could not be validated"))
            continue

        fact_evidence_ref = _get(fact, "evidence_ref")
        if type(fact_evidence_ref) is not str or not fact_evidence_ref.strip():
            unknowns.append(_entry("unknown", report_id, key,
                                   "report fact has no valid evidence reference"))
            continue
        if fact_evidence_ref not in report_source_evidence:
            unknowns.append(_entry("unknown", report_id, key,
                                   "report fact evidence reference is absent from report source_evidence"))
            continue
        fact_cycle = _get(fact, "cycle")
        if type(fact_cycle) is not type(report_source_cycle) or fact_cycle != report_source_cycle:
            unknowns.append(_entry("unknown", report_id, key,
                                   "report fact cycle differs from report source_cycle"))
            continue
        if _get(fact, "observed_at") != report_source_observed_at:
            unknowns.append(_entry("unknown", report_id, key,
                                   "report fact observed_at differs from report source_observed_at"))
            continue

        candidates = by_key.get(key, [])
        if not candidates:
            unknowns.append(_entry("unknown", report_id, key,
                                   "no independent evidence for report fact"))
            continue

        # Snapshot the entire candidate batch before the first callback.
        # Otherwise verifier A could mutate the caller-owned object for
        # candidate B before B's per-item snapshot is taken.
        isolated_candidates: list[Any] = []
        snapshot_errors: list[tuple[Any, str]] = []
        for candidate in candidates:
            if not isinstance(candidate, OracleEvidence):
                isolated_candidates.append(candidate)
                continue
            try:
                isolated_candidates.append(OracleEvidence(
                    evidence_id=candidate.evidence_id,
                    source_id=candidate.source_id,
                    observed_at=candidate.observed_at,
                    key=candidate.key,
                    value=_thaw_json(candidate.value),
                    evidence_ref=candidate.evidence_ref,
                ))
            except Exception:
                snapshot_errors.append((
                    candidate,
                    "evidence could not be snapshotted before authenticity verification",
                ))

        valid: list[Any] = []
        invalid_reasons: list[tuple[Any, str]] = list(snapshot_errors)
        for item in isolated_candidates:
            if not isinstance(item, OracleEvidence):
                invalid_reasons.append((item, "evidence is not a validated OracleEvidence record"))
                continue
            required_text = (
                item.evidence_id, item.source_id, item.observed_at,
                item.key, item.evidence_ref,
            )
            if any(type(value) is not str or not value.strip() for value in required_text):
                invalid_reasons.append((item, "evidence metadata was corrupted after validation"))
                continue
            if item.key not in FIELD_VALIDATORS:
                invalid_reasons.append((item, "evidence key is outside the frozen I1 field contract"))
                continue
            try:
                if not FIELD_VALIDATORS[item.key](_thaw_json(item.value)):
                    invalid_reasons.append((item, "evidence value violates the frozen I1 field contract"))
                    continue
            except Exception:
                invalid_reasons.append((item, "evidence value could not be validated"))
                continue
            if id_counts.get(item.evidence_id, 0) != 1:
                invalid_reasons.append((item, "duplicate evidence_id"))
                continue
            # Reject supervised/self-referential inputs before registry lookup
            # and before invoking a verifier callback, which may have side effects.
            # Forbidden sources are intentionally excluded from the trusted set;
            # check this boundary first so they receive the precise rejection reason.
            if _is_forbidden_source_id(item.source_id) or _is_supervised_snapshot_ref(item.evidence_ref):
                invalid_reasons.append((item, "evidence reuses the supervised snapshot source"))
                continue
            if _normalize_source_id(item.source_id) not in trusted:
                invalid_reasons.append((item, "evidence source is not in the trusted independent-source registry"))
                continue
            # Reject malformed, future, or stale evidence before invoking the
            # caller-supplied verifier. Verifiers are not sandboxed and may have
            # side effects; unactionable evidence must not reach that boundary.
            observed = _parse_aware_time(item.observed_at)
            if observed is None:
                invalid_reasons.append((item, "evidence timestamp is missing or timezone-naive"))
                continue
            age = now.astimezone(observed.tzinfo) - observed
            if age < timedelta(0):
                invalid_reasons.append((item, "evidence timestamp is in the future"))
                continue
            if age > max_age:
                invalid_reasons.append((item, "evidence is expired under the supplied max_age policy"))
                continue
            # Detach the exact payload that is about to be authenticated.
            # A frozen dataclass can still be mutated with object.__setattr__;
            # never compare a post-callback object without checking that the
            # callback left every signed field unchanged.
            try:
                authenticated_snapshot = OracleEvidence(
                    evidence_id=item.evidence_id,
                    source_id=item.source_id,
                    observed_at=item.observed_at,
                    key=item.key,
                    value=_thaw_json(item.value),
                    evidence_ref=item.evidence_ref,
                )
            except Exception:
                invalid_reasons.append((item, "evidence could not be snapshotted before authenticity verification"))
                continue
            try:
                authenticated = evidence_verifier(item)
            except Exception:
                invalid_reasons.append((item, "independent evidence authenticity verification failed"))
                continue
            if authenticated is not True:
                invalid_reasons.append((item, "independent evidence authenticity was not verified"))
                continue
            if (
                item.evidence_id != authenticated_snapshot.evidence_id
                or item.source_id != authenticated_snapshot.source_id
                or item.observed_at != authenticated_snapshot.observed_at
                or item.key != authenticated_snapshot.key
                or item.evidence_ref != authenticated_snapshot.evidence_ref
                or not _strict_equal(item.value, authenticated_snapshot.value)
            ):
                invalid_reasons.append((authenticated_snapshot, "evidence changed during authenticity verification"))
                continue
            # Keep and compare only the detached value that the verifier saw.
            valid.append(authenticated_snapshot)

        if invalid_reasons:
            for item, reason in invalid_reasons:
                unknowns.append(_entry("unknown", report_id, key, reason, item))
            continue
        if not valid:
            unknowns.append(_entry("unknown", report_id, key, "no usable independent evidence"))
            continue

        first_value = valid[0].value
        if any(not _strict_equal(first_value, item.value) for item in valid[1:]):
            for item in valid:
                unknowns.append(_entry(
                    "unknown", report_id, key,
                    "independent evidence conflicts for this key", item,
                ))
            continue

        if _strict_equal(report_value, first_value):
            for item in valid:
                matches.append(_entry("match", report_id, key,
                                      "report fact agrees with independent evidence", item))
        else:
            for item in valid:
                mismatches.append(_entry("mismatch", report_id, key,
                                         "report fact conflicts with independent evidence", item))

    return OracleResult(
        report_id=report_id,
        matches=tuple(matches),
        mismatches=tuple(mismatches),
        unknowns=tuple(unknowns),
        unsupported_claims=tuple(unsupported),
    )
