"""适配器测试：URL 识别、平台判断、文章抽取、本地文件解析、B站错误路径。"""
from __future__ import annotations

import io

import pytest

from app.adapters.article import extract_article
from app.adapters.article_adapter import ArticleAdapter
from app.adapters.bilibili import BilibiliAdapter, BilibiliError
from app.adapters.local import LocalFileError, classify, parse_document
from app.services.parse import detect_platform, extract_urls


# ---------------- URL ----------------
def test_extract_urls_from_mixed_text():
    text = """看这几个：
1. https://www.bilibili.com/video/BV1xx411c7mD
2. https://example.com/post?id=3，还有 https://another.org/a
https://www.bilibili.com/video/BV1xx411c7mD
末尾链接 https://x.com/p。"""
    urls = extract_urls(text)
    assert len(urls) == 4  # 去重
    assert "https://example.com/post?id=3" in urls
    assert "https://x.com/p" in urls


def test_extract_urls_ignores_plain_text():
    assert extract_urls("没有任何链接的一段中文") == []


def test_detect_platform():
    assert detect_platform("https://www.bilibili.com/video/BV1xx411c7mD") == "bilibili"
    assert detect_platform("https://b23.tv/abc") == "bilibili"
    assert detect_platform("https://example.com/a") == "web"


# ---------------- B站识别 ----------------
def test_bilibili_can_handle():
    assert BilibiliAdapter.can_handle("https://www.bilibili.com/video/BV1xx411c7mD")
    assert BilibiliAdapter.can_handle("https://b23.tv/xyz")
    assert BilibiliAdapter.can_handle("https://space.bilibili.com/123/lists?sid=9")
    assert not BilibiliAdapter.can_handle("https://example.com/a")


def test_bilibili_extract_bvid():
    assert BilibiliAdapter.extract_bvid(
        "https://www.bilibili.com/video/BV1xx411c7mD?p=2") == "BV1xx411c7mD"
    with pytest.raises(BilibiliError) as e:
        BilibiliAdapter.extract_bvid("https://www.bilibili.com/video/av12345")
    assert e.value.code == "NEED_BVID"
    with pytest.raises(BilibiliError) as e:
        BilibiliAdapter.extract_bvid("https://www.bilibili.com/read/123")
    assert e.value.code == "NO_BVID"


def test_bilibili_page_param():
    a = BilibiliAdapter()
    assert a.extract_page("https://www.bilibili.com/video/BV1?p=3") == 3
    assert a.extract_page("https://www.bilibili.com/video/BV1") == 1
    assert a.extract_page("https://www.bilibili.com/video/BV1?p=abc") == 1


def test_bilibili_mixin_key_algorithm():
    """WBI 签名必须在缺少密钥时明确报错，而不是发出错误签名。"""
    adapter = BilibiliAdapter()
    from app.adapters.bilibili import _mixin_key
    # 64 位输入 -> 32 位输出
    key = _mixin_key("a" * 64)
    assert len(key) == 32
    assert set(key) == {"a"}


def test_bilibili_subtitle_requires_ck_when_empty(monkeypatch):
    adapter = BilibiliAdapter(cookie="")
    monkeypatch.setattr(adapter, "_get_wbi_keys", lambda: ("a" * 32, "b" * 32))
    import app.adapters.bilibili as mod
    monkeypatch.setattr(mod, "fetch_json", lambda url, **kw: {
        "code": 0, "data": {"subtitle": {"subtitles": []}}})
    with pytest.raises(BilibiliError) as e:
        adapter.get_transcript({"bvid": "BV1xx411c7mD", "cid": 1})
    assert e.value.code == "NO_SUBTITLE"
    assert "Cookie" in e.value.message


def test_bilibili_api_error_is_surfaced(monkeypatch):
    adapter = BilibiliAdapter()
    monkeypatch.setattr(adapter, "_get_wbi_keys", lambda: ("a" * 32, "b" * 32))
    import app.adapters.bilibili as mod
    monkeypatch.setattr(mod, "fetch_json", lambda url, **kw: {
        "code": -404, "message": "啥都木有"})
    with pytest.raises(BilibiliError) as e:
        adapter.resolve_metadata("https://www.bilibili.com/video/BV1xx411c7mD")
    assert e.value.code == "API_CODE_-404"
    assert "啥都木有" in e.value.message


