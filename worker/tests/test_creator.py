"""UP 主投稿清单 + 批量蒸馏：解析、错误路径、批量任务闭环。"""
from __future__ import annotations

import json
import time

import pytest

from app.adapters.bilibili import BilibiliAdapter, BilibiliError, _parse_length
from app.adapters.http_client import FetchError


# ---------------- mid / 时长解析 ----------------
@pytest.mark.parametrize("text,expected", [
    ("https://space.bilibili.com/517327498", "517327498"),
    ("https://space.bilibili.com/517327498/video", "517327498"),
    ("https://space.bilibili.com/2/lists?sid=9", "2"),
    ("517327498", "517327498"),
    ("  517327498  ", "517327498"),
])
def test_extract_mid_ok(text, expected):
    assert BilibiliAdapter.extract_mid(text) == expected


@pytest.mark.parametrize("text", [
    "", "https://www.bilibili.com/video/BV1xx411c7mD",
    "https://example.com/123", "罗翔",
])
def test_extract_mid_rejects_non_space(text):
    with pytest.raises(BilibiliError) as e:
        BilibiliAdapter.extract_mid(text)
    assert e.value.code == "NO_MID"


@pytest.mark.parametrize("raw,expected", [
    ("12:34", 754), ("1:02:03", 3723), ("0:45", 45),
    (90, 90), (0, 0), (None, None), ("", None), ("abc", None),
])
def test_parse_length(raw, expected):
    assert _parse_length(raw) == expected


# ---------------- 投稿列表（mock 平台响应） ----------------
def _vlist(n, start=0):
    return [{
        "bvid": f"BV1test{i:04d}", "title": f"第 {i} 期视频", "author": "测试UP",
        "length": "10:00", "created": 1700000000 + i, "pic": "//i0.hdslb.com/x.jpg",
        "description": "简介", "play": 1000 + i,
    } for i in range(start, start + n)]


@pytest.fixture
def fake_platform(monkeypatch):
    """替换网络层：wbi keys / 访客 cookie / 投稿接口，并去掉真实 sleep。"""
    calls = {"pages": [], "cookie_hits": 0}

    monkeypatch.setattr(BilibiliAdapter, "_get_wbi_keys",
                        lambda self: ("imgkey" * 6, "subkey" * 6))
    monkeypatch.setattr(BilibiliAdapter, "_guest_cookie",
                        lambda self: (calls.__setitem__("cookie_hits", calls["cookie_hits"] + 1)
                                      or "buvid3=fake"))
    monkeypatch.setattr("app.adapters.bilibili.time.sleep", lambda *_a, **_k: None)

    def install(responses):
        """responses: 按调用顺序返回的 dict 或 Exception。"""
        seq = list(responses)

        def fake_fetch(url, headers=None, timeout=30.0):
            calls["pages"].append(url)
            item = seq.pop(0) if seq else {"code": 0, "data": {
                "page": {"count": 0}, "list": {"vlist": []}}}
            if isinstance(item, Exception):
                raise item
            return item

        monkeypatch.setattr("app.adapters.bilibili.fetch_json", fake_fetch)

    return install, calls


def _page(items, count):
    return {"code": 0, "data": {"page": {"count": count, "pn": 1, "ps": 50},
                                "list": {"vlist": items}}}


def test_list_uploads_single_page(fake_platform):
    install, calls = fake_platform
    install([_page(_vlist(3), 3)])
    r = BilibiliAdapter().list_uploads("https://space.bilibili.com/123", max_videos=50)
    assert r["mid"] == "123"
    assert r["total"] == 3
    assert len(r["items"]) == 3
    assert r["partial"] is False
    assert r["author"] == "测试UP"
    it = r["items"][0]
    assert it["url"] == "https://www.bilibili.com/video/BV1test0000"
    assert it["duration_ms"] == 600000
    assert it["cover_url"].startswith("https://")
    assert it["published_at"]


def test_list_uploads_respects_limit(fake_platform):
    install, _ = fake_platform
    install([_page(_vlist(50), 200)])
    r = BilibiliAdapter().list_uploads("123", max_videos=5)
    assert len(r["items"]) == 5
    assert r["total"] == 200


def test_list_uploads_min_duration_filters(fake_platform):
    install, _ = fake_platform
    items = _vlist(2)
    items[0]["length"] = "0:30"     # 30s，应被过滤
    items[1]["length"] = "20:00"    # 1200s，保留
    install([_page(items, 2)])
    r = BilibiliAdapter().list_uploads("123", min_duration_s=60)
    assert len(r["items"]) == 1
    assert r["items"][0]["duration_ms"] == 1200000


