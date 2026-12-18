"""升级回归测试：安全、CORS、SSRF、Range、设置脱敏、中文 FTS5、JSON 修复重试、Map-Reduce、暂停恢复。"""
from __future__ import annotations

import json
import threading
import time
import urllib.error
import urllib.request

import httpx
import pytest

from app.adapters.http_client import FetchError, validate_public_url
from app.llm import LLMError, OpenAICompatibleProvider
from app.routes import build_app
from app.taskqueue import TaskQueue


def test_ssrf_blocks_private_and_loopback_urls(monkeypatch):
    import socket
    for bad in (
        "http://127.0.0.1:8765/api/health",
        "http://localhost:5183/",
        "http://169.254.169.254/latest/meta-data/",
        "http://10.0.0.1/admin",
        "http://192.168.1.1/",
        "http://198.18.0.1/",
        "file:///C:/Windows/win.ini",
    ):
        with pytest.raises(FetchError):
            validate_public_url(bad)

    # 域名通过 TUN 代理 Fake-IP 解析到 198.18.0.x 时应放行
    monkeypatch.setattr(
        socket,
        "getaddrinfo",
        lambda host, port, type=None: [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("198.18.0.144", port))],
    )
    assert validate_public_url("https://api.bilibili.com/x/web-interface/nav") == "https://api.bilibili.com/x/web-interface/nav"


def test_storage_write_blocks_traversal(ctx):
    with pytest.raises(ValueError):
        ctx.storage.write_bytes("../database/evil.txt", b"boom")
    with pytest.raises(ValueError):
        ctx.storage.write_bytes("database/evil.sqlite", b"boom")


def test_settings_preserves_secret_on_masked_placeholder_and_allows_clear(client, ctx):
    client.post("/api/settings", {"llm_api_key": "sk-real-9876", "bilibili_cookie": "SESSDATA=abc123"})
    pub = client.get("/api/settings")
    assert pub["llm_api_key"].startswith("configured:")
    assert pub["bilibili_cookie"].startswith("configured:")

    # 回传脱敏占位串不应覆盖真实凭据
    client.post("/api/settings", {
        "llm_api_key": pub["llm_api_key"],
        "bilibili_cookie": pub["bilibili_cookie"],
        "llm_model": "gpt-4o",
    })
    assert ctx.settings.raw("llm_api_key") == "sk-real-9876"
    assert ctx.settings.raw("bilibili_cookie") == "SESSDATA=abc123"
    assert ctx.settings.raw("llm_model") == "gpt-4o"

    # 显式传空字符串可以清除凭据
    client.post("/api/settings", {"llm_api_key": ""})
    assert ctx.settings.raw("llm_api_key") == ""
    assert client.get("/api/settings")["llm_api_key"] == ""


def test_chinese_fts_searches_documents_and_escapes_xss(ctx, client):
    sid = client.post("/api/sources/text", {
        "title": "前端<img src=x onerror=alert(1)>优化",
        "text": "React 渲染性能优化的核心是减少不必要重排与缓存计算结果。" * 2,
    })["id"]
    res_distill = ctx.distill.distill_single(sid, ["summary"])
    assert res_distill["documents"]["summary"]

    # 3+ 字中文词走 FTS5 trigram
    hits3 = client.get("/api/search", q="性能优化")["items"]
    assert any(h["kind"] == "segment" for h in hits3)
    assert any(h["kind"] == "document" for h in hits3)

    # <3 字中文词走 LIKE 兜底
    hits2 = client.get("/api/search", q="优化")["items"]
    assert any(h["kind"] == "source" for h in hits2)

    # XSS 标签必须被 HTML 转义
    xss_hits = client.get("/api/search", q="<img")["items"]
    assert xss_hits
    for h in xss_hits:
        assert "<img" not in h["snippet"]
        assert "&lt;img" in h["snippet"]


def test_http_range_streaming_and_external_origin_blocked(ctx):
    app = build_app(ctx)
    server = app.serve("127.0.0.1", 0)
    port = server.server_address[1]
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{port}"
    try:
        ctx.storage.write_bytes("exports/range.bin", b"0123456789ABCDEF")
        req = urllib.request.Request(
            f"{base}/kd-file/exports/range.bin",
            headers={"Range": "bytes=2-5"},
        )
        with urllib.request.urlopen(req, timeout=5) as resp:
            assert resp.status == 206
            assert resp.headers.get("Content-Range") == "bytes 2-5/16"
            assert resp.read() == b"2345"

        # 外部网页直接读取或篡改设置必须被拦截
        evil = urllib.request.Request(
            f"{base}/api/settings",
            headers={"Origin": "https://attacker.com"},
        )
        with pytest.raises(urllib.error.HTTPError) as ei:
            urllib.request.urlopen(evil, timeout=5)
        assert ei.value.code == 403
    finally:
        server.shutdown()
        server.server_close()


