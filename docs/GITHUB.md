# Git 与 GitHub

目标仓库：<https://github.com/CraftLCL/qulity-agent>。远程名称使用 `origin`，默认分支为 `main`。

## 本地版本结构

首个提交保存原始学习参考代码，后续提交实现工作台。`CHANGELOG.md` 记录功能版本。
提交记录中不含 Python 虚拟环境、Node 依赖、编译文件、运行数据库、历史分析、日志或 `.env`。

## 从源码取得项目

```powershell
git clone https://github.com/CraftLCL/qulity-agent.git
cd qulity-agent
.\setup.cmd
.\start.cmd
```

环境和模型准备方式见根目录 README。

## 首次推送（远程尚未配置时）

```powershell
git remote add origin https://github.com/CraftLCL/qulity-agent.git
git push -u origin main
```

如 `origin` 已存在，先执行 `git remote -v` 检查，无需重复添加。通过 Git Credential Manager 提示登录 GitHub；不要把令牌写在远程 URL 或源码中。
若远端已出现新的提交，先 `git fetch origin` 检查并合并，避免使用强制推送。

## 日常更新

```powershell
git status
git add frontend server quality_agent tests docs README.md CHANGELOG.md
git commit -m "feat: describe the completed change"
git push
```

启动脚本、依赖清单变化时也应加入对应文件。提交前运行：

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
cd frontend
npm run build
```

GitHub Actions 会在 push 和 pull request 时执行后端测试与前端构建。测试使用可控的测试响应器，不需要 GitHub 连接你的本机 Ollama。
真实模型和浏览器验证应在本机单独执行，不能将自动测试结果当作真实模型效果。

## 运行数据与上传范围

`data/platform/` 保存本机数据快照、问题、模型执行记录和报告；不会上传 GitHub。新机器首次启动会自行生成模拟数据。
`frontend/dist/` 不提交，新机器从锁定的 `package-lock.json` 构建。
上传前可用 `git ls-files` 检查跟踪列表，确认没有凭证或业务数据。
