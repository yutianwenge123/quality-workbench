"""浏览器中继：让「网页在云端 + 模型在本机」这种组合真正跑通。

为什么需要它
------------
页面部署在云端时，服务端的 127.0.0.1 是云容器的回环地址，无论用户电脑上装没装
Ollama，服务端都看不到——这就是「本机明明装了模型，界面却说没检测到」的根因。

做法
----
用户浏览器（就跑在那台装了 Ollama 的电脑上）充当代理：

    后端要调模型 → 把请求挂进队列 → 浏览器长轮询取走 → 直接 request 本机 Ollama
                → 把结果回传 → 后端拿到 assistant 消息，继续跑分析循环

好处是数据只在这台电脑内部流动，不上传云端；代价是需要页面保持打开。

两种中继端
----------
1) 浏览器中继：页面里的 JS 长轮询取活。零安装，但受浏览器「本地网络访问」限制，
   公网页面常常拿不到访问 127.0.0.1 的权限（用户点了允许也未必生效）。
2) 本机连接器：用户下载一个 .cmd，双击后由**本机进程**主动连云端取活（出站 HTTPS），
   再调本机 Ollama。完全不经过浏览器，因此不受 LNA、CORS、代理影响，是最可靠的方式。

约定
----
- 中继只在本机预设（model_provider == "ollama"）且用户明确选择过本机模型时启用。
- 中继端不在线时立刻抛错，交给上层的规则引擎降级，绝不让分析卡死。
"""
import json
import threading
import time
import uuid
from collections import deque

_LOCK = threading.Lock()
_CLIENTS: dict = {}
# 当前生效的中继：{"client_id": str, "model": str, "host": str}
_RELAY: dict = {"client_id": None, "model": None, "host": None}

WAIT_MIN = 0.5
WAIT_MAX = 25.0
ONLINE_TTL = 50.0
CALL_TIMEOUT = 240.0
DEFAULT_HOST = "http://127.0.0.1:11434"


def _client(client_id: str) -> dict:
    """取（必要时创建）一个浏览器中继会话。调用方需持有 _LOCK。"""
    client = _CLIENTS.get(client_id)
    if client is None:
        client = {
            "queue": deque(),
            "pending": {},
            "cv": threading.Condition(_LOCK),
            "seen": 0.0,
            "host": "",
            "models": [],
            "version": "",
            "error": None,
            "agent": False,
        }
        _CLIENTS[client_id] = client
    return client


def register(client_id: str, *, host: str = "", models=None, version: str = "", error: str = None,
             agent: bool = False) -> dict:
    """中继端报到：告诉后端「我这台机器上有这些模型」。同时刷新在线时间。

    agent=True 表示这是本机连接器（独立进程），False 表示浏览器中继。
    """
    with _LOCK:
        client = _client(client_id)
        client["seen"] = time.time()
        client["host"] = host or client["host"]
        if models is not None:
            client["models"] = list(models)
        client["version"] = version or client["version"]
        client["error"] = error
        if agent:
            client["agent"] = True
    return {"ok": True}


def info(client_id: str) -> dict:
    """某个中继端的详情，供向导展示「连上了这台机器、有这些模型」。"""
    client = _CLIENTS.get(client_id or "")
    if not client:
        return {"online": False, "models": [], "host": "", "version": "", "agent": False}
    return {
        "online": time.time() - client["seen"] < ONLINE_TTL,
        "models": list(client["models"]),
        "host": client["host"],
        "version": client["version"],
        "agent": client["agent"],
        "error": client["error"],
    }


def online(client_id: str) -> bool:
    client = _CLIENTS.get(client_id or "")
    return bool(client) and (time.time() - client["seen"] < ONLINE_TTL)


def take(client_id: str, wait: float = 20.0):
    """浏览器长轮询：有活就领走，没活就挂住最多 wait 秒。"""
    wait = min(max(float(wait or 0), WAIT_MIN), WAIT_MAX)
    with _LOCK:
        client = _client(client_id)
        client["seen"] = time.time()
        deadline = time.time() + wait
        while True:
            if client["queue"]:
                return client["queue"].popleft()
            remaining = deadline - time.time()
            if remaining <= 0:
                return None
            client["cv"].wait(min(remaining, 5.0))


def deliver(client_id: str, req_id: str, *, ok: bool, message=None, error: str = None,
            raw: str = None) -> dict:
    """中继端回传结果。raw 是 Ollama 的原始响应文本（连接器走这条路，避免二次拼装 JSON）。

    找不到请求说明已超时放弃，直接忽略。
    """
    if raw is not None and ok:
        try:
            parsed = json.loads(raw)
        except ValueError:
            parsed, ok = None, False
            error = "本机返回的内容不是合法 JSON"
        else:
            if isinstance(parsed, dict) and parsed.get("error"):
                ok, error = False, str(parsed.get("error"))[:400]
            elif isinstance(parsed, dict):
                message = parsed.get("message") or message
            else:
                ok, error = False, "本机返回的结构不符合预期"
    with _LOCK:
        client = _client(client_id)
        client["seen"] = time.time()
        slot = client["pending"].get(req_id)
        if slot is None:
            return {"ok": False, "stale": True}
        slot["ok"] = ok
        slot["message"] = message
        slot["error"] = error
        slot["event"].set()
        client["cv"].notify_all()
    return {"ok": True}


