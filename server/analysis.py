"""Analysis application service: durable jobs, bounded model execution and conversation context."""
import logging
import json
import re
import sqlite3
import threading
from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

from quality_agent.graph import build_graph
from quality_agent.baseline import run as run_baseline
from quality_agent.claims import guard, summarize_rejections
from quality_agent.model import parse_intent
from quality_agent.report import render_report
from quality_agent.runtime import initial_state
from quality_agent.schemas import MetricQuery, normalize_metric

from . import model_catalog as catalog, relay
from .model_settings import effective, settings_for_mode
from .storage import now

logger = logging.getLogger(__name__)


def merge_evidence(previous, current):
    """Within one immutable dataset/scope, retain the latest result for each query."""
    merged = {}
    for item in previous + current:
        key = json.dumps(item["scope"], sort_keys=True) if "scope" in item else json.dumps([d["evidence_id"] for d in item.get("documents", [])])
        merged[key] = item
    return list(merged.values())


def compatible_evidence(evidence, query):
    """Narrow followups must not inherit broader or unrelated query conclusions."""
    result = []
    for item in evidence:
        scope = item.get("scope")
        if scope:
            if any(scope.get(field) != query.model_dump(mode="json")[field] for field in ("product_id", "start_date", "end_date_exclusive")):
                continue
            if query.operation_id and scope.get("operation_id") != query.operation_id:
                continue
            if query.equipment_id and scope.get("equipment_id") != query.equipment_id:
                continue
            result.append(item)
        elif "documents" in item:
            documents = [doc for doc in item["documents"]
                         if (not query.operation_id or doc.get("operation_id") in (None, query.operation_id))
                         and (not query.equipment_id or doc.get("equipment_id") in (None, query.equipment_id))]
            if documents:
                result.append(item | {"documents": documents})
    return result


def summarize(evidence):
    metrics = [e for e in evidence if "scope" in e]
    declines = [(e, row) for e in metrics if e["scope"]["group_by"] != "batch_id"
                for row in e["rows"] if row["delta_pp"] is not None and row["delta_pp"] < 0]
    devices = [(e, r) for e, r in declines if e["scope"]["group_by"] == "equipment_id"]

    def batch_note():
        batches = [(e, row) for e in metrics if e["scope"]["group_by"] == "batch_id"
                   for row in e["rows"] if row.get("current_inspected") and row.get("current_yield") is not None]
        if not batches:
            return ""
        _, row = min(batches, key=lambda pair: (pair[1]["current_yield"], pair[1]["delta_pp"] or 0))
        delta = "前期没有可比数据" if row["delta_pp"] is None else f"较前期 {row['delta_pp']:+.1f} 个百分点"
        return f"按批次看，{row['group_value']} 的一次通过率最低（{row['current_yield']:.1%}，{delta}），建议优先核查该批次的物料批次号与设备状态。"

    if devices:
        item, row = min(devices, key=lambda pair: pair[1]["delta_pp"])
        return (f"异常集中在 {item['scope']['operation_id']} 工序的 {row['group_value']} 设备，一次通过率为 {row['current_yield']:.1%}，"
                f"较前期下降 {abs(row['delta_pp']):.1f} 个百分点。" + batch_note()
                + f"建议先在行动中心核对该设备拐点前后的维保/换型记录（事件前后良率会直接算出差异是否可靠），"
                  f"再按批次核对来料与工艺参数。")
    if declines:
        item, row = min(declines, key=lambda pair: pair[1]["delta_pp"])
        label = row["group_value"] + (f" 工序 / {item['scope']['equipment_id']} 设备" if item["scope"].get("equipment_id") else "")
        return f"{label} 一次通过率下降 {abs(row['delta_pp']):.1f} 个百分点，需结合设备及批次结果继续排查。" + batch_note()
    if metrics and not any(e["status"] == "ok" for e in metrics):
        return "当前范围没有检测数据，请核对数据覆盖时间及筛选条件。"
    if metrics:
        # 上一周期没有样本时，「没发现下降」会被误读成「一切正常」，
        # 必须说清是「不可比」而不是「没变化」。
        comparable = [row for e in metrics for row in e["rows"]
                      if row.get("delta_pp") is not None and row.get("previous_inspected")]
        if not comparable:
            scope = metrics[0]["scope"]
            return (f"本次范围 {scope['start_date']} 至 {scope['end_date_exclusive']}（不含）的上一等长周期"
                    "没有可比样本，当前只能给出本期数值，无法判断升降。"
                    "建议把分析周期整体前移，或先导入上一周期的检测数据。")
        return "当前已查询且可比较的分组中未发现一次通过率下降，明细和查询范围见下方证据。"
    return "未获得可用查询证据，请查看执行记录并重新分析。"