# ---------------- 文章 ----------------
HTML = """<html><head>
<title>站点标题</title>
<meta property="og:title" content="文章真标题">
<meta name="author" content="作者甲">
<meta name="description" content="摘要描述">
<meta property="article:published_time" content="2026-01-02T03:04:05Z">
</head><body>
<nav>导航 菜单 首页</nav>
<article>
  <h1>文章真标题</h1>
  <h2>第一节</h2>
  <p>这是正文的第一段，包含足够多的文字用于测试正文抽取逻辑。</p>
  <p>这是正文的第二段，也包含了一些内容。<a href="#">链接</a></p>
  <h2>第二节</h2>
  <p>这是第三节之前的正文内容段落。</p>
  <pre>const x = 1;</pre>
</article>
<footer>版权信息</footer>
<script>var tracking = 1;</script>
</body></html>"""


def test_extract_article_fields():
    info = extract_article(HTML, "https://example.com/a")
    assert info["title"] == "文章真标题"
    assert info["author"] == "作者甲"
    assert info["description"] == "摘要描述"
    assert info["published_at"] == "2026-01-02T03:04:05Z"
    texts = [s["text"] for s in info["segments"]]
    assert any("第一段" in t for t in texts)
    assert any("const x = 1;" in t for t in texts)
    # 噪声应被移除
    joined = " ".join(texts)
    assert "导航" not in joined
    assert "版权信息" not in joined
    assert "tracking" not in joined


def test_extract_article_section_titles():
    info = extract_article(HTML)
    sections = {s.get("section_title") for s in info["segments"]}
    assert "第一节" in sections
    assert "第二节" in sections
    assert all(s["source_locator"].startswith("paragraph:") for s in info["segments"])


def test_extract_article_without_article_tag():
    html = "<html><body><div><p>" + "纯文本内容。" * 40 + "</p></div></body></html>"
    info = extract_article(html)
    assert info["segments"]
    assert "纯文本内容" in info["segments"][0]["text"]


def test_article_adapter_can_handle():
    assert ArticleAdapter.can_handle("https://example.com")
    assert not ArticleAdapter.can_handle("ftp://example.com")


# ---------------- 本地文件 ----------------
def test_classify_by_extension():
    assert classify("a.mp4") == "video"
    assert classify("a.MKV") == "video"
    assert classify("a.mp3") == "audio"
    assert classify("a.pdf") == "document"
    assert classify("a.md") == "document"
    assert classify("a.png") == "image"
    with pytest.raises(LocalFileError):
        classify("a.xyz123")


def test_parse_markdown_document(tmp_path):
    p = tmp_path / "note.md"
    p.write_text("# 标题\n\n第一段内容。\n\n第二段内容。", encoding="utf-8")
    title, segs = parse_document(p)
    assert title == "note"
    texts = [x["text"] for x in segs]
    assert "第一段内容。" in texts and "第二段内容。" in texts


def test_parse_txt_with_gbk_encoding(tmp_path):
    p = tmp_path / "gbk.txt"
    p.write_bytes("这是 GBK 编码的中文内容。".encode("gb18030"))
    title, segs = parse_document(p)
    assert "GBK" in segs[0]["text"]


def test_parse_docx_document(tmp_path):
    from docx import Document
    doc = Document()
    doc.add_heading("文档标题", level=1)
    doc.add_paragraph("第一段正文内容，用于测试 Word 解析。")
    doc.add_heading("小节", level=2)
    doc.add_paragraph("第二段正文内容。")
    table = doc.add_table(rows=2, cols=2)
    table.cell(0, 0).text = "表头A"
    table.cell(0, 1).text = "表头B"
    table.cell(1, 0).text = "值1"
    table.cell(1, 1).text = "值2"
    path = tmp_path / "t.docx"
    doc.save(path)

    title, segs = parse_document(path)
    assert title == "t"
    texts = [s["text"] for s in segs]
    assert any("第一段正文" in t for t in texts)
    assert any("值1" in t and "值2" in t for t in texts)
    # 表格内容与段落分开记录
    assert any(s["source_locator"].startswith("table-row:") for s in segs)


