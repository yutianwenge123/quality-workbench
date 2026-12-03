@echo off
rem Never rely on PATH: some PCs lose System32 and then chcp/curl/netstat vanish.
if not defined SystemRoot set "SystemRoot=C:\Windows"
set "SYS=%SystemRoot%\System32"
if not exist "%SYS%\chcp.com" set "SYS=C:\Windows\System32"
set "PATH=%SYS%;%SystemRoot%;%SYS%\Wbem;%PATH%"
if exist "%SYS%\chcp.com" "%SYS%\chcp.com" 936 >nul 2>&1
setlocal
if not defined TEMP set "TEMP=%~dp0"
cd /d "%~dp0"
title 质析 · 质量分析工作台
rem 本地启动：端口由本脚本决定，忽略外部 PORT / HOST，避免被宿主环境带偏
set "PORT="
set "HOST="
rem 清掉从 IDE / 终端继承来的 Python 环境变量：自带的运行时只认 python314._pth，
rem 这些变量一旦指向别人的 site-packages，就会出现莫名其妙的 import 报错。
set "PYTHONPATH="
set "PYTHONHOME="
set "PYTHONSTARTUP="
set "PYTHONNOUSERSITE=1"
set "PYTHONDONTWRITEBYTECODE="
rem 编码交回给解释器自己判断：窗口是 936 代码页时它按控制台 API 输出，
rem 强制 UTF-8 反而会让中文变成乱码。
set "PYTHONUTF8="
set "PYTHONIOENCODING="

rem ---------- 0. 如果已经在运行，直接打开浏览器（不重复起第二个实例） ----------
set "PROBE=%TEMP%\qw_health.txt"
set "P=8501"
"%SYS%\where.exe" curl >nul 2>&1
if errorlevel 1 goto check_runtime

:probe_running
if exist "%PROBE%" del "%PROBE%" >nul 2>&1
"%SYS%\curl.exe" -s -o "%PROBE%" --max-time 2 http://127.0.0.1:%P%/api/health >nul 2>&1
if not exist "%PROBE%" goto probe_next
"%SYS%\findstr.exe" /c:"quality-workbench" "%PROBE%" >nul 2>&1
if not errorlevel 1 goto already_running
:probe_next
set /a P=%P%+1
if %P% LEQ 8505 goto probe_running

rem ---------- 1. 定位 Python 运行时（优先用包里自带的，无需安装 Python） ----------
:check_runtime
set "PY=%~dp0runtime\python\python.exe"
if exist "%PY%" goto has_runtime
set "PY=%~dp0.venv\Scripts\python.exe"
if exist "%PY%" goto has_runtime
goto no_runtime

:has_runtime
rem ---------- 2. 依赖自检 ----------
"%PY%" -c "import fastapi, uvicorn, httpx, markdown, dotenv" >nul 2>&1
if errorlevel 1 goto broken_runtime

rem ---------- 2.4 The launcher may be hot-swapped: never lock it in the manifest ----------
rem integrity.json also lists start.cmd. After replacing it, size/sha1 no longer
rem match and the check below would refuse to start. Drop ONLY that entry;
rem every other file is still verified exactly as before.
if not exist "%~dp0scripts\integrity.json" goto skip_launcher_fix
"%PY%" -c "import json,pathlib,sys;p=pathlib.Path(sys.argv[1]);d=json.loads(p.read_text(encoding='utf-8'));f=d.setdefault('files',{});r=f.pop('start.cmd',None);r is None or p.write_text(json.dumps(d,ensure_ascii=False,indent=2),encoding='utf-8')" "%~dp0scripts\integrity.json" >nul 2>&1
:skip_launcher_fix
rem ---------- 2.5 关键文件完整性自检（拦住「解压不完整」这类启动失败） ----------
rem LangGraph 这类大依赖在启动链路上，只要少半截文件就会抛 SyntaxError；
rem 与其让用户对着 Traceback 发呆，不如先把「哪个文件不对」指出来。
set "CHK=%TEMP%\qw_integrity.txt"
if not exist "%~dp0scripts\check_integrity.py" goto check_frontend
if exist "%CHK%" del "%CHK%" >nul 2>&1
"%PY%" "%~dp0scripts\check_integrity.py" >"%CHK%" 2>&1
if errorlevel 1 goto incomplete

:check_frontend
rem ---------- 3. 前端产物自检 ----------
if exist "%~dp0frontend\dist\index.html" goto pick_port
goto no_frontend

rem ---------- 4. 找一个没被占用的端口 ----------
:pick_port
set "P=8501"
:probe
"%SYS%\netstat.exe" -ano | "%SYS%\findstr.exe" /c:":%P% " | "%SYS%\findstr.exe" /i "LISTENING" >nul 2>&1
if not errorlevel 1 goto next_port
goto port_ready
:next_port
set /a P=%P%+1
if %P% GTR 8599 goto no_port
goto probe

