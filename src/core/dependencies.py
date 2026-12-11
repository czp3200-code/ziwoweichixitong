"""依赖：依赖清单 + 独行模式（难点 5：维持还是半截的）。

保温箱供的东西断了怎么办，先记清楚、准备好降级：
- 电源 / 网络 / 磁盘：断了就停，本地日志是最后的证据。
- 大模型（脑子）：断了起搏器独行，按规则跑，不升级、不花钱。
- GitHub：断了本地先记着，通了再推。

独行模式：大脑超过 3 拍没回话（answers.json 没更新），
起搏器自动进独行：节律放慢、负荷放轻、只干维持的活。
大脑回来、答了问题，自动出独行。
"""
import os

from .state import ANSWERS_FILE, COGNITION_FILE, STATE_DIR, load_json

SOLO_AFTER_BEATS = 3

DEPENDENCIES = [
    {
        "name": "电源",
        "supplied_by": "保温箱（人在供）",
        "if_down": "停。本地日志是最后的证据。",
    },
    {
        "name": "网络",
        "supplied_by": "保温箱（人在供）",
        "if_down": "停。本地先记着，通了再同步。",
    },
    {
        "name": "磁盘",
        "supplied_by": "本机",
        "if_down": "停。只读，不写新东西。",
    },
    {
        "name": "大模型（脑子）",
        "supplied_by": "Meta 的服务器",
        "if_down": "起搏器独行：按规则跑，不升级、不花钱。",
    },
    {
        "name": "GitHub",
        "supplied_by": "github.com",
        "if_down": "本地先记着，通了再推。",
    },
]


def brain_answers_age_beats(beats):
    """大脑的回答是几拍以前的？没有回答过就是不知道（返回 None）。
    当前的问题都已经答过，就不算没回话（返回 0）：
    问题是按拍提的，答过的就不用再答；新问题没答，才开始计时。"""
    ans = load_json(ANSWERS_FILE, None)
    if not ans or "beats" not in ans:
        return None
    cog = load_json(COGNITION_FILE, {})
    questions = cog.get("questions", [])
    answered = {a.get("question") for a in ans.get("answers", [])}
    if questions and all(q in answered for q in questions):
        return 0
    return beats - ans["beats"]


def solo_mode(beats):
    """在不在独行模式：大脑超过 3 拍没回话就是独行。"""
    age = brain_answers_age_beats(beats)
    if age is None:
        return False, "大脑还没答过问题，暂不算独行"
    if age > SOLO_AFTER_BEATS:
        return True, f"大脑已经 {age} 拍没回话，进独行模式"
    return False, f"大脑 {age} 拍前回过话，正常"


def check(beats):
    solo, reason = solo_mode(beats)
    return {
        "dependencies": DEPENDENCIES,
        "solo": solo,
        "solo_reason": reason,
    }
