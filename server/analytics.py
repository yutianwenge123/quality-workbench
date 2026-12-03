"""确定性分析引擎：驾驶舱概览、SPC 控制图、缺陷帕累托、质量雷达、质量日报。

设计原则：
1. 全部用 SQL + 固定规则计算，不依赖模型，结论可复现、可审计；
2. 不假设产品/工序/设备只有两个，维度全部来自快照里的实际取值；
3. 输出的每一条结论都带「证据数字」和「下一步动作」，而不是一句模糊的「质量下降」。
"""
from __future__ import annotations

from datetime import date, timedelta

from quality_agent.db import read_connection

from .stats import (MIN_SAMPLE, benjamini_hochberg, contribution_split,
                    two_proportion_test, wilson_interval)

SEVERITY_ORDER = {"high": 0, "medium": 1, "low": 2}
SEVERITY_LABEL = {"high": "高", "medium": "中", "low": "低"}


def _columns(conn) -> set[str]:
    return {row[1] for row in conn.execute("PRAGMA table_info(inspection_events)").fetchall()}


def _dim(conn, column: str) -> str:
    """旧快照可能没有 defect_code / shift 列：退化为常量表达式，保证查询永远可用。"""
    return column if column in _columns(conn) else "''"


def _pct(part: int, whole: int) -> float | None:
    return part / whole if whole else None


def totals_multi(conn, products, start, end):
    """多产品合计。供「跨产品信号」复用同一套口径，而不是另写一条 SQL。

    以前闭环里那段跨产品代码没有 attempt=1 过滤、右端还是闭区间，
    和全系统其他地方的 FPY 不是同一个数——基线偏高，改善永远判不出来。
    """
    inspected = passed = 0
    for product in products or []:
        row = _totals(conn, product, start, end)
        inspected += row["inspected"]
        passed += row["passed"]
    return {"inspected": inspected, "passed": passed, "fpy": _pct(passed, inspected)}


def _delta_pp(current, previous):
    if current is None or previous is None:
        return None
    return round((current - previous) * 100, 2)


def p_text(p_value) -> str:
    """给车间看的 p 值写法：不写 0.0000，也不让一长串小数占满一句话。

    p<0.001 表示「这种差距基本不可能是抽样碰巧」，是读者唯一需要懂的结论；
    具体数值留在接口里，供需要复核的人查。
    """
    if p_value is None:
        return ""
    if p_value < 0.001:
        return "p<0.001"
    return f"p={p_value:.3f}"


def _certainty(p_value) -> str:
    """把统计结论翻成一句人话，避免正文里只剩 p 值。"""
    if p_value is None:
        return ""
    return "差距不是抽样波动造成的" if p_value < 0.05 else "差距还在正常波动范围内"


def _scope_filters(product, start, end, operation=None, equipment=None, attempt=1):
    """统一的取数口径。

    attempt=None 表示「不限检测次数」——复测率需要它。
    以前是在拼好的 SQL 里用 `where.replace('attempt = 1 AND ', '')` 抠条件，
    `_scope_filters` 里条件顺序一改就静默算错，而且不报错。
    """
    filters = ["product_id = ?"]
    params: list = [product]
    if attempt is not None:
        filters.append("attempt = ?")
        params.append(attempt)
    filters += ["event_date >= ?", "event_date < ?"]
    params += [start, end]
    if operation:
        filters.append("operation_id = ?")
        params.append(operation)
    if equipment:
        filters.append("equipment_id = ?")
        params.append(equipment)
    return " AND ".join(filters), params


# ---------------------------------------------------------------- 概览
def _totals(conn, product, start, end):
    where, params = _scope_filters(product, start, end)
    row = conn.execute(
        f"SELECT COUNT(*) AS inspected, SUM(CASE WHEN result='PASS' THEN 1 ELSE 0 END) AS passed,"
        f" COUNT(DISTINCT event_date) AS days, COUNT(DISTINCT unit_id) AS units"
        f" FROM inspection_events WHERE {where}", params).fetchone()
    return {"inspected": row["inspected"], "passed": row["passed"] or 0,
            "days": row["days"], "units": row["units"],
            "fpy": _pct(row["passed"] or 0, row["inspected"])}


def _rty(conn, product, start, end):
    """滚动直通率（工序口径）：各工序 FPY 连乘。

    这只是近似——它假设每件都流经全部工序、且工序间失败相互独立。
    车间真正要的「有多少件一次做对」见 first_pass_units()，两者并列展示。
    """
    where, params = _scope_filters(product, start, end)
    rows = conn.execute(
        f"SELECT operation_id, COUNT(*) AS inspected, SUM(CASE WHEN result='PASS' THEN 1 ELSE 0 END) AS passed"
        f" FROM inspection_events WHERE {where} GROUP BY operation_id ORDER BY operation_id", params).fetchall()
    value, detail = 1.0, []
    for row in rows:
        if not row["inspected"]:
            continue
        fpy = row["passed"] / row["inspected"]
        value *= fpy
        detail.append({"operation_id": row["operation_id"], "fpy": round(fpy, 6), "inspected": row["inspected"]})
    return (value if detail else None), detail


def _unit_rows(conn, product, start, end):
    """按单件聚合首次检测结果：一件在它经过的所有工序上首检是否全通过。

    数据模型本来就支持（unit_id 贯穿工序），所以「一次做对」可以精确算，
    不必用各工序 FPY 连乘去近似——连乘在工序间失败相关时会系统性偏低。
    """
    where, params = _scope_filters(product, start, end)
    return conn.execute(
        f"SELECT unit_id, COUNT(*) AS operations,"
        f" SUM(CASE WHEN result='FAIL' THEN 1 ELSE 0 END) AS failed_operations"
        f" FROM inspection_events WHERE {where} GROUP BY unit_id", params).fetchall()


def first_pass_units(conn, product, start, end):
    """件级首轮直通（精确口径）+ 返修救回率。

    投产件数 = 至少有一次首次检测的单件数；
    一次做对 = 该件在它经过的所有工序上首检全部 PASS。
    返修救回 = 有复测记录且复测最终 PASS 的件数 / 投产件数。
    """
    rows = _unit_rows(conn, product, start, end)
    units = len(rows)
    good = sum(1 for row in rows if not (row["failed_operations"] or 0))
    with_ops = sum(1 for row in rows if (row["operations"] or 0) > 1)
    recovered = conn.execute(
        "SELECT COUNT(DISTINCT r.unit_id) AS recovered FROM inspection_events r"
        " JOIN inspection_events f ON f.unit_id = r.unit_id AND f.operation_id = r.operation_id"
        " WHERE r.attempt > 1 AND r.result = 'PASS' AND f.attempt = 1 AND f.result = 'FAIL'"
        " AND f.product_id = ? AND f.event_date >= ? AND f.event_date < ?",
        (product, start, end)).fetchone()
    recovered_n = (recovered["recovered"] if recovered else 0) or 0
    return {"units": units, "first_pass_units": good,
            "rty": (good / units) if units else None,
            "recovered_units": recovered_n,
            "recovery_rate": (recovered_n / units) if units else None,
            "multi_operation_units": with_ops,
            "note": "件级口径：同一单件在所有经过工序上首检均合格才算一次做对"}


