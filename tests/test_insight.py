"""质量驾驶舱、质量雷达与数据接入的集成测试（不连接真实模型）。"""
import tempfile
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

from quality_agent.config import ROOT
from quality_agent.schemas import MetricQuery
from server import importer
from server.app import create_app
from server.settings import Settings


def csv_bytes(rows, header="单件编号,产品,工序,设备,批次,检测日期,检测次数,结果,缺陷类型,班次"):
    return (header + "\n" + "\n".join(rows) + "\n").encode("utf-8")


class ImporterTests(unittest.TestCase):
    def test_chinese_headers_are_recognized(self):
        headers = ["单件编号", "产品型号", "工序名称", "机台号", "批次号", "检测日期", "判定", "不良现象", "班次"]
        mapping = importer.suggest_mapping(headers)
        self.assertEqual(mapping["unit_id"], "单件编号")
        self.assertEqual(mapping["product_id"], "产品型号")
        self.assertEqual(mapping["operation_id"], "工序名称")
        self.assertEqual(mapping["equipment_id"], "机台号")
        self.assertEqual(mapping["result"], "判定")
        self.assertEqual(mapping["defect_code"], "不良现象")

    def test_result_and_date_normalization(self):
        parsed = importer.parse_upload(csv_bytes([
            "U1,P1,OP10,CNC-1,B1,2026/11/01,1,不合格,尺寸超差,白班",
            "U2,P1,OP10,CNC-1,B1,20261102,1,OK,,",
            "U3,P1,OP10,CNC-1,B1,2026-11-03,1,NG,,",
        ]), "a.csv")
        report = importer.normalize(parsed, importer.suggest_mapping(parsed["headers"]))
        self.assertTrue(report["ok"])
        self.assertEqual([r["result"] for r in report["records"]], ["FAIL", "PASS", "FAIL"])
        self.assertEqual([r["event_date"] for r in report["records"]],
                         ["2026-11-01", "2026-11-02", "2026-11-03"])

    def test_duplicate_and_orphan_retest_are_reported(self):
        parsed = importer.parse_upload(csv_bytes([
            "U1,P1,OP10,CNC-1,B1,2026-11-01,1,合格,,",
            "U1,P1,OP10,CNC-1,B1,2026-11-01,1,合格,,",
            "U9,P1,OP10,CNC-1,B1,2026-11-01,2,合格,,",
        ]), "a.csv")
        report = importer.normalize(parsed, importer.suggest_mapping(parsed["headers"]))
        messages = " ".join(issue["message"] for issue in report["issues"])
        self.assertIn("重复", messages)
        self.assertIn("复测", messages)
        self.assertEqual(report["stats"]["valid"], 1)


class InsightTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temp_root = ROOT / ".test-tmp"
        temp_root.mkdir(exist_ok=True)
        cls.temp = tempfile.TemporaryDirectory(dir=temp_root)
        cls.app = create_app(Settings(data_dir=Path(cls.temp.name)))
        cls.context = TestClient(cls.app)
        cls.client = cls.context.__enter__()
        cls.demo = next(d for d in cls.client.get("/api/datasets").json() if d["simulated"])

    @classmethod
    def tearDownClass(cls):
        cls.context.__exit__(None, None, None)
        cls.temp.cleanup()

    def test_dashboard_computes_fpy_rty_and_pareto(self):
        response = self.client.get(f"/api/datasets/{self.demo['id']}/dashboard?days=14")
        self.assertEqual(response.status_code, 200)
        board = response.json()
        self.assertAlmostEqual(board["overall"]["fpy"], 10465 / 11200, places=4)
        product_a = next(p for p in board["products"] if p["product_id"] == "A")
        self.assertAlmostEqual(product_a["fpy"], 0.919, places=3)
        # RTY = 各工序 FPY 连乘，必然小于等于单工序 FPY
        self.assertLessEqual(product_a["rty"], product_a["fpy"] + 1e-9)
        self.assertTrue(product_a["defects"])
        self.assertAlmostEqual(sum(d["share"] for d in product_a["defects"]), 1.0, places=6)
        self.assertIsNotNone(product_a["spc"]["center"])

    def test_radar_reports_regression_for_product_a(self):
        radar = self.client.get(f"/api/datasets/{self.demo['id']}/radar?days=7").json()
        titles = " ".join(item["title"] for item in radar["findings"])
        self.assertIn("S2", titles)
        self.assertGreaterEqual(radar["counts"]["high"], 1)
        # 每条信号都必须带可执行动作，避免只给一句「质量下降」
        self.assertTrue(all(item["action"] for item in radar["findings"]))

    def test_daily_report_and_export(self):
        report = self.client.get(f"/api/datasets/{self.demo['id']}/daily-report").json()["markdown"]
        self.assertIn("质量日报", report)
        self.assertIn("质量雷达", report)
        export = self.client.get(f"/api/datasets/{self.demo['id']}/export.csv")
        self.assertEqual(export.status_code, 200)
        self.assertIn("defect_code", export.text.splitlines()[0])

    def test_generic_dimensions_survive_roundtrip(self):
        """任意产品/工序/设备编码都能导入、查询，不再限定 A/B、S1/S2。"""
        rows = [f"U{i:03d},P900,OP-涂装,CNC-7,LOT-1,2026-11-01,1,{'合格' if i % 4 else '不合格'},毛刺,夜班"
                for i in range(40)]
        dry = self.client.post("/api/datasets/import?filename=mine.csv&dry_run=true",
                               content=csv_bytes(rows))
        self.assertEqual(dry.status_code, 200)
        self.assertTrue(dry.json()["ok"])
        committed = self.client.post("/api/datasets/import?filename=mine.csv&dry_run=false&name=自定义台账",
                                     content=csv_bytes(rows)).json()
        dataset = committed["dataset"]
        self.assertEqual(dataset["products"], ["P900"])
        self.assertEqual(dataset["operations"], ["OP-涂装"])
        self.assertEqual(dataset["equipment"], ["CNC-7"])
        self.assertEqual(dataset["defects"], ["毛刺"])
        self.assertEqual(dataset["shifts"], ["夜班"])

        query = MetricQuery(product_id="P900", start_date="2026-11-01", end_date_exclusive="2026-11-02",
                            group_by="shift", operation_id="OP-涂装")
        metrics = self.app.state.datasets.metrics(dataset["id"], query)
        self.assertEqual(metrics["status"], "ok")
        self.assertEqual(metrics["rows"][0]["group_value"], "夜班")

    def test_unknown_dimension_gives_actionable_error(self):
        with self.assertRaises(ValueError) as context:
            self.app.state.datasets.metrics(self.demo["id"], MetricQuery(
                product_id="Z", start_date="2026-10-19", end_date_exclusive="2026-10-26"))
        self.assertIn("可选", str(context.exception))

    def test_gbk_upload_is_decoded(self):
        rows = [f"U{i:03d},P1,OP10,CNC-1,B1,2026-11-01,1,合格,," for i in range(5)]
        gbk = csv_bytes(rows).decode("utf-8").encode("gb18030")
        response = self.client.post("/api/datasets/import?filename=gbk.csv&dry_run=true", content=gbk)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["stats"]["valid"], 5)


if __name__ == "__main__":
    unittest.main()
