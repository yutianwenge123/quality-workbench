# 数据导入与同步扩展

首版使用模拟数据。已经实现的接入路径是标准 JSON 推送与模拟数据同步；CSV/Excel、MES/ERP 和数据库连接器需要后续开发。

## 标准记录契约

| 字段 | 类型 | 说明 |
|---|---|---|
| unit_id | 非空字符串 | 单件唯一标识，最长 150 字符 |
| product_id | A / B | 当前演示产品范围 |
| operation_id | S1 / S2 | 工序 |
| equipment_id | E1 / E2 | 设备 |
| batch_id | 非空字符串 | 批次标识，最长 150 字符 |
| event_date | YYYY-MM-DD | 检测日期 |
| attempt | 整数 1–100 | 1 为首检，其余为复测 |
| result | PASS / FAIL | 通过或失败 |

`unit_id + operation_id + attempt` 唯一。同一快照中的复测必须含对应首检。校验失败不发布数据集；当前不进行部分成功导入。
API 会拒绝未知字段。文件来源应在连接器中完成字段映射、日期转换和编码清洗。

## 标准推送 API

`POST /api/datasets/ingest`

```json
{
  "name": "外部系统质量数据",
  "source_key": "mes-line-01",
  "records": [
    {
      "unit_id": "unit-001",
      "product_id": "A",
      "operation_id": "S2",
      "equipment_id": "E2",
      "batch_id": "batch-001",
      "event_date": "2026-10-19",
      "attempt": 1,
      "result": "PASS"
    }
  ]
}
```

成功返回 201 和数据集元信息；重复内容返回同一数据集 ID。格式错误返回 422，重复记录或缺失首检返回 400。
此接口发布完整快照；不要把增量批次当成完整快照。增量适配器需先拉取、合并、去重并包含必要首检，再发布新快照。

## 实现一个连接器

`server/connectors.py` 定义了端口：

```python
class DataConnector(Protocol):
    def fetch(self, cursor: str | None = None) -> SourceBatch: ...
```

来源适配器返回统一批次：

```python
from server.connectors import SourceBatch

class MesConnector:
    def fetch(self, cursor=None):
        # 在这里实现业务系统读取、字段映射及完整快照合并。
        normalized_rows = [...]  # 必须符合 InspectionEvent 契约
        return SourceBatch(
            name="产线 01 质量数据",
            source_key="mes-line-01",
            records=normalized_rows,
            next_cursor="cursor-from-upstream",
            simulated=False,
        )
```

在 `server/app.py` 的依赖组装处、bootstrap 之前注册：

```python
connectors.register("mes-line-01", MesConnector())
```

注册后调用 `POST /api/sources/mes-line-01/sync`，请求体为 `{"cursor": null}`，响应包含 `dataset` 和 `next_cursor`。
目前游标由调用方保存并传回，不提供自动定时调度或后台保存游标。未知连接器明确返回 501。

## 接入边界

- 连接器：连接外部来源、映射字段、管理完整快照语义。
- DatasetService：统一校验、内容指纹、版本、事务发布。
- AnalysisService：只消费固定数据版本，不处理文件或业务系统凭证。
- MetricQuery / query_metrics：统一指标计算，不因来源而改变口径。

CSV/Excel 可复用 `/api/data/template.csv` 的字段。同步任务后续可由外部调度器调用现有同步 API；连接信息通过 `.env` 或环境变量注入，禁止提交凭证。

完整接口定义在运行系统的 `/docs` 和 `/openapi.json`。