def escape_analysis(conn, product, start, end):
    """逃逸 / 漏判分析：不良到底是在哪道工序漏过去、又是在哪道工序被发现的。

    - 逃逸（escape）：前道判合格、后道判不合格 → 前道漏检或该不良由后道产生；
    - 漏判（miss）：前道判不合格、后道判合格 → 后道放行了本该拦截的件。
    只用 unit_id 跨工序追踪，不需要任何新数据。
    """
    operations = [row[0] for row in conn.execute(
        "SELECT DISTINCT operation_id FROM inspection_events WHERE product_id=?"
        " AND attempt=1 AND event_date>=? AND event_date<? ORDER BY operation_id", (product, start, end)).fetchall()]
    rows = conn.execute(
        "SELECT unit_id, operation_id, result FROM inspection_events"
        " WHERE product_id=? AND attempt=1 AND event_date>=? AND event_date<?", (product, start, end)).fetchall()
    matrix: dict[str, dict[str, str]] = {}
    for row in rows:
        matrix.setdefault(row["unit_id"], {})[row["operation_id"]] = row["result"]
    pairs = []
    for index in range(len(operations) - 1):
        upstream, downstream = operations[index], operations[index + 1]
        through = escaped = missed = 0
        for unit in matrix.values():
            up, down = unit.get(upstream), unit.get(downstream)
            if up is None or down is None:
                continue
            through += 1
            if up == "PASS" and down == "FAIL":
                escaped += 1
            elif up == "FAIL" and down == "PASS":
                missed += 1
        pairs.append({
            "from": upstream, "to": downstream, "throughput": through,
            "escaped": escaped, "escaped_rate": _pct(escaped, through),
            "missed": missed, "missed_rate": _pct(missed, through),
        })
    detected = conn.execute(
        "SELECT operation_id, COUNT(*) AS failures FROM inspection_events"
        " WHERE product_id=? AND attempt=1 AND result='FAIL' AND event_date>=? AND event_date<?"
        " GROUP BY operation_id ORDER BY operation_id", (product, start, end)).fetchall()
    total_escaped = sum(pair["escaped"] for pair in pairs)
    total_missed = sum(pair["missed"] for pair in pairs)
    return {
        "operations": operations,
        "pairs": pairs,
        "detected": [{"operation_id": row["operation_id"], "failures": row["failures"]} for row in detected],
        "total_escaped": total_escaped, "total_missed": total_missed,
        "note": ("按工序编码顺序推断流程顺序；只在同一单件同时经过相邻两道工序时才计入。"
                 "逃逸=前道判合格、后道判不合格；漏判=前道判不合格、后道判合格。"),
    }


def _retest_rate(conn, product, start, end):
    """复测占比 = 有复测记录的件数 / 首检件数。

    分子按单件去重（一件复测三次仍算一件），否则「复测占比」会出现 130% 这种
    在车间没法解释的数字。分母口径与 FPY 完全一致。
    """
    where, params = _scope_filters(product, start, end, attempt=1)
    first_row = conn.execute(
        f"SELECT COUNT(DISTINCT unit_id) AS units FROM inspection_events WHERE {where}", params).fetchone()
    where_any, params_any = _scope_filters(product, start, end, attempt=None)
    retest_row = conn.execute(
        f"SELECT COUNT(DISTINCT unit_id) AS units, COUNT(*) AS rows FROM inspection_events"
        f" WHERE {where_any} AND attempt > 1", params_any).fetchone()
    first_n = first_row["units"] or 0
    retest_units = retest_row["units"] or 0
    return _pct(retest_units, first_n), (retest_row["rows"] or 0)


def daily_series(conn, product, start, end, operation=None, equipment=None):
    where, params = _scope_filters(product, start, end, operation, equipment)
    rows = conn.execute(
        f"SELECT event_date, COUNT(*) AS inspected, SUM(CASE WHEN result='PASS' THEN 1 ELSE 0 END) AS passed"
        f" FROM inspection_events WHERE {where} GROUP BY event_date ORDER BY event_date", params).fetchall()
    return [{"event_date": r["event_date"], "inspected": r["inspected"], "passed": r["passed"] or 0,
             "yield": _pct(r["passed"] or 0, r["inspected"])} for r in rows]


def _group_compare(conn, product, start, end, days, column):
    """两期对比，并给出置信区间、显著性检验与对整体的贡献度。

    只是「差值大」不构成结论：样本 3 件挂 1 件也能算出 -33pp，
    所以这里同时给 Wilson 区间、两比例检验 p 值和 shift-share 贡献度，
    排序也按「对整体的拖累」而不是「差值大小」。
    """
    previous_start = (date.fromisoformat(start) - timedelta(days=days)).isoformat()
    current = {r["group_value"]: r for r in _group_rows(conn, product, start, end, column)}
    previous = {r["group_value"]: r for r in _group_rows(conn, product, previous_start, start, column)}
    rows = []
    for key in sorted(current.keys() | previous.keys()):
        cur = current.get(key, {"inspected": 0, "passed": 0})
        prev = previous.get(key, {"inspected": 0, "passed": 0})
        rows.append({"group_value": key, "inspected": cur["inspected"], "passed": cur["passed"],
                     "previous_inspected": prev["inspected"], "previous_passed": prev["passed"]})
    split = contribution_split(rows)
    contrib = {item["group_value"]: item for item in split["items"]}
    out = []
    for row in rows:
        cur_y = _pct(row["passed"], row["inspected"])
        prev_y = _pct(row["previous_passed"], row["previous_inspected"])
        test = two_proportion_test(row["passed"], row["inspected"],
                                   row["previous_passed"], row["previous_inspected"])
        low, high = wilson_interval(row["passed"], row["inspected"])
        part = contrib.get(row["group_value"], {})
        out.append({
            "group_value": row["group_value"],
            "inspected": row["inspected"], "passed": row["passed"], "yield": cur_y,
            "previous_inspected": row["previous_inspected"], "previous_yield": prev_y,
            "delta_pp": _delta_pp(cur_y, prev_y),
            "ci_low": round(low, 4) if row["inspected"] else None,
            "ci_high": round(high, 4) if row["inspected"] else None,
            "p_value": test["p_value"], "significant": test["significant"],
            "comparable": test["comparable"], "sample_note": test["note"],
            "contribution_pp": part.get("contribution_pp", 0.0),
            "rate_effect_pp": part.get("rate_effect_pp", 0.0),
            "mix_effect_pp": part.get("mix_effect_pp", 0.0),
            "new_group": part.get("new_group", False),
            "gone_group": part.get("gone_group", False),
        })
    out.sort(key=lambda item: item["contribution_pp"])
    return out


