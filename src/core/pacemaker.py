"""起搏器 v0.6：给引擎装一个小心脏。

比喻：心脏的窦房结。
- 窦房结自己放电、自己定节律，没有大脑的命令，心脏照样跳。
- 大脑（矩阵）只通过自主神经调快调慢，不直接指挥每一次跳动。
- 心肌（引擎）只管收缩，不管为什么跳。

起搏器就是窦房结：一个小策略，不管思考，只管节律。
- 它看：引擎状态、身体状态、账本、收件箱、时间。
- 它决定：下一次隔多久跳（节律）、每次用多少力（负荷）、
  该跑还是该睡（动作）。
- 它不碰：大模型的权重、关机开关、只读规则层、预算上限。
- 它按上一拍的测量决定下一拍，和心脏按上一跳调整下一跳一样。

v0.6.1 是规则版：阈值写死，先跑起来。
v0.6.2 再换成学出来的：遥测日志 + 奖励，小模型自己练。

每次决定都写成处方（state/prescription.json），原因必须写清楚。
"""
import json
import os
from datetime import datetime, timezone

from . import audit, reward
from .dependencies import solo_mode
from .state import (
    BUDGET_FILE,
    INBOX_DIR,
    SNAPSHOT_FILE,
    STATE_DIR,
    load_json,
    now_iso,
    save_json,
)

PRESCRIPTION_FILE = os.path.join(STATE_DIR, "prescription.json")

# 节律上下限（秒，演示用小数字；正式部署用分钟/小时）。
INTERVAL_FAST = 5
INTERVAL_NORMAL = 30
INTERVAL_SLOW = 120

# 夜里的定义（北京时间 0-6 点）。
NIGHT_HOURS = range(0, 6)


def observe(drives=None, hungry=None, inbox_count=None):
    """量一量身体：上一拍的快照、账本、收件箱、时间。"""
    snap = load_json(SNAPSHOT_FILE, {})
    budget = load_json(BUDGET_FILE, {})

    snap_drives = snap.get("drives", {})
    if drives is None:
        drives = {
            "curiosity": snap_drives.get("curiosity", {}).get("level", 1.0),
            "connection": snap_drives.get("connection", {}).get("level", 1.0),
            "survival": snap_drives.get("survival", {}).get("level", 1.0),
        }
    if hungry is None:
        hungry = snap.get("metabolism", {}).get("resources", {}).get("hungry", False)
    if inbox_count is None:
        inbox_count = 0
        if os.path.isdir(INBOX_DIR):
            inbox_count = len([n for n in os.listdir(INBOX_DIR) if n.endswith(".md")])

    beijing_hour = (datetime.now(timezone.utc).hour + 8) % 24
    free_used = budget.get("pools", {}).get("free_weekly", {}).get("used_pct")

    return {
        "beats": snap.get("beats", 0),
        "curiosity": drives.get("curiosity", 1.0),
        "connection": drives.get("connection", 1.0),
        "survival": drives.get("survival", 1.0),
        "hungry": bool(hungry),
        "inbox": inbox_count,
        "needs": snap.get("needs", []),
        "free_used_pct": free_used,
        "night": beijing_hour in NIGHT_HOURS,
        "beijing_hour": beijing_hour,
    }


def decide(drives=None, hungry=None, inbox_count=None):
    """开处方：按身体情况决定下一拍的节律、负荷和动作。
    开完先过护栏（难点 2），再记进账本（难点 1）。"""
    obs = observe(drives, hungry, inbox_count)

    interval = INTERVAL_NORMAL
    load = "normal"
    action = "cycle"
    reasons = []

    if obs["inbox"] > 0:
        interval = INTERVAL_FAST
        reasons.append(f"收件箱有 {obs['inbox']} 件事，先处理")
    if obs["curiosity"] < 0.5:
        load = "heavy"
        reasons.append("好奇心低了，该学点东西")
    if obs["connection"] < 0.5:
        reasons.append("很久没和家人说上话了")
    if obs["needs"]:
        interval = min(interval, 10)
        reasons.append("有需求等着脑子处理")
    if obs["hungry"]:
        interval = INTERVAL_SLOW
        load = "light"
        action = "rest"
        reasons.append("身体饿了（磁盘/内存紧），先歇着")
    if obs["free_used_pct"] is not None and obs["free_used_pct"] >= 90:
        load = "light"
        reasons.append("免费额度快用完了，省着点")
    if obs["night"]:
        interval = INTERVAL_SLOW
        action = "sleep"
        reasons.append("夜里了，慢下来睡觉")

    # 质量分低了，慢下来（难点 1）。
    quality = audit.quality_score()
    if quality is not None and quality < audit.QUALITY_LOW:
        interval = INTERVAL_SLOW
        reasons.append(f"质量分只有 {quality}，慢下来")

    # 独行模式：大脑好几拍没回话，只干维持的活（难点 5）。
    solo, solo_reason = solo_mode(obs["beats"])
    if solo:
        interval = INTERVAL_SLOW
        load = "light"
        action = "rest"
        reasons.append(f"独行模式：{solo_reason}")

    if not reasons:
        reasons.append("一切正常，按平时节律跳")

    prescription = {
        "time": now_iso(),
        "interval_seconds": interval,
        "load": load,
        "action": action,
        "reasons": reasons,
        "observed": obs,
    }

    # 硬护栏：不过就改处方（难点 2）。
    fixed = reward.guardrails(obs, prescription, quality)
    prescription["reasons"].extend(fixed)

    # 奖励向量 + 骗人检测（难点 2）。
    prescription["reward"] = reward.compute(obs, prescription, quality)
    flags = reward.gaming_flags(audit.read_prescriptions())
    prescription["reasons"].extend(flags)

    save_json(PRESCRIPTION_FILE, prescription)
    audit.log_prescription(prescription)
    return prescription


def self_check():
    """起搏器自检（难点 3）：模块在、处方文件是合法 JSON、处方历史在。"""
    try:
        if os.path.exists(PRESCRIPTION_FILE):
            with open(PRESCRIPTION_FILE, encoding="utf-8") as f:
                json.load(f)
        return True, "起搏器正常"
    except (json.JSONDecodeError, OSError) as e:
        return False, f"起搏器不对劲：{e}"