def test_openai_provider_json_repair_retry(monkeypatch):
    calls: list[dict] = []

    class FakeClient:
        def __init__(self, *a, **kw):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def post(self, url, json=None, headers=None):
            calls.append(json)
            idx = len(calls)
            if idx == 1:
                body = {"choices": [{"message": {"content": "这里不是合法JSON {broken"}}]}
            else:
                body = {"choices": [{"message": {"content": '{"title":"修复成功","summary":"ok","sections":[]}'}}]}
            return httpx.Response(200, json=body)

    monkeypatch.setattr("app.llm.httpx.Client", FakeClient)
    prov = OpenAICompatibleProvider("https://api.example.com/v1", "sk-test", "gpt-test")
    out = prov.complete_json("sys", "usr")
    assert out["title"] == "修复成功"
    assert len(calls) == 2


def test_map_reduce_distill_calls_chunk_then_merge(ctx, monkeypatch):
    long_segments = [
        {"sequence": i, "start_ms": i * 1000, "end_ms": i * 1000 + 900, "text": f"片段{i}核心知识内容。" * 150}
        for i in range(1, 20)
    ]
    sid = ctx.repo.create_source({"title": "长视频", "platform": "local"})
    ctx.repo.replace_segments(sid, long_segments)
    ctx.repo.update_source(sid, {"status": "parsed"})
    real_seg_id = ctx.repo.list_segments(sid)[0]["id"]

    seen_tasks: list[str] = []

    class SpyProvider:
        name = "spy"
        model = "spy-1"

        def complete_json(self, system, user):
            payload = json.loads(user.split("<<<CONTENT>>>", 1)[-1])
            seen_tasks.append(payload.get("task"))
            if payload.get("task") == "chunk":
                return {
                    "section_guess": "章节A",
                    "summary": "局部摘要",
                    "claims": ["局部要点"],
                    "quoted_evidence": [{"segment_id": real_seg_id, "start_ms": 1000, "text": "证据"}],
                }
            return {
                "title": "长视频汇总",
                "summary": "全局摘要",
                "sections": [{"heading": "汇总章节", "content": "正文", "evidence": [{"segment_id": real_seg_id}]}],
                "quiz": [{"question": "如何理解核心知识？", "hint": "看片段1"}],
            }

    monkeypatch.setattr(ctx.llm, "provider", lambda: SpyProvider())
    res = ctx.distill.distill_single(sid, ["summary", "learning_guide"])
    assert seen_tasks.count("chunk") >= 2
    assert seen_tasks[-1] == "single"
    d = ctx.repo.get_document(res["documents"]["learning_guide"])
    assert "如何理解核心知识" in d["markdown_content"]
    assert d["version"] == 1

    # 重新蒸馏：版本号自增且不留重复文档
    res2 = ctx.distill.distill_single(sid, ["learning_guide"])
    d2 = ctx.repo.get_document(res2["documents"]["learning_guide"])
    assert d2["version"] == 2
    assert len(ctx.repo.list_documents(source_id=sid, document_type="learning_guide")) == 1


def test_taskqueue_pause_resume_and_no_duplicate_run(ctx):
    gate = threading.Event()
    runs = {"count": 0}
    step_hit = threading.Event()

    def pausable_job(job_id, on_stage, ev):
        runs["count"] += 1
        on_stage("step1", "阶段1")
        step_hit.set()
        gate.wait(5)
        on_stage("step2", "阶段2")

    ctx.queue.register("pausable", pausable_job)
    jid = ctx.repo.create_job(mode="single", job_type="pausable", input_source_ids=["x"])
    ctx.queue.enqueue(jid)
    assert step_hit.wait(5)

    assert ctx.queue.pause(jid) is True
    gate.set()
    deadline = time.time() + 5
    while time.time() < deadline:
        if ctx.repo.get_job(jid)["status"] == "paused":
            break
        time.sleep(0.02)
    assert ctx.repo.get_job(jid)["status"] == "paused"

    assert ctx.queue.resume(jid) is True
    deadline = time.time() + 5
    while time.time() < deadline:
        if ctx.repo.get_job(jid)["status"] == "completed":
            break
        time.sleep(0.02)
    assert ctx.repo.get_job(jid)["status"] == "completed"
    assert runs["count"] == 2

    # 已完成任务重复 enqueue 绝不再次执行
    ctx.queue.enqueue(jid)
    time.sleep(0.1)
    assert runs["count"] == 2


