"""异常闭环：告警池 + 行动项（8D 简化版）+ 设备维保时间轴。

前面那套引擎能回答「哪里降了」，但质量管理真正的工作发生在结论之后：
建单 → 找原因 → 上措施 → 到期复验 → 判定是否关闭。
这个模块补的就是这一段，让系统从「看板」变成「台账」。
"""
from __future__ import annotations

import json
import sqlite3
import uuid
from contextlib import contextmanager
from datetime import date, datetime, timedelta
from pathlib import Path

from . import analytics

STATUS_FLOW = ("open", "analyzing", "acting", "verifying", "closed")
STATUS_LABEL = {"open": "待分派", "analyzing": "原因分析", "acting": "措施执行",
                "verifying": "效果验证", "closed": "已关闭", "reopened": "已重启"}
DISPOSITIONS = ("improved", "unchanged", "worse", "insufficient")
DISPOSITION_LABEL = {"improved": "已改善", "unchanged": "未见变化", "worse": "继续恶化",
                     "insufficient": "样本不足，无法判定"}
MAINTENANCE_KINDS = ("维护保养", "校准", "换型", "维修", "点检", "其他")
CHANGE_VERDICT = {"improved": "事件后明确改善", "worse": "事件后明确变差",
                  "unchanged": "事件前后看不出差别", "insufficient": "前后数据太少，暂不判定"}

SCHEMA = """
CREATE TABLE IF NOT EXISTS alerts (
    id TEXT PRIMARY KEY,
    dataset_id TEXT NOT NULL,
    signature TEXT NOT NULL,
    severity TEXT NOT NULL,
    category TEXT NOT NULL,
    title TEXT NOT NULL,
    detail TEXT NOT NULL,
    action TEXT NOT NULL,
    question TEXT,
    product TEXT,
    first_seen TEXT NOT NULL,
    last_seen TEXT NOT NULL,
    hit_count INTEGER NOT NULL DEFAULT 1,
    state TEXT NOT NULL DEFAULT 'new',
    action_item_id TEXT,
    meta TEXT,
    UNIQUE(dataset_id, signature)
);
CREATE TABLE IF NOT EXISTS action_items (
    id TEXT PRIMARY KEY,
    dataset_id TEXT NOT NULL,
    dataset_name TEXT,
    signature TEXT,
    title TEXT NOT NULL,
    detail TEXT,
    severity TEXT NOT NULL DEFAULT 'medium',
    category TEXT NOT NULL DEFAULT 'manual',
    product TEXT,
    dimension TEXT,
    group_value TEXT,
    owner TEXT,
    team TEXT,
    due_date TEXT,
    status TEXT NOT NULL DEFAULT 'open',
    root_cause TEXT,
    containment TEXT,
    corrective TEXT,
    baseline_json TEXT,
    verify_json TEXT,
    disposition TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    closed_at TEXT
);
CREATE TABLE IF NOT EXISTS action_logs (
    id TEXT PRIMARY KEY,
    item_id TEXT NOT NULL,
    at TEXT NOT NULL,
    author TEXT,
    kind TEXT NOT NULL DEFAULT 'note',
    text TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS maintenance (
    id TEXT PRIMARY KEY,
    dataset_id TEXT NOT NULL,
    equipment_id TEXT NOT NULL,
    event_date TEXT NOT NULL,
    kind TEXT NOT NULL DEFAULT '维护保养',
    note TEXT,
    created_at TEXT NOT NULL,
    UNIQUE(dataset_id, equipment_id, event_date, kind)
);
CREATE INDEX IF NOT EXISTS idx_items_status ON action_items(dataset_id, status);
CREATE INDEX IF NOT EXISTS idx_logs_item ON action_logs(item_id, at);
CREATE INDEX IF NOT EXISTS idx_alerts_seen ON alerts(dataset_id, last_seen);
"""

# 旧库升级：只补空列，不动任何既有记录
OPTIONAL_COLUMNS = {
    "action_items": {"source_key": "TEXT"},
    "alerts": {"meta": "TEXT"},          # 维度 / 分组值 / 估算损失 / q 值，建单时直接读
}


def _now() -> str:
    return datetime.now().replace(microsecond=0).isoformat(sep=" ")


def _new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:12]}"