def _group_rows(conn, product, start, end, column):
    where, params = _scope_filters(product, start, end)
    if column in ("shift", "defect_code"):
        where += f" AND COALESCE({column}, '') <> ''"
    rows = conn.execute(
        f"SELECT {column} AS group_value, COUNT(*) AS inspected,"
        f" SUM(CASE WHEN result='PASS' THEN 1 ELSE 0 END) AS passed"
        f" FROM inspection_events WHERE {where} GROUP BY {column} ORDER BY {column}", params).fetchall()
    return [{"group_value": r["group_value"], "inspected": r["inspected"], "passed": r["passed"] or 0} for r in rows]


# ---------------------------------------------------------------- 缺陷帕累托
def pareto(conn, product, start, end, operation=None, equipment=None):
    where, params = _scope_filters(product, start, end, operation, equipment)
    where += " AND result = 'FAIL'"
    defect = _dim(conn, "defect_code")
    rows = conn.execute(
        f"SELECT {defect} AS defect_code, COUNT(*) AS failures FROM inspection_events"
        f" WHERE {where} GROUP BY {defect} ORDER BY failures DESC", params).fetchall()
    total = sum(r["failures"] for r in rows)
    items, cumulative = [], 0
    for row in rows:
        cumulative += row["failures"]
        items.append({"defect": row["defect_code"] or "未分类", "failures": row["failures"],
                      "share": _pct(row["failures"], total) or 0,
                      "cumulative_share": _pct(cumulative, total) or 0})
    return {"total_failures": total, "items": items,
            "top3_share": sum(i["share"] for i in items[:3]),
            "uncategorized": next((i["failures"] for i in items if i["defect"] == "未分类"), 0)}


