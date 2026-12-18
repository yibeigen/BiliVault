"""蒸馏引擎测试（确定性兜底 + 结构化渲染 + 证据）。"""
from __future__ import annotations

import json

import pytest

from app.services.distill import CHUNK_CHARS, DistillService, DistillError


def _make_source(ctx, segments, title="React 性能优化实战"):
    sid = ctx.repo.create_source({"title": title, "platform": "web",
                                  "original_url": "https://example.com/x"})
    ctx.repo.replace_segments(sid, segments)
    ctx.repo.update_source(sid, {"status": "parsed"})
    return sid


def test_deterministic_single_produces_all_outputs(ctx, sample_segments):
    sid = _make_source(ctx, sample_segments)
    res = ctx.distill.distill_single(sid, ["summary", "transcript", "deep_dive"])
    docs = res["documents"]
    assert set(docs) == {"summary", "transcript", "deep_dive"}
    for did in docs.values():
        d = ctx.repo.get_document(did)
        assert d is not None
        md = ctx.storage.read_text(d["markdown_relpath"])
        assert md.startswith("# ")
        assert "React" in md


def test_transcript_doc_is_faithful_not_model_generated(ctx, sample_segments):
    sid = _make_source(ctx, sample_segments)
    res = ctx.distill.distill_single(sid, ["transcript"])
    d = ctx.repo.get_document(res["documents"]["transcript"])
    md = ctx.storage.read_text(d["markdown_relpath"])
    # 每段原文必须逐字出现
    for seg in sample_segments:
        assert seg["text"] in md
    assert "[00:00]" in md
    assert "[00:04]" in md


def test_deep_dive_has_evidence_and_sections(ctx, sample_segments):
    sid = _make_source(ctx, sample_segments)
    res = ctx.distill.distill_single(sid, ["deep_dive"])
    did = res["documents"]["deep_dive"]
    d = ctx.repo.get_document(did)
    local = DistillService  # 断言结构化结果
    sections = d["structured_json"]["sections"]
    assert len(sections) >= 1
    evidence = ctx.repo.list_evidence(did)
    assert len(evidence) >= 1
    assert all(e["source_id"] == sid for e in evidence)


def test_llm_evidence_ids_are_validated(ctx, sample_segments, monkeypatch):
    """模型给出不存在的 segment_id 时必须被过滤掉。"""
    sid = _make_source(ctx, sample_segments)
    real_ids = [s["id"] for s in ctx.repo.list_segments(sid)]

    class FakeProvider:
        name = "fake"
        model = "fake-1"

        def complete_json(self, system, user):
            return {
                "title": "T",
                "summary": "S",
                "sections": [{
                    "heading": "H", "content": "C",
                    "evidence": [{"segment_id": real_ids[0]},
                                 {"segment_id": "seg_hallucinated"}],
                }],
            }

    monkeypatch.setattr(ctx.llm, "provider", lambda: FakeProvider())
    res = ctx.distill.distill_single(sid, ["summary"])
    d = ctx.repo.get_document(res["documents"]["summary"])
    ev = d["structured_json"]["sections"][0]["evidence"]
    assert len(ev) == 1
    assert ev[0]["segment_id"] == real_ids[0]


def test_ai_supplement_is_marked(ctx, sample_segments, monkeypatch):
    sid = _make_source(ctx, sample_segments)
    ids = [s["id"] for s in ctx.repo.list_segments(sid)]

    class FakeProvider:
        name = "fake"
        model = "fake-1"

        def complete_json(self, system, user):
            return {"title": "T", "summary": "S", "sections": [{
                "heading": "我的推断", "content": "C",
                "evidence": [{"segment_id": ids[0]}],
                "is_ai_supplement": True}]}

    monkeypatch.setattr(ctx.llm, "provider", lambda: FakeProvider())
    res = ctx.distill.distill_single(sid, ["deep_dive"])
    d = ctx.repo.get_document(res["documents"]["deep_dive"])
    md = ctx.storage.read_text(d["markdown_relpath"])
    assert "AI 推断" in md or "AI 补充" in md
    ev_types = {e["evidence_type"] for e in ctx.repo.list_evidence(d["id"])}
    assert "ai_inference" in ev_types


def test_distill_requires_parsed_content(ctx):
    sid = ctx.repo.create_source({"title": "empty", "platform": "web"})
    with pytest.raises(DistillError) as ei:
        ctx.distill.distill_single(sid, ["summary"])
    assert ei.value.code == "NOT_PARSED"


def test_chunking_limits_long_input(ctx):
    long_segments = [{"sequence": i, "start_ms": i * 1000, "end_ms": i * 1000 + 900,
                      "text": "句子内容" * 200} for i in range(1, 30)]
    sid = _make_source(ctx, long_segments)
    res = ctx.distill.distill_single(sid, ["summary"])
    assert res["documents"]  # 长内容不报错
    # 单元按 CHUNK_CHARS 切分
    units = ctx.distill._build_units([dict(s) for s in ctx.repo.list_segments(sid)])
    assert len(units) > 1
    for u in units:
        assert len(u["text"]) <= CHUNK_CHARS * 2


