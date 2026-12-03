"""Application configuration, independent of API and business services."""
import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

from quality_agent.config import (CLOUD_API_KEY, CLOUD_BASE_URL, CLOUD_MODEL,
                                  MODEL, MODEL_PROVIDER, OLLAMA_HOST,
                                  REFERENCE_DATE, ROOT)


@dataclass(frozen=True)
class Settings:
    data_dir: Path
    model: str = MODEL
    ollama_host: str = OLLAMA_HOST
    reference_date: str = REFERENCE_DATE
    frontend_dir: Path = (ROOT / "webapp") if (ROOT / "webapp").is_dir() else (ROOT / "frontend" / "dist")
    # 模型来源与云端配置
    model_provider: str = MODEL_PROVIDER
    cloud_base_url: str = CLOUD_BASE_URL
    cloud_api_key: str = CLOUD_API_KEY
    cloud_model: str = CLOUD_MODEL
    # 当前生效的模型预设 id（见 server/model_catalog.json）
    preset: str = ""

    @classmethod
    def from_env(cls):
        load_dotenv(ROOT / ".env")
        webapp = ROOT / "webapp"
        frontend = Path(os.getenv("QUALITY_FRONTEND_DIR") or (webapp if webapp.is_dir() else ROOT / "frontend" / "dist"))
        return cls(frontend_dir=frontend, data_dir=Path(os.getenv("QUALITY_APP_DATA_DIR", str(ROOT / "data" / "platform"))).resolve(),
                   model=os.getenv("QUALITY_MODEL", MODEL), ollama_host=os.getenv("QUALITY_OLLAMA_HOST", OLLAMA_HOST),
                   reference_date=os.getenv("QUALITY_REFERENCE_DATE", REFERENCE_DATE),
                   model_provider=os.getenv("QUALITY_MODEL_PROVIDER", MODEL_PROVIDER),
                   cloud_base_url=os.getenv("QUALITY_CLOUD_BASE_URL", CLOUD_BASE_URL),
                   cloud_api_key=os.getenv("QUALITY_CLOUD_API_KEY", CLOUD_API_KEY),
                   cloud_model=os.getenv("QUALITY_CLOUD_MODEL", CLOUD_MODEL),
                   preset=os.getenv("QUALITY_MODEL_PRESET", ""))
