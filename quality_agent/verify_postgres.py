"""在 PostgreSQL 服务启动并授权后，由学习者实际执行的集成检查。"""
from .config import postgres_url
from .db import fetch_rows, read_connection
from .metrics import query_metrics
from .schemas import MetricQuery


if __name__ == "__main__":
    if not postgres_url():
        raise SystemExit("请先设置 QUALITY_DATABASE_URL，避免把 SQLite 检查误当成 PostgreSQL 检查。")
    import psycopg
    with read_connection() as conn:
        count = fetch_rows(conn, "SELECT COUNT(*) AS n FROM inspection_events")[0]["n"]
        if count != 11935:
            raise SystemExit(f"事件数量不符：{count}")
    try:
        with read_connection() as conn:
            conn.execute("DELETE FROM inspection_events")
    except (psycopg.errors.ReadOnlySqlTransaction, psycopg.errors.InsufficientPrivilege):
        print("只读检查通过：写操作被拒绝。")
    else:
        raise SystemExit("只读检查失败，请检查连接与账号权限。")
    result = query_metrics(MetricQuery(product_id="A", start_date="2026-10-19", end_date_exclusive="2026-10-26"))
    row = next(item for item in result["rows"] if item["group_value"] == "S2")
    if abs(row["current_yield"] - .825) >= 1e-9 or row["delta_pp"] != -12.5:
        raise SystemExit("PostgreSQL 数值核对未通过。")
    print("PostgreSQL 数据与指标检查通过：S2=82.50%，变化=-12.50 个百分点。")
