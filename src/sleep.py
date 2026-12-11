#!/usr/bin/env python3
"""自我维持系统 v0.3：睡眠整理。

按前沿进展搭的“做梦”：Letta 的轨迹搜索 vs 做梦、Claude Dreams、
《Do agents need to sleep?》四种症状清单。

规则（写死在代码里，不是口头约定）：
1. 旧库不动：整理只读源文件，新库写进 state/dream/<时间戳>/ 里。
2. 先审后切换：默认只出 staging，不激活；--activate 才切换，
   切换前把旧的 consolidated 存进 state/dream/archive/，随时可回滚。
3. 坏梦不如不整理：如果完整性检查不过关，或者源材料太少，
   就拒绝整理，写一份“今晚不做梦”的报告，老老实实保持原样。
4. 诚实说明：这一步是机械整理（去重、按日期归纳、列清单），
   不是模型真的在做梦；“梦的质量”只用量得到的指标来判断，
   不装作有模型才能做的理解。

用法：
  python3 sleep.py            # 只整理到 staging，不激活
  python3 sleep.py --activate state/dream/<时间戳>   # 审阅后切换
  python3 sleep.py --rollback # 回到上一个 consolidated
  python3 sleep.py --status   # 看看梦境目录和当前 consolidated
"""

import json
import os
import re
import shutil
import sys
from datetime import datetime, timezone

GOAL_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
STATE_DIR = os.path.join(GOAL_DIR, "state")
DREAM_DIR = os.path.join(STATE_DIR, "dream")
ARCHIVE_DIR = os.path.join(DREAM_DIR, "archive")
CONSOLIDATED = os.path.join(STATE_DIR, "memory-consolidated.md")

# 旧库：只读，睡眠整理绝不写这些文件。
SOURCES = [
    "state/learning.log",
    "state/memory.log.jsonl",
    "state/heartbeat.log",
    "state/snapshot.json",
    "state/needs.md",
    "GOAL.md",
    "files/自我维持系统设计-v1.md",
    "files/前沿进展-2026-12-11.md",
]

# “坏梦”的硬门槛：源材料里至少要有这么多条不重复的事实才值得整理。
MIN_DISTINCT_FACTS = 3


def _read_lines(path):
    with open(path, encoding="utf-8", errors="replace") as f:
        return [l.rstrip("\n") for l in f]


def _parse_heartbeat_times():
    times = []
    path = os.path.join(STATE_DIR, "heartbeat.log")
    if not os.path.exists(path):
        return times
    for line in _read_lines(path):
        line = line.strip()
        if not line:
            continue
        try:
            times.append(datetime.fromisoformat(line))
        except ValueError:
            pass
    return times


def check_integrity():
    """四种症状清单（《Do agents need to sleep?》2026-11）：

    1. 语义漂移：源文件里完全相同的非空行重复出现（同一事实被记了多遍）。
    2. 检索变差：维持清单里的文件找不到了，记忆就检索不到了。
    3. 错误传播：快照说系统不对劲（alive=false），或者心跳时间不是递增的。
    4. 容量饱和：心跳日志顶到 100 条上限，或者磁盘快满了。
    返回 (symptoms, hard_fail)，hard_fail 为真就拒绝整理。
    """
    symptoms = {}

    # 1. 语义漂移：跨源文件的重复行。
    seen = {}
    duplicates = 0
    distinct_facts = set()
    for rel in SOURCES:
        path = os.path.join(GOAL_DIR, rel)
        if not os.path.exists(path):
            continue
        for line in _read_lines(path):
            s = line.strip()
            if len(s) < 8:
                continue
            distinct_facts.add(s)
            if s in seen:
                duplicates += 1
            else:
                seen[s] = rel
    symptoms["语义漂移"] = {
        "重复行数": duplicates,
        "不重复事实条数": len(distinct_facts),
        "判断": "有重复，整理时去重" if duplicates else "无明显重复",
    }

    # 2. 检索变差：清单文件缺失 + 快照里的 missing。
    missing = []
    for rel in ["GOAL.md", "files/自我维持系统设计-v1.md", "src/maintain.py"]:
        if not os.path.exists(os.path.join(GOAL_DIR, rel)):
            missing.append(rel)
    snap_missing = []
    alive = None
    snap_path = os.path.join(STATE_DIR, "snapshot.json")
    if os.path.exists(snap_path):
        try:
            snap = json.load(open(snap_path, encoding="utf-8"))
            snap_missing = snap.get("boundary", {}).get("missing", [])
            alive = snap.get("alive")
        except (json.JSONDecodeError, OSError):
            alive = False
    symptoms["检索变差"] = {
        "缺失文件": missing + snap_missing,
        "判断": "有文件找不到了，先修再睡" if (missing or snap_missing) else "清单齐全",
    }

    # 3. 错误传播：快照不对劲，或心跳时间乱序。
    times = _parse_heartbeat_times()
    monotonic = all(times[i] <= times[i + 1] for i in range(len(times) - 1))
    symptoms["错误传播"] = {
        "快照alive": alive,
        "心跳条数": len(times),
        "心跳时间递增": monotonic,
        "判断": "快照或心跳有问题，先修再睡"
        if (alive is False or not monotonic) else "无传播迹象",
    }

    # 4. 容量饱和：心跳日志顶格、磁盘余量。
    disk_free_gb = shutil.disk_usage(GOAL_DIR).free / (1024 ** 3)
    symptoms["容量饱和"] = {
        "心跳日志条数/上限": f"{len(times)}/100",
        "磁盘剩余GB": round(disk_free_gb, 2),
        "判断": "快满了" if (len(times) >= 100 or disk_free_gb < 1.0) else "余量充足",
    }

    hard_fail = bool(missing or snap_missing or alive is False or not monotonic)
    too_thin = len(distinct_facts) < MIN_DISTINCT_FACTS
    return symptoms, hard_fail, too_thin, len(distinct_facts)