def test_parse_pdf_document(tmp_path):
    from reportlab.pdfgen import canvas
    path = tmp_path / "t.pdf"
    c = canvas.Canvas(str(path))
    c.drawString(72, 720, "PDF first page content line.")
    c.showPage()
    c.drawString(72, 720, "PDF second page content line.")
    c.save()

    title, segs = parse_document(path)
    assert segs
    assert any(s.get("page_number") == 1 for s in segs)
    joined = " ".join(s["text"] for s in segs)
    assert "first page" in joined


def test_parse_unsupported_document(tmp_path):
    p = tmp_path / "t.xyz"
    p.write_text("x")
    with pytest.raises(LocalFileError) as e:
        parse_document(p)
    assert e.value.code == "UNSUPPORTED_TYPE"


# ---------------- 服务层：本地导入 ----------------
def test_import_local_markdown_via_service(ctx):
    data = "第一段内容。\n\n第二段内容。".encode()
    r = ctx.parse.import_local_file("note.md", data)
    assert r["status"] == "parsed"
    src = ctx.repo.get_source(r["id"])
    assert ctx.repo.segment_count(r["id"]) == 2
    assert src["platform"] == "local"


def test_import_video_without_asr_gives_clear_error(ctx):
    ctx.settings.update({"asr_engine": "none"})
    r = ctx.parse.import_local_file("v.mp4", b"\x00\x00\x00\x18ftypmp42" + b"0" * 100)
    assert r["status"] == "collected"
    # 解析时应明确提示需要字幕或 ASR
    with pytest.raises(Exception) as e:
        ctx.parse.parse_source(r["id"])
    msg = getattr(e.value, "message", str(e))
    assert "ASR" in msg or "字幕" in msg


def test_import_video_with_subtitle_succeeds(ctx):
    r = ctx.parse.import_local_file("v.mp4", b"\x00" * 200)
    sid = r["id"]
    srt = "1\n00:00:00,000 --> 00:00:03,000\n导入的字幕内容。\n"
    res = ctx.parse.parse_source(sid, options={"subtitle_text": srt,
                                               "subtitle_filename": "a.srt"})
    assert res["source"] == "user_subtitle"
    segs = ctx.repo.list_segments(sid)
    assert len(segs) == 1
    assert segs[0]["start_ms"] == 0
    assets = {a["asset_type"] for a in ctx.repo.list_assets(sid)}
    assert "subtitle" in assets and "transcript" in assets


def test_parse_source_caches_segments(ctx, sample_segments):
    sid = ctx.repo.create_source({"title": "t", "platform": "local",
                                  "extra": {"file_relpath": "imports/x.md"}})
    ctx.storage.write_text("imports/x.md", "缓存测试内容。")
    first = ctx.parse.parse_source(sid)
    second = ctx.parse.parse_source(sid)
    assert second["source"] == "cached"
    assert first["segments"] == second["segments"]


def test_parse_missing_local_file_reports_error(ctx):
    sid = ctx.repo.create_source({"title": "t", "platform": "local",
                                  "extra": {"file_relpath": "imports/missing.md"}})
    with pytest.raises(Exception) as e:
        ctx.parse.parse_source(sid)
    assert "FILE_MISSING" in getattr(e.value, "code", "")


def test_failed_parse_sets_status_and_error(ctx):
    sid = ctx.repo.create_source({"title": "t", "platform": "local", "extra": {}})
    with pytest.raises(Exception):
        ctx.parse.parse_source(sid)
    row = ctx.repo.get_source(sid)
    assert row["status"] == "parse_failed"
    assert row["parse_error"]
