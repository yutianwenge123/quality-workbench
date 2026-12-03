"""产线设备主数据 → 可分析的检测事件数据集。

两类数据本质不同：
- 产线设备管理（主数据）：厂房 → 产线 → 工位 → 设备 → 工序/检测项，描述“产线应该长什么样”；
- 数据中心（事件数据）：一条条检测记录（单元/工序/设备/批次/日期/结果），描述“实际发生了什么”。

主数据本身没有检测结果，算不了一次通过率。所以这里按主数据生成一份可直接分析的
检测数据集，并把自定义的工序/设备映射到引擎规范编码 S1/S2、E1/E2，
同时保留原始名称用于界面展示。这样“自定义产线”与“样本数据”走完全相同的查询与分析链路。
"""
from __future__ import annotations

import hashlib
import random
from dataclasses import dataclass
from datetime import date, timedelta

from .connectors import SourceBatch

MAX_OPERATIONS = 20  # 引擎规范编码 S1..S20（通用化后不再限制两道工序）
MAX_EQUIPMENT = 20   # 引擎规范编码 E1..E20
DEFAULT_DAYS = 14
UNITS_PER_DAY = 40


@dataclass
class FactoryMapping:
    operations: dict[str, str]
    equipment: dict[str, str]
    products: dict[str, str]
    abnormal: dict[str, str]
    skipped_operations: int = 0
    skipped_equipment: int = 0

    def as_dict(self) -> dict:
        return {
            "operations": self.operations,
            "equipment": self.equipment,
            "products": self.products,
            "abnormal": self.abnormal,
            "skipped_operations": self.skipped_operations,
            "skipped_equipment": self.skipped_equipment,
            "note": "自定义工序/设备按录入顺序映射到规范编码 S1/S2、E1/E2；产品编码固定为 A/B。",
        }


def _iter_devices(factory: dict):
    for line in factory.get("production_line_list") or []:
        for station in line.get("work_station_list") or []:
            for device in station.get("device_list") or []:
                yield line, station, device


def build_mapping(factory: dict) -> FactoryMapping:
    """按录入顺序把工序/设备映射为 S1/S2、E1/E2，并挑出用于演示异常的组合。"""
    processes: list[str] = []
    devices: list[str] = []
    for _line, _station, device in _iter_devices(factory):
        name = (device.get("device_name") or device.get("device_id") or "").strip() or "未命名设备"
        if name not in devices:
            devices.append(name)
        for process in device.get("process_list") or []:
            process_name = (process.get("process_name") or "").strip() or "未命名工序"
            if process_name not in processes:
                processes.append(process_name)
    if not processes:
        raise ValueError("该厂房还没有录入工序，请先在「产线设备管理」补充设备与工序后再生成数据。")
    if not devices:
        raise ValueError("该厂房还没有录入设备，请先在「产线设备管理」补充设备后再生成数据。")

    operation_map = {f"S{i + 1}": name for i, name in enumerate(processes[:MAX_OPERATIONS])}
    equipment_map = {f"E{i + 1}": name for i, name in enumerate(devices[:MAX_EQUIPMENT])}
    last_op = list(operation_map)[-1]
    last_eq = list(equipment_map)[-1]
    return FactoryMapping(
        operations=operation_map,
        equipment=equipment_map,
        products={"A": "产品 A", "B": "产品 B"},
        abnormal={"operation_id": last_op, "equipment_id": last_eq},
        skipped_operations=max(0, len(processes) - MAX_OPERATIONS),
        skipped_equipment=max(0, len(devices) - MAX_EQUIPMENT),
    )


def _seed(factory: dict) -> int:
    raw = f"{factory.get('id')}|{factory.get('factory_name')}|{factory.get('updated_at')}"
    return int(hashlib.sha256(raw.encode("utf-8")).hexdigest()[:8], 16)


def build_events(factory: dict, mapping: FactoryMapping, *, reference_date: date | None = None,
                 days: int = DEFAULT_DAYS, units_per_day: int = UNITS_PER_DAY) -> list[dict]:
    """生成与样本数据同构的检测事件：每日 产品×工序×设备×单元，失败后再补一条复测。"""
    reference = reference_date or date.today()
    rng = random.Random(_seed(factory))
    prefix = hashlib.sha256(str(factory.get("id") or "").encode()).hexdigest()[:6]
    operations = list(mapping.operations)
    equipment = list(mapping.equipment)
    rows: list[dict] = []
    for offset in range(days):
        day = (reference - timedelta(days=days - offset)).isoformat()
        recent = offset >= days - 7  # 近 7 天出现可被识别的异常
        for product in mapping.products:
            for operation in operations:
                for machine in equipment:
                    abnormal = (recent and operation == mapping.abnormal["operation_id"]
                                and machine == mapping.abnormal["equipment_id"])
                    rate = 0.70 if abnormal else 0.96
                    passed = sum(1 for _ in range(units_per_day) if rng.random() < rate)
                    for number in range(units_per_day):
                        row = {
                            "unit_id": f"{prefix}-{day}-{product}-{machine}-{number:03d}",
                            "product_id": product,
                            "operation_id": operation,
                            "equipment_id": machine,
                            "batch_id": f"{product}-{day}-{machine}",
                            "event_date": day,
                            "attempt": 1,
                            "result": "PASS" if number < passed else "FAIL",
                        }
                        rows.append(row)
                        if row["result"] == "FAIL":
                            rows.append({**row, "attempt": 2, "result": "PASS"})
    return rows


def build_batch(factory: dict, *, reference_date: date | None = None) -> tuple[SourceBatch, FactoryMapping]:
    mapping = build_mapping(factory)
    records = build_events(factory, mapping, reference_date=reference_date)
    name = f"自定义产线 · {factory.get('factory_name') or '未命名厂房'}"
    batch = SourceBatch(
        name=name,
        source_key=f"custom-factory-{factory.get('id')}",
        records=records,
        next_cursor=None,
        simulated=False,
        meta={"origin": {"kind": "factory", "factory_id": factory.get("id"),
                         "factory_name": factory.get("factory_name")},
              "mapping": mapping.as_dict()},
    )
    return batch, mapping
