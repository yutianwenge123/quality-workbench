"""Connector port: adapters normalize external data; services validate and publish snapshots."""
from dataclasses import dataclass
from typing import Iterable, Protocol

from quality_agent.seed import make_events


@dataclass
class SourceBatch:
    name: str
    source_key: str
    records: Iterable[dict]
    next_cursor: str | None = None
    simulated: bool = False
    # 附加元数据（如自定义产线的工序/设备映射），会随数据集一起持久化
    meta: dict | None = None


class DataConnector(Protocol):
    def fetch(self, cursor: str | None = None) -> SourceBatch: ...


class DemoConnector:
    def fetch(self, cursor=None):
        return SourceBatch(
            name="制造质量检测台账", source_key="demo-inspections-v1",
            records=({k: v for k, v in event.items() if k != "event_id"} for event in make_events()),
            next_cursor="demo-v1", simulated=False,
        )


class ConnectorRegistry:
    def __init__(self):
        self._connectors: dict[str, DataConnector] = {}

    def register(self, name: str, connector: DataConnector):
        if name in self._connectors:
            raise ValueError(f"数据源已注册：{name}")
        self._connectors[name] = connector

    def get(self, name: str):
        if name not in self._connectors:
            raise NotImplementedError("该数据源尚未接入。请实现 DataConnector 并注册适配器。")
        return self._connectors[name]

    def catalog(self):
        return [
            {"id": name, "name": name, "status": "ready", "kind": "sync"}
            for name in self._connectors
        ] + [
            {"id": "json", "name": "标准 JSON 数据接入", "status": "ready", "kind": "push"},
            {"id": "csv", "name": "CSV / Excel 文件导入", "status": "ready", "kind": "file"},
            {"id": "mes", "name": "MES / ERP / 数据库同步", "status": "extension", "kind": "sync"},
        ]