class WorkflowService:
    def __init__(self, data_dir: Path, datasets):
        self.path = Path(data_dir) / "workflow.db"
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.datasets = datasets
        with self._connect() as conn:
            conn.executescript(SCHEMA)
            self._migrate(conn)
            conn.commit()

    @staticmethod
    def _migrate(conn):
        """补新列：旧 workflow.db 直接沿用，已有行动项一个都不动。"""
        for table, columns in OPTIONAL_COLUMNS.items():
            existing = {row[1] for row in conn.execute(f"PRAGMA table_info({table})").fetchall()}
            for column, ddl in columns.items():
                if existing and column not in existing:
                    conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {ddl}")

    @contextmanager
    def _connect(self):
        """用完必须关连接：Windows 上不关会导致临时目录/备份文件无法删除。"""
        conn = sqlite3.connect(str(self.path), timeout=15)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")
        try:
            yield conn
        finally:
            conn.close()

    # ------------------------------------------------------------ 基线
    def _reference_date(self, dataset) -> date:
        return date.fromisoformat(dataset["reference_date"])

    def _baseline(self, dataset, product: str | None, dimension: str | None,
                  group_value: str | None, days: int = 7) -> dict:
        """建单时把当时的水平钉下来，后面复验拿它对账，避免「越改基线越漂」。"""
        end = self._reference_date(dataset)
        start = max(date.fromisoformat(dataset["start_date"]), end - timedelta(days=days))
        start_s, end_s = start.isoformat(), end.isoformat()
        with analytics.read_connection(path=self.datasets.path(dataset["id"])) as read:
            if product and dimension and group_value:
                rows = analytics._group_rows(read, product, start_s, end_s, dimension)
                hit = next((r for r in rows if r["group_value"] == group_value), None)
                inspected = hit["inspected"] if hit else 0
                passed = hit["passed"] if hit else 0
            elif product:
                totals = analytics._totals(read, product, start_s, end_s)
                inspected, passed = totals["inspected"], totals["passed"]
            else:
                # 跨产品信号：走同一套口径（attempt=1 + 左闭右开），
                # 不要另写一条 SQL——那会让基线比其他地方的 FPY 系统性偏高。
                totals = analytics.totals_multi(read, dataset.get("products") or [], start_s, end_s)
                inspected, passed = totals["inspected"], totals["passed"]
        low, high = analytics.wilson_interval(passed, inspected)
        return {"window": {"start": start_s, "end": end_s, "days": days},
                "inspected": inspected, "passed": passed,
                "yield": round(passed / inspected, 4) if inspected else None,
                "ci": [round(low, 4), round(high, 4)], "captured_at": _now(),
                "dataset_id": dataset["id"], "dataset_version": dataset.get("version")}

    # ------------------------------------------------------------ 告警池
    def scan(self, dataset_id: str, *, days: int = 7) -> dict:
        """跑一遍确定性规则，把新信号收进告警池；同一信号只累积命中次数，不重复刷屏。"""
        result = self.datasets.radar(dataset_id, days=days)
        created, refreshed = [], 0
        now = _now()
        with self._connect() as conn:
            for finding in result["findings"]:
                signature = finding["id"]
                # 维度信息直接来自规则引擎，不再从 id 字符串里 split 反推：
                # `defect-uncategorized-A`.split("-")[1] 会把产品识别成 uncategorized。
                meta = json.dumps({
                    "dimension": finding.get("dimension"), "group_value": finding.get("group_value"),
                    "delta_pp": finding.get("delta_pp"), "p_value": finding.get("p_value"),
                    "q_value": finding.get("q_value"), "loss": finding.get("loss"),
                    "tested": finding.get("tested"), "fdr_note": finding.get("fdr_note"),
                }, ensure_ascii=False)
                row = conn.execute(
                    "SELECT id, hit_count FROM alerts WHERE dataset_id=? AND signature=?",
                    (dataset_id, signature)).fetchone()
                if row:
                    conn.execute(
                        "UPDATE alerts SET last_seen=?, hit_count=hit_count+1, severity=?, title=?,"
                        " detail=?, action=?, meta=? WHERE id=?",
                        (now, finding["severity"], finding["title"], finding["detail"],
                         finding["action"], meta, row["id"]))
                    refreshed += 1
                    continue
                alert_id = _new_id("alert")
                conn.execute(
                    "INSERT INTO alerts(id, dataset_id, signature, severity, category, title, detail,"
                    " action, question, product, first_seen, last_seen, hit_count, state, meta)"
                    " VALUES(?,?,?,?,?,?,?,?,?,?,?,?,1,'new',?)",
                    (alert_id, dataset_id, signature, finding["severity"], finding["category"],
                     finding["title"], finding["detail"], finding["action"], finding.get("question"),
                     finding.get("product"), now, now, meta))
                created.append(alert_id)
            conn.commit()
            # 已自动建单的告警标记一下，界面上不再催
            conn.execute(
                "UPDATE alerts SET state='converted' WHERE action_item_id IS NOT NULL AND state='new'")
        return {"scanned": len(result["findings"]), "created": len(created),
                "refreshed": refreshed, "alerts": self.alerts(dataset_id),
                "counts": result["counts"], "summary": result["summary"]}

    def alerts(self, dataset_id: str, *, states: tuple[str, ...] = ("new", "converted")) -> list[dict]:
        with self._connect() as conn:
            rows = conn.execute(
                f"SELECT * FROM alerts WHERE dataset_id=? AND state IN ({','.join('?' * len(states))})"
                " ORDER BY CASE severity WHEN 'high' THEN 0 WHEN 'medium' THEN 1 ELSE 2 END, last_seen DESC",
                (dataset_id, *states)).fetchall()
        alerts = []
        for row in rows:
            item = dict(row)
            try:
                item["meta"] = json.loads(item.get("meta") or "{}")
            except (TypeError, ValueError):
                item["meta"] = {}
            alerts.append(item)
        return alerts

    def dismiss_alert(self, alert_id: str) -> dict:
        with self._connect() as conn:
            conn.execute("UPDATE alerts SET state='dismissed' WHERE id=?", (alert_id,))
            conn.commit()
        return {"ok": True, "id": alert_id}

    # ------------------------------------------------------------ 行动项
    def create_item(self, dataset_id: str, payload: dict) -> dict:
        dataset = self.datasets.repository.dataset(dataset_id)
        alert = None
        signature = payload.get("signature")
        if signature:
            with self._connect() as conn:
                row = conn.execute("SELECT * FROM alerts WHERE dataset_id=? AND signature=?",
                                   (dataset_id, signature)).fetchone()
                alert = dict(row) if row else None
        title = payload.get("title") or (alert["title"] if alert else "手工建立的异常项")
        detail = payload.get("detail") or (alert["detail"] if alert else "")
        severity = payload.get("severity") or (alert["severity"] if alert else "medium")
        category = payload.get("category") or (alert["category"] if alert else "manual")
        product = payload.get("product") or (alert["product"] if alert else None)
        dimension = payload.get("dimension")
        group_value = payload.get("group_value")
        loss = None
        if alert and not dimension:
            # 维度信息优先取规则引擎写进来的结构化元数据（meta），
            # 老告警没有 meta 时按签名前缀兜底，且不再用 split("-")[1] 取产品。
            try:
                meta = json.loads(alert.get("meta") or "{}")
            except (TypeError, ValueError):
                meta = {}
            dimension = meta.get("dimension")
            group_value = meta.get("group_value")
            loss = meta.get("loss")
            if not dimension:
                signature = alert["signature"]
                prefix, _, rest = signature.partition("-")
                tail = rest.rsplit("-", 1)[-1] if rest else None
                mapping = {"op": "operation_id", "eq": "equipment_id",
                           "shift": "shift", "defect": "defect_code"}
                if prefix in mapping and rest:
                    dimension, group_value = mapping[prefix], tail
                    if prefix == "defect" and product and tail == product:
                        dimension = group_value = None
        due = payload.get("due_date") or (self._reference_date(dataset) + timedelta(days=14)).isoformat()
        item_id = _new_id("act")
        now = _now()
        baseline = self._baseline(dataset, product, dimension, group_value)
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO action_items(id, dataset_id, dataset_name, signature, title, detail, severity,"
                " category, product, dimension, group_value, owner, team, due_date, status, root_cause,"
                " containment, corrective, baseline_json, created_at, updated_at, source_key)"
                " VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (item_id, dataset_id, dataset.get("name"), signature, title, detail, severity, category,
                 product, dimension, group_value, payload.get("owner"), payload.get("team"), due,
                 "open", payload.get("root_cause"), payload.get("containment"), payload.get("corrective"),
                 json.dumps(baseline, ensure_ascii=False), now, now, dataset.get("source_key")))
            if alert:
                conn.execute("UPDATE alerts SET action_item_id=?, state='converted' WHERE id=?",
                             (item_id, alert["id"]))
            conn.execute("INSERT INTO action_logs(id, item_id, at, author, kind, text) VALUES(?,?,?,?,?,?)",
                         (_new_id("log"), item_id, now, payload.get("owner") or "系统", "create",
                          f"建立行动项，基线一次通过率 {baseline['yield']:.1%}" if baseline["yield"] is not None
                          else "建立行动项（基线样本不足）"))
            if loss:
                conn.execute("INSERT INTO action_logs(id, item_id, at, author, kind, text) VALUES(?,?,?,?,?,?)",
                             (_new_id("log"), item_id, now, "系统", "note",
                              f"建单时估算的月度质量损失约 ¥{float(loss):,.0f}（按数据集成本参数折算）"))
            conn.commit()
        return self.item(item_id)

    def item(self, item_id: str) -> dict:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM action_items WHERE id=?", (item_id,)).fetchone()
            if not row:
                raise KeyError(item_id)
            item = dict(row)
            item["logs"] = [dict(r) for r in conn.execute(
                "SELECT * FROM action_logs WHERE item_id=? ORDER BY at", (item_id,)).fetchall()]
        item["baseline"] = json.loads(item.pop("baseline_json") or "{}")
        item["verify"] = json.loads(item.pop("verify_json") or "{}") if item.get("verify_json") else None
        item.pop("verify_json", None)
        item["status_label"] = STATUS_LABEL.get(item["status"], item["status"])
        return item

    def items(self, dataset_id: str | None = None, *, status: str | None = None) -> list[dict]:
        query = "SELECT * FROM action_items"
        clauses, params = [], []
        if dataset_id:
            clauses.append("dataset_id=?")
            params.append(dataset_id)
        if status:
            clauses.append("status=?")
            params.append(status)
        if clauses:
            query += " WHERE " + " AND ".join(clauses)
        query += " ORDER BY CASE severity WHEN 'high' THEN 0 WHEN 'medium' THEN 1 ELSE 2 END, due_date"
        with self._connect() as conn:
            rows = conn.execute(query, params).fetchall()
        out = []
        today = date.today().isoformat()
        for row in rows:
            item = dict(row)
            item["baseline"] = json.loads(item.pop("baseline_json") or "{}")
            item["verify"] = json.loads(item.pop("verify_json") or "{}") if item.get("verify_json") else None
            item.pop("verify_json", None)
            item["status_label"] = STATUS_LABEL.get(item["status"], item["status"])
            item["overdue"] = bool(item["due_date"] and item["due_date"] < today
                                   and item["status"] != "closed")
            out.append(item)
        return out

    def board(self, dataset_id: str) -> dict:
        items = self.items(dataset_id)
        columns = {status: [i for i in items if i["status"] == status] for status in STATUS_FLOW}
        overdue = [i for i in items if i["overdue"]]
        return {"columns": columns, "labels": STATUS_LABEL, "total": len(items),
                "overdue": overdue, "open_count": sum(1 for i in items if i["status"] != "closed")}

    def update_item(self, item_id: str, payload: dict, *, author: str | None = None) -> dict:
        fields, params = [], []
        for key in ("title", "detail", "severity", "owner", "team", "due_date",
                    "root_cause", "containment", "corrective", "status", "disposition"):
            if key in payload and payload[key] is not None:
                fields.append(f"{key}=?")
                params.append(payload[key])
        if not fields:
            return self.item(item_id)
        fields.append("updated_at=?")
        params.append(_now())
        if payload.get("status") == "closed":
            fields.append("closed_at=?")
            params.append(_now())
        params.append(item_id)
        with self._connect() as conn:
            conn.execute(f"UPDATE action_items SET {', '.join(fields)} WHERE id=?", params)
            if payload.get("note") or payload.get("status"):
                note = payload.get("note") or f"状态变更为「{STATUS_LABEL.get(payload.get('status'), '')}」"
                conn.execute(
                    "INSERT INTO action_logs(id, item_id, at, author, kind, text) VALUES(?,?,?,?,?,?)",
                    (_new_id("log"), item_id, _now(), author or payload.get("owner") or "系统",
                     "status" if payload.get("status") else "note", note))
            conn.commit()
        return self.item(item_id)

    def add_log(self, item_id: str, text: str, *, author: str | None = None, kind: str = "note") -> dict:
        with self._connect() as conn:
            conn.execute("INSERT INTO action_logs(id, item_id, at, author, kind, text) VALUES(?,?,?,?,?,?)",
                         (_new_id("log"), item_id, _now(), author or "系统", kind, text))
            conn.execute("UPDATE action_items SET updated_at=? WHERE id=?", (_now(), item_id))
            conn.commit()
        return self.item(item_id)

    def _latest_dataset(self, item: dict) -> dict:
        """复验要读最新版本的数据，而不是建单时那份快照。

        以前这里固定用 `item["dataset_id"]`：新数据传上来会变成另一个 dataset_id，
        于是复验窗口和建单基线窗口完全重合 → p=1 → 永远「未见变化」，
        闭环安静地失效，而且没有任何报错。改法：按 source_key 取同一条数据线的
        最新版本（同名台账每天重新导入时 version 会递增）。
        """
        current = self.datasets.repository.dataset(item["dataset_id"])
        source_key = item.get("source_key") or current.get("source_key")
        if not source_key:
            return current
        siblings = [d for d in self.datasets.repository.datasets() if d.get("source_key") == source_key]
        if not siblings:
            return current
        return max(siblings, key=lambda d: (d.get("version") or 0, d.get("created_at") or ""))

    def verify_item(self, item_id: str, *, days: int = 7) -> dict:
        """到期复验：重算当前水平，和建单基线做显著性检验，给出可关闭/不可关闭的判定。"""
        item = self.item(item_id)
        dataset = self._latest_dataset(item)
        current = self._baseline(dataset, item["product"], item["dimension"], item["group_value"], days=days)
        base = item["baseline"]
        test = analytics.two_proportion_test(
            current["passed"], current["inspected"],
            base.get("passed", 0), base.get("inspected", 0))
        if not current["inspected"] or not base.get("inspected"):
            disposition = "insufficient"
        elif current["yield"] is None or base.get("yield") is None:
            disposition = "insufficient"
        elif not test["significant"]:
            disposition = "unchanged"
        elif current["yield"] > base["yield"]:
            disposition = "improved"
        else:
            disposition = "worse"
        data_note = (f"复验用的是最新一版数据「{dataset.get('name')}」第 {dataset.get('version')} 版"
                     if dataset["id"] != item["dataset_id"] else "复验用的是建单时的那份数据")
        verdict = {
            "checked_at": _now(), "window": current["window"],
            "baseline_yield": base.get("yield"), "current_yield": current["yield"],
            "delta_pp": round((current["yield"] - base["yield"]) * 100, 2)
            if current["yield"] is not None and base.get("yield") is not None else None,
            "p_value": test["p_value"], "significant": test["significant"],
            "current_inspected": current["inspected"], "baseline_inspected": base.get("inspected"),
            "disposition": disposition, "disposition_label": DISPOSITION_LABEL[disposition],
            "dataset_id": dataset["id"], "dataset_version": dataset.get("version"),
            "note": (("复验窗口和建单时还是同一段数据，没有新数据进来；这次判定只反映已有数据。"
                      if current["window"] == base.get("window") else
                      "拿建单时的水平，和最近这段数据做了对比。") + " " + data_note),
        }
        new_status = "closed" if disposition == "improved" else "verifying"
        with self._connect() as conn:
            conn.execute(
                "UPDATE action_items SET verify_json=?, disposition=?, status=?, updated_at=?,"
                " closed_at=CASE WHEN ?='closed' THEN ? ELSE closed_at END WHERE id=?",
                (json.dumps(verdict, ensure_ascii=False), disposition, new_status, _now(),
                 new_status, _now(), item_id))
            conn.execute("INSERT INTO action_logs(id, item_id, at, author, kind, text) VALUES(?,?,?,?,?,?)",
                         (_new_id("log"), item_id, _now(), "系统", "verify",
                          f"复验：建单时 {round(verdict['baseline_yield'] * 100, 2) if verdict['baseline_yield'] is not None else '样本不足'}% → "
                          f"现在 {round(verdict['current_yield'] * 100, 2) if verdict['current_yield'] is not None else '样本不足'}%，"
                          f"判定「{verdict['disposition_label']}」"))
            conn.commit()
        return self.item(item_id)

    # ------------------------------------------------------------ 设备维保
    def maintenance(self, dataset_id: str, equipment_id: str | None = None) -> list[dict]:
        query = "SELECT * FROM maintenance WHERE dataset_id=?"
        params: list = [dataset_id]
        if equipment_id:
            query += " AND equipment_id=?"
            params.append(equipment_id)
        query += " ORDER BY event_date, equipment_id"
        with self._connect() as conn:
            return [dict(row) for row in conn.execute(query, params).fetchall()]

    def add_maintenance(self, dataset_id: str, payload: dict) -> dict:
        payload = {"equipment_id": payload.get("equipment_id"), "event_date": payload.get("event_date"),
                   "kind": payload.get("kind") or "维护保养", "note": payload.get("note")}
        if not payload["equipment_id"] or not payload["event_date"]:
            raise ValueError("设备和日期都必须填写")
        if payload["kind"] not in MAINTENANCE_KINDS:
            raise ValueError(f"事件类型只支持：{'、'.join(MAINTENANCE_KINDS)}")
        record = {"id": _new_id("mt"), "dataset_id": dataset_id, **payload, "created_at": _now()}
        with self._connect() as conn:
            conn.execute(
                "INSERT OR REPLACE INTO maintenance(id, dataset_id, equipment_id, event_date, kind, note, created_at)"
                " VALUES(:id,:dataset_id,:equipment_id,:event_date,:kind,:note,:created_at)", record)
            conn.commit()
        return record

    def delete_maintenance(self, record_id: str) -> dict:
        with self._connect() as conn:
            conn.execute("DELETE FROM maintenance WHERE id=?", (record_id,))
            conn.commit()
        return {"ok": True, "id": record_id}

    # ------------------------------------------------------------ 变更点对齐
    def change_events(self, dataset_id: str, *, days: int = 21, window: int = 7) -> dict:
        """把「维保 / 校准 / 换型」事件和良率曲线对上。

        车间最典型的两个误判：「量具漂了被当成质量恶化」和「换型没调好，两小时后
        才发现批量不良」。这两件事都不需要新数据，只需要在事件前后各取一个窗口做
        两比例检验，再把良率拐点和事件时间对齐。
        """
        dataset = self.datasets.repository.dataset(dataset_id)
        records = self.maintenance(dataset_id)
        with analytics.read_connection(path=self.datasets.path(dataset_id)) as conn:
            events = []
            for record in records:
                result = analytics.equipment_before_after(
                    conn, record["equipment_id"], record["event_date"], days=window)
                events.append({**record, **result, "verdict_label": CHANGE_VERDICT.get(result["verdict"], result["verdict"])})
            end = date.fromisoformat(dataset["reference_date"])
            start = max(date.fromisoformat(dataset["start_date"]), end - timedelta(days=days))
            points = {}
            for product in dataset.get("products") or []:
                points[product] = analytics.changepoints(
                    conn, product, start.isoformat(), end.isoformat())
        alignments = []
        for product, result in points.items():
            for point in result["points"]:
                point_day = date.fromisoformat(point["date"])
                near = [event for event in events
                        if abs((date.fromisoformat(event["event_date"]) - point_day).days) <= 3]
                alignments.append({
                    "product": product, **point,
                    "events": [{key: event.get(key) for key in
                                ("id", "equipment_id", "event_date", "kind", "note",
                                 "delta_pp", "p_value", "verdict", "verdict_label")} for event in near],
                })
        return {"dataset_id": dataset_id, "events": events,
                "changepoints": [{"product": product, **point} for product, result in points.items()
                                 for point in result["points"]],
                "alignments": alignments, "window_days": window,
                "note": ("拿事件前后各 7 天的合格率做对比，再把良率明显变化的日期和事件时间对上。"
                         "时间挨得近不等于一定是这个原因，最终还要靠现场确认。")}
