# 质析 · Quality Workbench

基于本地 Ollama / Qwen 的制造业质量分析系统。核心工作区：**质量驾驶舱**、**AI 分析工作台**、**异常闭环**、**数据中心**、**数据接入**、**产线与设备**、**账号与权限**。

支持把车间真实的 CSV / Excel 检测台账导进来（任意产品、工序、设备、缺陷类型、班次），
自动算 FPY / RTY / 缺陷帕累托 / SPC 控制图，并用确定性规则把「值得人看一眼」的异常收进**质量雷达**；
AI 助手负责顺着这些数字继续下钻、给排查建议、出报告。

从中文问题出发，查询工序一次通过率，逐层定位设备及批次异常，展示数据证据和排查文档，保存分析记录并导出报告。
所有内置业务数据及文档均为模拟资料。系统定位为本地单机部署，支持管理员 / 普通用户两档。

## 功能

- **质量驾驶舱**（首页）：FPY / RTY / 不合格数 / 复测率 KPI，SPC p 控制图（3σ 判异）、缺陷帕累托、工序/设备/班次维度对比、每日趋势，任意维度一键带问题跳转到 AI 工作台。
- **质量雷达**：环比下降、设备离群、班次差异、缺陷集中度、复测过高、数据缺口等信号按严重度排序，每条都带「证据数字 + 下一步动作」，完全由 SQL 与固定阈值计算，**不依赖模型**。
- **数据接入**：CSV / TSV / Excel 上传，表头别名自动映射（中英文都认）、编码自动嗅探（UTF-8/GBK）、逐行校验给出问题行号，确认后落成不可变快照；有效行照常入库。
- **AI 分析工作台**：范围选择、自然语言分析、多轮追问、后台进度、工序/设备/批次/班次证据、文档引用、历史会话、Markdown / HTML 报告下载。
- **数据中心**：数据快照版本、首检/复测概况、数据体检（9 项确定性检查 + 健康分）、工序对比、每日趋势、明细筛选分页、标准模板及接入状态。
- **质量日报**：Markdown 日报一键下载（各产品 FPY/RTY/不合格、缺陷 Top5、雷达结论）；`/api/datasets/{id}/export.csv` 可把标准化数据导出回流。
- **扩展接口**：标准 JSON 推送已经实现；文件导入、MES/ERP、数据库同步可通过 DataConnector 接口扩展，尚未实现对应连接器。
- **模块化**：React 展示层、FastAPI 接口层、独立分析/数据服务、SQLite 存储和 Ollama/数据源适配层。

<details>
<summary>查看系统截图</summary>

![AI 分析工作台](docs/images/workbench.jpg)

![数据中心](docs/images/data-center.jpg)

</details>

> 本仓库是**源码版**，不含 `runtime/` 便携 Python、Ollama 二进制和 6 GB 模型；
> 首次使用请先安装 Python 3.12+、Node.js 22+、Ollama，并执行 `ollama pull qwen3.5:9b`。
> 比赛成品（PPT / PDF / 演讲稿 / 录屏）放在 `release/` 目录；9.5 GB 运行时和模型仍不放进仓库。

## 环境要求

- Python 3.12（本机验证版本 3.12.6）。
- Node.js 22.12+ 或 24 LTS，用于构建前端；日常运行只需 Python 和 Ollama。
- Git，用于下载和版本管理。
- Ollama，以及支持结构化输出、工具调用的 `qwen3.5:9b` 模型。

```powershell
ollama list
# 模型尚未下载时：
ollama pull qwen3.5:9b
```

## Windows：从源码到运行

```powershell
git clone https://github.com/yutianwenge123/quality-workbench.git
cd quality-workbench
.\setup.cmd
.\start.cmd
```

也可双击 `setup.cmd` 完成首次安装，再双击 `start.cmd`。
`setup.cmd` 创建 `.venv`，安装后端依赖，通过 `npm ci` 安装锁定的前端依赖并构建页面。
`start.cmd` 在一个进程中启动 API 和构建后的页面，并打开浏览器。
首次启动会创建管理员 `root`，初始口令打印在启动窗口；生产环境请先设置 `QW_ROOT_PASSWORD`。

- 系统页面：<http://127.0.0.1:8501>
- 交互 API 文档：<http://127.0.0.1:8501/docs>
- 健康检查：<http://127.0.0.1:8501/api/health>

首次启动自动生成独立模拟数据，不需要手工建表或先运行旧版 seed。
保留启动窗口，`Ctrl+C` 停止；也可双击 `stop.cmd` 停止本系统的默认端口服务。

## 手动安装与启动