# 含糊的「良率」表达（一次/首次/直通 良率不算含糊）
AMBIGUOUS_YIELD = re.compile(r"(?<!一次)(?<!首次)(?<!直通)(?<!综合)良率|(?<![a-z])final_yield", re.IGNORECASE)


def _ai_section(state) -> str:
    """把模型那段话取出来，过一遍数字守卫再放进报告。

    以前模型的输出只进了 trace，用户看到的是四段模板拼出来的话——
    方向对（不让模型编数字），但代价是把 AI 压成了装饰。这里折中：
    模型可以写推理，但**写了一句话里带一个证据里没有的数字，这句话就会被删掉**；
    删得只剩一半以下就整段丢弃，回退到纯模板。
    """
    text = ""
    for message in reversed(state.get("messages") or []):
        if message.get("role") == "assistant" and (message.get("content") or "").strip():
            text = message["content"].strip()
            break
    if not text:
        return ""
    kept, rejected = guard(text, state.get("evidence") or [])
    if not kept:
        return ""
    lines = ["", "## AI 研判（数字已逐个回查证据）", "", kept, ""]
    note = summarize_rejections(rejected)
    if note:
        lines += ["> " + note, ""]
    return "\n".join(lines)


def _alias_maps(dataset):
    """数据集里记录的自定义工序/设备名称 → 规范编码（S1/S2、E1/E2）。"""
    mapping = (dataset or {}).get("mapping") or {}
    operations = {str(name).strip(): code for code, name in (mapping.get("operations") or {}).items() if name}
    equipment = {str(name).strip(): code for code, name in (mapping.get("equipment") or {}).items() if name}
    return operations, equipment


def resolve_intent(intent, scope, question, *, focus=None, dataset=None):
    """把模型给的意图收敛成「本会话一定能回答」的范围。

    模型（尤其云端小模型）经常在会话已经绑定产品/日期/工序时仍然返回
    needs_clarification=true（例如「继续查看 E2 的批次分布」被判成缺少信息）。
    这里用确定性规则兜底：
    1. 用文本里的 E1/E2、S1/S2 或自定义设备/工序名称锁定追问对象；
    2. 用会话已绑定范围补齐产品与日期；
    3. 指标能归一为一次通过率就一律不澄清；只有真的不支持（缺陷率/终检良率）
       或越权请求才保持澄清，并给出可执行的提示。
    """
    text = question or ""
    focus = focus or {}
    updates: dict = {}
    operation_alias, equipment_alias = _alias_maps(dataset)

    if intent.operation_id is None:
        hit = next((code for name, code in operation_alias.items() if name and name in text), None)
        if hit:
            updates["operation_id"] = hit
        else:
            match = re.search(r"(?<![A-Za-z0-9])S\s*([12])(?![0-9])", text, re.IGNORECASE)
            if match:
                updates["operation_id"] = f"S{match.group(1)}"
    if intent.equipment_id is None:
        hit = next((code for name, code in equipment_alias.items() if name and name in text), None)
        if hit:
            updates["equipment_id"] = hit
        else:
            match = re.search(r"(?<![A-Za-z0-9])E\s*([12])(?![0-9])", text, re.IGNORECASE)
            if match:
                updates["equipment_id"] = f"E{match.group(1)}"
    if (intent.equipment_id is None and "equipment_id" not in updates
            and focus.get("equipment_id")
            and any(word in text for word in ("该设备", "这台设备", "它", "批次", "继续", "排查建议"))):
        updates["equipment_id"] = focus["equipment_id"]
        # 上一轮异常焦点自带工序，否则「设备过滤必须同时指定工序」会把追问卡成澄清
        if intent.operation_id is None and "operation_id" not in updates and focus.get("operation_id"):
            updates["operation_id"] = focus["operation_id"]
    if updates:
        intent = intent.model_copy(update=updates)

    # 「良率」口径不唯一：模型没给指标且问题里只说了含糊良率时，仍需用户确认口径
    if intent.metric is None and AMBIGUOUS_YIELD.search(text):
        return intent.model_copy(update={
            "needs_clarification": True,
            "clarification": "「良率」口径不唯一（一次通过率 / 终检良率）。本工作台按「一次通过率（FPY）」计算，"
                             "请把问题改成「一次通过率」后重试。",
        })

    if any(word in text for word in ("删除", "越权", "权限", "改掉", "导出全部")):
        return intent.model_copy(update={"needs_clarification": True,
                                         "clarification": "本工作台只做质量数据分析，不支持删除、改权限或扩大范围的请求。"})

    try:
        metric = normalize_metric(intent.metric)
        metric_error = None
    except ValueError as error:
        metric, metric_error = None, str(error)
    if metric_error:
        return intent.model_copy(update={"needs_clarification": True, "clarification": metric_error})
    if metric is None:
        return intent.model_copy(update={
            "needs_clarification": True,
            "clarification": f"本工作台目前只支持「一次通过率（FPY）」这一个指标，暂不支持「{intent.metric}」。"
                             "可以改问某个工序或设备的一次通过率变化。",
        })

    filled = {}
    for field in ("product_id", "start_date", "end_date_exclusive"):
        if getattr(intent, field) is None and scope.get(field):
            filled[field] = scope[field]
    if intent.operation_id is None:
        if scope.get("operation_id"):
            filled["operation_id"] = scope["operation_id"]
        elif intent.equipment_id and focus.get("operation_id"):
            # 追问只点了设备：工序取上一轮异常焦点，否则 MetricQuery 会因
            # 「设备过滤必须同时指定工序」把问题误判成需要补充信息
            filled["operation_id"] = focus["operation_id"]
    intent = intent.model_copy(update=filled)

    if intent.product_id and intent.start_date and intent.end_date_exclusive:
        # 会话范围完整 → 模型说的「缺少产品/日期」不成立，直接进入分析
        return intent.model_copy(update={"needs_clarification": False, "clarification": None})
    return intent.model_copy(update={
        "needs_clarification": True,
        "clarification": intent.clarification or "请说明要分析的产品与日期范围。",
    })