# ---------------------------------------------------------------- SPC（p 图）
def spc(conn, product, start, end, operation=None, equipment=None):
    """不合格品率 p 控制图：3σ 控制限 + 常用判异规则。

    三个统计细节：
    1. 中心线用「中位数 p」起步、剔除越界点后重算一次（稳健估计），
       否则后半段真恶化时 pbar 被自己抬高、控制限变宽，越坏越看不见；
    2. 判异在标准化 z 上做，n 变化大时不会因为波动放大而假触发；
    3. 样本不足的点不参与任何规则计数（规则 2、3 一致对待）。
    """
    series = daily_series(conn, product, start, end, operation, equipment)
    usable = [p for p in series if p["inspected"] >= 10]
    if not usable:
        return {"points": [], "center": None, "violations": [], "note": "样本不足，无法建立控制限",
                "center_source": "insufficient"}
    rates = sorted((p["inspected"] - p["passed"]) / p["inspected"] for p in usable)
    median_p = rates[len(rates) // 2]
    # 第一轮：用中位数建限，剔除越界点
    kept = []
    for point in usable:
        n = point["inspected"]
        rate = (n - point["passed"]) / n
        sigma = (max(median_p, 1e-9) * (1 - median_p) / n) ** 0.5
        if sigma and abs(rate - median_p) / sigma <= 3:
            kept.append(point)
    base = kept or usable
    total_n = sum(p["inspected"] for p in base)
    total_fail = sum(p["inspected"] - p["passed"] for p in base)
    pbar = total_fail / total_n
    points, violations = [], []
    for point in series:
        n = point["inspected"]
        p = 1 - point["yield"] if point["yield"] is not None else None
        if n < 10 or p is None:
            points.append({**point, "p": p, "ucl": None, "lcl": None, "sigma": None,
                           "z": None, "small_sample": True})
            continue
        sigma = (pbar * (1 - pbar) / n) ** 0.5
        ucl = min(1.0, pbar + 3 * sigma)
        lcl = max(0.0, pbar - 3 * sigma)
        z = (p - pbar) / sigma if sigma else 0.0
        points.append({**point, "p": p, "ucl": ucl, "lcl": lcl, "sigma": sigma,
                       "z": round(z, 3), "small_sample": False})
        if p > ucl or p < lcl:
            violations.append({"date": point["event_date"], "rule": "超出 3σ 控制限",
                               "value": p, "limit": ucl if p > ucl else lcl,
                               "direction": "up" if p > ucl else "down"})
    # 规则 2：连续 7 点在中心线同一侧（标准化 z 的符号）
    streak, side = 0, None
    for point in points:
        if point["small_sample"] or point["z"] is None:
            streak, side = 0, None
            continue
        current = "up" if point["z"] > 0 else "down"
        streak = streak + 1 if current == side else 1
        side = current
        if streak == 7:
            violations.append({"date": point["event_date"], "rule": "连续 7 点在中心线同一侧",
                               "value": point["p"], "limit": pbar, "direction": current})
    # 规则 3：连续 6 点持续恶化——小样本日期必须打断计数，否则样本抖动会伪造「持续恶化」
    run = 1
    for index in range(1, len(points)):
        prev, cur = points[index - 1], points[index]
        if prev["small_sample"] or cur["small_sample"] or prev["z"] is None or cur["z"] is None:
            run = 1
            continue
        if cur["z"] > prev["z"]:
            run += 1
            if run == 6:
                violations.append({"date": cur["event_date"], "rule": "连续 6 点持续恶化",
                                   "value": cur["p"], "limit": pbar, "direction": "up"})
        else:
            run = 1
    # 规则 4（Nelson 5）：连续 3 点中有 2 点超 2σ 同侧——对刚起步的漂移更敏感
    for index in range(2, len(points)):
        window = points[index - 2:index + 1]
        if any(point["small_sample"] or point["z"] is None for point in window):
            continue
        for sign, label in ((1, "偏高"), (-1, "偏低")):
            hits = [point for point in window if sign * point["z"] >= 2]
            if len(hits) >= 2:
                violations.append({"date": window[-1]["event_date"], "rule": f"连续 3 点中 2 点超 2σ {label}侧",
                                   "value": window[-1]["p"], "limit": pbar,
                                   "direction": "up" if sign > 0 else "down"})
                break
    return {"points": points, "center": pbar, "violations": violations,
            "center_source": "robust",
            "median_center": round(median_p, 6), "excluded_points": len(usable) - len(base),
            "note": "按每天的不合格率画线：中间那条是平时的正常水平，上下虚线是正常波动范围。"
                    "点跑出虚线外、或连续往同一侧偏，就说明有特殊原因在起作用。"
                    "当天检测少于 10 件的日期波动太大，不参与判断。"}


# ---------------------------------------------------------------- 质量雷达
def _finding(fid, severity, category, title, detail, action, question=None, *,
             product=None, dimension=None, group_value=None,
             tested=False, p_value=None, delta_pp=None, loss=None):
    """一条雷达信号。

    product / dimension / group_value 是结构化元数据：建行动项时直接用它，
    不再从 id 字符串里 split 反推（`defect-uncategorized-A` 会被拆出
    `uncategorized` 当产品名，导致这类行动项永远复验不到数据）。
    loss 是估算金额，用于「按钱排序」而不是只按 p 值排序。
    """
    return {"id": fid, "severity": severity, "severity_label": SEVERITY_LABEL[severity],
            "category": category, "title": title, "detail": detail, "action": action,
            "question": question, "product": product, "dimension": dimension,
            "group_value": group_value, "tested": tested, "p_value": p_value,
            "delta_pp": delta_pp, "loss": loss}


def radar(dataset, conn, *, days: int = 7, cost: dict | None = None):
    """把「值得人看一眼」的信号集中成一份清单。

    两条纪律：
    1. **多重比较校正**：一次扫描会对每个产品 × 工序 × 设备 × 班次各做一次检验，
       统一走 Benjamini-Hochberg；原 p 值显著但校正后不显著的一律降级成观察项，
       否则每周都会凭空冒出几条假警报，车间看三次假的就不再看了。
    2. **按估算损失排序**：同一个 4pp 降幅，对日产 10 万件的线和日产 200 件的线
       含义完全不同。有成本参数时按「这笔钱值不值得开一次会」排，而不是按 p 值。
    """
    end = date.fromisoformat(dataset["reference_date"])
    start = max(date.fromisoformat(dataset["start_date"]), end - timedelta(days=days))
    start_s, end_s = start.isoformat(), end.isoformat()
    span = (end - start).days
    unit_cost = float((cost or {}).get("unit_cost") or 0) or None
    products = dataset.get("products") or []

    def money(excess_units: float | None):
        if not unit_cost or not excess_units or excess_units <= 0:
            return None
        return round(excess_units * unit_cost, 0)

    candidates: list[dict] = []          # 需要做显著性判定的信号
    plain: list[dict] = []               # 数据质量类信号，不参与校正

    for product in products:
        totals = _totals(conn, product, start_s, end_s)
        if not totals["inspected"]:
            continue
        prev_end = start_s
        prev_start = (start - timedelta(days=span)).isoformat()
        prev = _totals(conn, product, prev_start, prev_end)
        label = _product_label(dataset, product)

        overall_test = two_proportion_test(totals["passed"], totals["inspected"],
                                           prev["passed"], prev["inspected"])
        delta = overall_test["diff_pp"]
        if delta is not None and delta <= -3 and totals["inspected"] >= 100:
            excess = (prev["fpy"] - totals["fpy"]) * totals["inspected"] if prev["fpy"] else None
            candidates.append({"finding": _finding(
                f"fpy-{product}", "high" if delta <= -8 else "medium", "trend",
                f"{label} 一次通过率比上一周期下降 {abs(delta):.1f} 个百分点",
                f"近 {span} 天一次通过率 {totals['fpy']:.1%}，前 {span} 天 {prev['fpy']:.1%}；"
                f"共 {totals['inspected']} 件，{_certainty(overall_test['p_value'])}"
                f"（{p_text(overall_test['p_value'])}）。",
                "先看是哪个工序、哪台设备贡献了这次下降，再决定停线还是加严检验。",
                f"{label} 近 {span} 天一次通过率下降 {abs(delta):.1f} 个百分点，请按工序、设备定位异常。",
                product=product, tested=True, p_value=overall_test["p_value"],
                delta_pp=delta, loss=money(excess)), "p": overall_test["p_value"]})

        # 工序层面下降
        for row in _group_compare(conn, product, start_s, end_s, span, "operation_id"):
            if row["delta_pp"] is not None and row["delta_pp"] <= -4:
                excess = ((row["previous_yield"] or 0) - (row["yield"] or 0)) * row["inspected"]
                candidates.append({"finding": _finding(
                    f"op-{product}-{row['group_value']}", "high" if row["delta_pp"] <= -10 else "medium", "trend",
                    f"{label} / {row['group_value']} 工序比上一周期下降 {abs(row['delta_pp']):.1f} 个百分点",
                    f"本期 {row['yield']:.1%}（{row['inspected']} 件，可信范围 "
                    f"{row['ci_low']:.1%}~{row['ci_high']:.1%}），前期 {row['previous_yield']:.1%}；"
                    f"对整体一次通过率的影响 {row['contribution_pp']:+.2f} 个百分点，"
                    f"{_certainty(row['p_value'])}（{p_text(row['p_value'])}）。",
                    "对该工序做设备对比，确认是单台设备还是全工序问题。",
                    f"{label} 的 {row['group_value']} 工序一次通过率下降，请继续定位设备。",
                    product=product, dimension="operation_id", group_value=row["group_value"],
                    tested=True, p_value=row["p_value"], delta_pp=row["delta_pp"],
                    loss=money(excess)), "p": row["p_value"]})

        # 设备离群（与「同产品其余设备」做两比例检验，而不是只看差值大小）
        equipment_rows = [r for r in _group_rows(conn, product, start_s, end_s, "equipment_id")
                          if r["inspected"] >= 30]
        if len(equipment_rows) >= 2:
            worst = min(equipment_rows, key=lambda r: r["passed"] / r["inspected"])
            rest_n = sum(r["inspected"] for r in equipment_rows) - worst["inspected"]
            rest_k = sum(r["passed"] for r in equipment_rows) - worst["passed"]
            worst_y = worst["passed"] / worst["inspected"]
            gap = ((rest_k / rest_n) - worst_y) * 100 if rest_n else 0
            test = two_proportion_test(worst["passed"], worst["inspected"], rest_k, rest_n)
            if gap >= 4 and test["comparable"]:
                low, high = wilson_interval(worst["passed"], worst["inspected"])
                # 标题不能比结论更肯定：p 值没过线时只说「偏低」，别写「明显低于」
                certain = test["p_value"] is not None and test["p_value"] < 0.05
                candidates.append({"finding": _finding(
                    f"eq-{product}-{worst['group_value']}", "high" if gap >= 10 and certain else "medium", "bias",
                    (f"{label} / {worst['group_value']} 设备明显低于同产品其他设备" if certain
                     else f"{label} / {worst['group_value']} 设备低于同产品其他设备，还需再观察"),
                    f"该设备一次通过率 {worst_y:.1%}（可信范围 {low:.1%}~{high:.1%}），"
                    f"同产品其余设备合计 {rest_k / rest_n:.1%}，低了 {gap:.1f} 个百分点；"
                    f"这台设备共 {worst['inspected']} 件，{_certainty(test['p_value'])}"
                    f"（{p_text(test['p_value'])}）。",
                    "核查设备校准状态、换型记录与当班操作，必要时与相邻设备做同批次对比。",
                    f"{label} 的 {worst['group_value']} 设备一次通过率偏低，请分析该设备的批次分布。",
                    product=product, dimension="equipment_id", group_value=worst["group_value"],
                    tested=True, p_value=test["p_value"], delta_pp=-round(gap, 2),
                    loss=money((rest_k / rest_n - worst_y) * worst["inspected"])), "p": test["p_value"]})

        # 班次差异
        shift_rows = [r for r in _group_rows(conn, product, start_s, end_s, "shift") if r["inspected"] >= 30]
        if len(shift_rows) >= 2:
            best = max(shift_rows, key=lambda r: r["passed"] / r["inspected"])
            worst = min(shift_rows, key=lambda r: r["passed"] / r["inspected"])
            best_y = best["passed"] / best["inspected"]
            worst_y = worst["passed"] / worst["inspected"]
            gap = (best_y - worst_y) * 100
            test = two_proportion_test(worst["passed"], worst["inspected"],
                                       best["passed"], best["inspected"])
            if gap >= 5 and test["comparable"]:
                candidates.append({"finding": _finding(
                    f"shift-{product}-{worst['group_value']}", "medium", "bias",
                    f"{label} 两个班次的一次通过率相差 {gap:.1f} 个百分点",
                    f"{worst['group_value']} {worst_y:.1%}，{best['group_value']} {best_y:.1%}，"
                    f"相差 {gap:.1f} 个百分点；{_certainty(test['p_value'])}"
                    f"（{p_text(test['p_value'])}）。",
                    "对比两个班次的交接记录、人员技能等级与设备点检表；"
                    "若差异只在夜班出现，也要排查判定标准是否一致。",
                    f"{label} 各班组一次通过率有差异，请按班次对比并给出改进建议。",
                    product=product, dimension="shift", group_value=worst["group_value"],
                    tested=True, p_value=test["p_value"], delta_pp=-round(gap, 2),
                    loss=money((best_y - worst_y) * worst["inspected"])), "p": test["p_value"]})

        # 缺陷集中度
        defect = pareto(conn, product, start_s, end_s)
        if defect["items"] and defect["total_failures"] >= 20:
            top = defect["items"][0]
            # 缺陷全都没填代码时，帕累托没有信息量，交给下面的「未填缺陷类型」信号处理
            if top["defect"] != "未分类" and top["share"] >= 0.4:
                plain.append(_finding(
                    f"defect-{product}", "medium", "defect",
                    f"{label} 缺陷集中在「{top['defect']}」",
                    f"占全部不良 {top['share']:.0%}（{top['failures']}/{defect['total_failures']}），"
                    f"前三类累计 {defect['top3_share']:.0%}。",
                    "对头号缺陷做专项 5Why/8D，通常比全面加严检验更省成本。",
                    f"{label} 近 {span} 天「{top['defect']}」缺陷占比最高，请分析其分布与可能原因。",
                    product=product, dimension="defect_code", group_value=top["defect"]))
        if defect["uncategorized"] and defect["total_failures"] and defect["uncategorized"] / defect["total_failures"] >= 0.5:
            plain.append(_finding(
                f"defect-uncategorized-{product}", "low", "data",
                f"{label} 超过一半不良未填缺陷类型",
                f"{defect['uncategorized']}/{defect['total_failures']} 条不良记录没有填缺陷类型，"
                f"缺陷帕累托图就没法用。",
                "在检测工位补录缺陷类型；导入台账时把「缺陷类型」这一列填上即可。",
                None, product=product))

        rate, retests = _retest_rate(conn, product, start_s, end_s)
        if rate is not None and rate >= 0.2 and retests >= 20:
            plain.append(_finding(
                f"retest-{product}", "medium", "data",
                f"{label} 复测占比 {rate:.0%}",
                f"近 {span} 天复测 {retests} 条，相当于首次检测的 {rate:.0%}。",
                "复测高通常意味着返工量大或判定标准反复，先确认返工流程与判定口径。",
                None, product=product))

    # 数据面：缺口
    series = []
    for product in products:
        series += daily_series(conn, product, start_s, end_s)
    by_day: dict[str, int] = {}
    for point in series:
        by_day[point["event_date"]] = by_day.get(point["event_date"], 0) + point["inspected"]
    missing = [(start + timedelta(days=i)).isoformat() for i in range(span)
               if (start + timedelta(days=i)).isoformat() not in by_day]
    if missing:
        plain.append(_finding(
            "data-gap", "low", "data", f"近 {span} 天有 {len(missing)} 天没有检测记录",
            f"缺失日期如 {missing[0]}；如果是停线属正常，如果是漏采会直接影响趋势判断。",
            "到数据中心确认是停线还是数据未上传。", None))

    # ---- 多重比较校正 ----
    corrected = benjamini_hochberg([c["p"] for c in candidates], q=0.1)
    findings: list[dict] = []
    demoted = 0
    for index, candidate in enumerate(candidates):
        finding = candidate["finding"]
        q_value = corrected["q_values"][index]
        finding["q_value"] = q_value
        finding["fdr_note"] = ""
        if not corrected["significant"][index]:
            # 原 p 值可能 <0.05，但一轮几十次检验里这很可能是噪声：降级为观察项
            finding["severity"] = "low"
            finding["fdr_note"] = f"复查后判定为正常波动（q={q_value}），列为观察项"
            finding["category"] = "observe"
            demoted += 1
        findings.append(finding)
    findings.extend(plain)
    findings.sort(key=lambda item: (SEVERITY_ORDER[item["severity"]], -(item.get("loss") or 0), item["title"]))
    counts = {level: sum(1 for f in findings if f["severity"] == level) for level in SEVERITY_ORDER}
    estimated_loss = round(sum(f.get("loss") or 0 for f in findings), 0)
    summary = ("近 %d 天没有发现需要立即处理的异常信号。" % span if not findings else
               f"近 {span} 天有 {len(findings)} 条值得看一眼的信号：高 {counts['high']} 条 / 中 {counts['medium']} 条 / 观察 {counts['low']} 条。")
    if demoted:
        summary += f"（另有 {demoted} 条初筛异常，复查后判定是正常波动，已列为观察。）"
    return {"dataset_id": dataset["id"], "window": {"start_date": start_s, "end_date_exclusive": end_s},
            "findings": findings, "counts": counts, "summary": summary,
            "fdr": {"tested": corrected["tested"], "q": corrected["q"], "demoted": demoted,
                    "note": corrected["note"]},
            "estimated_loss": estimated_loss or None, "currency": "CNY",
            "note": "雷达只提示「哪里值得查」，不替你下结论；每条信号都能追到原始数字。"
                    "系统一次会查很多项，已按「查得多必然撞见巧合」的规律做过复查，"
                    "剩下的才是真正需要人去现场确认的。"}


def _product_label(dataset, product):
    """映射里可能已经写成「产品 A」，避免拼成「产品 产品 A」。"""
    name = (((dataset.get("mapping") or {}).get("products") or {}).get(product) or "").strip()
    if not name or name == product:
        return f"产品 {product}"
    return name if name.startswith("产品") else f"产品 {name}"


# ---------------------------------------------------------------- 驾驶舱
def quality_config(dataset) -> dict:
    """数据集级质量参数：目标值 + 成本参数（都可选，缺省不影响任何既有功能）。"""
    config = (dataset or {}).get("config") or {}
    targets = config.get("targets") or {}
    cost = config.get("cost") or {}
    return {"targets": {key: value for key, value in targets.items() if value is not None},
            "cost": {"unit_cost": cost.get("unit_cost"), "rework_cost": cost.get("rework_cost"),
                     "currency": cost.get("currency") or "CNY"}}


def copq(dataset, conn, *, days: int = 14):
    """质量成本（COPQ）估算：把「良率掉了几个点」翻译成钱。

    只做内部失效里最容易从现有数据算出来的两块：
    - 报废：首检不合格件 × 单件成本；
    - 返工：复测记录（返修后重检）× 单件返工成本。
    参数缺失时明确返回「未配置」，不猜数。
    """
    config = quality_config(dataset)
    unit_cost, rework_cost = config["cost"]["unit_cost"], config["cost"]["rework_cost"]
    end = date.fromisoformat(dataset["reference_date"])
    start = max(date.fromisoformat(dataset["start_date"]), end - timedelta(days=days))
    start_s, end_s = start.isoformat(), end.isoformat()
    span = max(1, (end - start).days)
    prev_start = (start - timedelta(days=span)).isoformat()

    items = []
    for product in dataset.get("products") or []:
        totals = _totals(conn, product, start_s, end_s)
        prev = _totals(conn, product, prev_start, start_s)
        rate, retests = _retest_rate(conn, product, start_s, end_s)
        failed_units = totals["inspected"] - totals["passed"]
        prev_failed = max(prev["inspected"] - prev["passed"], 0)
        scrap_cost = failed_units * unit_cost if unit_cost else None
        rework_cost_total = retests * rework_cost if rework_cost else None
        baseline_cost = prev_failed * unit_cost if (unit_cost and prev["inspected"]) else None
        items.append({
            "product_id": product, "label": _product_label(dataset, product),
            "failed_units": failed_units, "retests": retests,
            "scrap_cost": scrap_cost, "rework_cost": rework_cost_total,
            "total": ((scrap_cost or 0) + (rework_cost_total or 0)) if (scrap_cost or rework_cost_total) else None,
            "baseline_total": baseline_cost,
            "excess_cost": (scrap_cost - baseline_cost) if (scrap_cost is not None and baseline_cost is not None) else None,
        })
    defined = [item for item in items if item["total"] is not None]
    return {"dataset_id": dataset["id"], "window": {"start_date": start_s, "end_date_exclusive": end_s},
            "currency": config["cost"]["currency"],
            "configured": bool(unit_cost or rework_cost),
            "items": items,
            "total": round(sum(item["total"] for item in defined), 2) if defined else None,
            "excess_total": round(sum(item["excess_cost"] or 0 for item in items), 2) if defined else None,
            "note": "只算能从检测记录直接推出来的两笔钱：报废和返工。"
                    "停线、客诉、退货、检验人工这些没有可靠数据，就不估，避免把数字做大。"}


def dashboard(dataset, conn, *, days: int = 14):
    end = date.fromisoformat(dataset["reference_date"])
    start = max(date.fromisoformat(dataset["start_date"]), end - timedelta(days=days))
    start_s, end_s = start.isoformat(), end.isoformat()
    span = max(1, (end - start).days)
    prev_start = (start - timedelta(days=span)).isoformat()
    config = quality_config(dataset)

    products = []
    for product in dataset.get("products") or []:
        totals = _totals(conn, product, start_s, end_s)
        prev = _totals(conn, product, prev_start, start_s)
        rty, rty_detail = _rty(conn, product, start_s, end_s)
        exact = first_pass_units(conn, product, start_s, end_s)
        rate, retests = _retest_rate(conn, product, start_s, end_s)
        products.append({
            "product_id": product, "label": _product_label(dataset, product),
            "inspected": totals["inspected"], "passed": totals["passed"],
            "fpy": totals["fpy"], "previous_fpy": prev["fpy"],
            "delta_pp": _delta_pp(totals["fpy"], prev["fpy"]),
            "significance": two_proportion_test(totals["passed"], totals["inspected"],
                                                prev["passed"], prev["inspected"]),
            "ci": [round(v, 4) for v in wilson_interval(totals["passed"], totals["inspected"])],
            "fail_rate": None if totals["fpy"] is None else 1 - totals["fpy"],
            # 双口径：rty 是工序连乘（近似，用于分解），rty_unit 是件级首轮直通（精确）
            "rty": rty, "rty_operations": rty_detail,
            "rty_unit": exact["rty"], "first_pass_units": exact["first_pass_units"],
            "units": totals["units"],
            "recovered_units": exact["recovered_units"], "recovery_rate": exact["recovery_rate"],
            "multi_operation_units": exact["multi_operation_units"],
            "retest_rate": rate, "retest_count": retests,
            "days": totals["days"],
            "defects": pareto(conn, product, start_s, end_s)["items"][:6],
            "operations": _group_compare(conn, product, start_s, end_s, span, "operation_id"),
            "equipment": sorted(_group_compare(conn, product, start_s, end_s, span, "equipment_id"),
                                key=lambda r: (r["yield"] if r["yield"] is not None else 1)),
            "shifts": _group_compare(conn, product, start_s, end_s, span, "shift"),
            "escape": escape_analysis(conn, product, start_s, end_s),
            "trend": daily_series(conn, product, start_s, end_s),
            "spc": spc(conn, product, start_s, end_s),
            "target": (config["targets"] or {}).get(product),
        })
        # 归因：按「对整体良率的拖累」排序，取负贡献前三
        products[-1]["attribution"] = [
            {"group_value": row["group_value"], "contribution_pp": row["contribution_pp"],
             "rate_effect_pp": row["rate_effect_pp"], "mix_effect_pp": row["mix_effect_pp"],
             "delta_pp": row["delta_pp"], "significant": row["significant"],
             "new_group": row.get("new_group", False),
             "inspected": row["inspected"], "yield": row["yield"]}
            for row in products[-1]["operations"] if row["contribution_pp"] < 0][:3]
    total_inspected = sum(p["inspected"] for p in products)
    total_passed = sum(p["passed"] for p in products)
    return {"dataset_id": dataset["id"], "dataset_name": dataset["name"], "simulated": dataset["simulated"],
            "window": {"start_date": start_s, "end_date_exclusive": end_s, "days": span},
            "products": products,
            "overall": {"inspected": total_inspected, "passed": total_passed,
                        "fpy": _pct(total_passed, total_inspected)},
            "campaign_target": config["targets"] or {},
            "cost": config["cost"],
            "dimensions": {"products": dataset.get("products") or [],
                           "operations": dataset.get("operations") or [],
                           "equipment": dataset.get("equipment") or [],
                           "defects": dataset.get("defects") or [],
                           "shifts": dataset.get("shifts") or []},
            "has_defect_dimension": bool(dataset.get("defects"))}


def changepoints(conn, product, start, end, *, min_side=3, max_points=3, min_delta_pp=2.0):
    """变点检测：找出「从哪天开始不对劲」。

    环比只能回答「这一周比上周差」，回答不了「10 月 20 号之后开始下滑」。
    做法是对每个候选切点把前后两段各自做两比例检验，取最显著的几个拐点；
    这不是学术意义上的 PELT，但足够稳、足够可解释——而且能给车间一个具体日期。
    """
    series = daily_series(conn, product, start, end)
    usable = [p for p in series if p["inspected"] >= 10]
    if len(usable) < min_side * 2:
        return {"points": [], "note": "可用日期不足，无法定位拐点"}
    found: list[dict] = []
    for index in range(min_side, len(usable) - min_side + 1):
        before = usable[max(0, index - 7):index]
        after = usable[index:index + 7]
        k1 = sum(p["passed"] for p in after)
        n1 = sum(p["inspected"] for p in after)
        k2 = sum(p["passed"] for p in before)
        n2 = sum(p["inspected"] for p in before)
        if not n1 or not n2:
            continue
        test = two_proportion_test(k1, n1, k2, n2)
        if test["diff_pp"] is None or abs(test["diff_pp"]) < min_delta_pp:
            continue
        if not test["significant"]:
            continue
        found.append({"date": usable[index]["event_date"], "before_yield": k2 / n2, "after_yield": k1 / n1,
                      "delta_pp": test["diff_pp"], "p_value": test["p_value"],
                      "before_n": n2, "after_n": n1})
    # 同一段漂移会连续命中多个切点：按 p 值取最优，再剔除彼此相距 <3 天的重复
    found.sort(key=lambda item: item["p_value"] or 1)
    picked: list[dict] = []
    for item in found:
        if all(abs((date.fromisoformat(item["date"]) - date.fromisoformat(other["date"])).days) >= 3
               for other in picked):
            picked.append(item)
        if len(picked) >= max_points:
            break
    picked.sort(key=lambda item: item["date"])
    return {"points": picked, "scanned": len(usable),
            "note": "把每一天都当成「变化点」试着切开，比较前后各 7 天的合格率；"
                    "只保留差异明确、且至少变化 %.1f 个百分点的日期。" % min_delta_pp}


def equipment_before_after(conn, equipment_id, event_date, *, days=7, product=None):
    """某个设备变更（校准/换型/维修）前后的良率对比检验。

    「E2 换了模具之后好了——系统怎么知道是模具而不是设备？」
    这个问题不需要新数据，只需要在事件前后各取一个窗口做两比例检验。
    """
    day = date.fromisoformat(event_date)
    before_start, before_end = (day - timedelta(days=days)).isoformat(), day.isoformat()
    after_start, after_end = day.isoformat(), (day + timedelta(days=days)).isoformat()

    def window(start_s, end_s):
        filters = ["equipment_id = ?", "attempt = 1", "event_date >= ?", "event_date < ?"]
        params: list = [equipment_id, start_s, end_s]
        if product:
            filters.append("product_id = ?")
            params.append(product)
        row = conn.execute(
            "SELECT COUNT(*) AS inspected, SUM(CASE WHEN result='PASS' THEN 1 ELSE 0 END) AS passed"
            " FROM inspection_events WHERE " + " AND ".join(filters), params).fetchone()
        inspected = row["inspected"] or 0
        passed = row["passed"] or 0
        return inspected, passed

    before_n, before_k = window(before_start, before_end)
    after_n, after_k = window(after_start, after_end)
    test = two_proportion_test(after_k, after_n, before_k, before_n)
    return {"before": {"start": before_start, "end": before_end, "inspected": before_n, "passed": before_k,
                       "yield": _pct(before_k, before_n)},
            "after": {"start": after_start, "end": after_end, "inspected": after_n, "passed": after_k,
                      "yield": _pct(after_k, after_n)},
            "delta_pp": test["diff_pp"], "p_value": test["p_value"],
            "significant": test["significant"], "verdict": (
                "insufficient" if not (before_n and after_n) else
                "improved" if test["significant"] and (test["diff_pp"] or 0) > 0 else
                "worse" if test["significant"] and (test["diff_pp"] or 0) < 0 else "unchanged")}


def morning_brief(dataset, conn, *, days: int = 7, radar_result=None, open_actions=None, cost=None):
    """晨会一屏：车间主任早上只想知道四件事——现在多少、目标差多少、谁在拖、该干什么。"""
    end = date.fromisoformat(dataset["reference_date"])
    start = max(date.fromisoformat(dataset["start_date"]), end - timedelta(days=days))
    start_s, end_s = start.isoformat(), end.isoformat()
    span = max(1, (end - start).days)
    config = quality_config(dataset)
    radar_result = radar_result or radar(dataset, conn, days=days, cost=cost)
    cards = []
    for product in dataset.get("products") or []:
        totals = _totals(conn, product, start_s, end_s)
        if not totals["inspected"]:
            continue
        target = (config["targets"] or {}).get(product)
        gap = None if (target is None or totals["fpy"] is None) else round((totals["fpy"] - target) * 100, 2)
        attribution = [row for row in _group_compare(conn, product, start_s, end_s, span, "operation_id")
                       if row["contribution_pp"] < 0][:3]
        cards.append({
            "product_id": product, "label": _product_label(dataset, product),
            "fpy": totals["fpy"], "target": target, "gap_pp": gap,
            "inspected": totals["inspected"], "failed": totals["inspected"] - totals["passed"],
            "top_drags": [{"group_value": row["group_value"], "contribution_pp": row["contribution_pp"],
                           "delta_pp": row["delta_pp"], "significant": row["significant"]}
                          for row in attribution],
        })
    open_items = open_actions or []
    return {"dataset_id": dataset["id"], "day": end_s, "window": {"start_date": start_s, "end_date_exclusive": end_s},
            "cards": cards,
            "signals": {"high": radar_result["counts"]["high"], "medium": radar_result["counts"]["medium"],
                        "low": radar_result["counts"]["low"], "summary": radar_result["summary"]},
            "top_signals": [{key: item.get(key) for key in ("id", "severity", "title", "action", "loss", "product")}
                            for item in radar_result["findings"][:3]],
            "actions": {"open": len(open_items),
                        "overdue": sum(1 for item in open_items if item.get("overdue")),
                        "items": [{key: item.get(key) for key in ("id", "title", "owner", "due_date", "status", "overdue")}
                                  for item in open_items[:3]]},
            "estimated_loss": radar_result.get("estimated_loss"),
            "note": "晨会视图：只列当日需要拍板的事，明细在驾驶舱与行动中心。"}


def daily_report(dataset, conn, *, day: str | None = None, cost: dict | None = None):
    end = date.fromisoformat(day) if day else date.fromisoformat(dataset["reference_date"])
    start = end - timedelta(days=7)
    radar_result = radar(dataset, conn, days=7, cost=cost)
    lines = [f"# 质量日报 · {end.isoformat()}", "",
             f"数据：{dataset['name']}（第 {dataset['version']} 版）；统计范围：{start.isoformat()} ~ {end.isoformat()}。", ""]
    for product in dataset.get("products") or []:
        totals = _totals(conn, product, start.isoformat(), end.isoformat())
        rty, _ = _rty(conn, product, start.isoformat(), end.isoformat())
        exact = first_pass_units(conn, product, start.isoformat(), end.isoformat())
        if not totals["inspected"]:
            continue
        unit_rty = "—" if exact["rty"] is None else f"{exact['rty']:.1%}"
        recovery = "—" if exact["recovery_rate"] is None else f"{exact['recovery_rate']:.1%}"
        lines += [f"## {_product_label(dataset, product)}", "",
                  f"- 一次通过率（FPY）：{totals['fpy']:.1%}（{totals['passed']}/{totals['inspected']}）",
                  f"- 首轮直通率：{unit_rty}"
                  f"（{exact['first_pass_units']}/{exact['units']} 件在每道工序都一次合格）",
                  f"- 直通率（按工序合格率连乘估算）：{'—' if rty is None else f'{rty:.1%}'}",
                  f"- 返修救回：{exact['recovered_units']} 件（{recovery}）",
                  f"- 不合格品数：{totals['inspected'] - totals['passed']}", ""]
        escape = escape_analysis(conn, product, start.isoformat(), end.isoformat())
        if escape["pairs"]:
            worst = max(escape["pairs"], key=lambda pair: pair["escaped"])
            if worst["escaped"]:
                lines.append(f"- 逃逸：{worst['from']} → {worst['to']} 有 {worst['escaped']} 件前道判合格、"
                             f"后道判不合格（占该段通过件 {worst['escaped_rate']:.1%}）。")
                lines.append("")
        defect = pareto(conn, product, start.isoformat(), end.isoformat())
        if defect["items"]:
            lines += ["| 缺陷类型 | 数量 | 占比 | 累计占比 |", "|---|---:|---:|---:|"]
            for item in defect["items"][:5]:
                lines.append(f"| {item['defect']} | {item['failures']} | {item['share']:.1%} | {item['cumulative_share']:.1%} |")
            lines.append("")
    lines += ["## 质量雷达", "", radar_result["summary"], ""]
    for item in radar_result["findings"][:8]:
        suffix = f"（{item['fdr_note']}）" if item.get("fdr_note") else ""
        lines.append(f"- **[{item['severity_label']}] {item['title']}** — {item['detail']} 建议：{item['action']}{suffix}")
    lines += ["", f"> {radar_result['fdr']['note']}", "",
              "> 本报告由固定规则生成：数字全部来自导入的检测台账，异常按控制图和环比变化判定，"
              "用于快速定位，不替代工艺结论。", ""]
    return "\n".join(lines)


def export_rows(conn, product=None, start=None, end=None, limit=200000):
    where, params = [], []
    if product:
        where.append("product_id = ?")
        params.append(product)
    if start:
        where.append("event_date >= ?")
        params.append(start)
    if end:
        where.append("event_date < ?")
        params.append(end)
    clause = " WHERE " + " AND ".join(where) if where else ""
    columns = ["event_id", "unit_id", "product_id", "operation_id", "equipment_id", "batch_id",
               "event_date", "attempt", "result"]
    extra = [c for c in ("defect_code", "shift") if c in _columns(conn)]
    rows = conn.execute(
        f"SELECT {', '.join(columns + extra)} FROM inspection_events{clause}"
        f" ORDER BY event_date, product_id, operation_id, unit_id, attempt LIMIT ?", params + [limit]).fetchall()
    return columns + extra, rows


def compute(dataset, path, kind: str, **options):
    cost = quality_config(dataset)["cost"]
    with read_connection(path=path) as conn:
        if kind == "dashboard":
            return dashboard(dataset, conn, days=options.get("days", 14))
        if kind == "radar":
            return radar(dataset, conn, days=options.get("days", 7), cost=cost)
        if kind == "daily-report":
            return daily_report(dataset, conn, day=options.get("day"), cost=cost)
        if kind == "copq":
            return copq(dataset, conn, days=options.get("days", 14))
        if kind == "morning-brief":
            return morning_brief(dataset, conn, days=options.get("days", 7),
                                 open_actions=options.get("open_actions"), cost=cost)
        if kind == "changepoints":
            return changepoints(conn, options["product"], options["start"], options["end"])
        if kind == "export":
            return export_rows(conn, **options)
        if kind == "spc":
            return spc(conn, options["product"], options["start"], options["end"],
                       options.get("operation"), options.get("equipment"))
        if kind == "escape":
            return escape_analysis(conn, options["product"], options["start"], options["end"])
        if kind == "pareto":
            return pareto(conn, options["product"], options["start"], options["end"],
                          options.get("operation"), options.get("equipment"))
    raise ValueError(f"未知的分析类型：{kind}")
