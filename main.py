"""托管环境启动入口：端口从 PORT 环境变量读取，绑定 0.0.0.0。

不依赖 shell 展开 $PORT（托管沙箱的启动命令里变量可能不会被替换），
一律由 Python 自己读环境变量，避免「--port 后没有参数」这类启动失败。
"""
import os

import uvicorn

if __name__ == "__main__":
    port = int(os.environ.get("PORT") or os.environ.get("SERVER_PORT") or "8000")
    uvicorn.run("server.app:app", host="0.0.0.0", port=port, log_level="info")