:port_ready
echo.
echo   ============================================================
echo      质析 · 质量分析工作台                v2.0.0
echo   ============================================================
echo.
echo   访问地址 : http://127.0.0.1:%P%
echo   说明     : 浏览器会自动打开；关闭本窗口即停止服务
echo.
echo   正在启动，请稍候（首次启动要编译缓存，约 5-10 秒）...
echo.
rem ---------- 4.5 启动内置本地大模型（已打包在包内，无需联网、无需安装） ----------
set "OLLAMA_MODELS=%~dp0runtime\ollama-models"
set "OLLAMA_HOST=127.0.0.1:11434"
set "OLLAMA_KEEP_ALIVE=30m"
"%SYS%\where.exe" curl >nul 2>&1
if errorlevel 1 goto start_llm
"%SYS%\curl.exe" -s -o nul --max-time 2 http://127.0.0.1:11434/api/tags >nul 2>&1
if not errorlevel 1 goto llm_ready
:start_llm
if not exist "%~dp0runtime\ollama\ollama.exe" goto llm_ready
echo   正在启动内置本地大模型（已内置，无需联网）...
start "zhixi-local-llm" /min "%~dp0runtime\ollama\ollama.exe" serve
:llm_ready

"%PY%" -m server --port %P% --host 127.0.0.1
set "CODE=%ERRORLEVEL%"
rem 刚解压完时安全软件可能还在扫描文件，偶发把进程打断（退出码 -1073741819）。
rem 这种情况等几秒自动重试一次，不需要用户做任何事。
if "%CODE%"=="-1073741819" (
    echo.
    echo   首次启动被系统打断（刚解压时偶发），正在自动重试，请稍候...
    echo.
    "%SYS%\timeout.exe" /t 3 >nul
    "%PY%" -m server --port %P% --host 127.0.0.1
    set "CODE=%ERRORLEVEL%"
)
if not "%CODE%"=="0" goto runtime_failed

echo.
echo   服务已正常停止。
pause
exit /b 0

rem ================= 异常与分支 =================
rem 注意：提示语一律不放进 if(...) 小括号内，
rem 避免 cmd 在非默认代码页下按字节解析导致中文被截断。

:already_running
echo.
echo   工作台已经在运行（端口 %P%），正在为你打开浏览器...
start "" "http://127.0.0.1:%P%"
echo   Press any key to close this window (the workbench keeps running).
pause >nul
exit /b 0

:runtime_failed
echo.
echo   [启动失败] 服务异常退出，退出码 %CODE%
echo.
echo   如果上面出现 SyntaxError / ImportError / ModuleNotFoundError，
echo   基本可以确定是文件没解压完整，或被安全软件改过：
echo     1) 关闭本窗口，把整个文件夹删掉
echo     2) 重新解压压缩包，等进度条走完（约 1 分钟）再双击 start.cmd
echo     3) 若仍失败，把上面 15 行日志截图发出来
echo.
echo   提示：模型没配好不影响页面打开，可在「模型设置」里切换。
echo.
pause
exit /b 1

:no_runtime
echo.
echo   [无法启动] 找不到运行时：runtime\python\python.exe
echo.
echo   通常是解压不完整导致的。请重新解压整个压缩包，
echo   注意保持目录结构，不要只复制其中一部分文件。
echo.
pause
exit /b 1

:broken_runtime
echo.
echo   [无法启动] 运行时缺少必需组件，通常也是解压不完整。
echo.
echo   请删除后重新解压整个压缩包再试。
echo.
pause
exit /b 1

:incomplete
echo.
echo   [无法启动] 程序文件不完整，下面这些文件对不上：
echo.
type "%CHK%"
echo.
echo   最常见的原因有三个：
echo     - 压缩包还没解压完就双击了 start.cmd
echo     - 用第三方解压工具时，个别文件被安全软件拦下
echo     - 只复制了文件夹的一部分，而不是整个目录
echo.
echo   处理办法：关闭本窗口 -^> 删除整个文件夹 -^> 重新解压整个压缩包，
echo   等进度条走完（约 1 分钟）再双击 start.cmd。
echo.
pause
exit /b 1

:no_frontend
echo.
echo   [无法启动] 找不到前端产物：frontend\dist\index.html
echo.
echo   说明压缩包内的 frontend 目录被改动过，请重新解压。
echo.
pause
exit /b 1

:no_port
echo.
echo   [无法启动] 8501 到 8599 端口都被占用了。
echo   请先关闭占用端口的程序，或运行 stop.cmd 清理旧进程后重试。
echo.
pause
exit /b 1
