"""Minimal versioned storage for I5 evolution assets.

This is a local, single-writer persistence adapter, not a distributed database,
security boundary, or independent trust root. It never edits identity/rules or
the Nora runtime loop. Writes are confined to the caller-supplied store root.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import tempfile
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from . import boundary
from .state import STATE_DIR


SCHEMA_VERSION = 1
_ASSET_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
_LOCK = threading.RLock()


class EvolutionStoreError(Exception):
    """Base error for evolution-store operations."""


class VersionConflict(EvolutionStoreError):
    """The caller's expected version does not match the current version."""


class StoreCorruption(EvolutionStoreError):
    """Persisted data failed structural or digest validation."""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="microseconds")


def _canonical(value: Any) -> bytes:
    try:
        text = json.dumps(
            value, ensure_ascii=False, sort_keys=True,
            separators=(",", ":"), allow_nan=False,
        )
    except (TypeError, ValueError) as exc:
        raise EvolutionStoreError(f"value is not strict JSON: {exc}") from exc
    return text.encode("utf-8")


def _digest(value: Any) -> str:
    return hashlib.sha256(_canonical(value)).hexdigest()


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"duplicate JSON key: {key}")
        result[key] = value
    return result


def _reject_constant(value):
    raise ValueError(f"non-finite JSON constant: {value}")


