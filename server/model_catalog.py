"""云端模型目录：从 model_catalog.json 读取预置厂商配置。

新增厂商只需编辑 JSON，无需改代码。排序由 tier 权重 + rank 决定：
free（本地 Ollama）→ free_quota（免费额度）→ trial（新用户赠送额度）→ paid（按量付费），
保证「免费能用」的模型永远排在付费模型前面。
"""
import json
from pathlib import Path

CATALOG_PATH: Path = Path(__file__).with_name("model_catalog.json")
FALLBACK_PRESET = "ollama-local"

# 排序权重：越小越靠前
TIER_ORDER: dict[str, int] = {"free": 0, "free_quota": 1, "trial": 2, "paid": 3}

# 徽标文案（前端直接展示，避免前端各自硬编码产生口径不一致）
TIER_LABELS: dict[str, str] = {
    "free": "免费 · 无需配置",
    "free_quota": "免费 · 有额度",
    "trial": "赠送额度 · 需密钥",
    "paid": "需密钥 · 付费",
}

# 分组文案：免费分组 / 付费分组
TIER_GROUPS: dict[str, str] = {
    "free": "free",
    "free_quota": "free",
    "trial": "paid",
    "paid": "paid",
}

_cache: dict | None = None


def load() -> dict:
    global _cache
    if _cache is None:
        with CATALOG_PATH.open("r", encoding="utf-8") as handle:
            _cache = json.load(handle)
    return _cache


def reload() -> dict:
    global _cache
    _cache = None
    return load()


def tier_of(preset: dict) -> str:
    tier = str(preset.get("tier") or "").strip()
    return tier if tier in TIER_ORDER else "paid"


def tier_label(preset: dict) -> str:
    """前端徽标文案。"""
    return TIER_LABELS[tier_of(preset)]


def is_free(preset: dict) -> bool:
    """免费可用（金额为 0）的档位：本地免 Key，或云端免费额度内。"""
    return tier_of(preset) in ("free", "free_quota")


def group_of(preset: dict) -> str:
    return TIER_GROUPS[tier_of(preset)]


def sort_key(preset: dict) -> tuple[int, int]:
    rank = preset.get("rank")
    try:
        rank_value = int(rank)
    except (TypeError, ValueError):
        rank_value = 999
    return (TIER_ORDER[tier_of(preset)], rank_value)


def all_presets() -> list[dict]:
    """按「免费优先」排序后的预设列表。"""
    return sorted(load().get("presets") or [], key=sort_key)


def get(preset_id: str | None) -> dict | None:
    if not preset_id:
        return None
    for preset in all_presets():
        if preset.get("id") == preset_id:
            return preset
    return None


def require(preset_id: str | None) -> dict:
    preset = get(preset_id)
    if preset is None:
        raise ValueError(f"未知的模型预设：{preset_id}")
    return preset


def default_id() -> str:
    presets = all_presets()
    for preset in presets:
        if not preset.get("needs_key"):
            return preset["id"]
    return presets[0]["id"] if presets else FALLBACK_PRESET


def free_presets() -> list[dict]:
    """所有免费/免费额度的预设，供前端「免费可用」推荐位使用。"""
    return [preset for preset in all_presets() if is_free(preset)]


def env_key_name(preset_id: str) -> str:
    """每个预设独立的环境变量名，用于存放各自的 API Key。"""
    return "QUALITY_MODEL_KEY_" + preset_id.replace("-", "_").replace(".", "_").upper()
