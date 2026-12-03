@echo off
setlocal
cd /d "%~dp0"

where python >nul 2>&1
if errorlevel 1 (
  echo Python 3.12+ not found. Install it from https://www.python.org/
  pause
  exit /b 1
)
where npm >nul 2>&1
if errorlevel 1 (
  echo Node.js / npm not found. Install Node.js 22+ first.
  pause
  exit /b 1
)

if not exist ".venv\Scripts\python.exe" (
  python -m venv .venv
  if errorlevel 1 goto fail
)

.\.venv\Scripts\python.exe -m pip install --upgrade pip
if errorlevel 1 goto fail
.\.venv\Scripts\python.exe -m pip install -r requirements-server.txt
if errorlevel 1 goto fail

pushd frontend
call npm ci
if errorlevel 1 goto fail_front
call npm run build
if errorlevel 1 goto fail_front
popd

echo.
echo Setup complete. Run start.cmd
pause
exit /b 0

:fail_front
popd
:fail
echo.
echo Setup failed. Check the messages above.
pause
exit /b 1
