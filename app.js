(function () {
  'use strict';

  /* ------------------------------------------------------------------------
   * 1. 默认发版数据（./release.json 加载失败或本地 file:// 打开时的兜底）
   * ------------------------------------------------------------------------ */
  var DEFAULT_RELEASE = {
    version: '0.3.0',
    published_at: '2026-04 · 先行发布体验版',
    releases_url: 'https://github.com/yibeigen/BiliVault/releases',
    setup: {
      name: 'BiliVault-Setup-v0.3.0.exe',
      size: '67.3 MB',
      url: 'https://github.com/yibeigen/BiliVault/releases/download/v0.3.0/BiliVault-Setup-v0.3.0.exe',
    },
    portable: {
      name: 'BiliVault-Windows-v0.3.0.zip',
      size: '84.3 MB',
      url: 'https://github.com/yibeigen/BiliVault/releases/download/v0.3.0/BiliVault-Windows-v0.3.0.zip',
    },
    mirrors: [],
    highlights: [
      '支持按 UP 主主页一键解析合集、系列与投稿列表，支持整包勾选与断点续传',
      '支持扫码登录 B站同步「稍后再看 / 我的收藏夹」，优先 1 秒读取官方 AI 字幕',
      '新增「仅下载字幕稿（蒸馏推荐）」快捷模式，零 API 消耗并按博主/合集落盘 Markdown',
      '内置软件内只读更新提醒（GitHub Releases + yibeigen.cn 静态清单兜底）',
    ],
  };

  /* ------------------------------------------------------------------------
   * 2. 工作流实机展示数据
   * ------------------------------------------------------------------------ */
  var WORKFLOW_DATA = {
    creator: {
      badge: '最常用',
      badgeClass: 'bili',
      title: '按博主主页读取合集与系列结构',
      img: './assets/shot-creator.png',
      alt: '按博主主页批量抓取合集与投稿演示图',
      caption: '按博主主页批量抓取：自动解析合集与系列目录，支持勾选整包蒸馏',
      desc: '粘贴 UP 主主页链接、合集链接或 UID，先轻量读取他的合集、系列与投稿列表；支持按标题和时长筛选、已入库自动去重，中途中断可断点续传。',
      pills: ['合集自动建目录', '按标题 / 时长筛选', '断点续传不重复下载'],
    },
    sync: {
      badge: '账号同步',
      badgeClass: 'ok',
      title: '扫码同步「稍后再看」与我的收藏夹',
      img: './assets/shot-home.png',
      alt: 'BiliVault 知识采集台首页与账号同步状态条',
      caption: 'BiliVault 首页：点击右上角扫码登录 B站，即可 1 秒读取官方 AI 字幕并同步个人收藏夹',
      desc: '使用 B站 App 扫码登录后，不仅能直接拉取积灰的「稍后再看」与全部收藏夹，还能解锁 1 秒直读官方 AI 字幕，比本地语音识别快一个数量级。',
      pills: ['1 秒读官方 AI 字幕', '同步个人收藏夹', 'Cookie 仅本地 AES-GCM 加密'],
    },
    links: {
      badge: '灵活快采',
      badgeClass: 'busy',
      title: '单条链接 / 裸 BV 号 / 网页文章快采',
      img: './assets/shot-links.png',
      alt: '链接与 BV 号快采面板界面截图',
      caption: '链接与 BV 号快采面板：支持混在文字里的 BV 号自动提取，一键抓字幕入库',
      desc: '把聊天记录里的视频分享文本、裸 BV 号（如 BV1iVKY6NEFh）或网页文章直接粘贴进去，自动清洗提取链接，一键选择「仅下字幕稿」或「图文全套」。',
      pills: ['自动提取裸 BV 号', '支持网页文章链接', '一键切换仅下字幕'],
    },
    reader: {
      badge: '精读与导出',
      badgeClass: 'ok',
      title: '内置目录阅读器与离线图文导出',
      img: './assets/shot-reader.png',
      alt: 'BiliVault 内置笔记阅读器实机截图，含目录大纲、时间戳与多格式导出按钮',
      caption: '笔记阅读器：内置右侧目录大纲、可点击时间戳，支持一键复制 MD、导出离线图文 HTML 或打印 PDF',
      desc: '生成的每篇图文笔记都会同步落盘为 Markdown；在本地阅读器中还提供右侧目录大纲、可点击时间戳，并可一键导出单文件离线图文 HTML 或打印成 PDF 存档。',
      pills: ['右侧自动目录大纲', '时间戳精准定位', '导出 MD / 离线 HTML / PDF'],
    },
  };

  /* ------------------------------------------------------------------------
   * 3. 本地 Vault 样例笔记预览数据
   * ------------------------------------------------------------------------ */
  var SAMPLE_FILES = {
    transcript: {
      path: 'creators/英语的平行世界/合集·语法线/[G164] over下 - 完整转写稿.md',
      badge: '原声字幕稿 · 零 API 消耗',
      badgeClass: 'muted',
      meta: '来源：B站官方字幕 · 1.2 秒获取 · 完整保留时间戳',
      title: '[G164] over 下：副词用法、动词短语与核心意象',
      callout: '原声字幕稿不经 AI 压缩改写，保留 UP 主完整论证过程、例句与口述细节，最适合整包拖入 Obsidian 或 NotebookLM 做深度知识蒸馏。',
      renderHtml: function () {
        return (
          '<div class="md-line"><span class="ts-pill">▶ 00:08</span><span>上一期我们聊了 over 作介词时的空间画面——在正上方、跨过或者覆盖。今天把剩下的副词和动词短语用法一次串起来。</span></div>' +
          '<div class="md-line"><span class="ts-pill">▶ 01:42</span><span>其实根本不用死记硬背几十个短语：只要抓住「翻转 / 跨过边界 / 从头到尾结束」这三条延伸线，turn over、get over、think over 全是同一个画面。</span></div>' +
          '<div class="md-line"><span class="ts-pill">▶ 05:19</span><span>来看最容易混淆的 take over 和 hand over：前者是跨过来把控制权接过去，后者是手递过去把责任交出去，方向正好相反。</span></div>' +
          '<div class="md-line"><span class="ts-pill">▶ 09:04</span><span>最后用三组真题练习验一下：遇到 come over 不要翻译成「过来」，想想空间里跨越一段距离来到你这边……</span></div>'
        );
      },
      raw: [
        '---',
        'title: "[G164] over 下：副词用法、动词短语与核心意象"',
        'creator: 英语的平行世界',
        'collection: 合集·语法线',
        'type: transcript',
        'source: https://www.bilibili.com/video/BV1xxxxxxxxx',
        'transcript_engine: bilibili_official_subtitle',
        '---',
        '',
        '# [G164] over 下：副词用法、动词短语与核心意象',
        '',
        '- `[00:08]` 上一期我们聊了 over 作介词时的空间画面——在正上方、跨过或者覆盖。今天把剩下的副词和动词短语用法一次串起来。',
        '- `[01:42]` 其实根本不用死记硬背几十个短语：只要抓住「翻转 / 跨过边界 / 从头到尾结束」这三条延伸线，turn over、get over、think over 全是同一个画面。',
        '- `[05:19]` 来看最容易混淆的 take over 和 hand over：前者是跨过来把控制权接过去，后者是手递过去把责任交出去，方向正好相反。',
        '- `[09:04]` 最后用三组真题练习验一下：遇到 come over 不要翻译成「过来」，想想空间里跨越一段距离来到你这边……',
      ].join('\n'),
    },
    summary: {
      path: 'creators/英语的平行世界/合集·语法线/[G164] over下 - 精华摘要.md',
      badge: '精华摘要 · 1 分钟速读',
      badgeClass: 'busy',
      meta: '适用场景：快速回顾结论与关键考点',
      title: '[G164] over 下 · 核心结论速览',
      callout: '一句话总结：over 的全部副词与短语引申义，都能收敛到「翻转、跨越障碍、覆盖完结」三个空间原型，无需逐条死记词典释义。',
      renderHtml: function () {
        return (
          '<h3 class="md-doc-h3">三条核心延伸脉络</h3>' +
          '<ul class="md-doc-list">' +
            '<li><strong>翻转（Flip）</strong>：<code>turn over</code>、<code>roll over</code> — 强调从一面跨到另一面。</li>' +
            '<li><strong>跨越障碍（Across / Beyond）</strong>：<code>get over</code>（克服/走出来）、<code>come over</code>（跨过距离顺道过来）。</li>' +
            '<li><strong>从头覆盖到尾（Complete）</strong>：<code>think over</code>（反复通盘思考）、<code>game over</code>（全程结束）。</li>' +
          '</ul>' +
          '<h3 class="md-doc-h3">高频易错辨析</h3>' +
          '<ul class="md-doc-list">' +
            '<li><code>take over</code>（主动接管） vs <code>hand over</code>（移交权责） <span class="ts-pill">▶ 05:19</span></li>' +
            '<li><code>look over</code>（通篇快速过一遍） vs <code>overlook</code>（从上方扫过去 → 忽略） <span class="ts-pill">▶ 07:33</span></li>' +
          '</ul>'
        );
      },
      raw: [
        '---',
        'title: "[G164] over 下 · 核心结论速览"',
        'creator: 英语的平行世界',
        'collection: 合集·语法线',
        'type: summary',
        '---',
        '',
        '> 一句话总结：over 的全部副词与短语引申义，都能收敛到「翻转、跨越障碍、覆盖完结」三个空间原型。',
        '',
        '## 三条核心延伸脉络',
        '- **翻转（Flip）**：`turn over`、`roll over` — 强调从一面跨到另一面。',
        '- **跨越障碍（Across / Beyond）**：`get over`（克服）、`come over`（跨过距离过来）。',
        '- **从头覆盖到尾（Complete）**：`think over`（反复通盘思考）、`game over`（全程结束）。',
        '',
        '## 高频易错辨析',
        '- `take over`（主动接管） vs `hand over`（移交权责） `[05:19]`',
        '- `look over`（通篇过一遍） vs `overlook`（从上方扫过 → 忽略） `[07:33]`',
      ].join('\n'),
    },
    deep_dive: {
      path: 'creators/英语的平行世界/合集·语法线/[G164] over下 - 深度解析稿.md',
      badge: '图文长文 · 精读推荐',
      badgeClass: 'ok',
      meta: '含章节结构 · 自动抽取关键帧截图 · 支持离线图文 HTML 导出',
      title: '用空间意象一次打通 over 的全部副词与动词短语',
      callout: '深度解析稿会按逻辑重组口语内容，在讲到图表、板书与关键例句的时间节点自动嵌入 FFmpeg 抽取的高清关键帧截图，适合替代二刷视频。',
      renderHtml: function () {
        return (
          '<h3 class="md-doc-h3">一、为什么孤立背词组总是记混？</h3>' +
          '<p style="margin:0 0 12px;color:var(--text-dim);font-size:14px;">传统词典按字母顺序罗列 <code>take over / get over / think over</code>，切断了它们共同的空间隐喻。只要先画出一道「弧线越过顶点落到另一侧」的轨迹，三组看似无关的中文释义会立刻合拢。</p>' +
          '<h3 class="md-doc-h3">二、弧线轨迹的三种投影</h3>' +
          '<ul class="md-doc-list">' +
            '<li><strong>轨迹落地 → 翻转与移交</strong>：把一页纸翻过去（<code>turn over</code>）、把权责交接过去（<code>hand over</code>）。<span class="ts-pill">▶ 03:15</span></li>' +
            '<li><strong>轨迹跨过障碍 → 恢复与克服</strong>：情绪或困难像一堵墙，跨过去就是 <code>get over it</code>。<span class="ts-pill">▶ 04:48</span></li>' +
            '<li><strong>轨迹覆盖全段 → 反复与彻底</strong>：把问题从头到尾再盖一遍，就是 <code>go over / think over</code>。<span class="ts-pill">▶ 06:50</span></li>' +
          '</ul>'
        );
      },
      raw: [
        '---',
        'title: "用空间意象一次打通 over 的全部副词与动词短语"',
        'creator: 英语的平行世界',
        'collection: 合集·语法线',
        'type: deep_dive',
        '---',
        '',
        '# 用空间意象一次打通 over 的全部副词与动词短语',
        '',
        '## 一、为什么孤立背词组总是记混？',
        '传统词典按字母顺序罗列 `take over / get over / think over`，切断了它们共同的空间隐喻……',
        '',
        '![关键帧板书示意图](./frames/frame_00_03_15.jpg)',
        '',
        '## 二、弧线轨迹的三种投影',
        '- **轨迹落地 → 翻转与移交**：`turn over` / `hand over` `[03:15]`',
        '- **轨迹跨过障碍 → 恢复与克服**：`get over it` `[04:48]`',
        '- **轨迹覆盖全段 → 反复与彻底**：`go over` / `think over` `[06:50]`',
      ].join('\n'),
    },
    synthesis: {
      path: 'topics/高效构建视频知识库 - 多篇合并综述.md',
      badge: '多视频合并综述',
      badgeClass: 'bili',
      meta: '跨 5 条视频自动去重 · 提炼共识与分歧观点',
      title: '多视频合并综述：如何把长视频收藏夹转化为个人知识库',
      callout: '选中同一主题下的多条视频，BiliVault 可一次做跨来源综合蒸馏：自动合并重复信息、对比不同 UP 主的实操分歧，并标注每条结论对应的原视频出处。',
      renderHtml: function () {
        return (
          '<h3 class="md-doc-h3">跨视频核心共识</h3>' +
          '<ul class="md-doc-list">' +
            '<li><strong>先收原稿再精读</strong>：5 位博主中有 4 位强调，收藏不等于学会，先把长视频文字化再按主题筛选，信息密度可提升 5–8 倍。</li>' +
            '<li><strong>按主题或博主建目录</strong>：固定层级（<code>博主 / 合集 / 单条笔记</code>）能大幅降低 Obsidian 后期维护成本。</li>' +
          '</ul>' +
          '<h3 class="md-doc-h3">方法分歧对比</h3>' +
          '<ul class="md-doc-list">' +
            '<li><strong>全量 AI 总结派</strong>：适合快速浏览资讯类视频，但容易丢失干货课程里的边界条件。</li>' +
            '<li><strong>字幕原稿 + NotebookLM 蒸馏派</strong>：保留完整语料，适合针对单个专业领域做深度问答与卡片笔记。</li>' +
          '</ul>'
        );
      },
      raw: [
        '---',
        'title: "多视频合并综述：如何把长视频收藏夹转化为个人知识库"',
        'type: synthesis',
        'sources_count: 5',
        '---',
        '',
        '# 多视频合并综述：如何把长视频收藏夹转化为个人知识库',
        '',
        '## 跨视频核心共识',
        '1. **先收原稿再精读**：先把长视频文字化再按主题筛选，信息密度可提升 5–8 倍。',
        '2. **按主题或博主建目录**：固定层级 `博主 / 合集 / 单条笔记` 降低 Obsidian 维护成本。',
        '',
        '## 方法分歧对比',
        '- **全量 AI 总结派**：适合资讯速览，但易丢失课程边界条件。',
        '- **字幕原稿 + NotebookLM 蒸馏派**：保留完整语料，适合深度主题蒸馏。',
      ].join('\n'),
    },
  };

  /* ------------------------------------------------------------------------
   * 工具函数：Toast 轻提示 & 安全复制
   * ------------------------------------------------------------------------ */
  var toastTimer = null;
  function showToast(msg) {
    var el = document.getElementById('toast');
    if (!el) return;
    el.textContent = msg;
    el.hidden = false;
    window.clearTimeout(toastTimer);
    toastTimer = window.setTimeout(function () {
      el.hidden = true;
    }, 2800);
  }

  function copyText(text, label) {
    if (navigator.clipboard && navigator.clipboard.writeText) {
      navigator.clipboard.writeText(text).then(
        function () { showToast('已复制' + (label || '内容') + '：' + (text.length > 32 ? text.slice(0, 32) + '…' : text)); },
        function () { fallbackCopy(text, label); }
      );
    } else {
      fallbackCopy(text, label);
    }
  }

  function fallbackCopy(text, label) {
    var ta = document.createElement('textarea');
    ta.value = text;
    ta.style.position = 'fixed';
    ta.style.opacity = '0';
    document.body.appendChild(ta);
    ta.select();
    try {
      document.execCommand('copy');
      showToast('已复制' + (label || '内容'));
    } catch (e) {
      showToast('复制失败，请手动选中复制');
    }
    document.body.removeChild(ta);
  }

  /* ------------------------------------------------------------------------
   * 4. 主题切换（纸墨藏书阁 Light / 暗房胶片 Dark）
   * ------------------------------------------------------------------------ */
  function initTheme() {
    var btn = document.getElementById('theme-toggle');
    var metaColor = document.getElementById('meta-theme-color');

    function syncThemeColor(theme) {
      if (metaColor) {
        metaColor.setAttribute('content', theme === 'dark' ? '#111110' : '#f5f2eb');
      }
    }

    syncThemeColor(document.documentElement.getAttribute('data-theme') || 'dark');

    if (!btn) return;
    btn.addEventListener('click', function () {
      var current = document.documentElement.getAttribute('data-theme') || 'dark';
      var next = current === 'dark' ? 'light' : 'dark';
      document.documentElement.setAttribute('data-theme', next);
      syncThemeColor(next);
      try { localStorage.setItem('bilivault_site_theme_v2', next); } catch (e) {}
      showToast(next === 'dark' ? '已切换至暗房胶片主题' : '已切换至纸墨藏书阁主题');
    });
  }

  /* ------------------------------------------------------------------------
   * 5. 移动端折叠菜单
   * ------------------------------------------------------------------------ */
  function initMobileMenu() {
    var toggle = document.getElementById('menu-toggle');
    var menu = document.getElementById('mobile-nav');
    if (!toggle || !menu) return;

    function close() {
      menu.hidden = true;
      toggle.setAttribute('aria-expanded', 'false');
    }

    toggle.addEventListener('click', function () {
      var open = menu.hidden;
      menu.hidden = !open;
      toggle.setAttribute('aria-expanded', String(open));
    });

    menu.querySelectorAll('a').forEach(function (a) {
      a.addEventListener('click', close);
    });
  }

  /* ------------------------------------------------------------------------
   * 6. 交互式核心工作流切换
   * ------------------------------------------------------------------------ */
  function initWorkbench() {
    var tabs = Array.prototype.slice.call(document.querySelectorAll('[data-wb-key]'));
    var badgeEl = document.getElementById('wb-badge');
    var titleEl = document.getElementById('wb-title');
    var imgEl = document.getElementById('wb-image');
    var zoomBtn = document.getElementById('wb-zoom-btn');
    var descEl = document.getElementById('wb-desc');
    var pillsEl = document.getElementById('wb-pills');
    var panelEl = document.getElementById('wb-panel');

    if (!tabs.length || !imgEl) return;

    function select(key) {
      var item = WORKFLOW_DATA[key];
      if (!item) return;

      tabs.forEach(function (t) {
        var active = t.getAttribute('data-wb-key') === key;
        t.classList.toggle('active', active);
        t.setAttribute('aria-selected', String(active));
        if (active && panelEl) panelEl.setAttribute('aria-labelledby', t.id);
      });

      badgeEl.textContent = item.badge;
      badgeEl.className = 'badge ' + item.badgeClass;
      titleEl.textContent = item.title;
      imgEl.src = item.img;
      imgEl.alt = item.alt;
      imgEl.setAttribute('data-lightbox-src', item.img);
      imgEl.setAttribute('data-lightbox-caption', item.caption);
      if (zoomBtn) {
        zoomBtn.setAttribute('data-lightbox-src', item.img);
        zoomBtn.setAttribute('data-lightbox-caption', item.caption);
      }
      descEl.textContent = item.desc;

      pillsEl.innerHTML = '';
      item.pills.forEach(function (txt) {
        var span = document.createElement('span');
        span.className = 'badge';
        span.textContent = txt;
        pillsEl.appendChild(span);
      });
    }

    tabs.forEach(function (tab, index) {
      tab.addEventListener('click', function () {
        select(tab.getAttribute('data-wb-key'));
      });
      tab.addEventListener('keydown', function (e) {
        if (e.key === 'ArrowDown' || e.key === 'ArrowRight') {
          e.preventDefault();
          var next = tabs[(index + 1) % tabs.length];
          next.focus();
          select(next.getAttribute('data-wb-key'));
        } else if (e.key === 'ArrowUp' || e.key === 'ArrowLeft') {
          e.preventDefault();
          var prev = tabs[(index - 1 + tabs.length) % tabs.length];
          prev.focus();
          select(prev.getAttribute('data-wb-key'));
        }
      });
    });
  }

  /* ------------------------------------------------------------------------
   * 7. 本地 Vault 样例笔记浏览器
   * ------------------------------------------------------------------------ */
  function initVaultExplorer() {
    var fileBtns = Array.prototype.slice.call(document.querySelectorAll('[data-sample-file]'));
    var viewBtns = Array.prototype.slice.call(document.querySelectorAll('[data-view-mode]'));
    var pathEl = document.getElementById('sample-path');
    var renderedEl = document.getElementById('sample-rendered');
    var rawEl = document.getElementById('sample-raw');
    var copyBtn = document.getElementById('copy-sample-md');

    if (!fileBtns.length || !renderedEl || !rawEl) return;

    var currentFile = 'transcript';
    var currentMode = 'rendered';

    function render() {
      var sample = SAMPLE_FILES[currentFile];
      if (!sample) return;

      pathEl.textContent = sample.path;
      renderedEl.innerHTML =
        '<div class="md-doc-meta">' +
          '<span class="badge ' + sample.badgeClass + '">' + sample.badge + '</span>' +
          '<span>' + sample.meta + '</span>' +
        '</div>' +
        '<h3 class="md-doc-title">' + sample.title + '</h3>' +
        '<p class="md-doc-callout">' + sample.callout + '</p>' +
        sample.renderHtml();

      rawEl.textContent = sample.raw;

      var isRaw = currentMode === 'raw';
      renderedEl.hidden = isRaw;
      rawEl.hidden = !isRaw;
    }

    fileBtns.forEach(function (btn) {
      btn.addEventListener('click', function () {
        currentFile = btn.getAttribute('data-sample-file') || 'transcript';
        fileBtns.forEach(function (b) {
          b.classList.toggle('active', b === btn);
        });
        render();
      });
    });

    viewBtns.forEach(function (btn) {
      btn.addEventListener('click', function () {
        currentMode = btn.getAttribute('data-view-mode') || 'rendered';
        viewBtns.forEach(function (b) {
          var active = b === btn;
          b.classList.toggle('active', active);
          b.setAttribute('aria-selected', String(active));
        });
        render();
      });
    });

    if (copyBtn) {
      copyBtn.addEventListener('click', function () {
        var sample = SAMPLE_FILES[currentFile];
        if (sample) copyText(sample.raw, '样例 Markdown 源码');
      });
    }

    render();
  }

  /* ------------------------------------------------------------------------
   * 8. 高清截图灯箱
   * ------------------------------------------------------------------------ */
  function initLightbox() {
    var modal = document.getElementById('lightbox');
    var img = document.getElementById('lightbox-img');
    var caption = document.getElementById('lightbox-caption');
    var closeBtn = document.getElementById('lightbox-close');
    if (!modal || !img) return;

    var lastFocus = null;

    function open(src, cap) {
      lastFocus = document.activeElement;
      img.src = src;
      img.alt = cap || 'BiliVault 界面截图预览';
      caption.textContent = cap || '界面预览';
      modal.hidden = false;
      document.body.style.overflow = 'hidden';
      if (closeBtn) closeBtn.focus();
    }

    function close() {
      if (modal.hidden) return;
      modal.hidden = true;
      document.body.style.overflow = '';
      if (lastFocus && typeof lastFocus.focus === 'function') lastFocus.focus();
    }

    document.addEventListener('click', function (e) {
      var trigger = e.target.closest('[data-lightbox-src]');
      if (trigger) {
        open(
          trigger.getAttribute('data-lightbox-src'),
          trigger.getAttribute('data-lightbox-caption')
        );
        return;
      }
      if (e.target.closest('[data-lightbox-close]')) {
        close();
      }
    });

    document.addEventListener('keydown', function (e) {
      if (e.key === 'Escape' && !modal.hidden) close();
    });
  }

  /* ------------------------------------------------------------------------
   * 9. 动态读取 ./release.json 同步版本、国内镜像与更新日志
   * ------------------------------------------------------------------------ */
  function applyRelease(data) {
    var rel = Object.assign({}, DEFAULT_RELEASE, data || {});
    var verText = rel.version && rel.version.charAt(0) === 'v' ? rel.version : 'v' + rel.version;

    document.querySelectorAll('[data-release-version]').forEach(function (el) {
      el.textContent = verText;
    });

    if (rel.published_at) {
      document.querySelectorAll('[data-release-date]').forEach(function (el) {
        el.textContent = rel.published_at;
      });
    }

    if (rel.setup) {
      document.querySelectorAll('[data-setup-link]').forEach(function (a) {
        if (rel.setup.url) a.setAttribute('href', rel.setup.url);
      });
      document.querySelectorAll('[data-setup-size]').forEach(function (el) {
        if (rel.setup.size) el.textContent = rel.setup.size;
      });
      document.querySelectorAll('[data-setup-name]').forEach(function (el) {
        if (rel.setup.name) el.textContent = rel.setup.name;
      });
      document.querySelectorAll('[data-setup-badge]').forEach(function (el) {
        el.textContent = verText + (rel.setup.size ? ' · ' + rel.setup.size : '');
      });
    }

    if (rel.portable) {
      document.querySelectorAll('[data-portable-link]').forEach(function (a) {
        if (rel.portable.url) a.setAttribute('href', rel.portable.url);
      });
      document.querySelectorAll('[data-portable-size]').forEach(function (el) {
        if (rel.portable.size) el.textContent = rel.portable.size;
      });
      document.querySelectorAll('[data-portable-name]').forEach(function (el) {
        if (rel.portable.name) el.textContent = rel.portable.name;
      });
      document.querySelectorAll('[data-portable-badge]').forEach(function (el) {
        if (rel.portable.size) el.textContent = rel.portable.size;
      });
    }

    if (rel.releases_url) {
      document.querySelectorAll('[data-releases-link]').forEach(function (a) {
        a.setAttribute('href', rel.releases_url);
      });
    }

    // 渲染国内高速镜像按钮（配置在 release.json 的 mirrors 数组里）
    var mirrorWrap = document.getElementById('mirror-links');
    var mirrorHint = document.getElementById('mirror-hint');
    if (mirrorWrap && Array.isArray(rel.mirrors) && rel.mirrors.length > 0) {
      mirrorWrap.innerHTML = '';
      rel.mirrors.forEach(function (m) {
        if (!m || !m.url || !m.label) return;
        var a = document.createElement('a');
        a.className = 'btn btn-sm' + (m.primary ? ' btn-primary' : '');
        a.href = m.url;
        a.target = '_blank';
        a.rel = 'noopener noreferrer';
        a.textContent = m.label;
        mirrorWrap.appendChild(a);
      });
      var gh = document.createElement('a');
      gh.className = 'btn btn-sm';
      gh.href = rel.releases_url || DEFAULT_RELEASE.releases_url;
      gh.target = '_blank';
      gh.rel = 'noopener noreferrer';
      gh.textContent = 'GitHub Releases ↗';
      mirrorWrap.appendChild(gh);
      if (mirrorHint) {
        mirrorHint.textContent = '已为你提供国内备用下载通道，如遇 GitHub 下载缓慢请直接使用下方镜像。';
      }
    }

    // 渲染更新日志要点
    var listEl = document.getElementById('changelog-list');
    if (listEl && Array.isArray(rel.highlights) && rel.highlights.length > 0) {
      listEl.innerHTML = '';
      rel.highlights.forEach(function (line) {
        var li = document.createElement('li');
        li.textContent = line;
        listEl.appendChild(li);
      });
    }
  }

  function loadReleaseManifest() {
    applyRelease(DEFAULT_RELEASE);
    if (typeof window.fetch !== 'function') return;
    window.fetch('./release.json', { cache: 'no-cache' })
      .then(function (resp) { return resp.ok ? resp.json() : null; })
      .then(function (json) { if (json && json.version) applyRelease(json); })
      .catch(function () { /* 本地 file:// 或网络失败时静默保留默认配置 */ });
  }

  /* ------------------------------------------------------------------------
   * 10. 复制芯片、下载轻提示、滚动显现
   * ------------------------------------------------------------------------ */
  function initInteractions() {
    document.querySelectorAll('[data-copy-text]').forEach(function (btn) {
      btn.addEventListener('click', function () {
        copyText(
          btn.getAttribute('data-copy-text') || '',
          btn.getAttribute('data-copy-label') || ''
        );
      });
    });

    document.querySelectorAll('[data-download-trigger]').forEach(function (a) {
      a.addEventListener('click', function () {
        var kind = a.getAttribute('data-download-trigger') === 'portable' ? '绿色版' : '安装版';
        showToast('正在拉起 ' + kind + ' 下载；如 GitHub 较慢可查看下方备用渠道');
      });
    });

    var yearEl = document.getElementById('copyright-year');
    if (yearEl) {
      var yr = new Date().getFullYear();
      if (yr >= 2026) yearEl.textContent = String(yr);
    }

    var revealEls = Array.prototype.slice.call(document.querySelectorAll('.reveal'));
    if (!revealEls.length) return;

    if (!('IntersectionObserver' in window) || window.matchMedia('(prefers-reduced-motion: reduce)').matches) {
      return;
    }

    document.documentElement.classList.add('js-ready');
    var vh = window.innerHeight || 800;
    var io = new IntersectionObserver(
      function (entries) {
        entries.forEach(function (entry) {
          if (entry.isIntersecting) {
            entry.target.classList.add('is-visible');
            io.unobserve(entry.target);
          }
        });
      },
      { threshold: 0.06, rootMargin: '0px 0px -24px 0px' }
    );

    revealEls.forEach(function (el) {
      var rect = el.getBoundingClientRect();
      if (rect.top < vh * 0.95) {
        el.classList.add('is-visible');
      } else {
        io.observe(el);
      }
    });
  }

  /* ------------------------------------------------------------------------
   * 11. 社区二维码切换（微信公众号 ⇄ QQ 交流群 ⇄ 赞赏支持）+ 快捷跳转
   * ------------------------------------------------------------------------ */
  function initCommunityQrTabs() {
    var tabs = Array.prototype.slice.call(document.querySelectorAll('[data-qr-tab]'));
    var panels = {
      mp: document.getElementById('qr-panel-mp'),
      qq: document.getElementById('qr-panel-qq'),
      reward: document.getElementById('qr-panel-reward'),
    };
    if (!tabs.length || !panels.mp) return;

    function activate(key) {
      if (!panels[key]) key = 'mp';
      Object.keys(panels).forEach(function (k) {
        if (panels[k]) panels[k].hidden = k !== key;
      });
      tabs.forEach(function (t) {
        var active = t.getAttribute('data-qr-tab') === key;
        t.classList.toggle('active', active);
        t.setAttribute('aria-selected', String(active));
      });
    }

    tabs.forEach(function (t) {
      t.addEventListener('click', function () {
        activate(t.getAttribute('data-qr-tab') || 'mp');
      });
    });

    document.querySelectorAll('[data-open-qq-group]').forEach(function (el) {
      el.addEventListener('click', function () {
        activate('qq');
      });
    });

    document.querySelectorAll('[data-open-reward]').forEach(function (el) {
      el.addEventListener('click', function () {
        activate('reward');
      });
    });
  }

  /* ------------------------------------------------------------------------
   * 12. 首屏 3 态丝滑变形 3D 体积粒子雕塑（视频标 ⇄ 蒸馏笔记 ⇄ 知识星图）
   *     支持开场星云汇聚、自动轮播变形、鼠标磁力拨开、拖拽 360° 旋转、点击爆散变形
   * ------------------------------------------------------------------------ */
  function initHeroMorphParticle3D() {
    var hero = document.getElementById('hero-section');
    var stage = document.getElementById('hero-particle-stage');
    var canvas = document.getElementById('hero-particle-logo');
    var primaryCta = document.getElementById('hero-primary-cta');
    var morphBtns = Array.prototype.slice.call(document.querySelectorAll('[data-morph-shape]'));
    if (!hero || !stage || !canvas || !canvas.getContext) return;

    var ctx = canvas.getContext('2d');
    var reduced = window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches;
    var dpr = Math.min(window.devicePixelRatio || 1, 2);

    var width = 460;
    var height = 360;

    function resize() {
      var rect = stage.getBoundingClientRect();
      width = Math.max(rect.width || 320, 260);
      height = Math.max(rect.height || 260, 220);
      canvas.width = Math.round(width * dpr);
      canvas.height = Math.round(height * dpr);
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    }

    resize();
    window.addEventListener('resize', resize, { passive: true });

    // 确定性伪随机，保证三种 3D 造型的点云分布始终均衡美观
    var seed = 20260402;
    function rand() {
      seed = (seed * 1664525 + 1013904223) >>> 0;
      return seed / 4294967296;
    }

    function sdRoundedBox(x, y, hw, hh, r) {
      var qx = Math.abs(x) - (hw - r);
      var qy = Math.abs(y) - (hh - r);
      return Math.hypot(Math.max(qx, 0), Math.max(qy, 0)) + Math.min(Math.max(qx, qy), 0) - r;
    }

    function inPlayTri(x, y) {
      if (x < -21 || x > 33) return false;
      var maxY = 29.5 * (1 - (x + 21) / 54);
      return Math.abs(y) <= maxY;
    }

    var isMobile = window.innerWidth < 720;
    var TOTAL = isMobile ? 480 : 840;

    // 角色调色板（按当前主题动态切换：暗房胶片高对比发光 / 纸墨藏书阁深墨珊瑚）
    function colorForRole(role, normY, isDark) {
      if (role === 'coral') {
        return isDark
          ? [Math.round(255 - normY * 18), Math.round(122 - normY * 44), Math.round(158 - normY * 36)]
          : [Math.round(212 - normY * 22), Math.round(52 - normY * 10), Math.round(94 - normY * 14)];
      }
      if (role === 'ok') {
        return isDark ? [74, 214, 160] : [23, 126, 90];
      }
      if (role === 'bright') {
        return isDark ? [252, 249, 244] : [26, 24, 21];
      }
      // 默认冷蓝紫 → 星白 → 银青渐变（暗色）/ 靛墨 → 深炭 → 青灰渐变（亮色）
      if (isDark) {
        if (normY < 0.5) {
          var k = normY * 2;
          return [
            Math.round(136 + (244 - 136) * k),
            Math.round(138 + (241 - 138) * k),
            Math.round(220 + (238 - 220) * k),
          ];
        }
        var k2 = (normY - 0.5) * 2;
        return [
          Math.round(244 + (190 - 244) * k2),
          Math.round(241 + (218 - 241) * k2),
          Math.round(238 + (214 - 238) * k2),
        ];
      } else {
        if (normY < 0.5) {
          var lk = normY * 2;
          return [
            Math.round(62 + (28 - 62) * lk),
            Math.round(64 + (26 - 64) * lk),
            Math.round(124 + (24 - 124) * lk),
          ];
        }
        var lk2 = (normY - 0.5) * 2;
        return [
          Math.round(28 + (38 - 28) * lk2),
          Math.round(26 + (74 - 26) * lk2),
          Math.round(24 + (66 - 24) * lk2),
        ];
      }
    }

    // ----------------------------------------------------------------------
    // 形态 01：BiliVault 立体视频标（与 bilivault-icon.svg 同比例）
    // ----------------------------------------------------------------------
    function buildLogoShape(n) {
      var pts = [];
      var nFrame = Math.round(n * 0.49);
      var nFill = Math.round(n * 0.18);
      var nPlay = Math.round(n * 0.18);
      var nDot = n - nFrame - nFill - nPlay;
      var tries = 0;

      while (pts.length < nFrame && tries < 18000) {
        tries++;
        var x = (rand() - 0.5) * 176;
        var y = (rand() - 0.5) * 152;
        var sd = sdRoundedBox(x, y, 76, 64, 26);
        if (Math.abs(sd) > 9.5) continue;
        if (Math.hypot(x - 68, y + 62) < 26.5) continue;
        pts.push({
          x: x, y: y, z: (rand() - 0.5) * 34,
          role: 'frame', normY: Math.max(0, Math.min(1, (y + 68) / 136)),
          size: 1.05 + rand() * 1.1, alpha: 0.58 + rand() * 0.4, glow: false,
        });
      }

      tries = 0;
      while (pts.length < nFrame + nFill && tries < 10000) {
        tries++;
        var fx = (rand() - 0.5) * 144;
        var fy = (rand() - 0.5) * 120;
        if (sdRoundedBox(fx, fy, 76, 64, 26) > -10.5) continue;
        if (Math.hypot(fx - 68, fy + 62) < 29) continue;
        if (inPlayTri(fx * 0.84, fy * 0.84)) continue;
        pts.push({
          x: fx, y: fy, z: -22 + rand() * 26,
          role: 'frame', normY: Math.max(0, Math.min(1, (fy + 68) / 136)),
          size: 0.85 + rand() * 0.9, alpha: 0.25 + rand() * 0.34, glow: false,
        });
      }

      tries = 0;
      while (pts.length < nFrame + nFill + nPlay && tries < 10000) {
        tries++;
        var px = -21 + rand() * 54;
        var py = (rand() - 0.5) * 60;
        if (!inPlayTri(px, py)) continue;
        pts.push({
          x: px, y: py, z: 10 + (rand() - 0.5) * 18,
          role: 'bright', normY: 0.5,
          size: 1.15 + rand() * 1.15, alpha: 0.74 + rand() * 0.26, glow: true,
        });
      }

      tries = 0;
      while (pts.length < n && tries < 8000) {
        tries++;
        var u = rand() * 2 - 1;
        var th = rand() * Math.PI * 2;
        var rad = 19.5 * Math.pow(rand(), 0.38);
        var sp = Math.sqrt(Math.max(0, 1 - u * u));
        var dx = rad * sp * Math.cos(th);
        var dy = rad * u;
        var dz = rad * sp * Math.sin(th);
        pts.push({
          x: 68 + dx, y: -62 + dy, z: 16 + dz,
          role: 'coral', normY: 0.5 + dy / 40,
          size: 1.15 + rand() * 1.15, alpha: 0.76 + rand() * 0.24, glow: true,
        });
      }
      return pts;
    }

    // ----------------------------------------------------------------------
    // 形态 02：3D 悬浮 Markdown 蒸馏笔记页（折角文档 + 珊瑚时间戳行 + 绿光同步球）
    // ----------------------------------------------------------------------
    function buildNoteShape(n) {
      var pts = [];
      var nBorder = Math.round(n * 0.38);
      var nSheet = Math.round(n * 0.14);
      var nLines = Math.round(n * 0.36);
      var tries = 0;

      // 竖版圆角文档边框（右上角切出折角）
      while (pts.length < nBorder && tries < 16000) {
        tries++;
        var x = (rand() - 0.5) * 132;
        var y = (rand() - 0.5) * 164;
        var sd = sdRoundedBox(x, y, 56, 72, 14);
        if (Math.abs(sd) > 7) continue;
        if (x > 26 && y < -42 && (x - 26) + (-42 - y) > 26) continue;
        pts.push({
          x: x, y: y, z: (rand() - 0.5) * 24,
          role: 'frame', normY: Math.max(0, Math.min(1, (y + 74) / 148)),
          size: 1.0 + rand() * 1.05, alpha: 0.56 + rand() * 0.38, glow: false,
        });
      }

      // 纸页背景轻星尘 + 折角斜线
      tries = 0;
      while (pts.length < nBorder + nSheet && tries < 8000) {
        tries++;
        var sx = (rand() - 0.5) * 104;
        var sy = (rand() - 0.5) * 134;
        if (sx > 26 && sy < -42 && (sx - 26) + (-42 - sy) > 22) continue;
        pts.push({
          x: sx, y: sy, z: -18 + rand() * 18,
          role: 'frame', normY: Math.max(0, Math.min(1, (sy + 74) / 148)),
          size: 0.8 + rand() * 0.85, alpha: 0.22 + rand() * 0.28, glow: false,
        });
      }

      // 标题条 + 4 条带珊瑚时间戳的正文排版线
      var rows = [
        { y: -42, x0: -38, x1: 12, h: 6.5, role: 'coral', z: 14 },
        { y: -16, x0: -38, x1: -22, h: 5, role: 'coral', z: 16 },
        { y: -16, x0: -14, x1: 38, h: 4.5, role: 'bright', z: 12 },
        { y: 6,   x0: -38, x1: -22, h: 5, role: 'coral', z: 16 },
        { y: 6,   x0: -14, x1: 30, h: 4.5, role: 'bright', z: 12 },
        { y: 28,  x0: -38, x1: -22, h: 5, role: 'coral', z: 16 },
        { y: 28,  x0: -14, x1: 36, h: 4.5, role: 'bright', z: 12 },
        { y: 50,  x0: -38, x1: 18, h: 4.5, role: 'bright', z: 12 },
      ];
      for (var i = 0; i < nLines; i++) {
        var row = rows[i % rows.length];
        var rx = row.x0 + rand() * (row.x1 - row.x0);
        var ry = row.y + (rand() - 0.5) * row.h;
        pts.push({
          x: rx, y: ry, z: row.z + (rand() - 0.5) * 10,
          role: row.role, normY: 0.5,
          size: 1.1 + rand() * 1.1, alpha: 0.72 + rand() * 0.28, glow: row.role === 'coral',
        });
      }

      // 右下角翡翠绿「已落盘 Obsidian」3D 光球
      while (pts.length < n) {
        var u = rand() * 2 - 1;
        var th = rand() * Math.PI * 2;
        var rad = 18 * Math.pow(rand(), 0.4);
        var sp = Math.sqrt(Math.max(0, 1 - u * u));
        pts.push({
          x: 56 + rad * sp * Math.cos(th),
          y: 54 + rad * u,
          z: 22 + rad * sp * Math.sin(th),
          role: 'ok', normY: 0.5,
          size: 1.1 + rand() * 1.1, alpha: 0.76 + rand() * 0.24, glow: true,
        });
      }
      return pts;
    }

    // ----------------------------------------------------------------------
    // 形态 03：3D Obsidian 知识星图（核心珊瑚星核 + 7 个合集星球 + 3D 引力连线）
    // ----------------------------------------------------------------------
    function buildGraphShape(n) {
      var pts = [];
      var hubs = [
        { x: 0, y: 0, z: 6, r: 22, role: 'coral', share: 0.22 },
        { x: -72, y: -44, z: 24, r: 13, role: 'bright', share: 0.08 },
        { x: 74, y: -48, z: -18, r: 14, role: 'ok', share: 0.085 },
        { x: 82, y: 34, z: 26, r: 12.5, role: 'frame', share: 0.075 },
        { x: -76, y: 42, z: -22, r: 13, role: 'ok', share: 0.08 },
        { x: 6, y: -76, z: -16, r: 11.5, role: 'frame', share: 0.065 },
        { x: -12, y: 74, z: 22, r: 12.5, role: 'bright', share: 0.075 },
        { x: 14, y: 8, z: -70, r: 11, role: 'frame', share: 0.06 },
      ];

      // 节点 3D 球体粒子
      for (var h = 0; h < hubs.length; h++) {
        var node = hubs[h];
        var cnt = Math.round(n * node.share);
        for (var k = 0; k < cnt && pts.length < n; k++) {
          var u = rand() * 2 - 1;
          var th = rand() * Math.PI * 2;
          var rad = node.r * Math.pow(rand(), 0.42);
          var sp = Math.sqrt(Math.max(0, 1 - u * u));
          pts.push({
            x: node.x + rad * sp * Math.cos(th),
            y: node.y + rad * u,
            z: node.z + rad * sp * Math.sin(th),
            role: node.role, normY: Math.max(0, Math.min(1, (node.y + 80) / 160)),
            size: (h === 0 ? 1.2 : 1.0) + rand() * 1.1,
            alpha: 0.72 + rand() * 0.28,
            glow: node.role === 'coral' || node.role === 'ok',
          });
        }
      }

      // 节点间 3D 知识连线星链 + 外圈微光轨道
      var edges = [
        [0, 1], [0, 2], [0, 3], [0, 4], [0, 5], [0, 6], [0, 7],
        [1, 5], [5, 2], [2, 3], [3, 6], [6, 4], [4, 1],
      ];
      var edgeIdx = 0;
      while (pts.length < n) {
        if (pts.length > n - Math.round(n * 0.09)) {
          // 倾斜外圈星环
          var ang = rand() * Math.PI * 2;
          var rRing = 88 + (rand() - 0.5) * 6;
          pts.push({
            x: Math.cos(ang) * rRing,
            y: Math.sin(ang) * rRing * 0.34,
            z: Math.sin(ang) * rRing * 0.82,
            role: 'frame', normY: 0.35 + rand() * 0.35,
            size: 0.85 + rand() * 0.8, alpha: 0.38 + rand() * 0.32, glow: false,
          });
        } else {
          var pair = edges[edgeIdx % edges.length];
          edgeIdx++;
          var a = hubs[pair[0]];
          var b = hubs[pair[1]];
          var frac = 0.14 + rand() * 0.72;
          pts.push({
            x: a.x + (b.x - a.x) * frac + (rand() - 0.5) * 3.5,
            y: a.y + (b.y - a.y) * frac + (rand() - 0.5) * 3.5,
            z: a.z + (b.z - a.z) * frac + (rand() - 0.5) * 3.5,
            role: 'frame', normY: 0.5,
            size: 0.9 + rand() * 0.8, alpha: 0.42 + rand() * 0.36, glow: false,
          });
        }
      }
      return pts;
    }

    var SHAPE_KEYS = ['logo', 'note', 'graph'];
    var SHAPES = {
      logo: buildLogoShape(TOTAL),
      note: buildNoteShape(TOTAL),
      graph: buildGraphShape(TOTAL),
    };

    // 初始化统一粒子池（开场从宇宙星云聚拢到 BiliVault 图标）
    var currentShapeIdx = 0;
    var particles = [];
    var initTargets = SHAPES.logo;
    for (var i = 0; i < TOTAL; i++) {
      var t0 = initTargets[i];
      var sAng = rand() * Math.PI * 2;
      var sRad = reduced ? 0 : (120 + rand() * 180);
      particles.push({
        tx: t0.x, ty: t0.y, tz: t0.z,
        role: t0.role, normY: t0.normY,
        tSize: t0.size, tAlpha: t0.alpha, glow: t0.glow,
        x: t0.x + Math.cos(sAng) * sRad,
        y: t0.y + Math.sin(sAng) * sRad * 0.75,
        z: t0.z + (reduced ? 0 : (rand() - 0.5) * 260),
        vx: 0, vy: 0, vz: 0,
        size: t0.size, alpha: t0.alpha,
        phase: rand() * Math.PI * 2,
        speed: 0.6 + rand() * 1.35,
        drift: 1.1 + rand() * 1.9,
      });
    }

    function setMorphShape(key, withBurst) {
      var idx = SHAPE_KEYS.indexOf(key);
      if (idx === -1) idx = 0;
      currentShapeIdx = idx;
      var nextPts = SHAPES[SHAPE_KEYS[idx]];

      for (var i = 0; i < TOTAL; i++) {
        var p = particles[i];
        var nt = nextPts[i];
        p.tx = nt.x; p.ty = nt.y; p.tz = nt.z;
        p.role = nt.role; p.normY = nt.normY;
        p.tSize = nt.size; p.tAlpha = nt.alpha; p.glow = nt.glow;

        if (!reduced) {
          if (withBurst) {
            var ang = Math.atan2(p.y, p.x) + (rand() - 0.5) * 1.1;
            var force = 8 + rand() * 14;
            p.vx += Math.cos(ang) * force;
            p.vy += Math.sin(ang) * force;
            p.vz += (rand() - 0.5) * 22;
          } else {
            // 柔和 3D 涡旋切线初速，让自动变形像星尘流转而非生硬直线移动
            p.vx += -p.y * 0.045;
            p.vy += p.x * 0.045;
            p.vz += (rand() - 0.5) * 7;
          }
        } else {
          p.x = nt.x; p.y = nt.y; p.z = nt.z;
          p.size = nt.size; p.alpha = nt.alpha;
        }
      }

      morphBtns.forEach(function (btn) {
        var active = btn.getAttribute('data-morph-shape') === SHAPE_KEYS[idx];
        btn.classList.toggle('active', active);
        btn.setAttribute('aria-selected', String(active));
      });

      if (reduced) render();
    }

    // 自动轮播定时器（悬停/拖拽时暂停）
    var autoTimer = null;
    function resetAutoMorph() {
      window.clearInterval(autoTimer);
      if (reduced) return;
      autoTimer = window.setInterval(function () {
        if (!visible || pointer.active || drag.active) return;
        var nextKey = SHAPE_KEYS[(currentShapeIdx + 1) % SHAPE_KEYS.length];
        setMorphShape(nextKey, false);
      }, 5600);
    }

    morphBtns.forEach(function (btn) {
      btn.addEventListener('click', function () {
        setMorphShape(btn.getAttribute('data-morph-shape') || 'logo', true);
        resetAutoMorph();
      });
    });

    // 鼠标悬停 + 拖拽自由旋转 + 短按点击爆散变形
    var pointer = { active: false, x: 0, y: 0, nx: 0, ny: 0 };
    var drag = { active: false, moved: 0, sx: 0, sy: 0, baseX: 0, baseY: 0 };
    var manualRotX = 0;
    var manualRotY = 0;
    var rotX = 0;
    var rotY = 0;
    var boost = false;
    var visible = true;
    var rafId = 0;
    var t = 0;

    stage.addEventListener('pointerdown', function (e) {
      drag.active = true;
      drag.moved = 0;
      drag.sx = e.clientX;
      drag.sy = e.clientY;
      drag.baseX = manualRotX;
      drag.baseY = manualRotY;
      if (stage.setPointerCapture) stage.setPointerCapture(e.pointerId);
    });

    stage.addEventListener('pointermove', function (e) {
      var rect = stage.getBoundingClientRect();
      pointer.active = true;
      pointer.x = e.clientX - rect.left;
      pointer.y = e.clientY - rect.top;
      pointer.nx = (pointer.x / Math.max(rect.width, 1) - 0.5) * 2;
      pointer.ny = (pointer.y / Math.max(rect.height, 1) - 0.5) * 2;

      if (drag.active) {
        var dx = e.clientX - drag.sx;
        var dy = e.clientY - drag.sy;
        drag.moved = Math.max(drag.moved, Math.hypot(dx, dy));
        manualRotY = drag.baseY + dx * 0.0085;
        manualRotX = Math.max(-0.82, Math.min(0.82, drag.baseX - dy * 0.007));
      }
    }, { passive: true });

    function finishDrag() {
      if (!drag.active) return;
      var wasClick = drag.moved < 7;
      drag.active = false;
      if (wasClick) {
        var nextKey = SHAPE_KEYS[(currentShapeIdx + 1) % SHAPE_KEYS.length];
        setMorphShape(nextKey, true);
        resetAutoMorph();
      }
    }

    stage.addEventListener('pointerup', finishDrag);
    stage.addEventListener('pointercancel', finishDrag);
    stage.addEventListener('pointerleave', function () {
      pointer.active = false;
      pointer.nx = 0;
      pointer.ny = 0;
      drag.active = false;
    });

    stage.addEventListener('dblclick', function () {
      manualRotX = 0;
      manualRotY = 0;
    });

    stage.addEventListener('keydown', function (e) {
      if (e.key === 'Enter' || e.key === ' ') {
        e.preventDefault();
        setMorphShape(SHAPE_KEYS[(currentShapeIdx + 1) % SHAPE_KEYS.length], true);
        resetAutoMorph();
      } else if (e.key === 'ArrowRight') {
        manualRotY += 0.25;
      } else if (e.key === 'ArrowLeft') {
        manualRotY -= 0.25;
      }
    });

    if (primaryCta) {
      primaryCta.addEventListener('pointerenter', function () { boost = true; });
      primaryCta.addEventListener('pointerleave', function () { boost = false; });
    }

    function render() {
      ctx.clearRect(0, 0, width, height);
      t += 0.016;

      var isDark = document.documentElement.getAttribute('data-theme') !== 'light';
      var idleRy = Math.sin(t * 0.52) * 0.24;
      var idleRx = Math.cos(t * 0.4) * 0.11;
      var targetRy = manualRotY + (drag.active ? 0 : (pointer.active ? pointer.nx * 0.42 : idleRy));
      var targetRx = manualRotX + (drag.active ? 0 : (pointer.active ? -pointer.ny * 0.28 : idleRx));

      rotY += (targetRy - rotY) * 0.08;
      rotX += (targetRx - rotX) * 0.08;

      // 松手后缓慢回正手动旋转偏移（仅在非拖拽且未悬停时极其轻柔地回弹）
      if (!drag.active && !pointer.active) {
        manualRotX *= 0.985;
        manualRotY *= 0.992;
      }

      var cosY = Math.cos(rotY);
      var sinY = Math.sin(rotY);
      var cosX = Math.cos(rotX);
      var sinX = Math.sin(rotX);

      var cx = width * 0.5;
      var cy = height * 0.52;
      var unitScale = Math.min(width / 238, height / 212);
      var focal = 470;

      var springK = boost ? 0.11 : 0.072;
      var damping = 0.84;
      var drawList = [];

      for (var i = 0; i < TOTAL; i++) {
        var p = particles[i];

        if (!reduced) {
          var wave = Math.sin(t * p.speed + p.phase) * p.drift * (boost ? 0.4 : 1);
          var waveY = Math.cos(t * p.speed * 0.85 + p.phase) * p.drift * (boost ? 0.4 : 1);
          p.vx = (p.vx + (p.tx + wave - p.x) * springK) * damping;
          p.vy = (p.vy + (p.ty + waveY - p.y) * springK) * damping;
          p.vz = (p.vz + (p.tz + Math.sin(t * 0.9 + p.phase) * 2.4 - p.z) * springK) * damping;
          p.x += p.vx;
          p.y += p.vy;
          p.z += p.vz;
          p.size += (p.tSize - p.size) * 0.1;
          p.alpha += (p.tAlpha - p.alpha) * 0.1;
        }

        var x1 = p.x * cosY - p.z * sinY;
        var z1 = p.x * sinY + p.z * cosY;
        var y2 = p.y * cosX - z1 * sinX;
        var z2 = p.y * sinX + z1 * cosX;

        var persp = focal / (focal + z2 + 125);
        var sx = cx + x1 * unitScale * persp;
        var sy = cy + y2 * unitScale * persp;

        // 鼠标近场磁力拨开
        if (!reduced && pointer.active && !drag.active) {
          var mdx = sx - pointer.x;
          var mdy = sy - pointer.y;
          var distSq = mdx * mdx + mdy * mdy;
          var radLimit = 72;
          if (distSq > 0.1 && distSq < radLimit * radLimit) {
            var dist = Math.sqrt(distSq);
            var push = (1 - dist / radLimit) * 3.6;
            p.vx += (mdx / dist) * push;
            p.vy += (mdy / dist) * push;
            p.vz += (rand() - 0.5) * push * 1.4;
          }
        }

        var rgb = colorForRole(p.role, p.normY, isDark);
        var twinkle = 0.74 + 0.26 * Math.sin(t * (p.speed * 1.55) + p.phase);
        var depthFade = Math.max(0.28, Math.min(1.15, persp * 1.08));
        var finalAlpha = Math.min(1, p.alpha * twinkle * depthFade * (boost ? 1.18 : 1));
        var radius = Math.max(0.7, p.size * persp * (unitScale * 0.74));

        drawList.push({
          sx: sx, sy: sy, z: z2, radius: radius,
          alpha: finalAlpha, r: rgb[0], g: rgb[1], b: rgb[2],
          glow: isDark && p.glow,
        });
      }

      drawList.sort(function (a, b) { return b.z - a.z; });

      for (var j = 0; j < drawList.length; j++) {
        var d = drawList[j];
        if (d.glow) {
          ctx.fillStyle = 'rgba(' + d.r + ',' + d.g + ',' + d.b + ',' + (d.alpha * 0.22).toFixed(3) + ')';
          ctx.beginPath();
          ctx.arc(d.sx, d.sy, d.radius * 2.5, 0, Math.PI * 2);
          ctx.fill();
        }
        ctx.fillStyle = 'rgba(' + d.r + ',' + d.g + ',' + d.b + ',' + d.alpha.toFixed(3) + ')';
        ctx.beginPath();
        ctx.arc(d.sx, d.sy, d.radius, 0, Math.PI * 2);
        ctx.fill();
      }

      if (!reduced && visible) {
        rafId = window.requestAnimationFrame(render);
      }
    }

    render();
    resetAutoMorph();

    if (!reduced && 'IntersectionObserver' in window) {
      var obs = new IntersectionObserver(function (entries) {
        var isIn = entries[0] && entries[0].isIntersecting;
        if (isIn && !visible) {
          resize();
          visible = true;
          rafId = window.requestAnimationFrame(render);
        } else if (!isIn && visible) {
          visible = false;
          window.cancelAnimationFrame(rafId);
        }
      }, { threshold: 0.01 });
      obs.observe(hero);
    }
  }

  /* ------------------------------------------------------------------------
   * 13. 首屏实机展台：保持截图 1:1 原生锐利不模糊，仅对高光与悬浮徽章做视差动效
   * ------------------------------------------------------------------------ */
  function initHeroStage3D() {
    var stage = document.getElementById('hero-stage');
    if (!stage) return;

    var reduced = window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches;
    var finePointer = window.matchMedia && window.matchMedia('(hover: hover) and (pointer: fine)').matches;
    if (reduced || !finePointer) return;

    var badgeTr = stage.querySelector('.stage-float-tr');
    var badgeBl = stage.querySelector('.stage-float-bl');

    stage.addEventListener('pointerenter', function () {
      stage.classList.add('is-tilting');
    });

    stage.addEventListener('pointermove', function (e) {
      var rect = stage.getBoundingClientRect();
      var px = (e.clientX - rect.left) / Math.max(rect.width, 1);
      var py = (e.clientY - rect.top) / Math.max(rect.height, 1);
      var dx = (px - 0.5) * 18;
      var dy = (py - 0.5) * 12;

      stage.style.setProperty('--gx', (px * 100).toFixed(1) + '%');
      stage.style.setProperty('--gy', (py * 100).toFixed(1) + '%');

      if (badgeTr) badgeTr.style.transform = 'translate3d(' + (-dx).toFixed(1) + 'px,' + (-dy).toFixed(1) + 'px,0)';
      if (badgeBl) badgeBl.style.transform = 'translate3d(' + (dx * 0.85).toFixed(1) + 'px,' + (dy * 0.85).toFixed(1) + 'px,0)';
    });

    stage.addEventListener('pointerleave', function () {
      stage.classList.remove('is-tilting');
      if (badgeTr) badgeTr.style.transform = '';
      if (badgeBl) badgeBl.style.transform = '';
    });
  }

  /* ------------------------------------------------------------------------
   * 14. 全站卡片磁吸 3D 倾斜 + 指针追踪聚光高光 ([data-tilt-3d])
   * ------------------------------------------------------------------------ */
  function initTiltCards3D() {
    var reduced = window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches;
    var finePointer = window.matchMedia && window.matchMedia('(hover: hover) and (pointer: fine)').matches;
    if (reduced || !finePointer) return;

    document.querySelectorAll('[data-tilt-3d]').forEach(function (card) {
      var maxDeg = parseFloat(card.getAttribute('data-tilt-3d') || '5') || 5;

      card.addEventListener('pointerenter', function () {
        card.classList.add('is-tilting');
      });

      card.addEventListener('pointermove', function (e) {
        var rect = card.getBoundingClientRect();
        var px = (e.clientX - rect.left) / Math.max(rect.width, 1);
        var py = (e.clientY - rect.top) / Math.max(rect.height, 1);
        var ry = (px - 0.5) * maxDeg * 2;
        var rx = (0.5 - py) * maxDeg * 2;

        card.style.setProperty('--mx', (px * 100).toFixed(1) + '%');
        card.style.setProperty('--my', (py * 100).toFixed(1) + '%');
        card.style.transform =
          'perspective(900px) rotateX(' + rx.toFixed(2) + 'deg) rotateY(' + ry.toFixed(2) + 'deg) translateY(-3px)';
      });

      card.addEventListener('pointerleave', function () {
        card.classList.remove('is-tilting');
        card.style.transform = '';
      });
    });
  }

  /* Init */
  document.addEventListener('DOMContentLoaded', function () {
    initTheme();
    initMobileMenu();
    initWorkbench();
    initVaultExplorer();
    initLightbox();
    loadReleaseManifest();
    initInteractions();
    initCommunityQrTabs();
    initHeroMorphParticle3D();
    initHeroStage3D();
    initTiltCards3D();
  });
})();
