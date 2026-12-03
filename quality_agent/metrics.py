"""静态 SQL + 业务参数；从首次事件计算，不把复测重复计入。"""
import json
from datetime import timedelta
from uuid import uuid4

from .db import fetch_rows, read_connection
from .schemas import MetricQuery

GROUPS = {name: name for name in ("operation_id", "equipment_id", "batch_id", "shift")}


def _aggregate(conn, query: MetricQuery, start: str, end: str) -> list[dict]:
    group = GROUPS[query.group_by]
    filters = ["product_id = :product_id", "attempt = 1", "event_date >= :start", "event_date < :end"]
    params = {"product_id": query.product_id, "start": start, "end": end}
    for column in ("operation_id", "equipment_id"):
        value = getattr(query, column)
        if value:
            filters.append(f"{column} = :{column}")
            params[column] = value
    if group in ("shift", "defect_code"):
        # 未采集的分组值不参与对比，否则会凭空多出一条「空值」分组
        filters.append(f"COALESCE({group}, '') <> ''")
    sql = f"""
        SELECT {group} AS group_value, COUNT(*) AS inspected,
               SUM(CASE WHEN result = 'PASS' THEN 1 ELSE 0 END) AS passed
        FROM inspection_events
        WHERE {' AND '.join(filters)}
        GROUP BY {group}
        ORDER BY {group}
    """
    return fetch_rows(conn, sql, params)


def _rty(conn, query: MetricQuery, start: str, end: str) -> dict:
    """滚动直通率：各工序一次通过率的乘积，反映「整件产品一次做对」的概率。"""
    filters = ["product_id = :product_id", "attempt = 1", "event_date >= :start", "event_date < :end"]
    params = {"product_id": query.product_id, "start": start, "end": end}
    if query.equipment_id and query.operation_id:
        filters.append("equipment_id = :equipment_id")
        params["equipment_id"] = query.equipment_id
    rows = fetch_rows(conn, f"""
        SELECT operation_id, COUNT(*) AS inspected,
               SUM(CASE WHEN result = 'PASS' THEN 1 ELSE 0 END) AS passed
        FROM inspection_events
        WHERE {' AND '.join(filters)}
        GROUP BY operation_id
        ORDER BY operation_id
    """, params)
    value = 1.0
    detail = []
    for row in rows:
        if not row["inspected"]:
            continue
        fpy = row["passed"] / row["inspected"]
        value *= fpy
        detail.append({"operation_id": row["operation_id"], "inspected": row["inspected"],
                       "passed": row["passed"], "fpy": fpy})
    return {"rty": value if detail else None, "operations": detail}


def query_metrics(query: MetricQuery, *, db_path=None) -> dict:
    days = (query.end_date_exclusive - query.start_date).days
    previous_start = query.start_date - timedelta(days=days)
    with read_connection(path=db_path) as conn:
        # SQLite 单次读事务；PG 用可重复读事务，使两期结果看到一致快照。
        from .config import postgres_url
        conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ" if db_path is None and postgres_url() else "BEGIN")
        current = _aggregate(conn, query, query.start_date.isoformat(), query.end_date_exclusive.isoformat())
        previous = _aggregate(conn, query, previous_start.isoformat(), query.start_date.isoformat())
        current_rty = _rty(conn, query, query.start_date.isoformat(), query.end_date_exclusive.isoformat())
        previous_rty = _rty(conn, query, previous_start.isoformat(), query.start_date.isoformat())
    current_map = {row["group_value"]: row for row in current}
    previous_map = {row["group_value"]: row for row in previous}
    rows = []
    for key in sorted(current_map.keys() | previous_map.keys()):
        current_row = current_map.get(key, {"inspected": 0, "passed": 0})
        previous_row = previous_map.get(key, {"inspected": 0, "passed": 0})
        current_yield = current_row["passed"] / current_row["inspected"] if current_row["inspected"] else None
        previous_yield = previous_row["passed"] / previous_row["inspected"] if previous_row["inspected"] else None
        rows.append({
            "group_value": key,
            "current_inspected": current_row["inspected"],
            "current_passed": current_row["passed"],
            "current_yield": current_yield,
            "previous_inspected": previous_row["inspected"],
            "previous_passed": previous_row["passed"],
            "previous_yield": previous_yield,
            "delta_pp": round((current_yield - previous_yield) * 100, 6)
            if current_yield is not None and previous_yield is not None else None,
        })
    return {
        "evidence_id": "Q_" + uuid4().hex[:10],
        "status": "ok" if current else "no_data",
        "metric": "first_pass_yield",
        "scope": query.model_dump(mode="json"),
        "previous_start_date": previous_start.isoformat(),
        "rows": rows,
        "rty": current_rty["rty"],
        "previous_rty": previous_rty["rty"],
        "rty_operations": current_rty["operations"],
        "note": "仅计算 attempt=1 的已完成检测；数据来源以绑定快照为准。",
    }


if __name__ == "__main__":
    request = MetricQuery(product_id="A", start_date="2026-10-19", end_date_exclusive="2026-10-26")
    print(json.dumps(query_metrics(request), ensure_ascii=False, indent=2))
