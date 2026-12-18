"""结构化 JSON -> Markdown 渲染（方案 §7.4 文稿质量要求）。"""
from __future__ import annotations

from typing import Any


def _ts(ms: Any) -> str:
    try:
        ms = int(ms)
    except (TypeError, ValueError):
        return ""
    s = ms // 1000
    return f"{s // 3600:02d}:{(s // 60) % 60:02d}:{s % 60:02d}" if s >= 3600 \
        else f"{s // 60:02d}:{s % 60:02d}"


def _ev_line(ev: dict[str, Any]) -> str:
    bits = []
    if ev.get("start_ms") is not None:
        bits.append(f"⏱ {_ts(ev['start_ms'])}")
    if ev.get("segment_id"):
        bits.append(f"`{ev['segment_id']}`")
    return " · ".join(bits)


def render_markdown(doc_type: str, data: dict[str, Any], *, source_title: str,
                    source_url: str | None, provider: str, model: str,
                    extra_sources: list[str] | None = None) -> str:
    if doc_type == "synthesis":
        return _render_synthesis(data, source_title, provider, model, extra_sources or [])
    if doc_type == "summary":
        return _render_summary(data, source_title, source_url, provider, model)
    if doc_type == "learning_guide":
        return _render_learning(data, source_title, source_url, provider, model)
    return _render_deep_dive(data, source_title, source_url, provider, model)


def _header(title: str, doc_label: str, source_title: str, source_url: str | None,
            provider: str, model: str) -> list[str]:
    src = f"[{source_title}]({source_url})" if source_url else source_title
    return [f"# {title}", "", f"> {doc_label} · {src}", "", "---", ""]


def _ev_timestamps(evs: list[dict[str, Any]]) -> str:
    seen: list[str] = []
    for e in evs or []:
        if e.get("start_ms") is not None:
            t = f"⏱ {_ts(e['start_ms'])}"
            if t not in seen:
                seen.append(t)
    return " · ".join(seen[:3])


def _render_keyframe_figure(kf: dict[str, Any] | None) -> list[str]:
    if not kf or not kf.get("file_relpath"):
        return []
    ts = _ts(kf.get("timestamp_ms"))
    rel = kf["file_relpath"]
    cap = kf.get("visual_description") or (f"对应画面 ⏱ {ts}" if ts else "关键画面")
    out = [f"![{cap}](/kd-file/{rel})", ""]
    bits = [f"📷 对应画面 ⏱ {ts}" if ts else "📷 对应画面", (kf.get("ocr_text") or "").strip()]
    line = " · ".join(b for b in bits if b)
    if line:
        out += [f"> {line}", ""]
    return out


def _render_summary(d, st, su, p, m) -> str:
    out = _header(d.get("title") or st, "精华摘要", st, su, p, m)
    out += ["## 核心摘要", "", d.get("summary") or "（暂无摘要）", ""]
    sections = d.get("sections") or []
    if not sections and d.get("key_points"):
        out += ["## 核心要点", ""] + [f"- {x}" for x in d["key_points"][:6]] + [""]
    for sec in sections:
        out += [f"## {sec.get('heading') or '章节'}", "", sec.get("content", ""), ""]
        kf = sec.get("keyframe")
        if kf and kf.get("file_relpath"):
            out += _render_keyframe_figure(kf)
        else:
            ts_str = _ev_timestamps(sec.get("evidence") or [])
            if ts_str:
                out += [f"> {ts_str}", ""]
    if d.get("concepts"):
        terms = " · ".join(f"`{c.get('term', '')}`" for c in d["concepts"][:6] if c.get("term"))
        if terms:
            out += [f"**核心词汇**：{terms}", ""]
    if d.get("limitations"):
        out += ["## 注意事项", ""] + [f"- {x}" for x in d["limitations"]] + [""]
    if d.get("open_questions"):
        out += ["## 待核实", ""] + [f"- {x}" for x in d["open_questions"]] + [""]
    return "\n".join(out)