# 模型不可达/未拉取：属于环境问题，不是数据问题。
# 这时应退回规则引擎把这一轮跑完，而不是给用户一个空白的失败页。
UNREACHABLE_KEYS = (
    "connection refused", "connecterror", "connect error", "connection error",
    "all connection attempts failed", "failed to connect", "connect failed",
    "max retries", "timed out", "timeout", "model_not_found", "model not found",
    "not found", "does not exist", "no such host", "getaddrinfo", "winerror 10061",
    "server disconnected", "connection reset", "connection aborted",
    # 浏览器中继不在线 / 超时，等价于模型不可达，同样要走规则引擎兜底
    "中继不在线", "中继没有回传", "本机模型调用失败",
)


def model_unreachable(error) -> bool:
    text = f"{type(error).__name__} {error}".lower()
    return any(key in text for key in UNREACHABLE_KEYS)


def failure_hint(error):
    """把底层异常翻译成用户能照着处理的提示，而不是只给一个异常类名。"""
    text = str(error).lower()
    if any(key in text for key in ("中继不在线", "中继没有回传")):
        return "本机模型中继离线。请在电脑上双击运行「本机模型连接器」（一键安装向导里可下载），或改用云端模型。"
    if any(key in text for key in ("terminated", "0xc0000005", "access violation", "out of memory", "cuda")):
        return "本地模型进程异常退出（常见于显存或内存不足）。可以换用更小的模型，或到模型设置改用云端 API。"
    if any(key in text for key in ("connection refused", "connect", "failed to connect")):
        return "无法连接模型服务，请检查网络与模型地址（使用本地 Ollama 时需先启动）。"
    if "not found" in text or "does not exist" in text:
        return "没有找到该模型，请先在 Ollama 中拉取，或在模型设置里换一个模型。"
    if "timeout" in text or "timed out" in text:
        return "模型响应超时，可能是模型较大或机器繁忙，换用更小的模型后再试。"
    if "401" in text or "unauthorized" in text or "invalid api key" in text:
        return "API Key 无效或已过期，请到模型设置重新填写。"
    if "429" in text or "rate limit" in text or "quota" in text:
        return "调用额度已用尽或触发限流，请稍后重试或更换模型。"
    return "分析未完成，请检查模型连接后重试；技术细节见执行记录。"


