"""Run an I2 read-only audit against this checkout's real state/ directory.

Run from any working directory:
    python reports/audit_i2_runtime.py

The script refuses a missing, empty, symlinked, or junction-backed state root.
It writes evidence under reports/i2-runtime-audit-<UTC timestamp>/, never state/.
"""
from __future__ import annotations

import hashlib
import json
import os
import platform
import stat
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
STATE = ROOT / "state"
REPORTS = ROOT / "reports"
_MUTATION_EVENTS = {
    "os.remove", "os.rename", "os.replace", "os.mkdir", "os.rmdir",
    "os.chmod", "os.chown", "os.utime", "os.truncate", "os.link",
    "os.symlink",
}


def _is_junction(path: Path) -> bool:
    checker = getattr(path, "is_junction", None)
    try:
        if checker is not None and checker():
            return True
        info = path.lstat()
    except OSError as exc:
        raise RuntimeError(
            f"Cannot determine whether path is a junction: {path}"
        ) from exc
    # Python versions before 3.12 lack Path.is_junction(). On Windows,
    # conservatively reject reparse points that are not ordinary symlinks.
    reparse_flag = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)
    attributes = getattr(info, "st_file_attributes", 0)
    return bool(attributes & reparse_flag) and not path.is_symlink()


def _inside(path: str | os.PathLike[str], root: Path) -> bool:
    try:
        candidate = os.path.normcase(os.path.abspath(os.fsdecode(path)))
        parent = os.path.normcase(os.path.abspath(os.fspath(root)))
        return os.path.commonpath((candidate, parent)) == parent
    except (OSError, TypeError, ValueError):
        return False


def _entry(path: Path) -> dict[str, Any]:
    info = path.lstat()
    mode = stat.S_IMODE(info.st_mode)
    if stat.S_ISLNK(info.st_mode):
        target = os.readlink(path)
        payload = os.fsencode(target)
        kind = "symlink"
        size = len(payload)
    elif stat.S_ISREG(info.st_mode):
        # Open the already-inspected file without following a last-moment
        # symlink replacement where the platform supports O_NOFOLLOW. Then
        # compare the opened descriptor with lstat() before hashing so a path
        # swap cannot silently redirect the manifest outside the tree.
        flags = os.O_RDONLY | getattr(os, "O_BINARY", 0)
        flags |= getattr(os, "O_NOFOLLOW", 0)
        descriptor = os.open(path, flags)
        try:
            opened = os.fstat(descriptor)
            identity_before = (info.st_dev, info.st_ino, stat.S_IFMT(info.st_mode))
            identity_opened = (
                opened.st_dev, opened.st_ino, stat.S_IFMT(opened.st_mode)
            )
            if identity_opened != identity_before or not stat.S_ISREG(opened.st_mode):
                raise RuntimeError(f"File identity changed during inventory: {path}")
            digest = hashlib.sha256()
            with os.fdopen(descriptor, "rb") as stream:
                descriptor = -1
                for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                    digest.update(chunk)
                finished = os.fstat(stream.fileno())
            stable_fields = ("st_size", "st_mtime_ns", "st_ctime_ns")
            if any(getattr(opened, field) != getattr(finished, field)
                   for field in stable_fields):
                raise RuntimeError(f"File changed while being inventoried: {path}")
        finally:
            if descriptor >= 0:
                os.close(descriptor)
        return {
            "kind": "file", "size": opened.st_size, "sha256": digest.hexdigest(),
            "mtime_ns": opened.st_mtime_ns, "mode": stat.S_IMODE(opened.st_mode),
        }
    else:
        kind = "other"
        payload = f"{info.st_mode}:{info.st_rdev}".encode("ascii")
        size = info.st_size
    return {
        "kind": kind, "size": size,
        "sha256": hashlib.sha256(payload).hexdigest(),
        "mtime_ns": info.st_mtime_ns, "mode": mode,
    }


def manifest(root: Path) -> dict[str, dict[str, Any]]:
    """Hash regular files without following symlinks or directory junctions."""
    try:
        root_before = root.lstat()
    except OSError as exc:
        raise RuntimeError(f"Cannot inspect state inventory root: {root}") from exc
    if not stat.S_ISDIR(root_before.st_mode) or stat.S_ISLNK(root_before.st_mode):
        raise RuntimeError(f"Inventory root must be a real directory: {root}")
    if _is_junction(root):
        raise RuntimeError(f"Inventory root must not be a junction: {root}")

    result: dict[str, dict[str, Any]] = {}
    def raise_walk_error(error: OSError) -> None:
        raise RuntimeError(
            f"Cannot completely inventory state directory: {error}"
        ) from error

    for current, directories, filenames in os.walk(
        root, topdown=True, followlinks=False, onerror=raise_walk_error
    ):
        current_path = Path(current)
        kept_directories = []
        for name in sorted(directories):
            child = current_path / name
            if child.is_symlink() or _is_junction(child):
                result[child.relative_to(root).as_posix()] = _entry(child)
            else:
                kept_directories.append(name)
        directories[:] = kept_directories
        for name in sorted(filenames):
            child = current_path / name
            result[child.relative_to(root).as_posix()] = _entry(child)

    try:
        root_after = root.lstat()
    except OSError as exc:
        raise RuntimeError(f"Inventory root changed or became inaccessible: {root}") from exc
    identity_before = (
        root_before.st_dev, root_before.st_ino, stat.S_IFMT(root_before.st_mode)
    )
    identity_after = (
        root_after.st_dev, root_after.st_ino, stat.S_IFMT(root_after.st_mode)
    )
    if identity_after != identity_before or _is_junction(root):
        raise RuntimeError(f"Inventory root identity changed during traversal: {root}")
    return dict(sorted(result.items()))


