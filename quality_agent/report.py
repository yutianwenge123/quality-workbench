"""从证据构造报告，避免学习版把自由生成的数字当成计算结果。"""
import json
from datetime import datetime
from uuid import uuid4

from .config import ROOT


def percent(value):
    return "没有数据" if value is None else f"{value * 100:.2f}%"


STOP_REASONS = {
    "model_finished": "模型完成分析",
    "rule_completed": "规则基线完成",
    "budget_exhausted": "工具调用达上限（已基于现有证据出结论）",
    "baseline_completed": "基线完成",
}

MODE_LABELS = {
    "ollama": "本机模型",
    "relay": "本机模型（连接器）",
    "cloud": "云端模型",
    "offline": "离线规则引擎",
}

GROUP_BY_LABELS = {
    "operation_id": "工序",
    "equipment_id": "设备",
    "batch_id": "批次",
    "product_id": "产品",
    "shift": "班次",
}

SKIPPED_LABELS = {
    "skipped_operations": "超出支持范围未纳入的工序",
    "skipped_equipment": "超出支持范围未纳入的设备",
}


def _label(labels, kind, code):
    """把规范编码 S2/E2 还原成用户自己的工序/设备名称。"""
    if not code:
        return ""
    name = ((labels or {}).get(kind) or {}).get(code)
    return f"{code}（{name}）" if name else str(code)


def _mapping_lines(labels):
    if not labels:
        return []
    lines = ["## 自定义产线映射", ""]
    for key, title in (("operations", "工序"), ("equipment", "设备")):
        pairs = [f"{code} = {name}" for code, name in (labels.get(key) or {}).items()]
        if pairs:
            lines.append(f"- {title}：" + "；".join(pairs))
    for key in ("skipped_operations", "skipped_equipment"):
        if labels.get(key):
            lines.append(f"- {SKIPPED_LABELS[key]}：{labels[key]} 项")
    lines.append("")
    return lines


def render_report(state: dict, mode: str, *, simulated=True, labels=None) -> str:
    request = state["request"]
    lines = ["# 制造业质量分析报告", "",
             f"运行模式：{MODE_LABELS.get(mode, mode)}；结束原因：{STOP_REASONS.get(state.get('stop_reason'), state.get('stop_reason') or 'baseline_completed')}。", "",
             f"产品：{request['product_id']}；本期：[{request['start_date']}, {request['end_date_exclusive']})。",
             "指标：指定工序一次通过率；比较对象为前一等长周期。", ""]
    lines += _mapping_lines(labels)
    lines += ["## 数据证据", ""]
    queries = [item for item in state["evidence"] if "scope" in item]
    if not queries:
        lines += ["未获得查询证据，当前不能得出质量结论。", ""]
    for item in queries:
        scope = item["scope"]
        kind = {"operation_id": "operations", "equipment_id": "equipment"}.get(scope["group_by"])
        lines += [f"### [{item['evidence_id']}] 按{GROUP_BY_LABELS.get(scope['group_by'], scope['group_by'])}分析", "",
                  f"范围：工序={_label(labels, 'operations', scope.get('operation_id')) or '分别计算'}，"
                  f"设备={_label(labels, 'equipment', scope.get('equipment_id')) or '全部'}。", "",
                  "| 分组 | 本期首次通过/检测 | 本期一次通过率 | 前期一次通过率 | 变化（百分点） |",
                  "|---|---:|---:|---:|---:|"]
        for row in item["rows"]:
            delta = "缺少对照数据" if row["delta_pp"] is None else f"{row['delta_pp']:+.2f}"
            group = _label(labels, kind, row["group_value"]) if kind else row["group_value"]
            lines.append(f"| {group} | {row['current_passed']}/{row['current_inspected']} | "
                         f"{percent(row['current_yield'])} | {percent(row['previous_yield'])} | {delta} |")
        if not item["rows"]:
            lines += ["", "该范围没有检测记录。"]
        lines.append("")
    declines = [(item, row) for item in queries if item["scope"]["group_by"] != "batch_id"
                for row in item["rows"] if row["delta_pp"] is not None and row["delta_pp"] < 0]
    lines += ["## 观察与局限", ""]
    if declines:
        for item, row in declines:
            kind = {"operation_id": "operations", "equipment_id": "equipment"}.get(item["scope"]["group_by"])
            group = _label(labels, kind, row["group_value"]) if kind else row["group_value"]
            lines.append(f"- [{item['evidence_id']}] {GROUP_BY_LABELS.get(item['scope']['group_by'], item['scope']['group_by'])}「{group}」"
                         f"下降 {abs(row['delta_pp']):.2f} 个百分点，属于需进一步验证的异常线索。")
    else:
        comparable = [row for item in queries for row in item["rows"]
                      if row.get("delta_pp") is not None and row.get("previous_inspected")]
        if queries and not comparable:
            lines.append("- 本次范围的上一等长周期没有可比样本，只能给出本期数值，无法判断升降；"
                         "建议把分析周期整体前移或补导上一周期数据。")
        else:
            lines.append("- 当前已查询且可比较的分组中未发现一次通过率下降；查询覆盖范围见上表。")
    lines += ["- 这些数据不能独立证明设备故障或工艺原因。", "- 批次编码含日期，跨期批次通常不重合；批次结果用于查看本期分布。",
              "- 样本量与各组构成需要一起查看；没有前期记录时不计算变化。", "",
              "## 文档依据与下一步", ""]
    documents = {doc["evidence_id"]: doc for item in state["evidence"] for doc in item.get("documents", [])}
    for doc in documents.values():
        lines += [f"- [{doc['evidence_id']}] {doc['title']}，版本 {doc['version']}，{doc['section']}：{doc['content']}"]
    if not documents:
        lines.append("- 本次未检索到适用文档；后续需核对设备记录、工艺变更与检测数据。")
    lines += ["", f"本次分析共查询数据 {state.get('calls', 0)} 次、模型推理 {state.get('rounds', 0)} 轮。",
              "业务数据来自检测台账快照，排查文档取自知识库。"]
    return "\n".join(lines) + "\n"


def save_outputs(state: dict, mode: str) -> tuple[str, str]:
    output = ROOT / "outputs"
    output.mkdir(exist_ok=True)
    name = datetime.now().strftime("%Y%m%d_%H%M%S") + "_" + uuid4().hex[:6]
    report_path = output / f"{mode}_{name}.md"
    trace_path = output / f"{mode}_{name}.json"
    report_path.write_text(render_report(state, mode), encoding="utf-8")
    payload = {key: state.get(key) for key in ("request", "evidence", "calls", "rounds", "stop_reason", "trace")}
    trace_path.write_text(json.dumps({"mode": mode, **payload}, ensure_ascii=False, indent=2), encoding="utf-8")
    return str(report_path), str(trace_path)