def test_list_uploads_blocked_reports_real_reason(fake_platform):
    install, calls = fake_platform
    install([{"code": -352, "message": "风控校验失败"}] * 3)
    with pytest.raises(BilibiliError) as e:
        BilibiliAdapter().list_uploads("123")
    assert e.value.code == "UPLOADS_BLOCKED"
    assert "-352" in e.value.message
    assert "Cookie" in e.value.message      # 给出可操作替代路径
    assert len(calls["pages"]) == 3         # 退避重试 3 次后放弃


def test_list_uploads_http_412_is_reported(fake_platform):
    install, _ = fake_platform
    install([FetchError("HTTP 412: x", 412)] * 3)
    with pytest.raises(BilibiliError) as e:
        BilibiliAdapter().list_uploads("123")
    assert e.value.code == "UPLOADS_BLOCKED"
    assert "412" in e.value.message


def test_list_uploads_partial_when_later_page_blocked(fake_platform):
    install, _ = fake_platform
    install([_page(_vlist(50), 200), {"code": -352, "message": "风控"}] * 1
            + [{"code": -352, "message": "风控"}] * 3)
    r = BilibiliAdapter().list_uploads("123", max_videos=100)
    assert len(r["items"]) == 50
    assert r["partial"] is True
    assert r["blocked_reason"]


def test_user_cookie_preferred_over_guest(fake_platform):
    install, calls = fake_platform
    install([_page(_vlist(1), 1)])
    BilibiliAdapter(cookie="SESSDATA=mine").list_uploads("123")
    assert calls["cookie_hits"] == 0


# ---------------- resolve_collection：主页不再要求 BV 号 ----------------
def test_resolve_collection_space_home_uses_uploads(fake_platform):
    install, _ = fake_platform
    install([_page(_vlist(2), 2)])
    items = BilibiliAdapter().resolve_collection("https://space.bilibili.com/123")
    assert len(items) == 2
    assert items[0]["url"].startswith("https://www.bilibili.com/video/BV")


# ---------------- API ----------------
def test_api_creator_uploads_requires_target(client):
    with pytest.raises(AssertionError) as e:
        client.post("/api/creator/uploads", {})
    assert "NO_CREATOR" in str(e.value)


def test_api_creator_uploads_marks_collected(client, ctx, monkeypatch):
    sid = ctx.repo.create_source({
        "source_type": "video", "platform": "bilibili", "title": "已采集视频",
        "original_url": "https://www.bilibili.com/video/BV1test0000",
        "canonical_url": "https://www.bilibili.com/video/BV1test0000",
        "status": "parsed",
    })
    monkeypatch.setattr(BilibiliAdapter, "list_uploads",
                        lambda self, *a, **k: {
                            "mid": "123", "author": "测试UP", "total": 2, "partial": False,
                            "blocked_reason": None, "space_url": "https://space.bilibili.com/123",
                            "items": [
                                {"url": "https://www.bilibili.com/video/BV1test0000", "title": "已采集视频"},
                                {"url": "https://www.bilibili.com/video/BV1test0001", "title": "新视频"},
                            ]})
    r = client.post("/api/creator/uploads", {"url": "https://space.bilibili.com/123"})
    assert r["total"] == 2
    assert r["items"][0]["collected"] is True
    assert r["items"][0]["source_id"] == sid
    assert r["items"][1]["collected"] is False
    assert r["items"][1]["source_id"] is None


def test_api_batch_requires_urls(client):
    with pytest.raises(AssertionError) as e:
        client.post("/api/creator/batch-distill", {"urls": []})
    assert "NO_VIDEO" in str(e.value)


def test_api_batch_rejects_bad_outputs(client):
    with pytest.raises(AssertionError) as e:
        client.post("/api/creator/batch-distill",
                    {"urls": ["https://www.bilibili.com/video/BV1x"], "outputs": ["nope"]})
    assert "NO_OUTPUT" in str(e.value)


# ---------------- 批量任务闭环 ----------------
def _wait_job(ctx, jid, timeout=25):
    deadline = time.time() + timeout
    while time.time() < deadline:
        j = ctx.repo.job_json(jid)
        if j["status"] in ("completed", "failed", "cancelled"):
            return j
        time.sleep(0.05)
    raise AssertionError("任务超时未结束")


