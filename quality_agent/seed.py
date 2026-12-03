"""生成固定的演示事件序列；已存在记录时不覆盖。"""
import json
import random
import sqlite3
from datetime import date, timedelta

from .config import postgres_url, sqlite_path
from .db import pg_sql

SCHEMA = """
CREATE TABLE IF NOT EXISTS inspection_events (
    event_id INTEGER PRIMARY KEY,
    unit_id TEXT NOT NULL,
    product_id TEXT NOT NULL,
    operation_id TEXT NOT NULL,
    equipment_id TEXT NOT NULL,
    batch_id TEXT NOT NULL,
    event_date TEXT NOT NULL,
    attempt INTEGER NOT NULL CHECK (attempt >= 1),
    result TEXT NOT NULL CHECK (result IN ('PASS', 'FAIL')),
    defect_code TEXT NOT NULL DEFAULT '',
    shift TEXT NOT NULL DEFAULT '',
    UNIQUE (unit_id, operation_id, attempt)
)
"""
INSERT = """
INSERT INTO inspection_events
(event_id, unit_id, product_id, operation_id, equipment_id,
 batch_id, event_date, attempt, result, defect_code, shift)
VALUES (:event_id, :unit_id, :product_id, :operation_id, :equipment_id,
        :batch_id, :event_date, :attempt, :result, :defect_code, :shift)
"""

# 演示用缺陷目录：名称 + 相对权重（越靠前占比越高，便于展示帕累托）
DEFECTS = [("尺寸超差", 34), ("表面划伤", 24), ("装配间隙", 18), ("焊接气孔", 14), ("材料色差", 10)]


def _pick_defect(rng: random.Random) -> str:
    total = sum(weight for _, weight in DEFECTS)
    point = rng.uniform(0, total)
    cursor = 0.0
    for name, weight in DEFECTS:
        cursor += weight
        if point <= cursor:
            return name
    return DEFECTS[0][0]


def make_events() -> list[dict]:
    rows = []
    rng = random.Random(20261012)
    for offset in range(14):
        day = (date(2026, 10, 12) + timedelta(days=offset)).isoformat()
        for product in ("A", "B"):
            for operation in ("S1", "S2"):
                for equipment in ("E1", "E2"):
                    abnormal = offset >= 7 and (product, operation, equipment) == ("A", "S2", "E2")
                    pass_count = 70 if abnormal else 95
                    for number in range(100):
                        failed = number >= pass_count
                        row = {
                            "unit_id": f"{day}-{product}-{equipment}-{number:03d}",
                            "product_id": product,
                            "operation_id": operation,
                            "equipment_id": equipment,
                            "batch_id": f"{product}-{day}-{equipment}",
                            "event_date": day,
                            "attempt": 1,
                            "result": "PASS" if not failed else "FAIL",
                            "defect_code": _pick_defect(rng) if failed else "",
                            # 白班 8:00-20:00、夜班 20:00-8:00：按单元序号分段，保证同一天两班都有数据
                            "shift": "白班" if number % 2 == 0 else "夜班",
                        }
                        rows.append({"event_id": len(rows) + 1, **row})
                        if failed:
                            # 为验证复测去重，构造首次失败后复测通过的记录。
                            rows.append({"event_id": len(rows) + 1, **row, "attempt": 2,
                                         "result": "PASS", "defect_code": row["defect_code"]})
    return rows


def seed() -> dict:
    url = postgres_url(admin=True)
    if postgres_url() and not url:
        raise ValueError("已启用 PostgreSQL：建表需单独设置 QUALITY_ADMIN_DATABASE_URL")
    if url:
        import psycopg
        conn = psycopg.connect(url, connect_timeout=5)
    else:
        path = sqlite_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(path)
    try:
        conn.execute(SCHEMA)
        existing = conn.execute("SELECT COUNT(*) FROM inspection_events").fetchone()[0]
        if existing:
            return {"status": "already_exists", "events": existing, "note": "已有记录未覆盖"}
        rows = make_events()
        sql = pg_sql(INSERT) if url else INSERT
        cursor = conn.cursor()
        cursor.executemany(sql, rows)
        conn.commit()
        return {"status": "created", "events": len(rows), "first_attempts": 11200, "retests": 735}
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


if __name__ == "__main__":
    print(json.dumps(seed(), ensure_ascii=False, indent=2))
