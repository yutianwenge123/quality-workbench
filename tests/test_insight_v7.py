"""0.7.0 新增能力的回归用例。

覆盖专家评审里被点名的几处：
- 件级首轮直通（RTY 精确口径）与工序连乘口径必须同时存在且能对上；
- 逃逸/漏判只统计「同一单件确实经过相邻两道工序」的配对；
- 雷达的多重比较校正不能让 p 值凭空变小；
- SPC 在小样本日期上不判异；
- 质量成本未配置参数时明确说「未配置」而不是编一个数；
- CSV 导出必须转义公式注入；
- 云端 tool_call_id 必须能对上前一条 assistant 消息。
"""
import tempfile
import unittest
from pathlib import Path

from server import analytics
from server.app import _csv_cell
from server.connectors import ConnectorRegistry, DemoConnector, SourceBatch
from server.datasets import DatasetService
from server.stats import benjamini_hochberg, contribution_split
from server.storage import Repository
from quality_agent.model import CloudProvider


class _Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.data_dir = Path(self.tmp.name)
        self.repository = Repository(self.data_dir)
        self.datasets = DatasetService(self.repository, ConnectorRegistry())

    def tearDown(self):
        self.tmp.cleanup()

    def publish(self, records, name="测试产线", source_key="test-line"):
        batch = SourceBatch(name=name, source_key=source_key, records=records,
                            simulated=False, meta={})
        return self.datasets.publish(batch)


def _rec(unit, operation, equipment, day, result, attempt=1, product="A"):
    return {"unit_id": unit, "product_id": product, "operation_id": operation,
            "equipment_id": equipment, "batch_id": "B1", "event_date": day,
            "attempt": attempt, "result": result, "defect_code": "", "shift": "白班"}


class UnitRtyTests(_Base):
    def test_unit_rty_counts_units_not_events(self):
        # 3 件：u1 两道工序都合格、u2 在 S2 首检不合格后返修复检合格、u3 在 S1 就不合格
        records = [
            _rec("u1", "S1", "E1", "2026-10-01", "PASS"),
            _rec("u1", "S2", "E1", "2026-10-01", "PASS"),
            _rec("u2", "S1", "E1", "2026-10-01", "PASS"),
            _rec("u2", "S2", "E1", "2026-10-01", "FAIL"),
            _rec("u2", "S2", "E1", "2026-10-02", "PASS", attempt=2),
            _rec("u3", "S1", "E1", "2026-10-01", "FAIL"),
        ]
        dataset = self.publish(records)
        with analytics.read_connection(path=self.datasets.path(dataset["id"])) as conn:
            result = analytics.first_pass_units(conn, "A", "2026-10-01", "2026-10-03")
        self.assertEqual(3, result["units"])
        # 只有 u1 是「一次做对」，u2 靠返修救回
        self.assertEqual(1, result["first_pass_units"])
        self.assertAlmostEqual(1 / 3, result["rty"], places=4)
        self.assertEqual(1, result["recovered_units"])

    def test_dashboard_reports_both_rty_calibers(self):
        dataset = self.datasets.publish(DemoConnector().fetch())
        board = self.datasets.dashboard(dataset["id"], days=7)
        product = board["products"][0]
        # 两个口径都在，且都落在 [0,1]；件级口径不会超过 1
        self.assertIsNotNone(product["rty"])
        self.assertIsNotNone(product["rty_unit"])
        for value in (product["rty"], product["rty_unit"]):
            self.assertGreaterEqual(value, 0.0)
            self.assertLessEqual(value, 1.0)
        self.assertGreater(product["multi_operation_units"], 0)


class EscapeTests(_Base):
    def test_escape_counts_only_units_seen_by_both_operations(self):
        records = [
            # u1：S1 放行、S2 判不合格 → 逃逸 1 件
            _rec("u1", "S1", "E1", "2026-10-01", "PASS"),
            _rec("u1", "S2", "E2", "2026-10-01", "FAIL"),
            # u2：S1 判不合格、S2 判合格 → 漏判 1 件
            _rec("u2", "S1", "E1", "2026-10-01", "FAIL"),
            _rec("u2", "S2", "E2", "2026-10-01", "PASS"),
            # u3：只经过 S1，不参与配对
            _rec("u3", "S1", "E1", "2026-10-01", "PASS"),
        ]
        dataset = self.publish(records)
        with analytics.read_connection(path=self.datasets.path(dataset["id"])) as conn:
            result = analytics.escape_analysis(conn, "A", "2026-10-01", "2026-10-03")
        self.assertEqual(1, result["total_escaped"])
        self.assertEqual(1, result["total_missed"])
        pair = result["pairs"][0]
        self.assertEqual(("S1", "S2"), (pair["from"], pair["to"]))
        self.assertEqual(2, pair["throughput"])
        self.assertAlmostEqual(0.5, pair["escaped_rate"], places=4)

    def test_no_pairs_when_single_operation(self):
        records = [_rec("u1", "S1", "E1", "2026-10-01", "PASS")]
        dataset = self.publish(records)
        with analytics.read_connection(path=self.datasets.path(dataset["id"])) as conn:
            result = analytics.escape_analysis(conn, "A", "2026-10-01", "2026-10-03")
        self.assertEqual([], result["pairs"])
        self.assertEqual(0, result["total_escaped"])


