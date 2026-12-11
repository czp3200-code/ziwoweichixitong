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

from .state import ANSWERS_FILE, load_json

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

    2026-12-11 修：以前只要当前问题都答过就返回 0，但 cognition.json
    每拍提的是同样三道题，于是大脑第 9 拍答过一次，系统到第 24 拍
    还说“0 拍前回过话，正常”——进程活着、大脑停了也查不出来，
    正是 Atlas 复盘里那个毛病。现在只认回答时的拍数：
    大脑每拍（心跳 worker）要把 answers.json 的 beats 更新到当前拍，
    超过 3 拍没更新就进独行。残余盲区：如果整个心跳 worker 停了，
    拍也停了，这里永远不会被调用，得靠外部看 heartbeat.log 的新旧。
    """
    ans = load_json(ANSWERS_FILE, None)
    if not ans or "beats" not in ans:
        return None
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
