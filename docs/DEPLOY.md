# 部署与运维手册（v0.4）

本系统是**单进程本地服务**：一个 Python 进程同时提供 REST API 和已构建的前端页面。
默认只监听 `127.0.0.1`，不需要 Nginx / Docker 也能跑；需要多人访问时再按第 5 节加反向代理与认证。

---

## 1. 环境依赖

| 项目 | 版本要求 | 说明 |
|---|---|---|
| Python | 3.12 及以上（本机验证 3.12.6 / 3.14.10） | 运行时唯一必需 |
| Node.js | 22.12+ 或 24 LTS | **只在重新构建前端时需要**，日常运行不需要 |
| 模型服务 | 本地 Ollama + `qwen3.5:9b`，或云端 OpenAI 兼容 API | 不接模型也能用：驾驶舱、雷达、日报全部是确定性计算 |
| 浏览器 | Chrome / Edge 最新版 | 电脑端，最小建议宽度 1280px |

Python 依赖很小（见 `requirements-server.txt`）：fastapi、uvicorn、httpx、markdown、python-dotenv、ollama、pydantic。
**没有 pandas / numpy / multipart 依赖**：CSV/Excel 解析走标准库，40MB 以内文件秒级完成。

---

## 2. 首次安装

Windows（推荐）：

```powershell
.\setup.cmd      # 建 .venv + 装后端依赖 + npm ci + 构建前端
.\start.cmd      # 启动并自动打开浏览器
```

手动安装（任意平台）：

```bash
python -m venv .venv
.venv/Scripts/python.exe -m pip install -r requirements-server.txt   # macOS/Linux: .venv/bin/python
cd frontend && npm ci && npm run build && cd ..
.venv/Scripts/python.exe -m server
```

> 如果拿到的是「完整包」，`.venv/` 与 `frontend/dist/` 已经包含在内，可直接运行 `start.cmd`，
> 不需要装 Node，也不需要联网。

---

## 3. 启动与端口

```bash
python -m server                  # 默认 127.0.0.1:8501
python -m server --port 8502      # 换端口
python -m server --host 0.0.0.0   # 局域网访问（先读第 5 节）
```

| 地址 | 用途 |
|---|---|
| `http://127.0.0.1:8501` | 系统页面（质量驾驶舱为首页） |
| `http://127.0.0.1:8501/docs` | 交互式 API 文档 |
| `http://127.0.0.1:8501/api/health` | 健康检查（脚本探活建议用它） |

---

## 4. 数据与初始化

- 元数据库：`data/platform/application.db`（数据集索引、分析会话、任务、厂房产线主数据）
- 数据快照：`data/platform/datasets/<dataset_id>.db`（每份导入数据一个只读库，一个版本一个文件）
- 首次启动**自动建表并生成演示数据**，不需要手工执行任何 SQL。
- 升级到 v0.4 时，旧快照会自动补上 `defect_code` / `shift` 两列（补空值，不改动任何既有检测事实）。

备份 = 打包 `data/platform/` 整个目录：

```bash
tar -czf backup-$(date +%F).tar.gz data/platform
```

恢复 = 解压回原位后重启服务。快照不可变，覆盖恢复不会出现半新半旧的数据。

环境变量（`.env` 或系统环境变量，后者优先）：

```dotenv
QUALITY_APP_DATA_DIR=./data/platform     # 数据目录
QUALITY_MODEL_PRESET=zhipu-glm           # 当前生效的模型预设
QUALITY_OLLAMA_HOST=http://127.0.0.1:11434
QUALITY_REFERENCE_DATE=2026-10-26
```

---

## 5. 对外提供访问（重要）

系统**没有用户认证**，默认只监听本机。要让同事访问，至少做到：

1. 反向代理加 Basic Auth（Nginx 示例）：

```nginx
server {
  listen 80;
  server_name quality.example.com;
  client_max_body_size 50m;          # 导入 40MB 文件需要
  location / {
    auth_basic "quality";
    auth_basic_user_file /etc/nginx/.htpasswd;
    proxy_pass http://127.0.0.1:8501;
    proxy_read_timeout 300s;         # 大模型分析可能跑几分钟
  }
}
```

2. 启动参数改成 `--host 127.0.0.1`（保持只监听本机，由 Nginx 对外）。
3. `client_max_body_size` 必须大于 40MB，否则导入会被 413 拦掉。
4. 系统里 `TrustedHostMiddleware` 目前放开为任意 Host（便于域名部署），若要收紧，改 `server/app.py` 里的 `allowed_hosts`。

---

## 6. 常见问题排查

| 现象 | 原因 | 处理 |
|---|---|---|
| 页面显示「前端尚未构建」 | `frontend/dist` 缺失 | 跑 `setup.cmd`，或 `cd frontend && npm ci && npm run build` |
| 端口被占用 | 已有实例在跑 | 先 `stop.cmd`，或 `python -m server --port 8502` |
| 左下角模型显示未连接 | Ollama 没启动 / 模型名不对 | `ollama list` 确认有 `qwen3.5:9b`；或在模型设置里换云端预设 |
| 分析卡在「正在理解问题」 | 本地模型太小或显存不足 | 换更小的模型，或改用云端 API；驾驶舱与雷达不依赖模型，随时可用 |
| 导入报「缺少必填列」 | 表头没被识别 | 在导入页手工把源文件的列指给对应字段，再点「重新校验」 |
| 导入报「复测找不到首次检测」 | 文件里只有复测行 | 导出时把首次检测一起带上（同一单件同一工序 attempt=1 的记录） |
| 导入报「检测记录重复」 | 同一单件同工序同次数出现两行 | 源表去重；重复行会放大分母，必须修掉 |
| 中文表头全是乱码 | 文件是 GBK/GB18030 | 不需要转码，系统会自动嗅探；若仍异常，用 Excel 另存为 CSV UTF-8 |
| 提示 `database is locked` | 杀软/同步盘占用 WAL 文件 | 把 `data/` 移出 OneDrive/坚果云同步目录 |
| 分析任务一直 `interrupted` | 服务重启过 | 会话保留，重新发送问题即可 |

日志：前台启动时直接看控制台；后台运行建议重定向到文件

```bash
nohup python -m server > quality.log 2>&1 &
```

---

## 7. 升级步骤

```bash
# 1) 备份数据
tar -czf backup-$(date +%F).tar.gz data/platform
# 2) 覆盖代码（保留 data/、.env）
# 3) 更新依赖与前端
pip install -r requirements-server.txt
cd frontend && npm ci && npm run build && cd ..
# 4) 重启；首次启动会自动迁移旧快照列结构
python -m server
```

迁移是**只加列不删列**的，回滚到旧版本时旧代码不会读新列，仍然可用。

---

## 8. 上线前自检清单

- [ ] `curl http://127.0.0.1:8501/api/health` 返回 `{"status":"ok"}`
- [ ] 驾驶舱能打开，KPI 与趋势有数（说明快照与索引正常）
- [ ] 导入页用模板文件（`/api/data/template.csv`）走一遍：体检 → 确认导入 → 驾驶舱出现新数据集
- [ ] 质量雷达有结论且每条都带「下一步动作」
- [ ] 质量日报可下载，内容与页面一致
- [ ] `python -m unittest discover -s tests` 全绿（49 项）
- [ ] 已配置反向代理认证，且 `client_max_body_size ≥ 50m`
- [ ] `.env` 未提交到代码库，模型 Key 只存在于运行环境
