"""SQLite metadata repository. Data snapshots are stored separately and read-only to analysis."""
import json
import sqlite3
import time
from contextlib import contextmanager
from uuid import uuid4
from datetime import datetime, timezone
from pathlib import Path


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class Repository:
    def __init__(self, data_dir: Path):
        self.data_dir = data_dir
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.path = data_dir / "application.db"
        with self.connection() as conn:
            conn.executescript("""
                CREATE TABLE IF NOT EXISTS datasets (
                    id TEXT PRIMARY KEY, fingerprint TEXT UNIQUE NOT NULL, payload TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS sessions (
                    id TEXT PRIMARY KEY, payload TEXT NOT NULL, updated_at TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS tasks (
                    id TEXT PRIMARY KEY, session_id TEXT NOT NULL REFERENCES sessions(id),
                    status TEXT NOT NULL, payload TEXT NOT NULL, created_at TEXT NOT NULL);
                CREATE UNIQUE INDEX IF NOT EXISTS one_active_task_per_session
                    ON tasks(session_id) WHERE status IN ('queued', 'running');
                CREATE TABLE IF NOT EXISTS factories (
                    id TEXT PRIMARY KEY, factory_name TEXT, factory_address TEXT,
                    additional_note TEXT, created_at TEXT, updated_at TEXT);
                CREATE TABLE IF NOT EXISTS production_lines (
                    id TEXT PRIMARY KEY, factory_id TEXT NOT NULL REFERENCES factories(id) ON DELETE CASCADE,
                    line_name TEXT, line_type TEXT);
                CREATE TABLE IF NOT EXISTS work_stations (
                    id TEXT PRIMARY KEY, line_id TEXT NOT NULL REFERENCES production_lines(id) ON DELETE CASCADE,
                    station_name TEXT);
                CREATE TABLE IF NOT EXISTS devices (
                    id TEXT PRIMARY KEY, station_id TEXT NOT NULL REFERENCES work_stations(id) ON DELETE CASCADE,
                    device_name TEXT, device_model TEXT, device_id TEXT, device_brand TEXT);
                CREATE TABLE IF NOT EXISTS processes (
                    id TEXT PRIMARY KEY, device_id TEXT NOT NULL REFERENCES devices(id) ON DELETE CASCADE,
                    process_name TEXT, process_desc TEXT, normal_threshold TEXT);
                CREATE TABLE IF NOT EXISTS inspect_items (
                    id TEXT PRIMARY KEY, process_id TEXT NOT NULL REFERENCES processes(id) ON DELETE CASCADE,
                    item_name TEXT);
                PRAGMA user_version = 1;
            """)

    def _write_with_retry(self, action, attempts=5):
        """Windows 上 WAL 文件被杀软/同步盘短暂占用时会抛 readonly/locked，

        这两类错误是瞬时的，重试即可恢复。仅用于幂等写（upsert）。
        """
        for attempt in range(attempts):
            try:
                return action()
            except sqlite3.OperationalError as error:
                message = str(error).lower()
                transient = any(key in message for key in ("readonly", "locked", "busy"))
                if attempt == attempts - 1 or not transient:
                    raise
                time.sleep(0.05 * (attempt + 1))

    @contextmanager
    def connection(self):
        conn = sqlite3.connect(self.path, timeout=15)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        conn.execute("PRAGMA journal_mode = WAL")
        try:
            with conn:
                yield conn
        finally:
            conn.close()

    def datasets(self):
        with self.connection() as conn:
            return [json.loads(row[0]) for row in conn.execute("SELECT payload FROM datasets ORDER BY rowid DESC")]

    def dataset(self, dataset_id):
        with self.connection() as conn:
            row = conn.execute("SELECT payload FROM datasets WHERE id=?", (dataset_id,)).fetchone()
        if not row:
            raise KeyError("数据集不存在")
        return json.loads(row[0])

    def add_dataset(self, dataset):
        with self.connection() as conn:
            conn.execute("INSERT OR IGNORE INTO datasets VALUES (?, ?, ?)",
                         (dataset["id"], dataset["fingerprint"], json.dumps(dataset, ensure_ascii=False)))
            row = conn.execute("SELECT payload FROM datasets WHERE fingerprint=?", (dataset["fingerprint"],)).fetchone()
        return json.loads(row[0])

    def update_dataset(self, dataset_id, patch: dict):
        """只改元数据里的配置（目标值 / 成本参数），不动快照与指纹。"""

        def write():
            with self.connection() as conn:
                row = conn.execute("SELECT payload FROM datasets WHERE id=?", (dataset_id,)).fetchone()
                if not row:
                    raise KeyError("数据集不存在")
                payload = json.loads(row[0])
                payload.update(patch)
                conn.execute("UPDATE datasets SET payload=? WHERE id=?",
                             (json.dumps(payload, ensure_ascii=False), dataset_id))

        self._write_with_retry(write)
        return self.dataset(dataset_id)

    def sessions(self):
        with self.connection() as conn:
            return [json.loads(row[0]) for row in conn.execute("SELECT payload FROM sessions ORDER BY updated_at DESC, rowid DESC")]

    def session(self, session_id):
        with self.connection() as conn:
            row = conn.execute("SELECT payload FROM sessions WHERE id=?", (session_id,)).fetchone()
        if not row:
            raise KeyError("分析会话不存在")
        return json.loads(row[0])

    def save_session(self, session):
        session["updated_at"] = now()

        def write():
            with self.connection() as conn:
                conn.execute("INSERT INTO sessions VALUES (?, ?, ?) ON CONFLICT(id) DO UPDATE SET payload=excluded.payload, updated_at=excluded.updated_at",
                             (session["id"], json.dumps(session, ensure_ascii=False), session["updated_at"]))

        self._write_with_retry(write)
        return session

    def rename_session(self, session_id, title):
        session = self.session(session_id)
        session["title"] = title
        return self.save_session(session)

    def delete_session(self, session_id):
        with self.connection() as conn:
            row = conn.execute("SELECT id FROM sessions WHERE id=?", (session_id,)).fetchone()
            if not row:
                raise KeyError("分析会话不存在")
            conn.execute("DELETE FROM tasks WHERE session_id=?", (session_id,))
            conn.execute("DELETE FROM sessions WHERE id=?", (session_id,))

    def active_task_count(self):
        """全局排队/运行中的任务数（队列容量判断用，一次查询代替遍历所有会话）。"""
        with self.connection() as conn:
            return conn.execute("SELECT COUNT(*) FROM tasks WHERE status IN ('queued', 'running')").fetchone()[0]

    def tasks(self, session_id):
        with self.connection() as conn:
            return [json.loads(row[0]) for row in conn.execute("SELECT payload FROM tasks WHERE session_id=? ORDER BY rowid", (session_id,))]

    def task(self, task_id):
        with self.connection() as conn:
            row = conn.execute("SELECT payload FROM tasks WHERE id=?", (task_id,)).fetchone()
        if not row:
            raise KeyError("分析任务不存在")
        return json.loads(row[0])

    def save_task(self, task):
        def write():
            with self.connection() as conn:
                conn.execute("INSERT INTO tasks VALUES (?, ?, ?, ?, ?) ON CONFLICT(id) DO UPDATE SET status=excluded.status, payload=excluded.payload",
                             (task["id"], task["session_id"], task["status"], json.dumps(task, ensure_ascii=False), task["created_at"]))

        self._write_with_retry(write)
        return task

    def recover_interrupted_tasks(self):
        with self.connection() as conn:
            rows = conn.execute("SELECT payload FROM tasks WHERE status IN ('queued', 'running')").fetchall()
        for row in rows:
            task = json.loads(row[0])
            task.update(status="interrupted",
                        message="服务刚刚重启，这一轮分析被打断了。"
                                "如果它是最新的一轮，系统会自动重新发起；历史轮次可点下方「重新分析」继续。",
                        finished_at=now())
            self.save_task(task)

    # ---- 厂房产线设备录入 ----
    def persist_factory_tree(self, tree: dict) -> list[str]:
        """写入一棵工厂树（factory_list），返回新建的工厂 id 列表。"""
        factories = (tree.get("factory_list") or []) if isinstance(tree, dict) else []
        created: list[str] = []
        with self.connection() as conn:
            for factory in factories:
                fid = uuid4().hex
                self._insert_factory(conn, fid, factory)
                created.append(fid)
        return created

    def _insert_factory(self, conn, fid: str, factory: dict) -> None:
        conn.execute(
            "INSERT INTO factories (id, factory_name, factory_address, additional_note, created_at, updated_at) VALUES (?,?,?,?,?,?)",
            (fid, factory.get("factory_name"), factory.get("factory_address"),
             factory.get("additional_note") or "", now(), now()),
        )
        for line in factory.get("production_line_list") or []:
            lid = uuid4().hex
            conn.execute(
                "INSERT INTO production_lines (id, factory_id, line_name, line_type) VALUES (?,?,?,?)",
                (lid, fid, line.get("line_name"), line.get("line_type")),
            )
            for station in line.get("work_station_list") or []:
                sid = uuid4().hex
                conn.execute(
                    "INSERT INTO work_stations (id, line_id, station_name) VALUES (?,?,?)",
                    (sid, lid, station.get("station_name")),
                )
                for device in station.get("device_list") or []:
                    did = uuid4().hex
                    conn.execute(
                        "INSERT INTO devices (id, station_id, device_name, device_model, device_id, device_brand) VALUES (?,?,?,?,?,?)",
                        (did, sid, device.get("device_name"), device.get("device_model"),
                         device.get("device_id"), device.get("device_brand")),
                    )
                    for process in device.get("process_list") or []:
                        pid = uuid4().hex
                        conn.execute(
                            "INSERT INTO processes (id, device_id, process_name, process_desc, normal_threshold) VALUES (?,?,?,?,?)",
                            (pid, did, process.get("process_name"), process.get("process_desc"),
                             json.dumps(process.get("normal_threshold") or {}, ensure_ascii=False)),
                        )
                        for item in process.get("inspect_items") or []:
                            conn.execute(
                                "INSERT INTO inspect_items (id, process_id, item_name) VALUES (?,?,?)",
                                (uuid4().hex, pid, item),
                            )

    def list_factories(self) -> list[dict]:
        with self.connection() as conn:
            factories = [dict(r) for r in conn.execute("SELECT * FROM factories ORDER BY created_at DESC, rowid DESC")]
            lines = [dict(r) for r in conn.execute("SELECT * FROM production_lines")]
            stations = [dict(r) for r in conn.execute("SELECT * FROM work_stations")]
            devices = [dict(r) for r in conn.execute("SELECT * FROM devices")]
            processes = [dict(r) for r in conn.execute("SELECT * FROM processes")]
            items = [dict(r) for r in conn.execute("SELECT * FROM inspect_items")]
        return [self._assemble_factory(f, lines, stations, devices, processes, items) for f in factories]

    def get_factory(self, factory_id: str) -> dict:
        with self.connection() as conn:
            row = conn.execute("SELECT * FROM factories WHERE id=?", (factory_id,)).fetchone()
            if not row:
                raise KeyError("工厂不存在")
            factory = dict(row)
            lines = [dict(r) for r in conn.execute("SELECT * FROM production_lines")]
            stations = [dict(r) for r in conn.execute("SELECT * FROM work_stations")]
            devices = [dict(r) for r in conn.execute("SELECT * FROM devices")]
            processes = [dict(r) for r in conn.execute("SELECT * FROM processes")]
            items = [dict(r) for r in conn.execute("SELECT * FROM inspect_items")]
        return self._assemble_factory(factory, lines, stations, devices, processes, items)

    def update_factory(self, factory_id: str, entry: dict) -> None:
        with self.connection() as conn:
            row = conn.execute("SELECT id FROM factories WHERE id=?", (factory_id,)).fetchone()
            if not row:
                raise KeyError("工厂不存在")
            conn.execute("DELETE FROM factories WHERE id=?", (factory_id,))
            self._insert_factory(conn, factory_id, entry)

    def delete_factory(self, factory_id: str) -> None:
        with self.connection() as conn:
            row = conn.execute("SELECT id FROM factories WHERE id=?", (factory_id,)).fetchone()
            if not row:
                raise KeyError("工厂不存在")
            conn.execute("DELETE FROM factories WHERE id=?", (factory_id,))

    @staticmethod
    def _assemble_factory(factory, lines, stations, devices, processes, items) -> dict:
        proc_map: dict[str, dict] = {}
        for p in processes:
            proc_map[p["id"]] = {
                "id": p["id"],
                "process_name": p["process_name"],
                "process_desc": p["process_desc"],
                "normal_threshold": json.loads(p["normal_threshold"] or "{}"),
                "inspect_items": [],
            }
        for it in items:
            if it["process_id"] in proc_map:
                proc_map[it["process_id"]]["inspect_items"].append(it["item_name"])
        dev_map: dict[str, dict] = {}
        for d in devices:
            dev_map[d["id"]] = {
                "id": d["id"],
                "device_name": d["device_name"],
                "device_model": d["device_model"],
                "device_id": d["device_id"],
                "device_brand": d["device_brand"],
                "process_list": [],
            }
        for p in processes:
            if p["device_id"] in dev_map:
                dev_map[p["device_id"]]["process_list"].append(proc_map[p["id"]])
        st_map: dict[str, dict] = {}
        for s in stations:
            st_map[s["id"]] = {
                "id": s["id"],
                "station_name": s["station_name"],
                "device_list": [],
            }
        for d in devices:
            if d["station_id"] in st_map:
                st_map[d["station_id"]]["device_list"].append(dev_map[d["id"]])
        line_map: dict[str, dict] = {}
        for l in lines:
            line_map[l["id"]] = {
                "id": l["id"],
                "line_name": l["line_name"],
                "line_type": l["line_type"],
                "work_station_list": [],
            }
        for s in stations:
            if s["line_id"] in line_map:
                line_map[s["line_id"]]["work_station_list"].append(st_map[s["id"]])
        return {
            "id": factory["id"],
            "factory_name": factory["factory_name"],
            "factory_address": factory["factory_address"],
            "additional_note": factory.get("additional_note") or "",
            "production_line_list": [line_map[l["id"]] for l in lines if l["factory_id"] == factory["id"]],
        }