class EvolutionStore:
    """Atomic local versions, immutable snapshots, and monotonic rollback."""

    def __init__(self, root: str | os.PathLike[str] | None = None):
        self.root = Path(root) if root is not None else Path(STATE_DIR) / "evolution"

    def _asset_id(self, asset_id: str) -> str:
        if not isinstance(asset_id, str) or not _ASSET_ID.fullmatch(asset_id):
            raise EvolutionStoreError("invalid asset_id")
        if asset_id in {".", ".."}:
            raise EvolutionStoreError("invalid asset_id")
        return asset_id

    def _asset_dir(self, asset_id: str) -> Path:
        return self.root / "assets" / self._asset_id(asset_id)

    def _pointer_path(self, asset_id: str) -> Path:
        return self._asset_dir(asset_id) / "current.json"

    def _version_path(self, asset_id: str, version: int) -> Path:
        return self._asset_dir(asset_id) / "versions" / f"version-{version:08d}.json"

    @staticmethod
    def _read(path: Path) -> dict[str, Any]:
        try:
            value = json.loads(
                path.read_text(encoding="utf-8"),
                object_pairs_hook=_unique_object,
                parse_constant=_reject_constant,
            )
        except FileNotFoundError:
            raise
        except (OSError, UnicodeError, json.JSONDecodeError) as exc:
            raise StoreCorruption(f"cannot read {path}: {exc}") from exc
        if not isinstance(value, dict):
            raise StoreCorruption(f"expected JSON object in {path}")
        return value

    def _authorize_write(self, path: Path, data: bytes) -> None:
        try:
            relative = path.relative_to(self.root).as_posix()
        except ValueError as exc:
            raise EvolutionStoreError("write path escapes evolution store root") from exc
        allowed, reason = boundary.can_write(
            f"state/evolution/{relative}", data.decode("utf-8")
        )
        if not allowed:
            raise EvolutionStoreError(f"boundary rejected write: {reason}")

    def _atomic_replace(self, path: Path, data: bytes) -> None:
        self._authorize_write(path, data)
        path.parent.mkdir(parents=True, exist_ok=True)
        fd, temp_name = tempfile.mkstemp(prefix=".tmp-", dir=str(path.parent))
        try:
            with os.fdopen(fd, "wb") as stream:
                stream.write(data)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temp_name, path)
        except Exception:
            try:
                os.unlink(temp_name)
            except FileNotFoundError:
                pass
            raise

    def _write_immutable(self, path: Path, data: bytes) -> None:
        # Publish only a fully written temporary file. The adapter is single-writer;
        # the existence check prevents accidental replacement of prior immutable data.
        if path.exists():
            raise VersionConflict(f"immutable record already exists: {path.name}")
        self._atomic_replace(path, data)

    def _current(self, asset_id: str) -> dict[str, Any] | None:
        try:
            pointer = self._read(self._pointer_path(asset_id))
        except FileNotFoundError:
            return None
        required = {"schema_version", "asset_id", "version", "digest", "updated_at"}
        if (set(pointer) != required
                or type(pointer.get("schema_version")) is not int
                or pointer.get("schema_version") != SCHEMA_VERSION):
            raise StoreCorruption("invalid current pointer schema")
        if pointer.get("asset_id") != asset_id or type(pointer.get("version")) is not int or pointer["version"] < 1:
            raise StoreCorruption("invalid current pointer identity/version")
        if not isinstance(pointer.get("digest"), str):
            raise StoreCorruption("invalid current pointer digest")
        return pointer

    def _read_version(self, asset_id: str, version: int) -> dict[str, Any]:
        try:
            record = self._read(self._version_path(asset_id, version))
        except FileNotFoundError as exc:
            raise StoreCorruption(
                f"version record is missing: {asset_id}@{version}"
            ) from exc
        required = {
            "schema_version", "asset_id", "version", "created_at",
            "payload", "payload_digest", "provenance",
        }
        if (set(record) != required
                or type(record.get("schema_version")) is not int
                or record.get("schema_version") != SCHEMA_VERSION):
            raise StoreCorruption("invalid version record schema")
        if record.get("asset_id") != asset_id or type(record.get("version")) is not int or record["version"] != version:
            raise StoreCorruption("version record identity mismatch")
        if not isinstance(record.get("payload"), dict) or not isinstance(record.get("provenance"), dict):
            raise StoreCorruption("version payload/provenance must be objects")
        if _digest(record["payload"]) != record.get("payload_digest"):
            raise StoreCorruption("version payload digest mismatch")
        return record

    def save_asset(
        self,
        asset_id: str,
        payload: dict[str, Any],
        *,
        expected_version: int,
        provenance: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Save a new immutable version and atomically move the current pointer.

        expected_version=0 means the asset must not yet exist. The adapter is
        single-writer; the in-process lock is not a cross-process CAS primitive.
        """
        self._asset_id(asset_id)
        if not isinstance(payload, dict):
            raise EvolutionStoreError("payload must be a JSON object")
        if provenance is None:
            provenance = {}
        if not isinstance(provenance, dict):
            raise EvolutionStoreError("provenance must be a JSON object")
        payload_bytes = _canonical(payload)
        provenance_bytes = _canonical(provenance)
        del payload_bytes, provenance_bytes  # validate before touching disk

        with _LOCK:
            current = self._current(asset_id)
            current_version = current["version"] if current else 0
            if type(expected_version) is not int or expected_version < 0:
                raise EvolutionStoreError("expected_version must be a non-negative integer")
            if expected_version != current_version:
                raise VersionConflict(
                    f"expected version {expected_version}, current version is {current_version}"
                )
            versions_dir = self._asset_dir(asset_id) / "versions"
            existing = []
            if versions_dir.exists():
                for item in versions_dir.glob("version-*.json"):
                    match = re.fullmatch(r"version-(\d{8})\.json", item.name)
                    if match:
                        existing.append(int(match.group(1)))
            # Gaps are permitted after an interrupted write; version numbers never reuse files.
            version = max([current_version, *existing], default=0) + 1
            record = {
                "schema_version": SCHEMA_VERSION,
                "asset_id": asset_id,
                "version": version,
                "created_at": _now(),
                "payload": payload,
                "payload_digest": _digest(payload),
                "provenance": provenance,
            }
            self._write_immutable(
                self._version_path(asset_id, version), _canonical(record)
            )
            pointer = {
                "schema_version": SCHEMA_VERSION,
                "asset_id": asset_id,
                "version": version,
                "digest": record["payload_digest"],
                "updated_at": _now(),
            }
            self._atomic_replace(self._pointer_path(asset_id), _canonical(pointer))
            return {"asset_id": asset_id, "version": version, "digest": record["payload_digest"]}

    def load_asset(self, asset_id: str) -> dict[str, Any]:
        self._asset_id(asset_id)
        pointer = self._current(asset_id)
        if pointer is None:
            raise FileNotFoundError(f"asset not found: {asset_id}")
        record = self._read_version(asset_id, pointer["version"])
        if record["payload_digest"] != pointer["digest"]:
            raise StoreCorruption("current pointer digest does not match version")
        return {
            "asset_id": asset_id,
            "version": pointer["version"],
            "digest": pointer["digest"],
            "payload": record["payload"],
            "provenance": record["provenance"],
        }

    def list_versions(self, asset_id: str) -> list[dict[str, Any]]:
        self._asset_id(asset_id)
        directory = self._asset_dir(asset_id) / "versions"
        if not directory.exists():
            return []
        results = []
        for path in sorted(directory.glob("version-*.json")):
            match = re.fullmatch(r"version-(\d{8})\.json", path.name)
            if not match:
                continue
            record = self._read_version(asset_id, int(match.group(1)))
            results.append({
                "version": record["version"],
                "created_at": record["created_at"],
                "digest": record["payload_digest"],
                "provenance": record["provenance"],
            })
        return results

    def create_snapshot(self, asset_id: str) -> dict[str, Any]:
        loaded = self.load_asset(asset_id)
        snapshot_id = str(uuid.uuid4())
        snapshot = {
            "schema_version": SCHEMA_VERSION,
            "snapshot_id": snapshot_id,
            "asset_id": asset_id,
            "version": loaded["version"],
            "digest": loaded["digest"],
            "created_at": _now(),
        }
        path = self.root / "snapshots" / f"{snapshot_id}.json"
        self._write_immutable(path, _canonical(snapshot))
        return snapshot

    def rollback_snapshot(
        self, snapshot_id: str, *, expected_current_version: int
    ) -> dict[str, Any]:
        """Restore snapshot content as a NEW version; version numbers never go back."""
        try:
            parsed = str(uuid.UUID(snapshot_id))
        except (ValueError, TypeError, AttributeError) as exc:
            raise EvolutionStoreError("invalid snapshot_id") from exc
        snapshot = self._read(self.root / "snapshots" / f"{parsed}.json")
        required = {"schema_version", "snapshot_id", "asset_id", "version", "digest", "created_at"}
        if (set(snapshot) != required
                or type(snapshot.get("schema_version")) is not int
                or snapshot.get("schema_version") != SCHEMA_VERSION):
            raise StoreCorruption("invalid snapshot schema")
        if snapshot.get("snapshot_id") != parsed:
            raise StoreCorruption("snapshot identity mismatch")
        asset_id = self._asset_id(snapshot.get("asset_id"))
        if type(snapshot.get("version")) is not int or snapshot["version"] < 1:
            raise StoreCorruption("invalid snapshot version")
        source = self._read_version(asset_id, snapshot["version"])
        if source["payload_digest"] != snapshot.get("digest"):
            raise StoreCorruption("snapshot digest does not match source version")
        return self.save_asset(
            asset_id,
            source["payload"],
            expected_version=expected_current_version,
            provenance={
                "operation": "rollback",
                "snapshot_id": parsed,
                "restored_from_version": source["version"],
            },
        )

    def health_check(self) -> dict[str, Any]:
        """Read-only integrity check for pointers, immutable versions, and snapshots."""
        errors: list[str] = []
        assets_dir = self.root / "assets"
        if assets_dir.exists():
            for directory in sorted(assets_dir.iterdir()):
                if not directory.is_dir():
                    continue
                asset_id = directory.name
                try:
                    self._asset_id(asset_id)
                    for item in (directory / "versions").glob("version-*.json"):
                        match = re.fullmatch(r"version-(\d{8})\.json", item.name)
                        if match:
                            self._read_version(asset_id, int(match.group(1)))
                    pointer = self._current(asset_id)
                    version_files = list((directory / "versions").glob("version-*.json"))
                    if version_files and pointer is None:
                        raise StoreCorruption("version history exists without a current pointer")
                    if pointer is not None:
                        current = self._read_version(asset_id, pointer["version"])
                        if current["payload_digest"] != pointer["digest"]:
                            raise StoreCorruption("current pointer digest mismatch")
                except (EvolutionStoreError, OSError, ValueError) as exc:
                    errors.append(f"{asset_id}: {exc}")
        snapshots_dir = self.root / "snapshots"
        if snapshots_dir.exists():
            for path in sorted(snapshots_dir.glob("*.json")):
                try:
                    snapshot = self._read(path)
                    required = {"schema_version", "snapshot_id", "asset_id", "version", "digest", "created_at"}
                    if (set(snapshot) != required
                            or type(snapshot.get("schema_version")) is not int
                            or snapshot.get("schema_version") != SCHEMA_VERSION):
                        raise StoreCorruption("invalid snapshot schema")
                    if snapshot.get("snapshot_id") != path.stem:
                        raise StoreCorruption("snapshot filename/identity mismatch")
                    asset_id = self._asset_id(snapshot.get("asset_id"))
                    if type(snapshot.get("version")) is not int or snapshot["version"] < 1:
                        raise StoreCorruption("invalid snapshot version")
                    source = self._read_version(asset_id, snapshot["version"])
                    if source["payload_digest"] != snapshot.get("digest"):
                        raise StoreCorruption("snapshot digest mismatch")
                except (EvolutionStoreError, OSError, ValueError, TypeError) as exc:
                    errors.append(f"{path.name}: {exc}")
        return {"ok": not errors, "errors": errors}