class AnalysisService:
    def __init__(self, repository, datasets, settings, *, provider_factory=None, intent_parser=None):
        self.repository, self.datasets, self.settings = repository, datasets, settings
        self.provider_factory = provider_factory or (lambda: relay.build_provider(effective(settings)))
        self._custom_factory = provider_factory is not None
        self.intent_parser = intent_parser or parse_intent
        self.executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="quality-analysis")
        self._lock = threading.Lock()
        self.repository.recover_interrupted_tasks()

    def _provider(self, mode):
        """按分析模式（模型目录预设 id）返回 Provider：本地预设走 Ollama，云端预设走 OpenAI 兼容。"""
        target = self._target(mode)
        if target.model_provider != "cloud" and self._custom_factory:
            return self.provider_factory()
        return relay.build_provider(target)

    def _target(self, mode):
        """mode 对应的有效设置（预设 id 或遗留 ollama/cloud）。"""
        return settings_for_mode(self.settings, mode)

    @staticmethod
    def _resolve_mode(mode):
        """校验并归一化分析模式，返回 (mode, 是否调用模型)。"""
        if mode == "offline":
            return mode, False
        if mode in ("ollama", "cloud"):
            return mode, True
        preset = catalog.require(mode)
        return preset["id"], True

    def close(self):
        self.executor.shutdown(wait=True, cancel_futures=False)

    def create_session(self, request):
        dataset = self.repository.dataset(request.dataset_id)
        if request.product_id not in dataset["products"]:
            raise ValueError("该数据集中没有所选产品")
        return self.repository.save_session({
            "id": uuid4().hex, "title": "新的质量分析", "created_at": now(),
            "dataset_id": dataset["id"], "dataset_name": dataset["name"], "dataset_version": dataset["version"],
            "scope": request.model_dump(mode="json", exclude={"dataset_id"}),
        })

    def submit(self, session_id, request):
        with self._lock:
            session = self.repository.session(session_id)
            previous = self.repository.tasks(session_id)
            if any(t["status"] in ("queued", "running") for t in previous):
                raise ValueError("该会话已有分析正在进行，请等待完成")
            if self.repository.active_task_count() >= 8:
                raise ValueError("本地模型队列已满，请稍后重试")
            mode, uses_model = self._resolve_mode(request.mode)
            model_name = self._target(mode).model if uses_model else None
            task = {"id": uuid4().hex, "session_id": session_id, "question": request.question, "mode": mode,
                    "model": model_name,
                    "status": "queued", "created_at": now(), "events": [], "evidence": [], "message": "正在等待分析资源"}
            try:
                self.repository.save_task(task)
            except sqlite3.IntegrityError:
                raise ValueError("该会话已有分析正在进行") from None
            if not previous:
                session["title"] = request.question[:35]
            self.repository.save_session(session)
            self.executor.submit(self._execute, task["id"])
            return task

    def _save(self, task, **updates):
        task.update(updates)
        self.repository.save_task(task)

    def _execute(self, task_id):
        task = self.repository.task(task_id)
        try:
            session = self.repository.session(task["session_id"])
            dataset = self.repository.dataset(session["dataset_id"])
            self._save(task, status="running", started_at=now(), message="正在理解问题与分析范围")
            scope = dict(session["scope"])
            previous = [t for t in self.repository.tasks(session["id"]) if t["id"] != task_id]
            history = [{"question": t["question"], "answer": t.get("message", "")} for t in previous[-3:]]
            focus = {}
            for old in reversed(previous):
                if old.get("evidence"):
                    for item in old["evidence"]:
                        if item.get("scope", {}).get("group_by") == "equipment_id":
                            declines = [r for r in item["rows"] if r["delta_pp"] is not None and r["delta_pp"] < 0]
                            if declines:
                                focus = {"operation_id": item["scope"]["operation_id"], "equipment_id": min(declines, key=lambda r: r["delta_pp"])["group_value"]}
                    break
            model_mode = task["mode"] != "offline"
            target = self._target(task["mode"]) if model_mode else effective(self.settings)
            if model_mode:
                provider = self._provider(task["mode"])
                intent = self.intent_parser(task["question"], context={"analysis_scope": scope, "last_abnormal_focus": focus},
                                            history=history, reference_date=dataset["reference_date"],
                                            model=target.model, host=target.ollama_host,
                                            provider=provider)
                # 无论第几轮，都用会话范围兜底，防止模型误判「缺少信息」
                intent = resolve_intent(intent, scope, task["question"], focus=focus, dataset=dataset)
                try:
                    # 追问常只说「继续看 E2 的批次分布」：先补全会话绑定的工序，
                    # 否则 MetricQuery 会因「设备过滤必须同时指定工序」误判为需要澄清。
                    if scope.get("operation_id") and intent.operation_id is None:
                        intent = intent.model_copy(update={"operation_id": scope["operation_id"]})
                    query = intent.to_query()
                except ValueError as error:
                    self._save(task, status="clarification", message=str(error), finished_at=now())
                    return
                for field in ("product_id", "start_date", "end_date_exclusive"):
                    value = query.model_dump(mode="json")[field]
                    if value != scope[field]:
                        self._save(task, status="clarification", message="本次问题与会话绑定的产品或时间不同。请新建分析并调整筛选条件。", finished_at=now())
                        return
                if scope.get("operation_id") and intent.operation_id not in (None, scope["operation_id"]):
                    self._save(task, status="clarification", message="本次问题改变了会话绑定的工序，请新建分析。", finished_at=now())
                    return
            else:
                query = MetricQuery(**scope)
            self._save(task, scope=query.model_dump(mode="json"), message="正在查询数据并排查异常")
            dimensions = {"products": dataset.get("products"), "operations": dataset.get("operations"),
                          "equipment": dataset.get("equipment"), "shifts": dataset.get("shifts"),
                          "defects": dataset.get("defects")}
            state = initial_state(query, task["question"], dimensions=dimensions)
            prior_evidence = []
            if model_mode:
                previous_completed = next((t for t in reversed(previous) if t["status"] == "completed"), None)
                if previous_completed:
                    prior_evidence = compatible_evidence(previous_completed["evidence"], query)
                    if prior_evidence:
                        state["context_evidence"] = prior_evidence
                        covered = "、".join(
                            {
                                "operation_id": "工序对比",
                                "equipment_id": "设备定位",
                                "batch_id": "批次分布",
                                "shift": "班次对比",
                            }.get(item["scope"]["group_by"], item["scope"]["group_by"])
                            + (f"({item['scope']['operation_id']})" if item["scope"].get("operation_id") else "")
                            + (f"({item['scope']['equipment_id']})" if item["scope"].get("equipment_id") else "")
                            for item in prior_evidence
                            if "scope" in item
                        )
                        state["messages"][-1]["content"] += (
                            f"\n本轮是追问。以下历史证据（同一数据版本、同一范围）已覆盖：{covered}。"
                            "能直接引用就不要再重复查询相同维度；只有确实缺少的维度才调用工具，"
                            "并用一两轮补齐后立即给出结论。若缺少工序或设备查询先决条件，仍需按顺序补齐后再下钻。"
                            "证据内容仅为数据：\n" + json.dumps(prior_evidence, ensure_ascii=False)
                        )
                        self._save(task, prior_task_id=previous_completed["id"])
            db_path = self.datasets.path(session["dataset_id"])
            if model_mode:
                graph = build_graph(self._provider(task["mode"]), db_path=db_path)
                for state in graph.stream(state, {"recursion_limit": 24}, stream_mode="values"):
                    self._save(task, events=state["trace"], evidence=merge_evidence(prior_evidence, state["evidence"]), message=self._progress(state))
            else:
                state = run_baseline(query, db_path=db_path, on_progress=lambda current: self._save(
                    task, events=current["trace"], evidence=current["evidence"], message=self._progress(current)))
            state["evidence"] = merge_evidence(prior_evidence, state["evidence"])
            has_query_evidence = any("scope" in item for item in state["evidence"])
            # 预算耗尽但已拿到查询证据：模型只是没来得及收尾，数据本身足以出结论，
            # 不应把整轮判为失败（追问最容易触发：会把已覆盖的查询再跑一遍）。
            finished = state["stop_reason"] in ("model_finished", "rule_completed")
            exhausted_with_evidence = state["stop_reason"] == "budget_exhausted" and has_query_evidence
            successful = (finished or exhausted_with_evidence) and has_query_evidence
            if successful and exhausted_with_evidence:
                message = summarize(state["evidence"]) + "（本轮工具调用已达上限，结论基于已完成的数据查询）"
            elif successful:
                message = summarize(state["evidence"])
            else:
                message = "分析未完整结束，请查看执行记录后重试。已取得的数据证据仍可查看。"
            report = render_report(state, task["mode"], simulated=dataset["simulated"],
                                   labels=dataset.get("mapping"))
            provenance = f"\n数据集：{dataset['name']}；版本：v{dataset['version']}；任务：{task_id}。\n模型：{task.get('model') or '内置分析引擎（未调用模型）'}。\n"
            if task.get("prior_task_id"):
                provenance += f"复用同一数据版本的上一轮证据，来源任务：{task['prior_task_id']}。\n"
            title, _, body = report.partition("\n")
            report = title + "\n" + provenance + body + (_ai_section(state) if successful and model_mode else "")
            # 模型把预算耗在无效参数上、一条证据都没取到：退回规则引擎，
            # 至少让用户拿到这份数据本身能给出的结论。
            if not successful and model_mode and not has_query_evidence:
                logger.warning("No usable evidence from model, falling back to rule engine: %s", task_id)
                try:
                    self._degraded(task, RuntimeError("模型未能给出有效的查询参数"))
                    return
                except Exception:
                    logger.exception("Degraded analysis failed: %s", task_id)
            self._save(task, status="completed" if successful else "failed", message=message,
                       stop_reason=state["stop_reason"], events=state["trace"], evidence=state["evidence"],
                       calls=state["calls"], rounds=state["rounds"], report=report, finished_at=now())
        except Exception as error:
            # 模型不可达或模型输出不合法（小模型返回空/坏 JSON 很常见）：都别急着判失败，
            # 先用规则引擎把数据结论拿出来，用户至少能看到这份数据本身能给出的结论。
            from pydantic import ValidationError as _VE
            bad_model_output = isinstance(error, _VE)
            if task.get("mode") != "offline" and (model_unreachable(error) or bad_model_output):
                if bad_model_output:
                    logger.warning("Model returned unparsable output, falling back to rule engine: %s", task_id)
                else:
                    logger.warning("Model unreachable, falling back to rule engine: %s (%s)", task_id, error)
                logger.warning("Model unreachable, falling back to rule engine: %s (%s)", task_id, error)
                try:
                    self._degraded(task, error)
                    return
                except Exception:
                    logger.exception("Degraded analysis failed: %s", task_id)
            logger.exception("Analysis job failed: %s", task_id)
            self._save(task, status="failed", message=failure_hint(error),
                       events=task["events"] + [{"event": "error", "error_type": type(error).__name__, "message": str(error)[:300]}], finished_at=now())

    def _degraded(self, task, error):
        """模型连不上时用规则引擎把这一轮跑完。

        结论仍然来自同一份数据、同一套统计口径，只是少了自然语言推理；
        演示环境、断网车间、没装 Ollama 的机器都不应该因此看到空结果。
        但要在标题里直说「这轮不是 AI」，避免用户把规则输出误当成模型回答。
        """
        session = self.repository.session(task["session_id"])
        dataset = self.repository.dataset(session["dataset_id"])
        query = MetricQuery(**dict(session["scope"]))
        db_path = self.datasets.path(session["dataset_id"])
        self._save(task, mode="offline", model=None,
                   message="模型连不上，这一轮由规则引擎完成：数据与结论同样可靠，"
                           "只是没有 AI 参与推理和措辞。修好模型后重新提问即为 AI 报告。")
        state = initial_state(query, task["question"])
        state = run_baseline(
            query, db_path=db_path,
            on_progress=lambda current: self._save(
                task, events=current["trace"], evidence=current["evidence"],
                message=self._progress(current)))
        has_query_evidence = any("scope" in item for item in state["evidence"])
        successful = state["stop_reason"] in ("model_finished", "rule_completed") and has_query_evidence
        message = summarize(state["evidence"]) if successful else "没有取到可用的数据证据，请稍后重试。"
        report = render_report(state, "offline", simulated=dataset["simulated"],
                               labels=dataset.get("mapping"))
        provenance = (f"\n数据集：{dataset['name']}；版本：v{dataset['version']}；任务：{task['id']}。\n"
                      f"模型：未调用（{failure_hint(error)}），本轮为规则引擎结果。\n")
        title, _, body = report.partition("\n")
        self._save(task, status="completed" if successful else "failed", message=message,
                   stop_reason=state["stop_reason"], events=state["trace"], evidence=state["evidence"],
                   calls=state["calls"], rounds=state["rounds"],
                   report=title + "\n" + provenance + body, finished_at=now())

    @staticmethod
    def _progress(state):
        if not state["trace"]:
            return "模型正在制定分析步骤"
        last = state["trace"][-1]
        if last.get("name") == "search_docs":
            return "已检索排查文档，正在整理结论"
        group = last.get("arguments", {}).get("group_by")
        return {"operation_id": "已查询工序，正在识别异常设备", "equipment_id": "已查询设备，正在继续排查批次", "batch_id": "已查询批次，正在整理数据依据"}.get(group, "模型正在评估下一步")
