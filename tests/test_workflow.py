"""统计严谨性与异常闭环的回归用例。"""
import tempfile
import unittest
from pathlib import Path

from server import analytics
from server.connectors import ConnectorRegistry, DemoConnector
from server.datasets import DatasetService
from server.stats import contribution_split, two_proportion_test, wilson_interval
from server.storage import Repository
from server.workflow import WorkflowService


class StatsTests(unittest.TestCase):
    def test_wilson_interval_is_bounded_and_contains_rate(self):
        low, high = wilson_interval(950, 1000)
        self.assertLess(low, 0.95)
        self.assertGreater(high, 0.95)
        self.assertGreaterEqual(low, 0.0)
        self.assertLessEqual(high, 1.0)
        # 极端小样本也必须落在 [0,1]，不能算出负数区间
        low, high = wilson_interval(0, 3)
        self.assertGreaterEqual(low, 0.0)
        self.assertGreater(high, 0.5)

    def test_significant_drop_is_detected(self):
        # 1200 件 93% → 1100 件 86%，这么大的差距必须判为显著
        result = two_proportion_test(946, 1100, 1116, 1200)
        self.assertTrue(result["significant"])
        self.assertLess(result["diff_pp"], 0)
        self.assertLess(result["p_value"], 0.05)

    def test_small_sample_is_not_called_out(self):
        # 4 件挂 1 件算出 -25pp，但样本太小，不允许下结论
        result = two_proportion_test(3, 4, 4, 4)
        self.assertFalse(result["significant"])
        self.assertFalse(result["comparable"])
        self.assertIn("样本", result["note"])

    def test_contribution_adds_up_to_overall_delta(self):
        groups = [
            {"group_value": "S1", "inspected": 600, "passed": 570,
             "previous_inspected": 600, "previous_passed": 588},
            {"group_value": "S2", "inspected": 400, "passed": 320,
             "previous_inspected": 200, "previous_passed": 180},
        ]
        split = contribution_split(groups)
        total = sum(item["contribution_pp"] for item in split["items"])
        self.assertAlmostEqual(total, split["overall_delta_pp"], places=2)

    def test_contribution_sorts_by_drag_not_by_delta(self):
        groups = [
            {"group_value": "big", "inspected": 900, "passed": 810,
             "previous_inspected": 900, "previous_passed": 855},
            {"group_value": "tiny", "inspected": 10, "passed": 5,
             "previous_inspected": 10, "previous_passed": 10},
        ]
        split = contribution_split(groups)
        # tiny 的降幅是 -50pp，远大于 big 的 -5pp，但它对整体的拖累很小
        self.assertEqual(split["items"][0]["group_value"], "big")


class WorkflowTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.data_dir = Path(self.tmp.name)
        self.repository = Repository(self.data_dir)
        self.datasets = DatasetService(self.repository, ConnectorRegistry())
        self.dataset = self.datasets.publish(DemoConnector().fetch())
        self.service = WorkflowService(self.data_dir, self.datasets)

    def tearDown(self):
        self.tmp.cleanup()

    def test_scan_is_idempotent(self):
        first = self.service.scan(self.dataset["id"], days=7)
        self.assertGreater(first["created"], 0)
        second = self.service.scan(self.dataset["id"], days=7)
        self.assertEqual(second["created"], 0)
        self.assertEqual(second["refreshed"], first["created"])
        self.assertEqual(len(self.service.alerts(self.dataset["id"])), first["created"])

    def test_create_item_snapshots_baseline(self):
        self.service.scan(self.dataset["id"], days=7)
        alert = self.service.alerts(self.dataset["id"])[0]
        item = self.service.create_item(self.dataset["id"], {"signature": alert["signature"]})
        self.assertIsNotNone(item["baseline"]["yield"])
        self.assertGreater(item["baseline"]["inspected"], 0)
        self.assertEqual(item["status"], "open")
        # 建单后告警不再出现在待处理池的 new 状态里
        converted = [a for a in self.service.alerts(self.dataset["id"]) if a["state"] == "converted"]
        self.assertTrue(converted)

    def test_item_flow_and_verify(self):
        self.service.scan(self.dataset["id"], days=7)
        # 显式挑工序类信号：不依赖告警排序，避免顺序一变测试就红
        alert = next(a for a in self.service.alerts(self.dataset["id"])
                     if a["signature"].startswith("op-"))
        item = self.service.create_item(self.dataset["id"], {"signature": alert["signature"]})
        self.assertEqual(item["dimension"], "operation_id")
        self.assertTrue(item["group_value"])

        item = self.service.update_item(item["id"], {"status": "acting", "owner": "张工"})
        self.assertEqual(item["status"], "acting")
        self.assertEqual(item["owner"], "张工")

        item = self.service.add_log(item["id"], "已更换夹具")
        self.assertTrue(any(log["text"] == "已更换夹具" for log in item["logs"]))

        item = self.service.verify_item(item["id"], days=7)
        self.assertIsNotNone(item["verify"])
        self.assertIn(item["verify"]["disposition"], {"improved", "unchanged", "worse", "insufficient"})
        self.assertIn(item["status"], {"verifying", "closed"})

    def test_alert_signature_maps_to_dimension(self):
        """设备类要落到 equipment_id；「未分类缺陷」这类不能把 uncategorized 当成产品。"""
        self.service.scan(self.dataset["id"], days=7)
        alerts = self.service.alerts(self.dataset["id"])
        eq = next((a for a in alerts if a["signature"].startswith("eq-")), None)
        if eq:
            item = self.service.create_item(self.dataset["id"], {"signature": eq["signature"]})
            self.assertEqual(item["dimension"], "equipment_id")
        unc = next((a for a in alerts if a["signature"].startswith("defect-uncategorized-")), None)
        if unc:
            item = self.service.create_item(self.dataset["id"], {"signature": unc["signature"]})
            self.assertIsNone(item["dimension"])
            self.assertNotEqual(item["product"], "uncategorized")

    def test_board_groups_by_status(self):
        self.service.create_item(self.dataset["id"], {"title": "手工问题", "severity": "low"})
        board = self.service.board(self.dataset["id"])
        self.assertEqual(board["total"], 1)
        self.assertEqual(len(board["columns"]["open"]), 1)

    def test_maintenance_record_roundtrip(self):
        record = self.service.add_maintenance(
            self.dataset["id"], {"equipment_id": "E1", "event_date": self.dataset["reference_date"],
                                 "kind": "校准", "note": "季度校准"})
        self.assertEqual(len(self.service.maintenance(self.dataset["id"])), 1)
        self.service.delete_maintenance(record["id"])
        self.assertEqual(len(self.service.maintenance(self.dataset["id"])), 0)
        with self.assertRaises(ValueError):
            self.service.add_maintenance(self.dataset["id"], {"equipment_id": "", "event_date": ""})


class DashboardStatsTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.repository = Repository(Path(self.tmp.name))
        self.datasets = DatasetService(self.repository, ConnectorRegistry())
        self.dataset = self.datasets.publish(DemoConnector().fetch())

    def tearDown(self):
        self.tmp.cleanup()

    def test_operation_rows_carry_inference(self):
        dashboard = self.datasets.dashboard(self.dataset["id"], days=7)
        product = dashboard["products"][0]
        row = product["operations"][0]
        for key in ("ci_low", "ci_high", "p_value", "significant", "contribution_pp"):
            self.assertIn(key, row)
        self.assertLessEqual(row["ci_low"], row["ci_high"])

    def test_radar_only_flags_significant_drops(self):
        data = self.datasets.repository.dataset(self.dataset["id"])
        with analytics.read_connection(path=self.datasets.path(self.dataset["id"])) as conn:
            result = analytics.radar(data, conn, days=7)
        drops = [f for f in result["findings"] if f["id"].startswith("fpy-")]
        for finding in drops:
            # 结论句里必须给出统计检验结果（p<0.001 或 p=0.012 都算），
            # 否则读者无从判断这个下降是不是抽样波动
            self.assertRegex(finding["detail"], r"p[=<]")


if __name__ == "__main__":
    unittest.main()
