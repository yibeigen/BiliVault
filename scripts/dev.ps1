# 开发模式启动（Vite + Worker，前端热更新）
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root

if (Test-Path "$root\worker\.venv\Scripts\python.exe") {
  $pyExe = "$root\worker\.venv\Scripts\python.exe"
  $pyArgs = @("-m", "app", "--port", "8765", "--data-dir", "$root\KnowledgeDistillerData")
} elseif (Get-Command python -ErrorAction SilentlyContinue) {
  $pyExe = "python"
  $pyArgs = @("-m", "app", "--port", "8765", "--data-dir", "$root\KnowledgeDistillerData")
} elseif (Get-Command py -ErrorAction SilentlyContinue) {
  $pyExe = "py"
  $pyArgs = @("-3", "-m", "app", "--port", "8765", "--data-dir", "$root\KnowledgeDistillerData")
} else {
  throw "未找到 Python"
}

Write-Host "[1/3] 启动 Worker (8765)" -ForegroundColor Cyan
$worker = Start-Process -FilePath $pyExe -ArgumentList $pyArgs -WorkingDirectory "$root\worker" -PassThru -WindowStyle Normal

Write-Host "[2/3] 启动 Vite (5183)" -ForegroundColor Cyan
Set-Location "$root\frontend"
if (-not (Test-Path "node_modules")) { npm install }

try {
  npm run dev
} finally {
  Write-Host "停止 Worker..." -ForegroundColor Yellow
  if (-not $worker.HasExited) { Stop-Process -Id $worker.Id -Force -ErrorAction SilentlyContinue }
}