def _render_deep_dive(d, st, su, p, m) -> str:
    out = _header(d.get("title") or st, "深度解析稿", st, su, p, m)
    out += ["## 导读", "", d.get("summary") or "", ""]
    sections = d.get("sections") or []
    if sections:
        out += ["## 目录", ""]
        for i, sec in enumerate(sections, 1):
            out.append(f"{i}. {sec.get('heading') or '章节'}")
        out.append("")
    placed_rels: set[str] = set()
    for i, sec in enumerate(sections, 1):
        out += [f"## {i}. {sec.get('heading') or '章节'}", ""]
        out += [sec.get("content", ""), ""]
        kf = sec.get("keyframe")
        if kf and kf.get("file_relpath"):
            placed_rels.add(kf["file_relpath"])
            out += _render_keyframe_figure(kf)
        else:
            ts_str = _ev_timestamps(sec.get("evidence") or [])
            if ts_str:
                out += [f"> {ts_str}", ""]
        if sec.get("is_ai_supplement"):
            out += ["> ⚠️ 本节包含 AI 推断或补充内容，非来源原文。", ""]
    extra_kfs = [kf for kf in (d.get("keyframes") or []) if kf.get("file_relpath") and kf["file_relpath"] not in placed_rels]
    if extra_kfs:
        out += ["## 更多关键画面" if placed_rels else "## 关键画面与截图", ""]
        for kf in extra_kfs:
            out += _render_keyframe_figure(kf)
    if d.get("concepts"):
        out += ["## 关键概念", ""]
        for c in d["concepts"][:5]:
            out.append(f"- **{c.get('term', '')}**：{c.get('definition', '')}")
        out.append("")
    if not sections and d.get("key_points"):
        out += ["## 结论速览", ""] + [f"- {x}" for x in d["key_points"]] + [""]
    if d.get("ai_supplements"):
        out += ["## AI 补充（非来源内容）", ""] + [f"- {x}" for x in d["ai_supplements"]] + [""]
    if d.get("open_questions"):
        out += ["## 待核实", ""] + [f"- {x}" for x in d["open_questions"]] + [""]
    return "\n".join(out)


def _render_learning(d, st, su, p, m) -> str:
    out = _header(d.get("title") or st, "系统学习资料", st, su, p, m)
    out += ["## 学习目标", "", f"围绕《{st}》建立可复用的知识结构。", ""]
    if d.get("prerequisites"):
        out += ["## 前置知识", ""] + [f"- {x}" for x in d["prerequisites"]] + [""]
    if d.get("learning_order"):
        out += ["## 建议学习顺序", ""] + [f"{i}. {x}" for i, x in enumerate(d["learning_order"], 1)] + [""]
    if d.get("summary"):
        out += ["## 内容概览", "", d["summary"], ""]
    if d.get("concepts"):
        out += ["## 关键术语", ""]
        for c in d["concepts"]:
            out.append(f"- **{c.get('term', '')}**：{c.get('definition', '')}")
        out.append("")
    for i, sec in enumerate(d.get("sections") or [], 1):
        out += [f"## 第 {i} 章 {sec.get('heading') or ''}", "", sec.get("content", ""), ""]
        if sec.get("evidence"):
            out += ["> 来源：" + "；".join(filter(None, (_ev_line(e) for e in sec["evidence"]))), ""]
        out += _render_keyframe_figure(sec.get("keyframe"))
    if d.get("quiz"):
        out += ["## 自测题", ""]
        for i, q in enumerate(d["quiz"], 1):
            if isinstance(q, dict):
                out.append(f"{i}. {q.get('question', '')}")
                if q.get("hint"):
                    out.append(f"   - 参考要点：{q['hint']}")
            else:
                out.append(f"{i}. {q}")
        out.append("")
    elif d.get("key_points"):
        out += ["## 自测题", ""]
        for i, kp in enumerate(d["key_points"], 1):
            out.append(f"{i}. 请用自己的话解释：{kp}")
        out.append("")
    if d.get("ai_supplements"):
        out += ["## AI 补充（非来源内容）", ""] + [f"- {x}" for x in d["ai_supplements"]] + [""]
    return "\n".join(out)


