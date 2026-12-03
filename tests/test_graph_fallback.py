"""编排层兜底的回归用例：LangGraph 不可用时行为必须和跑图一致。"""
import unittest

from quality_agent import graph


class LoopGraphTests(unittest.TestCase):
    def setUp(self):
        self._model = graph.model_step
        self._tool = graph.tool_step
        self.calls = {"model": 0, "tool": 0}

    def tearDown(self):
        graph.model_step = self._model
        graph.tool_step = self._tool

    def _fake_nodes(self, stop_after_rounds):
        def model_step(state, provider):
            self.calls["model"] += 1
            patch = {"rounds": state.get("rounds", 0) + 1}
            if state.get("rounds", 0) + 1 >= stop_after_rounds:
                patch["stop_reason"] = "answered"
            return patch

        def tool_step(state, *, db_path=None):
            self.calls["tool"] += 1
            return {"calls": state.get("calls", 0) + 1}

        graph.model_step = model_step
        graph.tool_step = tool_step

    def test_model_then_tools_then_model_until_stop(self):
        self._fake_nodes(stop_after_rounds=2)
        result = graph.LoopGraph(provider=object()).invoke({})
        self.assertEqual({"model": 2, "tool": 1}, self.calls)
        self.assertEqual("answered", result["stop_reason"])
        self.assertEqual(1, result["calls"])

    def test_recursion_limit_caps_the_loop(self):
        self._fake_nodes(stop_after_rounds=99)
        result = graph.LoopGraph(provider=object()).invoke({}, {"recursion_limit": 3})
        # 一步一次节点访问：model(1) -> tools(2) -> model(3) 后到上限
        self.assertEqual(2, self.calls["model"])
        self.assertEqual(1, self.calls["tool"])
        self.assertNotIn("stop_reason", result)

    def test_stream_matches_langgraph_values_mode(self):
        # 上层用的是 graph.stream(..., stream_mode="values")：
        # 先吐输入状态，之后每走完一个节点吐一帧，否则进度会少帧。
        self._fake_nodes(stop_after_rounds=2)
        frames = list(graph.LoopGraph(provider=object()).stream(
            {"trace": []}, {"recursion_limit": 24}, stream_mode="values"))
        self.assertEqual(4, len(frames))  # 初始 + model + tools + model
        self.assertEqual({"calls": 0}, {"calls": frames[0].get("calls", 0)})
        self.assertEqual("answered", frames[-1]["stop_reason"])
        self.assertEqual(1, frames[-1]["calls"])

    def test_build_graph_falls_back_when_langgraph_is_unusable(self):
        saved = graph.StateGraph
        graph.StateGraph = None
        try:
            built = graph.build_graph(provider=object())
        finally:
            graph.StateGraph = saved
        self.assertIsInstance(built, graph.LoopGraph)
        self.assertTrue(callable(built.invoke))


if __name__ == "__main__":
    unittest.main()
