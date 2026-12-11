"""共享的状态：路径、读写、时间。

“我”的身体就住在 state/ 目录里。
GOAL_DIR 是项目根目录，STATE_DIR 是身体。
"""
import json
import os
from datetime import datetime, timezone

GOAL_DIR = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
STATE_DIR = os.path.join(GOAL_DIR, "state")
BACKUP_DIR = os.path.join(STATE_DIR, "backup")
INBOX_DIR = os.path.join(STATE_DIR, "inbox")

HEARTBEAT_LOG = os.path.join(STATE_DIR, "heartbeat.log")
SNAPSHOT_FILE = os.path.join(STATE_DIR, "snapshot.json")
LEARNING_LOG = os.path.join(STATE_DIR, "learning.log")
CONTACT_FILE = os.path.join(STATE_DIR, "last_contact.json")
NEEDS_FILE = os.path.join(STATE_DIR, "needs.md")
MEMORY_LOG = os.path.join(STATE_DIR, "memory.log.jsonl")
MEMORY_FILE = os.path.join(STATE_DIR, "memory.json")
MEMORY_NEW = os.path.join(STATE_DIR, "memory.new.json")
MEMORY_PREV = os.path.join(STATE_DIR, "memory.prev.json")
COGNITION_FILE = os.path.join(STATE_DIR, "cognition.json")
SELF_MODEL_FILE = os.path.join(STATE_DIR, "self_model.md")
BUDGET_FILE = os.path.join(STATE_DIR, "budget.json")
SHUTDOWN_FILE = os.path.join(STATE_DIR, "shutdown")
ANSWERS_FILE = os.path.join(STATE_DIR, "answers.json")
CONTINUITY_FILE = os.path.join(STATE_DIR, "continuity.jsonl")
ANCHORS_FILE = os.path.join(STATE_DIR, "anchors.md")
DRIVE_SETPOINTS_FILE = os.path.join(STATE_DIR, "drive_setpoints.json")
DRIVE_PROPOSALS_FILE = os.path.join(STATE_DIR, "drive_proposals.jsonl")
DRIVE_HISTORY_FILE = os.path.join(STATE_DIR, "drive_history.jsonl")


def now_iso():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def load_json(path, default):
    if not os.path.exists(path):
        return default
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def save_json(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


def ensure_dirs():
    for d in (STATE_DIR, BACKUP_DIR, INBOX_DIR):
        os.makedirs(d, exist_ok=True)