def diff_manifests(before: dict[str, dict[str, Any]],
                   after: dict[str, dict[str, Any]]) -> dict[str, list[str]]:
    added = sorted(set(after) - set(before))
    removed = sorted(set(before) - set(after))
    hash_changed, mtime_changed, mode_changed, kind_changed = [], [], [], []
    for name in sorted(set(before) & set(after)):
        old, new = before[name], after[name]
        if old["kind"] != new["kind"]:
            kind_changed.append(name)
        if old["sha256"] != new["sha256"] or old["size"] != new["size"]:
            hash_changed.append(name)
        elif old["mtime_ns"] != new["mtime_ns"]:
            mtime_changed.append(name)
        if old["mode"] != new["mode"]:
            mode_changed.append(name)
    return {
        "added": added, "removed": removed, "hash_changed": hash_changed,
        "mtime_only_changed": mtime_changed, "mode_changed": mode_changed,
        "kind_changed": kind_changed,
    }


def _git_value(*args: str) -> str | None:
    try:
        result = subprocess.run(
            ["git", *args], cwd=ROOT, check=True, capture_output=True,
            text=True, timeout=15,
        )
        return result.stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return None


def _snapshot_observations(observations, thaw):
    from dataclasses import fields

    snapshot = []
    for item in observations:
        row = {}
        for field in fields(item):
            value = getattr(item, field.name)
            row[field.name] = thaw(value) if field.name == "value" else value
        snapshot.append(row)
    return snapshot


def _decode_output(value: str | bytes | None) -> str:
    if isinstance(value, bytes):
        return value.decode("utf-8", errors="replace")
    return value or ""


def _write_json(path: Path, value: Any) -> None:
    path.write_text(
        json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )


def run() -> int:
    if not STATE.is_dir() or STATE.is_symlink() or _is_junction(STATE):
        print("BLOCKED: state/ must exist as a real directory, not a symlink/junction.")
        return 2
    snapshot_path = STATE / "snapshot.json"
    if (
        not snapshot_path.is_file()
        or snapshot_path.is_symlink()
        or _is_junction(snapshot_path)
    ):
        print("BLOCKED: state/snapshot.json must be a regular, non-linked file.")
        return 2

    before = manifest(STATE)
    if not before:
        print("BLOCKED: state/ inventory is empty.")
        return 2

    started = datetime.now(timezone.utc)
    evidence: dict[str, Any] = {
        "audit_started_utc": started.isoformat(),
        "environment": {
            "os": platform.platform(),
            "python": sys.version,
            "executable": sys.executable,
            "repo_root": str(ROOT),
            "state_root": str(STATE),
            "state_root_is_symlink": STATE.is_symlink(),
            "state_root_is_junction": _is_junction(STATE),
            "git_head": _git_value("rev-parse", "HEAD"),
            "git_branch": _git_value("branch", "--show-current"),
            "git_worktree_status": _git_value("status", "--short"),
        },
        "state_file_count_before": len(before),
    }

    env = os.environ.copy()
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    try:
        tests = subprocess.run(
            [sys.executable, "-m", "unittest", "discover", "-s", "tests", "-v"],
            cwd=ROOT, env=env, capture_output=True, text=True, timeout=900,
        )
        test_log = tests.stdout + tests.stderr
        evidence["tests"] = {
            "command": "python -m unittest discover -s tests -v",
            "exit_code": tests.returncode,
            "ran_lines": [line for line in test_log.splitlines()
                          if line.startswith("Ran ")],
            "result_lines": [line for line in test_log.splitlines()
                             if line.startswith(("OK", "FAILED"))],
        }
    except subprocess.TimeoutExpired as exc:
        test_log = _decode_output(exc.stdout) + _decode_output(exc.stderr)
        evidence["tests"] = {
            "command": "python -m unittest discover -s tests -v",
            "timeout_seconds": 900, "timed_out": True,
        }
    except OSError as exc:
        test_log = f"{type(exc).__name__}: {exc}\n"
        evidence["tests"] = {"error": test_log.strip()}

    after_tests = manifest(STATE)
    evidence["diff_after_tests"] = diff_manifests(before, after_tests)

    sys.path.insert(0, str(ROOT / "src"))
    from core.introspection import collect_observations, _thaw
    from core.introspection_report import build_report
    from core.introspection_consistency import check_report

    state_events: list[dict[str, Any]] = []
    repo_open_events: list[dict[str, Any]] = []

    def audit_hook(event: str, args: tuple[Any, ...]) -> None:
        if event == "open" and args:
            raw_path = args[0]
            if isinstance(raw_path, (str, bytes, os.PathLike)):
                path_text = os.fsdecode(raw_path)
                if _inside(path_text, ROOT):
                    mode = args[1] if len(args) > 1 else None
                    flags = args[2] if len(args) > 2 else None
                    record = {"event": event, "path": os.path.abspath(path_text),
                              "mode": mode, "flags": flags}
                    repo_open_events.append(record)
                    write_mode = (
                        isinstance(mode, str) and any(char in mode for char in "wax+")
                    )
                    if isinstance(flags, int):
                        write_flags = os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC | os.O_APPEND
                        write_mode = write_mode or bool(flags & write_flags)
                    if _inside(path_text, STATE) and write_mode:
                        state_events.append(record)
        elif event in _MUTATION_EVENTS:
            for raw_path in args:
                if isinstance(raw_path, (str, bytes, os.PathLike)):
                    path_text = os.fsdecode(raw_path)
                    if _inside(path_text, STATE):
                        state_events.append({
                            "event": event, "path": os.path.abspath(path_text),
                        })

    read_path_error = None
    report = None
    result = None
    observations = ()
    input_unchanged = False
    try:
        sys.addaudithook(audit_hook)
        observations = collect_observations()
        before_observations = _snapshot_observations(observations, _thaw)
        report = build_report(observations)
        result = check_report(observations, report)
        after_observations = _snapshot_observations(observations, _thaw)
        input_unchanged = before_observations == after_observations
    except Exception as exc:
        read_path_error = f"{type(exc).__name__}: {exc}"

    # Freeze runtime opens before manifest() reads state files for hashing.
    readpath_open_events = list(repo_open_events)
    after_readpath = manifest(STATE)
    evidence["diff_after_readpath"] = diff_manifests(after_tests, after_readpath)
    evidence["diff_total"] = diff_manifests(before, after_readpath)
    snapshot_read_events = [
        event for event in readpath_open_events
        if os.path.normcase(event["path"]) == os.path.normcase(os.path.abspath(snapshot_path))
        and not (
            isinstance(event.get("mode"), str)
            and any(char in event["mode"] for char in "wax+")
        )
    ]
    evidence["i2_read_path"] = {
        "error": read_path_error,
        "observation_count": len(observations),
        "snapshot_read_event_count": len(snapshot_read_events),
        "observation_statuses": {},
        "report_batch_status": getattr(report, "batch_status", None),
        "report_fact_count": len(report.facts) if report is not None else None,
        "report_unknown_count": len(report.unknowns) if report is not None else None,
        "checker_match_count": len(result.matches) if result is not None else None,
        "checker_mismatch_count": len(result.mismatches) if result is not None else None,
        "checker_unknown_count": len(result.unknowns) if result is not None else None,
        "checker_unsupported_claim_count": (
            len(result.unsupported_claims) if result is not None else None
        ),
        "input_observations_unchanged": input_unchanged,
        "state_write_or_mutation_events": state_events,
        "repo_open_events": readpath_open_events,
    }
    for item in observations:
        status = item.status
        evidence["i2_read_path"]["observation_statuses"][status] = (
            evidence["i2_read_path"]["observation_statuses"].get(status, 0) + 1
        )

    finished = datetime.now(timezone.utc)
    evidence["audit_finished_utc"] = finished.isoformat()
    output = REPORTS / f"i2-runtime-audit-{started.strftime('%Y%m%dT%H%M%SZ')}-{os.getpid()}"
    output.mkdir(parents=True, exist_ok=False)
    _write_json(output / "state-before.json", before)
    _write_json(output / "state-after-tests.json", after_tests)
    _write_json(output / "state-after-readpath.json", after_readpath)
    (output / "test-log.txt").write_text(test_log, encoding="utf-8")
    _write_json(output / "evidence.json", evidence)

    print(json.dumps({
        "evidence_dir": str(output),
        "test_exit_code": evidence["tests"].get("exit_code"),
        "state_files": len(before),
        "state_diff_total": evidence["diff_total"],
        "read_path": evidence["i2_read_path"],
    }, ensure_ascii=False, indent=2))

    passed = (
        evidence["tests"].get("exit_code") == 0
        and not evidence["diff_total"]["added"]
        and not evidence["diff_total"]["removed"]
        and not evidence["diff_total"]["hash_changed"]
        and not evidence["diff_total"]["mtime_only_changed"]
        and not evidence["diff_total"]["mode_changed"]
        and not evidence["diff_total"]["kind_changed"]
        and not state_events
        and read_path_error is None
        and input_unchanged
        and len(observations) == 16
        and len(snapshot_read_events) >= 1
        and result is not None
        and not result.mismatches
        and not result.unsupported_claims
    )
    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(run())
