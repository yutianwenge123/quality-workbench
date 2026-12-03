"""编排层：优先用 LangGraph 跑图，装不上时退回到等价的内置循环。

两条路径共用 runtime 里的同一对节点（model_step / tool_step），
执行顺序、轮次上限、停止条件完全一致，产出的 state 结构也一致，
所以「有没有 LangGraph」只影响实现方式，不影响分析结果。

之所以要做这层兜底：LangGraph 是一个 40MB 级别的第三方包，
一旦它自身文件损坏（解压不完整、杀毒软件误改、字节码不匹配），
import 阶段就会抛 SyntaxError，把整个服务一起带崩。
编排只是实现细节，不该成为平台能否启动的前提。
"""
from .runtime import AgentState, initial_state, model_step, tool_step
from .schemas import MetricQuery

MAX_STEPS = 24

try:  # 可选依赖：不可用就全程走兜底，不向上抛
    from langgraph.graph import END, START, StateGraph
except Exception:  # noqa: BLE001 - SyntaxError / ImportError 都要接住
    END = START = StateGraph = None


class LoopGraph:
    """与 build_graph() 产出的图行为一致的最小执行器。

    START -> model -> (stop_reason ? END : tools) -> (stop_reason ? END : model) ...

    `stream(..., stream_mode="values")` 必须和 LangGraph 一样先吐一次输入状态、
    之后每走完一个节点吐一次快照——上层是边跑边存进度的，少一次就少一帧。
    """

    def __init__(self, provider, *, db_path=None):
        self.provider = provider
        self.db_path = db_path

    @staticmethod
    def _limit(config) -> int:
        if isinstance(config, dict) and config.get("recursion_limit"):
            try:
                return int(config["recursion_limit"])
            except (TypeError, ValueError):
                return MAX_STEPS
        return MAX_STEPS

    def stream(self, state: AgentState, config: dict | None = None, stream_mode: str = "values"):
        limit = self._limit(config)
        current = dict(state)
        yield dict(current)
        steps = 0
        while steps < limit:
            current.update(model_step(current, self.provider))
            steps += 1
            yield dict(current)
            if current.get("stop_reason") or steps >= limit:
                break
            current.update(tool_step(current, db_path=self.db_path))
            steps += 1
            yield dict(current)
            if current.get("stop_reason"):
                break

    def invoke(self, state: AgentState, config: dict | None = None) -> AgentState:
        result: AgentState = dict(state)
        for result in self.stream(state, config):
            pass
        return result


def langgraph_available() -> bool:
    return StateGraph is not None


def build_graph(provider, *, db_path=None):
    """返回带 .invoke / .stream 的对象；LangGraph 不可用时返回等价内置实现。"""
    if StateGraph is not None:
        try:
            graph = StateGraph(AgentState)
            graph.add_node("model", lambda state: model_step(state, provider))
            graph.add_node("tools", lambda state: tool_step(state, db_path=db_path))
            graph.add_edge(START, "model")
            graph.add_conditional_edges("model", lambda state: "end" if state["stop_reason"] else "tools",
                                        {"end": END, "tools": "tools"})
            graph.add_conditional_edges("tools", lambda state: "end" if state["stop_reason"] else "model",
                                        {"end": END, "model": "model"})
            return graph.compile()
        except Exception:  # noqa: BLE001 - 图构建失败同样退回兜底
            pass
    return LoopGraph(provider, db_path=db_path)


def run(request: MetricQuery, question: str, provider=None):
    if provider is None:
        from .model import OllamaProvider
        provider = OllamaProvider()
    return build_graph(provider).invoke(initial_state(request, question), {"recursion_limit": MAX_STEPS})


if __name__ == "__main__":
    from .loop import cli
    cli(run, mode="graph")