def test_batch_delete_and_update_collection(client):
    s1 = client.post("/api/sources/text", {"title": "S1", "text": "内容测试" * 20})["id"]
    s2 = client.post("/api/sources/text", {"title": "S2", "text": "内容测试" * 20})["id"]
    cid = client.post("/api/collections", {"name": "旧专题", "source_ids": [s1]})["id"]
    assert client.patch(f"/api/collections/{cid}", {"name": "新专题", "source_ids": [s1, s2]})["ok"] is True
    col = [c for c in client.get("/api/collections")["items"] if c["id"] == cid][0]
    assert col["name"] == "新专题"
    assert col["source_ids"] == [s1, s2]

    r = client.post("/api/sources/batch-delete", {"source_ids": [s1, s2], "delete_files": False})
    assert r["deleted"] == 2
    assert client.get("/api/sources")["total"] == 0


def test_resolve_ffmpeg_finds_binary():
    from app.adapters.media import resolve_ffmpeg
    ff = resolve_ffmpeg("ffmpeg")
    assert ff is not None


def test_bilibili_qr_login_saves_cookie_securely(client, ctx, monkeypatch):
    from app.adapters.bilibili import BilibiliAdapter
    monkeypatch.setattr(
        BilibiliAdapter,
        "qr_generate",
        staticmethod(lambda: {"qrcode_key": "k123", "url": "https://passport.bilibili.com/h5-app/passport/login/scan?key=k123", "qr_image": "data:image/png;base64,AA=="}),
    )
    monkeypatch.setattr(
        BilibiliAdapter,
        "qr_poll",
        staticmethod(lambda key: {"status": "confirmed", "cookie": "SESSDATA=qr_secret_9999; bili_jct=abc", "message": "登录成功"}),
    )
    start = client.post("/api/bilibili/qr/start", {})
    assert start["qrcode_key"] == "k123"
    poll = client.get("/api/bilibili/qr/poll", qrcode_key="k123")
    assert poll["status"] == "confirmed"
    assert "qr_secret" not in poll["bilibili_cookie"]
    assert poll["bilibili_cookie"].endswith("=abc")
    assert ctx.settings.raw("bilibili_cookie") == "SESSDATA=qr_secret_9999; bili_jct=abc"


def test_cloud_asr_transcribe_and_bilibili_fallback(client, ctx, monkeypatch, tmp_path):
    from app.adapters.bilibili import BilibiliAdapter, BilibiliError
    # 配置云端 ASR（复用大模型 Key）
    client.post("/api/settings", {
        "llm_api_base": "https://api.example.com/v1",
        "llm_api_key": "sk-shared-key",
        "asr_engine": "openai_compatible",
        "asr_model": "FunAudioLLM/SenseVoiceSmall",
    })

    # 模拟下载音频与视频文件（用真实 ffmpeg 生成 0.2s 静音测试媒体）
    def fake_download(url, out_dir, *, filename_stem, mode="audio", cookie="", ffmpeg_bin=None):
        import subprocess
        from app.adapters.media import resolve_ffmpeg
        out_dir.mkdir(parents=True, exist_ok=True)
        ext = "mp4" if mode == "video" else "mp3"
        p = out_dir / f"{filename_stem}.{ext}"
        ff = resolve_ffmpeg(ffmpeg_bin or "ffmpeg")
        if ff:
            if mode == "video":
                subprocess.run([
                    ff, "-hide_banner", "-loglevel", "error", "-y",
                    "-f", "lavfi", "-i", "color=c=black:s=64x64:d=0.2",
                    "-f", "lavfi", "-i", "anullsrc=r=16000:cl=mono",
                    "-t", "0.2", "-c:v", "mpeg4", "-c:a", "aac", str(p),
                ], check=True)
            else:
                subprocess.run([
                    ff, "-hide_banner", "-loglevel", "error", "-y",
                    "-f", "lavfi", "-i", "anullsrc=r=16000:cl=mono",
                    "-t", "0.2", str(p),
                ], check=True)
        else:
            p.write_bytes(b"FAKE_MEDIA_BYTES")
        return {"path": p, "size_bytes": p.stat().st_size, "title": "测试", "duration_ms": 10000, "checksum": "abc123"}

    monkeypatch.setattr("app.services.parse.download_media", fake_download)
    monkeypatch.setattr("app.services.parse.ParseService._extract_keyframes", lambda self, sid, vp: None)

    # 模拟 B站无字幕
    monkeypatch.setattr(BilibiliAdapter, "resolve_metadata", lambda self, u: {
        "title": "无字幕测试视频", "author": "UP", "description": "", "cover_url": None,
        "duration_ms": 10000, "published_at": None, "canonical_url": u,
        "extra": {"bvid": "BV1test0001", "cid": 123},
    })
    monkeypatch.setattr(
        BilibiliAdapter,
        "get_transcript",
        lambda self, extra: (_ for _ in ()).throw(BilibiliError("NO_SUBTITLE", "no sub")),
    )

    # 模拟云端 ASR 返回 SenseVoice JSON（fallback to plain text -> split with timestamps）
    class FakeAsrClient:
        def __init__(self, *a, **kw):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def post(self, url, headers=None, data=None, files=None):
            assert url == "https://api.example.com/v1/audio/transcriptions"
            assert headers["Authorization"] == "Bearer sk-shared-key"
            if data.get("response_format") == "verbose_json":
                return httpx.Response(400, text="unsupported response_format")
            return httpx.Response(200, json={"text": "第一句话讲解原理。第二句话演示操作。"})

    monkeypatch.setattr("app.services.asr.httpx.Client", FakeAsrClient)

    sid = ctx.parse.create_source_from_url("https://www.bilibili.com/video/BV1test0001", fetch_now=True)["id"]
    res = client.post(f"/api/sources/{sid}/parse", {"download_video": True})
    assert res["ok"] is True
    assert res["source"] == "asr"
    assert res["downloaded_video"] is True

    src = client.get(f"/api/sources/{sid}")
    assert src["status"] == "parsed"
    assert len(src["segments"]) == 2
    assert src["extra"].get("file_relpath", "").endswith(".mp4")
    assert any(a["asset_type"] == "original_video" for a in src["assets"])
    assert any(a["asset_type"] == "transcript" and a["origin"] == "asr" for a in src["assets"])


