"""I1 runtime acceptance audit (Nora, Linux sandbox copy).

Phases:
  1. manifest(state/) before
  2. full unittest run (subprocess), full log + exit code
  3. manifest after tests
  4. real read path in-process with an audit hook logging every open()
     under the repo: collect_observations() + observations_as_dicts()
  5. manifest after read path
  6. diffs: added / removed / hash-changed / mtime-only-changed
"""
import hashlib
import json
import os
import platform
import subprocess
import sys
from datetime import datetime, timezone

REPO = os.path.dirname(os.path.abspath(__file__)) + "/repo"
STATE = os.path.join(REPO, "state")
OUT = os.path.dirname(os.path.abspath(__file__))


def manifest(root):
    result = {}
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames.sort()
        for name in sorted(filenames):
            path = os.path.join(dirpath, name)
            rel = os.path.relpath(path, root)
            st = os.stat(path)
            h = hashlib.sha256()
            with open(path, "rb") as fh:
                for chunk in iter(lambda: fh.read(65536), b""):
                    h.update(chunk)
            result[rel] = {
                "size": st.st_size,
                "sha256": h.hexdigest(),
                "mtime_ns": st.st_mtime_ns,
                "mtime_utc": datetime.fromtimestamp(
                    st.st_mtime, timezone.utc).isoformat(),
            }
    return result


def diff(before, after):
    added = sorted(set(after) - set(before))
    removed = sorted(set(before) - set(after))
    hash_changed, mtime_only = [], []
    for rel in sorted(set(before) & set(after)):
        if before[rel]["sha256"] != after[rel]["sha256"]:
            hash_changed.append(rel)
        elif before[rel]["mtime_ns"] != after[rel]["mtime_ns"]:
            mtime_only.append(rel)
    return {"added": added, "removed": removed,
            "hash_changed": hash_changed, "mtime_only_changed": mtime_only}


evidence = {
    "audit_started_utc": datetime.now(timezone.utc).isoformat(),
    "environment": {
        "os": platform.platform(),
        "python": sys.version,
        "note": "Linux sandbox; NOT the Windows target environment",
    },
}

before = manifest(STATE)
evidence["state_files_before"] = len(before)
json.dump(before, open(f"{OUT}/state-manifest-before.json", "w"),
          ensure_ascii=False, indent=1)

# Phase 2: full test suite
proc = subprocess.run(
    [sys.executable, "-m", "unittest", "discover", "-s", "tests", "-v"],
    cwd=REPO, capture_output=True, text=True)
log = proc.stdout + proc.stderr
open(f"{OUT}/test-log.txt", "w").write(log)
evidence["tests"] = {
    "command": "python -m unittest discover -s tests -v",
    "exit_code": proc.returncode,
    "ran_line": [ln for ln in log.splitlines() if ln.startswith("Ran ")],
    "result_line": [ln for ln in log.splitlines()
                    if ln.startswith(("OK", "FAILED"))],
    "pass": log.count(" ... ok"),
    "fail": log.count(" ... FAIL"),
    "error": log.count(" ... ERROR"),
    "skip": log.count(" ... skipped"),
}

mid = manifest(STATE)
json.dump(mid, open(f"{OUT}/state-manifest-after-tests.json", "w"),
          ensure_ascii=False, indent=1)
evidence["diff_tests_phase"] = diff(before, mid)

# Phase 4: real read path with open() audit hook
opens = []


def hook(event, args):
    if event == "open":
        path, mode, flags = args
        if isinstance(path, (str, bytes, os.PathLike)):
            p = os.fsdecode(path)
            if os.path.abspath(p).startswith(REPO):
                opens.append({"path": os.path.relpath(os.path.abspath(p), REPO),
                              "mode": mode, "flags": flags})


sys.addaudithook(hook)
sys.path.insert(0, os.path.join(REPO, "src"))
from core.introspection import collect_observations, observations_as_dicts

obs = collect_observations()
dicts = observations_as_dicts()
opens_snapshot = list(opens)  # freeze before manifest hashing adds its own reads
from collections import Counter
evidence["real_read_path"] = {
    "collect_statuses": dict(Counter(o.status for o in obs)),
    "collect_count": len(obs),
    "dicts_count": len(dicts),
    "opens_under_repo": opens_snapshot,
    "state_opens": [o for o in opens_snapshot if o["path"].startswith("state/")],
    "write_mode_opens": [o for o in opens_snapshot
                         if o["mode"] and any(c in str(o["mode"]) for c in "wax+")],
}

after = manifest(STATE)
json.dump(after, open(f"{OUT}/state-manifest-after-readpath.json", "w"),
          ensure_ascii=False, indent=1)
evidence["diff_readpath_phase"] = diff(mid, after)
evidence["diff_total"] = diff(before, after)
evidence["audit_finished_utc"] = datetime.now(timezone.utc).isoformat()

json.dump(evidence, open(f"{OUT}/evidence.json", "w"),
          ensure_ascii=False, indent=1)
print(json.dumps(evidence, ensure_ascii=False, indent=1))
