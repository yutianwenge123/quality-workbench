"""只向应用提供只读连接；建表与写入单独放在 seed.py。"""
import re
import sqlite3
import time
from contextlib import contextmanager

from .config import postgres_url, sqlite_path


def pg_sql(sql: str) -> str:
    """仅转换本项目静态 SQL 中的命名参数，不处理模型生成的 SQL。"""
    return re.sub(r":([a-z_]+)\b", r"%(\1)s", sql)


@contextmanager
def read_connection(path=None):
    url = postgres_url() if path is None else ""
    if url:
        import psycopg
        from psycopg.rows import dict_row

        with psycopg.connect(url, row_factory=dict_row, connect_timeout=5) as conn:
            conn.execute("SET TRANSACTION READ ONLY")
            conn.execute("SET LOCAL statement_timeout = '3000ms'")
            yield conn
    else:
        path = (path or sqlite_path()).resolve()
        if not path.exists():
            raise FileNotFoundError("演示数据库不存在，请先运行 python -m quality_agent.seed")
        conn = sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=3)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA query_only = ON")
        deadline = time.monotonic() + 3
        conn.set_progress_handler(lambda: int(time.monotonic() > deadline), 10000)
        try:
            yield conn
        finally:
            conn.close()


def fetch_rows(conn, sql: str, params: dict | None = None) -> list[dict]:
    statement = sql if isinstance(conn, sqlite3.Connection) else pg_sql(sql)
    return [dict(row) for row in conn.execute(statement, params or {}).fetchall()]