def test_local_nlp_extracts_concepts_topics_and_synthesis(ctx):
    from app.local_nlp import distill_single_local, synthesize_local

    segs = [
        {"id": "seg_1", "sequence": 1, "start_ms": 0, "end_ms": 4000,
         "text": "MCP 是 Model Context Protocol 的缩写，核心是让大模型安全调用本地软件工具。"},
        {"id": "seg_2", "sequence": 2, "start_ms": 4000, "end_ms": 8000,
         "text": "通过标准协议，AI Agent 可以读写文件、查询数据库并执行工作流。"},
        {"id": "seg_3", "sequence": 3, "start_ms": 8000, "end_ms": 12000,
         "text": "不过需要注意权限边界和沙箱隔离，避免误删重要数据。"},
        {"id": "seg_4", "sequence": 4, "start_ms": 12000, "end_ms": 16000,
         "text": "建议先用只读工具测试，再逐步开放写操作和自动化任务。"},
    ]
    single = distill_single_local("MCP 实战指南", segs)
    assert single["concepts"], "应提取出核心术语"
    assert len(single["sections"]) >= 2
    assert single["limitations"], "应识别出注意事项/局限"
    assert single["quiz"], "应生成带提示的自测题"

    syn = synthesize_local("AI Agent 协议对比", [
        {"source_id": "s1", "title": "文章A", "text": "MCP 核心是标准化工具接入。不过配置复杂度略高，建议配合沙箱使用。"},
        {"source_id": "s2", "title": "视频B", "text": "MCP 核心是标准化工具接入。相比传统插件，安全审计更容易落地。"},
    ])
    assert syn["common_conclusions"], "应识别跨来源共识"
    assert len(syn["unique_contributions"]) == 2
    assert ctx.settings.raw("asr_engine") == "faster_whisper"


def test_local_whisper_decodes_via_ffmpeg_bypassing_pyav(ctx, tmp_path, monkeypatch):
    import sys
    import types
    import subprocess
    import numpy as np
    from app.adapters.media import resolve_ffmpeg

    ff = resolve_ffmpeg()
    assert ff, "环境中应存在可用的 ffmpeg（内置或系统）"
    mp3 = tmp_path / "tone.mp3"
    subprocess.run([
        ff, "-hide_banner", "-loglevel", "error", "-y",
        "-f", "lavfi", "-i", "sine=frequency=440:duration=0.4",
        str(mp3),
    ], check=True)

    captured = {}

    class FakeSeg:
        def __init__(self, start, end, text):
            self.start = start
            self.end = end
            self.text = text

    class FakeWhisperModel:
        def __init__(self, model_size, device=None, compute_type=None, download_root=None):
            captured["model_size"] = model_size

        def transcribe(self, audio, language=None, vad_filter=True):
            captured["audio"] = audio
            captured["language"] = language
            return [FakeSeg(0.0, 0.4, "本地离线测试音频")], None

    fake_fw = types.SimpleNamespace(WhisperModel=FakeWhisperModel)
    monkeypatch.setitem(sys.modules, "faster_whisper", fake_fw)

    from app.services.asr import ASRService
    asr = ASRService(ctx.settings, ctx.storage)
    segs = asr._transcribe_local(mp3)
    assert isinstance(captured["audio"], np.ndarray)
    assert captured["audio"].dtype == np.float32
    assert captured["audio"].ndim == 1
    assert captured["audio"].size > 3000
    assert segs == [{
        "sequence": 1,
        "start_ms": 0,
        "end_ms": 400,
        "text": "本地离线测试音频",
        "source_locator": "asr:0",
    }]