def _call(client_id: str, payload: dict, timeout: float = CALL_TIMEOUT):
    """后端阻塞等待一次浏览器往返；超时直接报错，由上层降级。"""
    if not online(client_id):
        raise RuntimeError(
            "本机模型中继不在线：请在本机双击运行「本机模型连接器」，或改用云端模型")
    with _LOCK:
        client = _client(client_id)
        req_id = uuid.uuid4().hex
        slot = {"ok": None, "message": None, "error": None, "event": threading.Event()}
        client["pending"][req_id] = slot
        client["queue"].append({"id": req_id, "payload": payload})
        client["cv"].notify_all()
    if not slot["event"].wait(timeout):
        with _LOCK:
            client["pending"].pop(req_id, None)
        raise RuntimeError("本机模型响应超时（浏览器中继没有回传结果）")
    with _LOCK:
        client["pending"].pop(req_id, None)
    if not slot["ok"]:
        raise RuntimeError(slot["error"] or "本机模型调用失败")
    return slot["message"]


# --------------------------------------------------------------------------
# 中继开关
# --------------------------------------------------------------------------


def enable(client_id: str, model: str, host: str = "") -> dict:
    with _LOCK:
        _RELAY.update(client_id=client_id, model=model, host=host)
    return dict(_RELAY)


def disable() -> None:
    with _LOCK:
        _RELAY.update(client_id=None, model=None, host=None)


def current() -> dict:
    with _LOCK:
        state = dict(_RELAY)
    client_id = state.get("client_id") or ""
    state["online"] = online(client_id)
    detail = info(client_id)
    state["models"] = detail["models"]
    state["version"] = detail["version"]
    state["agent"] = detail["agent"]
    return state


def active_model() -> str:
    """中继生效时的模型名；未启用返回空串。"""
    state = current()
    if state.get("client_id") and state["online"]:
        return state.get("model") or ""
    return ""


class RelayProvider:
    """把模型调用转发到用户这台机器（浏览器或连接器），再取回 assistant 消息。

    与 OllamaProvider 的返回结构保持一致，分析循环无需感知差异；
    `ollama_native` 让意图解析走 Ollama 原生的 JSON Schema 约束。

    作业里带的是**已经拼好的完整请求 JSON 字符串**：连接器（PowerShell）不需要解析
    再重拼，原样 POST 给本机 Ollama 即可，避免任何序列化损耗。
    """

    ollama_native = True

    def __init__(self, model: str, client_id: str, host: str = ""):
        self.model = model
        self.client_id = client_id
        self.host = (host or DEFAULT_HOST).rstrip("/")

    def _chat(self, body: dict, timeout: float) -> dict:
        payload = {
            "url": f"{self.host}/api/chat",
            "json": json.dumps({**body, "model": self.model, "stream": False}),
            "model": self.model,
            "host": self.host,
            "body": body,
        }
        reply = _call(self.client_id, payload,
                      timeout=max(CALL_TIMEOUT, float(timeout or 0)))
        return reply if isinstance(reply, dict) else {}

    def ping(self, timeout: float = 60) -> dict:
        """最小化试探：确认这台机器上的模型真的能应答，返回耗时。"""
        started = time.time()
        message = self._chat({
            "messages": [{"role": "user", "content": "只回复两个字：可用"}],
            "think": False,
            "options": {"temperature": 0, "num_predict": 16},
        }, timeout)
        return {
            "latency_ms": int((time.time() - started) * 1000),
            "reply": str(message.get("content") or "").strip()[:60],
        }

    def next_message(self, messages: list, timeout: float = 300) -> dict:
        from quality_agent.model import TOOLS

        message = self._chat({
            "messages": messages,
            "tools": TOOLS,
            "think": False,
            "options": {"temperature": 0, "num_ctx": 8192},
        }, timeout)
        out: dict = {"role": "assistant", "content": message.get("content") or ""}
        calls = message.get("tool_calls") or []
        if isinstance(calls, dict):  # 某些端只回传单个对象，统一成列表
            calls = [calls]
        if calls:
            normalized = []
            for item in calls:
                if not isinstance(item, dict):
                    continue
                fn = item.get("function") or {}
                args = fn.get("arguments")
                if isinstance(args, str):
                    try:
                        args = json.loads(args)
                    except Exception:
                        args = {}
                normalized.append({"function": {"name": fn.get("name"), "arguments": args or {}}})
            if normalized:
                out["tool_calls"] = normalized
        return out

    def structured(self, system_prompt: str, user_text: str, schema: dict | None = None) -> str:
        body = {
            "messages": [{"role": "system", "content": system_prompt},
                         {"role": "user", "content": user_text}],
            "format": schema or "json",
            "think": False,
            "options": {"temperature": 0, "num_ctx": 8192},
        }
        return self._chat(body, 300).get("content") or ""


def build_provider(settings):
    """优先走中继；中继未启用时退回原来的直连 Ollama。"""
    from quality_agent.model import build_provider as build_direct

    provider = getattr(settings, "model_provider", None) or "ollama"
    if provider == "cloud":
        return build_direct(settings)
    state = current()
    if state.get("client_id"):
        # 用户已选择「本机模型 + 浏览器中继」：必须走中继，直连一定失败
        return RelayProvider(settings.model, state["client_id"], state.get("host") or "")
    return build_direct(settings)
