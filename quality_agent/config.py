import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REFERENCE_DATE = os.getenv("QUALITY_REFERENCE_DATE", "2026-10-26")
MODEL = os.getenv("QUALITY_MODEL", "qwen3.5:9b")
OLLAMA_HOST = os.getenv("QUALITY_OLLAMA_HOST", "http://127.0.0.1:11434")
# 模型来源：ollama=本地，cloud=云端 OpenAI 兼容接口
MODEL_PROVIDER = os.getenv("QUALITY_MODEL_PROVIDER", "ollama")
CLOUD_BASE_URL = os.getenv("QUALITY_CLOUD_BASE_URL", "")
CLOUD_API_KEY = os.getenv("QUALITY_CLOUD_API_KEY", "")
CLOUD_MODEL = os.getenv("QUALITY_CLOUD_MODEL", "") or MODEL


def sqlite_path() -> Path:
    return Path(os.getenv("QUALITY_DB_PATH", str(ROOT / "data" / "quality.db")))


def postgres_url(admin: bool = False) -> str:
    key = "QUALITY_ADMIN_DATABASE_URL" if admin else "QUALITY_DATABASE_URL"
    return os.getenv(key, "")