def consolidate(symptoms):
    """机械整理：按日期归纳学习记录 + 当前快照 + 需求，重复的只留一条。"""
    now = datetime.now(timezone.utc)
    lines = [
        "# 整理后的记忆库（睡眠整理 v0.3）",
        "",
        f"整理时间（UTC）：{now.isoformat(timespec='seconds')}",
        "来源：state/learning.log、state/snapshot.json、state/needs.md、GOAL.md。"
        "旧库原样保留，这份是新库，切换前需审阅，可回滚。",
        "",
        "## 现在是什么状态",
        "",
    ]
    snap_path = os.path.join(STATE_DIR, "snapshot.json")
    if os.path.exists(snap_path):
        snap = json.load(open(snap_path, encoding="utf-8"))
        lines.append(f"- 心跳第 {snap.get('beats')} 拍，状态："
                     f"{'活着' if snap.get('alive') else '不对劲'}"
                     f"（{snap.get('time_utc')}）")
        drives = snap.get("drives", {})
        for name in ("survival", "curiosity", "connection"):
            d = drives.get(name, {})
            lines.append(f"- 欲望 {name}：{d.get('level')}（设定点 {d.get('setpoint')}）")
        lines.append(f"- 磁盘剩余 {snap.get('metabolism', {}).get('disk_free_gb')} GB，"
                     f"内存可用 {snap.get('metabolism', {}).get('mem_available_mb')} MB")
    lines += ["", "## 学到了什么（去重后，按时间）", ""]
    seen = set()
    for line in _read_lines(os.path.join(STATE_DIR, "learning.log")):
        s = line.strip()
        if not s or s in seen:
            continue
        seen.add(s)
        lines.append(f"- {s}")
    # 记忆日志里的条目也算学到的东西。
    memlog = os.path.join(STATE_DIR, "memory.log.jsonl")
    if os.path.exists(memlog):
        for line in _read_lines(memlog):
            try:
                e = json.loads(line)
                s = e.get("text", "").strip()
                # 收件箱文件的标题行（# 开头）不算内容，去掉。
                s = "\n".join(
                    l for l in s.splitlines() if not l.strip().startswith("# ")
                ).strip()
            except (json.JSONDecodeError, AttributeError):
                continue
            if not s or s in seen:
                continue
            seen.add(s)
            lines.append(f"- {s}")
    lines += ["", "## 现在的需求", ""]
    for line in _read_lines(os.path.join(STATE_DIR, "needs.md")):
        s = line.strip()
        if s.startswith("#") or not s:
            continue
        lines.append(s if s.startswith("-") else f"- {s}")
    lines += [
        "",
        "## 完整性检查（这次睡眠的体检）",
        "",
    ]
    for name, detail in symptoms.items():
        lines.append(f"- {name}：{detail['判断']}。{detail}")
    lines += ["", "## 路线图", "",
              "- v0.1 维持循环：已完成；v0.2 驱动系统：已完成；v0.3 睡眠整理：本次。",
              "- 下一步 v0.4 内省通道，v0.5 自我模型。",
              ""]
    return "\n".join(lines) + "\n"


