"""Dataset lifecycle: validation, immutable snapshots, preview and metric access."""
import hashlib
import json
import sqlite3
import threading
from datetime import date, timedelta
from pathlib import Path
from uuid import uuid4

from quality_agent.db import read_connection
from quality_agent.metrics import query_metrics
from quality_agent.schemas import MetricQuery
from quality_agent.seed import INSERT, SCHEMA

from . import analytics, importer
from .connectors import ConnectorRegistry, SourceBatch
from .contracts import InspectionEvent
from .storage import Repository, now

# 旧快照缺的可选维度列：升级时按空值补齐（不改动任何既有检测事实）
OPTIONAL_COLUMNS = {"defect_code": "TEXT NOT NULL DEFAULT ''", "shift": "TEXT NOT NULL DEFAULT ''"}


class DatasetService:
    def __init__(self, repository: Repository, connectors: ConnectorRegistry):
        self.repository = repository
        self.connectors = connectors
        self.directory = repository.data_dir / "datasets"
        self.directory.mkdir(exist_ok=True)
        self._lock = threading.Lock()
        self._migrated: set[str] = set()

    def bootstrap(self):
        """启动自检只补齐历史快照的列，不预置任何数据：新账号进来是空的。"""
        for dataset in self.repository.datasets():
            self._ensure_columns(dataset["id"])

    def _ensure_columns(self, dataset_id):
        """把旧版本快照补上新维度列，让升级后的分析对历史数据同样可用。"""
        if dataset_id in self._migrated:
            return
        path = self.directory / f"{dataset_id}.db"
        if path.exists():
            conn = sqlite3.connect(path)
            try:
                existing = {row[1] for row in conn.execute("PRAGMA table_info(inspection_events)")}
                for column, ddl in OPTIONAL_COLUMNS.items():
                    if existing and column not in existing:
                        conn.execute(f"ALTER TABLE inspection_events ADD COLUMN {column} {ddl}")
                conn.commit()
            finally:
                conn.close()
        self._migrated.add(dataset_id)

    def sync(self, source_id, cursor=None):
        batch = self.connectors.get(source_id).fetch(cursor)
        return {"dataset": self.publish(batch), "next_cursor": batch.next_cursor}

    def publish(self, batch: SourceBatch):
        records, seen, first_attempts = [], set(), set()
        for raw in batch.records:
            if len(records) >= 100000:
                raise ValueError("单次数据快照最多支持 100000 条记录")
            event = InspectionEvent.model_validate(raw).model_dump(mode="json")
            key = (event["unit_id"], event["operation_id"], event["attempt"])
            if key in seen:
                raise ValueError(f"检测记录重复：{key}")
            seen.add(key)
            if event["attempt"] == 1:
                first_attempts.add(key[:2])
            records.append(event)
        if not records:
            raise ValueError("数据源未返回记录")
        if any((e["unit_id"], e["operation_id"]) not in first_attempts for e in records):
            raise ValueError("复测记录必须包含对应的首次检测记录")
        records.sort(key=lambda e: (e["unit_id"], e["operation_id"], e["attempt"]))
        fingerprint = hashlib.sha256((batch.source_key + json.dumps(records, sort_keys=True)).encode()).hexdigest()
        with self._lock:
            existing = next((d for d in self.repository.datasets() if d["fingerprint"] == fingerprint), None)
            if existing:
                return existing
            dataset_id = uuid4().hex
            path = self.directory / f"{dataset_id}.db"
            try:
                conn = sqlite3.connect(path)
                try:
                    with conn:
                        conn.execute(SCHEMA)
                        conn.executemany(INSERT, [{"event_id": i + 1, **row} for i, row in enumerate(records)])
                        conn.execute("CREATE INDEX events_scope ON inspection_events(product_id, event_date, operation_id, equipment_id)")
                        conn.execute("CREATE INDEX events_dim ON inspection_events(operation_id, equipment_id, defect_code)")
                finally:
                    conn.close()
                maximum = max(e["event_date"] for e in records)
                minimum = min(e["event_date"] for e in records)
                end = date.fromisoformat(maximum) + timedelta(days=1)
                suggested_start = max(date.fromisoformat(minimum), end - timedelta(days=7))
                dataset = {
                    "id": dataset_id, "name": batch.name, "source_key": batch.source_key,
                    "fingerprint": fingerprint, "version": 1 + sum(d["source_key"] == batch.source_key for d in self.repository.datasets()),
                    "simulated": batch.simulated, "created_at": now(), "event_count": len(records),
                    "first_attempt_count": len(first_attempts), "retest_count": len(records) - len(first_attempts),
                    "start_date": minimum, "end_date": maximum, "reference_date": end.isoformat(),
                    "suggested_start": suggested_start.isoformat(), "suggested_end_exclusive": end.isoformat(),
                    "products": sorted({e["product_id"] for e in records}),
                    "operations": sorted({e["operation_id"] for e in records}),
                    "equipment": sorted({e["equipment_id"] for e in records}),
                    "defects": sorted({e.get("defect_code") for e in records if e.get("defect_code")}),
                    "shifts": sorted({e.get("shift") for e in records if e.get("shift")}),
                }
                dataset.update(batch.meta or {})
                return self.repository.add_dataset(dataset)
            except Exception:
                path.unlink(missing_ok=True)
                raise

    # ------------------------------------------------------------ 取数
    def path(self, dataset_id):
        self.repository.dataset(dataset_id)
        return self.directory / f"{dataset_id}.db"

    def _validated(self, dataset_id, request: MetricQuery):
        """按快照里真实存在的维度取值校验范围，报错时直接告诉用户有哪些可选值。"""
        dataset = self.repository.dataset(dataset_id)
        if request.product_id not in (dataset.get("products") or []):
            raise ValueError(f"该数据集没有产品「{request.product_id}」，可选：{'、'.join(dataset.get('products') or ['无'])}")
        if request.operation_id and request.operation_id not in (dataset.get("operations") or []):
            raise ValueError(f"该数据集没有工序「{request.operation_id}」，可选：{'、'.join(dataset.get('operations') or ['无'])}")
        if request.equipment_id and request.equipment_id not in (dataset.get("equipment") or []):
            raise ValueError(f"该数据集没有设备「{request.equipment_id}」，可选：{'、'.join(dataset.get('equipment') or ['无'])}")
        start = date.fromisoformat(dataset["start_date"])
        end = date.fromisoformat(dataset["end_date"])
        if request.start_date > end or request.end_date_exclusive <= start:
            raise ValueError(f"所选时间不在数据范围内（{dataset['start_date']} ~ {dataset['end_date']}）")
        return dataset

    def preview(self, dataset_id, *, page=1, page_size=20, product=None, operation=None):
        filters, params = [], []
        for field, value in (("product_id", product), ("operation_id", operation)):
            if value:
                filters.append(f"{field}=?")
                params.append(value)
        where = " WHERE " + " AND ".join(filters) if filters else ""
        with read_connection(path=self.path(dataset_id)) as conn:
            total = conn.execute("SELECT COUNT(*) FROM inspection_events" + where, params).fetchone()[0]
            rows = conn.execute("SELECT * FROM inspection_events" + where + " ORDER BY event_date DESC, event_id LIMIT ? OFFSET ?",
                                [*params, page_size, (page - 1) * page_size]).fetchall()
        return {"rows": [dict(row) for row in rows], "total": total, "page": page, "page_size": page_size}

    def metrics(self, dataset_id, request: MetricQuery):
        self._validated(dataset_id, request)
        return query_metrics(request, db_path=self.path(dataset_id))

    def trend(self, dataset_id, request: MetricQuery):
        filters = ["product_id=?", "attempt=1", "event_date>=?", "event_date<?"]
        params = [request.product_id, request.start_date.isoformat(), request.end_date_exclusive.isoformat()]
        for field in ("operation_id", "equipment_id"):
            if getattr(request, field):
                filters.append(f"{field}=?")
                params.append(getattr(request, field))
        with read_connection(path=self.path(dataset_id)) as conn:
            rows = conn.execute("SELECT event_date, operation_id, COUNT(*) AS inspected, SUM(result='PASS') AS passed FROM inspection_events WHERE "
                                + " AND ".join(filters) + " GROUP BY event_date, operation_id ORDER BY event_date, operation_id", params).fetchall()
        return [dict(row) | {"yield": row["passed"] / row["inspected"]} for row in rows]

    # ------------------------------------------------------------ 分析
    def dashboard(self, dataset_id, *, days=14):
        self._ensure_columns(dataset_id)
        return analytics.compute(self.repository.dataset(dataset_id), self.path(dataset_id), "dashboard", days=days)

    def radar(self, dataset_id, *, days=7):
        self._ensure_columns(dataset_id)
        return analytics.compute(self.repository.dataset(dataset_id), self.path(dataset_id), "radar", days=days)

    def daily_report(self, dataset_id, *, day=None):
        self._ensure_columns(dataset_id)
        return analytics.compute(self.repository.dataset(dataset_id), self.path(dataset_id), "daily-report", day=day)

    def copq(self, dataset_id, *, days=14):
        self._ensure_columns(dataset_id)
        return analytics.compute(self.repository.dataset(dataset_id), self.path(dataset_id), "copq", days=days)

    def escape(self, dataset_id, *, product, start, end):
        self._ensure_columns(dataset_id)
        return analytics.compute(self.repository.dataset(dataset_id), self.path(dataset_id), "escape",
                                 product=product, start=start, end=end)

    def morning_brief(self, dataset_id, *, days=7, open_actions=None):
        self._ensure_columns(dataset_id)
        return analytics.compute(self.repository.dataset(dataset_id), self.path(dataset_id), "morning-brief",
                                 days=days, open_actions=open_actions)

    def config(self, dataset_id) -> dict:
        return analytics.quality_config(self.repository.dataset(dataset_id))

    def update_config(self, dataset_id, patch: dict) -> dict:
        """设置目标值与成本参数；传 None 表示清除该项。"""
        dataset = self.repository.dataset(dataset_id)
        config = dict(dataset.get("config") or {})
        for section in ("targets", "cost"):
            if section in patch:
                current = dict(config.get(section) or {})
                for key, value in (patch[section] or {}).items():
                    if value is None:
                        current.pop(key, None)
                    else:
                        current[key] = value
                config[section] = current
        updated = self.repository.update_dataset(dataset_id, {"config": config})
        return analytics.quality_config(updated)

    def export_csv(self, dataset_id, *, product=None, start=None, end=None):
        self._ensure_columns(dataset_id)
        return analytics.compute(self.repository.dataset(dataset_id), self.path(dataset_id), "export",
                                 product=product, start=start, end=end)

    # ------------------------------------------------------------ 导入
    def _snapshot_records(self, dataset_id) -> list[dict]:
        """把一份快照读回成记录列表（增量合并要用）。"""
        columns = ["unit_id", "product_id", "operation_id", "equipment_id", "batch_id",
                   "event_date", "attempt", "result"]
        with read_connection(path=self.path(dataset_id)) as conn:
            extra = [c for c in ("defect_code", "shift") if c in analytics._columns(conn)]
            rows = conn.execute(
                f"SELECT {', '.join(columns + extra)} FROM inspection_events").fetchall()
        return [{**{key: row[key] for key in columns},
                 "defect_code": (row["defect_code"] if "defect_code" in extra else "") or "",
                 "shift": (row["shift"] if "shift" in extra else "") or ""} for row in rows]

    def latest_of_source(self, source_key: str, *, exclude: str | None = None) -> dict | None:
        """同一条数据线的最新版本（同名台账每天重新导入时用）。"""
        candidates = [d for d in self.repository.datasets()
                      if d.get("source_key") == source_key and d["id"] != exclude]
        if not candidates:
            return None
        return max(candidates, key=lambda d: (d.get("version") or 0, d.get("created_at") or ""))

    def import_table(self, data: bytes, filename: str, *, name=None, mapping=None, skip_invalid=False,
                     dry_run=False, append=False):
        """上传 → 解析 → 映射 → 校验 →（确认后）入库。

        暂不合格的表格先返回体检报告，用户在界面上校正列映射后再次提交，
        避免「一次导入失败就再也搞不清哪里错了」。

        append=True 时与同名数据集的最新版本合并：车间每天从 MES 导一份当天的
        台账，文件名通常不变，合并后趋势才是连续的、上一周期才有可比样本。
        合并仍产生新版本，历史报告照旧对得上当时那份数据。
        """
        parsed = importer.parse_upload(data, filename)
        guessed = importer.suggest_mapping(parsed["headers"])
        guessed.update({field: column for field, column in (mapping or {}).items() if column})
        report = importer.normalize(parsed, guessed)
        report.update({"filename": filename, "encoding": parsed["encoding"], "delimiter": parsed["delimiter"],
                       "dry_run": dry_run})
        if "records" in report:
            report["records"] = report["records"][:3]  # 只回传少量样本，避免响应过大
            report["record_count"] = report["stats"]["valid"]
        if report["missing_required"] or not report["ok"]:
            return report
        if dry_run:
            return report
        # 重新解析一次以拿到完整记录（normalize 的返回被裁剪过）
        full = importer.normalize(parsed, guessed)
        if not full["ok"]:
            return full
        source_key = "upload-" + filename.rsplit(".", 1)[0].strip().replace(" ", "-")[:80]
        records = list(full["records"])
        merged_from = None
        if append:
            previous = self.latest_of_source(source_key)
            if previous:
                existing = self._snapshot_records(previous["id"])
                slot = {(row["unit_id"], row["operation_id"], row["attempt"]): row for row in existing}
                slot.update({(row["unit_id"], row["operation_id"], row["attempt"]): row for row in records})
                records = list(slot.values())
                merged_from = {"dataset_id": previous["id"], "version": previous.get("version"),
                               "records": len(existing)}
                report["appended_to"] = merged_from
        if len(records) > 100000:
            raise ValueError(f"合并后记录数 {len(records)} 超过单快照上限 100000 条，"
                             "请按时间段拆分导入，或改用多次小文件上传。")
        batch = SourceBatch(name=(name or filename.rsplit(".", 1)[0])[:80], source_key=source_key,
                            records=records, simulated=False,
                            meta={"origin": {"kind": "upload", "filename": filename},
                                  "defects": full["stats"]["defects"], "shifts": full["stats"]["shifts"],
                                  "merged_from": merged_from})
        dataset = self.publish(batch)
        report["dataset"] = dataset
        report["record_count"] = len(records)
        report["duplicated"] = dataset["event_count"] != len(records)
        return report

    def health(self, dataset_id):
        """数据体检：在出结论之前先检查数据本身是否站得住。

        全部用确定性 SQL 计算，不调用模型；输出健康分 + 逐项结论，
        前端据此提示「这份数据能不能支撑一次可信的分析」。
        """
        self._ensure_columns(dataset_id)
        dataset = self.repository.dataset(dataset_id)
        with read_connection(path=self.path(dataset_id)) as conn:
            overview = conn.execute(
                "SELECT COUNT(*) AS events,"
                " SUM(CASE WHEN attempt = 1 THEN 1 ELSE 0 END) AS first_events,"
                " COUNT(DISTINCT event_date) AS days,"
                " COUNT(DISTINCT unit_id) AS units"
                " FROM inspection_events").fetchone()
            duplicates = conn.execute(
                "SELECT COUNT(*) FROM (SELECT 1 FROM inspection_events"
                " GROUP BY unit_id, operation_id, attempt HAVING COUNT(*) > 1)").fetchone()[0]
            orphan_retests = conn.execute(
                "SELECT COUNT(*) FROM inspection_events r WHERE r.attempt > 1 AND NOT EXISTS ("
                " SELECT 1 FROM inspection_events f WHERE f.unit_id = r.unit_id"
                " AND f.operation_id = r.operation_id AND f.attempt = 1)").fetchone()[0]
            future_rows = conn.execute(
                "SELECT COUNT(*) FROM inspection_events WHERE event_date >= ?",
                (dataset["reference_date"],)).fetchone()[0]
            by_day = [dict(row) for row in conn.execute(
                "SELECT event_date, COUNT(*) AS inspected,"
                " SUM(CASE WHEN result = 'PASS' THEN 1 ELSE 0 END) AS passed"
                " FROM inspection_events WHERE attempt = 1"
                " GROUP BY event_date ORDER BY event_date").fetchall()]
            matrix = [dict(row) for row in conn.execute(
                "SELECT product_id, operation_id, COUNT(*) AS events"
                " FROM inspection_events WHERE attempt = 1"
                " GROUP BY product_id, operation_id ORDER BY product_id, operation_id").fetchall()]
            groups = [dict(row) for row in conn.execute(
                "SELECT product_id, operation_id, equipment_id, COUNT(*) AS inspected,"
                " SUM(CASE WHEN result = 'PASS' THEN 1 ELSE 0 END) AS passed"
                " FROM inspection_events WHERE attempt = 1"
                " GROUP BY product_id, operation_id, equipment_id"
                " HAVING COUNT(*) >= 30").fetchall()]

        for row in by_day:
            row["yield"] = row["passed"] / row["inspected"] if row["inspected"] else None

        # ---- 日期连续性 ----
        start = date.fromisoformat(dataset["start_date"])
        end = date.fromisoformat(dataset["end_date"])
        span = (end - start).days + 1
        present = {row["event_date"] for row in by_day}
        missing = [(start + timedelta(days=i)).isoformat()
                   for i in range(span) if (start + timedelta(days=i)).isoformat() not in present]

        # ---- 单日检测量突变（相对中位数）----
        counts = sorted(row["inspected"] for row in by_day)
        median = counts[len(counts) // 2] if counts else 0
        spikes = [row for row in by_day
                  if median and (row["inspected"] < median * 0.4 or row["inspected"] > median * 2.5)]
        thin = [row for row in by_day if 0 < row["inspected"] < 10]

        # ---- 覆盖矩阵缺口 ----
        combos = {(row["product_id"], row["operation_id"]) for row in matrix}
        gaps = [f"产品 {p} / {o} 工序"
                for p in dataset["products"] for o in dataset["operations"]
                if (p, o) not in combos]

        # ---- 通过率极端值（样本足够却全通或全废，通常是录入或口径问题）----
        extremes = [row for row in by_day
                    if row["inspected"] >= 20 and row["yield"] is not None
                    and (row["yield"] >= 0.999 or row["yield"] <= 0.001)]

        checks = []

        def add(check_id, name, status, detail, hint, count=0):
            checks.append({"id": check_id, "name": name, "status": status,
                           "detail": detail, "hint": hint, "count": count})

        add("duplicate", "重复记录", "fail" if duplicates else "pass",
            f"发现 {duplicates} 组重复检测记录" if duplicates else "单件编号 + 工序 + 检测次数无重复",
            "同一件同一道工序同一检测次数只应有一条记录，重复会放大分母。", duplicates)
        add("orphan_retest", "复测缺少首次记录", "fail" if orphan_retests else "pass",
            f"发现 {orphan_retests} 条复测找不到对应首次检测" if orphan_retests else "所有复测都有对应的首次检测",
            "缺首次记录会让复测无法判断是否为「返工后转好」，也会影响一次通过率口径。", orphan_retests)
        add("future_date", "日期越界", "fail" if future_rows else "pass",
            f"发现 {future_rows} 条记录的日期不早于数据参考日" if future_rows else "没有超出参考日的记录",
            "未来日期的记录通常是录入或时区问题，请核对该批数据来源。", future_rows)
        add("missing_day", "日期连续性", "fail" if missing else "pass",
            f"{span} 天中缺少 {len(missing)} 天（如 {missing[0]}）" if missing else f"覆盖 {span} 天，无缺失",
            "缺日会让「本期 vs 前期」的对比失真，请确认停线还是漏采。", len(missing))
        add("coverage", "产品 × 工序覆盖", "fail" if gaps else "pass",
            "、".join(gaps) + " 无检测记录" if gaps else f"{len(combos)} 个产品工序组合均有数据",
            "覆盖不全时按工序对比会误判为「下降」，实际是没有数据。", len(gaps))
        add("volume", "单日检测量突变", "warn" if spikes else "pass",
            f"{len(spikes)} 天的检测量与中位数（{median}）相差过大" if spikes else f"各日检测量围绕中位数 {median} 波动",
            "检测量骤降或骤增可能意味着漏采、重复上传或产线异常。", len(spikes))
        add("thin_sample", "小样本日期", "warn" if thin else "pass",
            f"{len(thin)} 天首次检测不足 10 件" if thin else "每日首次检测量均不少于 10 件",
            "样本过小的一次通过率波动大，不宜据此判断趋势。", len(thin))
        add("extreme_yield", "通过率极端值", "warn" if extremes else "pass",
            f"{len(extremes)} 天的通过率为 0% 或 100%" if extremes else "没有出现全通或全废的日期",
            "整日全通/全废常见于判定口径变化或数据接入错误，建议抽样复核。", len(extremes))
        retests = overview["events"] - overview["first_events"]
        retest_rate = retests / overview["first_events"] if overview["first_events"] else 0
        add("retest", "复测占比",
            "fail" if retest_rate > 0.35 else "warn" if retest_rate > 0.15 else "pass",
            f"复测 {retests} 条，相当于首次检测的 {retest_rate:.1%}",
            "复测占比过高往往意味着返工量大或判定标准反复，会让人误读真实的一次通过率。", retests)

        penalty = 0.0
        weights = {"duplicate": 30, "orphan_retest": 22, "future_date": 12}
        for check in checks:
            if check["status"] == "pass":
                continue
            # 警告项以前完全不扣分，导致「100 分」并不等于「9 项全过」；
            # 现在按半权重计入，分数才和体检结论对得上。
            weight = weights.get(check["id"])
            if weight is None:
                count = check["count"]
                weight = {"missing_day": min(20, 3 * count), "coverage": min(20, 8 * count),
                          "volume": min(12, 4 * count), "thin_sample": min(10, 3 * count),
                          "extreme_yield": min(9, 3 * count), "retest": 12}.get(check["id"], 0)
            penalty += weight * (1.0 if check["status"] == "fail" else 0.4)
        score = max(0, round(100 - penalty))
        grade = "优秀" if score >= 90 else "良好" if score >= 75 else "一般" if score >= 60 else "较差"
        failing = [c for c in checks if c["status"] != "pass"]
        summary = ("数据本身没有明显问题，可以直接用于分析。" if not failing else
                   f"发现 {len(failing)} 类问题，建议先处理「{failing[0]['name']}」再下结论。")

        # 数据没问题不等于没有质量信号：找出明显低于整体的产品/工序/设备组合，
        # 作为「值得优先分析」的线索（不计入健康分，避免与数据错误混淆）。
        insights = []
        inspected_total = sum(group["inspected"] for group in groups)
        if inspected_total:
            overall = sum(group["passed"] for group in groups) / inspected_total
            weakest = min(groups, key=lambda group: group["passed"] / group["inspected"])
            weak_yield = weakest["passed"] / weakest["inspected"]
            if overall - weak_yield >= 0.05:
                insights.append({
                    "title": (f"{weakest['product_id']} 产品 / {weakest['operation_id']} 工序 / "
                              f"{weakest['equipment_id']} 设备明显偏低"),
                    "detail": (f"一次通过率 {weak_yield:.1%}，比整体（{overall:.1%}）低 "
                               f"{(overall - weak_yield) * 100:.1f} 个百分点，样本 {weakest['inspected']} 件。"),
                    "hint": "这是质量信号而不是数据错误：可在工作台针对该组合发起分析，并结合设备与批次记录核查。",
                })

        return {
            "dataset_id": dataset_id, "score": score, "grade": grade,
            "summary": summary, "checks": checks, "insights": insights,
            "stats": {"events": overview["events"], "first_events": overview["first_events"],
                      "days": overview["days"], "units": overview["units"],
                      "span_days": span, "products": len(dataset["products"]),
                      "operations": len(dataset["operations"])},
            "daily": by_day, "coverage": matrix,
        }