def _render_synthesis(d, topic, p, m, extra_sources) -> str:
    out = [f"# {d.get('title') or topic}", "", f"> 综合蒸馏 · 来源数量：{len(extra_sources)}", ""]
    if extra_sources:
        out += ["**来源清单**", ""] + [f"- {t}" for t in extra_sources] + [""]
    out += [f"> 生成方式：{p} / {m}", "", "---", ""]
    out += ["## 主题概述", "", d.get("summary") or "", ""]
    for sec in d.get("sections") or []:
        out += [f"## {sec.get('heading') or '章节'}", "", sec.get("content", ""), ""]
        if sec.get("evidence"):
            evs = []
            for e in sec["evidence"]:
                bits = [x for x in (e.get("source_id"), e.get("segment_id")) if x]
                if bits:
                    evs.append(" / ".join(bits))
            if evs:
                out += ["**来源证据**：" + "；".join(evs), ""]
    if d.get("common_conclusions"):
        out += ["## 共同结论", ""]
        for c in d["common_conclusions"]:
            out.append(f"- {c.get('statement')}（来源：{', '.join(c.get('source_ids') or [])}）")
        out.append("")
    if d.get("unique_contributions"):
        out += ["## 各来源独特贡献", ""]
        for c in d["unique_contributions"]:
            out.append(f"- **{c.get('source_id')}**：{c.get('contribution')}")
        out.append("")
    if d.get("conflicts"):
        out += ["## 观点差异与冲突", ""]
        for c in d["conflicts"]:
            out += [f"### {c.get('topic')}", ""]
            for pos in c.get("positions") or []:
                out.append(f"- **{pos.get('source_id')}**：{pos.get('view')}")
            if c.get("note"):
                out += ["", f"> 差异条件：{c['note']}"]
            out.append("")
    if d.get("learning_path"):
        out += ["## 建议学习路径", ""] + [f"{i}. {x}" for i, x in enumerate(d["learning_path"], 1)] + [""]
    if d.get("open_questions"):
        out += ["## 待核实", ""] + [f"- {x}" for x in d["open_questions"]] + [""]
    if d.get("ai_supplements"):
        out += ["## AI 补充（非来源内容）", ""] + [f"- {x}" for x in d["ai_supplements"]] + [""]
    return "\n".join(out)


