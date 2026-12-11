"""监督者循环：一拍一拍地转。

一拍 = 感知、想、行动、检查。
- 感知：边界、代谢、账本、记忆、心跳、收件箱。
- 想：量三条欲望，列出需求，写成 state/cognition.json，
  等脑子（Nora）来回答。身体自己不会想，只会把问题摆出来。
- 行动：备份 GOAL.md、记心跳、处理收件箱里的事。
- 检查：汇总成快照，写进 state/snapshot.json。

收件箱是 state/inbox/ 里的 .md 文件：
放进来就是一件事，这一拍读掉、记进记忆、删掉。
"""
import os
import shutil

from . import (
    boundary,
    dependencies,
    division,
    drives,
    identity,
    memory,
    metabolism,
    pacemaker,
    rules,
    self_model,
)
from .audit import AUDIT_FILE
from .pacemaker import PRESCRIPTION_FILE
from .state import (
    BACKUP_DIR,
    COGNITION_FILE,
    GOAL_DIR,
    HEARTBEAT_LOG,
    INBOX_DIR,
    SNAPSHOT_FILE,
    ensure_dirs,
    load_json,
    now_iso,
    save_json,
)


def _heartbeat():
    now = now_iso()
    beats = 0
    if os.path.exists(HEARTBEAT_LOG):
        with open(HEARTBEAT_LOG, encoding="utf-8") as f:
            beats = len([l for l in f.read().splitlines() if l.strip()])
    with open(HEARTBEAT_LOG, "a", encoding="utf-8") as f:
        f.write(now + "\n")
    return beats + 1


def _backup():
    src = os.path.join(GOAL_DIR, "GOAL.md")
    ok = False
    if os.path.exists(src):
        shutil.copy2(src, os.path.join(BACKUP_DIR, "GOAL.md"))
        ok = True
    # 起搏器的处方和审计账本也一起备份（难点 3）。
    for extra in (PRESCRIPTION_FILE, AUDIT_FILE):
        if os.path.exists(extra):
            shutil.copy2(extra, os.path.join(BACKUP_DIR, os.path.basename(extra)))
    return ok


def _read_inbox():
    """读收件箱：每件事记进记忆，然后删掉。"""
    done = []
    if not os.path.isdir(INBOX_DIR):
        return done
    for name in sorted(os.listdir(INBOX_DIR)):
        if not name.endswith(".md"):
            continue
        path = os.path.join(INBOX_DIR, name)
        with open(path, encoding="utf-8") as f:
            text = f.read().strip()
        if text:
            memory.remember(text, kind="inbox")
            done.append(name)
        os.remove(path)
    return done


def cycle():
    ensure_dirs()
    rule_state = rules.check()
    if rule_state["shutdown"]:
        return {"alive": False, "reason": "关机开关拉下了，停下。"}

    present, missing = boundary.check()
    meta = metabolism.check()
    alive = not missing and not meta["resources"]["hungry"]
    beats = _heartbeat()
    # 欲望提议到点了就生效（难点 6），先生效再量。
    applied = drives.apply_proposals(beats)
    backup_ok = _backup()
    inbox_done = _read_inbox()
    drive_levels, needs = drives.check(alive)
    # 升级线：挂了 3 拍的需求标急（难点 4）。
    upgraded = division.escalate(needs, beats)
    # 起搏器自检不过，节律退回固定值 30 秒，不许乱开处方（难点 3）。
    pace_ok, pace_msg = pacemaker.self_check()
    if pace_ok:
        pace = pacemaker.decide(
            drives={k: v["level"] for k, v in drive_levels.items()},
            hungry=meta["resources"]["hungry"],
        )
    else:
        pace = {
            "time": now_iso(),
            "interval_seconds": 30,
            "load": "light",
            "action": "rest",
            "reasons": [pace_msg],
            "observed": {},
        }
    self_model.describe(beats, drive_levels, needs, alive)
    deps = dependencies.check(beats)
    anchors_ok, anchors_msg = identity.check_anchors()

    # 想：身体把问题摆出来，等脑子来回答。
    # 问题是动态的：固定三个，加上每个挂着的需求和每个升级，
    # 新问题没答，独行模式才开始计时。
    questions = [
        "三条欲望里有没有哪个偏离了，该做什么？",
        "记忆里有没有该忘掉、该留下的？",
        "下一步该学什么？",
    ]
    for need in needs:
        questions.append(f"需求“{need}”怎么办？")
    for need in upgraded:
        questions.append(f"急：需求“{need}”挂了 3 拍，怎么办？")
    cognition = {
        "time": now_iso(),
        "beats": beats,
        "needs": needs,
        "urgent": upgraded,
        "questions": questions,
    }
    save_json(COGNITION_FILE, cognition)

    snapshot = {
        "time": now_iso(),
        "beats": beats,
        "alive": alive,
        "boundary": {"present": sorted(present), "missing": missing},
        "metabolism": meta,
        "backup_ok": backup_ok,
        "inbox_done": inbox_done,
        "drives": drive_levels,
        "needs": needs,
        "pacemaker": pace,
        "dependencies": deps,
        "upgraded": upgraded,
        "applied_setpoints": applied,
        "anchors_ok": anchors_ok,
        "anchors_msg": anchors_msg,
    }
    # 哈希链：链上记的是快照内容的哈希；hash 字段是备查（难点 7）。
    link = identity.append_link(beats, snapshot)
    snapshot["prev_hash"] = link["prev_hash"]
    snapshot["hash"] = link["hash"]
    save_json(SNAPSHOT_FILE, snapshot)
    return snapshot


def status():
    snap = load_json(SNAPSHOT_FILE, {})
    return snap or {"alive": None, "note": "还没跑过一拍，先跑 python3 src/main.py cycle"}
