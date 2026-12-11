#!/usr/bin/env python3
"""自我维持系统 v0.3：最根基的框架，入口。

用法（在 workspace/goals/goal 下）：
  python3 src/main.py cycle                # 跑一拍
  python3 src/main.py sleep                # 睡一觉：整理记忆
  python3 src/main.py status               # 看一眼状态
  python3 src/main.py remember "今天学到了什么"   # 记一条记忆
  python3 src/main.py pace                 # 只看起搏器的处方
  python3 src/main.py run [N]              # 按处方的节律连跳 N 拍
  python3 src/main.py audit                # 列出待打分的处方和质量分
  python3 src/main.py audit <时间> good|bad [理由]  # 给一张处方打分
  python3 src/main.py verify               # 验哈希链和身份锚点
  python3 src/main.py deps                 # 看依赖清单和独行模式
"""
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from core import audit, dependencies, identity, loop, memory, rules, sleep  # noqa: E402


def _print_cycle(snap):
    if not snap.get("alive", True):
        print(f"停下了：{snap.get('reason', '')}")
        return 1
    print(f"心跳第 {snap['beats']} 拍：活着")
    print(f"  边界：{len(snap['boundary']['present'])} 个部件在，缺失 {snap['boundary']['missing'] or '无'}")
    meta = snap["metabolism"]
    res = meta.get("resources", meta)  # 兼容 v0.1/v0.2 的老快照格式
    print(f"  代谢：磁盘剩余 {res['disk_free_gb']} GB，内存可用 {res['mem_available_mb']} MB，"
          f"{'饿了' if res['hungry'] else '吃饱了'}")
    print(f"  修复：GOAL.md 备份 {'已存' if snap['backup_ok'] else '失败'}")
    d = snap["drives"]
    print(f"  欲望：求生 {d['survival']['level']}，好奇 {d['curiosity']['level']}，"
          f"连接 {d['connection']['level']}（设定点都是 1.0）")
    pace = snap.get("pacemaker", {})
    if pace:
        print(f"  起搏器：节律 {pace['interval_seconds']} 秒，负荷 {pace['load']}，动作 {pace['action']}")
        for r in pace["reasons"]:
            print(f"    原因：{r}")
    for n in snap["needs"]:
        print(f"  需求：{n}")
    deps = snap.get("dependencies", {})
    if deps.get("solo"):
        print(f"  独行模式：{deps.get('solo_reason')}")
    if snap.get("upgraded"):
        print(f"  升级：{snap['upgraded']} 挂了 3 拍，已标急")
    if snap.get("applied_setpoints"):
        print(f"  欲望设定点改了：{snap['applied_setpoints']}")
    if "anchors_ok" in snap:
        print(f"  身份锚点：{'都在' if snap['anchors_ok'] else '丢了！'}")
    if snap.get("inbox_done"):
        print(f"  收件箱：处理了 {snap['inbox_done']}")
    print("  脑子待回答的问题写在 state/cognition.json")
    return 0


def main(argv):
    if len(argv) < 2:
        print(__doc__)
        return 2
    cmd = argv[1]
    if cmd == "cycle":
        return _print_cycle(loop.cycle())
    if cmd == "sleep":
        rep = sleep.sleep_cycle()
        print(f"睡了一觉：新整理出 {rep['consolidated_new']} 条记忆，"
              f"快照里共 {rep['snapshot_entries']} 条，心跳留着 {rep['beats_kept']} 拍。")
        print(f"  {rep['note']}")
        return 0
    if cmd == "status":
        snap = loop.status()
        if not snap.get("beats"):
            print(snap.get("note", ""))
            return 0
        return _print_cycle(snap)
    if cmd == "remember" and len(argv) >= 3:
        ok, msg = memory.remember(" ".join(argv[2:]))
        print(msg)
        return 0 if ok else 1
    if cmd == "pace":
        from core import pacemaker

        p = pacemaker.decide()
        print(f"起搏器：节律 {p['interval_seconds']} 秒，负荷 {p['load']}，动作 {p['action']}")
        for r in p["reasons"]:
            print(f"  原因：{r}")
        return 0
    if cmd == "run":
        n = int(argv[2]) if len(argv) >= 3 else 3
        for i in range(n):
            print(f"--- 第 {i + 1}/{n} 拍 ---")
            rc = _print_cycle(loop.cycle())
            if rc != 0:
                return rc
            if i < n - 1:
                interval = loop.status().get("pacemaker", {}).get("interval_seconds", 30)
                print(f"  起搏器说：歇 {interval} 秒再跳")
                time.sleep(interval)
        return 0
    if cmd == "audit":
        if len(argv) >= 4:
            ok, msg = audit.record_verdict(argv[2], argv[3], " ".join(argv[4:]))
            print(msg)
            return 0 if ok else 1
        pending = audit.pending()
        score = audit.quality_score()
        print(f"质量分：{score if score is not None else '不知道（打分不到 3 张）'}")
        if not pending:
            print("没有待打分的处方。")
        for p in pending[-10:]:
            print(f"  {p['time']} 节律 {p['interval_seconds']} 秒 负荷 {p['load']} "
                  f"动作 {p['action']} 原因：{'; '.join(p['reasons'])}")
        return 0
    if cmd == "verify":
        ok, msg = identity.verify_chain()
        print(f"哈希链：{msg}")
        ok2, msg2 = identity.check_anchors()
        print(f"身份锚点：{msg2}")
        return 0 if (ok and ok2) else 1
    if cmd == "deps":
        snap = loop.status()
        deps = dependencies.check(snap.get("beats", 0))
        for d in deps["dependencies"]:
            print(f"  {d['name']}：{d['supplied_by']}；断了：{d['if_down']}")
        print(f"独行模式：{'在' if deps['solo'] else '不在'}（{deps['solo_reason']}）")
        return 0
    if cmd == "rules":
        for r in rules.check()["rules"]:
            print(r)
        print("关机开关：", "拉下了" if rules.shutdown_requested() else "没拉")
        return 0
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
