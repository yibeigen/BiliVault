"""API 集成测试（进程内路由 + 真实 HTTP 层）。"""
from __future__ import annotations

import json
import threading
import time
import urllib.error
import urllib.request


def _wait(client, jid, target="completed", timeout=15.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        j = client.get(f"/api/jobs/{jid}")
        if j["status"] == target:
            return j
        if j["status"] in ("failed", "cancelled") and target == "completed":
            raise AssertionError(f"任务 {j['status']}: {j.get('error_message')}")
        time.sleep(0.05)
    raise AssertionError("任务超时")


# ---------------- 健康 / 设置 ----------------
def test_health_and_settings(client):
    h = client.get("/api/health")
    assert h["ok"] is True
    s = client.get("/api/settings")
    assert s["theme"] == "dark"
    # API Key 不能回传明文
    client.post("/api/settings", {"llm_api_key": "sk-secret-1234"})
    s2 = client.get("/api/settings")
    assert "sk-secret" not in s2["llm_api_key"]
    assert s2["llm_api_key"].endswith("1234")


def test_settings_rejects_unknown_keys(client):
    before = client.get("/api/settings")
    client.post("/api/settings", {"hack_key": "x"})
    after = client.get("/api/settings")
    assert "hack_key" not in after
    assert before["llm_provider"] == after["llm_provider"]


# ---------------- 采集 ----------------
def test_create_text_source_and_parse(client):
    r = client.post("/api/sources/text", {
        "title": "测试文章", "text": "这是第一段内容，足够长以通过校验。\n\n这是第二段内容。" * 3})
    sid = r["id"]
    src = client.get(f"/api/sources/{sid}")
    assert src["title"] == "测试文章"
    assert src["status"] == "parsed"
    assert len(src["segments"]) >= 2


def test_text_source_too_short_rejected(client):
    try:
        client.post("/api/sources/text", {"title": "x", "text": "太短"})
    except AssertionError as e:
        assert "TOO_SHORT" in str(e)
    else:
        raise AssertionError("应当拒绝过短正文")


def test_parse_urls_dedup_and_extraction(client):
    text = "看这个 https://example.com/a ，还有 https://example.com/b"
    r = client.post("/api/parse-urls", {"text": text, "preview": False})
    assert r["total"] == 2
    assert len(r["created"]) == 2
    # 重复导入同一链接
    r2 = client.post("/api/parse-urls", {"text": text, "preview": False})
    assert len(r2["duplicates"]) == 2
    assert len(r2["created"]) == 0


def test_parse_urls_no_url_rejected(client):
    try:
        client.post("/api/parse-urls", {"text": "没有链接的一段话"})
    except AssertionError as e:
        assert "NO_URL" in str(e)
    else:
        raise AssertionError("无链接应报错")


# ---------------- 内容 / 蒸馏 ----------------
def test_sources_list_filters(client, ctx):
    client.post("/api/sources/text", {"title": "A", "text": "内容内容内容内容内容内容内容内容内容。" * 2})
    r = client.get("/api/sources")
    assert r["total"] >= 1
    assert all("documents" in x for x in r["items"])
    r2 = client.get("/api/sources", status="nonexistent-status")
    assert r2["total"] == 0


def test_distill_flow_and_documents(client):
    sid = client.post("/api/sources/text", {
        "title": "React 教程",
        "text": "React 的核心是组件化。\n\n状态管理需要 useState。\n\n性能优化需要 memo 和 useMemo。"
                "\n\n先用 Profiler 定位瓶颈再优化。"})["id"]
    r = client.post(f"/api/sources/{sid}/distill", {"outputs": ["summary", "deep_dive", "transcript"]})
    job = _wait(client, r["job_id"])
    assert job["status"] == "completed"

    docs = client.get("/api/documents", source_id=sid)["items"]
    types = {d["document_type"] for d in docs}
    assert types == {"summary", "deep_dive", "transcript"}
    for d in docs:
        assert d["markdown"].startswith("# ")

    # 详情含证据结构
    deep = [d for d in docs if d["document_type"] == "deep_dive"][0]
    detail = client.get(f"/api/documents/{deep['id']}")
    assert "evidence" in detail


def test_distill_unparsed_job_reports_error(client):
    r = client.post("/api/parse-urls", {"text": "https://example.invalid/x", "preview": False})
    sid = r["created"][0]["id"]
    # 未解析时接口直接给出可读错误，而不是排队后失败
    try:
        client.post(f"/api/sources/{sid}/distill", {"outputs": ["summary"]})
    except AssertionError as e:
        assert "NOT_PARSED" in str(e)
    else:
        raise AssertionError("未解析内容应被拒绝蒸馏")


def test_distill_requires_output_selection(client):
    sid = client.post("/api/sources/text", {"title": "T", "text": "内容" * 60})["id"]
    try:
        client.post(f"/api/sources/{sid}/distill", {"outputs": []})
    except AssertionError as e:
        assert "NO_OUTPUT" in str(e)
    else:
        raise AssertionError("应要求选择产出")


def test_synthesize_validation(client):
    sid = client.post("/api/sources/text", {"title": "T", "text": "内容" * 60})["id"]
    try:
        client.post("/api/distill/synthesize", {"source_ids": [sid], "topic": "X"})
    except AssertionError as e:
        assert "NEED_MORE" in str(e)
    else:
        raise AssertionError("单来源应拒绝综合蒸馏")


def test_synthesize_two_sources(client):
    s1 = client.post("/api/sources/text", {"title": "来源1", "text": "React 性能优化要点。" * 20})["id"]
    s2 = client.post("/api/sources/text", {"title": "来源2", "text": "Vue 性能优化要点。" * 20})["id"]
    r = client.post("/api/distill/synthesize",
                    {"source_ids": [s1, s2], "topic": "前端性能专题"})
    job = _wait(client, r["job_id"])
    assert job["status"] == "completed"
    docs = client.get("/api/documents", type="synthesis")["items"]
    assert len(docs) == 1
    assert "综合蒸馏" in docs[0]["title"]
    assert "来源清单" in docs[0]["markdown"]


# ---------------- 检索 ----------------
def test_search_api(client):
    client.post("/api/sources/text", {"title": "TypeScript 类型体操",
                                      "text": "泛型是 TypeScript 的核心特性之一，需要反复练习。"})
    res = client.get("/api/search", q="TypeScript")
    assert res["items"]
    assert any(i["kind"] == "source" for i in res["items"])


def test_search_empty_query(client):
    assert client.get("/api/search", q="")["items"] == []


# ---------------- 任务中心 ----------------
def test_jobs_list_and_cancel(client):
    sid = client.post("/api/sources/text", {"title": "T", "text": "内容" * 80})["id"]
    r = client.post(f"/api/sources/{sid}/distill", {"outputs": ["summary"]})
    jobs = client.get("/api/jobs")["items"]
    assert any(j["id"] == r["job_id"] for j in jobs)
    # 任务大概率已完成，取消应被拒绝并返回可读错误
    try:
        client.post(f"/api/jobs/{r['job_id']}/cancel")
    except AssertionError as e:
        assert "CANNOT_CANCEL" in str(e)


def test_retry_non_failed_rejected(client):
    sid = client.post("/api/sources/text", {"title": "T", "text": "内容" * 80})["id"]
    r = client.post(f"/api/sources/{sid}/distill", {"outputs": ["summary"]})
    _wait(client, r["job_id"])
    try:
        client.post(f"/api/jobs/{r['job_id']}/retry")
    except AssertionError as e:
        assert "CANNOT_RETRY" in str(e)
    else:
        raise AssertionError("已完成任务不应可重试")


# ---------------- 删除 / 导出 ----------------
def test_delete_source_without_files_by_default(client, ctx):
    sid = client.post("/api/sources/text", {"title": "待删", "text": "内容" * 60})["id"]
    r = client.delete(f"/api/sources/{sid}")
    assert r["ok"] is True
    assert r["files_removed"] == 0
    assert client.get("/api/stats")["total_sources"] == 0


def test_delete_source_with_files(client, ctx):
    sid = client.post("/api/sources/text", {"title": "带文件", "text": "内容" * 60})["id"]
    jid = client.post(f"/api/sources/{sid}/distill", {"outputs": ["summary"]})["job_id"]
    _wait(client, jid)
    docs = client.get("/api/documents", source_id=sid)["items"]
    assert docs
    rel = ctx.repo.get_document(docs[0]["id"])["markdown_relpath"]
    assert (ctx.storage.root / rel).exists()
    r = client.delete(f"/api/sources/{sid}", delete_files="true")
    assert r["files_removed"] >= 1
    assert not (ctx.storage.root / rel).exists()


def test_export_markdown(client, ctx):
    sid = client.post("/api/sources/text", {"title": "导出测试", "text": "内容" * 60})["id"]
    jid = client.post(f"/api/sources/{sid}/distill", {"outputs": ["summary"]})["job_id"]
    _wait(client, jid)
    doc = client.get("/api/documents", source_id=sid)["items"][0]
    r = client.post(f"/api/documents/{doc['id']}/export")
    assert r["download_url"].startswith("/kd-file/exports/")
    path = ctx.storage.root / r["relpath"]
    assert path.exists()
    assert path.read_text(encoding="utf-8").startswith("# ")


def test_transcript_endpoint(client, ctx):
    sid = client.post("/api/sources/text", {"title": "转写", "text": "第一段。" * 30})["id"]
    r = client.get(f"/api/sources/{sid}/transcript")
    assert r["markdown"].startswith("# 转写")
    assert (ctx.storage.root / r["relpath"]).exists()


# ---------------- 集合 / 统计 ----------------
def test_collections_api(client):
    s1 = client.post("/api/sources/text", {"title": "C1", "text": "内容" * 40})["id"]
    s2 = client.post("/api/sources/text", {"title": "C2", "text": "内容" * 40})["id"]
    cid = client.post("/api/collections", {"name": "我的专题", "source_ids": [s1]})["id"]
    client.post(f"/api/collections/{cid}/sources", {"source_ids": [s2]})
    cols = client.get("/api/collections")["items"]
    target = [c for c in cols if c["id"] == cid][0]
    assert target["source_ids"] == [s1, s2]
    assert client.delete(f"/api/collections/{cid}")["ok"] is True


def test_stats_reflect_real_data(client):
    assert client.get("/api/stats")["total_sources"] == 0
    client.post("/api/sources/text", {"title": "S", "text": "内容" * 40})
    st = client.get("/api/stats")
    assert st["total_sources"] == 1
    assert st["sources_by_status"].get("parsed") == 1


# ---------------- 真实 HTTP 层 ----------------
def test_real_http_server_roundtrip(ctx):
    """用真实 socket 验证 HTTP 层、CORS 与静态文件服务。"""
    from app.routes import build_app
    app = build_app(ctx)
    server = app.serve("127.0.0.1", 0)
    port = server.server_address[1]
    t = threading.Thread(target=server.serve_forever, daemon=True)
    t.start()
    base = f"http://127.0.0.1:{port}"
    try:
        with urllib.request.urlopen(f"{base}/api/health", timeout=5) as resp:
            assert resp.status == 200
            data = json.loads(resp.read().decode())
            assert data["ok"] is True
        # CORS 预检：仅允许本地来源，拒绝外部站点
        req = urllib.request.Request(
            f"{base}/api/health",
            method="OPTIONS",
            headers={"Origin": "http://localhost:5183"},
        )
        with urllib.request.urlopen(req, timeout=5) as resp:
            assert resp.status == 204
            assert resp.headers.get("Access-Control-Allow-Origin") == "http://localhost:5183"
        bad_cors = urllib.request.Request(
            f"{base}/api/health",
            method="OPTIONS",
            headers={"Origin": "https://evil.example"},
        )
        try:
            urllib.request.urlopen(bad_cors, timeout=5)
        except urllib.error.HTTPError as e:
            assert e.code == 403
        else:
            raise AssertionError("外部 Origin 未被拦截")
        # 静态文件：先写一个
        ctx.storage.write_text("exports/t.md", "# hello")
        with urllib.request.urlopen(f"{base}/kd-file/exports/t.md", timeout=5) as resp:
            assert resp.read().decode() == "# hello"
        # 路径穿越必须被拒绝
        try:
            urllib.request.urlopen(f"{base}/kd-file/../database/knowledge_distiller.sqlite",
                                   timeout=5)
        except urllib.error.HTTPError as e:
            assert e.code == 404
        else:
            raise AssertionError("路径穿越未被拦截")
        # 未知接口
        try:
            urllib.request.urlopen(f"{base}/api/nope", timeout=5)
        except urllib.error.HTTPError as e:
            assert e.code == 404
            body = json.loads(e.read().decode())
            assert body["error"] == "NOT_FOUND"
    finally:
        server.shutdown()
        server.server_close()


def test_real_http_post_json(ctx):
    from app.routes import build_app
    app = build_app(ctx)
    server = app.serve("127.0.0.1", 0)
    port = server.server_address[1]
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{port}"
    try:
        payload = json.dumps({"title": "HTTP测试", "text": "内容足够长的正文。" * 10}).encode()
        req = urllib.request.Request(f"{base}/api/sources/text", data=payload, method="POST",
                                     headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=10) as resp:
            data = json.loads(resp.read().decode())
            assert data["id"].startswith("src_")
        # 坏 JSON -> 400
        bad = urllib.request.Request(f"{base}/api/sources/text", data=b"{bad", method="POST",
                                     headers={"Content-Type": "application/json"})
        try:
            urllib.request.urlopen(bad, timeout=5)
        except urllib.error.HTTPError as e:
            assert e.code == 400
            assert json.loads(e.read().decode())["error"] == "BAD_JSON"
        else:
            raise AssertionError("坏 JSON 应返回 400")
    finally:
        server.shutdown()
        server.server_close()


# ---------------- multipart 上传 ----------------
def _multipart(fields, files):
    boundary = "----kdtestboundary"
    chunks = []
    for k, v in fields.items():
        chunks.append(
            "--" + boundary + "\r\n"
            + 'Content-Disposition: form-data; name="' + k + '"\r\n\r\n'
            + v + "\r\n"
        )
    for name, fname, data in files:
        chunks.append(
            "--" + boundary + "\r\n"
            + 'Content-Disposition: form-data; name="' + name + '"; filename="'
            + fname + '"\r\nContent-Type: text/plain\r\n\r\n'
        )
        chunks.append(data if isinstance(data, bytes) else data.encode())
        chunks.append(b"\r\n")
    chunks.append(("--" + boundary + "--\r\n").encode())
    out = b""
    for c in chunks:
        out += c if isinstance(c, bytes) else c.encode()
    return out


def test_upload_local_markdown_multipart(client):
    body = _multipart({}, [("files", "note.md", "第一段内容。\n\n第二段内容。".encode())])
    r = client.request("POST", "/api/sources/upload", body=body)
    assert r["created"][0]["status"] == "parsed"
    sid = r["created"][0]["id"]
    assert len(client.get(f"/api/sources/{sid}")["segments"]) == 2


def test_import_subtitle_multipart(client):
    sid = client.post("/api/sources/text", {"title": "T", "text": "内容" * 60})["id"]
    srt = "1\n00:00:01,000 --> 00:00:03,000\n重新导入的字幕。\n"
    body = _multipart({"source_id": sid}, [("files", "a.srt", srt.encode())])
    r = client.request("POST", "/api/subtitles/import", body=body)
    assert r["ok"] is True
    assert r["segments"] == 1
    segs = client.get(f"/api/sources/{sid}")["segments"]
    assert segs[0]["text"] == "重新导入的字幕。"