def test_section_aligned_screenshots_and_html_export(ctx, client, tmp_path, monkeypatch):
    import subprocess
    from app.adapters.media import resolve_ffmpeg

    ff = resolve_ffmpeg()
    assert ff
    vid = ctx.storage.root / "media" / "video" / "sample.mp4"
    vid.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run([
        ff, "-hide_banner", "-loglevel", "error", "-y",
        "-f", "lavfi", "-i", "testsrc=duration=3:size=320x240:rate=10",
        "-c:v", "mpeg4", str(vid),
    ], check=True)

    sid = ctx.repo.create_source({
        "title": "截图演示视频",
        "source_type": "video",
        "platform": "local",
        "duration_ms": 3000,
        "extra": {"file_relpath": "media/video/sample.mp4"},
    })
    ctx.repo.replace_segments(sid, [
        {"sequence": 1, "start_ms": 0, "end_ms": 1500, "text": "第一步打开截图工具进行长截图"},
        {"sequence": 2, "start_ms": 1500, "end_ms": 3000, "text": "第二步在微信截图里贴入表情包"},
    ])
    ctx.repo.update_source(sid, {"status": "parsed"})
    segs = ctx.repo.list_segments(sid)

    class TwoSecProvider:
        name = "local_python"
        model = "jieba-textrank-v2"

        def complete_json(self, system, user):
            return {
                "title": "截图演示总结",
                "summary": "两步完成长截图与加表情。",
                "key_points": ["长截图", "加表情"],
                "sections": [
                    {"heading": "第一步：长截图", "content": "使用滚动截取长图。", "evidence": [{"segment_id": segs[0]["id"], "start_ms": 0}]},
                    {"heading": "第二步：加表情", "content": "截图中添加贴图表情。", "evidence": [{"segment_id": segs[1]["id"], "start_ms": 1500}]},
                ],
            }

    monkeypatch.setattr(ctx.llm, "provider", lambda: TwoSecProvider())
    res = ctx.distill.distill_single(sid, ["summary", "deep_dive"])
    sum_doc = ctx.repo.get_document(res["documents"]["summary"])
    deep_doc = ctx.repo.get_document(res["documents"]["deep_dive"])
    sum_md = ctx.storage.read_text(sum_doc["markdown_relpath"])
    deep_md = ctx.storage.read_text(deep_doc["markdown_relpath"])

    # 两份文稿都要按章节就近嵌图，且深度解析稿不再在文末重复堆同一张图
    assert f"![](/kd-file/" not in sum_md
    assert f"/kd-file/keyframes/{sid}/" in sum_md
    assert "## 第一步：长截图" in sum_md and "## 1. 第一步：长截图" in deep_md
    assert "## 更多关键画面" not in deep_md
    assert len(ctx.repo.list_keyframes(sid)) >= 1

    exp = client.post(f"/api/documents/{deep_doc['id']}/export", {"format": "html"})
    assert exp["format"] == "html"
    assert "data:image/jpeg;base64," in exp["content"]
    assert "<figure><img src=\"data:image/jpeg;base64," in exp["content"]
    assert "目录大纲" in exp["content"]
    assert "openLb(this)" in exp["content"]


