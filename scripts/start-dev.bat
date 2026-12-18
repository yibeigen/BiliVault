@echo off
REM Knowledge Distiller 一键启动（浏览器版）。
REM 优先使用 worker\.venv（含 faster-whisper + jieba + yt-dlp + ffmpeg）。

setlocal enabledelayedexpansion
cd /d "%~dp0.."
set PROJECT_ROOT=%CD%

set PY_CMD=
if exist worker\.venv\Scripts\python.exe (
  set PY_CMD=%PROJECT_ROOT%\worker\.venv\Scripts\python.exe
)
if not defined PY_CMD (
  where python >nul 2>nul && set PY_CMD=python
)
if not defined PY_CMD (
  where py >nul 2>nul && set PY_CMD=py -3
)
if not defined PY_CMD (
  echo [错误] 未找到 Python。请先安装 Python 3.11+ 并加入 PATH。
  pause
  exit /b 1
)

echo [1/2] 构建前端...
cd frontend
if not exist node_modules (
  echo 安装 npm 依赖...
  call npm install
  if errorlevel 1 ( echo [错误] npm install 失败 & pause & exit /b 1 )
)
call npm run build
if errorlevel 1 ( echo [错误] 前端构建失败 & pause & exit /b 1 )
cd ..

echo [2/2] 检查 Worker 依赖...
"%PY_CMD%" -c "import httpx, bs4, lxml, pypdf, docx" 2>nul
if errorlevel 1 (
  echo 正在安装 Python 依赖...
  "%PY_CMD%" -m pip install -r worker\requirements.txt
  if errorlevel 1 (
    echo [错误] pip 安装失败。请检查网络或手动执行：%PY_CMD% -m pip install -r worker\requirements.txt
    pause
    exit /b 1
  )
)

echo.
echo ============================================
echo   Knowledge Distiller 正在启动
echo   地址：http://127.0.0.1:8765
echo   数据目录：%PROJECT_ROOT%\KnowledgeDistillerData
echo   按 Ctrl+C 停止
echo ============================================
echo.

cd worker
"%PY_CMD%" -m app --port 8765 --data-dir "%PROJECT_ROOT%\KnowledgeDistillerData"
pause
