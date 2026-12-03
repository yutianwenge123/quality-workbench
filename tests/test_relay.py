"""浏览器中继的回归测试。

要保证的是：页面在云端、模型在本机时，模型调用能绕回用户这台电脑；
浏览器不在线时必须立刻报错（交由规则引擎降级），不能挂死分析线程。
"""
import threading
import time
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from fastapi.testclient import TestClient

from server import relay
from server.app import create_app
from server.settings import Settings


class RelayTest(unittest.TestCase):
    def setUp(self):
        relay._CLIENTS.clear()
        relay.disable()
        self.temp = TemporaryDirectory()
        self.app = create_app(Settings(data_dir=Path(self.temp.name)))
        self.client = TestClient(self.app)
        self.client.__enter__()

    def tearDown(self):
        self.client.__exit__(None, None, None)
        self.temp.cleanup()
        relay._CLIENTS.clear()
        relay.disable()

    def test_register_keeps_model_list(self):
        response = self.client.post(
            "/api/model/local/relay",
            json={"client_id": "client-aaaa", "host": "http://127.0.0.1:11434",
                  "models": ["qwen3.5:9b"], "version": "0.40.14"},
        )
        self.assertEqual(response.status_code, 200)
        self.assertTrue(relay.online("client-aaaa"))
        self.assertEqual(relay._CLIENTS["client-aaaa"]["models"], ["qwen3.5:9b"])

    def test_poll_returns_204_when_idle(self):
        response = self.client.get("/api/model/local/relay/poll",
                                   params={"client_id": "client-bbbb", "wait": 0.2})
        self.assertEqual(response.status_code, 204)

    def test_call_roundtrip_through_http(self):
        """后端挂一个调用 → 浏览器长轮询取走 → 回传结果 → 后端拿到消息。"""
        client_id = "client-cccc"
        self.client.post("/api/model/local/relay", json={"client_id": client_id})
        result = {}

        def backend():
            result["message"] = relay._call(client_id, {"model": "qwen3.5:9b", "messages": []}, timeout=10)

        worker = threading.Thread(target=backend)
        worker.start()

        job = None
        for _ in range(40):
            response = self.client.get("/api/model/local/relay/poll",
                                       params={"client_id": client_id, "wait": 0.5})
            if response.status_code == 200:
                job = response.json()
                break
        self.assertIsNotNone(job, "长轮询没有领到后端挂起的调用")
        self.assertEqual(job["payload"]["model"], "qwen3.5:9b")

        self.client.post("/api/model/local/relay/result", json={
            "client_id": client_id, "id": job["id"], "ok": True,
            "message": {"role": "assistant", "content": "本机模型已应答"},
        })
        worker.join(timeout=10)
        self.assertEqual(result["message"]["content"], "本机模型已应答")

    def test_provider_normalizes_tool_calls(self):
        """浏览器回传的工具调用要整理成 runtime 认识的结构。"""
        client_id = "client-dddd"
        relay.register(client_id, models=["qwen3.5:9b"])
        provider = relay.RelayProvider("qwen3.5:9b", client_id)

        def browser():
            job = relay.take(client_id, wait=5)
            relay.deliver(client_id, job["id"], ok=True, message={
                "role": "assistant", "content": "",
                "tool_calls": [{"function": {"name": "query_metrics",
                                             "arguments": '{"metric": "fpy"}'}}],
            })

        threading.Thread(target=browser).start()
        message = provider.next_message([{"role": "user", "content": "查一下"}], timeout=10)
        self.assertEqual(message["tool_calls"][0]["function"]["name"], "query_metrics")
        self.assertEqual(message["tool_calls"][0]["function"]["arguments"], {"metric": "fpy"})

    def test_offline_relay_fails_fast(self):
        relay.enable("client-gone", "qwen3.5:9b")
        started = time.time()
        with self.assertRaises(RuntimeError) as ctx:
            relay._call("client-gone", {"model": "qwen3.5:9b", "messages": []}, timeout=5)
        self.assertIn("中继不在线", str(ctx.exception))
        self.assertLess(time.time() - started, 2, "浏览器不在线时不应该等超时")

    def test_use_endpoint_trusts_browser_evidence(self):
        """云端页面：服务端看不到 Ollama，以浏览器实测的模型列表为准并启用中继。"""
        response = self.client.post("/api/model/local/use", json={
            "model": "qwen3.5:9b",
            "client_id": "client-eeee",
            "host": "http://127.0.0.1:11434",
            "models": ["qwen3.5:9b"],
        })
        self.assertEqual(response.status_code, 200, response.text)
        payload = response.json()
        self.assertTrue(payload["relay"])
        self.assertEqual(payload["model"], "qwen3.5:9b")
        self.assertEqual(relay.current()["client_id"], "client-eeee")

    def test_use_endpoint_rejects_unknown_model(self):
        response = self.client.post("/api/model/local/use", json={
            "model": "not-installed:1b",
            "client_id": "client-ffff",
            "models": ["qwen3.5:9b"],
        })
        self.assertEqual(response.status_code, 400)
        self.assertIn("没有 not-installed:1b", response.json()["detail"])

    def test_build_provider_prefers_relay_for_local_preset(self):
        from server.model_settings import apply_preset
        from server.settings import Settings as S

        settings = apply_preset(S(data_dir=Path(self.temp.name)), "ollama-local")
        relay.register("client-hhhh", models=["qwen3.5:9b"])
        relay.enable("client-hhhh", "qwen3.5:9b")
        provider = relay.build_provider(settings)
        self.assertIsInstance(provider, relay.RelayProvider)
        self.assertEqual(provider.client_id, "client-hhhh")


if __name__ == "__main__":
    unittest.main()
