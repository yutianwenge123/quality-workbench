"""本地 Ollama 的安装与模型拉取。

目标：没装过 Ollama 的人，也能在界面上把「下载 → 安装 → 拉模型 → 试跑 → 启用」
一次走完，而不是让他去命令行敲 ollama pull。

约定：
- 只在本地部署时真正有用（云端沙箱跑不了本地模型），因此所有失败都返回可读的
  中文提示，前端据 running/cli_installed 给不同引导。
- 进度走 SSE：拉一个 1~2GB 的模型要几分钟，没有进度条用户会以为卡死。
"""
import json
import shutil
import sys

import httpx

from . import model_catalog as catalog
from .model_settings import active_ollama_model, effective

# 体积与定位都写在推荐里，避免用户拉一个 9B 模型在轻薄本上跑到超时
RECOMMENDED = [
    {
        "model": "qwen2.5:1.5b",
        "size": "约 1.0 GB",
        "note": "中文表达好、体积小，无独显笔记本也能跑",
        "recommended": True,
    },
    {
        "model": "llama3.2:1b",
        "size": "约 1.3 GB",
        "note": "最轻，启动最快，适合只看流程",
    },
    {
        "model": "qwen2.5:3b",
        "size": "约 1.9 GB",
        "note": "结论更细，建议 8GB 以上内存",
    },
]

DOWNLOAD_URL = {
    "win32": "https://ollama.com/download/OllamaSetup.exe",
    "darwin": "https://ollama.com/download/Ollama-darwin.zip",
    "linux": "https://ollama.com/install.sh",
}

INSTALL_HINT = {
    "win32": "双击下载的 OllamaSetup.exe → 一路「下一步」→ 装完托盘会出现羊驼图标，服务自动启动。",
    "darwin": "解压后把 Ollama 拖进「应用程序」并打开一次，菜单栏出现羊驼图标即已启动。",
    "linux": "在终端执行 curl -fsSL https://ollama.com/install.sh | sh，安装完会自动拉起服务。",
}


def host_of(settings) -> str:
    return (effective(settings).ollama_host or "http://127.0.0.1:11434").rstrip("/")


def probe(host: str, timeout: float = 2.5) -> dict:
    """探活：能拿到 /api/tags 就说明服务在跑，顺带取出已有模型列表。

    trust_env=False：本机地址绝不能走系统代理。装了代理软件的机器上 HTTP_PROXY 会让
    httpx 把 127.0.0.1 的请求发给代理，结果就是「明明装了 Ollama 却探测不到」。
    """
    try:
        with httpx.Client(timeout=timeout, trust_env=False) as client:
            response = client.get(f"{host}/api/tags")
            response.raise_for_status()
            payload = response.json()
        models = [
            {"name": item.get("name"), "size": item.get("size")}
            for item in payload.get("models", [])
            if item.get("name")
        ]
        return {"running": True, "models": models, "error": None}
    except Exception as error:  # 连不上就是没启动，不是异常
        return {"running": False, "models": [], "error": _explain(error, host)}


def _explain(error, host: str) -> str:
    text = f"{type(error).__name__}: {error}"
    if any(key in text.lower() for key in ("connect", "refused", "getaddrinfo", "timeout")):
        return f"连不上 {host}，通常是 Ollama 没有启动，或地址填错了。"
    return "检测本地引擎时出现问题，请确认 Ollama 正在运行后重试。"


def status(settings) -> dict:
    host = host_of(settings)
    info = probe(host)
    names = [item["name"] for item in info["models"]]
    current = effective(settings)
    # 当前生效的是云端预设时，active_model 不该显示云端模型名，
    # 否则界面上会出现「本地模型 = glm-4-flash」这种自相矛盾的说法。
    if current.model_provider == "ollama":
        active = current.model
    else:
        active = active_ollama_model() or catalog.require("ollama-local").get("model", "")
    return {
        "platform": sys.platform,
        "host": host,
        "cli_installed": shutil.which("ollama") is not None,
        "running": info["running"],
        "error": info["error"],
        "models": info["models"],
        "installed_names": names,
        "active_model": active,
        "active_ready": active in names,
        "provider": current.model_provider,
        "download_url": DOWNLOAD_URL.get(sys.platform, "https://ollama.com/download"),
        "install_hint": INSTALL_HINT.get(sys.platform, INSTALL_HINT["win32"]),
        "recommended": RECOMMENDED,
    }


def pull_events(host: str, model: str):
    """把 Ollama 的 /api/pull 流转成便于前端渲染的进度事件。"""
    url = f"{host}/api/pull"
    yield {"stage": "start", "message": f"开始拉取 {model}"}
    try:
        with httpx.Client(timeout=None, trust_env=False) as client:
            with client.stream("POST", url, json={"model": model, "stream": True}) as response:
                if response.status_code >= 400:
                    body = response.read().decode("utf-8", "ignore")[:300]
                    yield {"stage": "error", "message": f"拉取失败（HTTP {response.status_code}）：{body}"}
                    return
                for line in response.iter_lines():
                    if not line:
                        continue
                    try:
                        data = json.loads(line)
                    except json.JSONDecodeError:
                        continue
                    if data.get("error"):
                        yield {"stage": "error", "message": str(data["error"])[:300]}
                        return
                    total = data.get("total") or 0
                    completed = data.get("completed") or 0
                    percent = round(completed / total * 100, 1) if total else None
                    yield {
                        "stage": "progress",
                        "status": data.get("status") or "下载中",
                        "completed": completed,
                        "total": total,
                        "percent": percent,
                    }
    except Exception as error:
        yield {"stage": "error", "message": _explain(error, host)}
        return
    final = probe(host)
    if final["running"] and model in [item["name"] for item in final["models"]]:
        yield {"stage": "done", "message": f"{model} 已就绪", "models": [m["name"] for m in final["models"]]}
    else:
        yield {"stage": "error", "message": "拉取命令结束了，但模型列表里还没看到它，请重试或检查磁盘空间。"}
