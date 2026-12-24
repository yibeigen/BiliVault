<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/image/hero-dark.png">
    <source media="(prefers-color-scheme: light)" srcset="docs/image/hero-light.png">
    <img src="docs/image/hero-light.png" alt="BiliVault · B站视频知识库与 AI 蒸馏笔记" width="100%">
  </picture>
</p>

<p align="center">
  <b>别让「稍后再看」和几百条收藏夹视频继续吃灰。</b><br>
  一键抓取字幕 / 转写语音、生成结构化图文笔记，并按 <b>博主 / 合集</b> 自动保存到本地 Markdown（Obsidian / NotebookLM 友好）。
</p>

<p align="center">
  <a href="https://github.com/yibeigen/BiliVault/releases"><img src="https://img.shields.io/badge/Version-v0.3.0-d43d65?style=flat-square" alt="Version"></a>
  <img src="https://img.shields.io/badge/Windows-10%20%2F%2011-191816?style=flat-square" alt="Windows">
  <img src="https://img.shields.io/badge/状态-体验版先行发布（源码后续开放）-534e46?style=flat-square" alt="Release Status">
  <a href="https://yibeigen.cn"><img src="https://img.shields.io/badge/作者-艺杯羹-1b7d5b?style=flat-square" alt="Author"></a>
</p>

<p align="center">
  <a href="#它能帮你做什么">核心功能</a> ·
  <a href="#快速上手">快速上手</a> ·
  <a href="#模型与语音转写说明">模型说明</a> ·
  <a href="#更新提醒与反馈">更新提醒</a> ·
  <a href="#开发者与交流">开发者与交流</a>
</p>

---

![BiliVault 知识采集台首页](docs/image/01_home.png)

> 当前为 **先行发布体验版**（源码计划在后续版本打磨成熟后开放），欢迎试用并提反馈。

---

## 它能帮你做什么

- **按博主 / 合集批量归档**：粘贴 UP 主主页或合集链接，自动列出他的合集、系列与投稿，支持整包勾选、断点续传。
- **同步个人清单**：扫码登录 B站，直接拉取你的 **「稍后再看」** 和 **「我的收藏夹」**。
- **无字幕也能转文字**：优先 1 秒读取 B站官方字幕，没有字幕也能走本地 `faster-whisper` 或云端语音转写，免费离线就能用。
- **本地文件夹知识库**：所有字幕稿和笔记自动按 **`博主名 / 合集名`** 分类保存为 `.md` 文件，同时支持多视频「合并总结」和 `Ctrl+K` 全文搜索。

---

## 快速上手

### 准备工作

