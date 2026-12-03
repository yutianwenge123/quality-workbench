"""无模型的规则流程；用于验证数据与报告，不计为 Agent 模型效果。"""
from .report import save_outputs
from .runtime import dispatch, initial_state
from .schemas import MetricQuery


def run(request: MetricQuery, *, db_path=None, on_progress=None):
    state = initial_state(request, "离线规则引擎")

    def call(name, arguments):
        result = dispatch(name, arguments, request, state["evidence"], db_path=db_path)
        state["evidence"].append(result)
        state["calls"] += 1
        state["trace"].append({"event": "rule_tool", "name": name, "arguments": arguments,
                               "status": result["status"]})
        if on_progress:
            on_progress(state)
        return result

    operations = call("query_metrics", {"group_by": "operation_id"})
    declines = [row for row in operations["rows"] if row["delta_pp"] is not None and row["delta_pp"] < -1]
    if declines:
        operation = min(declines, key=lambda row: row["delta_pp"])["group_value"]
        equipment = call("query_metrics", {"group_by": "equipment_id", "operation_id": operation})
        declines = [row for row in equipment["rows"] if row["delta_pp"] is not None and row["delta_pp"] < -1]
        if declines:
            device = min(declines, key=lambda row: row["delta_pp"])["group_value"]
            call("query_metrics", {"group_by": "batch_id", "operation_id": operation, "equipment_id": device})
            call("search_docs", {"query": f"{operation} {device} 一次通过率异常排查",
                                 "operation_id": operation, "equipment_id": device})
    state["stop_reason"] = "rule_completed"
    return state


if __name__ == "__main__":
    request = MetricQuery(product_id="A", start_date="2026-10-19", end_date_exclusive="2026-10-26")
    state = run(request)
    for path in save_outputs(state, "baseline"):
        print(path)