PowerShell，在项目根目录：

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-server.txt
cd frontend
npm ci
npm run build
cd ..
.\.venv\Scripts\python.exe -m server
```

macOS / Linux：

```bash
python3.12 -m venv .venv
.venv/bin/python -m pip install -r requirements-server.txt
cd frontend
npm ci
npm run build
cd ..
.venv/bin/python -m server
```

Ollama 未连接时页面仍能运行，可检查左下角连接状态；选择“离线规则演示”可验证数据分析链路，此模式不会调用模型。

## 配置

复制 `.env.example` 为 `.env`，按需修改，重启服务后生效。系统环境变量优先于 `.env`。

```dotenv
QUALITY_MODEL=qwen3.5:9b
QUALITY_OLLAMA_HOST=http://127.0.0.1:11434
QUALITY_REFERENCE_DATE=2026-10-26
```

应用数据默认位于 `data/platform/`，可通过 `QUALITY_APP_DATA_DIR` 更改。
新系统按所选数据集的末日下一天解释相对日期；`QUALITY_REFERENCE_DATE` 继续供旧学习命令使用。
示例数据覆盖 **2026-10-12 至 2026-10-25**，默认分析第二周，结束日期在页面包含当天，在 API 为左闭右开。

## 演示方法

0. 打开「质量驾驶舱」看结论：KPI、SPC 判异、缺陷帕累托、右上角质量雷达的信号清单。
1. 打开数据中心，查看检测数量、趋势和明细。
2. 在工作台新建分析，选择 A 产品、全部工序、2026-10-19 至 2026-10-25。
3. 点击“排查质量下降”，等待本地模型完成。
4. 点击“继续查看 E2 批次”或“查看排查依据”，展示上下文追问与文档引用。
5. 查看执行记录、下载报告，刷新页面恢复历史会话。

标准结果：A / S2 为 **82.5%**，A / S2 / E2 为 **70%**；B 产品各工序稳定在 **95%**。
FPY 只计算首次检测；复测不计入首检分母。数据能够定位异常分布，原因需要结合现场记录验证。
详细讲解见 [演示脚本](docs/DEMO.md)。

## 比赛成品

见 [`release/`](release/README.md)：PPT、PDF、演讲稿、20 秒录屏、19 页预览。

## 源码目录

```text
frontend/                 React + TypeScript 页面
  src/pages/              驾驶舱、工作台、数据中心、数据接入、产线设备
  src/components/         图表、证据组件
  src/hooks/              会话交互逻辑
  src/api.ts              HTTP 访问与显示格式
server/                   FastAPI 应用
  app.py                  HTTP 路由与依赖组装
  analysis.py             会话、后台任务与分析编排
  datasets.py             数据校验、不可变快照、查询、导入编排
  analytics.py            驾驶舱 / SPC / 帕累托 / 质量雷达 / 日报（确定性计算）
  importer.py             CSV / TSV / XLSX 解析、表头映射、逐行校验
  connectors.py           数据导入/同步适配协议
  storage.py              SQLite 元数据仓储
  contracts.py            请求与记录契约
quality_agent/            原有指标计算、LangGraph、模型与工具核心
knowledge/                带版本的模拟排查文档
tests/                    核心及应用集成测试
docs/                     系统设计、接入扩展、演示、GitHub 说明
setup.cmd / start.cmd     Windows 安装 / 启动
stop.cmd                  停止默认端口服务
```

## 开发与测试

生产式本地启动只需要一个服务。开发时可分别启动：

```powershell
.\.venv\Scripts\python.exe -m uvicorn server.app:app --host 127.0.0.1 --port 8501 --reload
```

另一个终端：

```powershell
cd frontend
npm run dev
```

开发页面为 <http://127.0.0.1:5173>，Vite 将 `/api` 代理到后端。

验证：

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
.\.venv\Scripts\python.exe -m pip check
cd frontend
npm run build
```

自动测试使用测试响应器，不连接真实模型。真实模型分析需在本地页面单独验证。
服务运行并连接模型后，可执行 `.\.venv\Scripts\python.exe scripts\smoke_model.py` 验证两轮真实分析；它会创建演示会话并保存结果至 `outputs/system-model-verification.json`。
`requirements-local.txt` 是本机完整环境快照，可能包含旧页面依赖；新系统安装入口为 `requirements-server.txt`。
GitHub Actions 自动执行后端测试和前端构建。

## 运行数据与版本控制

数据库、会话记录和报告在 `data/platform/`，不提交 Git。
`.venv/`、`node_modules/`、`frontend/dist/`、日志和 `.env` 也被排除；新机器从源码安装并自动生成模拟数据。
Git 仓库只覆盖本项目，不包含旁边的练习目录和个人学习材料。

- [部署与运维手册](docs/DEPLOY.md)
- [数据接入规范](docs/DATA-IMPORT.md)
- [系统说明与模块边界](docs/SYSTEM.md)
- [导入与同步接口](docs/INTEGRATIONS.md)
- [GitHub 上传及日常更新](docs/GITHUB.md)
- [版本记录](CHANGELOG.md)
- [本机验证记录](docs/VALIDATION.md)

## 常见问题

- **端口占用**：若系统已经运行，直接打开页面；需要重启时先停止旧服务。可用 `python -m server --port 8502` 改端口。
- **模型连接失败**：启动 Ollama，确认 `ollama list` 中存在配置模型，点击左下角刷新连接状态。
- **没有检测数据**：检查所选时间和产品。内置模拟数据不是当前实时生产数据。
- **问题与会话范围冲突**：新建分析并选择相应产品和时间；历史会话保持原数据版本。
- **启动提示前端未构建**：执行 `setup.cmd` 或到 `frontend` 运行 `npm ci`、`npm run build`。
- **模型耗时较长**：任务后台执行，切换页面不会丢失；默认单模型队列，避免并发争用本机资源。
- **服务重启后的任务中断**：会话保留，中断任务明确标注，可重新发送问题。

本版无用户认证，只监听本机地址；对外提供网络访问前需要增加身份认证与访问隔离。
原始 Streamlit 学习页面保留为 `app.py`，如需使用，另装 `requirements-ui.txt` 并在其他端口启动；它与新系统的数据、历史记录独立。
