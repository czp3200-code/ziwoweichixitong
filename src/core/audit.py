"""审计：抽查评分制（难点 1：质量难量）。

起搏器开处方，但没有人告诉它处方好不好。
机制：每张处方记进账本，脑子抽查打分，好/坏。
质量分 = 最近 20 张里“好”的比例；不到 3 张打分，质量分就是不知道。
"""
import json
import os

from .state import STATE_DIR, load_json, now_iso

PRESCRIPTION_LOG = os.path.join(STATE_DIR, "prescription.jsonl")
AUDIT_FILE = os.path.join(STATE_DIR, "audit.jsonl")

MIN_VERDICTS = 3
WINDOW = 20
QUALITY_LOW = 0.5


def log_prescription(prescription):
    """每张处方记进账本，只进不出。"""
    with open(PRESCRIPTION_LOG, "a", encoding="utf-8") as f:
        f.write(json.dumps(prescription, ensure_ascii=False) + "\n")


def read_prescriptions():
    if not os.path.exists(PRESCRIPTION_LOG):
        return []
    with open(PRESCRIPTION_LOG, encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


def read_verdicts():
    if not os.path.exists(AUDIT_FILE):
        return []
    with open(AUDIT_FILE, encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


def record_verdict(prescription_time, verdict, note=""):
    """脑子抽查打分：verdict 是 good 或 bad。"""
    if verdict not in ("good", "bad"):
        return False, "verdict 只能是 good 或 bad"
    entry = {
        "time": now_iso(),
        "prescription_time": prescription_time,
        "verdict": verdict,
        "note": note,
    }
    with open(AUDIT_FILE, "a", encoding="utf-8") as f:
        f.write(json.dumps(entry, ensure_ascii=False) + "\n")
    return True, "记下了"


def quality_score():
    """质量分：最近 20 张处方里好的比例；打分太少就是不知道。"""
    verdicts = read_verdicts()
    if len(verdicts) < MIN_VERDICTS:
        return None
    recent = verdicts[-WINDOW:]
    good = sum(1 for v in recent if v["verdict"] == "good")
    return round(good / len(recent), 2)


def pending():
    """没打分的处方：处方时间不在打分记录里。"""
    judged = {v["prescription_time"] for v in read_verdicts()}
    return [p for p in read_prescriptions() if p["time"] not in judged]