class MultiComparisonTests(unittest.TestCase):
    def test_q_values_are_never_smaller_than_p_values(self):
        p_values = [0.001, 0.008, 0.03, 0.04, 0.3, None]
        result = benjamini_hochberg(p_values, q=0.1)
        self.assertEqual(6, len(result["q_values"]))
        self.assertIsNone(result["q_values"][5])
        for p, q_value in zip(p_values, result["q_values"]):
            if p is None:
                continue
            self.assertGreaterEqual(q_value, p - 1e-12)
            self.assertLessEqual(q_value, 1.0)
        # 校正后的判定必须比原始 p<0.05 更保守
        self.assertLessEqual(sum(result["significant"]), sum(1 for p in p_values if p is not None and p < 0.05))

    def test_empty_input_is_safe(self):
        result = benjamini_hochberg([], q=0.1)
        self.assertEqual(0, result["tested"])
        self.assertEqual([], result["significant"])


class SpcSampleTests(_Base):
    def test_small_sample_days_are_flagged_not_judged(self):
        records = []
        # 两天充足样本 + 一天只有 3 件
        for index in range(60):
            records.append(_rec(f"b{index}", "S1", "E1", "2026-10-01",
                                "PASS" if index % 20 else "FAIL"))
        for index in range(60):
            records.append(_rec(f"c{index}", "S1", "E1", "2026-10-02",
                                "PASS" if index % 25 else "FAIL"))
        for index in range(3):
            records.append(_rec(f"d{index}", "S1", "E1", "2026-10-03", "FAIL"))
        dataset = self.publish(records)
        with analytics.read_connection(path=self.datasets.path(dataset["id"])) as conn:
            result = analytics.spc(conn, "A", "2026-10-01", "2026-10-05")
        thin = [point for point in result["points"] if point["event_date"] == "2026-10-03"]
        self.assertTrue(thin)
        self.assertTrue(thin[0]["small_sample"])
        self.assertIsNone(thin[0]["ucl"])
        self.assertFalse([v for v in result["violations"] if v["date"] == "2026-10-03"])


class CopqTests(_Base):
    def test_unconfigured_cost_is_explicit(self):
        dataset = self.datasets.publish(DemoConnector().fetch())
        result = self.datasets.copq(dataset["id"], days=7)
        self.assertFalse(result["configured"])
        self.assertIsNone(result["total"])
        # 数量口径仍然给出来，方便用户判断「大概值多少钱」
        self.assertTrue(all(item["failed_units"] >= 0 for item in result["items"]))
        # 说明里必须讲清「哪些没算」，否则用户会把估算当成完整质量成本
        self.assertIn("报废", result["note"])
        self.assertIn("停线", result["note"])

    def test_configured_cost_produces_amounts(self):
        dataset = self.datasets.publish(DemoConnector().fetch())
        self.datasets.update_config(dataset["id"], {"cost": {"unit_cost": 100, "rework_cost": 30}})
        result = self.datasets.copq(dataset["id"], days=7)
        self.assertTrue(result["configured"])
        self.assertIsNotNone(result["total"])
        self.assertGreater(result["total"], 0)


class CsrfAndToolCallTests(unittest.TestCase):
    def test_csv_cells_starting_with_formula_are_escaped(self):
        # 供应商台账里带公式，导出后不能在 Excel 里执行
        self.assertTrue(_csv_cell('=HYPERLINK("http://x/","点我")').startswith("'"))
        self.assertTrue(_csv_cell("+1+1").startswith("'"))
        self.assertTrue(_csv_cell("@SUM(A1)").startswith("'"))
        # 正常文本不能被改动
        self.assertEqual("S1", _csv_cell("S1"))
        self.assertEqual("", _csv_cell(None))
        # 负数不该被当成公式
        self.assertEqual("-3", _csv_cell(-3))

    def test_tool_call_id_matches_previous_assistant_message(self):
        messages = [
            {"role": "user", "content": "查一下"},
            {"role": "assistant", "content": "", "tool_calls": [
                {"id": "call_abc", "function": {"name": "query", "arguments": {"metric": "fpy"}}}]},
            {"role": "tool", "tool_call_id": "call_abc", "content": "{}"},
        ]
        out = CloudProvider._to_openai_messages(messages)
        assistant = next(item for item in out if item["role"] == "assistant")
        tool = next(item for item in out if item["role"] == "tool")
        self.assertEqual(assistant["tool_calls"][0]["id"], tool["tool_call_id"])
        # 参数必须是字符串化 JSON，严格端点不接受 dict
        self.assertIsInstance(assistant["tool_calls"][0]["function"]["arguments"], str)


class ChangeAndBriefTests(_Base):
    def test_changepoints_and_brief_are_shaped_for_ui(self):
        dataset = self.datasets.publish(DemoConnector().fetch())
        changes = self.datasets.repository.dataset(dataset["id"])
        self.assertIn("reference_date", changes)
        brief = self.datasets.morning_brief(dataset["id"], days=7, open_actions=[])
        self.assertIn("cards", brief)
        self.assertIn("signals", brief)
        self.assertIn("actions", brief)
        for card in brief["cards"]:
            self.assertIn("fpy", card)
            self.assertIn("top_drags", card)

    def test_contribution_marks_brand_new_group(self):
        groups = [
            {"group_value": "old", "inspected": 100, "passed": 90,
             "previous_inspected": 100, "previous_passed": 95},
            {"group_value": "new", "inspected": 50, "passed": 40,
             "previous_inspected": 0, "previous_passed": 0},
        ]
        split = contribution_split(groups)
        new_item = next(item for item in split["items"] if item["group_value"] == "new")
        self.assertTrue(new_item.get("new_group"))


if __name__ == "__main__":
    unittest.main()
