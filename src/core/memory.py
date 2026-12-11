"""记忆：只进不出的日志 + 做梦整理出的记忆库。

- memory.log.jsonl：只进不出，每条记忆一行，谁也别改历史。
- memory-consolidated.md：做梦整理出的记忆库，是现在的“我记得什么”。
  睡眠（src/sleep.py 的做梦流程）是唯一的整理入口：
  整理到 staging → 审阅 → 激活 → 旧版存档，可回滚。
- memory.json / memory.new.json / memory.prev.json：
  v0.3 框架第一版留下的 JSON 快照，已废弃，只留作历史，不再用。

写入必须经过边界写关。
"""
import json
import os

from . import boundary
from .sleep import approve_latest, sleep_cycle
from .state import MEMORY_LOG, STATE_DIR, now_iso


def remember(text, kind="note"):
    """记一条记忆。先过写关，不过就挡住。"""
    allowed, reason = boundary.can_write("state/memory.log.jsonl", text)
    if not allowed:
        return False, reason
    entry = {"time": now_iso(), "kind": kind, "text": text}
    with open(MEMORY_LOG, "a", encoding="utf-8") as f:
        f.write(json.dumps(entry, ensure_ascii=False) + "\n")
    return True, "记下了"


def read_log():
    if not os.path.exists(MEMORY_LOG):
        return []
    with open(MEMORY_LOG, encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


def read_snapshot():
    """读现在的记忆库：做梦整理出的 memory-consolidated.md，
    读“学到了什么”那一节的条目。没有就返回空。"""
    path = os.path.join(STATE_DIR, "memory-consolidated.md")
    if not os.path.exists(path):
        return {"entries": [], "count": 0}
    entries = []
    in_section = False
    with open(path, encoding="utf-8") as f:
        for line in f:
            if line.startswith("## "):
                in_section = line.strip() == "## 学到了什么（去重后，按时间）"
                continue
            if in_section and line.startswith("- "):
                entries.append(line[2:].strip())
    return {"entries": entries, "count": len(entries)}


def consolidate():
    """整理：睡一觉（做梦流程），只出 staging，不切换，等审阅。"""
    rep = sleep_cycle()
    return {
        "staged_dir": rep.get("dream_dir"),
        "new_since_last": rep.get("consolidated_new", 0),
        "entries": [],
        "count": rep.get("snapshot_entries", 0),
    }


def approve():
    """审阅通过：激活最新的一场梦，旧版自动存档，可回滚。"""
    return approve_latest()
