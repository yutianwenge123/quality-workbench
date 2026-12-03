"""模型预设配置的读写：持久化到 .env 并立即生效（无需重启）。

- 当前生效预设：QUALITY_MODEL_PRESET
- 每个预设独立的 Key：QUALITY_MODEL_KEY_<PRESET_ID>
安全约定：API Key 只写入后端 .env 与环境变量，接口只返回掩码，绝不回传明文。
"""
import os
import re
import threading
from dataclasses import replace
from pathlib import Path

from quality_agent.config import ROOT

from . import model_catalog as catalog

ENV_PATH: Path = ROOT / ".env"
PRESET_ENV = "QUALITY_MODEL_PRESET"
# 本地模型的名称可以在界面上从「一键安装向导」里选，选了就记住，不再用目录里的默认值
OLLAMA_MODEL_ENV = "QUALITY_OLLAMA_MODEL"

RUNTIME: dict = {"preset": None, "keys": {}, "ollama_model": None}
_LOCK = threading.Lock()


def active_ollama_model() -> str:
    return RUNTIME.get("ollama_model") or os.environ.get(OLLAMA_MODEL_ENV, "") or ""


def set_ollama_model(model: str) -> str:
    """记住用户选定的本地模型名（写 .env，重启后仍然生效）。"""
    model = (model or "").strip()
    if not model:
        raise ValueError("请选择要使用的本地模型")
    with _LOCK:
        _write_env({OLLAMA_MODEL_ENV: model})
        os.environ[OLLAMA_MODEL_ENV] = model
        RUNTIME["ollama_model"] = model
    return model


def mask_key(key: str | None) -> str:
    if not key:
        return ""
    return f"****{key[-4:]}" if len(key) > 4 else "****"


def active_preset_id(settings) -> str:
    candidate = RUNTIME.get("preset") or getattr(settings, "preset", "") or ""
    if catalog.get(candidate):
        return candidate
    return catalog.default_id()


def preset_key(preset_id: str, settings=None) -> str:
    """优先运行时、其次进程环境、最后兼容旧版单一云端 Key。"""
    if preset_id in RUNTIME["keys"]:
        return RUNTIME["keys"][preset_id]
    value = os.environ.get(catalog.env_key_name(preset_id))
    if value:
        return value
    preset = catalog.get(preset_id)
    if settings is not None and preset and preset.get("provider") == "cloud":
        # 仅当旧配置指向同一厂商端点时才复用旧 Key，避免把 A 厂密钥发给 B 厂
        if getattr(settings, "cloud_base_url", "") == preset.get("base_url"):
            return getattr(settings, "cloud_api_key", "") or ""
    return ""


def apply_preset(settings, preset_id: str):
    """把某个预设的配置投影到 Settings 上，供 build_provider 直接使用。"""
    preset = catalog.require(preset_id)
    # 云端预设始终读取自己的 Key（自建端点可为空），本地预设不需要 Key
    key = preset_key(preset_id, settings) if preset.get("provider") == "cloud" else ""
    # 本地预设允许用「安装向导」里选定的模型名覆盖目录默认值
    model = preset["model"]
    if preset.get("provider") == "ollama":
        model = active_ollama_model() or model
    return replace(
        settings,
        preset=preset_id,
        model_provider=preset["provider"],
        cloud_base_url=preset["base_url"],
        cloud_model=preset["model"],
        cloud_api_key=key,
        model=model,
        ollama_host=preset.get("host") or settings.ollama_host,
    )


def effective(settings):
    """当前生效预设对应的设置对象。"""
    return apply_preset(settings, active_preset_id(settings))


def settings_for_mode(settings, mode: str):
    """按分析模式解析设置：mode 为预设 id，或遗留的 ollama / cloud。"""
    if mode in ("ollama", "cloud"):
        return effective(settings)
    return apply_preset(settings, catalog.require(mode).get("id"))


