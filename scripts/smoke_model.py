"""Real local API/model smoke test. Requires a running system and creates two analysis turns."""
import argparse
import json
import time
from pathlib import Path

import httpx


def wait_for_task(client, task):
    deadline = time.monotonic() + 300
    last = None
    while time.monotonic() < deadline:
        task = client.get("/api/tasks/" + task["id"]).raise_for_status().json()
        marker = (task["status"], task["message"])
        if marker != last:
            print(task["status"], task["message"], flush=True)
            last = marker
        if task["status"] not in ("queued", "running"):
            if task["status"] != "completed":
                raise RuntimeError(json.dumps(task, ensure_ascii=False))
            return task
        time.sleep(1)
    raise TimeoutError("Model task did not finish in 300 seconds")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--url", default="http://127.0.0.1:8501")
    args = parser.parse_args()
    started = time.monotonic()
    with httpx.Client(base_url=args.url, timeout=15, trust_env=False) as client:
        system = client.get("/api/system").raise_for_status().json()
        if not system["connection"]["connected"]:
            raise SystemExit("Ollama model is not connected")
        demo = next(d for d in client.get("/api/datasets").raise_for_status().json() if d["source_key"] == "demo-inspections-v1")
        session = client.post("/api/sessions", json={"dataset_id": demo["id"], "product_id": "A", "start_date": "2026-10-19", "end_date_exclusive": "2026-10-26"}).raise_for_status().json()
        first = wait_for_task(client, client.post(f"/api/sessions/{session['id']}/tasks", json={"question": "上周 A 产品各工序一次通过率为什么下降？请继续排查异常设备。", "mode": "ollama"}).raise_for_status().json())
        metrics = [e for e in first["evidence"] if "scope" in e]
        assert any(e["scope"]["group_by"] == "operation_id" and any(r["group_value"] == "S2" and r["current_yield"] == .825 for r in e["rows"]) for e in metrics)
        assert any(e["scope"]["group_by"] == "equipment_id" and any(r["group_value"] == "E2" and r["current_yield"] == .70 for r in e["rows"]) for e in metrics)
        second = wait_for_task(client, client.post(f"/api/sessions/{session['id']}/tasks", json={"question": "继续查看 E2 设备的批次分布，并检索适用的排查文档。", "mode": "ollama"}).raise_for_status().json())
        assert any(e.get("scope", {}).get("group_by") == "batch_id" and e["scope"]["equipment_id"] == "E2" for e in second["evidence"]), "No batch evidence"
        assert any(d["evidence_id"] == "D_S2_V2" for e in second["evidence"] for d in e.get("documents", [])), "No applicable document"
        exported = client.get(f"/api/tasks/{second['id']}/report?format=html").raise_for_status()
        assert "<table>" in exported.text and second["id"] in exported.text
        assert len(client.get("/api/sessions/" + session["id"]).raise_for_status().json()["tasks"]) == 2
        summary = {"model": system["model"], "session_id": session["id"], "task_ids": [first["id"], second["id"]],
                   "elapsed_seconds": round(time.monotonic() - started, 1), "result": "passed", "checks": ["operation/equipment values", "followup batch evidence", "versioned document citation", "HTML report", "persistent conversation"]}
        output = Path(__file__).resolve().parents[1] / "outputs"
        output.mkdir(exist_ok=True)
        (output / "system-model-verification.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
        print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
