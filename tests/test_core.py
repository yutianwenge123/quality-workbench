import os
import sqlite3
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import patch

from pydantic import ValidationError

from quality_agent.baseline import run as baseline_run
from quality_agent.config import ROOT
from quality_agent.db import read_connection
from quality_agent.knowledge import search_docs
from quality_agent.metrics import query_metrics
from quality_agent.runtime import MAX_TOOL_CALLS, dispatch, initial_state, model_step, tool_step
from quality_agent.schemas import Intent, MetricQuery
from quality_agent.seed import seed


def call_message(name, arguments):
    return {"role": "assistant", "content": "", "tool_calls": [
        {"function": {"name": name, "arguments": arguments}}]}


class ScriptedProvider:
    """只替代模型响应来测流程；不代表真实模型能力。"""
    def __init__(self, repeat=False):
        self.index = 0
        self.repeat = repeat

    def next_message(self, messages, timeout=60):
        script = [
            call_message("query_metrics", {"group_by": "operation_id"}),
            call_message("query_metrics", {"group_by": "equipment_id", "operation_id": "S2"}),
            call_message("query_metrics", {"group_by": "batch_id", "operation_id": "S2", "equipment_id": "E2"}),
            call_message("search_docs", {"query": "S2 E2 一次通过率异常排查", "operation_id": "S2", "equipment_id": "E2"}),
            {"role": "assistant", "content": "证据已收集，结束。"},
        ]
        if self.repeat:
            return script[0]
        message = script[min(self.index, len(script) - 1)]
        self.index += 1
        return message


class TutorialTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp_root = (ROOT / ".test-tmp").resolve()
        cls.temp_root.mkdir(exist_ok=True)
        cls.temp = tempfile.TemporaryDirectory(prefix="quality-agent-test-", dir=cls.temp_root)
        cls.env = patch.dict(os.environ, {"QUALITY_DB_PATH": os.path.join(cls.temp.name, "test.db"),
                                          "QUALITY_DATABASE_URL": "", "QUALITY_ADMIN_DATABASE_URL": ""})
        cls.env.start()
        cls.seed_result = seed()

    @classmethod
    def tearDownClass(cls):
        cls.env.stop()
        if not Path(cls.temp.name).resolve().is_relative_to(cls.temp_root):
            raise RuntimeError("测试清理目录超出预期范围")
        cls.temp.cleanup()

    def request(self, **overrides):
        return MetricQuery(**{"product_id": "A", "start_date": "2026-10-19",
                              "end_date_exclusive": "2026-10-26", **overrides})

    def test_event_counts_and_retests(self):
        self.assertEqual(self.seed_result["events"], 11935)
        self.assertEqual(self.seed_result["first_attempts"], 11200)

    def test_seed_does_not_overwrite(self):
        self.assertEqual(seed()["status"], "already_exists")

    def test_operation_rate_and_denominator(self):
        rows = {row["group_value"]: row for row in query_metrics(self.request())["rows"]}
        self.assertEqual(rows["S2"]["current_inspected"], 1400)
        self.assertEqual(rows["S2"]["current_passed"], 1155)
        self.assertAlmostEqual(rows["S2"]["current_yield"], .825)
        self.assertEqual(rows["S2"]["delta_pp"], -12.5)

    def test_equipment_drop(self):
        rows = query_metrics(self.request(group_by="equipment_id", operation_id="S2"))["rows"]
        equipment = {row["group_value"]: row for row in rows}
        self.assertEqual(equipment["E2"]["delta_pp"], -25)
        self.assertAlmostEqual(equipment["E2"]["current_yield"], .70)

    def test_stable_product(self):
        result = query_metrics(self.request(product_id="B"))
        self.assertTrue(all(row["delta_pp"] == 0 for row in result["rows"]))
        self.assertEqual(baseline_run(self.request(product_id="B"))["calls"], 1)

    def test_no_data(self):
        result = query_metrics(self.request(start_date="2027-01-01", end_date_exclusive="2027-01-08"))
        self.assertEqual(result["status"], "no_data")
        self.assertEqual(result["rows"], [])

    def test_missing_previous_period(self):
        result = query_metrics(self.request(start_date="2026-10-12", end_date_exclusive="2026-10-19"))
        self.assertTrue(all(row["delta_pp"] is None for row in result["rows"]))

    def test_invalid_dates(self):
        with self.assertRaises(ValidationError):
            self.request(start_date="2026-10-27")

    def test_missing_operation_and_sql_input(self):
        with self.assertRaises(ValidationError):
            self.request(group_by="equipment_id")
        with self.assertRaises(ValidationError):
            self.request(group_by="operation_id; DROP TABLE inspection_events")
        with self.assertRaises(ValidationError):
            self.request(sql="DELETE FROM inspection_events")

    def test_readonly_connection(self):
        with read_connection() as conn:
            with self.assertRaises(sqlite3.OperationalError):
                conn.execute("DELETE FROM inspection_events")

    def test_document_version(self):
        result = search_docs("S2 E2 一次通过率异常排查", end_date_exclusive=date(2026, 10, 26),
                             operation_id="S2", equipment_id="E2")
        ids = [doc["evidence_id"] for doc in result["documents"]]
        self.assertIn("D_S2_V2", ids)
        self.assertNotIn("D_S2_V1", ids)

    def test_no_document_evidence(self):
        result = search_docs("不存在的主题XYZ", end_date_exclusive=date(2026, 10, 26))
        self.assertEqual(result["status"], "no_evidence")

    def test_scope_and_tool_whitelist(self):
        with self.assertRaises(ValueError):
            dispatch("delete_data", {}, self.request(), [])
        with self.assertRaises(ValueError):
            dispatch("query_metrics", {"group_by": "operation_id", "operation_id": "S2"},
                     self.request(operation_id="S1"), [])
        with self.assertRaises(ValueError):
            dispatch("query_metrics", {"group_by": "equipment_id", "operation_id": "S2"}, self.request(), [])

    def test_intent_needs_clarification(self):
        with self.assertRaises(ValueError):
            Intent(product_id="A", metric="yield").to_query()

    def test_loop_and_graph_with_test_provider(self):
        from quality_agent.loop import run as loop_run
        from quality_agent.graph import run as graph_run
        loop = loop_run(self.request(), "测试问题", ScriptedProvider())
        graph = graph_run(self.request(), "测试问题", ScriptedProvider())
        self.assertEqual(loop["calls"], 4)
        self.assertEqual(graph["calls"], 4)
        self.assertEqual(graph["stop_reason"], "model_finished")
        self.assertEqual([item.get("rows") for item in loop["evidence"]],
                         [item.get("rows") for item in graph["evidence"]])

    def test_repetition_budget(self):
        from quality_agent.graph import run
        state = run(self.request(), "测试重复请求", ScriptedProvider(repeat=True))
        self.assertEqual(state["calls"], MAX_TOOL_CALLS)
        self.assertEqual(len(state["evidence"]), 1)
        self.assertEqual(state["stop_reason"], "budget_exhausted")

    def test_multi_call_budget(self):
        state = initial_state(self.request(), "测试多工具")
        state["calls"] = MAX_TOOL_CALLS - 1
        message = call_message("query_metrics", {"group_by": "operation_id"})
        message["tool_calls"] *= 10
        state["messages"].append(message)
        update = tool_step(state)
        self.assertEqual(update["calls"], MAX_TOOL_CALLS)
        self.assertEqual(len(update["evidence"]), 1)

    def test_model_error_is_not_success(self):
        class BrokenProvider:
            def next_message(self, messages, timeout=60):
                raise TimeoutError("测试超时")
        state = initial_state(self.request(), "测试接口失败")
        self.assertEqual(model_step(state, BrokenProvider())["stop_reason"], "model_error")

    def test_no_previous_period_is_not_reported_as_no_decline(self):
        """上一周期没有样本时必须说「不可比」，不能说「没下降」。

        否则用户会拿驾驶舱看到的下降来对照，得出「系统自相矛盾」的印象。
        """
        from server.analysis import summarize
        evidence = [{
            "scope": {"group_by": "operation_id", "operation_id": None,
                      "start_date": "2026-10-19", "end_date_exclusive": "2026-10-26"},
            "status": "ok",
            "rows": [
                {"group_value": "S1", "current_inspected": 400, "current_yield": 0.955,
                 "previous_inspected": 0, "previous_yield": None, "delta_pp": None},
                {"group_value": "S2", "current_inspected": 400, "current_yield": 0.9475,
                 "previous_inspected": 0, "previous_yield": None, "delta_pp": None},
            ],
        }]
        message = summarize(evidence)
        self.assertIn("没有可比样本", message)
        self.assertNotIn("未发现一次通过率下降", message)


if __name__ == "__main__":
    unittest.main()
