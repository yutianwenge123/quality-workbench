from datetime import date
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

# 维度编码统一为字符串：产品/工序/设备/批次/缺陷类型/班次都来自数据集本身，
# 不再假设只有 A/B、S1/S2、E1/E2。取值合法性由数据集服务按快照实际内容校验。
DIMENSION_FIELDS = ("product_id", "operation_id", "equipment_id")
GROUP_FIELDS = ("operation_id", "equipment_id", "batch_id", "shift")

GROUP_LABELS = {
    "operation_id": "工序",
    "equipment_id": "设备",
    "batch_id": "批次",
    "defect_code": "缺陷类型",
    "shift": "班次",
}


class MetricQuery(BaseModel):
    model_config = ConfigDict(extra="forbid")
    product_id: str = Field(min_length=1, max_length=60)
    start_date: date
    end_date_exclusive: date
    group_by: Literal["operation_id", "equipment_id", "batch_id", "shift"] = "operation_id"
    operation_id: str | None = Field(default=None, max_length=60)
    equipment_id: str | None = Field(default=None, max_length=60)

    @model_validator(mode="after")
    def check_scope(self):
        days = (self.end_date_exclusive - self.start_date).days
        if not 1 <= days <= 31:
            raise ValueError("分析区间需为 1—31 天，结束日期不包含当天")
        if self.group_by == "equipment_id" and not self.operation_id:
            raise ValueError("设备分析必须先指定工序")
        if self.group_by == "batch_id":
            if not self.operation_id:
                raise ValueError("批次分析必须先指定工序")
            if not self.equipment_id:
                raise ValueError("批次分析必须先指定设备")
        if self.equipment_id and not self.operation_id:
            raise ValueError("设备过滤必须同时指定工序")
        return self


FPY_METRIC = "first_pass_yield"

# 模型可能返回的同义表达：全部归一为「一次通过率」
_FPY_ALIASES = {
    "first_pass_yield", "firstpassyield", "first_pass_yeild", "fpy", "fpy_rate",
    "一次通过率", "首次通过率", "一次合格率", "首次合格率", "一次良率", "直通率",
    "通过率", "合格率", "一次通过率fpy", "良品率", "rty", "滚动直通率",
}
# 这些是「下钻维度 / 追问动作」，不是新指标：沿用一次通过率，交给工具决定分组
_DRILLDOWN_ALIASES = {
    "batch", "batch_id", "batch_analysis", "batch_distribution", "distribution",
    "equipment_distribution", "drilldown", "analysis", "trend", "trace",
    "defect", "defect_code", "defect_pareto", "pareto", "shift",
    "批次", "批次分析", "批次分布", "批次良率", "设备分布", "设备排查",
    "工序对比", "设备对比", "工序分布", "异常分析", "异常排查", "下钻", "排查建议",
    "批次一次通过率", "设备一次通过率", "工序一次通过率",
    "缺陷", "缺陷类型", "缺陷分布", "不良", "不良类型", "不良分布", "帕累托",
    "班次", "班次对比", "白班", "夜班",
}
# 口径确实不同，必须让用户澄清
_AMBIGUOUS_ALIASES = {"良率", "yield", "final_yield", "最终良率", "出货良率", "综合良率"}


def normalize_metric(metric: str | None) -> str | None:
    """把模型给出的指标表达归一。

    返回 FPY_METRIC 表示可用；返回 None 表示确实是不支持的指标；
    口径含糊（如只说「良率」）时抛 ValueError，提示改用一次通过率。
    """
    if metric is None:
        return FPY_METRIC  # 追问省略指标 → 沿用会话口径
    key = str(metric).strip().lower().replace(" ", "").replace("-", "_")
    if key in {"", "null", "none", "unknown", "fpy"}:
        return FPY_METRIC
    if key in _FPY_ALIASES or key in _DRILLDOWN_ALIASES:
        return FPY_METRIC
    if key in _AMBIGUOUS_ALIASES:
        raise ValueError(
            "「良率」口径不唯一（一次通过率 / 终检良率）。本工作台按「一次通过率（FPY）」计算，"
            "请把问题改成「一次通过率」后重试。"
        )
    # 兜底：描述里带了明确维度的（如「E2 的批次分布」）仍按一次通过率处理
    if any(token in key for token in ("first_pass", "fpy", "一次通过率", "批次", "分布", "下钻", "对比", "缺陷", "不良")):
        return FPY_METRIC
    return None


class Intent(BaseModel):
    model_config = ConfigDict(extra="forbid")
    product_id: str | None = Field(default=None, max_length=60)
    metric: str | None = None
    start_date: date | None = None
    end_date_exclusive: date | None = None
    operation_id: str | None = Field(default=None, max_length=60)
    equipment_id: str | None = Field(default=None, max_length=60)
    needs_clarification: bool = False
    clarification: str | None = None

    def to_query(self) -> MetricQuery:
        if self.needs_clarification:
            raise ValueError(self.clarification or "请补充产品、时间和指标口径")
        metric = normalize_metric(self.metric)
        if metric is None:
            raise ValueError(
                f"本工作台目前只支持「一次通过率（FPY）」这一个指标，暂不支持「{self.metric}」。"
                "可以改问：某工序/设备的一次通过率变化。"
            )
        if not self.product_id or not self.start_date or not self.end_date_exclusive:
            raise ValueError("请明确产品、开始日期和结束日期")
        try:
            return MetricQuery(
                product_id=self.product_id,
                start_date=self.start_date,
                end_date_exclusive=self.end_date_exclusive,
                operation_id=self.operation_id,
                equipment_id=self.equipment_id,
            )
        except ValidationError as error:
            raise ValueError(_friendly_scope_error(error)) from None


def _friendly_scope_error(error: ValidationError) -> str:
    """把 MetricQuery 的校验错误翻译成用户能照做的提示。"""
    text = str(error)
    if "设备过滤必须同时指定工序" in text or "设备分析必须先指定工序" in text:
        return "查看某台设备前需要先指定工序，例如「S2 工序的 E2 设备一次通过率」。"
    if "批次分析必须先指定设备" in text or "批次分析必须先指定工序" in text:
        return "查看批次前需要先指定工序和设备，例如「S2 工序 E2 设备的批次分布」。"
    if "1—31 天" in text or "1-31" in text:
        return "分析区间需为 1—31 天，请调整开始或结束日期。"
    return "无法确定分析范围，请补充产品、工序与日期。"


class QueryToolArgs(BaseModel):
    # 不同模型常把 start_date / end_date / product_id 一起塞进来。
    # 这些由会话绑定，本就不该由工具参数决定——忽略即可，
    # 不要因为多一个字段就让整轮分析空转。
    model_config = ConfigDict(extra="ignore")
    group_by: Literal["operation_id", "equipment_id", "batch_id", "shift"]
    operation_id: str | None = Field(default=None, max_length=60)
    equipment_id: str | None = Field(default=None, max_length=60)


class SearchToolArgs(BaseModel):
    model_config = ConfigDict(extra="ignore")
    query: str
    operation_id: str | None = Field(default=None, max_length=60)
    equipment_id: str | None = Field(default=None, max_length=60)
