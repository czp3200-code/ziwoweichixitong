"""I5 experience capture and evidence-linked skill-candidate proposals.

This module records source-linked experience and creates draft candidates only.
It does not authenticate validators, approve candidates, publish stable skills,
or integrate with Nora's runtime loop.
"""
from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any

from .evolution_store import EvolutionStore, EvolutionStoreError


EXPERIENCE_SCHEMA_VERSION = 1
CANDIDATE_SCHEMA_VERSION = 1
SOURCE_TYPES = {
    "successful_task",
    "repair_failure",
    "user_correction",
    "reusable_workflow",
}
OUTCOMES = {"success", "partial", "failure", "corrected"}
VALIDATION_CLAIMS = {"pass", "fail", "unknown"}


class ExperienceValidationError(EvolutionStoreError):
    """An experience or candidate proposal does not meet its schema."""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="microseconds")


def _text(value: Any, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ExperienceValidationError(f"{field} must be a non-empty string")
    return value.strip()


def _text_list(value: Any, field: str, *, allow_empty: bool = True) -> list[str]:
    if not isinstance(value, list):
        raise ExperienceValidationError(f"{field} must be a list of strings")
    result = [_text(item, f"{field}[]") for item in value]
    if not allow_empty and not result:
        raise ExperienceValidationError(f"{field} must not be empty")
    if len(set(result)) != len(result):
        raise ExperienceValidationError(f"{field} must not contain duplicates")
    return result


def _object(value: Any, field: str) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise ExperienceValidationError(f"{field} must be an object")
    return value


def capture_experience(
    store: EvolutionStore,
    *,
    source_type: str,
    source_ref: str,
    task: str,
    environment: dict[str, Any],
    prerequisites: list[str],
    steps: list[str],
    outcome: str,
    failed_attempts: list[dict[str, Any]],
    evidence_refs: list[str],
    applicability: list[str],
    exclusions: list[str],
) -> dict[str, Any]:
    """Persist one attributable experience as its own immutable asset."""
    source_type = _text(source_type, "source_type")
    outcome = _text(outcome, "outcome")
    if source_type not in SOURCE_TYPES:
        raise ExperienceValidationError("unsupported source_type")
    if outcome not in OUTCOMES:
        raise ExperienceValidationError("unsupported outcome")
    source_ref = _text(source_ref, "source_ref")
    task = _text(task, "task")
    environment = _object(environment, "environment")
    prerequisites = _text_list(prerequisites, "prerequisites")
    steps = _text_list(steps, "steps", allow_empty=False)
    evidence_refs = _text_list(evidence_refs, "evidence_refs")
    applicability = _text_list(applicability, "applicability")
    exclusions = _text_list(exclusions, "exclusions")
    if not isinstance(failed_attempts, list) or any(
        not isinstance(item, dict) for item in failed_attempts
    ):
        raise ExperienceValidationError("failed_attempts must be a list of objects")

    experience_id = f"experience-{uuid.uuid4().hex}"
    payload = {
        "schema_version": EXPERIENCE_SCHEMA_VERSION,
        "experience_id": experience_id,
        "status": "captured",
        "captured_at": _now(),
        "source_type": source_type,
        "source_ref": source_ref,
        "task": task,
        "environment": environment,
        "prerequisites": prerequisites,
        "steps": steps,
        "failed_attempts": failed_attempts,
        "outcome": outcome,
        "evidence_refs": evidence_refs,
        "applicability": applicability,
        "exclusions": exclusions,
    }
    saved = store.save_asset(
        experience_id,
        payload,
        expected_version=0,
        provenance={
            "kind": "experience_capture",
            "source_type": source_type,
            "source_ref": source_ref,
        },
    )
    return {"experience_id": experience_id, **saved}


def propose_skill_candidate(
    store: EvolutionStore,
    *,
    experience_id: str,
    skill_name: str,
    problem: str,
    preconditions: list[str],
    steps: list[str],
    failure_modes: list[str],
    evidence_refs: list[str],
    applicability: list[str],
    exclusions: list[str],
) -> dict[str, Any]:
    """Create a draft candidate while preserving its experience lineage."""
    experience = store.load_asset(experience_id)["payload"]
    if (type(experience.get("schema_version")) is not int
            or experience.get("schema_version") != EXPERIENCE_SCHEMA_VERSION
            or experience.get("status") != "captured"):
        raise ExperienceValidationError("source experience schema/status is not eligible")
    if experience.get("outcome") == "failure":
        raise ExperienceValidationError("failure-only experience cannot become a skill candidate")
    source_evidence = _text_list(experience.get("evidence_refs"), "source evidence_refs")
    supplied_evidence = _text_list(evidence_refs, "evidence_refs")
    combined_evidence = list(dict.fromkeys(source_evidence + supplied_evidence))
    if not combined_evidence:
        raise ExperienceValidationError("candidate requires source-linked evidence_refs")

    skill_name = _text(skill_name, "skill_name")
    problem = _text(problem, "problem")
    preconditions = _text_list(preconditions, "preconditions")
    steps = _text_list(steps, "steps", allow_empty=False)
    failure_modes = _text_list(failure_modes, "failure_modes")
    applicability = _text_list(applicability, "applicability")
    exclusions = _text_list(exclusions, "exclusions")

    candidate_id = f"candidate-{uuid.uuid4().hex}"
    payload = {
        "schema_version": CANDIDATE_SCHEMA_VERSION,
        "candidate_id": candidate_id,
        "status": "draft",
        "created_at": _now(),
        "skill_name": skill_name,
        "problem": problem,
        "preconditions": preconditions,
        "steps": steps,
        "failure_modes": failure_modes,
        "source_experience_ids": [experience_id],
        "source_evidence_refs": source_evidence,
        "evidence_refs": combined_evidence,
        "applicability": applicability,
        "exclusions": exclusions,
        "validation_state": "not_run",
        "validation_report": None,
        "approval_state": "not_requested",
        "publication_state": "unpublished",
    }
    saved = store.save_asset(
        candidate_id,
        payload,
        expected_version=0,
        provenance={
            "kind": "skill_candidate_proposal",
            "source_experience_id": experience_id,
            "source_ref": experience["source_ref"],
        },
    )
    return {"candidate_id": candidate_id, **saved}


def record_validation_claim(
    store: EvolutionStore,
    *,
    candidate_id: str,
    expected_version: int,
    claimed_result: str,
    test_ids: list[str],
    evidence_refs: list[str],
    summary: str,
) -> dict[str, Any]:
    """Record a caller-supplied validation claim without authenticating it.

    A claimed pass is deliberately not promoted to a trusted 'validated'
    state. Approval and publication remain unavailable in this module.
    """
    claimed_result = _text(claimed_result, "claimed_result")
    if claimed_result not in VALIDATION_CLAIMS:
        raise ExperienceValidationError("claimed_result must be pass, fail, or unknown")
    test_ids = _text_list(test_ids, "test_ids")
    evidence_refs = _text_list(evidence_refs, "evidence_refs")
    summary = _text(summary, "summary")
    loaded = store.load_asset(candidate_id)
    payload = loaded["payload"]
    if (type(payload.get("schema_version")) is not int
            or payload.get("schema_version") != CANDIDATE_SCHEMA_VERSION):
        raise ExperienceValidationError("unsupported candidate schema")
    if payload.get("status") != "draft":
        raise ExperienceValidationError("only draft candidates accept validation claims")

    effective_result = claimed_result
    if claimed_result == "pass" and (not test_ids or not evidence_refs):
        effective_result = "unknown"
    report = {
        "recorded_at": _now(),
        "claimed_result": claimed_result,
        "effective_result": effective_result,
        "test_ids": test_ids,
        "evidence_refs": evidence_refs,
        "summary": summary,
        "authenticated": False,
    }
    payload = dict(payload)
    payload["validation_state"] = "claim_" + effective_result
    payload["validation_report"] = report
    payload["approval_state"] = "not_requested"
    payload["publication_state"] = "unpublished"
    return store.save_asset(
        candidate_id,
        payload,
        expected_version=expected_version,
        provenance={
            "kind": "validation_claim",
            "claimed_result": claimed_result,
            "authenticated": False,
        },
    )
