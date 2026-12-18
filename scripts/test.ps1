# 运行 Worker 测试
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
Set-Location "$root\worker"
if (Test-Path "$root\worker\.venv\Scripts\python.exe") {
    & "$root\worker\.venv\Scripts\python.exe" -m pytest -q
} elseif (Get-Command python -ErrorAction SilentlyContinue) {
    python -m pytest -q
} elseif (Get-Command py -ErrorAction SilentlyContinue) {
    py -3 -m pytest -q
} else {
    throw "未找到 Python 3（请安装 Python 3.11+ 并加入 PATH）"
}