def test_synthesis_requires_two_sources(ctx, sample_segments):
    sid = _make_source(ctx, sample_segments)
    with pytest.raises(DistillError) as ei:
        ctx.distill.distill_multi([sid], "主题", ["synthesis"])
    assert ei.value.code == "NEED_MORE_SOURCES"


def test_synthesis_merges_and_marks_conflicts(ctx, sample_segments, monkeypatch):
    s1 = _make_source(ctx, sample_segments, "来源A")
    s2 = _make_source(ctx, [
        {"sequence": 1, "start_ms": 0, "end_ms": 5000,
         "text": "另一种观点：memo 应该尽量少用，优先拆分组件。"},
    ], "来源B")

    class FakeProvider:
        name = "fake"
        model = "fake-1"

        def complete_json(self, system, user):
            return {
                "title": "专题X", "summary": "概述",
                "sections": [{"heading": "共同点", "content": "都在谈渲染",
                              "evidence": [{"source_id": s1}, {"source_id": s2}]}],
                "common_conclusions": [{"statement": "关注渲染性能",
                                        "source_ids": [s1, s2]}],
                "unique_contributions": [{"source_id": s1, "contribution": "Profiler"}],
                "conflicts": [{"topic": "memo 用法",
                               "positions": [{"source_id": s1, "view": "常用"},
                                             {"source_id": s2, "view": "少用"}],
                               "note": "场景不同"}],
                "open_questions": ["哪个更好"], "ai_supplements": [], "learning_path": ["先读 A"],
            }

    monkeypatch.setattr(ctx.llm, "provider", lambda: FakeProvider())
    res = ctx.distill.distill_multi([s1, s2], "专题X", ["synthesis"])
    d = ctx.repo.get_document(res["documents"]["synthesis"])
    md = ctx.storage.read_text(d["markdown_relpath"])
    assert "共同结论" in md
    assert "观点差异与冲突" in md
    assert "场景不同" in md
    # 冲突双方都要保留，不能被强行合并
    assert "常用" in md and "少用" in md
    assert d["source_id"] is None  # 综合文档不属于单一来源
    ev_sources = {e["source_id"] for e in ctx.repo.list_evidence(d["id"])}
    assert ev_sources <= {s1, s2}


def test_synthesis_rejects_unparsed_source(ctx, sample_segments):
    s1 = _make_source(ctx, sample_segments)
    s2 = ctx.repo.create_source({"title": "未解析", "platform": "web"})
    with pytest.raises(DistillError) as ei:
        ctx.distill.distill_multi([s1, s2], "主题", ["synthesis"])
    assert ei.value.code == "NOT_PARSED"
    assert "未解析" in ei.value.message


def test_redistill_reuses_segments_without_reparse(ctx, sample_segments):
    sid = _make_source(ctx, sample_segments)
    first = ctx.distill.distill_single(sid, ["summary"])
    segs_before = ctx.repo.segment_count(sid)
    second = ctx.distill.distill_single(sid, ["summary"])
    assert ctx.repo.segment_count(sid) == segs_before
    assert first["documents"]["summary"] != second["documents"]["summary"]  # 新版本文档


def test_render_markdown_has_toc_for_deep_dive(ctx, sample_segments):
    sid = _make_source(ctx, sample_segments)
    res = ctx.distill.distill_single(sid, ["deep_dive"])
    d = ctx.repo.get_document(res["documents"]["deep_dive"])
    md = ctx.storage.read_text(d["markdown_relpath"])
    assert "## 目录" in md
    assert "## 导读" in md


def test_learning_guide_has_selftest(ctx, sample_segments):
    sid = _make_source(ctx, sample_segments)
    res = ctx.distill.distill_single(sid, ["learning_guide"])
    d = ctx.repo.get_document(res["documents"]["learning_guide"])
    md = ctx.storage.read_text(d["markdown_relpath"])
    assert "学习目标" in md
    assert "自测题" in md


def test_deterministic_sections_are_distinct_and_timestamps_differ(ctx, sample_segments):
    """兜底抽取器不能把同一段内容重复放进多个章节，时间戳也不能全为 0。"""
    sid = _make_source(ctx, sample_segments)
    res = ctx.distill.distill_single(sid, ["deep_dive"])
    d = ctx.repo.get_document(res["documents"]["deep_dive"])
    sections = d["structured_json"]["sections"]
    contents = [sec["content"] for sec in sections]
    assert len(contents) == len(set(contents)), "章节内容重复"
    ev = ctx.repo.list_evidence(d["id"])
    starts = {e["segment_id"] for e in ev}
    assert len(starts) >= 2, "证据段落不足"
    from app.repo import Repo
    seg_starts = {s["id"]: s["start_ms"] for s in ctx.repo.list_segments(sid)}
    assert len({seg_starts[i] for i in starts}) >= 2, "证据时间戳全部相同"
