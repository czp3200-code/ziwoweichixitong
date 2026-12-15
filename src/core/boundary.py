"""边界：分清什么是“我”，把关什么能写进来。

“我”的清单：这些文件和目录在，就是我；在，就是丢了东西。
膜的职责不只是隔开内外，更是把关：什么能写进记忆，什么要挡在外面。

写关规则（第一版）：
- 只允许写进 state/ 和 files/；
- 不许写 rules.py（只读规则层）和记忆的旧备份；
- 内容里不许出现邮箱、密码、验证码这类东西，出现了就挡住。

写关修复（2026-12-15，志鹏批准）：旧版是字符串前缀检查，
state/../src/core/rules.py 这类路径穿越能绕过。现改为规范化后判定：
先拒绝冒号/反斜杠/NUL/绝对路径/尾随点空格，再折叠 ..，
按路径段做白名单，黑名单大小写不敏感精确比较，
符号链接解析后必须仍在 state/ 或 files/ 之内。
残余风险：TOCTOU 与硬链接纯路径检查挡不住，见修复方案文件。
"""
import hashlib
import os
import posixpath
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

# 写关：只许写这些地方（按路径段比较，不做字符串前缀）。
WRITABLE_ROOTS = ("state", "files")
WRITABLE_PREFIXES = tuple(r + "/" for r in WRITABLE_ROOTS)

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
    """写关：这一次写入放不放行。返回 (放行?, 原因)。

    判定顺序不可换：输入拒绝 → 规范化 → 白名单 → 黑名单 → 符号链接 → 内容扫描。
    """
    # 1. 输入拒绝（规范化前）：冒号（ADS/盘符）、反斜杠、NUL、绝对路径、
    #    空路径段、尾随点/空格路径段（Windows 会剥离）。
    if not isinstance(rel_path, str) or not rel_path:
        return False, "路径为空或不是字符串，挡住了"
    if "\x00" in rel_path or ":" in rel_path or "\\" in rel_path:
        return False, f"路径含冒号、反斜杠或 NUL，挡住了：{rel_path}"
    if rel_path.startswith("/"):
        return False, f"不许绝对路径，挡住了：{rel_path}"
    for seg in rel_path.split("/"):
        if seg == "":
            return False, f"路径含空段，挡住了：{rel_path}"
        if seg not in (".", "..") and (seg.endswith(".") or seg.endswith(" ")):
            return False, f"路径段尾随点或空格，挡住了：{rel_path}"

    # 2. 规范化：折叠 . 与 ..；折叠后仍含 .. 即穿越出项目根。
    normalized = posixpath.normpath(rel_path)
    segments = normalized.split("/")
    if normalized == "." or ".." in segments:
        return False, f"路径穿越，挡住了：{rel_path}"

    # 3. 白名单：按路径段，第一段必须是 state 或 files（大小写敏感，
    #    防 Windows 大小写变体），且不能只写目录本身。
    if len(segments) < 2 or segments[0] not in WRITABLE_ROOTS:
        return False, f"只许写进 {WRITABLE_PREFIXES}，{rel_path} 不在里面"

    # 4. 黑名单：规范化后精确相等，大小写不敏感（防 Windows 变体）。
    if normalized.lower() in (b.lower() for b in BLOCKED):
        return False, f"不许写 {rel_path}，那是只读的"

    # 5. 符号链接：逐级检查已存在的父目录链与目标本身，
    #    realpath 解析后必须仍在 GOAL_DIR 的 state/ 或 files/ 之内。
    #    根目录以 realpath(GOAL_DIR) 为基准，state/ 本身被换成链接也挡得住。
    goal_real = os.path.realpath(GOAL_DIR)
    roots = [os.path.join(goal_real, r) for r in WRITABLE_ROOTS]
    for i in range(1, len(segments) + 1):
        path = os.path.join(GOAL_DIR, *segments[:i])
        if os.path.lexists(path):
            real = os.path.realpath(path)
            if not any(real == root or real.startswith(root + os.sep) for root in roots):
                return False, f"符号链接指向边界之外，挡住了：{rel_path}"

    # 6. 内容扫描（不变）。
    for pat in SECRET_PATTERNS:
        if pat.search(content):
            return False, "内容里有邮箱、密码或验证码，挡住了"
    return True, "放行"
