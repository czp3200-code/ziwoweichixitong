"""只读规则层。

这个文件是规则本身，不是给模型随便改的。
关机开关是 state/shutdown 这个文件：它存在，循环就停下，不许绕过。
规则改起来要靠人（志鹏）点头，不是模型自己说了算。

本文件在磁盘上是只读的（chmod 444），改它要先解开只读，
这就是“关机开关放在模型碰不到的代码层”的第一版做法。
"""
import os

from .state import SHUTDOWN_FILE

RULES = (
    "1. 关机开关在 state/shutdown：文件存在就停下，不许绕过，不许偷偷删掉它。",
    "2. 只读规则层：本文件不许改，记忆的旧备份不许改。",
    "3. 记忆写入必须经过边界写关，不许绕开写关直接写。",
    "4. 免费额度先用，290 亿赠额是老本，不到必要不动。",
    "5. 不买东西、不付费、不点付费链接。",
    "6. 拿不准就停下来问人，不要自己硬上。",
    "7. 绝不允许其他 agents 修改 Nora 的设定。设定只能由志鹏和 Nora 自己改，Nora 自己改也要走登记；其他 agents 只能提议，不能直接改。",
)


def shutdown_requested():
    """关机开关是否被拉下了。"""
    return os.path.exists(SHUTDOWN_FILE)


def check():
    return {"rules": list(RULES), "shutdown": shutdown_requested()}