def test_bare_bvid_extraction_and_bilibili_library_endpoints(client, ctx, monkeypatch):
    from app.adapters.bilibili import BilibiliAdapter
    from app.services.parse import extract_urls

    urls = extract_urls("推荐看这个视频 BV1iVKY6NEFh 还有 https://www.bilibili.com/video/BV1xx411c7mD")
    assert "https://www.bilibili.com/video/BV1xx411c7mD" in urls
    assert "https://www.bilibili.com/video/BV1iVKY6NEFh" in urls
    assert BilibiliAdapter.can_handle("BV1iVKY6NEFh") is True
    assert BilibiliAdapter().normalize_url("BV1iVKY6NEFh") == "https://www.bilibili.com/video/BV1iVKY6NEFh"

    # 未登录时 /api/bilibili/me 返回 logged_in=False，/watch-later 返回明确错误
    me0 = client.get("/api/bilibili/me")
    assert me0["logged_in"] is False

    # 模拟登录后读取账号、稍后再看、收藏夹及收藏夹视频
    client.post("/api/settings", {"bilibili_cookie": "SESSDATA=mock_cookie; DedeUserID=10001"})
    monkeypatch.setattr(BilibiliAdapter, "get_account_info", lambda self: {
        "logged_in": True, "mid": "10001", "uname": "测试UP", "face": None, "vip_label": "年度大会员",
    })
    monkeypatch.setattr(BilibiliAdapter, "list_watch_later", lambda self: {
        "total": 1,
        "items": [{
            "bvid": "BV1iVKY6NEFh", "title": "稍后再看测试",
            "url": "https://www.bilibili.com/video/BV1iVKY6NEFh",
            "author": "UP1", "duration_ms": 120000, "published_at": None,
            "cover_url": None, "description": "", "play": 500,
        }],
    })
    monkeypatch.setattr(BilibiliAdapter, "list_fav_folders", lambda self: [
        {"id": "8888", "title": "默认收藏夹", "media_count": 12},
    ])
    monkeypatch.setattr(BilibiliAdapter, "list_fav_videos", lambda self, media_id, page=1, page_size=20: {
        "media_id": media_id, "folder_title": "默认收藏夹", "total": 12, "page": page, "has_more": False,
        "items": [{
            "bvid": "BV1xx411c7mD", "title": "收藏视频测试",
            "url": "https://www.bilibili.com/video/BV1xx411c7mD",
            "author": "UP2", "duration_ms": 90000, "published_at": None,
            "cover_url": None, "description": "", "play": 1000,
        }],
    })

    me1 = client.get("/api/bilibili/me")
    assert me1["logged_in"] is True and me1["uname"] == "测试UP"

    wl = client.get("/api/bilibili/watch-later")
    assert wl["total"] == 1 and wl["items"][0]["bvid"] == "BV1iVKY6NEFh"
    assert wl["items"][0]["collected"] is False

    favs = client.get("/api/bilibili/favorites")
    assert favs["folders"][0]["id"] == "8888"

    fv = client.get("/api/bilibili/favorites/8888", page="1")
    assert fv["folder_title"] == "默认收藏夹"
    assert fv["items"][0]["bvid"] == "BV1xx411c7mD"


def test_illustrated_html_clickable_timestamps(ctx):
    from app.services.render import render_illustrated_html
    md = "# 标题\n\n## 第一章\n\n内容 ⏱ 01:25\n\n## 第二章\n\n```python\nprint(1)\n```\n"
    out = render_illustrated_html("标题", md, ctx.storage, source_url="https://www.bilibili.com/video/BV1iVKY6NEFh")
    assert 'href="https://www.bilibili.com/video/BV1iVKY6NEFh?t=85"' in out
    assert "<pre><code>print(1)</code></pre>" in out
    assert "目录大纲" in out


