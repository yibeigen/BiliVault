# BiliVault · 把 B站收藏夹与 UP 主合集沉淀为本地图文知识库

> **不再让「稍后再看」和几百条收藏夹视频吃灰。**
> 输入 B站 UP 主主页、合集/系列链接，或扫码同步个人收藏夹与稍后再看，一键语音转写、按章节自动截帧配图、生成结构化图文笔记，并自动按 **`博主 / 合集`** 目录落盘为本地 Markdown（开箱直连 Obsidian）。

---

## ✨ 核心特性

- **按 UP 主 / 合集体系化采集**
  - 粘贴 UP 主主页、合集（Season）、系列（Series）链接或 UID，先轻量读取主页名片与完整合集/系列目录；
  - 支持**整包勾选合集/系列**、展开单选具体视频，以及**「全部入库（仅建目录）」**与**「一键爬取并蒸馏全部」**双模式（支持暂停、恢复与断点续传，已生成笔记的视频自动跳过复用）；
  - 未登录遇到投稿接口 412 风控时自动降级，仍可先读取并勾选该博主的合集与系列。
- **官方扫码同步个人清单**
  - 内置 B站官方 Web 扫码登录（Cookie 仅保存在本地 SQLite，不上传任何第三方服务器）；
  - 直接拉取**「稍后再看」**与任意**「我的收藏夹」**，支持列表触底自动加载与一键加载全部。
- **本地优先，无字幕也能出图文笔记**
  - 优先读取平台字幕（人工 / AI 字幕），无字幕自动走本地 **`faster-whisper`** 或云端 ASR 语音转写；
  - 结合 **`FFmpeg`** 按蒸馏章节时间戳自动截取关键画面并嵌入 Markdown，支持导出离线图文 HTML、Markdown 与按目录层级打包的 ZIP。
- **天然文件夹知识库（Obsidian 友好）**
  - 软件内「素材库 / 我的笔记」与本地磁盘同步按两级目录归档：
    ```text
    KnowledgeDistillerData/knowledge/creators/
    └── {博主名}/
        ├── 合集·xxx/
        │   ├── {视频标题} - 精华摘要.md
        │   ├── {视频标题} - 深度解析稿.md
        │   └── {视频标题} - 完整转写稿.md
        ├── 系列·xxx/
        ├── 未归类投稿/
        └── {专题名} - 综合蒸馏.md
    ```
  - 无论是按博主批量爬取，还是单条链接 / BV 号快采 / 收藏夹导入，都会自动识别 UP 主与 B站合集（`ugc_season`）并归入对应文件夹。
- **多视频「合并总结」与全文检索**
  - 勾选多个讲同一主题的视频（或一键载入整个合集文件夹），自动去重合并、提炼共同结论、对比不同 UP 主观点分歧并保留时间戳证据；
  - 内置 SQLite FTS5 Trigram 索引，支持中英文跨标题、正文、转写稿与笔记全文检索（`Ctrl+K` 随时唤起）。
- **开放模型与多源扩展**
  - 兼容任意 OpenAI / OpenAI Responses / Anthropic 格式 API（含本机 Ollama），支持多模型配置切换；未配置模型时提供本地规则摘录兜底；
  - 除 B站核心工作流外，同时支持**网页文章**与**本地视频 / 音频 / PDF / Word / Markdown** 导入。

---

## 🚀 快速开始

### 环境要求
- Python 3.11+（推荐 64 位）
- Node.js 18+
- Windows 10/11（macOS / Linux 同样支持手动命令启动）

### 方式一：Windows 一键启动（推荐）
```bat
scripts\start-dev.bat
```
脚本会自动构建前端、检查依赖并启动本地服务，打开浏览器访问 **http://127.0.0.1:8765** 即可使用。

### 方式二：手动启动（全平台通用）
```bash
# 1. 构建前端
cd frontend
npm install
npm run build

# 2. 安装后端依赖并启动 Worker
cd ../worker
pip install -r requirements.txt
# 如需本地离线语音转写，额外安装：
# pip install faster-whisper

python -m app --port 8765 --data-dir ../KnowledgeDistillerData
```

### 开发模式（前端热更新）
```powershell
scripts\dev.ps1
```
启动 Worker（`8765`）与 Vite 开发服务器（`5183`）。

---

## 🧪 运行测试

```bash
cd worker
pytest -q
```

测试覆盖 SQLite Schema 与增量迁移、FTS5 检索、字幕解析、B站主页与合集/系列适配、两级文件夹归档与磁盘落盘、断点续传、任务队列恢复与 REST API。

---

## 📁 项目结构

```text
BiliVault/
├── worker/                   # Python 后端 Worker（标准库 HTTP + SQLite WAL + 持久化队列）
│   ├── app/
│   │   ├── adapters/         # B站 / 网页文章 / 本地媒体 / 字幕 / HTTP 客户端
│   │   ├── services/         # 解析转写 (parse/asr) / 知识蒸馏 (distill) / 渲染导出 (render)
│   │   ├── db.py             # SQLite + FTS5 + 增量迁移
│   │   ├── repo.py           # 内容、两级文件夹树与文档仓储
│   │   ├── routes.py         # REST API 路由
│   │   ├── taskqueue.py      # 持久化任务队列（暂停/恢复/取消/重试/重启恢复）
│   │   └── llm.py            # 多模型 Provider 抽象 + 本地规则兜底
│   ├── tests/                # 自动化测试套件
│   └── requirements.txt
├── frontend/                 # React 18 + TypeScript + Vite 前端
│   └── src/
│       ├── pages/            # 首页 / 素材库 / 任务进度 / 我的笔记 / 合并总结 / 设置 / 详情与阅读器
│       └── components/       # 博主结构浏览器 / 收藏夹与稍后再看同步 / 扫码登录 / Markdown 渲染
├── desktop/src-tauri/        # Tauri 2 桌面端脚手架
├── scripts/                  # 启动与测试脚本
├── examples/                 # 示例生成文稿
└── docs/                     # 架构说明与设计文档
```

---

## 🔒 隐私与合规说明

- **完全本地运行**：数据库（SQLite）、转写稿、截图、Markdown 笔记、模型 API Key 与 B站 Cookie 均保存在本地 `KnowledgeDistillerData/` 目录，应用不向作者或任何第三方遥测服务器上传数据。
- **合规边界**：本项目仅调用 B站公开 Web 接口与用户本人扫码授权的会话，不实现登录绕过、验证码绕过或付费/大会员内容破解；仅供个人学习与资料整理使用，请遵守目标平台服务条款并合理控制抓取频率。

---

## 📄 License

[MIT License](./LICENSE)
