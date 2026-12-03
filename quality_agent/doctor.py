import argparse
import importlib.metadata
import json
import sys

from .config import MODEL, OLLAMA_HOST, REFERENCE_DATE, postgres_url, sqlite_path


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--model", action="store_true", help="额外连接 Ollama，检查模型是否存在")
    args = parser.parse_args()
    versions = {}
    for name in ("pydantic", "ollama", "langgraph", "streamlit", "psycopg"):
        try:
            versions[name] = importlib.metadata.version(name)
        except importlib.metadata.PackageNotFoundError:
            versions[name] = "未安装"
    print(json.dumps({"python": sys.version.split()[0], "packages": versions,
                      "database": "PostgreSQL" if postgres_url() else str(sqlite_path()),
                      "reference_date": REFERENCE_DATE, "model": MODEL,
                      "ollama_host": OLLAMA_HOST}, ensure_ascii=False, indent=2))
    if args.model:
        from quality_agent.model import ollama_show

        try:
            info = ollama_show(OLLAMA_HOST, MODEL, timeout=10)
            print("模型存在；声明的能力：", info.get("capabilities"))
            print("此检查不代表工具调用或中文分析效果已经通过。")
        except Exception as error:
            raise SystemExit(f"模型检查失败：{type(error).__name__}: {error}")
