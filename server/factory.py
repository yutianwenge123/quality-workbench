"""厂房产线设备录入接口：手动表单录入、AI 解析录入、查询/编辑/删除。

注意：AI 解析只负责「把用户自然语言 + 提示词模板交给项目内置 Ollama 模型，
由模型输出结构化 JSON」；文本解析工作由网站内部 AI 完成，本模块不做任何
硬编码规则解析。
"""
import json
import re

from fastapi import APIRouter, HTTPException, Request

from quality_agent.config import ROOT

from .contracts import FactoryEntry, FactoryParseRequest, FactoryTree

router = APIRouter(prefix="/api/factory", tags=["factory"])

PROMPT_PATH = ROOT / "quality_agent" / "prompts" / "factory_parse.prompt"
_PROMPT_CACHE: str | None = None


def _load_prompt() -> str:
    global _PROMPT_CACHE
    if _PROMPT_CACHE is None:
        _PROMPT_CACHE = PROMPT_PATH.read_text(encoding="utf-8")
    return _PROMPT_CACHE


def _strip_fences(text: str) -> str:
    match = re.search(r"```(?:json)?\s*(.*?)\s*```", text, re.DOTALL)
    return match.group(1) if match else text.strip()


def _parse_factory_text(text: str, settings) -> FactoryTree:
    """调用项目配置的模型（本地 Ollama 或云端），由 AI 从自然语言中提取结构化工厂数据。

    本模块只负责组装 prompt 并交给模型，不做任何硬编码规则解析。
    """
    from quality_agent.model import OllamaProvider, build_provider, ollama_chat

    from .model_settings import effective

    settings = effective(settings)  # 应用界面保存的最新模型配置
    prompt = _load_prompt()
    provider = build_provider(settings)
    try:
        if isinstance(provider, OllamaProvider):
            data = ollama_chat(settings.ollama_host, {
                "model": settings.model,
                "messages": [
                    {"role": "system", "content": prompt},
                    {"role": "user", "content": text},
                ],
                "format": "json",
                "options": {"temperature": 0, "num_ctx": 8192},
            }, timeout=600)
            content = (data.get("message") or {}).get("content") or ""
        else:
            content = provider.structured(prompt, text, FactoryTree.model_json_schema())
    except ValueError as error:  # 预设配置不完整
        raise HTTPException(status_code=503, detail=str(error))
    except RuntimeError as error:  # 模型返回内容不可解析
        raise HTTPException(status_code=422, detail=str(error))
    except Exception as error:  # 模型未启动 / 网络不可达
        raise HTTPException(
            status_code=502,
            detail=f"无法连接模型（provider={getattr(settings, 'model_provider', 'ollama')}），"
            "请检查模型配置后重试。",
        ) from error
    content = _strip_fences(content)
    try:
        data = json.loads(content)
        return FactoryTree.model_validate(data)
    except Exception:
        raise HTTPException(
            status_code=422,
            detail="模型返回的内容不是合法 JSON 结构，请调整自然语言描述后重试。",
        )


def _repo(request: Request):
    return runtime(request).repository


@router.post("/manual-add")
def manual_add(body: FactoryTree, request: Request):
    """手动表单录入：接收与 AI 解析相同的工厂树结构，写入 SQLite。"""
    ids = _repo(request).persist_factory_tree(body.model_dump(mode="json"))
    return {"created": len(ids), "factory_ids": ids}


@router.post("/ai-parse")
def ai_parse(body: FactoryParseRequest, request: Request):
    """仅解析不入库：返回模型提取的工厂树，供前端预览确认。"""
    tree = _parse_factory_text(body.text, request.app.state.settings)
    return tree.model_dump(mode="json")


@router.post("/ai-parse-add")
def ai_parse_add(body: FactoryParseRequest, request: Request):
    """AI 自动录入：传入 text 则由模型解析后入库；传入已解析的 tree 则直接入库。"""
    tree = body.tree if body.tree is not None else _parse_factory_text(body.text, request.app.state.settings)
    ids = _repo(request).persist_factory_tree(tree.model_dump(mode="json"))
    return {"created": len(ids), "factory_ids": ids, "tree": tree.model_dump(mode="json")}


@router.get("/list")
def list_factories(request: Request):
    """查询全部用户录入的厂房产线设备数据。"""
    return _repo(request).list_factories()


@router.post("/{factory_id}/dataset")
def build_factory_dataset(factory_id: str, request: Request):
    """把产线设备主数据映射成可分析的检测数据集。

    产线设备管理存的是主数据（层级 + 工序/检测项），没有检测结果，无法直接算一次通过率；
    这里按该厂房结构生成一份检测事件数据集，并把自定义工序/设备映射为
    规范编码 S1/S2、E1/E2，使其能与内置样本数据走同一条查询与分析链路。
    """
    from . import factory_dataset

    factory = _repo(request).get_factory(factory_id)
    try:
        batch, mapping = factory_dataset.build_batch(factory)
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error))
    dataset = runtime(request).datasets.publish(batch)
    return {
        "dataset": dataset,
        "mapping": mapping.as_dict(),
        "simulated": False,
        "note": "已按产线结构生成检测记录；工序/设备按录入顺序映射为 S1/S2、E1/E2。",
    }


@router.get("/{factory_id}")
def get_factory(factory_id: str, request: Request):
    try:
        return _repo(request).get_factory(factory_id)
    except KeyError:
        raise HTTPException(status_code=404, detail="工厂不存在")


@router.put("/{factory_id}")
def update_factory(factory_id: str, body: FactoryEntry, request: Request):
    """编辑：整体替换该工厂及其下属产线/设备/工序数据。"""
    try:
        _repo(request).update_factory(factory_id, body.model_dump(mode="json"))
        return {"ok": True}
    except KeyError:
        raise HTTPException(status_code=404, detail="工厂不存在")


@router.delete("/{factory_id}")
def delete_factory(factory_id: str, request: Request):
    try:
        _repo(request).delete_factory(factory_id)
        return {"ok": True}
    except KeyError:
        raise HTTPException(status_code=404, detail="工厂不存在")
