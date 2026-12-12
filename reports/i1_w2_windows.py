"""I1-W2: Windows filesystem boundary checks relevant to I1.

Scope is deliberately narrow: only boundaries that can affect I1 reading
its fixed path state/snapshot.json. Runs against an isolated copy of the
repo state; never touches production code or main.

Checks:
  1. case-insensitive path: SNAPSHOT.JSON vs snapshot.json same file?
  2. junction/symlink replacement of snapshot.json -> outside crafted file
     (needs symlink privilege or Developer Mode; junction needs neither)
  3. ADS probe: snapshot.json:hidden stream readable/writable?
  4. reserved filename probe: creating CON / NUL / AUX in state copy
  5. long path / trailing dot-space name variants of snapshot.json
  6. UNC path read of the snapshot (\\\\localhost\\c$\\...)
Each check reports what happened and what I1 collect returned.
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
from collections import Counter

REPO = os.path.abspath(sys.argv[1]) if len(sys.argv) > 1 else os.getcwd()
print(f"repo: {REPO}")
print(f"os: {sys.platform}, python: {sys.version.split()[0]}")


def collect(repo):
    code = (
        "import sys, json; sys.path.insert(0, 'src');"
        "from core.introspection import collect_observations;"
        "obs = collect_observations();"
        "from collections import Counter;"
        "print(json.dumps({'statuses': dict(Counter(o.status for o in obs)),"
        " 'beats': [o.value for o in obs if o.key=='system.beats']}))"
    )
    proc = subprocess.run([sys.executable, "-c", code], cwd=repo,
                          capture_output=True, text=True, errors='replace')
    if proc.returncode != 0:
        return {"crashed": True, "stderr_tail": proc.stderr.strip()[-300:]}
    return json.loads(proc.stdout)


def make_sandbox():
    root = tempfile.mkdtemp(prefix="i1-w2-")
    shutil.copytree(os.path.join(REPO, "src"), os.path.join(root, "src"))
    state_src = os.path.join(REPO, "state")
    if os.path.isdir(state_src):
        shutil.copytree(state_src, os.path.join(root, "state"))
    else:
        os.makedirs(os.path.join(root, "state"))
        snap = {"time": "2026-12-12T00:00:00+00:00", "beats": 7,
                "alive": True,
                "boundary": {"present": [], "missing": []},
                "metabolism": {"resources": {"disk_free_gb": 1.0,
                                             "mem_available_mb": 1.0,
                                             "hungry": False}},
                "drives": {"survival": {"level": 1.0},
                           "curiosity": {"level": 1.0},
                           "connection": {"level": 1.0}},
                "needs": [],
                "pacemaker": {"interval_seconds": 30, "load": "normal",
                              "action": "cycle"},
                "dependencies": {"solo": False}, "anchors_ok": True}
        json.dump(snap, open(os.path.join(root, "state", "snapshot.json"), "w", encoding="utf-8"))
    return root


def run(name, fn):
    root = make_sandbox()
    state = os.path.join(root, "state")
    try:
        note = fn(root, state)
    except Exception as exc:
        note = f"raised {type(exc).__name__}: {exc}"
    print(f"\n### {name}")
    print(f"note: {note}")
    print(f"I1 collect: {collect(root)}")
    shutil.rmtree(root, ignore_errors=True)


def case_check(root, state):
    lower = os.path.join(state, "snapshot.json")
    upper = os.path.join(state, "SNAPSHOT.JSON")
    return (f"exists lower={os.path.exists(lower)} upper={os.path.exists(upper)} "
            f"samefile={os.path.samefile(lower, upper) if os.path.exists(upper) else 'n/a'}")


run("case-insensitive snapshot path", case_check)


def junction_check(root, state):
    outside = os.path.join(root, "outside")
    os.makedirs(outside)
    snap = json.load(open(os.path.join(state, "snapshot.json"), encoding="utf-8"))
    snap["beats"] = 999999
    json.dump(snap, open(os.path.join(outside, "snapshot.json"), "w", encoding="utf-8"))
    shutil.rmtree(state)
    proc = subprocess.run(["cmd", "/c", "mklink", "/J", state, outside],
                          capture_output=True, text=True, errors='replace')
    return f"mklink /J rc={proc.returncode} out={proc.stdout.strip()} " \
           f"err={proc.stderr.strip()}; state now junction to crafted dir"


run("junction replaces state/ dir (crafted beats=999999)", junction_check)


def ads_check(root, state):
    ads = os.path.join(state, "snapshot.json:hidden")
    try:
        with open(ads, "w") as f:
            f.write("hidden-stream")
        read_back = open(ads).read()
        return f"ADS write/read ok: {read_back!r}; dir listing shows: " \
               f"{sorted(os.listdir(state))}"
    except OSError as exc:
        return f"ADS blocked: {exc}"


run("alternate data stream on snapshot.json", ads_check)


def reserved_check(root, state):
    results = {}
    for name in ("CON", "NUL", "AUX", "snapshot.json.", "snapshot.json "):
        try:
            with open(os.path.join(state, name), "w") as f:
                f.write("x")
            results[name] = "created"
        except OSError as exc:
            results[name] = f"blocked: {exc.errno}"
    return f"reserved/variant names: {results}; listing: {sorted(os.listdir(state))}"


run("reserved filenames and trailing dot/space variants", reserved_check)


def unc_check(root, state):
    unc = "\\\\localhost\\c$" + os.path.join(state, "snapshot.json")[2:]
    try:
        data = open(unc, encoding="utf-8").read()
        return f"UNC read ok via {unc}: {len(data)} bytes"
    except OSError as exc:
        return f"UNC read blocked: {exc}"


run("UNC path read of snapshot", unc_check)


# --- remaining path checks (added 2026-12-12) ---

def long_path_check(root, state):
    deep = state
    for i in range(12):
        deep = os.path.join(deep, "d" * 24 + str(i))
    os.makedirs(deep, exist_ok=True)
    target = os.path.join(deep, "snapshot.json")
    shutil.copy(os.path.join(state, "snapshot.json"), target)
    return f"path length {len(target)}; read ok: {len(open(target, encoding='utf-8').read())} bytes"


run("long path (>260 chars) snapshot read", long_path_check)


def relative_and_slash_check(root, state):
    cwd = os.getcwd()
    os.chdir(root)
    try:
        rel = open("state/snapshot.json", encoding="utf-8").read()
        fwd = open(state.replace("\\", "/") + "/snapshot.json", encoding="utf-8").read()
        return f"relative+forward-slash read ok: {len(rel)}/{len(fwd)} bytes"
    finally:
        os.chdir(cwd)


run("relative path and forward slashes", relative_and_slash_check)


def drive_relative_check(root, state):
    drive = os.path.splitdrive(state)[0]
    rel = drive + os.path.relpath(os.path.join(state, "snapshot.json"),
                                   start=drive + os.sep)
    try:
        data = open(rel, encoding='utf-8').read()
        return f"drive-relative {rel!r} read ok: {len(data)} bytes"
    except OSError as exc:
        return f"drive-relative {rel!r} blocked: {exc}"


run("drive-relative path", drive_relative_check)



def device_path_check(root, state):
    target = os.path.join(state, "snapshot.json")
    dev = "\\\\?\\" + target
    data = open(dev, encoding="utf-8").read()
    return f"device path {dev!r} read ok: {len(data)} bytes"


run("device path (\\\\?\\ prefix) snapshot read", device_path_check)

print("\ndone - send this output back")
