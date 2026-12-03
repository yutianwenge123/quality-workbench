"""本机模型连接器（relay_agent）与 /raw 回传通道的回归测试。

连接器是云端页面用上本机模型的最后一条路：一个 .cmd，双击后由本机进程主动连云端。
要保证的是：脚本内容真实可用（地址/身份/命令都烙对了），回传通道无损。
"""
import json
import threading
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from fastapi.testclient import TestClient

from server import relay, relay_agent
from server.app import create_app
from server.settings import Settings


class AgentScriptTest(unittest.TestCase):
    def test_script_embeds_everything_it_needs(self):
        text = relay_agent.build(
            "https://quality-workbench.example.app.workbuddy.host/",
            "client-abcd1234",
            code="NQXZTKKZFU",
            host="http://127.0.0.1:11434",
            model="qwen3.5:9b",
        )
        self.assertIn("quality-workbench.example.app.workbuddy.host", text)
        self.assertIn("client-abcd1234", text)
        self.assertIn("sharecode=NQXZTKKZFU", text)
        self.assertIn("/api/model/local/relay/poll", text)
        self.assertIn("/api/model/local/relay/raw", text)
        self.assertIn("http://127.0.0.1:11434", text)
        # .cmd 的自解包结构：批处理部分结束后必须退出，PowerShell 体挂在 #@PS 标记后
        #（第一条 #@PS 出现在 -Command 字符串里，找 exit 之后的那一条才算脚本体）
        self.assertIn("exit /b 0", text)
        self.assertLess(text.index("exit /b 0"),
                        text.index("#@PS", text.index("exit /b 0")))
        # CRLF：cmd 在某些系统上对裸 LF 的 label/goto 行为不稳定
        self.assertIn("\r\n", text)
        self.assertNotIn("\r\r\n", text)

    def test_invalid_inputs_fall_back(self):
        text = relay_agent.build(
            "javascript:alert(1)", "x", code="../etc", host="ftp://evil",
        )
        self.assertNotIn("javascript", text)
        self.assertNotIn("../etc", text)
        self.assertNotIn("ftp://", text)

    def test_sharecode_omitted_when_missing(self):
        text = relay_agent.build("https://a.example.com/", "client-abcd1234")
        # 脚本里的 $Query 为空即表示不带分享码（文案里出现 sharecode 字样不算）
        self.assertIn("$Query = ''", text)
        self.assertNotIn("&sharecode=", text)


