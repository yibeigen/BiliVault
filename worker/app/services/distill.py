"""蒸馏引擎：统一内容对象 -> 结构化 JSON -> Markdown + Evidence（方案 §4.6 / §7）。"""
from __future__ import annotations

from typing import Any, Callable

from ..db import Database, now_iso
from ..llm import LLM, LLMError, PROMPT_VERSION
from ..prompts import (SYSTEM_CHUNK, SYSTEM_SINGLE, SYSTEM_SYNTHESIS, chunk_user_prompt,
                       single_user_prompt, synthesis_user_prompt)
from ..repo import Repo
from ..settings import Settings
from ..storage import Storage
from .render import render_markdown

OutputMode = str  # summary | transcript | deep_dive | learning_guide | synthesis

# 单块输入上限（字符）。超出即分块（方案：不允许整段超长塞模型）
CHUNK_CHARS = 6000
MAX_CHUNKS = 40

TEMPLATE_TITLES = {
    "summary": "精华摘要",
    "transcript": "完整转写稿",
    "deep_dive": "深度解析稿",
    "learning_guide": "系统学习资料",
    "synthesis": "综合蒸馏",
}


class DistillError(Exception):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


class DistillService:
    def __init__(self, db: Database, repo: Repo, storage: Storage,
                 settings: Settings, llm: LLM) -> None:
        self.db = db
        self.repo = repo
        self.storage = storage
        self.settings = settings
        self.llm = llm

    # ================= 单条蒸馏 =================
    def distill_single(self, source_id: str, outputs: list[str],
                       on_stage: Callable[[str, str], None] | None = None,
                       job_id: str | None = None) -> dict[str, Any]:
        source = self.repo.get_source(source_id)
        if not source:
            raise DistillError("NOT_FOUND", "内容不存在")
        segments = [dict(s) for s in self.repo.list_segments(source_id)]
        if not segments:
            raise DistillError("NOT_PARSED", "该内容还没有可蒸馏的文本，请先解析")

        self._stage(on_stage, "prepare", "整理段落与证据索引")
        units = self._build_units(segments)
        # 产出「完整转写稿」不经过模型（忠实性要求）
        produced: dict[str, str] = {}
        if "transcript" in outputs:
            self._stage(on_stage, "transcript", "生成完整转写稿")
            produced["transcript"] = self._save_transcript_doc(source, segments, job_id)

        need_model = [o for o in outputs if o != "transcript"]
        if not need_model:
            return {"documents": produced}

        provider = self.llm.provider()
        if len(units) > 1:
            # Map-Reduce：先对每个分块做局部提取，再合并为全局蒸馏（方案 §7.2）
            chunk_summaries: list[dict[str, Any]] = []
            for idx, unit in enumerate(units, 1):
                self._stage(on_stage, "chunk", f"分块提取 {idx}/{len(units)}")
                c_payload = {
                    "task": "chunk",
                    "title": source["title"],
                    "chunk_index": idx,
                    "chunk_total": len(units),
                    "unit": unit,
                    "language": self.settings.raw("output_language") or "zh",
                }
                try:
                    c_res = provider.complete_json(SYSTEM_CHUNK, chunk_user_prompt(c_payload))
                except LLMError as e:
                    raise DistillError(e.code, e.message) from e
                if isinstance(c_res, dict):
                    chunk_summaries.append(c_res)
            self._stage(on_stage, "model", f"合并分块并生成文稿（{provider.name}/{provider.model}）")
            payload = {
                "task": "single",
                "title": source["title"],
                "source_type": source["source_type"],
                "author": source["author"],
                "chunk_summaries": chunk_summaries,
                "outputs": need_model,
                "language": self.settings.raw("output_language") or "zh",
            }
        else:
            self._stage(on_stage, "model", f"调用模型（{provider.name}/{provider.model}）")
            payload = {
                "task": "single",
                "title": source["title"],
                "source_type": source["source_type"],
                "author": source["author"],
                "segments": units,
                "outputs": need_model,
                "language": self.settings.raw("output_language") or "zh",
            }
        try:
            result = provider.complete_json(SYSTEM_SINGLE, single_user_prompt(payload))
        except LLMError as e:
            raise DistillError(e.code, e.message) from e
        if not isinstance(result, dict) or "summary" not in result and not result.get("sections"):
            raise DistillError("BAD_MODEL_OUTPUT", "模型返回结构不完整（缺少 summary/sections）")

        keyframes = [dict(k) for k in self.repo.list_keyframes(source_id)]
        result = self._normalize_single(result, source, segments, keyframes)
        if source["source_type"] == "video":
            self._ensure_section_keyframes(source, result, on_stage=on_stage)
        self._stage(on_stage, "render", "渲染 Markdown 与证据")
        for out in need_model:
            produced[out] = self._save_single_doc(source, result, out, job_id,
                                                  provider_name=provider.name,
                                                  model_name=provider.model)
        return {"documents": produced, "structured": result}

    # ================= 多来源综合蒸馏 =================
    def distill_multi(self, source_ids: list[str], topic: str, outputs: list[str],
                      audience: str | None = None, questions: str | None = None,
                      on_stage: Callable[[str, str], None] | None = None,
                      job_id: str | None = None) -> dict[str, Any]:
        if len(source_ids) < 2:
            raise DistillError("NEED_MORE_SOURCES", "综合蒸馏至少需要 2 个来源")
        sources = []
        for sid in source_ids:
            row = self.repo.get_source(sid)
            if not row:
                raise DistillError("NOT_FOUND", f"来源不存在：{sid}")
            segs = [dict(s) for s in self.repo.list_segments(sid)]
            if not segs:
                raise DistillError("NOT_PARSED",
                                   f"来源《{row['title']}》尚未解析，无法参与综合蒸馏")
            sources.append({"source": row, "segments": segs})

        self._stage(on_stage, "prepare", f"整理 {len(sources)} 个来源")
        provider = self.llm.provider()
        # 每个来源先用 Map-Reduce 压缩为结构化摘要块，避免超长塞入或丢失中间内容
        compact = []
        for i, item in enumerate(sources, 1):
            self._stage(on_stage, "reduce", f"压缩来源 {i}/{len(sources)}")
            condensed_text, key_segs = self._condense(item["source"]["title"], item["segments"], provider)
            compact.append({
                "source_id": item["source"]["id"],
                "title": item["source"]["title"],
                "source_type": item["source"]["source_type"],
                "author": item["source"]["author"],
                "text": condensed_text,
                "key_segments": key_segs,
            })

        self._stage(on_stage, "synthesize", "跨来源合并与比较")
        payload = {
            "task": "synthesize", "topic": topic, "audience": audience,
            "questions": questions, "sources": compact,
            "outputs": outputs,
            "language": self.settings.raw("output_language") or "zh",
        }
        try:
            result = provider.complete_json(SYSTEM_SYNTHESIS, synthesis_user_prompt(payload))
        except LLMError as e:
            raise DistillError(e.code, e.message) from e
        if not isinstance(result, dict):
            raise DistillError("BAD_MODEL_OUTPUT", "模型返回不是 JSON 对象")

        self._stage(on_stage, "render", "渲染专题文档")
        did = self._save_synthesis_doc(topic, result, sources, job_id,
                                       provider_name=provider.name,
                                       model_name=provider.model)
        produced = {"synthesis": did}
        return {"documents": produced, "structured": result}

    # ================= 内部：输入组织 =================
    def _build_units(self, segments: list[dict[str, Any]]) -> list[dict[str, Any]]:
        units, buf, size = [], [], 0
        for seg in segments:
            buf.append(seg)
            size += len(seg.get("text") or "")
            if size >= CHUNK_CHARS or len(buf) >= 40:
                units.append(self._unit(buf))
                buf, size = [], 0
        if buf:
            units.append(self._unit(buf))
        return units[:MAX_CHUNKS]

    @staticmethod
    def _unit(buf: list[dict[str, Any]]) -> dict[str, Any]:
        return {
            "id": f"u{buf[0].get('sequence')}-{buf[-1].get('sequence')}",
            "start_ms": buf[0].get("start_ms"),
            "segment_ids": [s["id"] for s in buf],
            "text": "\n".join(
                (f"[{(s['start_ms'] // 1000) // 60:02d}:{(s['start_ms'] // 1000) % 60:02d}] "
                 if s.get("start_ms") is not None else "") + s["text"]
                for s in buf),
        }

    def _condense(self, title: str, segments: list[dict[str, Any]], provider) -> tuple[str, list[dict[str, Any]]]:
        """把来源压缩到可控上下文：短内容直出，长内容走分块提取汇总。"""
        text = "\n".join(s["text"] for s in segments)
        key_segs = [
            {"id": s["id"], "start_ms": s.get("start_ms"), "text": (s.get("text") or "")[:160]}
            for s in segments[:30]
        ]
        if len(text) <= 3000:
            return text, key_segs
        units = self._build_units(segments)
        summaries: list[str] = []
        evidence_segs: list[dict[str, Any]] = []
        for idx, unit in enumerate(units[:12], 1):
            try:
                res = provider.complete_json(
                    SYSTEM_CHUNK,
                    chunk_user_prompt({
                        "task": "chunk",
                        "title": title,
                        "chunk_index": idx,
                        "chunk_total": len(units),
                        "unit": unit,
                    }),
                )
            except LLMError:
                summaries.append(unit["text"][:400])
                continue
            if isinstance(res, dict):
                part = res.get("summary") or "；".join(res.get("claims") or [])
                if part:
                    summaries.append(f"[{res.get('section_guess') or f'片段{idx}'}] {part}")
                for q in (res.get("quoted_evidence") or [])[:2]:
                    if q.get("segment_id"):
                        evidence_segs.append({
                            "id": q["segment_id"],
                            "start_ms": q.get("start_ms"),
                            "text": (q.get("text") or "")[:140],
                        })
        merged = "\n".join(summaries) if summaries else text[:2500]
        return merged[:4000], (evidence_segs or key_segs)[:24]

    # ================= 内部：结果规范化 =================
    def _normalize_single(self, result: dict[str, Any], source, segments: list[dict],
                          keyframes: list[dict] | None = None) -> dict:
        seg_index = {s["id"]: s for s in segments}
        result.setdefault("title", source["title"])
        result.setdefault("summary", "")
        result.setdefault("sections", [])
        result.setdefault("key_points", [])
        result.setdefault("concepts", [])
        result.setdefault("prerequisites", [])
        result.setdefault("learning_order", [])
        result.setdefault("quiz", [])
        result.setdefault("open_questions", [])
        result.setdefault("ai_supplements", [])
        result.setdefault("limitations", [])
        if keyframes:
            result["keyframes"] = [
                {
                    "id": k["id"],
                    "timestamp_ms": k.get("timestamp_ms"),
                    "file_relpath": k.get("file_relpath"),
                    "ocr_text": k.get("ocr_text"),
                    "visual_description": k.get("visual_description"),
                }
                for k in keyframes if k.get("file_relpath")
            ]
        valid_ids = set(seg_index)
        for sec in result["sections"]:
            if not isinstance(sec, dict):
                continue
            ev = []
            for e in sec.get("evidence") or []:
                if isinstance(e, dict) and e.get("segment_id") in valid_ids:
                    seg = seg_index[e["segment_id"]]
                    ev.append({"segment_id": e["segment_id"],
                               "start_ms": e.get("start_ms", seg.get("start_ms")),
                               "quote": (seg.get("text") or "")[:120]})
            sec["evidence"] = ev
            sec["is_ai_supplement"] = bool(sec.get("is_ai_supplement"))
        return result

    @staticmethod
    def _section_target_ms(
        sec: dict[str, Any],
        duration_ms: int | None,
        next_start_ms: int | None = None,
    ) -> int | None:
        times = [
            int(e["start_ms"])
            for e in (sec.get("evidence") or [])
            if isinstance(e, dict) and e.get("start_ms") is not None
        ]
        if not times:
            return None
        times.sort()
        offset = 1000 if (duration_ms and int(duration_ms) <= 10000) else 4000
        target = times[len(times) // 2] if len(times) >= 2 else times[0] + offset
        span_end = next_start_ms or duration_ms or 0
        if target < 12000 and span_end >= 30000:
            target = min(span_end // 3, 45000)
        if duration_ms and int(duration_ms) > 500:
            target = min(target, max(0, int(duration_ms) - 500))
        return max(0, target)

    def _ensure_section_keyframes(
        self,
        source,
        result: dict[str, Any],
        *,
        on_stage: Callable[[str, str], None] | None = None,
    ) -> None:
        """按蒸馏章节时间戳按需截取关键画面，并绑定到对应章节（免下载整部视频）。"""
        from pathlib import Path
        from ..adapters import local as local_adapter
        from ..adapters.media import capture_frames_at_timestamps

        sid = source["id"]
        extra = self.db.loads(source["extra"], {}) if isinstance(source["extra"], str) else (source["extra"] or {})
        duration_ms = source["duration_ms"]

        def _load_valid_keyframes() -> list[dict[str, Any]]:
            out: list[dict[str, Any]] = []
            for r in self.repo.list_keyframes(sid):
                d = dict(r)
                rel = d.get("file_relpath")
                if rel and (self.storage.root / rel).is_file():
                    out.append(d)
            return out

        existing = _load_valid_keyframes()
        sections_list = [s for s in (result.get("sections") or []) if isinstance(s, dict)]
        sec_targets: list[tuple[dict[str, Any], int]] = []
        missing_ms: list[int] = []
        for idx, sec in enumerate(sections_list):
            next_ms = None
            if idx + 1 < len(sections_list):
                nxt_times = [
                    int(e["start_ms"])
                    for e in (sections_list[idx + 1].get("evidence") or [])
                    if isinstance(e, dict) and e.get("start_ms") is not None
                ]
                if nxt_times:
                    next_ms = min(nxt_times)
            target_ms = self._section_target_ms(sec, duration_ms, next_ms)
            if target_ms is None:
                continue
            sec_targets.append((sec, target_ms))
            has_near = any(
                k.get("timestamp_ms") is not None and abs(int(k["timestamp_ms"]) - target_ms) <= 15000
                for k in existing
            )
            if not has_near:
                missing_ms.append(target_ms)

        if missing_ms:
            rel_video = extra.get("file_relpath")
            local_video = (self.storage.root / rel_video) if rel_video else None
            media_src: str | Path | None = None
            if local_video and local_video.is_file():
                media_src = local_video
            elif source["platform"] == "bilibili":
                media_src = source["original_url"] or source["canonical_url"]

            if media_src:
                self._stage(on_stage, "keyframes", f"按章节时间戳截取关键画面（{len(missing_ms)} 处）")
                kf_dir = self.storage.root / "keyframes" / sid
                captured = capture_frames_at_timestamps(
                    media_src,
                    kf_dir,
                    missing_ms,
                    cookie=self.settings.raw("bilibili_cookie"),
                    ffmpeg_bin=self.settings.raw("ffmpeg_path") or "ffmpeg",
                    max_frames=8,
                )
                ocr_on = self.settings.raw("ocr_enabled") == "true"
                for fr in captured:
                    rel = f"keyframes/{sid}/{fr['path'].name}"
                    if any(k.get("file_relpath") == rel for k in existing):
                        continue
                    ocr_txt = None
                    if ocr_on:
                        try:
                            ocr_txt = local_adapter.ocr_image(fr["path"])
                        except local_adapter.LocalFileError:
                            ocr_txt = None
                    self.repo.add_keyframe(
                        sid, timestamp_ms=fr["timestamp_ms"], file_relpath=rel,
                        ocr_text=ocr_txt, is_selected=True,
                    )
                existing = _load_valid_keyframes()

        if not existing:
            return

        result["keyframes"] = [
            {
                "id": k["id"],
                "timestamp_ms": k.get("timestamp_ms"),
                "file_relpath": k.get("file_relpath"),
                "ocr_text": k.get("ocr_text"),
                "visual_description": k.get("visual_description"),
            }
            for k in existing
        ]

        used_rels: set[str] = set()
        for sec, target_ms in sec_targets:
            candidates = [
                k for k in existing
                if k.get("timestamp_ms") is not None and abs(int(k["timestamp_ms"]) - target_ms) <= 30000
            ]
            if not candidates:
                continue
            unused = [k for k in candidates if k["file_relpath"] not in used_rels]
            pool = unused or candidates
            best = min(pool, key=lambda k: abs(int(k["timestamp_ms"]) - target_ms))
            used_rels.add(best["file_relpath"])
            sec["keyframe"] = {
                "id": best["id"],
                "timestamp_ms": best.get("timestamp_ms"),
                "file_relpath": best.get("file_relpath"),
                "ocr_text": best.get("ocr_text"),
                "visual_description": best.get("visual_description"),
            }

    # ================= 内部：保存 =================
    def _source_folder_dirs(self, source) -> tuple[str, str] | None:
        extra = self.db.loads(source["extra"], {}) if isinstance(source["extra"], str) else (source["extra"] or {})
        creator = (extra.get("folder_creator") or "").strip()
        group = (extra.get("folder_group") or "").strip()
        if not creator:
            info = self.repo.source_folder_map().get(source["id"])
            if info and info.get("creator_name"):
                creator = info["creator_name"]
                group = info.get("group_name") or "未归类投稿"
        if not creator:
            return None
        return (Storage.safe_filename(creator, 60), Storage.safe_filename(group or "未归类投稿", 60))

    def _creator_doc_relpath(self, source, doc_type: str, title: str | None = None) -> str | None:
        dirs = self._source_folder_dirs(source)
        if not dirs:
            return None
        c_dir, g_dir = dirs
        label = TEMPLATE_TITLES.get(doc_type, doc_type)
        base_title = Storage.safe_filename(source["title"] or title or source["id"], 64)
        candidate = f"knowledge/creators/{c_dir}/{g_dir}/{base_title} - {label}.md"
        if self.repo.document_relpath_taken(candidate, exclude_source_id=source["id"], exclude_doc_type=doc_type):
            candidate = f"knowledge/creators/{c_dir}/{g_dir}/{base_title}_{source['id'][-6:]} - {label}.md"
        return candidate

    def relocate_source_documents(self, source_id: str) -> int:
        """若来源的归属文件夹发生变化，把已落盘的 Markdown 笔记迁移到新的博主/合集目录。"""
        source = self.repo.get_source(source_id)
        if not source:
            return 0
        dirs = self._source_folder_dirs(source)
        if not dirs:
            return 0
        moved = 0
        for doc in self.repo.list_documents(source_id=source_id):
            target_rel = self._creator_doc_relpath(source, doc["document_type"], doc.get("title"))
            old_rel = doc.get("markdown_relpath") or ""
            if not target_rel or target_rel == old_rel:
                continue
            content = self.storage.read_text(old_rel) or doc.get("markdown_content") or ""
            if not content:
                continue
            self.storage.write_text(target_rel, content)
            self.repo.update_document_relpath(doc["id"], target_rel)
            if old_rel:
                self.storage.delete_rel(old_rel)
            moved += 1
        return moved

    def _save_transcript_doc(self, source, segments, job_id: str | None) -> str:
        md = "\n".join(
            (f"**[{s['start_ms'] // 1000 // 60:02d}:{s['start_ms'] // 1000 % 60:02d}]** "
             if s["start_ms"] is not None else "") + s["text"]
            for s in segments)
        title = f"{source['title']} - 完整转写稿"
        full_md = f"# {title}\n\n> 忠实转写，未经 AI 改写。\n\n---\n\n{md}\n"
        folder_rel = self._creator_doc_relpath(source, "transcript", title)
        relpath = (
            self.storage.write_text(folder_rel, full_md)
            if folder_rel
            else self._write_kd("transcripts", source["id"], "transcript", full_md)
        )
        old_paths, next_ver = self.repo.delete_documents_of_type(source["id"], "transcript")
        did = self.repo.create_document(
            source_id=source["id"], job_id=job_id, document_type="transcript",
            title=title, markdown_relpath=relpath,
            structured_json={"segments": len(segments)},
            markdown_content=full_md, version=next_ver)
        for p in old_paths:
            if p != relpath:
                self.storage.delete_rel(p)
        return did

    def _save_single_doc(self, source, result: dict, output: str, job_id: str | None,
                         provider_name: str, model_name: str) -> str:
        doc_type = output
        title = f"{result.get('title') or source['title']} - {TEMPLATE_TITLES.get(doc_type, doc_type)}"
        result_meta = {**result, "provider": provider_name, "model": model_name,
                       "prompt_version": PROMPT_VERSION}
        md = render_markdown(doc_type, result_meta, source_title=source["title"],
                             source_url=source["original_url"],
                             provider=provider_name, model=model_name)
        folder_rel = self._creator_doc_relpath(source, doc_type, title)
        relpath = (
            self.storage.write_text(folder_rel, md)
            if folder_rel
            else self._write_kd("knowledge", source["id"], doc_type, md, title)
        )
        old_paths, next_ver = self.repo.delete_documents_of_type(source["id"], doc_type)
        did = self.repo.create_document(
            source_id=source["id"], job_id=job_id, document_type=doc_type,
            title=title, markdown_relpath=relpath, structured_json=result_meta,
            markdown_content=md, version=next_ver)
        for p in old_paths:
            if p != relpath:
                self.storage.delete_rel(p)
        # 证据映射（方案 §6.3 Evidence）
        for sec in result.get("sections", []):
            block_id = f"s{len(sec.get('heading', ''))}-{abs(hash(sec.get('heading', ''))) % 10000}"
            for e in sec.get("evidence", []):
                self.repo.add_evidence(
                    did, knowledge_block_id=block_id, source_id=source["id"],
                    segment_id=e.get("segment_id"), evidence_type="quote",
                    quote=e.get("quote"))
            if sec.get("is_ai_supplement"):
                self.repo.add_evidence(did, knowledge_block_id=block_id,
                                       source_id=source["id"], segment_id=None,
                                       evidence_type="ai_inference", quote=sec.get("heading"))
        return did

    def _save_synthesis_doc(self, topic: str, result: dict, sources, job_id: str | None,
                            provider_name: str, model_name: str) -> str:
        title = f"{topic} - 综合蒸馏"
        result_meta = {**result, "provider": provider_name, "model": model_name,
                       "prompt_version": PROMPT_VERSION}
        md = render_markdown("synthesis", result_meta, source_title=topic,
                             source_url=None, provider=provider_name, model=model_name,
                             extra_sources=[s["source"]["title"] for s in sources])
        # 若参与合并的来源全部来自同一博主（或同一合集），则综合文稿一并落入该博主/合集目录
        folder_pairs = [self._source_folder_dirs(s["source"]) for s in sources]
        relpath: str | None = None
        if folder_pairs and all(p is not None for p in folder_pairs):
            creators = {p[0] for p in folder_pairs if p}
            groups = {p[1] for p in folder_pairs if p}
            if len(creators) == 1:
                c_dir = next(iter(creators))
                safe_t = Storage.safe_filename(title, 72)
                if len(groups) == 1:
                    g_dir = next(iter(groups))
                    relpath = self.storage.write_text(f"knowledge/creators/{c_dir}/{g_dir}/{safe_t}.md", md)
                else:
                    relpath = self.storage.write_text(f"knowledge/creators/{c_dir}/{safe_t}.md", md)
        if not relpath:
            relpath = self._write_kd("syntheses", "multi", "synthesis", md, title)
        did = self.repo.create_document(
            source_id=None, job_id=job_id, document_type="synthesis",
            title=title, markdown_relpath=relpath, structured_json=result_meta,
            markdown_content=md)
        valid = {s["source"]["id"] for s in sources}
        for sec in result.get("sections", []):
            for e in sec.get("evidence") or []:
                sid = e.get("source_id")
                if sid in valid:
                    self.repo.add_evidence(
                        did, knowledge_block_id=sec.get("heading"), source_id=sid,
                        segment_id=e.get("segment_id"), evidence_type="paraphrase")
        for c in result.get("common_conclusions") or []:
            for sid in c.get("source_ids") or []:
                if sid in valid:
                    self.repo.add_evidence(did, knowledge_block_id="共同结论", source_id=sid,
                                           evidence_type="quote", quote=c.get("statement"))
        return did

    # ================= 内部：落盘 =================
    def _write_kd(self, subdir: str, owner: str, doc_type: str, content: str,
                  title: str | None = None) -> str:
        from datetime import datetime, timezone
        stamp = datetime.now(timezone.utc).strftime("%Y%m%d%H%M%S")
        name = Storage.safe_filename(title or f"{owner}_{doc_type}")
        relpath = f"knowledge/{subdir}/{owner}_{name}_{stamp}.md"
        return self.storage.write_text(relpath, content)

    @staticmethod
    def _stage(cb: Callable[[str, str], None] | None, stage: str, note: str) -> None:
        if cb:
            cb(stage, note)
