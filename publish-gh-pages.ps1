<#
.SYNOPSIS
  一键将 website/ 纯静态官网发布到 yibeigen/BiliVault 的独立 gh-pages 分支（不触碰 main 分支与工作区源码）。
#>
param(
  [string]$RepoUrl = "https://github.com/yibeigen/BiliVault.git",
  [string]$Branch = "gh-pages",
  [string]$CommitMessage = "deploy: publish BiliVault website"
)

$ErrorActionPreference = "Stop"

$websiteDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$tmpDir = Join-Path ([System.IO.Path]::GetTempPath()) ("bilivault-gh-pages-" + [System.Guid]::NewGuid().ToString("N"))

try {
  New-Item -ItemType Directory -Force -Path $tmpDir | Out-Null

  # 复制纯静态发布文件（跳过部署文档与本脚本）
  $exclude = @("DEPLOY.md", "publish-gh-pages.ps1", ".git")
  Get-ChildItem -Path $websiteDir -Force | Where-Object { $exclude -notcontains $_.Name } | ForEach-Object {
    Copy-Item -Path $_.FullName -Destination $tmpDir -Recurse -Force
  }

  Push-Location $tmpDir
  git init -b $Branch | Out-Null
  git add -A
  git commit -m $CommitMessage | Out-Null
  git remote add origin $RepoUrl
  git push -f origin $Branch
  Pop-Location

  Write-Host ""
  Write-Host "发布成功！分支：$Branch -> $RepoUrl" -ForegroundColor Green
} finally {
  if (Test-Path $tmpDir) {
    Remove-Item -Path $tmpDir -Recurse -Force -ErrorAction SilentlyContinue
  }
}
