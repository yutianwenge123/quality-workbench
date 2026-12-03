"""本地模型一键安装链路：状态体检与启用校验。

拉取进度依赖真实 Ollama，这里只测「没装/没拉」这两种最常见的用户状态，
以及「选了一个本机没有的模型」必须被拦下来，而不是让分析在后面莫名失败。
"""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from quality_agent.config import ROOT
from server import local_model
from server.app import create_app
from server.settings import Settings


class LocalModelTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temp_root = ROOT / ".test-tmp"
        temp_root.mkdir(exist_ok=True)
        cls.temp = tempfile.TemporaryDirectory(dir=temp_root)
        cls.settings = Settings(data_dir=Path(cls.temp.name))

    @classmethod
    def tearDownClass(cls):
        cls.temp.cleanup()

    def test_status_when_ollama_missing_gives_actionable_hint(self):
        down = {"running": False, "models": [], "error": "连不上 http://127.0.0.1:11434，通常是 Ollama 没有启动。"}
        with patch.object(local_model, "probe", return_value=down):
            status = local_model.status(self.settings)
        self.assertFalse(status["running"])
        self.assertIn("Ollama", status["error"])
        # 一定要给出下载入口，否则用户到这一步就断了
        self.assertTrue(status["download_url"].startswith("https://ollama.com/"))
        self.assertTrue(status["install_hint"])
        self.assertTrue(status["recommended"])

    def test_use_rejects_model_not_pulled(self):
        app = create_app(Settings(data_dir=Path(self.temp.name)))
        running = {"running": True, "models": [{"name": "qwen2.5:1.5b"}], "error": None}
        with TestClient(app) as client, patch.object(local_model, "probe", return_value=running):
            response = client.post("/api/model/local/use", json={"model": "not-pulled:7b"})
        self.assertEqual(response.status_code, 400, response.text)
        self.assertIn("请先完成拉取", response.text)


if __name__ == "__main__":
    unittest.main()