前往仓库右侧 **[Releases](https://github.com/yibeigen/BiliVault/releases)** 下载 Windows 版，任选一种即可：

- **安装版（推荐）**：下载 `BiliVault-Setup-v0.3.0.exe`，双击按向导安装，自动创建桌面快捷方式；**以后升级直接双击新版覆盖安装**，笔记、设置与密钥全部自动保留。
- **绿色免安装版**：下载 `BiliVault-Windows-v0.3.0.zip`，解压后双击 `BiliVault.exe` 启动；**升级时先关闭旧版，直接解压覆盖程序目录即可**（发布包不含 `KnowledgeDistillerData/`，不会覆盖你的数据）。

启动后会自动打开浏览器进入本地工作台（默认地址 `http://127.0.0.1:8765`），保持黑色运行窗口开着即可，关闭窗口即退出。

> **数据保存位置**：安装版默认保存在 `%LOCALAPPDATA%\BiliVault\KnowledgeDistillerData\`；绿色版保存在 `BiliVault.exe` 同级的 `KnowledgeDistillerData\`。

---

### 第 1 步：扫码登录 B站（推荐）

点击首页右上角的 **「登录 B站」**，用 B站 App 扫码登录即可。登录后可以：
- **1 秒读取官方 AI 字幕**（比本地语音转写快得多）；
- 稳定拉取 UP 主投稿列表，并同步「稍后再看」和收藏夹。

> 登录 Cookie 经过加密后只保存在你的电脑本地，不会上传给作者或任何第三方。

---

### 第 2 步：选一种方式采集视频

#### 方式 A：整号 / 按合集批量抓取（最常用）
粘贴 UP 主主页链接、合集链接或 UID，点击 **「读取主页结构」**，即可勾选某个合集、系列或单条视频：

![按博主主页批量抓取合集演示](docs/image/1.%20主页爬取博主演示.png)

#### 方式 B：同步「稍后再看 / 收藏夹」
切到第二个标签页，登录 B站后就能直接勾选你攒下来的视频批量处理。

#### 方式 C：粘贴单条链接 / BV 号
支持直接丢入视频链接、裸 BV 号（如 `BV1xx...`）或网页文章链接，一行一个或混在文字里都能自动识别：

![链接或 BV 号快采面板](docs/image/03_links_quick.png)

---

### 第 3 步：选笔记形式（推荐新手先只下字幕稿）

![选择笔记形式与蒸馏推荐说明](docs/image/02_output_picker.png)

**为什么做知识蒸馏推荐只下字幕稿？**
- 做知识蒸馏需要的是**完整、未经 AI 压缩的原话**；
- 如果先让 AI 摘要成笔记再拿去蒸馏，等于「二手信息再压缩」，既容易丢细节、又白花 Token；
- 直接勾 **「仅下载字幕稿」** 速度最快、零 API 消耗、完整保留原话和时间戳。

等你批量拉完后，再挑最值得反复精读的少数视频单独生成 **「图文长文」**，或者把整个文件夹丢进 **Obsidian / NotebookLM** 做一次高质量蒸馏。

---

### 第 4 步：阅读笔记、合并总结或导入 Obsidian

生成的笔记内置目录大纲、可点击回跳的时间戳，支持一键导出 Markdown、离线图文 HTML 或打印 PDF：

![笔记阅读界面效果](docs/image/04_document_reader.png)

所有文件会同步落盘到下面的目录结构，**直接用 Obsidian 打开就能用**：

```text
KnowledgeDistillerData/knowledge/creators/
└── {博主名}/
    ├── 合集·xxx/
    │   ├── {视频标题} - 完整转写稿.md
    │   ├── {视频标题} - 精华摘要.md
    │   └── {视频标题} - 深度解析稿.md
    └── 未归类投稿/
```

---

## 模型与语音转写说明

| 项 | 是否必填 | 说明 |
|---|---|---|
| **B站账号** | 建议 | 扫码后可读官方 AI 字幕、同步收藏夹；不登录也能处理部分单视频 |
| **AI 总结模型** | 可选 | 仅用于精修笔记和「合并总结」；兼容 DeepSeek、OpenAI、Anthropic 及本机 Ollama。**只下字幕稿完全不需要配置** |
| **语音转写（ASR）** | 可选 | 没字幕的视频默认用本地 `faster-whisper` 免费转写，也可在设置里切换云端 API |

---

## 更新提醒与反馈

![关于与更新页面](docs/image/05_about_update.png)

- **软件内自动提醒**：启动时会自动只读检查新版本（侧边栏左下角会亮起更新提示，可查看更新日志或选择忽略；不想自动检查可在「设置 → 关于与更新」里随时关闭）。
- **GitHub 邮件提醒**：点击仓库右上角 **Watch → Custom → Releases**，发新版时会收到通知。
- **遇到问题或想要新功能**：欢迎到 [GitHub Issues](https://github.com/yibeigen/BiliVault/issues) 反馈，或通过下方方式联系我。

---

## 开发者与交流

- **作者**：艺杯羹（[@yibeigen](https://github.com/yibeigen)）
- **个人站点**：[yibeigen.cn](https://yibeigen.cn)
- **CSDN 博客**：[艺杯羹的 CSDN](https://blog.csdn.net/qq_46987323)
- **微信公众号**：**艺杯羹**（获取工具更新通知与实用教程）
- **微信 / QQ / 邮箱**：`peace-83` / `3057454077` / `3057454077@qq.com`

<p align="left">
  <img src="docs/image/wechat-mp-qr.webp" width="240" alt="微信公众号「艺杯羹」">
</p>

---

## 隐私与说明

1. **数据全本地**：视频信息、字幕、笔记、API Key 和 B站 Cookie（AES-GCM 加密）都只保存在你的电脑 `KnowledgeDistillerData/` 目录。
2. **只读版本检查**：更新检查仅向 GitHub Releases（不可达时回退 `yibeigen.cn` 静态版本清单）读取最新版本号，不上传任何本地数据，也可在设置中关闭。
3. **使用边界**：仅调用 B站公开接口与用户本人扫码授权会话，不支持绕过登录或破解付费/大会员内容；仅供个人学习与资料整理使用，请遵守目标平台服务条款并合理控制频率。