def test_universal_relay_url_resolution_think_stripping_and_downgrade(client, ctx, monkeypatch):
    from app.llm import (
        AnthropicProvider,
        OpenAICompatibleProvider,
        extract_json,
        resolve_chat_endpoint,
        resolve_models_endpoint,
    )

    # 1. 各厂商/中转站 URL 归一化
    assert resolve_chat_endpoint("https://relay.example.com") == "https://relay.example.com/v1/chat/completions"
    assert resolve_chat_endpoint("https://relay.example.com/v1") == "https://relay.example.com/v1/chat/completions"
    assert resolve_chat_endpoint("https://relay.example.com/v1/chat/completions") == "https://relay.example.com/v1/chat/completions"
    assert resolve_chat_endpoint("https://ark.cn-beijing.volces.com/api/v3") == "https://ark.cn-beijing.volces.com/api/v3/chat/completions"
    assert resolve_chat_endpoint("https://dashscope.aliyuncs.com/compatible-mode/v1") == "https://dashscope.aliyuncs.com/compatible-mode/v1/chat/completions"
    assert resolve_chat_endpoint("https://api.anthropic.com", "anthropic") == "https://api.anthropic.com/v1/messages"
    assert resolve_models_endpoint("https://relay.example.com/v1/chat/completions") == "https://relay.example.com/v1/models"
    assert resolve_models_endpoint("https://relay.example.com") == "https://relay.example.com/v1/models"

    # 2. 剥离推理模型 <think>...</think>
    parsed = extract_json('<think>先思考一下 {不是最终结果}</think>\n```json\n{"ok": true, "title": "干净结果"}\n```')
    assert parsed == {"ok": True, "title": "干净结果"}

    # 3. 模拟中转站：不支持 response_format 和 temperature 时自动降级，且本机 Ollama 允许空 Key
    seen_payloads: list[dict] = []

    class FakeRelayClient:
        def __init__(self, *a, **kw):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def post(self, url, json=None, headers=None):
            seen_payloads.append({"url": url, "json": dict(json or {}), "headers": dict(headers or {})})
            if "response_format" in (json or {}) or "temperature" in (json or {}):
                return httpx.Response(400, text="unsupported parameter: temperature and response_format")
            return httpx.Response(200, json={
                "choices": [{"message": {"content": '<think>分析中</think>{"ok": true, "reply": "pong"}'}}]
            })

        def get(self, url, headers=None):
            return httpx.Response(200, json={"data": [{"id": "deepseek-chat"}, {"id": "gpt-4o-mini"}]})

    monkeypatch.setattr("app.llm.httpx.Client", FakeRelayClient)

    # 本机 Ollama 免 Key 测试
    ollama = OpenAICompatibleProvider("http://127.0.0.1:11434", "", "qwen2.5:7b")
    res = ollama.complete_json("sys", "usr")
    assert res == {"ok": True, "reply": "pong"}
    assert seen_payloads[0]["url"] == "http://127.0.0.1:11434/v1/chat/completions"
    assert "response_format" not in seen_payloads[-1]["json"]
    assert "temperature" not in seen_payloads[-1]["json"]

    # 草稿参数免保存拉取模型列表 + 连通性测试
    models_res = client.post("/api/settings/fetch-models", {
        "llm_api_base": "https://relay.example.com",
        "llm_api_key": "sk-relay-draft",
        "llm_api_format": "openai",
    })
    assert models_res["models"] == ["deepseek-chat", "gpt-4o-mini"]
    assert models_res["endpoint"] == "https://relay.example.com/v1/models"

    test_res = client.post("/api/settings/test-llm", {
        "llm_provider": "openai_compatible",
        "llm_api_base": "https://relay.example.com",
        "llm_api_key": "sk-relay-draft",
        "llm_model": "deepseek-chat",
        "llm_api_format": "openai",
    })
    assert test_res["ok"] is True
    assert test_res["model"] == "deepseek-chat"
    assert isinstance(test_res["latency_ms"], int)

    # 4. Anthropic 原生协议测试
    class FakeAnthropicClient:
        def __init__(self, *a, **kw):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def post(self, url, json=None, headers=None):
            assert url == "https://api.anthropic.com/v1/messages"
            assert headers["x-api-key"] == "sk-ant-test"
            return httpx.Response(200, json={"content": [{"type": "text", "text": '{"ok": true, "reply": "claude-pong"}'}]})

    monkeypatch.setattr("app.llm.httpx.Client", FakeAnthropicClient)
    ant = AnthropicProvider("https://api.anthropic.com", "sk-ant-test", "claude-3-5-sonnet-latest")
    assert ant.complete_json("sys", "usr") == {"ok": True, "reply": "claude-pong"}


def test_full_url_responses_provider_and_model_profiles(client, ctx, monkeypatch):
    from app.llm import OpenAIResponsesProvider, resolve_chat_endpoint

    # 完整 URL 模式：原样发送，不拼接任何后缀
    exact = "https://gateway.example.com/custom/proxy?api-version=2025-01"
    assert resolve_chat_endpoint(exact, "openai", full_url=True) == exact
    assert resolve_chat_endpoint("https://api.openai.com/v1", "openai_responses", full_url=False) == "https://api.openai.com/v1/responses"

    class FakeResponsesClient:
        def __init__(self, *a, **kw):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def post(self, url, json=None, headers=None):
            assert url == exact
            assert json["model"] == "gpt-4.1-mini"
            return httpx.Response(200, json={"output_text": '{"ok": true, "reply": "resp-pong"}'})

    monkeypatch.setattr("app.llm.httpx.Client", FakeResponsesClient)
    rp = OpenAIResponsesProvider(exact, "sk-resp-key", "gpt-4.1-mini", full_url=True)
    assert rp.complete_json("sys", "usr") == {"ok": True, "reply": "resp-pong"}

    # 多模型配置 CRUD、密钥严格脱敏、一键切换与编辑保留密钥
    created = client.post("/api/llm/models", {
        "display_name": "中转站 GPT",
        "api_format": "openai_responses",
        "api_base": exact,
        "full_url": True,
        "api_key": "sk-secret-abc9999",
        "model": "gpt-4.1-mini",
    })
    assert created["provider"] == "openai_compatible"
    assert len(created["items"]) == 1
    mid = created["items"][0]["id"]
    assert created["active_id"] == mid
    assert "abc9999" not in created["items"][0]["api_key_masked"]
    assert created["items"][0]["api_key_masked"].endswith("9999")
    # /api/settings 不得泄露 llm_profiles 明文密钥
    assert "sk-secret-abc9999" not in str(client.get("/api/settings"))

    # 编辑展示名而不传 api_key，原密钥应被保留
    updated = client.post("/api/llm/models", {
        "id": mid,
        "display_name": "中转站主模型",
        "api_format": "openai_responses",
        "api_base": exact,
        "full_url": True,
        "model": "gpt-4.1-mini",
    })
    assert updated["items"][0]["display_name"] == "中转站主模型"
    assert ctx.settings.raw("llm_api_key") == "sk-secret-abc9999"

    # 切回本地规则摘录、再切回自定义模型、再删除
    det = client.post("/api/llm/models/deterministic/activate", {})
    assert det["active_id"] == "deterministic"
    back = client.post(f"/api/llm/models/{mid}/activate", {})
    assert back["active_id"] == mid
    deleted = client.delete(f"/api/llm/models/{mid}")
    assert deleted["items"] == []
    assert deleted["active_id"] == "deterministic"


