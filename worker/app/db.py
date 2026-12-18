"""SQLite 数据库：Schema、迁移与全部查询（方案 §6.3 / §6.4）。

设计要点：
- 单文件 knowledge_distiller.sqlite，WAL 模式；
- 全文检索使用 FTS5 trigram 分词（原生支持中文子串匹配），短词 (<3 字) 自动回退 LIKE；
- 检索摘要经过 HTML 转义后再包裹 <mark>，防止存储型 XSS；
- 所有时间戳使用 UTC ISO8601 字符串；
- 任务表持久化，重启后可恢复（running -> queued）。
"""
from __future__ import annotations

import html
import json
import logging
import re
import sqlite3
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .config import SCHEMA_VERSION

logger = logging.getLogger(__name__)
_MARK_START = "\x01"
_MARK_END = "\x02"


def now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"

SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS settings (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS sources (
    id TEXT PRIMARY KEY,
    source_type TEXT NOT NULL,            -- article / video / audio / document / local_file
    platform TEXT NOT NULL,               -- bilibili / web / local / other
    original_url TEXT,
    canonical_url TEXT,
    title TEXT NOT NULL DEFAULT '',
    author TEXT,
    description TEXT,
    cover_relpath TEXT,
    duration_ms INTEGER,
    published_at TEXT,
    collected_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    tags TEXT NOT NULL DEFAULT '[]',      -- JSON array
    note TEXT DEFAULT '',
    status TEXT NOT NULL DEFAULT 'collected',
                                          -- collected / parsing / parsed / parse_failed
                                          -- distilling / distilled / export_failed
    parse_error TEXT,
    content_hash TEXT,
    extra TEXT NOT NULL DEFAULT '{}'      -- JSON（平台相关元数据）
);
CREATE INDEX IF NOT EXISTS idx_sources_status ON sources(status);
CREATE INDEX IF NOT EXISTS idx_sources_url ON sources(original_url);

CREATE TABLE IF NOT EXISTS content_assets (
    id TEXT PRIMARY KEY,
    source_id TEXT NOT NULL REFERENCES sources(id) ON DELETE CASCADE,
    asset_type TEXT NOT NULL,             -- transcript / subtitle / audio / original_video
                                          -- keyframe / ocr / article_body
    file_relpath TEXT,
    text_content TEXT,
    mime_type TEXT,
    language TEXT,
    size_bytes INTEGER,
    checksum TEXT,
    origin TEXT NOT NULL DEFAULT 'platform',  -- platform / asr / user_import / generated
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_assets_source ON content_assets(source_id);

CREATE TABLE IF NOT EXISTS segments (
    id TEXT PRIMARY KEY,
    source_id TEXT NOT NULL REFERENCES sources(id) ON DELETE CASCADE,
    sequence INTEGER NOT NULL,
    start_ms INTEGER,
    end_ms INTEGER,
    text TEXT NOT NULL,
    speaker TEXT,
    page_number INTEGER,
    section_title TEXT,
    source_locator TEXT
);
CREATE INDEX IF NOT EXISTS idx_segments_source ON segments(source_id, sequence);

CREATE TABLE IF NOT EXISTS keyframes (
    id TEXT PRIMARY KEY,
    source_id TEXT NOT NULL REFERENCES sources(id) ON DELETE CASCADE,
    segment_id TEXT,
    timestamp_ms INTEGER,
    file_relpath TEXT,
    width INTEGER,
    height INTEGER,
    ocr_text TEXT,
    visual_description TEXT,
    relevance_score REAL,
    is_selected INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_keyframes_source ON keyframes(source_id);

CREATE TABLE IF NOT EXISTS distillation_jobs (
    id TEXT PRIMARY KEY,
    mode TEXT NOT NULL,                   -- single / multi_source
    job_type TEXT NOT NULL,               -- distill_single / distill_multi_source / resolve_metadata
                                          -- fetch_subtitle / parse / export_document
    status TEXT NOT NULL DEFAULT 'queued',-- queued / running / paused / completed / failed / cancelled
    priority INTEGER NOT NULL DEFAULT 5,
    input_source_ids TEXT NOT NULL DEFAULT '[]',   -- JSON array
    topic TEXT,
    audience TEXT,
    questions TEXT,
    selected_outputs TEXT NOT NULL DEFAULT '[]',   -- JSON array
    model_provider TEXT,
    model_name TEXT,
    prompt_version TEXT,
    stage TEXT,                           -- 当前阶段（给任务中心展示）
    progress_note TEXT,
    started_at TEXT,
    completed_at TEXT,
    error_message TEXT,
    created_at TEXT NOT NULL,
    meta_json TEXT                        -- 结构化任务扩展数据（如 creator_batch 明细）
);
CREATE INDEX IF NOT EXISTS idx_jobs_status ON distillation_jobs(status, priority);

CREATE TABLE IF NOT EXISTS knowledge_documents (
    id TEXT PRIMARY KEY,
    source_id TEXT,                       -- 单条蒸馏来源（综合文档为空）
    job_id TEXT,
    document_type TEXT NOT NULL,          -- summary / transcript / deep_dive / learning_guide / synthesis
    title TEXT NOT NULL,
    markdown_relpath TEXT,
    structured_json TEXT,                 -- JSON
    summary_text TEXT NOT NULL DEFAULT '',
    markdown_content TEXT NOT NULL DEFAULT '',
    version INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_docs_source ON knowledge_documents(source_id);
CREATE INDEX IF NOT EXISTS idx_docs_type ON knowledge_documents(document_type);

CREATE TABLE IF NOT EXISTS evidence (
    id TEXT PRIMARY KEY,
    knowledge_document_id TEXT NOT NULL REFERENCES knowledge_documents(id) ON DELETE CASCADE,
    knowledge_block_id TEXT,              -- 文档内章节标识
    source_id TEXT NOT NULL,
    segment_id TEXT,
    keyframe_id TEXT,
    evidence_type TEXT NOT NULL,          -- quote / paraphrase / timestamp / image / ai_inference
    quote TEXT,
    confidence REAL
);
CREATE INDEX IF NOT EXISTS idx_evidence_doc ON evidence(knowledge_document_id);

CREATE TABLE IF NOT EXISTS collections (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    description TEXT DEFAULT '',
    parent_id TEXT REFERENCES collections(id) ON DELETE CASCADE,
    kind TEXT NOT NULL DEFAULT 'group',   -- group / creator / season / series / uncategorized
    external_key TEXT,                    -- 幂等外键，如 bili:creator:{mid} / bili:season:{mid}:{sid}
    meta_json TEXT,                       -- 扩展元数据 JSON
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS collection_sources (
    collection_id TEXT NOT NULL REFERENCES collections(id) ON DELETE CASCADE,
    source_id TEXT NOT NULL REFERENCES sources(id) ON DELETE CASCADE,
    added_at TEXT NOT NULL,
    PRIMARY KEY (collection_id, source_id)
);

CREATE TABLE IF NOT EXISTS queue_state (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
"""

FTS_SCHEMA = """
CREATE VIRTUAL TABLE IF NOT EXISTS fts_sources USING fts5(
    title, description, tags, content='sources', content_rowid='rowid', tokenize='trigram'
);
CREATE VIRTUAL TABLE IF NOT EXISTS fts_segments USING fts5(
    text, content='segments', content_rowid='rowid', tokenize='trigram'
);
CREATE VIRTUAL TABLE IF NOT EXISTS fts_documents USING fts5(
    title, summary_text, markdown_content,
    content='knowledge_documents', content_rowid='rowid', tokenize='trigram'
);
CREATE TRIGGER IF NOT EXISTS sources_ai AFTER INSERT ON sources BEGIN
    INSERT INTO fts_sources(rowid, title, description, tags)
    VALUES (new.rowid, new.title, new.description, new.tags);
END;
CREATE TRIGGER IF NOT EXISTS sources_ad AFTER DELETE ON sources BEGIN
    INSERT INTO fts_sources(fts_sources, rowid, title, description, tags)
    VALUES ('delete', old.rowid, old.title, old.description, old.tags);
END;
CREATE TRIGGER IF NOT EXISTS sources_au AFTER UPDATE ON sources BEGIN
    INSERT INTO fts_sources(fts_sources, rowid, title, description, tags)
    VALUES ('delete', old.rowid, old.title, old.description, old.tags);
    INSERT INTO fts_sources(rowid, title, description, tags)
    VALUES (new.rowid, new.title, new.description, new.tags);
END;
CREATE TRIGGER IF NOT EXISTS segments_ai AFTER INSERT ON segments BEGIN
    INSERT INTO fts_segments(rowid, text) VALUES (new.rowid, new.text);
END;
CREATE TRIGGER IF NOT EXISTS segments_ad AFTER DELETE ON segments BEGIN
    INSERT INTO fts_segments(fts_segments, rowid, text)
    VALUES ('delete', old.rowid, old.text);
END;
CREATE TRIGGER IF NOT EXISTS segments_au AFTER UPDATE ON segments BEGIN
    INSERT INTO fts_segments(fts_segments, rowid, text)
    VALUES ('delete', old.rowid, old.text);
    INSERT INTO fts_segments(rowid, text) VALUES (new.rowid, new.text);
END;
CREATE TRIGGER IF NOT EXISTS documents_ai AFTER INSERT ON knowledge_documents BEGIN
    INSERT INTO fts_documents(rowid, title, summary_text, markdown_content)
    VALUES (new.rowid, new.title, new.summary_text, new.markdown_content);
END;
CREATE TRIGGER IF NOT EXISTS documents_ad AFTER DELETE ON knowledge_documents BEGIN
    INSERT INTO fts_documents(fts_documents, rowid, title, summary_text, markdown_content)
    VALUES ('delete', old.rowid, old.title, old.summary_text, old.markdown_content);
END;
CREATE TRIGGER IF NOT EXISTS documents_au AFTER UPDATE ON knowledge_documents BEGIN
    INSERT INTO fts_documents(fts_documents, rowid, title, summary_text, markdown_content)
    VALUES ('delete', old.rowid, old.title, old.summary_text, old.markdown_content);
    INSERT INTO fts_documents(rowid, title, summary_text, markdown_content)
    VALUES (new.rowid, new.title, new.summary_text, new.markdown_content);
END;
"""


def new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:12]}"


class Database:
    """线程安全的 SQLite 封装（WAL + busy_timeout）。"""

    def __init__(self, db_path: str | Path) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(
            str(self.db_path), check_same_thread=False, timeout=15
        )
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA journal_mode=WAL")
        self._conn.execute("PRAGMA foreign_keys=ON")
        self._conn.execute("PRAGMA busy_timeout=10000")
        self._migrate()

    # ---------- 基础 ----------
    def _ensure_column(self, table: str, col: str, ddl: str) -> None:
        cols = {r["name"] for r in self._conn.execute(f"PRAGMA table_info({table})").fetchall()}
        if col not in cols:
            self._conn.execute(f"ALTER TABLE {table} ADD COLUMN {ddl}")

    def _migrate(self) -> None:
        with self._lock, self._conn:
            self._conn.executescript(SCHEMA)
            self._ensure_column("distillation_jobs", "meta_json", "meta_json TEXT")
            self._ensure_column("knowledge_documents", "summary_text", "summary_text TEXT NOT NULL DEFAULT ''")
            self._ensure_column("knowledge_documents", "markdown_content", "markdown_content TEXT NOT NULL DEFAULT ''")
            self._ensure_column("collections", "parent_id", "parent_id TEXT REFERENCES collections(id) ON DELETE CASCADE")
            self._ensure_column("collections", "kind", "kind TEXT NOT NULL DEFAULT 'group'")
            self._ensure_column("collections", "external_key", "external_key TEXT")
            self._ensure_column("collections", "meta_json", "meta_json TEXT")
            self._conn.execute("CREATE INDEX IF NOT EXISTS idx_collections_parent ON collections(parent_id)")
            self._conn.execute(
                "CREATE UNIQUE INDEX IF NOT EXISTS idx_collections_ext_key "
                "ON collections(external_key) WHERE external_key IS NOT NULL"
            )

            # 检查 FTS5 是否已升级为 trigram + 全文索引
            fts_doc_sql = self._conn.execute(
                "SELECT sql FROM sqlite_master WHERE type='table' AND name='fts_documents'"
            ).fetchone()
            need_rebuild = (
                fts_doc_sql is None
                or "trigram" not in (fts_doc_sql["sql"] or "").lower()
                or "markdown_content" not in (fts_doc_sql["sql"] or "")
            )
            if need_rebuild:
                for trig in (
                    "sources_ai", "sources_ad", "sources_au",
                    "segments_ai", "segments_ad", "segments_au",
                    "documents_ai", "documents_ad", "documents_au",
                ):
                    self._conn.execute(f"DROP TRIGGER IF EXISTS {trig}")
                for tbl in ("fts_sources", "fts_segments", "fts_documents"):
                    self._conn.execute(f"DROP TABLE IF EXISTS {tbl}")
                self._conn.executescript(FTS_SCHEMA)
                self._conn.execute("INSERT INTO fts_sources(fts_sources) VALUES('rebuild')")
                self._conn.execute("INSERT INTO fts_segments(fts_segments) VALUES('rebuild')")
                self._conn.execute("INSERT INTO fts_documents(fts_documents) VALUES('rebuild')")
            else:
                self._conn.executescript(FTS_SCHEMA)

            self._conn.execute(
                "INSERT INTO meta(key, value) VALUES('schema_version', ?) "
                "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                (str(SCHEMA_VERSION),),
            )

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    # ---------- 通用 ----------
    def execute(self, sql: str, params: tuple | dict = ()) -> None:
        with self._lock, self._conn:
            self._conn.execute(sql, params)

    def query(self, sql: str, params: tuple | dict = ()) -> list[sqlite3.Row]:
        with self._lock:
            return self._conn.execute(sql, params).fetchall()

    def query_one(self, sql: str, params: tuple | dict = ()) -> sqlite3.Row | None:
        with self._lock:
            return self._conn.execute(sql, params).fetchone()

    # ---------- 设置 ----------
    def get_settings(self) -> dict[str, str]:
        rows = self.query("SELECT key, value FROM settings")
        return {r["key"]: r["value"] for r in rows}

    def set_settings(self, items: dict[str, str]) -> None:
        with self._lock, self._conn:
            for k, v in items.items():
                self._conn.execute(
                    "INSERT INTO settings(key, value) VALUES(?, ?) "
                    "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                    (k, str(v)),
                )

    # ---------- 任务恢复（方案 §6.4） ----------
    def recover_running_jobs(self) -> int:
        """应用启动时把 running 任务标记回 queued，避免僵尸状态。"""
        with self._lock, self._conn:
            cur = self._conn.execute(
                "UPDATE distillation_jobs SET status='queued', stage=NULL "
                "WHERE status='running'"
            )
            return cur.rowcount

    # ---------- FTS ----------
    @staticmethod
    def _safe_snippet_from_marked(raw: str | None) -> str:
        """对带哨兵标记的片段做 HTML 转义并还原 <mark>，彻底消除 XSS。"""
        if not raw:
            return ""
        escaped = html.escape(raw, quote=True)
        return escaped.replace(_MARK_START, "<mark>").replace(_MARK_END, "</mark>")

    @staticmethod
    def _make_like_snippet(text: str | None, query: str, radius: int = 40) -> str:
        text = text or ""
        if not text:
            return ""
        idx = text.lower().find(query.lower())
        if idx < 0:
            return html.escape(text[:80], quote=True)
        start = max(0, idx - radius)
        end = min(len(text), idx + len(query) + radius)
        prefix = "…" if start > 0 else ""
        suffix = "…" if end < len(text) else ""
        before = html.escape(text[start:idx], quote=True)
        hit = html.escape(text[idx:idx + len(query)], quote=True)
        after = html.escape(text[idx + len(query):end], quote=True)
        return f"{prefix}{before}<mark>{hit}</mark>{after}{suffix}"

    def search(self, q: str, limit: int = 50) -> list[dict[str, Any]]:
        """跨 sources/segments/documents 全文检索，支持中文与英文子串。"""
        q = (q or "").strip()
        if not q:
            return []
        limit = max(1, min(int(limit), 200))
        results: list[dict[str, Any]] = []
        safe = q.replace('"', '""')
        use_fts = len(q) >= 3
        with self._lock:
            if use_fts:
                try:
                    for r in self._conn.execute(
                        "SELECT s.id, s.title, s.platform, s.status, "
                        "snippet(fts_sources, -1, ?, ?, '…', 12) AS snip "
                        "FROM fts_sources JOIN sources s ON s.rowid = fts_sources.rowid "
                        "WHERE fts_sources MATCH ? LIMIT ?",
                        (_MARK_START, _MARK_END, f'"{safe}"', limit),
                    ):
                        results.append({
                            "kind": "source", "id": r["id"], "title": r["title"],
                            "platform": r["platform"], "status": r["status"],
                            "snippet": self._safe_snippet_from_marked(r["snip"]),
                        })
                    for r in self._conn.execute(
                        "SELECT seg.source_id, s.title, "
                        "snippet(fts_segments, 0, ?, ?, '…', 12) AS snip "
                        "FROM fts_segments JOIN segments seg ON seg.rowid = fts_segments.rowid "
                        "JOIN sources s ON s.id = seg.source_id "
                        "WHERE fts_segments MATCH ? LIMIT ?",
                        (_MARK_START, _MARK_END, f'"{safe}"', limit),
                    ):
                        results.append({
                            "kind": "segment", "source_id": r["source_id"],
                            "title": r["title"],
                            "snippet": self._safe_snippet_from_marked(r["snip"]),
                        })
                    for r in self._conn.execute(
                        "SELECT d.id, d.title, d.document_type, "
                        "snippet(fts_documents, -1, ?, ?, '…', 12) AS snip "
                        "FROM fts_documents JOIN knowledge_documents d "
                        "ON d.rowid = fts_documents.rowid "
                        "WHERE fts_documents MATCH ? LIMIT ?",
                        (_MARK_START, _MARK_END, f'"{safe}"', limit),
                    ):
                        results.append({
                            "kind": "document", "id": r["id"], "title": r["title"],
                            "document_type": r["document_type"],
                            "snippet": self._safe_snippet_from_marked(r["snip"]),
                        })
                except sqlite3.OperationalError as e:
                    logger.warning("FTS5 search failed, falling back to LIKE: %s", e)

            # 短查询（<3 字符）或 FTS 无结果时做 LIKE 子串兜底
            if not use_fts or not results:
                esc_like = q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
                like = f"%{esc_like}%"
                for r in self._conn.execute(
                    "SELECT id, title, platform, status, description FROM sources "
                    "WHERE title LIKE ? ESCAPE '\\' OR COALESCE(description,'') LIKE ? ESCAPE '\\' "
                    "OR tags LIKE ? ESCAPE '\\' LIMIT ?",
                    (like, like, like, limit),
                ):
                    text = r["title"] if q.lower() in (r["title"] or "").lower() else (r["description"] or r["title"])
                    results.append({
                        "kind": "source", "id": r["id"], "title": r["title"],
                        "platform": r["platform"], "status": r["status"],
                        "snippet": self._make_like_snippet(text, q),
                    })
                for r in self._conn.execute(
                    "SELECT seg.source_id, s.title, seg.text FROM segments seg "
                    "JOIN sources s ON s.id = seg.source_id "
                    "WHERE seg.text LIKE ? ESCAPE '\\' LIMIT ?",
                    (like, limit),
                ):
                    results.append({
                        "kind": "segment", "source_id": r["source_id"],
                        "title": r["title"],
                        "snippet": self._make_like_snippet(r["text"], q),
                    })
                for r in self._conn.execute(
                    "SELECT id, title, document_type, summary_text, markdown_content "
                    "FROM knowledge_documents "
                    "WHERE title LIKE ? ESCAPE '\\' OR summary_text LIKE ? ESCAPE '\\' "
                    "OR markdown_content LIKE ? ESCAPE '\\' LIMIT ?",
                    (like, like, like, limit),
                ):
                    blob = r["summary_text"] if q.lower() in (r["summary_text"] or "").lower() else (
                        r["markdown_content"] if q.lower() in (r["markdown_content"] or "").lower() else r["title"]
                    )
                    results.append({
                        "kind": "document", "id": r["id"], "title": r["title"],
                        "document_type": r["document_type"],
                        "snippet": self._make_like_snippet(blob, q),
                    })
        return results[:limit]

    # ---------- 统计（工作台，全部来自真实数据） ----------
    def stats(self) -> dict[str, Any]:
        def count(sql: str, params: tuple = ()) -> int:
            r = self.query_one(sql, params)
            return int(r[0]) if r else 0

        by_status_rows = self.query("SELECT status, COUNT(*) AS n FROM sources GROUP BY status")
        return {
            "total_sources": count("SELECT COUNT(*) FROM sources"),
            "total_documents": count("SELECT COUNT(*) FROM knowledge_documents"),
            "total_segments": count("SELECT COUNT(*) FROM segments"),
            "sources_by_status": {r["status"]: r["n"] for r in by_status_rows},
            "active_jobs": count(
                "SELECT COUNT(*) FROM distillation_jobs WHERE status IN ('queued','running')"),
            "failed_jobs": count(
                "SELECT COUNT(*) FROM distillation_jobs WHERE status='failed'"),
            "collections": count("SELECT COUNT(*) FROM collections"),
        }

    # ---------- JSON 辅助 ----------
    @staticmethod
    def loads(raw: str | None, default: Any = None) -> Any:
        if raw is None or raw == "":
            return default
        try:
            return json.loads(raw)
        except (TypeError, ValueError):
            return default
