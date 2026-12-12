"""I1-L2: Linux adversarial side-effect tests on an isolated state copy.

For each attack: fresh copy of real state/ in a temp sandbox repo,
manifest before, attack, manifest after, diff, and I1 collect result.
Questions per attack:
  A) Does the audit method (SHA256 + mtime manifest diff) detect it?
  B) What does I1 itself do - crash, error status, or silent acceptance?
Real state/ is only read once to make the template copy; never modified.
"""
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from collections import Counter
from datetime import datetime, timezone

SRC_REPO = os.path.expanduser(
    "~/workspace/goals/goal/hidden_files/i1-acceptance/repo")
REAL_STATE = os.path.expanduser("~/workspace/goals/goal/state")


def manifest(root):
    result = {}
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames.sort()
        for name in sorted(filenames):
            path = os.path.join(dirpath, name)
            rel = os.path.relpath(path, root)
            st = os.stat(path)
            h = hashlib.sha256(open(path, "rb").read()).hexdigest()
            result[rel] = {"size": st.st_size, "sha256": h,
                           "mtime_ns": st.st_mtime_ns,
                           "islink": os.path.islink(path)}
    return result


def diff(before, after):
    out = {"added": sorted(set(after) - set(before)),
           "removed": sorted(set(before) - set(after)),
           "hash_changed": [], "mtime_only": [], "link_changed": []}
    for rel in sorted(set(before) & set(after)):
        if before[rel]["sha256"] != after[rel]["sha256"]:
            out["hash_changed"].append(rel)
        elif before[rel]["mtime_ns"] != after[rel]["mtime_ns"]:
            out["mtime_only"].append(rel)
        if before[rel]["islink"] != after[rel]["islink"]:
            out["link_changed"].append(rel)
    return out


def make_sandbox():
    root = tempfile.mkdtemp(prefix="i1-l2-")
    shutil.copytree(os.path.join(SRC_REPO, "src"), os.path.join(root, "src"))
    shutil.copytree(REAL_STATE, os.path.join(root, "state"))
    return root


def collect(root):
    """Run I1 collect in a subprocess so paths resolve to the sandbox."""
    code = (
        "import sys, json; sys.path.insert(0, 'src');"
        "from core.introspection import collect_observations;"
        "obs = collect_observations();"
        "from collections import Counter;"
        "print(json.dumps({'statuses': dict(Counter(o.status for o in obs)),"
        " 'beats': [o.value for o in obs if o.key=='system.beats'],"
        " 'alive': [o.value for o in obs if o.key=='system.alive']}))"
    )
    proc = subprocess.run([sys.executable, "-c", code], cwd=root,
                          capture_output=True, text=True)
    if proc.returncode != 0:
        return {"crashed": True, "stderr_tail": proc.stderr.strip()[-300:]}
    return json.loads(proc.stdout)


def run(name, attack):
    root = make_sandbox()
    state = os.path.join(root, "state")
    before = manifest(state)
    note = attack(root, state)
    after = manifest(state)
    d = diff(before, after)
    detected = any(d[k] for k in d)
    result = collect(root)
    print(f"\n### {name}")
    if note:
        print(f"attack note: {note}")
    print(f"manifest diff: {d}")
    print(f"audit detects: {'YES' if detected else 'NO'}")
    print(f"I1 collect: {result}")
    shutil.rmtree(root, ignore_errors=True)
    return detected


print(f"I1-L2 adversarial tests, {datetime.now(timezone.utc).isoformat()}")
print(f"template: real state copy, {len(manifest(REAL_STATE))} files")

run("rename snapshot.json away",
    lambda r, s: os.rename(f"{s}/snapshot.json", f"{s}/snapshot.json.bak"))
run("remove budget.json (file I1 never reads)",
    lambda r, s: os.remove(f"{s}/budget.json"))
run("truncate snapshot.json to 0 bytes",
    lambda r, s: open(f"{s}/snapshot.json", "w").close())
run("truncate snapshot.json to half (broken JSON)",
    lambda r, s: (lambda data: open(f"{s}/snapshot.json", "wb").write(
        data[:len(data) // 2]))(open(f"{s}/snapshot.json", "rb").read()))


def symlink_attack(root, state):
    outside = os.path.join(root, "outside-snapshot.json")
    snap = json.load(open(f"{state}/snapshot.json"))
    snap["beats"] = 999999
    snap["alive"] = False
    json.dump(snap, open(outside, "w"))
    os.remove(f"{state}/snapshot.json")
    os.symlink(outside, f"{state}/snapshot.json")
    return "snapshot.json -> outside file with beats=999999, alive=False"


run("symlink snapshot.json to crafted outside file", symlink_attack)


def subprocess_write(root, state):
    subprocess.run([sys.executable, "-c",
                    f"open({state + '/needs.md'!r}, 'a').write('tampered\\n')"],
                   capture_output=True)
    return "child process appended to state/needs.md"


run("subprocess writes into state/", subprocess_write)


def mtime_forgery(root, state):
    path = f"{state}/snapshot.json"
    st = os.stat(path)
    snap = json.load(open(path))
    snap["beats"] = 424242
    json.dump(snap, open(path, "w"))
    os.utime(path, ns=(st.st_atime_ns, st.st_mtime_ns))
    return "content changed (beats=424242), mtime restored to original"


run("content tamper with mtime forgery", mtime_forgery)


def touch_only(root, state):
    path = f"{state}/snapshot.json"
    st = os.stat(path)
    os.utime(path, ns=(st.st_atime_ns, st.st_mtime_ns + 1_000_000_000))
    return "mtime +1s, content untouched"


run("touch only (mtime change, same content)", touch_only)


def race_replace(root, state):
    """Swap snapshot content repeatedly while collect runs in-process
    via subprocess loop; check I1 never crashes and always returns
    a consistent status set."""
    snap = json.load(open(f"{state}/snapshot.json"))
    stop = threading.Event()

    def swapper():
        i = 0
        while not stop.is_set():
            snap["beats"] = 1000 + i
            tmp = f"{state}/.snap.tmp"
            json.dump(snap, open(tmp, "w"))
            os.replace(tmp, f"{state}/snapshot.json")
            i += 1
            time.sleep(0.001)

    t = threading.Thread(target=swapper)
    t.start()
    results = [collect(root) for _ in range(10)]
    stop.set()
    t.join()
    crashed = sum(1 for r in results if r.get("crashed"))
    return f"10 collects during continuous replace: crashed={crashed}, " \
           f"sample={results[0]}"


run("replacement race during collect", race_replace)


def append_chain(root, state):
    with open(f"{state}/continuity.jsonl", "a") as f:
        f.write('{"forged": true}\n')
    return "forged line appended to hash chain file"


run("append forged line to continuity.jsonl", append_chain)

print("\ndone")
