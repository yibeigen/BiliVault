# BiliVault 官网部署指南（GitHub Pages）

`website/` 目录是一个**零构建、零外部 CDN 依赖**的纯静态站点，直接通过 GitHub Pages 默认地址 `https://yibeigen.github.io/BiliVault/` 发布上线，自带免费 HTTPS。

## 一键更新线上官网

修改 `website/` 内的页面或 `release.json` 后，直接执行：

```powershell
powershell -ExecutionPolicy Bypass -File .\website\publish-gh-pages.ps1
```

该脚本会把 `website/` 内的纯静态文件推送到 `yibeigen/BiliVault` 的独立 `gh-pages` 分支，**完全不会触碰 `main` 分支和本地源码工作区**。

## 添加国内高速下载镜像（可选）

编辑 `website/release.json` 中的 `mirrors` 数组，再跑一次 `publish-gh-pages.ps1`，页面会自动亮出国内分流按钮，无需改 HTML：

```json
"mirrors": [
  { "label": "夸克网盘分流", "url": "https://pan.quark.cn/s/你的分享链接", "primary": true }
]
```