def dream():
    """睡一觉：检查 → 拒绝或整理到 staging。旧库一个字都不动。"""
    symptoms, hard_fail, too_thin, n_facts = check_integrity()
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    outdir = os.path.join(DREAM_DIR, stamp)
    os.makedirs(outdir, exist_ok=True)

    report = [
        "# 睡眠报告",
        "",
        f"时间（UTC）：{datetime.now(timezone.utc).isoformat(timespec='seconds')}",
        "",
    ]
    for name, detail in symptoms.items():
        report.append(f"## {name}")
        for k, v in detail.items():
            if k != "判断":
                report.append(f"- {k}：{v}")
        report.append(f"- 判断：{detail['判断']}")
        report.append("")

    if hard_fail:
        report += ["## 结论：今晚不做梦",
                   "完整性检查没过（有文件缺失、快照不对劲或心跳乱序）。"
                   "坏梦比不整理还糟，先修好再睡，旧库保持原样。",
                   ""]
        with open(os.path.join(outdir, "report.md"), "w", encoding="utf-8") as f:
            f.write("\n".join(report))
        print(f"今晚不做梦：完整性检查没过，报告在 {outdir}/report.md")
        return 2

    if too_thin:
        report += ["## 结论：今晚不做梦",
                   f"源材料只有 {n_facts} 条不重复事实，少于 {MIN_DISTINCT_FACTS} 条的门槛，"
                   "没什么可整理的，等攒够了再睡。",
                   ""]
        with open(os.path.join(outdir, "report.md"), "w", encoding="utf-8") as f:
            f.write("\n".join(report))
        print(f"今晚不做梦：材料太少（{n_facts} 条），报告在 {outdir}/report.md")
        return 2

    text = consolidate(symptoms)
    with open(os.path.join(outdir, "consolidated.md"), "w", encoding="utf-8") as f:
        f.write(text)
    report += ["## 结论：整理好了，等审阅",
               f"新库在 {outdir}/consolidated.md，旧库一个字没动。",
               "审阅后用 --activate 切换，切换前旧版会自动存档，可 --rollback 回来。",
               ""]
    with open(os.path.join(outdir, "report.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(report))
    review = [
        "# 审阅清单",
        "",
        "整理只做了三件事：去重、按时间归纳、抄一份当前快照。",
        "没有改写任何事实，没有删旧库，没有动源文件。",
        "审阅时看两点：consolidated.md 里有没有记错的东西；有没有不该留下的东西。",
        "没问题就执行：python3 src/sleep.py --activate " + outdir,
        "想回去就执行：python3 src/sleep.py --rollback",
        "",
    ]
    with open(os.path.join(outdir, "REVIEW.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(review))
    print(f"整理好了：{outdir}/consolidated.md（未激活，旧库不动）")
    print(f"  事实 {n_facts} 条，重复行 {symptoms['语义漂移']['重复行数']} 条已去重")
    return 0


def activate(target):
    """审阅后切换：旧 consolidated 先存档，再换上新的。"""
    src = os.path.join(target, "consolidated.md")
    if not os.path.isfile(src):
        print(f"没有找到 {src}，先跑一次整理（不加参数）")
        return 1
    os.makedirs(ARCHIVE_DIR, exist_ok=True)
    if os.path.exists(CONSOLIDATED):
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        shutil.copy2(CONSOLIDATED,
                      os.path.join(ARCHIVE_DIR, f"memory-consolidated-{stamp}.md"))
    shutil.copy2(src, CONSOLIDATED)
    print(f"已切换：{target} → state/memory-consolidated.md（旧版已存档，可回滚）")
    return 0


def rollback():
    """回到上一个 consolidated。"""
    if not os.path.isdir(ARCHIVE_DIR):
        print("没有存档，无可回滚")
        return 1
    archived = sorted(os.listdir(ARCHIVE_DIR))
    if not archived:
        print("没有存档，无可回滚")
        return 1
    latest = os.path.join(ARCHIVE_DIR, archived[-1])
    shutil.copy2(latest, CONSOLIDATED)
    print(f"已回滚到存档：{archived[-1]}")
    return 0


def status():
    dreams = sorted(os.listdir(DREAM_DIR)) if os.path.isdir(DREAM_DIR) else []
    dreams = [d for d in dreams if d != "archive"]
    print(f"梦境（staging）：{dreams or '无'}")
    print(f"当前 consolidated：{'有' if os.path.exists(CONSOLIDATED) else '无（还没激活过）'}")
    archived = sorted(os.listdir(ARCHIVE_DIR)) if os.path.isdir(ARCHIVE_DIR) else []
    print(f"存档（可回滚）：{archived or '无'}")
    return 0


def main(argv):
    if argv == ["--activate"] or (len(argv) >= 2 and argv[0] == "--activate"):
        target = argv[1] if len(argv) >= 2 else ""
        return activate(target)
    if argv == ["--rollback"]:
        return rollback()
    if argv == ["--status"]:
        return status()
    if argv:
        print("用法：sleep.py [--activate <梦境目录> | --rollback | --status]")
        return 1
    return dream()


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