def describe(settings) -> dict:
    """前端渲染用视图：目录 + 各自 Key 状态（掩码），不含明文。

    列表顺序即「免费优先」顺序：本地免 Key → 免费额度 → 赠送额度 → 按量付费。
    """
    active_id = active_preset_id(settings)
    presets = []
    for index, preset in enumerate(catalog.all_presets()):
        needs_key = bool(preset.get("needs_key"))
        tier = catalog.tier_of(preset)
        key = preset_key(preset["id"], settings)
        presets.append({
            "id": preset["id"],
            "name": preset["name"],
            "provider": preset["provider"],
            "base_url": preset["base_url"],
            "model": preset["model"],
            "needs_key": needs_key,
            "tier": tier,
            "tier_label": catalog.tier_label(preset),
            "tier_group": catalog.group_of(preset),
            "free": catalog.is_free(preset),
            "free_no_key": not needs_key,
            "free_note": preset.get("free_note", ""),
            "badge": catalog.tier_label(preset),
            "verified": preset.get("verified", ""),
            "model_verified": bool(preset.get("model_verified")),
            "note": preset.get("note", ""),
            "docs": preset.get("docs", ""),
            "signup_url": preset.get("signup_url", ""),
            "signup_hint": preset.get("signup_hint", ""),
            "has_key": bool(key),
            "api_key_masked": mask_key(key),
            "ready": (not needs_key) or bool(key),
            "active": preset["id"] == active_id,
            "priority": index,
        })
    active = next((item for item in presets if item["active"]), presets[0] if presets else None)
    free_ids = [item["id"] for item in presets if item["free"]]
    return {
        "active": active_id,
        "active_model": active["model"] if active else "",
        "provider": active["provider"] if active else "ollama",
        "needs_key": active["needs_key"] if active else False,
        "has_key": active["has_key"] if active else False,
        "free_ids": free_ids,
        "free_count": len(free_ids),
        "cloud_free_ids": [item["id"] for item in presets if item["free"] and item["provider"] == "cloud"],
        "disclaimer": "云端不存在免 Key 免费直连：标「免费 · 有额度」的云端模型仍需注册并填写 API Key；"
                      "唯一完全免 Key 免费的是本地 Ollama。",
        "presets": presets,
    }


def _quote(value: str) -> str:
    value = value or ""
    if value == "" or re.search(r"[\s#\"']", value):
        return '"' + value.replace('"', '\\"') + '"'
    return value


def _write_env(updates: dict[str, str]) -> None:
    lines: list[str] = []
    if ENV_PATH.is_file():
        lines = ENV_PATH.read_text(encoding="utf-8").splitlines()
    handled: set[str] = set()
    for index, line in enumerate(lines):
        match = re.match(r"^\s*([A-Za-z0-9_]+)\s*=", line)
        if match and match.group(1) in updates:
            key = match.group(1)
            lines[index] = f"{key}={_quote(updates[key])}"
            handled.add(key)
    for key, value in updates.items():
        if key not in handled:
            lines.append(f"{key}={_quote(value)}")
    ENV_PATH.write_text("\n".join(lines).rstrip("\n") + "\n", encoding="utf-8")


def save(settings, *, preset_id: str, api_key: str | None = None, clear_key: bool = False):
    """保存当前预设与（可选）该预设的 Key，各预设 Key 互相独立。"""
    preset = catalog.require(preset_id)
    updates: dict[str, str] = {PRESET_ENV: preset_id}
    key_env = catalog.env_key_name(preset_id)

    if preset.get("needs_key"):
        if clear_key:
            updates[key_env] = ""
        elif api_key:
            updates[key_env] = api_key.strip()

    with _LOCK:
        _write_env(updates)
        for env_key, value in updates.items():
            os.environ[env_key] = value
            if env_key == PRESET_ENV:
                RUNTIME["preset"] = value
            else:
                RUNTIME["keys"][preset_id] = value
    return effective(settings)
