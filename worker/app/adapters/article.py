"""轻量 HTML 正文抽取（BeautifulSoup + lxml）。

策略：
1. 移除 script/style/noscript/nav/footer/aside/form 等噪声（避开 body/main/article 外层容器）；
2. 优先取 <article> / <main> / role=main 区域，其次按文本密度取最佳块；
3. 段落切分保留 heading 结构，输出 section_title + source_locator（段落序号）。
"""
from __future__ import annotations

import re
from typing import Any

from bs4 import BeautifulSoup  # type: ignore

_NOISE_TOKEN_RE = re.compile(
    r"^(nav|navbar|topbar|menu|footer|sidebar|sidenav|comment|comments|related|advert|ads|promo|cookie-banner)(-|_|$)",
    re.I,
)


def _is_noise_attr(tag) -> bool:
    if tag.name in ("html", "body", "main", "article"):
        return False
    tokens: list[str] = []
    cls = tag.get("class")
    if isinstance(cls, list):
        tokens.extend(str(c) for c in cls)
    elif isinstance(cls, str):
        tokens.extend(cls.split())
    tid = tag.get("id")
    if isinstance(tid, str):
        tokens.append(tid)
    return any(_NOISE_TOKEN_RE.match(t.strip()) for t in tokens if t.strip())


def extract_article(html: str, url: str | None = None) -> dict[str, Any]:
    soup = BeautifulSoup(html, "lxml")

    title = ""
    if soup.title and soup.title.string:
        title = soup.title.string.strip()
    # og:title 优先
    og = soup.find("meta", property="og:title")
    if og and og.get("content"):
        title = og["content"].strip()
    h1 = soup.find("h1")
    if h1 and h1.get_text(strip=True):
        title = h1.get_text(strip=True)

    author = None
    byline = soup.find("meta", attrs={"name": "author"}) or soup.find("meta", property="article:author")
    if byline and byline.get("content"):
        author = byline["content"].strip()

    description = None
    desc = soup.find("meta", attrs={"name": "description"})
    if desc and desc.get("content"):
        description = desc["content"].strip()

    published_at = None
    for meta in soup.find_all("meta"):
        prop = meta.get("property") or meta.get("name") or ""
        if prop.lower() in ("article:published_time", "publishdate", "pubdate", "date"):
            if meta.get("content"):
                published_at = meta["content"].strip()
                break

    # 清理噪声
    for tag in soup(["script", "style", "noscript", "iframe", "svg", "form", "button"]):
        tag.decompose()
    for sel in ("nav", "footer", "aside", "header"):
        for tag in soup.find_all(sel):
            if tag.name == sel and not tag.find(["article", "main"]):
                tag.decompose()
    for tag in list(soup.find_all(True)):
        if getattr(tag, "attrs", None) and _is_noise_attr(tag) and not tag.find(["article", "main"]):
            tag.decompose()

    # 选择正文容器
    container = (
        soup.find("article")
        or soup.find("main")
        or soup.find(attrs={"role": "main"})
        or _best_text_block(soup)
        or soup.body
        or soup
    )

    segments: list[dict[str, Any]] = []
    seq = 0
    section_title = None
    for el in container.find_all(["h1", "h2", "h3", "h4", "p", "li", "blockquote", "pre"], recursive=True):
        if el.find_parent(["p", "li", "blockquote", "pre"]):
            continue  # 避免嵌套重复
        text = el.get_text(" ", strip=True)
        if not text:
            continue
        if el.name in ("h1", "h2", "h3", "h4"):
            section_title = text
            continue
        if len(text) < 2:
            continue
        seq += 1
        segments.append({
            "sequence": seq,
            "start_ms": None,
            "end_ms": None,
            "text": text,
            "section_title": section_title,
            "source_locator": f"paragraph:{seq}",
        })

    if not segments:
        text = container.get_text("\n", strip=True)
        for i, para in enumerate([p.strip() for p in text.split("\n") if p.strip()], 1):
            segments.append({"sequence": i, "start_ms": None, "end_ms": None,
                             "text": para, "source_locator": f"paragraph:{i}"})

    return {
        "title": title,
        "author": author,
        "description": description,
        "published_at": published_at,
        "segments": segments,
        "word_count": sum(len(s["text"]) for s in segments),
    }


def _best_text_block(soup: BeautifulSoup):
    """文本密度启发式：选出纯文本最长的候选容器。"""
    best, best_len = None, 0
    for tag in soup.find_all(["div", "section"]):
        # 跳过包含大量链接的块（导航/列表页）
        text = tag.get_text(" ", strip=True)
        if len(text) < 200:
            continue
        link_text = sum(len(a.get_text()) for a in tag.find_all("a"))
        score = len(text) - link_text * 0.8
        if score > best_len:
            best, best_len = tag, score
    return best


def html_to_text(html: str) -> str:
    return BeautifulSoup(html, "lxml").get_text(" ", strip=True)
