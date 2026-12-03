"""模型不可用时的降级：分析必须仍然给出数据结论。

线上/车间常见情况是没装 Ollama 或断网，这时把整轮分析判为失败等于
主功能不可用。规则引擎能算的东西不该因为模型连不上而消失。
"""
import tempfile
import time
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

from quality_agent.config import ROOT
from quality_agent.schemas import Intent
from server.analysis import model_unreachable
from server.app import create_app
from server.settings import Settings


class DeadProvider:
    """模拟连不上的模型服务。"""

    def next_message(self, messages, timeout=60):
        raise ConnectionError("Connection refused")


class FallbackTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temp_root = ROOT / ".test-tmp"
        temp_root.mkdir(exist_ok=True)
        cls.temp = tempfile.TemporaryDirectory(dir=temp_root)

        def parser(question, **kwargs):
            return Intent(**dict(kwargs["context"]["analysis_scope"]), metric="first_pass_yield")

        cls.app = create_app(
            Settings(data_dir=Path(cls.temp.name)),
            provider_factory=lambda: DeadProvider(),
            intent_parser=parser,
        )
        cls.context = TestClient(cls.app)
        cls.client = cls.context.__enter__()
        cls.demo = next(d for d in cls.client.get("/api/datasets").json() if d["simulated"])

    @classmethod
    def tearDownClass(cls):
        cls.context.__exit__(None, None, None)
        cls.temp.cleanup()

    def test_unreachable_classification(self):
        self.assertTrue(model_unreachable(ConnectionError("Connection refused")))
        self.assertTrue(
            model_unreachable(RuntimeError("httpx.ConnectError: all connection attempts failed"))
        )
        self.assertTrue(model_unreachable(RuntimeError("model 'qwen3' not found")))
        # 业务校验问题不属于环境问题，不能触发降级
        self.assertFalse(model_unreachable(ValueError("设备过滤必须同时指定工序")))

    def test_model_down_inside_intent_parse(self):
        """真实场景：解析意图那一步就连不上模型。

        这条分支和「模型跑偏没拿到证据」是两条不同的降级入口，
        必须都能落到规则引擎，否则用户会看到一片空白。
        """
        temp = tempfile.TemporaryDirectory(dir=ROOT / ".test-tmp")
        self.addCleanup(temp.cleanup)

        def dead_parser(question, **kwargs):
            kwargs["provider"].next_message([{"role": "user", "content": question}])

        app = create_app(
            Settings(data_dir=Path(temp.name)),
            provider_factory=lambda: DeadProvider(),
            intent_parser=dead_parser,
        )
        with TestClient(app) as client:
            demo = next(d for d in client.get("/api/datasets").json() if d["simulated"])
            session = client.post("/api/sessions", json={
                "dataset_id": demo["id"], "product_id": "A",
                "start_date": "2026-10-19", "end_date_exclusive": "2026-10-26",
            }).json()
            task = client.post(f"/api/sessions/{session['id']}/tasks",
                               json={"question": "近一周一次通过率为什么下降", "mode": "ollama"}).json()
            deadline = time.monotonic() + 25
            while time.monotonic() < deadline:
                task = client.get("/api/tasks/" + task["id"]).json()
                if task["status"] not in ("queued", "running"):
                    break
                time.sleep(0.05)

        self.assertEqual(task["status"], "completed", task.get("message"))
        self.assertEqual(task["mode"], "offline")
        self.assertTrue([item for item in task["evidence"] if "scope" in item])
        self.assertIn("规则引擎", task["report"])

    def test_model_down_still_returns_data(self):
        session = self.client.post(
            "/api/sessions",
            json={
                "dataset_id": self.demo["id"],
                "product_id": "A",
                "start_date": "2026-10-19",
                "end_date_exclusive": "2026-10-26",
            },
        ).json()
        response = self.client.post(
            f"/api/sessions/{session['id']}/tasks",
            json={"question": "近一周一次通过率为什么下降", "mode": "ollama"},
        )
        self.assertEqual(response.status_code, 202, response.text)
        task = response.json()
        deadline = time.monotonic() + 25
        while time.monotonic() < deadline:
            task = self.client.get("/api/tasks/" + task["id"]).json()
            if task["status"] not in ("queued", "running"):
                break
            time.sleep(0.05)

        self.assertEqual(task["status"], "completed", task.get("message"))
        self.assertEqual(task["mode"], "offline")
        evidence = [item for item in task["evidence"] if "scope" in item]
        self.assertTrue(evidence, "降级后必须仍有数据证据")
        self.assertTrue(task.get("report"), "降级后仍应生成可下载报告")
        # 结论要能说明「模型没参与」，否则用户会以为这是模型给出的推理
        self.assertIn("规则引擎", task["report"])
