"""文章适配器（Web 正文抽取）。"""
from __future__ import annotations

import re
import urllib.parse

from .article import extract_article
from .http_client import FetchError, fetch_text


class ArticleAdapter:
    platform = "web"
    source_type = "article"

    @staticmethod
    def can_handle(url: str) -> bool:
        low = url.lower()
        return low.startswith("http://") or low.startswith("https://")

    @staticmethod
    def capabilities() -> dict:
        return {"metadata": True, "collection": False, "subtitle": False,
                "audio": False, "video": False, "requires_login": False, "notes": ""}

    def resolve_metadata(self, url: str) -> dict:
        try:
            html = fetch_text(url)
        except FetchError as e:
            raise ArticleError("FETCH_FAILED", f"抓取网页失败：{e}") from e
        info = extract_article(html, url)
        if not info["segments"]:
            raise ArticleError(
                "EMPTY_CONTENT",
                "页面未提取到正文（可能是需要登录、动态渲染或反爬保护）。"
                "可改用「导入本地文件」方式添加。",
            )
        return {
            "title": info["title"] or urllib.parse.urlparse(url).netloc,
            "author": info["author"],
            "description": info["description"],
            "published_at": info["published_at"],
            "canonical_url": url,
            "segments": info["segments"],
            "word_count": info["word_count"],
            "extra": {"word_count": info["word_count"]},
        }

    def get_body(self, url: str) -> dict:
        return self.resolve_metadata(url)


class ArticleError(Exception):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