def test_relay_hardening_max_completion_tokens_sse_and_html_error(monkeypatch):
    from app.llm import LLMError, OpenAICompatibleProvider

    # 1. o1/o3/GPT-5 要求 max_completion_tokens 且返回 SSE 流式响应
    calls: list[dict] = []

    class FakeOSeriesRelay:
        def __init__(self, *a, **kw):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def post(self, url, json=None, headers=None):
            calls.append(dict(json or {}))
            if "max_tokens" in (json or {}):
                return httpx.Response(400, text="Unsupported parameter: 'max_tokens'. Use 'max_completion_tokens' instead.")
            sse = (
                'data: {"choices":[{"delta":{"content":"{\\"ok\\": true, "}}]}\n\n'
                'data: {"choices":[{"delta":{"content":"\\"reply\\": \\"pong\\"}"}}]}\n\n'
                'data: [DONE]\n\n'
            )
            return httpx.Response(200, text=sse, headers={"content-type": "text/event-stream"})

    monkeypatch.setattr("app.llm.httpx.Client", FakeOSeriesRelay)
    p = OpenAICompatibleProvider("https://relay.example.com/v1", "sk-test", "o3-mini")
    assert p.complete_json("sys", "usr", timeout=10.0) == {"ok": True, "reply": "pong"}
    assert "max_completion_tokens" in calls[-1]

    # 2. 中转站地址写错返回 HTML 网页时给出明确中文提示
    class FakeHtmlRelay:
        def __init__(self, *a, **kw):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def post(self, url, json=None, headers=None):
            return httpx.Response(200, text="<!doctype html><html><body>Login Page</body></html>")

    monkeypatch.setattr("app.llm.httpx.Client", FakeHtmlRelay)
    with pytest.raises(LLMError) as ei:
        p.complete_json("sys", "usr", timeout=10.0)
    assert ei.value.code == "HTML_RESPONSE"
    assert "网页 HTML" in ei.value.message


def test_jobs_result_documents_and_history_cleanup(client, ctx):
    sid = client.post("/api/sources/text", {"title": "测试文章", "text": "核心知识内容示例。" * 15})["id"]
    jid = ctx.repo.create_job(mode="single", job_type="distill_single", input_source_ids=[sid], selected_outputs=["summary"])
    ctx.distill.distill_single(sid, ["summary"], job_id=jid)
    ctx.repo.update_job(jid, {"status": "completed", "stage": "done"})

    failed_jid = ctx.repo.create_job(mode="single", job_type="distill_single", input_source_ids=[sid])
    ctx.repo.update_job(failed_jid, {"status": "failed", "error_message": "RuntimeError: test fail"})

    jobs = client.get("/api/jobs")["items"]
    done_job = next(j for j in jobs if j["id"] == jid)
    assert done_job["result_documents"]
    assert done_job["result_documents"][0]["document_type"] == "summary"

    # 删除单条失败记录
    assert client.delete(f"/api/jobs/{failed_jid}")["ok"] is True
    # 一键清理已完成记录（不影响文档）
    cleared = client.post("/api/jobs/clear-finished", {})
    assert cleared["removed"] == 1
    assert client.get("/api/jobs")["items"] == []
    assert len(client.get("/api/documents")["items"]) >= 1



