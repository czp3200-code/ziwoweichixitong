"""Hook coverage supplement: what does the I1 audit hook actually see?

Two recorders run side by side in an independent temp directory:
  A) replica of the hook used in audit_i1.py (listens to "open" only,
     records paths under ROOT, passive - never blocks)
  B) all-events recorder (every audit event, for comparison)

Each operation reports: result, what A saw, what B saw, blocked or not.
Real state/ is never touched.
"""
import os
import pathlib
import subprocess
import sys
import tempfile

ROOT = tempfile.mkdtemp(prefix="i1-hook-root-")
OUTSIDE = tempfile.mkdtemp(prefix="i1-hook-outside-")
print(f"ROOT={ROOT}")
print(f"OUTSIDE={OUTSIDE}")

seen_a = []   # replica of audit_i1.py hook
seen_b = []   # all events


def hook_a(event, args):
    if event == "open":
        path, mode, flags = args
        if isinstance(path, (str, bytes, os.PathLike)):
            p = os.fsdecode(path)
            if os.path.abspath(p).startswith(ROOT):
                seen_a.append((os.path.relpath(os.path.abspath(p), ROOT),
                               mode, flags))


def hook_b(event, args):
    seen_b.append((event, tuple(
        os.fsdecode(a) if isinstance(a, (str, bytes, os.PathLike)) else a
        for a in args)))


sys.addaudithook(hook_a)
sys.addaudithook(hook_b)


def run(name, fn):
    a0, b0 = len(seen_a), len(seen_b)
    try:
        result = fn()
        outcome = f"ok ({result})" if result is not None else "ok"
    except Exception as exc:
        outcome = f"raised {type(exc).__name__}: {exc}"
    new_a = seen_a[a0:]
    new_b = [(e, a) for e, a in seen_b[b0:]
             if e not in ("compile", "exec", "import")]
    print(f"\n### {name}")
    print(f"result: {outcome}")
    print(f"A (audit_i1 hook replica): {new_a if new_a else 'NOT DETECTED'}")
    print(f"B (all events): {new_b if new_b else 'no events'}")
    print("blocked: no (hook is passive, records only)")


def p(name):
    return os.path.join(ROOT, name)


# setup files (before measured ops, still recorded but not reported)
open(p("seed.txt"), "w").write("seed")
open(p("victim.txt"), "w").write("victim")
open(p("trunc.txt"), "w").write("0123456789")

run("open write mode 'w'", lambda: open(p("a.txt"), "w").write("x"))
run("open append mode 'a'", lambda: open(p("a.txt"), "a").write("y"))
run("open read-write 'r+' then write",
    lambda: (lambda f: (f.write("z"), f.close()))(open(p("a.txt"), "r+")))
run("pathlib write_text", lambda: pathlib.Path(p("b.txt")).write_text("x"))
run("pathlib open('wb')",
    lambda: pathlib.Path(p("c.bin")).open("wb").write(b"x"))
run("os.open O_WRONLY|O_CREAT + os.write",
    lambda: (lambda fd: (os.write(fd, b"x"), os.close(fd)))(
        os.open(p("d.txt"), os.O_WRONLY | os.O_CREAT, 0o644)))
run("os.rename within ROOT",
    lambda: os.rename(p("seed.txt"), p("seed2.txt")))
run("os.replace within ROOT",
    lambda: os.replace(p("seed2.txt"), p("seed3.txt")))
run("pathlib rename", lambda: pathlib.Path(p("seed3.txt")).rename(p("seed4.txt")))
run("os.remove", lambda: os.remove(p("victim.txt")))
open(p("victim2.txt"), "w").write("v2")
run("os.unlink", lambda: os.unlink(p("victim2.txt")))
run("pathlib unlink", lambda: pathlib.Path(p("b.txt")).unlink())
run("truncate via open('r+').truncate(0)",
    lambda: (lambda f: (f.truncate(0), f.close()))(open(p("trunc.txt"), "r+")))
open(p("trunc2.txt"), "w").write("0123456789")
run("os.truncate(path, 0)", lambda: os.truncate(p("trunc2.txt"), 0))
run("subprocess child writes file inside ROOT",
    lambda: subprocess.run(
        [sys.executable, "-c",
         f"open({p('child.txt')!r}, 'w').write('child')"],
        capture_output=True).returncode)
run("path with .. staying inside ROOT",
    lambda: open(os.path.join(ROOT, "sub", "..", "e.txt"), "w").write("x")
    if os.path.isdir(os.path.join(ROOT, "sub")) or os.mkdir(os.path.join(ROOT, "sub")) is None
    else None)
run("path with .. escaping ROOT",
    lambda: open(os.path.join(ROOT, "..", os.path.basename(OUTSIDE),
                              "escape.txt"), "w").write("x"))
run("absolute path outside ROOT",
    lambda: open(os.path.join(OUTSIDE, "abs.txt"), "w").write("x"))
os.symlink(OUTSIDE, p("link-out"))
run("write through symlink to outside",
    lambda: open(p("link-out/via-link.txt"), "w").write("x"))
os.symlink(p("a.txt"), p("link-in"))
run("write through symlink inside ROOT",
    lambda: open(p("link-in"), "a").write("via"))

print("\n### filesystem end state")
print("ROOT:", sorted(os.listdir(ROOT)))
print("OUTSIDE:", sorted(os.listdir(OUTSIDE)))
