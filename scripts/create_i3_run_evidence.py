"""Create and validate I3 GitHub Actions run-evidence bundles.

This module binds a payload artifact digest to a run-identity manifest. The
manifest itself is separately signed by GitHub Actions artifact attestation.
It does not claim that the payload's real-world assertions are true.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import sys
import zipfile
from enum import Enum
from typing import Any

SCHEMA_VERSION = "1.0"
SHA256_RE = re.compile(r"^sha256:[0-9a-f]{64}$")
HEX_RE = re.compile(r"^[0-9a-f]{64}$")
COMMIT_RE = re.compile(r"^(?:[0-9a-f]{40}|[0-9a-f]{64})$")


class BindingStatus(str, Enum):
    BOUND = "BOUND"
    UNKNOWN = "UNKNOWN"
    REJECTED = "REJECTED"


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _identity_from_env(*, require_workflow_id: bool = True) -> dict[str, Any]:
    required = {
        "repository": "GITHUB_REPOSITORY",
        "workflow_name": "GITHUB_WORKFLOW",
        "workflow_ref": "GITHUB_WORKFLOW_REF",
        "workflow_sha": "GITHUB_WORKFLOW_SHA",
        "run_id": "GITHUB_RUN_ID",
        "run_attempt": "GITHUB_RUN_ATTEMPT",
        "run_number": "GITHUB_RUN_NUMBER",
        "head_sha": "GITHUB_SHA",
        "workflow_path": "I3_WORKFLOW_PATH",
        "runner_os": "RUNNER_OS",
        "job": "GITHUB_JOB",
    }
    values = {}
    missing = []
    for key, env_name in required.items():
        value = os.environ.get(env_name)
        if not value:
            missing.append(env_name)
        else:
            values[key] = value
    workflow_id = os.environ.get("I3_WORKFLOW_ID")
    if workflow_id:
        values["workflow_id"] = workflow_id
    elif require_workflow_id:
        missing.append("I3_WORKFLOW_ID")
    if missing:
        raise ValueError("missing GitHub identity environment: " + ", ".join(missing))
    numeric_fields = ("run_id", "run_attempt", "run_number") + (
        ("workflow_id",) if "workflow_id" in values else ()
    )
    for key in numeric_fields:
        if not values[key].isdigit() or int(values[key]) < 1:
            raise ValueError(f"invalid {key}")
        values[key] = int(values[key])
    if not COMMIT_RE.fullmatch(values["head_sha"]) or not COMMIT_RE.fullmatch(values["workflow_sha"]):
        raise ValueError("commit SHA fields must be full lowercase hexadecimal SHA-1/SHA-256 values")
    return values


def pack_evidence(log_path: Path, output_path: Path) -> None:
    if not log_path.is_file():
        raise FileNotFoundError(log_path)
    identity = _identity_from_env(require_workflow_id=False)
    payload_metadata = {
        "schema_version": SCHEMA_VERSION,
        "identity": identity,
        "validation_log_sha256": _sha256(log_path),
        "validation_log_name": log_path.name,
    }
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(output_path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr(
            "run_identity.json",
            json.dumps(payload_metadata, sort_keys=True, separators=(",", ":")),
        )
        archive.write(log_path, arcname="validation.log")


def write_manifest(
    payload_path: Path, output_path: Path, *, artifact_id: str,
    artifact_digest: str, artifact_name: str,
) -> None:
    identity = _identity_from_env()
    if not artifact_id.isdigit() or int(artifact_id) < 1:
        raise ValueError("artifact_id must be a positive integer")
    if not SHA256_RE.fullmatch(artifact_digest):
        raise ValueError("artifact digest must be sha256:<64 lowercase hex>")
    if not artifact_name or "/" in artifact_name or "\\" in artifact_name:
        raise ValueError("invalid artifact_name")
    manifest = {
        "schema_version": SCHEMA_VERSION,
        "identity": identity,
        "artifact": {
            "id": int(artifact_id),
            "name": artifact_name,
            "digest": artifact_digest,
        },
        "payload": {
            "name": payload_path.name,
            "sha256": _sha256(payload_path),
        },
    }
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(
        json.dumps(manifest, ensure_ascii=False, sort_keys=True, separators=(",", ":")) + "\n",
        encoding="utf-8",
    )


def assess_run_binding(
    manifest: Any, run: Any, artifact: Any, *,
    expected_repository: str, expected_workflow_path: str,
    attestation_verified: bool,
) -> BindingStatus:
    """Compare signed manifest claims with independently fetched GitHub API data.

    attestation_verified must be true only after an independent GitHub
    attestation verifier has validated the manifest subject and provenance.
    BOUND means identity/digest/signature are linked, not that payload facts
    are objectively true.
    """
    if not attestation_verified:
        return BindingStatus.UNKNOWN
    if not all(isinstance(value, dict) for value in (manifest, run, artifact)):
        return BindingStatus.UNKNOWN
    try:
        if manifest.get("schema_version") != SCHEMA_VERSION:
            return BindingStatus.REJECTED
        identity = manifest["identity"]
        artifact_claim = manifest["artifact"]
        payload = manifest["payload"]
        if not all(isinstance(value, dict) for value in (identity, artifact_claim, payload)):
            return BindingStatus.UNKNOWN

        # Missing independent API fields are UNKNOWN; contradictory values
        # are REJECTED. This distinction avoids inventing negative evidence.
        expected_pairs = (
            (identity.get("repository"), expected_repository),
            (identity.get("workflow_path"), expected_workflow_path),
            (identity.get("repository"), (run.get("repository") or {}).get("full_name")),
            (identity.get("workflow_path"), run.get("path")),
            (identity.get("workflow_id"), run.get("workflow_id")),
            (identity.get("run_id"), run.get("id")),
            (identity.get("run_attempt"), run.get("run_attempt")),
            (identity.get("run_number"), run.get("run_number")),
            (identity.get("head_sha"), run.get("head_sha")),
            (artifact_claim.get("id"), artifact.get("id")),
            (artifact_claim.get("name"), artifact.get("name")),
            (artifact_claim.get("digest"), artifact.get("digest")),
            (identity.get("run_id"), (artifact.get("workflow_run") or {}).get("id")),
            (identity.get("head_sha"), (artifact.get("workflow_run") or {}).get("head_sha")),
            ((run.get("repository") or {}).get("id"), (artifact.get("workflow_run") or {}).get("repository_id")),
            ((run.get("repository") or {}).get("id"), (artifact.get("workflow_run") or {}).get("head_repository_id")),
        )
        for claimed, observed in expected_pairs:
            if claimed is None or observed is None:
                return BindingStatus.UNKNOWN
            if claimed != observed:
                return BindingStatus.REJECTED
        if type(payload.get("name")) is not str or not payload["name"]:
            return BindingStatus.UNKNOWN
        if type(payload.get("sha256")) is not str or not HEX_RE.fullmatch(payload["sha256"]):
            return BindingStatus.REJECTED
        if not SHA256_RE.fullmatch(artifact_claim.get("digest", "")):
            return BindingStatus.REJECTED
        return BindingStatus.BOUND
    except (KeyError, AttributeError, TypeError):
        return BindingStatus.UNKNOWN


def main() -> int:
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="command", required=True)
    pack = sub.add_parser("pack")
    pack.add_argument("--log", required=True, type=Path)
    pack.add_argument("--output", required=True, type=Path)
    manifest = sub.add_parser("manifest")
    manifest.add_argument("--payload", required=True, type=Path)
    manifest.add_argument("--output", required=True, type=Path)
    manifest.add_argument("--artifact-id", required=True)
    manifest.add_argument("--artifact-digest", required=True)
    manifest.add_argument("--artifact-name", required=True)
    args = parser.parse_args()
    try:
        if args.command == "pack":
            pack_evidence(args.log, args.output)
        else:
            write_manifest(
                args.payload, args.output, artifact_id=args.artifact_id,
                artifact_digest=args.artifact_digest, artifact_name=args.artifact_name,
            )
    except (OSError, ValueError, zipfile.BadZipFile) as exc:
        print(f"evidence generation failed: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
