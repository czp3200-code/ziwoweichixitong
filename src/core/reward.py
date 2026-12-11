"""奖励：向量奖励 + 硬护栏（难点 2：奖励会骗人）。

奖励写成一个数，起搏器一定会找到最省事的骗法。
机制：奖励永远是四个分量，不合成一个数，不许互相抵；
护栏写死，谁也绕不过；再加骗人检测，疑似偷懒就记下来给脑子看。
"""
LOAD_RANK = {"light": 0, "normal": 1, "heavy": 2}


def compute(obs, prescription, quality):
    """四个分量的奖励向量。分量各自的意义写清楚，不合成一个数。"""
    return {
        # 延迟：节律越快，响应越及时，但太快就是空转。
        "latency": round(1.0 - prescription["interval_seconds"] / 120.0, 2),
        # 成本：负荷越轻越省，但轻到不干活就是偷懒（见 guardrails）。
        "cost": round(1.0 - LOAD_RANK[prescription["load"]] / 2.0, 2),
        # 质量：抽查分，没有打分就是不知道，不许当成满分。
        "quality": quality,
        # 欲望：三条欲望离设定点越近越好。
        "drives": round(
            (obs["survival"] + obs["curiosity"] + obs["connection"]) / 3.0, 2
        ),
    }


def guardrails(obs, prescription, quality):
    """硬护栏：不过就改处方，改了的理由写进处方里。"""
    fixed = []
    if obs["inbox"] > 0 and prescription["interval_seconds"] > 10:
        prescription["interval_seconds"] = 10
        fixed.append("护栏：收件箱有事，节律不许慢，已改成 10 秒")
    if obs["needs"] and LOAD_RANK[prescription["load"]] < 1:
        prescription["load"] = "normal"
        fixed.append("护栏：有需求挂着，负荷不许轻，已改成正常")
    if quality is not None and quality < 0.5 and LOAD_RANK[prescription["load"]] > 1:
        prescription["load"] = "normal"
        fixed.append("护栏：质量分低于 0.5，负荷不许重，已改成正常")
    if (
        obs["free_used_pct"] is not None
        and obs["free_used_pct"] >= 90
        and LOAD_RANK[prescription["load"]] > 1
    ):
        prescription["load"] = "normal"
        fixed.append("护栏：免费额度用了 90%，负荷不许重，已改成正常")
    return fixed


def gaming_flags(history):
    """骗人检测：连续 3 拍负荷都是轻、同时需求一直挂着，就是疑似偷懒。"""
    flags = []
    if len(history) >= 3:
        last3 = history[-3:]
        if all(LOAD_RANK[p["load"]] == 0 for p in last3) and all(
            p.get("observed", {}).get("needs") for p in last3
        ):
            flags.append("疑似偷懒：连续 3 拍负荷轻、需求一直挂着")
    return flags
