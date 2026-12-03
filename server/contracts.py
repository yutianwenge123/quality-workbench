"""Validated API contracts shared with services, not tied to HTTP."""
from datetime import date
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from quality_agent.schemas import MetricQuery


class LoginRequest(BaseModel):
    """注册与登录共用：注册时 display_name 可选。"""
    model_config = ConfigDict(extra="forbid")
    username: str = Field(min_length=1, max_length=32)
    password: str = Field(min_length=1, max_length=128)
    display_name: str | None = Field(default=None, max_length=32)


class RoleUpdate(BaseModel):
    """管理员调整别人角色；只能是这两档。"""
    model_config = ConfigDict(extra="forbid")
    role: Literal["root", "user"]


class SessionCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    dataset_id: str
    # 产品/工序编码来自数据集本身，不再限定 A/B、S1/S2
    product_id: str = Field(min_length=1, max_length=60)
    start_date: date
    end_date_exclusive: date
    operation_id: str | None = Field(default=None, max_length=60)

    @model_validator(mode="after")
    def validate_scope(self):
        MetricQuery(**self.model_dump(exclude={"dataset_id"}))
        return self


class SessionRename(BaseModel):
    model_config = ConfigDict(extra="forbid")
    title: str = Field(min_length=1, max_length=80)

    @model_validator(mode="after")
    def trim_title(self):
        self.title = self.title.strip()
        if not self.title:
            raise ValueError("标题不能为空")
        return self


class TaskCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    question: str = Field(min_length=1, max_length=2000)
    # 取值：模型目录中的预设 id，或 "offline"（内置分析引擎）
    mode: str = Field(default="ollama", min_length=1, max_length=64)

    @model_validator(mode="after")
    def trim_question(self):
        self.question = self.question.strip()
        if not self.question:
            raise ValueError("请输入质量问题")
        return self


class InspectionEvent(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    unit_id: str = Field(min_length=1, max_length=150)
    product_id: str = Field(min_length=1, max_length=60)
    operation_id: str = Field(min_length=1, max_length=60)
    equipment_id: str = Field(min_length=1, max_length=60)
    batch_id: str = Field(min_length=1, max_length=150)
    event_date: date
    attempt: int = Field(ge=1, le=100, strict=True)
    result: Literal["PASS", "FAIL"]
    # 可选质量维度：缺陷类型用于帕累托分析，班次用于班组对比
    defect_code: str = Field(default="", max_length=60)
    shift: str = Field(default="", max_length=20)


class ImportOptions(BaseModel):
    """CSV/Excel 导入选项（随请求查询串传入）。"""
    model_config = ConfigDict(extra="forbid")
    name: str | None = Field(default=None, max_length=80)
    mapping: dict[str, str] = Field(default_factory=dict)
    skip_invalid: bool = False


class IngestRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1, max_length=80)
    source_key: str = Field(min_length=1, max_length=120)
    records: list[InspectionEvent] = Field(min_length=1, max_length=100000)


class SyncRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    cursor: str | None = Field(default=None, max_length=500)


# ---- 厂房产线设备录入相关契约（手动录入 / AI 解析共用同一结构） ----
class FactoryProcessEntry(BaseModel):
    model_config = ConfigDict(extra="ignore")
    process_name: str | None = None
    process_desc: str | None = None
    inspect_items: list[str] = Field(default_factory=list)
    normal_threshold: dict = Field(default_factory=dict)


class FactoryDeviceEntry(BaseModel):
    model_config = ConfigDict(extra="ignore")
    device_name: str | None = None
    device_model: str | None = None
    device_id: str | None = None
    device_brand: str | None = None
    process_list: list[FactoryProcessEntry] = Field(default_factory=list)


class FactoryStationEntry(BaseModel):
    model_config = ConfigDict(extra="ignore")
    station_name: str | None = None
    device_list: list[FactoryDeviceEntry] = Field(default_factory=list)


class FactoryLineEntry(BaseModel):
    model_config = ConfigDict(extra="ignore")
    line_name: str | None = None
    line_type: str | None = None
    work_station_list: list[FactoryStationEntry] = Field(default_factory=list)


class FactoryEntry(BaseModel):
    model_config = ConfigDict(extra="ignore")
    factory_name: str | None = None
    factory_address: str | None = None
    production_line_list: list[FactoryLineEntry] = Field(default_factory=list)


class FactoryTree(BaseModel):
    model_config = ConfigDict(extra="ignore")
    factory_list: list[FactoryEntry] = Field(default_factory=list)
    additional_note: str = ""


class FactoryParseRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    text: str = Field(min_length=1, max_length=8000)
    tree: FactoryTree | None = None


class ModelConfigRequest(BaseModel):
    """选择模型目录中的预设；api_key 留空表示保留该预设已保存的 Key。"""
    model_config = ConfigDict(extra="forbid")
    preset: str = Field(min_length=1, max_length=64)
    api_key: str | None = Field(default=None, max_length=500)
    clear_key: bool = False


class ModelTestRequest(BaseModel):
    """连通性测试可携带未保存的候选配置。"""
    model_config = ConfigDict(extra="forbid")
    preset: str | None = Field(default=None, max_length=64)
    api_key: str | None = Field(default=None, max_length=500)
    base_url: str | None = Field(default=None, max_length=500)
    model: str | None = Field(default=None, max_length=200)


class LocalModelRequest(BaseModel):
    """本地模型的拉取/启用：model 是 Ollama 里的模型名，例如 qwen2.5:1.5b。

    页面部署在云端时，服务端看不到用户电脑上的 Ollama，校验只能以浏览器实测为准，
    因此这里允许前端带上自己探测到的模型列表与中继身份。
    """
    model_config = ConfigDict(extra="forbid")
    model: str = Field(min_length=1, max_length=120)
    client_id: str | None = Field(default=None, max_length=80)
    host: str | None = Field(default=None, max_length=200)
    models: list[str] | None = None


class RelayRegister(BaseModel):
    """中继端报到：这台机器上正在运行的 Ollama 与模型列表。

    agent=True 表示报到的不是浏览器，而是用户双击运行的「本机模型连接器」。
    """
    model_config = ConfigDict(extra="forbid")
    client_id: str = Field(min_length=4, max_length=80)
    host: str | None = Field(default=None, max_length=200)
    models: list[str] | None = None
    version: str | None = Field(default=None, max_length=40)
    error: str | None = Field(default=None, max_length=300)
    agent: bool = False


class RelayResult(BaseModel):
    """浏览器回传一次模型调用的结果。"""
    model_config = ConfigDict(extra="forbid")
    client_id: str = Field(min_length=4, max_length=80)
    id: str = Field(min_length=4, max_length=80)
    ok: bool = True
    message: dict | None = None
    error: str | None = Field(default=None, max_length=600)
