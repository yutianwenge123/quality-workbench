"""One-process local launcher: python -m server."""
import argparse
import os
import threading
import webbrowser

import uvicorn

from .app import create_app
from .settings import Settings


def main():
    parser = argparse.ArgumentParser(description="Start Quality Workbench locally")
    # 部署平台监听 PORT 环境变量（默认 3000）；本地通过 start.cmd 显式传 --port 8501
    parser.add_argument("--port", type=int, default=int(os.getenv("PORT", "3000")))
    parser.add_argument("--host", default=os.getenv("HOST", "0.0.0.0"))
    parser.add_argument("--no-browser", action="store_true")
    args = parser.parse_args()
    # 部署环境（注入了 PORT）默认不打开浏览器
    no_browser = args.no_browser or "PORT" in os.environ
    settings = Settings.from_env()
    if not settings.frontend_dir.is_dir():
        raise SystemExit(
            "前端尚未构建：请先运行 setup.cmd，或在 frontend/ 目录执行 npm ci 与 npm run build。"
        )
    url = f"http://{'127.0.0.1' if args.host in ('0.0.0.0', '::') else args.host}:{args.port}"
    print("", flush=True)
    print(f"  质析 · 质量分析工作台已启动：{url}", flush=True)
    print("  浏览器会自动打开；关闭本窗口即停止服务（或按 Ctrl+C）。", flush=True)
    print("", flush=True)
    if not no_browser:
        opener = threading.Timer(1.5, lambda: webbrowser.open(url))
        opener.daemon = True
        opener.start()
    # 端口占用交给 uvicorn 抛错，避免部署沙箱里预检误判（老实例/代理可能短暂占用端口）
    uvicorn.run(create_app(settings), host=args.host, port=args.port, workers=1)


if __name__ == "__main__":
    main()
