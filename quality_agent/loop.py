import argparse

from .report import save_outputs
from .runtime import initial_state, model_step, tool_step
from .schemas import MetricQuery


def run(request: MetricQuery, question: str, provider=None) -> dict:
    if provider is None:
        from .model import OllamaProvider
        provider = OllamaProvider()
    state = initial_state(request, question)
    while not state["stop_reason"]:
        state.update(model_step(state, provider))
        if state["stop_reason"]:
            break
        state.update(tool_step(state))
    return state


def cli(runner=run, mode="loop"):
    parser = argparse.ArgumentParser()
    parser.add_argument("question")
    args = parser.parse_args()
    from .model import parse_intent
    try:
        request = parse_intent(args.question).to_query()
        state = runner(request, args.question)
        paths = save_outputs(state, mode)
        print("结束原因：", state["stop_reason"])
        print("报告：", paths[0])
        print("记录：", paths[1])
        if state["stop_reason"] == "model_error":
            print("模型接口失败，详细信息见记录；不能视为模型任务通过。")
    except Exception as error:
        raise SystemExit(f"未执行分析：{type(error).__name__}: {error}")


if __name__ == "__main__":
    cli()
