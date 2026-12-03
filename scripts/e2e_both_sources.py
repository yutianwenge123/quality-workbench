"""端到端验证：内置演示数据 & 自定义产线数据 都能跑通分析。

覆盖用户报障场景：云端模型把「继续查看 E2 设备的批次分布」误判为缺少信息/不支持指标。
用一个模拟云端模型（会返回 metric='批次分布' 且 needs_clarification=True）复现同样的输入。
"""
import json
import os
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

TMP = Path(tempfile.mkdtemp())
os.environ["QUALITY_APP_DATA_DIR"] = str(TMP / "data")

from server import model_settings as ms  # noqa: E402

ms.ENV_PATH = TMP / ".env"

from fastapi.testclient import TestClient  # noqa: E402

from server.app import create_app  # noqa: E402
from server.settings import Settings  # noqa: E402
from quality_agent.schemas import Intent  # noqa: E402


class CloudLikeProvider:
    """模拟云端小模型：按工具顺序走完链路；后续不再产生工具调用。"""

    model = "glm-4-flash"

    def __init__(self):
        self.index = 0

    def next_message(self, messages, timeout=300):
        steps = [
            ("query_metrics", {"group_by": "operation_id"}),
            ("query_metrics", {"group_by": "equipment_id", "operation_id": "S2"}),
            ("query_metrics", {"group_by": "batch_id", "operation_id": "S2", "equipment_id": "E2"}),
            ("search_docs", {"query": "S2 E2 一次通过率异常排查", "operation_id": "S2", "equipment_id": "E2"}),
        ]
        index, self.index = self.index, self.index + 1
        if index >= len(steps):
            return {"role": "assistant", "content": "E2 设备在 S2 工序明显偏低，建议点检。"}
        name, args = steps[index]
        return {"role": "assistant", "tool_calls": [{"function": {"name": name, "arguments": args}}]}


def buggy_parser(question, **kwargs):
    """复刻用户遇到的坏输出：把下钻维度当指标，并声称需要补充信息。"""
    if "批次" in question or "设备" in question:
        return Intent(metric="批次分布", needs_clarification=True,
                      clarification="当前仅支持一次通过率，请明确该口径")
    return Intent(metric="first_pass_yield")


def wait(client, task_id, timeout=120):
    deadline = time.time() + timeout
    task = client.get(f"/api/tasks/{task_id}").json()
    while time.time() < deadline:
        task = client.get(f"/api/tasks/{task_id}").json()
        if task["status"] not in ("queued", "running"):
            return task
        time.sleep(0.05)
    return task


def new_session(client, dataset, operation=None):
    body = {"dataset_id": dataset["id"], "product_id": dataset["products"][0],
            "start_date": dataset["suggested_start"], "end_date_exclusive": dataset["suggested_end_exclusive"]}
    if operation:
        body["operation_id"] = operation
    response = client.post("/api/sessions", json=body)
    assert response.status_code == 201, response.text
    return response.json()


def ask(client, session, question, mode):
    response = client.post(f"/api/sessions/{session['id']}/tasks", json={"question": question, "mode": mode})
    assert response.status_code == 202, response.text
    return wait(client, response.json()["id"])


