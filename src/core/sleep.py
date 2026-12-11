"""睡眠：委托给 src/sleep.py 的做梦流程（已实测，带回滚）。

之前这里有一套自己的快照做法（memory.new.json + approve），
和 src/sleep.py 的做梦流程重复了。两套留着会打架，
现在统一成一套：睡眠就是做梦。
- 睡：调 dream()，先体检，不过就拒绝整理；过了就整理到
  state/dream/<时间戳>/，旧库一个字不动。
- 审阅：看那场梦的 REVIEW.md 和 consolidated.md。
- 切换：approve() 激活最新的一场梦，旧版自动存档，可回滚。
- 坏梦：检查不过或材料太少就不整理，写报告，不动旧库。

心跳日志的遗忘还是这里管：只留最近 100 拍。
"""
import importlib.util
import os

from .state import HEARTBEAT_LOG, STATE_DIR, now_iso


def _load_dream():
    path = os.path.join(os.path.dirname(STATE_DIR), "src", "sleep.py")
    spec = importlib.util.spec_from_file_location("nora_dream", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _dream_dir():
    return os.path.join(STATE_DIR, "dream")


def _latest_dream():
    d = _dream_dir()
    if not os.path.isdir(d):
        return None
    names = sorted(n for n in os.listdir(d) if n != "archive")
    if not names:
        return None
    return os.path.join(d, names[-1])


def _count_bullets(path):
    n = 0
    if path and os.path.isfile(path):
        with open(path, encoding="utf-8") as f:
            for line in f:
                if line.startswith("- "):
                    n += 1
    return n


def _prune_heartbeat():
    beats_kept = 0
    if os.path.exists(HEARTBEAT_LOG):
        with open(HEARTBEAT_LOG, encoding="utf-8") as f:
            lines = f.read().splitlines()
        if len(lines) > 100:
            with open(HEARTBEAT_LOG, "w", encoding="utf-8") as f:
                f.write("\n".join(lines[-100:]) + "\n")
            lines = lines[-100:]
        beats_kept = len(lines)
    return beats_kept


def sleep_cycle():
    mod = _load_dream()
    rc = mod.dream()
    latest = _latest_dream()
    consolidated = os.path.join(latest, "consolidated.md") if latest else None
    return {
        "time": now_iso(),
        "dream_rc": rc,
        "dream_dir": latest,
        "consolidated_new": _count_bullets(consolidated),
        "snapshot_entries": _count_bullets(
            os.path.join(STATE_DIR, "memory-consolidated.md")
        ),
        "beats_kept": _prune_heartbeat(),
        "note": ("整理好了，等审阅：新库在梦里，旧库没动；审阅后 approve 切换。"
                 if rc == 0 else "今晚不做梦：检查没过或材料太少，报告在梦里，旧库没动。"),
    }


def approve_latest():
    """审阅通过：激活最新的一场梦，旧版自动存档，可回滚。"""
    mod = _load_dream()
    latest = _latest_dream()
    if not latest:
        return False, "没有做过梦，无可激活"
    rc = mod.activate(latest)
    return (rc == 0), ("已切换到 " + latest if rc == 0 else "激活失败")