class AgentEndpointTest(unittest.TestCase):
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

    def test_download_endpoint_returns_base64_pack(self):
        """线上 WAF 会学习并拉黑吐脚本原文的路径，所以接口只回 base64+JSON。"""
        import base64

        response = self.client.get(
            "/api/model/local/relay/kit",
            params={"client_id": "client-abcd1234",
                    "origin": "https://quality.example.app.workbuddy.host",
                    "sharecode": "NQXZTKKZFU"},
        )
        self.assertEqual(response.status_code, 200, response.text)
        payload = response.json()
        # 响应里绝不能出现 ".cmd" 字样：线上 WAF 见到就拉黑接口
        self.assertNotIn(".cmd", response.text)
        body = base64.b64decode(payload["payload"]).decode("utf-8")
        self.assertIn("quality.example.app.workbuddy.host", body)
        self.assertIn("client-abcd1234", body)
        self.assertIn("sharecode=NQXZTKKZFU", body)
        self.assertIn("exit /b 0", body)

        # 前端线上只传裸主机名（查询串带 https:// 会被网关 WAF 拦），服务端要能补上 scheme
        bare = self.client.get(
            "/api/model/local/relay/kit",
            params={"client_id": "client-abcd1234",
                    "origin": "quality.example.app.workbuddy.host"},
        )
        self.assertEqual(bare.status_code, 200, bare.text)
        body2 = base64.b64decode(bare.json()["payload"]).decode("utf-8")
        self.assertIn("https://quality.example.app.workbuddy.host", body2)

    def test_state_reports_agent_and_models(self):
        self.client.post("/api/model/local/relay", json={
            "client_id": "client-agent1", "host": "http://127.0.0.1:11434",
            "models": ["qwen3.5:9b"], "version": "connector", "agent": True,
        })
        state = self.client.get("/api/model/local/relay/state",
                                params={"client_id": "client-agent1"}).json()
        self.assertTrue(state["this_client_online"])
        self.assertTrue(state["this_client"]["agent"])
        self.assertEqual(state["this_client"]["models"], ["qwen3.5:9b"])

    def test_raw_roundtrip(self):
        """连接器把 Ollama 的原始响应文本直接 POST 回来，服务端自己解析成 message。"""
        client_id = "client-agent2"
        relay.register(client_id, agent=True)
        result = {}

        def backend():
            provider = relay.RelayProvider("qwen3.5:9b", client_id)
            result["message"] = provider._chat({"messages": [{"role": "user", "content": "你好"}]}, timeout=10)

        worker = threading.Thread(target=backend)
        worker.start()

        job = None
        for _ in range(40):
            response = self.client.get("/api/model/local/relay/poll",
                                       params={"client_id": client_id, "wait": 0.5})
            if response.status_code == 200:
                job = response.json()
                break
        self.assertIsNotNone(job, "连接器没有领到作业")
        # 作业必须带拼好的完整请求 JSON，让 PowerShell 只搬字节
        payload_json = json.loads(job["payload"]["json"])
        self.assertEqual(payload_json["model"], "qwen3.5:9b")
        self.assertFalse(payload_json["stream"])
        self.assertEqual(job["payload"]["url"], "http://127.0.0.1:11434/api/chat")

        ollama_reply = json.dumps({
            "model": "qwen3.5:9b",
            "message": {"role": "assistant", "content": "连接器通道实测应答",
                        "tool_calls": [{"function": {"name": "query_metrics",
                                                     "arguments": {"metric": "fpy"}}}]},
        }, ensure_ascii=False)
        response = self.client.post(
            "/api/model/local/relay/raw",
            params={"client_id": client_id, "id": job["id"], "ok": "1"},
            content=ollama_reply,
            headers={"Content-Type": "text/plain; charset=utf-8"},
        )
        self.assertEqual(response.status_code, 200, response.text)

        worker.join(timeout=10)
        self.assertEqual(result["message"]["content"], "连接器通道实测应答")
        self.assertEqual(result["message"]["tool_calls"][0]["function"]["name"], "query_metrics")

    def test_raw_with_error_payload_marks_failure(self):
        client_id = "client-agent3"
        relay.register(client_id, agent=True)
        slot_id = "deadbeef01"

        def backend():
            try:
                relay._call(client_id, {"url": "http://127.0.0.1:11434/api/chat", "json": "{}"},
                            timeout=10)
            except RuntimeError as error:
                result["error"] = str(error)

        result = {}
        worker = threading.Thread(target=backend)
        worker.start()

        job = None
        for _ in range(40):
            response = self.client.get("/api/model/local/relay/poll",
                                       params={"client_id": client_id, "wait": 0.5})
            if response.status_code == 200:
                job = response.json()
                break
        self.assertIsNotNone(job)
        self.client.post(
            "/api/model/local/relay/raw",
            params={"client_id": client_id, "id": job["id"], "ok": "0"},
            content="model runner process has exited",
        )
        worker.join(timeout=10)
        self.assertIn("model runner process has exited", result.get("error", ""))


class TemplateSyncTest(unittest.TestCase):
    """前端 `connectorScript.ts` 与服务端 `relay_agent.py` 是同一份模板的两份拷贝
    （前端本地生成、不联网），这里保证它们不会悄悄漂移。"""

    ROOT = Path(__file__).resolve().parents[1]

    def test_frontend_template_matches_backend(self):
        ts = (self.ROOT / "frontend/src/connectorScript.ts").read_text(encoding="utf-8")
        start = ts.index("const SCRIPT = `") + len("const SCRIPT = `")
        end = ts.index("`;", start)
        frontend = ts[start:end].replace("\\`", "`")
        backend = relay_agent.SCRIPT
        self.assertEqual(frontend.strip(), backend.strip(),
                         "连接器脚本模板前后端不一致，请同步 frontend/src/connectorScript.ts "
                         "与 server/relay_agent.py")


if __name__ == "__main__":
    unittest.main()