def test_batch_distill_end_to_end(ctx, monkeypatch, sample_segments):
    """两条视频：一条能取到字幕，一条无字幕；验证成功与失败都被如实记录。"""
    good = "https://www.bilibili.com/video/BV1good00001"
    bad = "https://www.bilibili.com/video/BV1bad000001"

    def fake_preview(self, url):
        return {"title": f"标题-{url[-4:]}", "platform": "bilibili", "source_type": "video",
                "canonical_url": url, "duration_ms": 60000, "author": "测试UP",
                "description": "", "cover_url": None, "published_at": None,
                "extra": {"bvid": url.rsplit("/", 1)[-1], "cid": 1}, "capabilities": {}}

    monkeypatch.setattr("app.services.parse.ParseService.preview_url", fake_preview)

    def fake_parse(self, source_id, *, options=None):
        row = self.repo.get_source(source_id)
        if "bad" in (row["original_url"] or ""):
            self.repo.update_source(source_id, {"status": "parse_failed",
                                                "parse_error": "NO_SUBTITLE: 无字幕"})
            from app.services.parse import ParseError
            raise ParseError("NO_SUBTITLE", "无字幕")
        self.repo.replace_segments(source_id, sample_segments)
        self.repo.update_source(source_id, {"status": "parsed"})
        return {"segments": len(sample_segments)}

    monkeypatch.setattr("app.services.parse.ParseService.parse_source", fake_parse)

    jid = ctx.enqueue_creator_batch([good, bad], ["summary", "transcript", "deep_dive"],
                                    topic="测试UP 专题", synthesize=True)
    job = _wait_job(ctx, jid)
    assert job["status"] == "completed", job["error_message"]
    docs = ctx.repo.list_documents()
    types = {d["document_type"] for d in docs}
    assert {"summary", "transcript", "deep_dive"} <= types
    # 只有 1 条成功，不足 2 条 → 不做综合蒸馏
    assert "synthesis" not in types
    assert "1/2" in (job["progress_note"] or "")


def test_batch_all_failed_is_reported_as_failure(ctx, monkeypatch):
    def boom(self, url, *, fetch_now=True):
        raise RuntimeError("平台不可用")

    monkeypatch.setattr("app.services.parse.ParseService.create_source_from_url", boom)
    jid = ctx.enqueue_creator_batch(["https://www.bilibili.com/video/BV1a"], ["summary"])
    job = _wait_job(ctx, jid)
    assert job["status"] == "failed"
    assert "平台不可用" in (job["error_message"] or "")
    # 全部失败也要保留逐条明细，便于任务中心展示
    detail = json.loads(job["audience"])
    assert detail["succeeded"] == 0
    assert len(detail["failed"]) == 1
    assert "平台不可用" in detail["failed"][0]["error"]


def test_batch_synthesis_when_two_succeed(ctx, monkeypatch, sample_segments):
    urls = [f"https://www.bilibili.com/video/BV1ok{i:07d}" for i in range(2)]

    def fake_preview(self, url):
        return {"title": f"视频{url[-3:]}", "platform": "bilibili", "source_type": "video",
                "canonical_url": url, "duration_ms": 60000, "author": "UP",
                "description": "", "cover_url": None, "published_at": None,
                "extra": {"bvid": "b", "cid": 1}, "capabilities": {}}

    def fake_parse(self, source_id, *, options=None):
        self.repo.replace_segments(source_id, sample_segments)
        self.repo.update_source(source_id, {"status": "parsed"})
        return {"segments": len(sample_segments)}

    monkeypatch.setattr("app.services.parse.ParseService.preview_url", fake_preview)
    monkeypatch.setattr("app.services.parse.ParseService.parse_source", fake_parse)
    jid = ctx.enqueue_creator_batch(urls, ["summary"], topic="UP 专题", synthesize=True)
    job = _wait_job(ctx, jid)
    assert job["status"] == "completed", job["error_message"]
    assert any(d["document_type"] == "synthesis" for d in ctx.repo.list_documents())


def test_stats_recent_sources_have_segment_count(client, ctx, sample_segments):
    sid = ctx.parse.create_source_from_text("计数测试", "第一段内容。" * 5)
    s = client.get("/api/stats")
    row = next(r for r in s["recent_sources"] if r["id"] == sid)
    assert row["segment_count"] == ctx.repo.segment_count(sid)