def render_illustrated_html(
    title: str,
    md_text: str,
    storage: Any,
    *,
    source_url: str | None = None,
) -> str:
    """将带 /kd-file/... 图片的 Markdown 渲染为可离线打开的自包含图文阅读器 HTML（图片内嵌 Base64）。"""
    import base64
    import html
    import mimetypes
    import re

    safe_src_url = source_url if (source_url and source_url.startswith(("http://", "https://"))) else None

    def _ts_to_sec(label: str) -> int:
        parts = [int(p) for p in label.split(":")]
        return parts[0] * 3600 + parts[1] * 60 + parts[2] if len(parts) == 3 else parts[0] * 60 + parts[1]

    def _fmt_ts(match: re.Match[str]) -> str:
        raw = match.group(0)
        label = match.group(1)
        if safe_src_url:
            sec = _ts_to_sec(label)
            joiner = "&amp;" if "?" in safe_src_url else "?"
            href = f"{html.escape(safe_src_url)}{joiner}t={sec}"
            return f'<a class="ts-pill" href="{href}" target="_blank" rel="noreferrer" title="跳转原视频 {label}">{raw}</a>'
        return f'<span class="ts-pill">{raw}</span>'

    def inline_fmt(txt: str) -> str:
        escaped = html.escape(txt)
        escaped = re.sub(r"`([^`]+)`", r"<code>\1</code>", escaped)
        escaped = re.sub(r"\*\*([^*]+)\*\*", r"<strong>\1</strong>", escaped)
        escaped = re.sub(
            r"\[([^\]]+)\]\((https?://[^)\s]+)\)",
            r'<a href="\2" target="_blank" rel="noreferrer">\1</a>',
            escaped,
        )
        escaped = re.sub(r"⏱\s*(\d{1,2}:\d{2}(?::\d{2})?)", _fmt_ts, escaped)
        return escaped

    def embed_img(alt: str, src: str) -> str:
        data_uri = ""
        if src.startswith("/kd-file/"):
            rel = src[len("/kd-file/"):]
            try:
                target = storage.resolve_rel(rel)
                if target.is_file():
                    mime, _ = mimetypes.guess_type(target.name)
                    b64 = base64.b64encode(target.read_bytes()).decode("ascii")
                    data_uri = f"data:{mime or 'image/jpeg'};base64,{b64}"
            except Exception:
                data_uri = ""
        if not data_uri:
            return f"<p><em>[图片：{html.escape(alt)}]</em></p>"
        cap = f"<figcaption>{html.escape(alt)}</figcaption>" if alt else ""
        return f'<figure><img src="{data_uri}" alt="{html.escape(alt)}" onclick="openLb(this)" />{cap}</figure>'

    body: list[str] = []
    toc: list[tuple[int, str, str]] = []
    list_mode: str | None = None
    in_code = False
    code_lines: list[str] = []
    sec_idx = 0

    def close_list() -> None:
        nonlocal list_mode
        if list_mode:
            body.append(f"</{list_mode}>")
            list_mode = None

    for raw_line in (md_text or "").splitlines():
        if raw_line.strip().startswith("```"):
            close_list()
            if in_code:
                body.append("<pre><code>" + html.escape("\n".join(code_lines)) + "</code></pre>")
                code_lines = []
                in_code = False
            else:
                in_code = True
            continue
        if in_code:
            code_lines.append(raw_line)
            continue

        line = raw_line.strip()
        if not line:
            close_list()
            continue
        img_m = re.fullmatch(r"!\[([^\]]*)\]\(([^)]+)\)", line)
        if img_m:
            close_list()
            body.append(embed_img(img_m.group(1), img_m.group(2)))
            continue
        if line == "---":
            close_list()
            body.append("<hr />")
            continue
        if line.startswith("### "):
            close_list()
            sec_idx += 1
            sid = f"sec-{sec_idx}"
            heading_txt = line[4:]
            toc.append((3, sid, heading_txt))
            body.append(f'<h3 id="{sid}">{inline_fmt(heading_txt)}</h3>')
            continue
        if line.startswith("## "):
            close_list()
            sec_idx += 1
            sid = f"sec-{sec_idx}"
            heading_txt = line[3:]
            toc.append((2, sid, heading_txt))
            body.append(f'<h2 id="{sid}">{inline_fmt(heading_txt)}</h2>')
            continue
        if line.startswith("# "):
            close_list()
            body.append(f"<h1>{inline_fmt(line[2:])}</h1>")
            continue
        if line.startswith("> "):
            close_list()
            body.append(f"<blockquote>{inline_fmt(line[2:])}</blockquote>")
            continue
        if line.startswith("- "):
            if list_mode != "ul":
                close_list()
                list_mode = "ul"
                body.append("<ul>")
            body.append(f"<li>{inline_fmt(line[2:])}</li>")
            continue
        ol_m = re.match(r"^\d+\.\s+(.*)$", line)
        if ol_m:
            if list_mode != "ol":
                close_list()
                list_mode = "ol"
                body.append("<ol>")
            body.append(f"<li>{inline_fmt(ol_m.group(1))}</li>")
            continue
        close_list()
        body.append(f"<p>{inline_fmt(line)}</p>")
    if in_code and code_lines:
        body.append("<pre><code>" + html.escape("\n".join(code_lines)) + "</code></pre>")
    close_list()

    toc_html = ""
    if len(toc) >= 2:
        items_html = "\n".join(
            f'<a class="toc-l{lvl}" href="#{sid}">{html.escape(txt)}</a>'
            for lvl, sid, txt in toc
        )
        toc_html = f'<aside class="toc"><div class="toc-title">目录大纲</div><nav>{items_html}</nav></aside>'

    safe_title = html.escape(title)
    return (
        "<!doctype html>\n<html lang=\"zh-CN\">\n<head>\n<meta charset=\"utf-8\" />\n"
        "<meta name=\"viewport\" content=\"width=device-width,initial-scale=1\" />\n"
        f"<title>{safe_title}</title>\n"
        "<style>"
        ":root{--bg:#f4f5f8;--card:#ffffff;--soft:#f1f3f8;--border:#e2e6ef;--text:#161b26;--dim:#4b5568;--mute:#7a8499;--accent:#2f4dd4;--accent-soft:rgba(47,77,212,.09);}"
        "html.dark{--bg:#0d1017;--card:#151923;--soft:#1c212f;--border:#262c3d;--text:#eef1f7;--dim:#a2aab9;--mute:#6c758a;--accent:#708eff;--accent-soft:rgba(112,142,255,.15);}"
        "*{box-sizing:border-box;}"
        "html{scroll-behavior:smooth;}"
        "body{font-family:'HarmonyOS Sans SC','PingFang SC','Microsoft YaHei UI',-apple-system,sans-serif;margin:0;line-height:1.85;color:var(--text);background:var(--bg);font-size:15px;transition:background .2s,color .2s;}"
        ".prog{position:fixed;top:0;left:0;height:3px;width:0;background:var(--accent);z-index:100;transition:width 80ms linear;}"
        ".topbar{position:sticky;top:0;z-index:50;backdrop-filter:blur(12px);background:color-mix(in srgb,var(--card) 86%,transparent);border-bottom:1px solid var(--border);padding:10px 24px;display:flex;align-items:center;justify-content:space-between;gap:12px;}"
        ".topbar-brand{font-size:13px;font-weight:650;color:var(--dim);overflow:hidden;text-overflow:ellipsis;white-space:nowrap;}"
        ".topbar-actions{display:flex;gap:8px;flex-shrink:0;}"
        ".tbtn{border:1px solid var(--border);background:var(--card);color:var(--text);border-radius:8px;padding:5px 11px;font-size:12.5px;cursor:pointer;font-family:inherit;}"
        ".tbtn:hover{border-color:var(--accent);color:var(--accent);}"
        ".shell{max-width:1120px;margin:0 auto;padding:28px 20px 72px;display:grid;grid-template-columns:220px minmax(0,1fr);gap:24px;align-items:start;}"
        ".shell.no-toc{grid-template-columns:minmax(0,840px);justify-content:center;}"
        ".toc{position:sticky;top:72px;background:var(--card);border:1px solid var(--border);border-radius:14px;padding:16px;max-height:calc(100vh - 96px);overflow:auto;}"
        ".toc-title{font-size:12px;font-weight:700;letter-spacing:.04em;color:var(--mute);margin-bottom:10px;text-transform:uppercase;}"
        ".toc nav{display:flex;flex-direction:column;gap:4px;}"
        ".toc a{font-size:13px;color:var(--dim);text-decoration:none;padding:4px 8px;border-radius:7px;line-height:1.45;}"
        ".toc a:hover{background:var(--soft);color:var(--accent);}"
        ".toc a.toc-l3{padding-left:18px;font-size:12px;color:var(--mute);}"
        "main{background:var(--card);padding:40px 44px;border-radius:16px;box-shadow:0 8px 30px rgba(15,23,42,.06);border:1px solid var(--border);min-width:0;}"
        "h1{font-size:26px;margin:0 0 14px;line-height:1.32;letter-spacing:-.015em;}"
        "h2{font-size:19px;margin:34px 0 14px;padding-bottom:8px;border-bottom:1px solid var(--border);scroll-margin-top:76px;}"
        "h3{font-size:16px;margin:22px 0 10px;scroll-margin-top:76px;}"
        "blockquote{margin:12px 0;padding:10px 15px;border-left:3px solid var(--accent);background:var(--accent-soft);color:var(--dim);border-radius:0 10px 10px 0;font-size:13.5px;}"
        "figure{margin:18px 0 10px;padding:10px;background:var(--soft);border:1px solid var(--border);border-radius:12px;}"
        "figure img{max-width:100%;height:auto;border-radius:8px;display:block;margin:0 auto;cursor:zoom-in;}"
        "figcaption{font-size:12px;color:var(--mute);text-align:center;margin-top:8px;}"
        "code{background:var(--soft);padding:2px 6px;border-radius:5px;font-size:.88em;font-family:'JetBrains Mono',Consolas,monospace;}"
        "pre{background:var(--soft);border:1px solid var(--border);padding:14px 16px;border-radius:10px;overflow-x:auto;}"
        "pre code{background:transparent;padding:0;}"
        "ul,ol{padding-left:22px;}li{margin:5px 0;}hr{border:none;border-top:1px solid var(--border);margin:24px 0;}"
        "a{color:var(--accent);text-decoration:none;}a:hover{text-decoration:underline;}"
        ".ts-pill{display:inline-flex;align-items:center;padding:1px 8px;border-radius:999px;background:var(--accent-soft);color:var(--accent);font-size:12px;font-family:'JetBrains Mono',Consolas,monospace;font-weight:600;text-decoration:none !important;}"
        ".ts-pill:hover{filter:brightness(1.08);}"
        "#lb{position:fixed;inset:0;background:rgba(8,10,16,.84);display:none;align-items:center;justify-content:center;padding:24px;z-index:200;cursor:zoom-out;backdrop-filter:blur(6px);}"
        "#lb.open{display:flex;}#lb img{max-width:95vw;max-height:92vh;border-radius:10px;box-shadow:0 20px 60px rgba(0,0,0,.5);}"
        "@media(max-width:860px){.shell{grid-template-columns:1fr;padding:16px 12px 48px;}.toc{position:static;max-height:none;}main{padding:24px 20px;}}"
        "@media print{.topbar,.toc,.prog,#lb{display:none !important;}.shell{display:block;padding:0;}main{box-shadow:none;border:none;padding:0;}}"
        "</style>\n</head>\n<body>"
        "<div class=\"prog\" id=\"prog\"></div>"
        f"<header class=\"topbar\"><div class=\"topbar-brand\">Knowledge Distiller · {safe_title}</div>"
        "<div class=\"topbar-actions\"><button class=\"tbtn\" onclick=\"document.documentElement.classList.toggle('dark')\">切换深/浅色</button>"
        "<button class=\"tbtn\" onclick=\"window.print()\">打印 / PDF</button></div></header>"
        f"<div class=\"shell{' no-toc' if not toc_html else ''}\">{toc_html}<main>\n"
        + "\n".join(body)
        + "\n</main></div>"
        "<div id=\"lb\" onclick=\"this.classList.remove('open')\"><img id=\"lb-img\" alt=\"\" /></div>"
        "<script>"
        "function openLb(el){var lb=document.getElementById('lb');document.getElementById('lb-img').src=el.src;lb.classList.add('open');}"
        "window.addEventListener('keydown',function(e){if(e.key==='Escape')document.getElementById('lb').classList.remove('open');});"
        "window.addEventListener('scroll',function(){var h=document.documentElement;var p=(h.scrollTop/(h.scrollHeight-h.clientHeight||1))*100;document.getElementById('prog').style.width=Math.min(100,Math.max(0,p))+'%';});"
        "</script></body>\n</html>\n"
    )
