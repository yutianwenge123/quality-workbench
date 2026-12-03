"""统计推断：置信区间、两比例检验、贡献度分解。

这个模块存在的唯一理由：让「良率降了 3.2 个百分点」这种话变成
「降了 3.2 个百分点，95% 置信区间 [1.1, 5.3]，p=0.004，样本 1200/1150」
——没有显著性的结论在车间里被信一次，第二次就没人看了。
"""
from __future__ import annotations

import math

Z95 = 1.959963984540054

# 小样本兜底：低于这个样本量只报区间，不算显著性，不给「异常」结论
MIN_SAMPLE = 30


def wilson_interval(successes: int, total: int, z: float = Z95) -> tuple[float, float]:
    """Wilson 得分区间。比正态近似稳，n 小或比例接近 0/1 时不会算出负数。"""
    if total <= 0:
        return (0.0, 1.0)
    p = successes / total
    denom = 1 + z * z / total
    center = (p + z * z / (2 * total)) / denom
    margin = z * math.sqrt(p * (1 - p) / total + z * z / (4 * total * total)) / denom
    return (max(0.0, center - margin), min(1.0, center + margin))


def _normal_cdf(x: float) -> float:
    return 0.5 * (1 + math.erf(x / math.sqrt(2)))


def two_proportion_test(k1: int, n1: int, k2: int, n2: int) -> dict:
    """两比例 z 检验（pooled）。k=通过数，n=检验数；1=本期，2=对比期。

    返回 diff_pp（本期 - 对比期，百分点）、z、p_value、significant、power_note。
    """
    if n1 <= 0 or n2 <= 0:
        return {"diff_pp": None, "z": None, "p_value": None, "significant": False,
                "comparable": False, "note": "有一侧没有样本，无法比较"}
    p1, p2 = k1 / n1, k2 / n2
    pooled = (k1 + k2) / (n1 + n2)
    se = math.sqrt(pooled * (1 - pooled) * (1 / n1 + 1 / n2))
    diff_pp = (p1 - p2) * 100
    if se <= 0:
        return {"diff_pp": round(diff_pp, 2), "z": 0.0, "p_value": 1.0, "significant": False,
                "comparable": True, "note": "两侧完全一致，无变异"}
    z = (p1 - p2) / se
    p_value = 2 * (1 - _normal_cdf(abs(z)))
    comparable = min(n1, n2) >= MIN_SAMPLE
    note = ""
    if not comparable:
        note = f"样本偏少（{min(n1, n2)} 件），只报差值、不判断是否变差"
    elif not (p_value < 0.05):
        note = f"目前看不出真实差异（{p_value:.3f}），这次的高低可能只是波动"
    return {"diff_pp": round(diff_pp, 2), "z": round(z, 3), "p_value": round(p_value, 4),
            "significant": bool(comparable and p_value < 0.05), "comparable": comparable, "note": note}


def contribution_split(groups: list[dict]) -> dict:
    """Shift-share 分解：整体良率变化 = 各项「比率效应」+ 各项「结构效应」。

    groups 每项需含 group_value / inspected / passed / previous_inspected / previous_passed。
    比率效应 = 本期占比 × 良率变化；结构效应 = 占比变化 ×（上期良率 - 上期整体良率）。

    新出现 / 消失的分组单独处理：上期没有这台设备时，乘以「上期良率为空」会把贡献度
    算成 0，导致「新增一台低良率设备」在拖累排序里彻底消失。这里用反事实口径：
    按上期整体水平当作它的上期基准，算它把整体拉低了多少，并打 new_group 标记，
    让界面能说清「这条贡献是新增分组带来的，不是原有分组恶化」。
    """
    n_cur = sum(g["inspected"] for g in groups)
    n_prev = sum(g["previous_inspected"] for g in groups)
    k_cur = sum(g["passed"] for g in groups)
    k_prev = sum(g["previous_passed"] for g in groups)
    if n_cur <= 0 or n_prev <= 0:
        return {"overall_delta_pp": None, "items": [], "note": "有一期没有样本"}
    y_cur = k_cur / n_cur
    y_prev = k_prev / n_prev
    items = []
    for g in groups:
        share_cur = g["inspected"] / n_cur
        share_prev = g["previous_inspected"] / n_prev
        y_c = g["passed"] / g["inspected"] if g["inspected"] else None
        y_p = g["previous_passed"] / g["previous_inspected"] if g["previous_inspected"] else None
        new_group = y_c is not None and y_p is None
        gone_group = y_c is None and y_p is not None
        if new_group:
            # 反事实：假设上期它已经存在且与整体同水平 → 整体被它稀释/抬高的部分
            rate_effect = share_cur * (y_c - y_prev) * 100
            mix_effect = 0.0
        elif gone_group:
            # 反事实：它本期消失后，整体少掉的那份「偏离整体」的部分
            rate_effect = -share_prev * (y_p - y_prev) * 100
            mix_effect = 0.0
        elif y_c is None or y_p is None:
            rate_effect = mix_effect = 0.0
        else:
            rate_effect = share_cur * (y_c - y_p) * 100
            mix_effect = (share_cur - share_prev) * (y_p - y_prev) * 100
        items.append({"group_value": g["group_value"],
                      "rate_effect_pp": round(rate_effect, 3),
                      "mix_effect_pp": round(mix_effect, 3),
                      "contribution_pp": round(rate_effect + mix_effect, 3),
                      "new_group": new_group, "gone_group": gone_group})
    items.sort(key=lambda item: item["contribution_pp"])
    return {"overall_delta_pp": round((y_cur - y_prev) * 100, 3), "items": items,
            "note": "贡献度为负表示该维度把整体良率往下拖，绝对值越大影响越大；"
                    "新出现/消失的分组按反事实口径估算并单独标记"}


def benjamini_hochberg(p_values: list[float | None], q: float = 0.1) -> dict:
    """Benjamini-Hochberg FDR 校正。

    雷达一次会对「每个产品 × 每道工序 × 每台设备 × 每个班次」各做一次检验，
    α=0.05 时 20 次检验平均凭空冒出 1 条「显著下降」——车间看三次假的，
    第四次真的就不看了。这里把本轮所有 p 值统一校正，用 q 值代替 p 值判定，
    并把「原 p 值显著、校正后不显著」的信号降级成观察项。
    """
    valid = [(index, float(p)) for index, p in enumerate(p_values) if p is not None]
    q_values: list[float | None] = [None] * len(p_values)
    if not valid:
        return {"q_values": q_values, "significant": [False] * len(p_values),
                "tested": 0, "q": q, "note": "本轮没有可校正的检验"}
    ordered = sorted(valid, key=lambda pair: pair[1])
    total = len(ordered)
    running = 1.0
    flags = {index: False for index, _ in ordered}
    for rank in range(total, 0, -1):
        index, p = ordered[rank - 1]
        running = min(running, p * total / rank)
        q_values[index] = round(running, 4)
        flags[index] = running <= q
    significant = [flags.get(index, False) for index in range(len(p_values))]
    return {"q_values": q_values, "significant": significant,
            "tested": total, "q": q,
            "note": f"本轮共比较了 {total} 项。查得越多，越容易碰巧看到「下降」，"
                    f"所以统一按误报率 {q:.0%} 复查了一遍，只有复查仍成立的才算异常。"}
