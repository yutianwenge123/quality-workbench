"""Application integration tests use a scripted provider; real Ollama is checked separately."""
import tempfile
import time
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

from quality_agent.config import ROOT
from quality_agent.schemas import Intent
from server.app import create_app
from server.settings import Settings


class TestProvider:
    def __init__(self):
        self.index = 0

    def next_message(self, messages, timeout=60):
        tools = [
            ("query_metrics", {"group_by": "operation_id"}),
            ("query_metrics", {"group_by": "equipment_id", "operation_id": "S2"}),
            ("query_metrics", {"group_by": "batch_id", "operation_id": "S2", "equipment_id": "E2"}),
            ("search_docs", {"query": "S2 E2 一次通过率异常排查", "operation_id": "S2", "equipment_id": "E2"}),
        ]
        index, self.index = self.index, self.index + 1
        if index >= len(tools):
            return {"role": "assistant", "content": "分析完成"}
        name, args = tools[index]
        return {"role": "assistant", "tool_calls": [{"function": {"name": name, "arguments": args}}]}


class ApplicationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temp_root = ROOT / ".test-tmp"
        temp_root.mkdir(exist_ok=True)
        cls.temp = tempfile.TemporaryDirectory(dir=temp_root)
        cls.intent_contexts = []

        def parser(question, **kwargs):
            cls.intent_contexts.append(kwargs)
            scope = dict(kwargs["context"]["analysis_scope"])
            if question == "含糊良率":
                return Intent(needs_clarification=True, clarification="请明确一次通过率口径")
            if question == "切换产品":
                scope["product_id"] = "B"
            if question == "只看S1":
                scope["operation_id"] = "S1"
            return Intent(**scope, metric="first_pass_yield")

        cls.app = create_app(Settings(data_dir=Path(cls.temp.name)), provider_factory=TestProvider, intent_parser=parser)
        cls.context = TestClient(cls.app)
        cls.client = cls.context.__enter__()
        cls.demo = next(d for d in cls.client.get("/api/datasets").json() if d["simulated"])

    @classmethod
    def tearDownClass(cls):
        cls.context.__exit__(None, None, None)
        cls.temp.cleanup()

    def session(self, product="A", start="2026-10-19", end="2026-10-26", dataset_id=None):
        response = self.client.post("/api/sessions", json={"dataset_id": dataset_id or self.demo["id"], "product_id": product,
                                                         "start_date": start, "end_date_exclusive": end})
        self.assertEqual(response.status_code, 201, response.text)
        return response.json()

    def task(self, session, question="分析一次通过率", mode="offline"):
        response = self.client.post(f"/api/sessions/{session['id']}/tasks", json={"question": question, "mode": mode})
        self.assertEqual(response.status_code, 202, response.text)
        task = response.json()
        deadline = time.monotonic() + 15
        while time.monotonic() < deadline:
            task = self.client.get("/api/tasks/" + task["id"]).json()
            if task["status"] not in ("queued", "running"):
                return task
            time.sleep(.02)
        self.fail("测试任务超时")

    def test_demo_counts_and_idempotent_sync(self):
        self.assertEqual(self.demo["event_count"], 11935)
        self.assertEqual(self.demo["first_attempt_count"], 11200)
        synced = self.client.post("/api/sources/demo/sync", json={}).json()
        self.assertEqual(synced["dataset"]["id"], self.demo["id"])

    def test_filtered_preview_and_pagination(self):
        result = self.client.get(f"/api/datasets/{self.demo['id']}/preview?product=B&operation=S1&page=2&page_size=7").json()
        self.assertEqual(len(result["rows"]), 7)
        self.assertTrue(all(r["product_id"] == "B" and r["operation_id"] == "S1" for r in result["rows"]))
        self.assertEqual(self.client.get(f"/api/datasets/{self.demo['id']}/preview?page=0").status_code, 422)

    def test_explicit_snapshot_metrics(self):
        result = self.client.get(f"/api/datasets/{self.demo['id']}/metrics?product_id=A&start_date=2026-10-19&end_date_exclusive=2026-10-26").json()
        self.assertEqual(result["metrics"]["rows"][1]["current_yield"], .825)
        self.assertEqual(len(result["trend"]), 14)

    def test_dataset_health_reports_clean_demo_data(self):
        health = self.client.get(f"/api/datasets/{self.demo['id']}/health").json()
        self.assertEqual(health["stats"]["days"], 14)
        self.assertEqual(health["stats"]["span_days"], 14)
        self.assertTrue(0 <= health["score"] <= 100)
        by_id = {c["id"]: c for c in health["checks"]}
        self.assertIn("missing_day", by_id)
        self.assertIn("coverage", by_id)
        self.assertEqual(by_id["duplicate"]["status"], "pass")
        self.assertEqual(by_id["orphan_retest"]["status"], "pass")
        self.assertEqual(by_id["missing_day"]["status"], "pass")

    def test_dataset_health_flags_gaps_and_extremes(self):
        events = []
        for index in range(20):
            for day, result in (("2026-10-19", "PASS"), ("2026-10-21", "FAIL")):
                events.append({"unit_id": f"gap-{index}-{day}", "product_id": "A", "operation_id": "S1",
                               "equipment_id": "E1", "batch_id": "gap", "event_date": day,
                               "attempt": 1, "result": result})
        created = self.client.post("/api/datasets/ingest", json={
            "name": "缺口数据", "source_key": "gap-check", "records": events}).json()
        health = self.client.get(f"/api/datasets/{created['id']}/health").json()
        by_id = {c["id"]: c for c in health["checks"]}
        self.assertEqual(by_id["missing_day"]["status"], "fail")
        self.assertEqual(by_id["missing_day"]["count"], 1)
        self.assertIn("2026-10-20", by_id["missing_day"]["detail"])
        self.assertEqual(by_id["extreme_yield"]["status"], "warn")
        self.assertEqual(by_id["extreme_yield"]["count"], 2)
        self.assertEqual(by_id["duplicate"]["status"], "pass")
        self.assertLess(health["score"], 100)

    def test_session_rename_and_delete(self):
        session = self.session()
        renamed = self.client.patch(f"/api/sessions/{session['id']}", json={"title": "  改名后的会话  "})
        self.assertEqual(renamed.status_code, 200, renamed.text)
        self.assertEqual(renamed.json()["title"], "改名后的会话")
        listed = {s["id"]: s for s in self.client.get("/api/sessions").json()}
        self.assertEqual(listed[session["id"]]["title"], "改名后的会话")
        self.assertEqual(self.client.patch(f"/api/sessions/{session['id']}", json={"title": "   "}).status_code, 422)
        self.assertEqual(self.client.patch("/api/sessions/not-exist", json={"title": "x"}).status_code, 404)
        self.assertEqual(self.client.delete(f"/api/sessions/{session['id']}").status_code, 200)
        self.assertEqual(self.client.get(f"/api/sessions/{session['id']}").status_code, 404)
        self.assertEqual(self.client.delete(f"/api/sessions/{session['id']}").status_code, 404)

    def test_missing_session_contract_keeps_json_body(self):
        body = self.client.get("/api/sessions/not-exist").json()
        self.assertEqual(body["code"], "session_not_found")

    def test_failure_hint_translates_common_errors(self):
        from server.analysis import failure_hint
        self.assertIn("显存", failure_hint(Exception("llama-server process has terminated: 0xc0000005")))
        self.assertIn("API Key", failure_hint(Exception("401 Unauthorized")))
        self.assertIn("超时", failure_hint(Exception("Request timed out")))
        self.assertIn("无法连接", failure_hint(Exception("Connection refused")))
        self.assertIn("分析未完成", failure_hint(Exception("something odd")))

    def test_ingestion_validates_and_publishes_isolated_version(self):
        event = {"unit_id": "new-001", "product_id": "A", "operation_id": "S2", "equipment_id": "E2", "batch_id": "new",
                 "event_date": "2026-10-19", "attempt": 1, "result": "PASS"}
        body = {"name": "测试数据", "source_key": "test-json", "records": [event]}
        response = self.client.post("/api/datasets/ingest", json=body)
        self.assertEqual(response.status_code, 201)
        created = response.json()
        self.assertFalse(created["simulated"])
        self.assertEqual(self.client.post("/api/datasets/ingest", json=body).json()["id"], created["id"])
        self.assertEqual(self.client.post("/api/datasets/ingest", json=body | {"records": [event, event]}).status_code, 400)
        self.assertEqual(self.client.post("/api/datasets/ingest", json=body | {"records": [event | {"attempt": 2}]}).status_code, 400)
        self.assertEqual(self.client.post("/api/datasets/ingest", json=body | {"records": [event | {"result": "INVALID"}]}).status_code, 422)
        self.assertEqual(self.client.get("/api/datasets/" + self.demo["id"]).json()["event_count"], 11935)
        changed = self.client.post("/api/datasets/ingest", json=body | {"records": [event | {"result": "FAIL"}]}).json()
        self.assertEqual(changed["version"], 2)
        self.assertNotEqual(changed["id"], created["id"])

    def test_offline_workflow_and_reports(self):
        session = self.session()
        task = self.task(session)
        self.assertEqual(task["status"], "completed")
        self.assertEqual(task["calls"], 4)
        self.assertIn("70.0%", task["message"])
        self.assertIn("82.50%", task["report"])
        report = self.client.get(f"/api/tasks/{task['id']}/report?format=html")
        self.assertEqual(report.status_code, 200)
        self.assertIn("<table>", report.text)
        loaded = self.client.get("/api/sessions/" + session["id"]).json()
        self.assertEqual(loaded["tasks"][0]["id"], task["id"])

    def test_stable_product_and_no_data(self):
        stable = self.task(self.session(product="B"))
        self.assertEqual(stable["calls"], 1)
        self.assertIn("未发现", stable["message"])
        absent = self.task(self.session(start="2027-01-01", end="2027-01-08"))
        self.assertIn("没有检测数据", absent["message"])

    def test_ollama_workflow_with_test_provider_and_followup_context(self):
        session = self.session()
        first = self.task(session, mode="ollama")
        self.assertEqual(first["stop_reason"], "model_finished")
        self.assertEqual(first["rounds"], 5)
        second = self.task(session, question="继续查看设备", mode="ollama")
        self.assertEqual(second["status"], "completed")
        context = self.intent_contexts[-1]
        self.assertTrue(context["history"])
        self.assertEqual(context["context"]["last_abnormal_focus"], {"operation_id": "S2", "equipment_id": "E2"})

    def test_clarification_and_scope_binding(self):
        session = self.session()
        self.assertEqual(self.task(session, "含糊良率", "ollama")["status"], "clarification")
        task = self.task(session, "切换产品", "ollama")
        self.assertEqual(task["status"], "clarification")
        self.assertEqual(task["evidence"], [])

    def test_connector_and_missing_resource_contract(self):
        self.assertEqual(self.client.post("/api/sources/mes/sync", json={}).status_code, 501)
        self.assertEqual(self.client.get("/api/datasets/missing").status_code, 404)
        self.assertEqual(self.client.get("/api/tasks/missing").status_code, 404)
        self.assertEqual(self.client.post("/api/sessions", json={"dataset_id": self.demo["id"], "product_id": "A", "start_date": "2026-10-26", "end_date_exclusive": "2026-10-19"}).status_code, 422)
        self.assertEqual(self.client.post(f"/api/sessions/{self.session()['id']}/tasks", json={"question": "  "}).status_code, 422)

    def test_report_export_escapes_raw_html(self):
        task = self.task(self.session())
        task["report"] = "# Report\n<script>alert(1)</script>"
        self.app.state.repository.save_task(task)
        exported = self.client.get(f"/api/tasks/{task['id']}/report?format=html").text
        self.assertNotIn("<script>", exported)
        self.assertIn("&lt;script&gt;", exported)

    def test_database_query_connection_is_readonly(self):
        from quality_agent.db import read_connection
        with read_connection(path=self.app.state.datasets.path(self.demo["id"])) as conn:
            with self.assertRaises(Exception):
                conn.execute("DELETE FROM inspection_events")

    def test_snapshot_ignores_legacy_postgres_environment(self):
        from unittest.mock import patch
        import os
        with patch.dict(os.environ, {"QUALITY_DATABASE_URL": "postgresql://unused-legacy-setting"}):
            result = self.client.get(f"/api/datasets/{self.demo['id']}/metrics?product_id=A&start_date=2026-10-19&end_date_exclusive=2026-10-26")
            self.assertEqual(result.status_code, 200)
            self.assertEqual(result.json()["metrics"]["rows"][1]["current_yield"], .825)

    def test_failed_prerequisite_can_be_retried_after_query(self):
        from quality_agent.runtime import initial_state, tool_step
        from quality_agent.schemas import MetricQuery
        state = initial_state(MetricQuery(product_id="A", start_date="2026-10-19", end_date_exclusive="2026-10-26"), "测试")
        def call(arguments):
            state["messages"].append({"role": "assistant", "tool_calls": [{"function": {"name": "query_metrics", "arguments": arguments}}]})
            state.update(tool_step(state, db_path=self.app.state.datasets.path(self.demo["id"])))
        call({"group_by": "equipment_id", "operation_id": "S2"})
        self.assertEqual(state["trace"][-1]["status"], "error")
        call({"group_by": "operation_id"})
        call({"group_by": "equipment_id", "operation_id": "S2"})
        self.assertEqual(state["trace"][-1]["status"], "ok")

    def test_prior_evidence_allows_followup_batch_tool(self):
        from quality_agent.runtime import initial_state, tool_step
        from quality_agent.schemas import MetricQuery
        previous = self.task(self.session())
        state = initial_state(MetricQuery(product_id="A", start_date="2026-10-19", end_date_exclusive="2026-10-26", operation_id="S2", equipment_id="E2"), "继续看批次")
        state["context_evidence"] = previous["evidence"]
        state["messages"].append({"role": "assistant", "tool_calls": [{"function": {"name": "query_metrics", "arguments": {"group_by": "batch_id", "operation_id": "S2", "equipment_id": "E2"}}}]})
        state.update(tool_step(state, db_path=self.app.state.datasets.path(self.demo["id"])))
        self.assertEqual(state["trace"][-1]["status"], "ok")
        self.assertEqual(state["evidence"][0]["scope"]["equipment_id"], "E2")

    def test_restart_marks_unfinished_task_interrupted(self):
        from server.storage import now
        session = self.session()
        task = {"id": "restart-test-task", "session_id": session["id"], "status": "running", "created_at": now()}
        self.app.state.repository.save_task(task)
        self.app.state.repository.recover_interrupted_tasks()
        recovered = self.app.state.repository.task(task["id"])
        self.assertEqual(recovered["status"], "interrupted")
        self.assertIn("重启", recovered["message"])

    def test_model_cannot_finish_before_requested_equipment_evidence(self):
        from quality_agent.runtime import initial_state, model_step
        from quality_agent.schemas import MetricQuery
        query = MetricQuery(product_id="A", start_date="2026-10-19", end_date_exclusive="2026-10-26")
        state = initial_state(query, "为什么下降？请排查设备")
        state["evidence"] = [self.app.state.datasets.metrics(self.demo["id"], query)]
        class EarlyFinish:
            def next_message(self, messages, timeout=60):
                return {"role": "assistant", "content": "结束"}
        update = model_step(state, EarlyFinish())
        self.assertNotEqual(update.get("stop_reason"), "model_finished")
        self.assertEqual(update["trace"][-1]["event"], "coverage_check")
        self.assertEqual(update["trace"][-1]["arguments"]["operation_id"], "S2")

    def test_narrow_followup_does_not_reuse_unrelated_device_conclusion(self):
        session = self.session()
        self.task(session, mode="ollama")
        narrowed = self.task(session, "只看S1", "ollama")
        self.assertEqual(narrowed["status"], "completed")
        self.assertIn("未发现", narrowed["message"])
        self.assertTrue(all(e["scope"]["operation_id"] == "S1" for e in narrowed["evidence"] if "scope" in e))


if __name__ == "__main__":
    unittest.main()
