"""分工：分工表 + 升级线（难点 4：起搏器和大脑抢活）。

分工表写死：
- 起搏器：心跳、备份、记账、整理、按处方跑。
- 大脑：判断、学习、联系家人、花预算、改规则。
- 模糊的：起搏器提议，大脑定。

升级线：同一个需求挂了 3 拍没解决，自动升级，
写进 cognition，标“急”，下次大脑先看它。
"""
import json
import os

from .state import STATE_DIR, load_json, save_json

NEEDS_SEEN_FILE = os.path.join(STATE_DIR, "needs_seen.json")
ESCALATE_AFTER_BEATS = 3

ROUTES = {
    "heartbeat": ("pacemaker", "心跳是起搏器的活"),
    "backup": ("pacemaker", "备份是起搏器的活"),
    "ledger": ("pacemaker", "记账是起搏器的活"),
    "consolidate": ("pacemaker", "整理是起搏器的活"),
    "judge": ("brain", "判断是大脑的活"),
    "learn": ("brain", "学习是大脑的活"),
    "contact_family": ("brain", "联系家人是大脑的活"),
    "spend": ("brain", "花预算是大脑的活"),
    "change_rules": ("brain", "改规则是大脑的活"),
}


def route(task_kind):
    """这件事归谁？返回 (归属, 原因)。表里没有的，起搏器提议、大脑定。"""
    if task_kind in ROUTES:
        return ROUTES[task_kind]
    return ("brain", "分工表里没有这件活，起搏器提议、大脑定")


def escalate(needs, beats):
    """升级线：挂了 3 拍没解决的需求，标急。
    needs 是这一拍的需求清单；返回新升级的需求。"""
    seen = load_json(NEEDS_SEEN_FILE, {})
    upgraded = []
    for need in needs:
        first = seen.get(need, beats)
        seen[need] = first
        if beats - first >= ESCALATE_AFTER_BEATS:
            upgraded.append(need)
    # 解决了的需求从表里清掉。
    for old in list(seen):
        if old not in needs:
            del seen[old]
    save_json(NEEDS_SEEN_FILE, seen)
    return upgraded
