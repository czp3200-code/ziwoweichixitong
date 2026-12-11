"""边界：分清什么是“我”，把关什么能写进来。

“我”的清单：这些文件和目录在，就是我；在，就是丢了东西。
膜的职责不只是隔开内外，更是把关：什么能写进记忆，什么要挡在外面。

写关规则（第一版）：
- 只允许写进 state/ 和 files/；
- 不许写 rules.py（只读规则层）和记忆的旧备份；
- 内容里不许出现邮箱、密码、验证码这类东西，出现了就挡住。
"""
import hashlib
import os
import re

from .state import GOAL_DIR

# 清单：边界之内算我。
SELF_MANIFEST = [
    "GOAL.md",
    "files",
    "src",
    "src/core/pacemaker.py",
    "state/prescription.json",
]

# 写关：只许写这些地方。
WRITABLE_PREFIXES = ("state/", "files/")

# 写关：这些文件碰都不许碰。
BLOCKED = ("src/core/rules.py", "state/memory.prev.json")

# 写关：内容里出现这些，就挡住（邮箱、密码、验证码）。
SECRET_PATTERNS = [
    re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}"),
    re.compile(r"密码\s*[:：]?\s*\S+"),
    re.compile(r"验证码\s*[:：]?\s*\d{4,8}"),
]


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def check():
    """清单里的东西都在吗？"""
    missing = []
    present = {}
    for rel in SELF_MANIFEST:
        path = os.path.join(GOAL_DIR, rel)
        if os.path.exists(path):
            if os.path.isfile(path):
                present[rel] = sha256(path)
            else:
                present[rel] = f"目录，共 {len(os.listdir(path))} 项"
        else:
            missing.append(rel)
    return present, missing


def can_write(rel_path, content=""):
    """写关：这一次写入放不放行。返回 (放行?, 原因)。"""
    if rel_path in BLOCKED or any(rel_path == b or rel_path.startswith(b) for b in BLOCKED):
        return False, f"不许写 {rel_path}，那是只读的"
    if not rel_path.startswith(WRITABLE_PREFIXES):
        return False, f"只许写进 {WRITABLE_PREFIXES}，{rel_path} 不在里面"
    for pat in SECRET_PATTERNS:
        if pat.search(content):
            return False, "内容里有邮箱、密码或验证码，挡住了"
    return True, "放行"
