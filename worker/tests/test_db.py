"""数据库 / 仓储层测试。"""
from __future__ import annotations

from app.db import Database, new_id


def test_schema_and_fts_created(ctx):
    tables = {r["name"] for r in ctx.db.query(
        "SELECT name FROM sqlite_master WHERE type IN ('table','view')")}
    for t in ("sources", "content_assets", "segments", "keyframes", "distillation_jobs",
              "knowledge_documents", "evidence", "collections", "collection_sources",
              "fts_sources", "fts_segments", "fts_documents"):
        assert t in tables, f"缺少表 {t}"


def test_source_crud_and_dedup(ctx):
    sid = ctx.repo.create_source({"title": "测试文章", "platform": "web",
                                  "original_url": "https://example.com/a",
                                  "source_type": "article"})
    assert ctx.repo.get_source(sid)["title"] == "测试文章"
    assert ctx.repo.url_exists("https://example.com/a") is not None
    assert ctx.repo.url_exists("https://example.com/b") is None
    ctx.repo.update_source(sid, {"title": "改名", "tags": ["AI", "React"]})
    row = ctx.repo.get_source(sid)
    assert row["title"] == "改名"
    assert ctx.db.loads(row["tags"]) == ["AI", "React"]
    assert ctx.repo.delete_source(sid) is True
    assert ctx.repo.get_source(sid) is None


def test_segments_replace_is_idempotent(ctx, sample_segments):
    sid = ctx.repo.create_source({"title": "t", "platform": "local"})
    ctx.repo.replace_segments(sid, sample_segments)
    assert ctx.repo.segment_count(sid) == 4
    ctx.repo.replace_segments(sid, sample_segments[:2])
    assert ctx.repo.segment_count(sid) == 2
    # 重新解析不应留下旧段落
    seqs = [s["sequence"] for s in ctx.repo.list_segments(sid)]
    assert seqs == [1, 2]


def test_fts_search_source_and_segment(ctx, sample_segments):
    sid = ctx.repo.create_source({"title": "React 性能优化实战", "platform": "web",
                                  "description": "讲解 memo"})
    ctx.repo.replace_segments(sid, sample_segments)
    res = ctx.db.search("React")
    kinds = {r["kind"] for r in res}
    assert "source" in kinds
    assert "segment" in kinds
    # 搜索命中片段文本
    seg_hits = [r for r in res if r["kind"] == "segment"]
    assert any("React" in (r["snippet"] or "") for r in seg_hits)


def test_fts_search_survives_bad_syntax(ctx):
    ctx.repo.create_source({"title": "abc", "platform": "web"})
    # 不应抛异常
    assert isinstance(ctx.db.search('unbalanced "quote\\'), list)


def test_stats_are_real(ctx, sample_segments):
    assert ctx.db.stats()["total_sources"] == 0
    sid = ctx.repo.create_source({"title": "s1", "platform": "web"})
    ctx.repo.replace_segments(sid, sample_segments)
    s = ctx.db.stats()
    assert s["total_sources"] == 1
    assert s["total_segments"] == 4


def test_job_recovery_marks_running_as_queued(ctx):
    jid = ctx.repo.create_job(mode="single", job_type="parse", input_source_ids=["s1"])
    ctx.repo.update_job(jid, {"status": "running", "stage": "parse"})
    n = ctx.db.recover_running_jobs()
    assert n == 1
    row = ctx.repo.get_job(jid)
    assert row["status"] == "queued"
    assert row["stage"] is None


def test_cascade_delete_removes_children(ctx, sample_segments):
    sid = ctx.repo.create_source({"title": "x", "platform": "local"})
    ctx.repo.replace_segments(sid, sample_segments)
    did = ctx.repo.create_document(source_id=sid, job_id=None, document_type="summary",
                                   title="t", markdown_relpath="knowledge/x.md",
                                   structured_json={"a": 1})
    ctx.repo.add_evidence(did, knowledge_block_id="b", source_id=sid, segment_id=None)
    assert len(ctx.repo.list_evidence(did)) == 1
    ctx.repo.delete_source(sid)
    assert ctx.repo.segment_count(sid) == 0
    assert ctx.repo.get_document(did) is None
    remaining = ctx.db.query_one("SELECT COUNT(*) AS n FROM evidence")
    assert remaining["n"] == 0


def test_collection_flow(ctx):
    sid1 = ctx.repo.create_source({"title": "a", "platform": "web"})
    sid2 = ctx.repo.create_source({"title": "b", "platform": "web"})
    cid = ctx.repo.create_collection("专题A", "描述")
    assert ctx.repo.add_sources_to_collection(cid, [sid1, sid2]) == 2
    # 重复添加不产生重复记录
    assert ctx.repo.add_sources_to_collection(cid, [sid1]) == 0
    col = ctx.repo.get_collection(cid)
    assert col["source_ids"] == [sid1, sid2]
    ctx.repo.remove_source_from_collection(cid, sid1)
    assert ctx.repo.get_collection(cid)["source_ids"] == [sid2]


def test_new_id_unique():
    ids = {new_id("src") for _ in range(500)}
    assert len(ids) == 500


def test_wal_mode(ctx):
    mode = ctx.db.query_one("PRAGMA journal_mode")[0]
    assert mode.lower() == "wal"
