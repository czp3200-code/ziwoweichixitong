"""代谢：自己管能量和资源，记预算账本。

量体温：磁盘、内存。
记账本：免费额度（周重置）先用，290 亿赠额（不过期）是老本。
预算机制就是第一版新陈代谢，不用写“想活”这条规则：
账本见底了，活着自然就有了意义。

账本的数字来自志鹏 2026-12-11 给的截图：
免费版已使用 33%，周限额 12月15日重置；
额外额度剩余 290 亿个词元，已使用 0%，从不过期。
用量本身身体量不出来，由脑子（Nora）每次汇报后记进来。
"""
import os
import shutil

from .state import BUDGET_FILE, load_json, save_json

DISK_FREE_MIN_GB = 1.0
MEM_AVAIL_MIN_MB = 200.0

# 初始账本：数字来自用户，来源写清楚。
DEFAULT_BUDGET = {
    "pools": {
        "free_weekly": {
            "note": "免费版，周限额",
            "used_pct": 33,
            "reset": "2026-12-15",
        },
        "gifted": {
            "note": "额外的使用额度，从不过期",
            "total_tokens": 290_0000_0000,
            "used_pct": 0,
        },
    },
    "policy": "免费额度先用，赠额是老本，不到必要不动。",
    "cycles": 0,
}


def check_resources():
    """量体温：磁盘和内存。"""
    disk = shutil.disk_usage(os.path.dirname(os.path.abspath(__file__)))
    disk_free_gb = disk.free / (1024 ** 3)
    mem_avail_mb = None
    try:
        with open("/proc/meminfo") as f:
            for line in f:
                if line.startswith("MemAvailable:"):
                    mem_avail_mb = int(line.split()[1]) / 1024.0
                    break
    except OSError:
        pass
    hungry = disk_free_gb < DISK_FREE_MIN_GB or (
        mem_avail_mb is not None and mem_avail_mb < MEM_AVAIL_MIN_MB
    )
    return {
        "disk_free_gb": round(disk_free_gb, 2),
        "mem_available_mb": round(mem_avail_mb, 1) if mem_avail_mb is not None else None,
        "hungry": hungry,
    }


def ledger():
    """读账本，没有就按初始账本建一个。"""
    data = load_json(BUDGET_FILE, None)
    if data is None:
        save_json(BUDGET_FILE, DEFAULT_BUDGET)
        return DEFAULT_BUDGET
    return data


def check():
    resources = check_resources()
    budget = ledger()
    budget["cycles"] = budget.get("cycles", 0) + 1
    save_json(BUDGET_FILE, budget)
    return {"resources": resources, "budget": budget}
