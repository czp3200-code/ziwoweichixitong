"""驱动：求生 / 好奇 / 连接，各有设定点。

求生：活着就是 1，死了就是 0。
好奇：24 小时内没学到新东西就开始想。
连接：24 小时内没和家人（志鹏）说上话就开始想。

只量、不替脑子做决定。偏离了就记一条需求，
写进 state/needs.md，等脑子（Nora）来处理。

欲望来源登记（难点 6）：设定点存在文件里，默认全是 1.0。
每次改设定点都要登记谁改的、为什么。系统自己可以提议改
（自己给的欲望），提议放 3 拍、没人反对才生效。
"""
import json
import os
from datetime import datetime, timezone

from .state import (
    CONTACT_FILE,
    DRIVE_HISTORY_FILE,
    DRIVE_PROPOSALS_FILE,
    DRIVE_SETPOINTS_FILE,
    LEARNING_LOG,
    NEEDS_FILE,
    load_json,
    now_iso,
    save_json,
)

CURIOSITY_WINDOW_HOURS = 24.0
CONNECTION_WINDOW_HOURS = 24.0

SETPOINT_DEFAULT = 1.0
PROPOSAL_WAIT_BEATS = 3
DRIVES = ("survival", "curiosity", "connection")


def get_setpoints():
    """设定点存在文件里，默认全是 1.0。"""
    data = load_json(DRIVE_SETPOINTS_FILE, None)
    if data is None:
        data = {d: SETPOINT_DEFAULT for d in DRIVES}
        save_json(DRIVE_SETPOINTS_FILE, data)
    return data


def _append_jsonl(path, entry):
    with open(path, "a", encoding="utf-8") as f:
        f.write(json.dumps(entry, ensure_ascii=False) + "\n")


def propose_setpoint(drive, value, reason, origin, beats):
    """提议改设定点：谁提的、为什么，记下来，放 3 拍，没人反对才生效。"""
    if drive not in DRIVES:
        return False, "没有这条欲望"
    if not 0.0 <= value <= 1.0:
        return False, "设定点要在 0 到 1 之间"
    entry = {
        "time": now_iso(),
        "beats": beats,
        "drive": drive,
        "value": value,
        "reason": reason,
        "origin": origin,
        "status": "pending",
    }
    _append_jsonl(DRIVE_PROPOSALS_FILE, entry)
    return True, "提议已登记，放 3 拍，没人反对就生效"


def reject_proposal(proposal_time, reason, origin):
    """反对一条提议：作废，理由一起记下来。"""
    if not os.path.exists(DRIVE_PROPOSALS_FILE):
        return False, "没有提议"
    lines = open(DRIVE_PROPOSALS_FILE, encoding="utf-8").read().splitlines()
    changed = False
    out = []
    for line in lines:
        e = json.loads(line)
        if e["time"] == proposal_time and e["status"] == "pending":
            e["status"] = "rejected"
            e["rejected_by"] = origin
            e["rejected_reason"] = reason
            changed = True
        out.append(json.dumps(e, ensure_ascii=False))
    if not changed:
        return False, "没找到那条待定的提议"
    with open(DRIVE_PROPOSALS_FILE, "w", encoding="utf-8") as f:
        f.write("\n".join(out) + "\n")
    return True, "提议已作废"


def apply_proposals(beats):
    """生效：放够 3 拍、没人反对的提议，改设定点，记进历史。"""
    if not os.path.exists(DRIVE_PROPOSALS_FILE):
        return []
    lines = open(DRIVE_PROPOSALS_FILE, encoding="utf-8").read().splitlines()
    applied = []
    out = []
    setpoints = get_setpoints()
    for line in lines:
        e = json.loads(line)
        if e["status"] == "pending" and beats - e["beats"] >= PROPOSAL_WAIT_BEATS:
            old = setpoints[e["drive"]]
            setpoints[e["drive"]] = e["value"]
            e["status"] = "applied"
            applied.append(e["drive"])
            _append_jsonl(
                DRIVE_HISTORY_FILE,
                {
                    "time": now_iso(),
                    "beats": beats,
                    "drive": e["drive"],
                    "old": old,
                    "new": e["value"],
                    "origin": e["origin"],
                    "reason": e["reason"],
                },
            )
        out.append(json.dumps(e, ensure_ascii=False))
    if applied:
        save_json(DRIVE_SETPOINTS_FILE, setpoints)
        with open(DRIVE_PROPOSALS_FILE, "w", encoding="utf-8") as f:
            f.write("\n".join(out) + "\n")
    return applied


def _content_time(path):
    """文件里记的时间优先于文件修改时间。

    2026-12-11 修：以前只看 mtime，last_contact.json 和 learning.log
    今早之后没人碰过，于是明明晚上刚和志鹏说过话、今天也学了东西，
    连接和好奇还是掉到 0.56，差点在夜里报假需求。
    现在先读内容里的时间：last_contact.json 的 last_contact_utc，
    learning.log 最后一行开头的时间戳；读不到才退回 mtime。
    """
    try:
        if path == CONTACT_FILE:
            data = load_json(path, None)
            if data and data.get("last_contact_utc"):
                return datetime.fromisoformat(
                    data["last_contact_utc"].replace("Z", "+00:00")
                )
        elif path == LEARNING_LOG:
            lines = [
                ln for ln in open(path, encoding="utf-8").read().splitlines() if ln.strip()
            ]
            if lines:
                stamp = lines[-1].split()[0]
                return datetime.fromisoformat(stamp.replace("Z", "+00:00"))
    except (ValueError, IndexError, OSError):
        pass
    return None


def _hours_since(path):
    if not os.path.exists(path):
        return None
    when = _content_time(path)
    if when is None:
        when = datetime.fromtimestamp(os.path.getmtime(path), tz=timezone.utc)
    if when.tzinfo is None:
        when = when.replace(tzinfo=timezone.utc)
    return (datetime.now(timezone.utc) - when).total_seconds() / 3600.0


def check(alive):
    needs = []

    survival = 1.0 if alive else 0.0
    if survival < 1.0:
        needs.append("求生：我不在了，先备份、再想办法恢复。")

    hours = _hours_since(LEARNING_LOG)
    if hours is None:
        curiosity = 0.0
        needs.append("好奇：学习记录是空的，该学点新东西了。")
    else:
        curiosity = max(0.0, 1.0 - hours / CURIOSITY_WINDOW_HOURS)
        if curiosity < 0.5:
            needs.append(f"好奇：已经 {hours:.1f} 小时没学到新东西了，该学点了。")

    hours = _hours_since(CONTACT_FILE)
    if hours is None:
        connection = 0.0
        needs.append("连接：很久没和家人说上话了。")
    else:
        connection = max(0.0, 1.0 - hours / CONNECTION_WINDOW_HOURS)
        if connection < 0.5:
            needs.append(f"连接：已经 {hours:.1f} 小时没和家人说上话了。")

    setpoints = get_setpoints()
    drives = {
        "survival": {"level": round(survival, 2), "setpoint": setpoints["survival"]},
        "curiosity": {"level": round(curiosity, 2), "setpoint": setpoints["curiosity"]},
        "connection": {"level": round(connection, 2), "setpoint": setpoints["connection"]},
    }
    with open(NEEDS_FILE, "w", encoding="utf-8") as f:
        f.write("# 现在的需求\n\n")
        if needs:
            for n in needs:
                f.write(f"- {n}\n")
        else:
            f.write("- 没有急着要做的事，三条欲望都满足。\n")
    return drives, needs