def main():
    app = create_app(Settings.from_env(), provider_factory=CloudLikeProvider, intent_parser=buggy_parser)
    ok = True
    with TestClient(app) as client:
        demo = next(d for d in client.get("/api/datasets").json() if d["simulated"])
        print(f"[内置数据] {demo['name']} · {demo['event_count']} 条事件")

        s = new_session(client, demo, "S2")
        offline = ask(client, s, "S2 工序一次通过率为什么下降", "offline")
        print(f"  离线模式        : {offline['status']} | calls={offline.get('calls')} | {offline.get('message', '')[:46]}")
        ok &= offline["status"] == "completed"

        s = new_session(client, demo, "S2")
        model = ask(client, s, "S2 工序一次通过率为什么下降", "zhipu-glm")
        print(f"  模型模式(首轮)  : {model['status']} | calls={model.get('calls')} | model={model.get('model')}")
        ok &= model["status"] == "completed"

        follow = ask(client, s, "继续查看 E2 设备的批次分布，并给出排查建议。", "zhipu-glm")
        print(f"  模型模式(追问)  : {follow['status']} | calls={follow.get('calls')} | 误澄清={follow['status'] == 'clarification'}")
        print("    结论:", (follow.get('message') or '')[:120])
        if follow["status"] != "completed":
            print("    message:", follow.get("message"), "| stop:", follow.get("stop_reason"))
            print("    tail:", json.dumps(follow.get("events")[-2:], ensure_ascii=False)[:400])
        ok &= follow["status"] == "completed"

        # ---- 自定义产线数据 ----
        tree = {"factory_list": [{
            "factory_name": "华东精密制造一厂", "factory_address": "苏州",
            "production_line_list": [{
                "line_name": "A 线", "line_type": "装配",
                "work_station_list": [{
                    "station_name": "贴装工位",
                    "device_list": [
                        {"device_name": "贴片机-1", "device_model": "SMT-X", "process_list": [
                            {"process_name": "锡膏印刷", "inspect_items": ["厚度"], "normal_threshold": {}},
                            {"process_name": "贴装", "inspect_items": ["偏移"], "normal_threshold": {}}]},
                        {"device_name": "贴片机-2", "device_model": "SMT-Y", "process_list": [
                            {"process_name": "回流焊接", "inspect_items": ["温度"], "normal_threshold": {}}]}]}]}]}]}
        created = client.post("/api/factory/manual-add", json=tree)
        assert created.status_code in (200, 201), created.text
        factory_id = created.json()["factory_ids"][0]
        built = client.post(f"/api/factory/{factory_id}/dataset")
        assert built.status_code in (200, 201), built.text
        result = built.json()
        dataset, mapping = result["dataset"], result["mapping"]
        print(f"[自定义数据] {dataset['name']} · {dataset['event_count']} 条事件 · 工序映射 {mapping['operations']} · 设备映射 {mapping['equipment']}")
        ok &= dataset["simulated"] is True and len(mapping["operations"]) >= 2

        s = new_session(client, dataset, "S2")
        c_offline = ask(client, s, "S2 工序一次通过率为什么下降", "offline")
        print(f"  离线模式        : {c_offline['status']} | calls={c_offline.get('calls')}")
        ok &= c_offline["status"] == "completed"

        s = new_session(client, dataset, "S2")
        c_model = ask(client, s, "S2 工序一次通过率为什么下降", "zhipu-glm")
        print(f"  模型模式(首轮)  : {c_model['status']} | calls={c_model.get('calls')}")
        ok &= c_model["status"] == "completed"

        c_follow = ask(client, s, "继续查看 E2 设备的批次分布，并给出排查建议。", "zhipu-glm")
        print(f"  模型模式(追问)  : {c_follow['status']} | calls={c_follow.get('calls')}")
        print("    结论:", (c_follow.get('message') or '')[:120])
        ok &= c_follow["status"] == "completed"
        if c_follow["status"] != "completed":
            print("    message:", c_follow.get("message"), "| stop:", c_follow.get("stop_reason"))
            print("    tail:", json.dumps(c_follow.get("events")[-2:], ensure_ascii=False)[:400])

        # 自定义工序/设备名是否出现在证据与报告里
        report = c_model.get("report") or ""
        has_names = "锡膏印刷" in report or "贴片机" in report
        print(f"  报告含自定义名称: {has_names}")
        print("  报告映射段     :", [line for line in report.splitlines() if "=" in line][:2])
        ok &= has_names

        html = client.get(f"/api/tasks/{c_model['id']}/report?format=html")
        ok &= html.status_code == 200 and "锡膏印刷" in html.text

        print("\n结果:", "ALL PASS" if ok else "FAILED")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
