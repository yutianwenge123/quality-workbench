from datetime import date

import streamlit as st

from quality_agent.baseline import run as baseline_run
from quality_agent.report import render_report, save_outputs
from quality_agent.schemas import MetricQuery

st.set_page_config(page_title="制造业质量分析", layout="wide")
st.title("制造业质量分析 Agent 学习项目")
st.caption("所有业务数据和文档均为模拟资料；异常线索需要进一步验证。")
mode = st.radio("运行方式", ["离线规则引擎", "Ollama Agent"], horizontal=True)
if mode == "离线规则引擎":
    st.info("本模式验证数据分析链路，不调用模型。时间范围为 2026-10-19 至 2026-10-25。")
    product = st.selectbox("产品", ["A", "B"])
    question = ""
else:
    question = st.text_area("质量问题", "上周 A 产品各工序一次通过率为什么下降？请继续排查异常设备。")
    st.caption("教学参考日期固定为 2026-10-26；“上周”对应模拟数据范围。")
if st.button("开始分析", type="primary"):
    try:
        with st.spinner("正在查询和整理证据……"):
            if mode == "离线规则引擎":
                request = MetricQuery(product_id=product, start_date=date(2026, 10, 19),
                                      end_date_exclusive=date(2026, 10, 26))
                state, label = baseline_run(request), "baseline"
            else:
                from quality_agent.graph import run
                from quality_agent.model import parse_intent
                state, label = run(parse_intent(question).to_query(), question), "graph"
            report = render_report(state, label)
            save_outputs(state, label)
        st.markdown(report)
        with st.expander("查看执行记录"):
            st.json(state["trace"])
        st.download_button("下载分析报告", report, file_name="quality_report.md", mime="text/markdown")
    except Exception as error:
        st.error(f"本次分析未完成：{type(error).__name__}: {error}")
