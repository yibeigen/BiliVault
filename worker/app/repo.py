"""Source / Asset / Segment / Keyframe / Document / Evidence / Collection 数据访问层。"""
from __future__ import annotations

import json
import sqlite3
from typing import Any

from .db import Database, new_id, now_iso


class Repo:
    def __init__(self, db: Database) -> None:
        self.db = db

    # ================= Source =================
    def create_source(self, fields: dict[str, Any]) -> str:
        sid = fields.get("id") or new_id("src")
        ts = now_iso()
        self.db.execute(
            "INSERT INTO sources(id, source_type, platform, original_url, canonical_url, "
            "title, author, description, cover_relpath, duration_ms, published_at, "
            "collected_at, updated_at, tags, note, status, parse_error, content_hash, extra) "
            "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                sid, fields.get("source_type", "article"), fields.get("platform", "web"),
                fields.get("original_url"), fields.get("canonical_url"),
                fields.get("title", ""), fields.get("author"), fields.get("description"),
                fields.get("cover_relpath"), fields.get("duration_ms"),
                fields.get("published_at"), ts, ts,
                json.dumps(fields.get("tags", []), ensure_ascii=False),
                fields.get("note", ""), fields.get("status", "collected"),
                fields.get("parse_error"), fields.get("content_hash"),
                json.dumps(fields.get("extra", {}), ensure_ascii=False),
            ),
        )
        return sid

    def url_exists(self, url: str) -> sqlite3.Row | None:
        return self.db.query_one(
            "SELECT id, title, status FROM sources WHERE original_url=? OR canonical_url=? "
            "LIMIT 1", (url, url))

    def get_source(self, sid: str) -> sqlite3.Row | None:
        return self.db.query_one("SELECT * FROM sources WHERE id=?", (sid,))

    def list_sources(self, status: str | None = None, source_type: str | None = None,
                     platform: str | None = None, search: str | None = None,
                     collection_id: str | None = None,
                     limit: int = 200, offset: int = 0) -> list[sqlite3.Row]:
        sql = "SELECT * FROM sources WHERE 1=1"
        params: list[Any] = []
        if status:
            sql += " AND status=?"; params.append(status)
        if source_type:
            sql += " AND source_type=?"; params.append(source_type)
        if platform:
            sql += " AND platform=?"; params.append(platform)
        if search:
            sql += " AND (title LIKE ? OR author LIKE ?)"
            like = f"%{search}%"; params.extend([like, like])
        if collection_id == "__ungrouped__":
            sql += " AND id NOT IN (SELECT DISTINCT source_id FROM collection_sources)"
        elif collection_id:
            sids = self.collection_effective_source_ids(collection_id)
            if not sids:
                return []
            placeholders = ",".join("?" for _ in sids)
            sql += f" AND id IN ({placeholders})"
            params.extend(sids)
        sql += " ORDER BY collected_at DESC LIMIT ? OFFSET ?"
        params.extend([limit, offset])
        return self.db.query(sql, tuple(params))

    def update_source(self, sid: str, fields: dict[str, Any]) -> bool:
        allowed = {
            "title", "author", "description", "cover_relpath", "duration_ms",
            "published_at", "tags", "note", "status", "parse_error",
            "content_hash", "extra", "canonical_url",
        }
        sets, params = [], []
        for k, v in fields.items():
            if k not in allowed:
                continue
            if k in ("tags", "extra") and not isinstance(v, str):
                v = json.dumps(v, ensure_ascii=False)
            sets.append(f"{k}=?"); params.append(v)
        if not sets:
            return False
        sets.append("updated_at=?"); params.append(now_iso())
        params.append(sid)
        self.db.execute(f"UPDATE sources SET {', '.join(sets)} WHERE id=?", tuple(params))
        return True

    def delete_source(self, sid: str) -> bool:
        """删除内容及其知识文档（方案 §6.5：先删记录，文件由调用方决定）。"""
        row = self.get_source(sid)
        if not row:
            return False
        # knowledge_documents.source_id 可空（多来源专题），不能靠外键级联
        self.db.execute("DELETE FROM knowledge_documents WHERE source_id=?", (sid,))
        self.db.execute("DELETE FROM sources WHERE id=?", (sid,))
        return True

    def source_extra(self, sid: str) -> dict[str, Any]:
        row = self.get_source(sid)
        if not row:
            return {}
        return self.db.loads(row["extra"], {})

    # ================= ContentAsset =================
    def add_asset(self, source_id: str, asset_type: str, *, file_relpath: str | None = None,
                  text_content: str | None = None, mime_type: str | None = None,
                  language: str | None = None, size_bytes: int | None = None,
                  checksum: str | None = None, origin: str = "platform") -> str:
        aid = new_id("ast")
        self.db.execute(
            "INSERT INTO content_assets(id, source_id, asset_type, file_relpath, text_content, "
            "mime_type, language, size_bytes, checksum, origin, created_at) "
            "VALUES(?,?,?,?,?,?,?,?,?,?,?)",
            (aid, source_id, asset_type, file_relpath, text_content, mime_type, language,
             size_bytes, checksum, origin, now_iso()),
        )
        return aid

    def list_assets(self, source_id: str, asset_type: str | None = None) -> list[sqlite3.Row]:
        if asset_type:
            return self.db.query(
                "SELECT * FROM content_assets WHERE source_id=? AND asset_type=? "
                "ORDER BY created_at", (source_id, asset_type))
        return self.db.query(
            "SELECT * FROM content_assets WHERE source_id=? ORDER BY created_at", (source_id,))

    def delete_assets(self, source_id: str, asset_type: str | None = None) -> list[str]:
        """删除资产记录，返回被删的 file_relpath 列表（调用方决定是否删文件）。"""
        rows = self.list_assets(source_id, asset_type)
        paths = [r["file_relpath"] for r in rows if r["file_relpath"]]
        for r in rows:
            self.db.execute("DELETE FROM content_assets WHERE id=?", (r["id"],))
        return paths

    # ================= Segment =================
    def replace_segments(self, source_id: str, segments: list[dict[str, Any]]) -> int:
        with self.db._lock, self.db._conn:
            self.db._conn.execute("DELETE FROM segments WHERE source_id=?", (source_id,))
            self.db._conn.executemany(
                "INSERT INTO segments(id, source_id, sequence, start_ms, end_ms, text, "
                "speaker, page_number, section_title, source_locator) "
                "VALUES(?,?,?,?,?,?,?,?,?,?)",
                [
                    (seg.get("id") or new_id("seg"), source_id, seg["sequence"],
                     seg.get("start_ms"), seg.get("end_ms"), seg["text"],
                     seg.get("speaker"), seg.get("page_number"), seg.get("section_title"),
                     seg.get("source_locator"))
                    for seg in segments
                ],
            )
        return len(segments)

    def list_segments(self, source_id: str) -> list[sqlite3.Row]:
        return self.db.query(
            "SELECT * FROM segments WHERE source_id=? ORDER BY sequence", (source_id,))

    def segment_count(self, source_id: str) -> int:
        r = self.db.query_one("SELECT COUNT(*) AS n FROM segments WHERE source_id=?", (source_id,))
        return int(r["n"]) if r else 0

    def segment_counts_map(self) -> dict[str, int]:
        rows = self.db.query("SELECT source_id, COUNT(*) AS n FROM segments GROUP BY source_id")
        return {r["source_id"]: int(r["n"]) for r in rows}

    # ================= Keyframe =================
    def add_keyframe(self, source_id: str, *, segment_id: str | None = None,
                     timestamp_ms: int | None = None, file_relpath: str | None = None,
                     width: int | None = None, height: int | None = None,
                     ocr_text: str | None = None, visual_description: str | None = None,
                     relevance_score: float | None = None, is_selected: bool = False) -> str:
        kid = new_id("kf")
        self.db.execute(
            "INSERT INTO keyframes(id, source_id, segment_id, timestamp_ms, file_relpath, "
            "width, height, ocr_text, visual_description, relevance_score, is_selected) "
            "VALUES(?,?,?,?,?,?,?,?,?,?,?)",
            (kid, source_id, segment_id, timestamp_ms, file_relpath, width, height,
             ocr_text, visual_description, relevance_score, 1 if is_selected else 0),
        )
        return kid

    def list_keyframes(self, source_id: str, selected_only: bool = False) -> list[sqlite3.Row]:
        sql = "SELECT * FROM keyframes WHERE source_id=?"
        if selected_only:
            sql += " AND is_selected=1"
        return self.db.query(sql + " ORDER BY timestamp_ms", (source_id,))

    def delete_keyframes(self, source_id: str) -> list[str]:
        rows = self.list_keyframes(source_id)
        paths = [r["file_relpath"] for r in rows if r["file_relpath"]]
        self.db.execute("DELETE FROM keyframes WHERE source_id=?", (source_id,))
        return paths

    # ================= DistillationJob =================
    def create_job(self, *, mode: str, job_type: str, input_source_ids: list[str],
                   topic: str | None = None, audience: str | None = None,
                   questions: str | None = None, selected_outputs: list[str] | None = None,
                   priority: int = 5, meta_json: dict[str, Any] | None = None) -> str:
        jid = new_id("job")
        self.db.execute(
            "INSERT INTO distillation_jobs(id, mode, job_type, status, priority, "
            "input_source_ids, topic, audience, questions, selected_outputs, "
            "model_provider, model_name, prompt_version, created_at, meta_json) "
            "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (jid, mode, job_type, "queued", priority,
             json.dumps(input_source_ids), topic, audience, questions,
             json.dumps(selected_outputs or []),
             None, None, None, now_iso(),
             json.dumps(meta_json, ensure_ascii=False) if meta_json is not None else None),
        )
        return jid

    def get_job(self, jid: str) -> sqlite3.Row | None:
        return self.db.query_one("SELECT * FROM distillation_jobs WHERE id=?", (jid,))

    def job_json(self, jid: str) -> dict[str, Any] | None:
        row = self.get_job(jid)
        if not row:
            return None
        d = dict(row)
        d["input_source_ids"] = self.db.loads(d["input_source_ids"], [])
        d["selected_outputs"] = self.db.loads(d["selected_outputs"], [])
        d["meta"] = self.db.loads(d.get("meta_json"), None)
        return d

    def list_jobs(self, status: str | None = None, limit: int = 100) -> list[dict[str, Any]]:
        sql = "SELECT * FROM distillation_jobs"
        params: tuple = ()
        if status:
            sql += " WHERE status=?"
            params = (status,)
        sql += " ORDER BY created_at DESC LIMIT ?"
        rows = self.db.query(sql, params + (limit,))
        out = []
        for r in rows:
            d = dict(r)
            d["input_source_ids"] = self.db.loads(d["input_source_ids"], [])
            d["selected_outputs"] = self.db.loads(d["selected_outputs"], [])
            d["meta"] = self.db.loads(d.get("meta_json"), None)
            out.append(d)
        return out

    def update_job(self, jid: str, fields: dict[str, Any]) -> None:
        allowed = {
            "status", "stage", "progress_note", "started_at", "completed_at",
            "error_message", "model_provider", "model_name", "prompt_version",
            "audience", "meta_json",
        }
        sets, params = [], []
        for k, v in fields.items():
            if k not in allowed:
                continue
            if k == "meta_json" and v is not None and not isinstance(v, str):
                v = json.dumps(v, ensure_ascii=False)
            sets.append(f"{k}=?"); params.append(v)
        if sets:
            params.append(jid)
            self.db.execute(f"UPDATE distillation_jobs SET {', '.join(sets)} WHERE id=?",
                            tuple(params))

    def claim_queued_job(self, jid: str, started_at: str) -> bool:
        """原子抢占 queued 任务，避免高并发重复执行同一任务。"""
        with self.db._lock, self.db._conn:
            cur = self.db._conn.execute(
                "UPDATE distillation_jobs SET status='running', started_at=?, "
                "stage='start', progress_note='开始执行', error_message=NULL "
                "WHERE id=? AND status='queued'",
                (started_at, jid),
            )
            return cur.rowcount == 1

    def next_queued_job(self) -> sqlite3.Row | None:
        return self.db.query_one(
            "SELECT * FROM distillation_jobs WHERE status='queued' "
            "ORDER BY priority, created_at LIMIT 1")

    def source_has_doc_type(self, source_id: str, doc_type: str) -> bool:
        r = self.db.query_one(
            "SELECT 1 FROM knowledge_documents WHERE source_id=? AND document_type=? LIMIT 1",
            (source_id, doc_type))
        return r is not None

    def delete_job(self, jid: str) -> bool:
        """删除单条已结束（非执行中/非排队中）的任务记录，不影响已生成的笔记与素材。"""
        with self.db._lock, self.db._conn:
            cur = self.db._conn.execute(
                "DELETE FROM distillation_jobs WHERE id=? AND status IN ('completed', 'failed', 'cancelled')",
                (jid,),
            )
            return cur.rowcount > 0

    def clear_finished_jobs(self) -> int:
        """批量清理全部已完成/已取消的历史任务记录。"""
        with self.db._lock, self.db._conn:
            cur = self.db._conn.execute(
                "DELETE FROM distillation_jobs WHERE status IN ('completed', 'cancelled')",
            )
            return cur.rowcount

    def documents_by_job_map(self) -> dict[str, list[dict[str, str]]]:
        rows = self.db.query(
            "SELECT id, job_id, document_type, title FROM knowledge_documents "
            "WHERE job_id IS NOT NULL ORDER BY created_at DESC"
        )
        out: dict[str, list[dict[str, str]]] = {}
        for r in rows:
            jid = r["job_id"]
            if jid:
                out.setdefault(jid, []).append({
                    "id": r["id"],
                    "document_type": r["document_type"],
                    "title": r["title"],
                })
        return out

    # ================= KnowledgeDocument =================
    def delete_documents_of_type(self, source_id: str, document_type: str) -> tuple[list[str], int]:
        """删除旧版本同类文稿，返回 (旧文件路径列表, 下一版本号)。"""
        rows = self.db.query(
            "SELECT id, markdown_relpath, version FROM knowledge_documents "
            "WHERE source_id=? AND document_type=?",
            (source_id, document_type),
        )
        paths = [r["markdown_relpath"] for r in rows if r["markdown_relpath"]]
        max_ver = max((int(r["version"] or 1) for r in rows), default=0)
        if rows:
            self.db.execute(
                "DELETE FROM knowledge_documents WHERE source_id=? AND document_type=?",
                (source_id, document_type),
            )
        return paths, max_ver + 1

    def create_document(self, *, source_id: str | None, job_id: str | None, document_type: str,
                        title: str, markdown_relpath: str | None,
                        structured_json: dict[str, Any] | None,
                        markdown_content: str = "",
                        version: int | None = None) -> str:
        did = new_id("doc")
        ts = now_iso()
        if version is None:
            if source_id:
                row = self.db.query_one(
                    "SELECT COALESCE(MAX(version), 0) AS v FROM knowledge_documents "
                    "WHERE source_id=? AND document_type=?",
                    (source_id, document_type),
                )
                version = (int(row["v"]) if row else 0) + 1
            else:
                version = 1
        summary_text = ""
        if isinstance(structured_json, dict):
            summary_text = str(structured_json.get("summary") or "")
        self.db.execute(
            "INSERT INTO knowledge_documents(id, source_id, job_id, document_type, title, "
            "markdown_relpath, structured_json, summary_text, markdown_content, version, "
            "created_at, updated_at) "
            "VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
            (did, source_id, job_id, document_type, title, markdown_relpath,
             json.dumps(structured_json, ensure_ascii=False) if structured_json else None,
             summary_text, markdown_content or "", version, ts, ts),
        )
        return did

    def document_summaries_by_source(self) -> dict[str, list[dict[str, Any]]]:
        rows = self.db.query(
            "SELECT id, source_id, document_type, title FROM knowledge_documents "
            "WHERE source_id IS NOT NULL ORDER BY created_at DESC"
        )
        grouped: dict[str, list[dict[str, Any]]] = {}
        for r in rows:
            grouped.setdefault(r["source_id"], []).append({
                "id": r["id"], "document_type": r["document_type"], "title": r["title"],
            })
        return grouped

    def get_document(self, did: str) -> dict[str, Any] | None:
        row = self.db.query_one("SELECT * FROM knowledge_documents WHERE id=?", (did,))
        if not row:
            return None
        d = dict(row)
        d["structured_json"] = self.db.loads(d["structured_json"], None)
        return d

    def list_documents(self, source_id: str | None = None,
                       document_type: str | None = None,
                       collection_id: str | None = None) -> list[dict[str, Any]]:
        sql = "SELECT * FROM knowledge_documents WHERE 1=1"
        params: list[Any] = []
        if source_id:
            sql += " AND source_id=?"; params.append(source_id)
        if document_type:
            sql += " AND document_type=?"; params.append(document_type)
        if collection_id == "__ungrouped__":
            sql += (
                " AND (source_id IS NULL OR source_id NOT IN "
                "(SELECT DISTINCT source_id FROM collection_sources))"
            )
        elif collection_id:
            sids = self.collection_effective_source_ids(collection_id)
            if not sids:
                return []
            placeholders = ",".join("?" for _ in sids)
            sql += (
                f" AND (source_id IN ({placeholders}) "
                f"OR (source_id IS NULL "
                f"AND EXISTS (SELECT 1 FROM evidence e WHERE e.knowledge_document_id = knowledge_documents.id AND e.source_id IN ({placeholders})) "
                f"AND NOT EXISTS (SELECT 1 FROM evidence e WHERE e.knowledge_document_id = knowledge_documents.id AND e.source_id NOT IN ({placeholders}))))"
            )
            params.extend(sids)
            params.extend(sids)
            params.extend(sids)
        sql += " ORDER BY created_at DESC"
        out = []
        for r in self.db.query(sql, tuple(params)):
            d = dict(r)
            d["structured_json"] = self.db.loads(d["structured_json"], None)
            out.append(d)
        return out

    def update_document_relpath(self, did: str, markdown_relpath: str) -> None:
        self.db.execute(
            "UPDATE knowledge_documents SET markdown_relpath=?, updated_at=? WHERE id=?",
            (markdown_relpath, now_iso(), did),
        )

    def document_relpath_taken(self, relpath: str, *, exclude_source_id: str | None = None,
                               exclude_doc_type: str | None = None) -> bool:
        if exclude_source_id and exclude_doc_type:
            r = self.db.query_one(
                "SELECT 1 FROM knowledge_documents WHERE markdown_relpath=? "
                "AND NOT (source_id=? AND document_type=?) LIMIT 1",
                (relpath, exclude_source_id, exclude_doc_type),
            )
        else:
            r = self.db.query_one(
                "SELECT 1 FROM knowledge_documents WHERE markdown_relpath=? LIMIT 1",
                (relpath,),
            )
        return r is not None

    def delete_document(self, did: str) -> bool:
        r = self.db.query_one("SELECT id FROM knowledge_documents WHERE id=?", (did,))
        if not r:
            return False
        self.db.execute("DELETE FROM knowledge_documents WHERE id=?", (did,))
        return True

    # ================= Evidence =================
    def add_evidence(self, document_id: str, *, knowledge_block_id: str | None,
                     source_id: str, segment_id: str | None = None,
                     keyframe_id: str | None = None,
                     evidence_type: str = "quote", quote: str | None = None,
                     confidence: float | None = None) -> str:
        eid = new_id("ev")
        self.db.execute(
            "INSERT INTO evidence(id, knowledge_document_id, knowledge_block_id, source_id, "
            "segment_id, keyframe_id, evidence_type, quote, confidence) "
            "VALUES(?,?,?,?,?,?,?,?,?)",
            (eid, document_id, knowledge_block_id, source_id, segment_id, keyframe_id,
             evidence_type, quote, confidence),
        )
        return eid

    def list_evidence(self, document_id: str) -> list[sqlite3.Row]:
        return self.db.query(
            "SELECT * FROM evidence WHERE knowledge_document_id=? ORDER BY rowid",
            (document_id,))

    # ================= Collection / Folder =================
    def create_collection(
        self,
        name: str,
        description: str = "",
        *,
        parent_id: str | None = None,
        kind: str = "group",
        external_key: str | None = None,
        meta: dict[str, Any] | None = None,
    ) -> str:
        cid = new_id("col")
        ts = now_iso()
        self.db.execute(
            "INSERT INTO collections(id, name, description, parent_id, kind, external_key, "
            "meta_json, created_at, updated_at) VALUES(?,?,?,?,?,?,?,?,?)",
            (
                cid,
                name,
                description,
                parent_id,
                kind or "group",
                external_key,
                json.dumps(meta, ensure_ascii=False) if meta is not None else None,
                ts,
                ts,
            ),
        )
        return cid

    def get_collection_by_key(self, external_key: str) -> dict[str, Any] | None:
        r = self.db.query_one("SELECT * FROM collections WHERE external_key=?", (external_key,))
        if not r:
            return None
        return self._hydrate_collection(dict(r))

    def ensure_collection(
        self,
        external_key: str,
        *,
        name: str,
        description: str = "",
        parent_id: str | None = None,
        kind: str = "group",
        meta: dict[str, Any] | None = None,
    ) -> str:
        existing = self.db.query_one("SELECT * FROM collections WHERE external_key=?", (external_key,))
        if existing:
            cid = existing["id"]
            old_meta = self.db.loads(existing["meta_json"], {}) or {}
            merged_meta = {**old_meta, **(meta or {})} if (old_meta or meta) else None
            ts = now_iso()
            self.db.execute(
                "UPDATE collections SET name=?, description=?, parent_id=?, kind=?, "
                "meta_json=?, updated_at=? WHERE id=?",
                (
                    name or existing["name"],
                    description if description else (existing["description"] or ""),
                    parent_id if parent_id is not None else existing["parent_id"],
                    kind or existing["kind"] or "group",
                    json.dumps(merged_meta, ensure_ascii=False) if merged_meta is not None else None,
                    ts,
                    cid,
                ),
            )
            return cid
        return self.create_collection(
            name,
            description,
            parent_id=parent_id,
            kind=kind,
            external_key=external_key,
            meta=meta,
        )

    def ensure_creator_folder(
        self,
        mid: str,
        name: str,
        *,
        space_url: str | None = None,
        face: str | None = None,
        sign: str | None = None,
    ) -> str:
        clean_name = (name or "").strip() or f"UID_{mid}"
        target_key = f"bili:creator:{mid}"
        meta: dict[str, Any] = {"mid": str(mid), "space_url": space_url or f"https://space.bilibili.com/{mid}"}
        if face:
            meta["face"] = face
        if sign:
            meta["sign"] = sign

        # 若此前按作者名自动建过占位博主文件夹，收到真实 UID 时原地升级，避免产生两个同名文件夹
        existing_by_mid = self.db.query_one("SELECT id FROM collections WHERE external_key=?", (target_key,))
        if not existing_by_mid:
            legacy_key = f"bili:author:{clean_name}"
            legacy_row = self.db.query_one("SELECT * FROM collections WHERE external_key=?", (legacy_key,))
            if legacy_row:
                cid = legacy_row["id"]
                old_meta = self.db.loads(legacy_row["meta_json"], {}) or {}
                merged_meta = {**old_meta, **meta}
                ts = now_iso()
                self.db.execute(
                    "UPDATE collections SET external_key=?, name=?, description=?, meta_json=?, updated_at=? WHERE id=?",
                    (
                        target_key,
                        clean_name,
                        sign or legacy_row["description"] or f"B站博主（UID {mid}）",
                        json.dumps(merged_meta, ensure_ascii=False),
                        ts,
                        cid,
                    ),
                )
                # 同步升级其「未归类投稿」子文件夹外键
                self.db.execute(
                    "UPDATE collections SET external_key=?, updated_at=? WHERE external_key=?",
                    (f"bili:uncategorized:{mid}", ts, f"bili:uncategorized:author:{clean_name}"),
                )
                return cid

        return self.ensure_collection(
            target_key,
            name=clean_name,
            description=sign or f"B站博主（UID {mid}）",
            parent_id=None,
            kind="creator",
            meta=meta,
        )

    def ensure_creator_folder_by_author(
        self,
        author_name: str,
        *,
        face: str | None = None,
    ) -> tuple[str, str]:
        """在缺少 UID 时按作者名复用或创建博主主文件夹，返回 (creator_col_id, key_scope)。"""
        clean_name = (author_name or "").strip()
        if not clean_name:
            raise ValueError("author_name 不能为空")
        # 优先复用同名且已有真实 UID 的博主文件夹
        existing_named = self.db.query_one(
            "SELECT id, external_key, meta_json FROM collections WHERE kind='creator' AND name=? LIMIT 1",
            (clean_name,),
        )
        if existing_named:
            meta = self.db.loads(existing_named["meta_json"], {}) or {}
            scope = str(meta.get("mid") or f"author:{clean_name}")
            if face and not meta.get("face"):
                meta["face"] = face
                self.db.execute(
                    "UPDATE collections SET meta_json=?, updated_at=? WHERE id=?",
                    (json.dumps(meta, ensure_ascii=False), now_iso(), existing_named["id"]),
                )
            return existing_named["id"], scope
        meta: dict[str, Any] = {}
        if face:
            meta["face"] = face
        cid = self.ensure_collection(
            f"bili:author:{clean_name}",
            name=clean_name,
            description=f"B站博主：{clean_name}",
            parent_id=None,
            kind="creator",
            meta=meta or None,
        )
        return cid, f"author:{clean_name}"

    def auto_assign_source_creator_folder(self, source_id: str, *, storage: Any = None) -> bool:
        """为任意 B站视频自动归入「博主主文件夹 → 合集 / 未归类投稿」（覆盖单链/收藏夹/稍后再看）。"""
        row = self.get_source(source_id)
        if not row or row["platform"] != "bilibili":
            return False
        author = (row["author"] or "").strip()
        if not author:
            return False
        extra = self.db.loads(row["extra"], {}) or {}
        mid = str(extra.get("owner_mid") or extra.get("creator_mid") or "").strip()
        face = extra.get("owner_face") or None
        if mid:
            creator_col_id = self.ensure_creator_folder(mid, author, face=face)
            scope = mid
        else:
            creator_col_id, scope = self.ensure_creator_folder_by_author(author, face=face)

        # 如果视频元数据里自带 B站合集（ugc_season），自动归入对应合集子文件夹；否则归入「未归类投稿」
        season_id = str(extra.get("ugc_season_id") or "").strip()
        season_title = (extra.get("ugc_season_title") or "").strip()
        if season_id and season_title:
            sub_kind = "season"
            sub_name = season_title
            sub_col_id = self.ensure_creator_subfolder(
                creator_col_id,
                scope,
                kind="season",
                group_id=season_id,
                name=sub_name,
                cover_url=extra.get("ugc_season_cover"),
            )
        else:
            # 若该视频已在某个具体合集/系列里，不再退回未归类投稿
            already_grouped = self.db.query_one(
                "SELECT 1 FROM collection_sources cs JOIN collections c ON c.id = cs.collection_id "
                "WHERE cs.source_id=? AND c.kind IN ('season', 'series') LIMIT 1",
                (source_id,),
            )
            if already_grouped:
                return False
            sub_kind = "uncategorized"
            sub_name = "未归类投稿"
            sub_col_id = self.ensure_creator_subfolder(
                creator_col_id,
                scope,
                kind="uncategorized",
                name=sub_name,
            )

        self.assign_source_to_creator_folder(
            source_id,
            creator_col_id,
            sub_col_id,
            sub_kind=sub_kind,
            creator_name=author,
            sub_name=sub_name,
            mid=scope,
            group_id=season_id or None,
        )
        if storage is not None:
            from .storage import Storage
            rel = f"knowledge/creators/{Storage.safe_filename(author, 60)}/{Storage.safe_filename(sub_name, 60)}"
            path = storage.resolve_rel(rel)
            if path:
                path.mkdir(parents=True, exist_ok=True)
        return True

    def backfill_creator_folders(self, *, storage: Any = None, distill_service: Any = None) -> int:
        """启动时幂等整理历史存量 B站视频：自动按博主（及已知合集）建立文件夹归档。"""
        rows = self.db.query(
            "SELECT id FROM sources WHERE platform='bilibili' AND COALESCE(TRIM(author), '') != '' "
            "AND id NOT IN ("
            "  SELECT cs.source_id FROM collection_sources cs "
            "  JOIN collections c ON c.id = cs.collection_id "
            "  WHERE c.kind IN ('creator', 'season', 'series', 'uncategorized')"
            ")"
        )
        organized = 0
        for r in rows:
            if self.auto_assign_source_creator_folder(r["id"], storage=storage):
                organized += 1
                if distill_service is not None:
                    try:
                        distill_service.relocate_source_documents(r["id"])
                    except Exception:
                        pass
        return organized

    def ensure_creator_subfolder(
        self,
        creator_col_id: str,
        mid: str,
        *,
        kind: str,
        group_id: str | None = None,
        name: str,
        description: str = "",
        cover_url: str | None = None,
    ) -> str:
        norm_kind = kind if kind in ("season", "series", "uncategorized") else "uncategorized"
        if norm_kind == "uncategorized":
            ext_key = f"bili:uncategorized:{mid}"
            clean_name = "未归类投稿"
        else:
            ext_key = f"bili:{norm_kind}:{mid}:{group_id}"
            clean_name = (name or "").strip() or (f"合集·{group_id}" if norm_kind == "season" else f"系列·{group_id}")
        meta: dict[str, Any] = {"mid": str(mid), "group_kind": norm_kind}
        if group_id:
            meta["group_id"] = str(group_id)
        if cover_url:
            meta["cover_url"] = cover_url
        return self.ensure_collection(
            ext_key,
            name=clean_name,
            description=description,
            parent_id=creator_col_id,
            kind=norm_kind,
            meta=meta,
        )

    def assign_source_to_creator_folder(
        self,
        source_id: str,
        creator_col_id: str,
        sub_col_id: str,
        *,
        sub_kind: str,
        creator_name: str,
        sub_name: str,
        mid: str,
        group_id: str | None = None,
    ) -> None:
        """把来源归入「博主 → 合集/系列/未归类投稿」，并同步更新来源 extra 元数据。"""
        self.add_sources_to_collection(sub_col_id, [source_id])
        # 如果明确归入了某个合集或系列，则从该博主的「未归类投稿」移除，避免重复归类
        if sub_kind in ("season", "series"):
            uncat = self.db.query_one(
                "SELECT id FROM collections WHERE external_key=?",
                (f"bili:uncategorized:{mid}",),
            )
            if uncat and uncat["id"] != sub_col_id:
                self.remove_source_from_collection(uncat["id"], source_id)
        extra = self.source_extra(source_id)
        # 已有合集/系列归属时，不被 uncategorized 反向覆盖主目录
        cur_kind = extra.get("folder_kind")
        if sub_kind == "uncategorized" and cur_kind in ("season", "series") and extra.get("creator_mid") == str(mid):
            return
        extra.update({
            "creator_mid": str(mid),
            "folder_creator": creator_name,
            "folder_group": sub_name,
            "folder_kind": sub_kind,
            "folder_creator_id": creator_col_id,
            "folder_group_id": sub_col_id,
        })
        if group_id:
            extra["folder_external_group_id"] = str(group_id)
        self.update_source(source_id, {"extra": extra})

    def _hydrate_collection(self, d: dict[str, Any], parent_names: dict[str, str] | None = None) -> dict[str, Any]:
        d["meta"] = self.db.loads(d.get("meta_json"), None)
        d["kind"] = d.get("kind") or "group"
        d["parent_id"] = d.get("parent_id")
        if d["parent_id"]:
            p_name = (parent_names or {}).get(d["parent_id"])
            if p_name is None:
                pr = self.db.query_one("SELECT name FROM collections WHERE id=?", (d["parent_id"],))
                p_name = pr["name"] if pr else ""
            d["display_name"] = f"{p_name} / {d['name']}" if p_name else d["name"]
        else:
            d["display_name"] = d["name"]
        return d

    def collection_effective_source_ids(self, cid: str) -> list[str]:
        """返回分组内全部来源 ID；若为父文件夹（如博主主文件夹），合并其全部子文件夹来源。"""
        child_ids = [
            r["id"] for r in self.db.query("SELECT id FROM collections WHERE parent_id=?", (cid,))
        ]
        target_ids = [cid, *child_ids]
        placeholders = ",".join("?" for _ in target_ids)
        rows = self.db.query(
            f"SELECT source_id FROM collection_sources WHERE collection_id IN ({placeholders}) "
            "ORDER BY rowid",
            tuple(target_ids),
        )
        seen: set[str] = set()
        out: list[str] = []
        for r in rows:
            sid = r["source_id"]
            if sid not in seen:
                seen.add(sid)
                out.append(sid)
        return out

    def list_collections(self) -> list[dict[str, Any]]:
        rows = [dict(r) for r in self.db.query("SELECT * FROM collections ORDER BY created_at DESC")]
        parent_names = {r["id"]: r["name"] for r in rows}
        out = []
        for d in rows:
            self._hydrate_collection(d, parent_names)
            d["source_ids"] = self.collection_effective_source_ids(d["id"])
            out.append(d)
        return out

    def get_collection(self, cid: str) -> dict[str, Any] | None:
        r = self.db.query_one("SELECT * FROM collections WHERE id=?", (cid,))
        if not r:
            return None
        d = self._hydrate_collection(dict(r))
        d["source_ids"] = self.collection_effective_source_ids(cid)
        return d

    def source_folder_map(self) -> dict[str, dict[str, Any]]:
        """批量查询每条来源的主归属文件夹信息（优先返回合集/系列，其次未归类投稿）。"""
        rows = self.db.query(
            "SELECT cs.source_id, c.id AS col_id, c.name AS col_name, c.kind AS col_kind, "
            "c.parent_id, p.name AS parent_name "
            "FROM collection_sources cs "
            "JOIN collections c ON c.id = cs.collection_id "
            "LEFT JOIN collections p ON p.id = c.parent_id "
            "ORDER BY cs.rowid"
        )
        priority = {"season": 4, "series": 3, "uncategorized": 2, "creator": 1, "group": 0}
        best: dict[str, tuple[int, dict[str, Any]]] = {}
        all_cols: dict[str, list[str]] = {}
        for r in rows:
            sid = r["source_id"]
            all_cols.setdefault(sid, []).append(r["col_id"])
            if r["parent_id"]:
                all_cols[sid].append(r["parent_id"])
            score = priority.get(r["col_kind"] or "group", 0)
            info = {
                "creator_id": r["parent_id"] if r["parent_id"] else (r["col_id"] if r["col_kind"] == "creator" else None),
                "creator_name": r["parent_name"] if r["parent_id"] else (r["col_name"] if r["col_kind"] == "creator" else None),
                "group_id": r["col_id"],
                "group_name": r["col_name"],
                "group_kind": r["col_kind"] or "group",
            }
            if sid not in best or score > best[sid][0]:
                best[sid] = (score, info)
        out: dict[str, dict[str, Any]] = {}
        for sid, (_, info) in best.items():
            info["collection_ids"] = list(dict.fromkeys(all_cols.get(sid, [])))
            out[sid] = info
        return out

    def folder_tree(self, storage_root: Any = None) -> dict[str, Any]:
        """构建前端两级文件夹树（博主主文件夹 -> 合集/系列/未归类投稿 + 自定义分组）。"""
        from .storage import Storage

        cols = [dict(r) for r in self.db.query("SELECT * FROM collections ORDER BY created_at DESC")]
        cs_rows = self.db.query("SELECT collection_id, source_id FROM collection_sources")
        doc_rows = self.db.query(
            "SELECT source_id, COUNT(*) AS n FROM knowledge_documents "
            "WHERE source_id IS NOT NULL GROUP BY source_id"
        )
        doc_by_src = {r["source_id"]: int(r["n"]) for r in doc_rows}
        # 统计每篇多来源综合文档涉及的全部 source_id，用于准确归入对应文件夹计数
        synth_ev_rows = self.db.query(
            "SELECT e.knowledge_document_id AS did, e.source_id "
            "FROM evidence e JOIN knowledge_documents d ON d.id = e.knowledge_document_id "
            "WHERE d.source_id IS NULL"
        )
        synth_sources: dict[str, set[str]] = {}
        for r in synth_ev_rows:
            synth_sources.setdefault(r["did"], set()).add(r["source_id"])

        total_sources = int((self.db.query_one("SELECT COUNT(*) FROM sources") or [0])[0])
        total_docs = int((self.db.query_one("SELECT COUNT(*) FROM knowledge_documents") or [0])[0])
        cover_rows = self.db.query(
            "SELECT id, cover_relpath, status FROM sources ORDER BY collected_at DESC"
        )
        cover_by_src = {r["id"]: r["cover_relpath"] for r in cover_rows if r["cover_relpath"]}
        status_by_src = {r["id"]: r["status"] for r in cover_rows}
        src_order = [r["id"] for r in cover_rows]

        direct_sids: dict[str, set[str]] = {}
        all_grouped_sids: set[str] = set()
        for r in cs_rows:
            direct_sids.setdefault(r["collection_id"], set()).add(r["source_id"])
            all_grouped_sids.add(r["source_id"])

        children_by_parent: dict[str, list[dict[str, Any]]] = {}
        for c in cols:
            if c.get("parent_id"):
                children_by_parent.setdefault(c["parent_id"], []).append(c)

        kind_order = {"season": 0, "series": 1, "uncategorized": 2, "group": 3}

        def _doc_count(sids: set[str]) -> int:
            base = sum(doc_by_src.get(sid, 0) for sid in sids)
            if not sids or not synth_sources:
                return base
            extra_synth = sum(1 for ev_sids in synth_sources.values() if ev_sids and ev_sids.issubset(sids))
            return base + extra_synth

        def _preview_covers(sids: set[str]) -> list[str]:
            covers: list[str] = []
            for sid in src_order:
                if sid in sids and sid in cover_by_src:
                    covers.append(cover_by_src[sid])
                    if len(covers) >= 4:
                        break
            return covers

        def _failed_count(sids: set[str]) -> int:
            return sum(1 for sid in sids if status_by_src.get(sid) == "parse_failed")

        creators = []
        custom_groups = []
        for c in cols:
            if c.get("parent_id"):
                continue
            kind = c.get("kind") or "group"
            meta = self.db.loads(c.get("meta_json"), None)
            if kind == "creator":
                creator_safe = Storage.safe_filename(c["name"], 60)
                kids_raw = children_by_parent.get(c["id"], [])
                kids_raw.sort(key=lambda x: (kind_order.get(x.get("kind") or "group", 9), x["name"]))
                union_sids = set(direct_sids.get(c["id"], set()))
                children_out = []
                for k in kids_raw:
                    k_sids = set(direct_sids.get(k["id"], set()))
                    union_sids |= k_sids
                    k_safe = Storage.safe_filename(k["name"], 60)
                    children_out.append({
                        "id": k["id"],
                        "parent_id": c["id"],
                        "name": k["name"],
                        "kind": k.get("kind") or "group",
                        "external_key": k.get("external_key"),
                        "description": k.get("description") or "",
                        "meta": self.db.loads(k.get("meta_json"), None),
                        "source_count": len(k_sids),
                        "document_count": _doc_count(k_sids),
                        "failed_count": _failed_count(k_sids),
                        "preview_covers": _preview_covers(k_sids),
                        "disk_relpath": f"knowledge/creators/{creator_safe}/{k_safe}",
                        "created_at": k["created_at"],
                    })
                creators.append({
                    "id": c["id"],
                    "parent_id": None,
                    "name": c["name"],
                    "kind": "creator",
                    "external_key": c.get("external_key"),
                    "description": c.get("description") or "",
                    "meta": meta,
                    "source_count": len(union_sids),
                    "document_count": _doc_count(union_sids),
                    "failed_count": _failed_count(union_sids),
                    "preview_covers": _preview_covers(union_sids),
                    "disk_relpath": f"knowledge/creators/{creator_safe}",
                    "created_at": c["created_at"],
                    "children": children_out,
                })
            else:
                g_sids = set(direct_sids.get(c["id"], set()))
                custom_groups.append({
                    "id": c["id"],
                    "parent_id": None,
                    "name": c["name"],
                    "kind": kind,
                    "external_key": c.get("external_key"),
                    "description": c.get("description") or "",
                    "meta": meta,
                    "source_count": len(g_sids),
                    "document_count": _doc_count(g_sids),
                    "failed_count": _failed_count(g_sids),
                    "preview_covers": _preview_covers(g_sids),
                    "disk_relpath": None,
                    "created_at": c["created_at"],
                    "children": [],
                })

        # 按素材数降序排列博主文件夹，常用的在最前
        creators.sort(key=lambda x: (-x["source_count"], x["name"]))

        ungrouped_src_rows = self.db.query(
            "SELECT id FROM sources WHERE id NOT IN (SELECT DISTINCT source_id FROM collection_sources)"
        )
        ungrouped_sids = {r["id"] for r in ungrouped_src_rows}
        ungrouped_single_docs = sum(doc_by_src.get(sid, 0) for sid in ungrouped_sids)
        no_src_docs = int((self.db.query_one(
            "SELECT COUNT(*) FROM knowledge_documents WHERE source_id IS NULL"
        ) or [0])[0])
        creators_root = str((storage_root / "knowledge" / "creators")) if storage_root else "knowledge/creators"
        return {
            "creators": creators,
            "custom_groups": custom_groups,
            "ungrouped_source_count": len(ungrouped_sids),
            "ungrouped_document_count": ungrouped_single_docs + no_src_docs,
            "ungrouped_preview_covers": _preview_covers(ungrouped_sids),
            "total_sources": total_sources,
            "total_documents": total_docs,
            "knowledge_creators_root": creators_root,
        }

    def add_sources_to_collection(self, cid: str, source_ids: list[str]) -> int:
        ts = now_iso()
        n = 0
        with self.db._lock, self.db._conn:
            for sid in source_ids:
                cur = self.db._conn.execute(
                    "INSERT OR IGNORE INTO collection_sources(collection_id, source_id, added_at) "
                    "VALUES(?,?,?)", (cid, sid, ts))
                n += cur.rowcount
            self.db._conn.execute(
                "UPDATE collections SET updated_at=? WHERE id=?", (ts, cid))
        return n

    def remove_source_from_collection(self, cid: str, sid: str) -> None:
        self.db.execute(
            "DELETE FROM collection_sources WHERE collection_id=? AND source_id=?", (cid, sid))

    def update_collection(self, cid: str, *, name: str | None = None,
                          description: str | None = None,
                          source_ids: list[str] | None = None) -> bool:
        if not self.get_collection(cid):
            return False
        ts = now_iso()
        with self.db._lock, self.db._conn:
            sets, params = ["updated_at=?"], [ts]
            if name is not None:
                sets.append("name=?"); params.append(name)
            if description is not None:
                sets.append("description=?"); params.append(description)
            params.append(cid)
            self.db._conn.execute(
                f"UPDATE collections SET {', '.join(sets)} WHERE id=?", tuple(params)
            )
            if source_ids is not None:
                self.db._conn.execute("DELETE FROM collection_sources WHERE collection_id=?", (cid,))
                for sid in source_ids:
                    self.db._conn.execute(
                        "INSERT OR IGNORE INTO collection_sources(collection_id, source_id, added_at) "
                        "VALUES(?,?,?)", (cid, sid, ts),
                    )
        return True

    def delete_collection(self, cid: str) -> bool:
        r = self.db.query_one("SELECT id FROM collections WHERE id=?", (cid,))
        if not r:
            return False
        self.db.execute("DELETE FROM collections WHERE id=?", (cid,))
        return True
