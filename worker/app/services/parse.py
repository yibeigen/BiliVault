"""内容解析服务：把各来源统一转成 Source + ContentAsset + Segment（方案 §4.2）。"""
from __future__ import annotations

import hashlib
import re
from pathlib import Path
from typing import Any

from ..adapters import local
from ..adapters.article_adapter import ArticleAdapter, ArticleError
from ..adapters.bilibili import BilibiliAdapter, BilibiliError
from ..adapters.http_client import FetchError, fetch_bytes
from ..adapters.media import MediaError, download_media
from ..adapters.subtitles import parse_plain_text, parse_subtitle_file, segments_to_text
from ..db import Database, now_iso
from ..repo import Repo
from ..settings import Settings
from ..storage import Storage
from .asr import ASRError, ASRService

URL_RE = re.compile(r"https?://[^\s<>\"'）)。，；、\]】]+")
BARE_BV_RE = re.compile(r"(?<![A-Za-z0-9/])(BV[0-9A-Za-z]{10})(?![A-Za-z0-9])")


class ParseError(Exception):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


def extract_urls(text: str) -> list[str]:
    """从任意文本中识别 URL 或裸 BV 号（批量粘贴 / TXT / CSV 共用）。"""
    urls: list[str] = []
    seen = set()
    raw = text or ""
    for m in URL_RE.finditer(raw):
        u = m.group(0).rstrip(".,;:!?")
        # 去掉末尾中文标点
        u = u.rstrip("、。，；：！？）】")
        if u and u not in seen:
            seen.add(u)
            urls.append(u)
    # 补充识别裸粘贴的 B站 BV 号（如 BV1iVKY6NEFh）
    for m in BARE_BV_RE.finditer(raw):
        bvid = m.group(1)
        if any(bvid in existing for existing in urls):
            continue
        u = f"https://www.bilibili.com/video/{bvid}"
        if u not in seen:
            seen.add(u)
            urls.append(u)
    return urls


def detect_platform(url: str) -> str:
    low = url.lower()
    if BilibiliAdapter.can_handle(url):
        return "bilibili"
    if low.startswith("http"):
        return "web"
    return "other"


class ParseService:
    def __init__(self, db: Database, repo: Repo, storage: Storage, settings: Settings) -> None:
        self.db = db
        self.repo = repo
        self.storage = storage
        self.settings = settings
        self.asr = ASRService(settings, storage)
        self._bili_adapter: BilibiliAdapter | None = None
        self._bili_cookie_cached: str | None = None

    # ================= 入口：URL =================
    def preview_url(self, url: str) -> dict[str, Any]:
        """只解析元数据，不写入数据库（采集页预览）。"""
        url = url.strip()
        platform = detect_platform(url)
        try:
            if platform == "bilibili":
                adapter = self._bilibili()
                meta = adapter.resolve_metadata(url)
                meta["platform"] = "bilibili"
                meta["source_type"] = "video"
                meta["capabilities"] = adapter.capabilities()
            else:
                meta = dict(ArticleAdapter().resolve_metadata(url))
                meta["platform"] = "web"
                meta["source_type"] = "article"
                meta["capabilities"] = ArticleAdapter.capabilities()
            meta["duplicate"] = self.repo.url_exists(url) is not None
            meta["url"] = url
            return meta
        except (BilibiliError, ArticleError, FetchError) as e:
            raise ParseError(getattr(e, "code", "PREVIEW_FAILED"),
                             getattr(e, "message", str(e))) from e

    # ================= 入口：创建 Source =================
    def create_source_from_url(self, url: str, *, fetch_now: bool = True) -> dict[str, Any]:
        url = url.strip()
        platform = detect_platform(url)
        dup = self.repo.url_exists(url)
        if dup:
            return {"id": dup["id"], "duplicate": True, "status": dup["status"],
                    "title": dup["title"]}
        meta: dict[str, Any] = {}
        error: str | None = None
        if fetch_now:
            try:
                meta = self.preview_url(url)
            except ParseError as e:
                error = f"{e.code}: {e.message}"
                meta = {"title": url, "platform": platform,
                        "source_type": "video" if platform == "bilibili" else "article"}
        else:
            meta = {"title": url, "platform": platform,
                    "source_type": "video" if platform == "bilibili" else "article"}

        sid = self.repo.create_source({
            "source_type": meta.get("source_type", "article"),
            "platform": meta.get("platform", platform),
            "original_url": url,
            "canonical_url": meta.get("canonical_url") or url,
            "title": meta.get("title") or url,
            "author": meta.get("author"),
            "description": meta.get("description"),
            "duration_ms": meta.get("duration_ms"),
            "published_at": meta.get("published_at"),
            "extra": meta.get("extra") or {},
            "status": "parse_failed" if error else "collected",
            "parse_error": error,
        })
        # 封面：B站封面顺手缓存
        cover = meta.get("cover_url")
        if cover:
            self._cache_cover(sid, cover)
        # B站视频自动按「博主主文件夹 → 合集 / 未归类投稿」归档
        if (meta.get("platform") or platform) == "bilibili" and meta.get("author"):
            try:
                self.repo.auto_assign_source_creator_folder(sid, storage=self.storage)
            except Exception:
                pass
        return {"id": sid, "duplicate": False, "title": meta.get("title"),
                "status": "parse_failed" if error else "collected", "error": error}

    def upsert_source_from_catalog_item(
        self,
        item: dict[str, Any],
        *,
        cache_cover: bool = True,
    ) -> dict[str, Any]:
        """用博主清单/合集接口已拿到的元数据快速入库（不额外请求单视频 API_VIEW）。"""
        url = (item.get("url") or "").strip()
        if not url:
            raise ParseError("NO_URL", "视频条目缺少链接")
        dup = self.repo.url_exists(url)
        if dup:
            # 若原记录缺少标题或作者，顺手补全
            row = self.repo.get_source(dup["id"])
            patch: dict[str, Any] = {}
            if row and (not row["title"] or row["title"] == url) and item.get("title"):
                patch["title"] = item["title"]
            if row and not row["author"] and item.get("author"):
                patch["author"] = item["author"]
            if row and not row["duration_ms"] and item.get("duration_ms"):
                patch["duration_ms"] = item["duration_ms"]
            if row and not row["published_at"] and item.get("published_at"):
                patch["published_at"] = item["published_at"]
            if patch:
                self.repo.update_source(dup["id"], patch)
            if row and not row["cover_relpath"] and cache_cover and item.get("cover_url"):
                self._cache_cover(dup["id"], item["cover_url"])
            return {
                "id": dup["id"],
                "duplicate": True,
                "status": dup["status"],
                "title": patch.get("title") or dup["title"],
            }

        extra: dict[str, Any] = {}
        if item.get("bvid"):
            extra["bvid"] = item["bvid"]
        if item.get("cover_url"):
            extra["cover_url"] = item["cover_url"]
        if item.get("play") is not None:
            extra["play"] = item["play"]

        sid = self.repo.create_source({
            "source_type": "video",
            "platform": "bilibili",
            "original_url": url,
            "canonical_url": url,
            "title": item.get("title") or url,
            "author": item.get("author"),
            "description": item.get("description") or "",
            "duration_ms": item.get("duration_ms"),
            "published_at": item.get("published_at"),
            "extra": extra,
            "status": "collected",
        })
        if cache_cover and item.get("cover_url"):
            self._cache_cover(sid, item["cover_url"])
        return {
            "id": sid,
            "duplicate": False,
            "title": item.get("title") or url,
            "status": "collected",
            "error": None,
        }

    def resolve_source_folder_dirs(self, source: Any) -> tuple[str, str] | None:
        """解析来源对应的磁盘两级安全目录名：(博主目录, 合集/系列/未归类目录)。"""
        extra = self.db.loads(source["extra"], {}) if isinstance(source["extra"], str) else (source["extra"] or {})
        creator = (extra.get("folder_creator") or "").strip()
        group = (extra.get("folder_group") or "").strip()
        if not creator:
            fmap = self.repo.source_folder_map()
            info = fmap.get(source["id"])
            if info and info.get("creator_name"):
                creator = info["creator_name"]
                group = info.get("group_name") or "未归类投稿"
        if not creator:
            return None
        c_dir = Storage.safe_filename(creator, 60)
        g_dir = Storage.safe_filename(group or "未归类投稿", 60)
        return (c_dir, g_dir)

    def ensure_creator_disk_dir(self, creator_name: str, group_name: str | None = None) -> str:
        """在本地 knowledge/creators/ 下创建真实的「博主/合集」文件夹并返回相对路径。"""
        c_dir = Storage.safe_filename(creator_name, 60)
        if group_name:
            g_dir = Storage.safe_filename(group_name, 60)
            rel = f"knowledge/creators/{c_dir}/{g_dir}"
        else:
            rel = f"knowledge/creators/{c_dir}"
        path = self.storage.resolve_rel(rel)
        if path:
            path.mkdir(parents=True, exist_ok=True)
        return rel

    def create_source_from_text(self, title: str, text: str, *, tags: list[str] | None = None) -> str:
        sid = self.repo.create_source({
            "source_type": "article", "platform": "local", "title": title,
            "tags": tags or [], "original_url": None,
        })
        from ..adapters.subtitles import parse_plain_text
        segs = parse_plain_text(text)
        self.repo.replace_segments(sid, segs)
        self.repo.add_asset(sid, "article_body", text_content=text, origin="user_import")
        self.repo.update_source(sid, {"status": "parsed"})
        return sid

    def import_local_file(self, filename: str, data: bytes) -> dict[str, Any]:
        """导入本地文件：落盘 -> 按类型解析 -> 建 Segment。"""
        kind = local.classify(filename)
        safe = Storage.safe_filename(Path(filename).stem) + Path(filename).suffix.lower()
        target_sub = {"video": "media/video", "audio": "media/audio", "image": "media/thumbnails",
                      "document": "imports"}[kind]
        relpath = f"{target_sub}/local_{hashlib.sha256(data).hexdigest()[:10]}_{safe}"
        self.storage.write_bytes(relpath, data)
        abspath = self.storage.root / relpath

        sid = self.repo.create_source({
            "source_type": kind, "platform": "local", "title": Path(filename).stem,
            "original_url": None, "content_hash": hashlib.sha256(data).hexdigest(),
            "extra": {"file_relpath": relpath, "size_bytes": len(data)},
            "status": "collected",
        })
        self.repo.add_asset(sid, "original_video" if kind == "video" else kind,
                            file_relpath=relpath, size_bytes=len(data),
                            mime_type=local.mimetypes.guess_type(filename)[0],
                            checksum=hashlib.sha256(data).hexdigest(), origin="user_import")
        if kind == "document":
            try:
                title, segs = local.parse_document(abspath)
                self.repo.replace_segments(sid, segs)
                self.repo.add_asset(sid, "article_body", text_content=segments_to_text(segs, False))
                self.repo.update_source(sid, {"status": "parsed", "title": title})
            except local.LocalFileError as e:
                self.repo.update_source(sid, {"status": "parse_failed",
                                              "parse_error": f"{e.code}: {e.message}"})
                return {"id": sid, "status": "parse_failed", "error": e.message}
        elif kind in ("video", "audio"):
            # 媒体文件需要后续任务（字幕导入 / FFmpeg / ASR）产出文字稿
            self.repo.update_source(sid, {"status": "collected"})
        return {"id": sid, "status": "parsed" if kind == "document" else "collected"}

    # ================= 解析任务 =================
    def parse_source(self, source_id: str, *, options: dict[str, Any] | None = None) -> dict[str, Any]:
        """执行解析（在任务线程内调用）。返回摘要信息。"""
        options = options or {}
        row = self.repo.get_source(source_id)
        if not row:
            raise ParseError("NOT_FOUND", "内容不存在")
        platform = row["platform"]
        self.repo.update_source(source_id, {"status": "parsing", "parse_error": None})
        try:
            if platform == "bilibili":
                result = self._parse_bilibili(row, options)
            elif platform == "web":
                result = self._parse_article(row)
            elif platform == "local":
                result = self._parse_local(row, options)
            else:
                raise ParseError("UNSUPPORTED_PLATFORM", f"不支持的平台：{platform}")
            self.repo.update_source(source_id, {"status": "parsed", "parse_error": None})
            return result
        except (BilibiliError, ArticleError, local.LocalFileError, ParseError, FetchError, MediaError, ASRError) as e:
            msg = f"{getattr(e, 'code', 'PARSE_FAILED')}: {getattr(e, 'message', str(e))}"
            self.repo.update_source(source_id, {"status": "parse_failed", "parse_error": msg})
            raise ParseError(getattr(e, "code", "PARSE_FAILED"),
                             getattr(e, "message", str(e))) from e
        except Exception as e:  # 未预期错误也要给真实原因
            msg = f"PARSE_FAILED: {type(e).__name__}: {e}"
            self.repo.update_source(source_id, {"status": "parse_failed", "parse_error": msg})
            raise ParseError("PARSE_FAILED", msg) from e

    def _parse_bilibili(self, row, options: dict[str, Any]) -> dict[str, Any]:
        sid = row["id"]
        url = row["original_url"] or row["canonical_url"]
        adapter = self._bilibili()
        extra = self.db.loads(row["extra"], {})
        # 元数据缺失时补全
        if not extra.get("cid") or not row["duration_ms"]:
            meta = adapter.resolve_metadata(url)
            extra.update(meta.get("extra") or {})
            self.repo.update_source(sid, {
                "title": row["title"] or meta["title"], "author": meta.get("author"),
                "duration_ms": meta.get("duration_ms"), "extra": extra,
                "published_at": meta.get("published_at"),
                "description": row["description"] or meta.get("description"),
            })
            if meta.get("author"):
                try:
                    self.repo.auto_assign_source_creator_folder(sid, storage=self.storage)
                except Exception:
                    pass
        # 可选：同时下载原视频到本地（供离线播放与关键帧抽取）
        local_video_path: Path | None = None
        existing_rel = extra.get("file_relpath")
        if existing_rel and (self.storage.root / existing_rel).is_file():
            local_video_path = self.storage.root / existing_rel
        elif options.get("download_video"):
            free = self.storage.disk_free_bytes()
            if free is not None and free < 300 * 1024 * 1024:
                raise ParseError("DISK_LOW", "磁盘剩余空间不足 300MB，已中止下载原视频")
            folder_dirs = self.resolve_source_folder_dirs(row)
            if folder_dirs:
                c_dir, g_dir = folder_dirs
                video_dir = self.storage.root / "media" / "video" / c_dir / g_dir
                video_dir.mkdir(parents=True, exist_ok=True)
                stem = f"{Storage.safe_filename(row['title'] or sid, 50)}_{sid[-6:]}"
                rel_prefix = f"media/video/{c_dir}/{g_dir}"
            else:
                video_dir = self.storage.root / "media" / "video"
                stem = sid
                rel_prefix = "media/video"
            dl = download_media(
                url,
                video_dir,
                filename_stem=stem,
                mode="video",
                cookie=self.settings.raw("bilibili_cookie"),
                ffmpeg_bin=self.settings.raw("ffmpeg_path") or "ffmpeg",
            )
            local_video_path = dl["path"]
            rel_video = f"{rel_prefix}/{local_video_path.name}"
            extra["file_relpath"] = rel_video
            extra["size_bytes"] = dl["size_bytes"]
            self.repo.update_source(sid, {"extra": extra})
            self.repo.add_asset(
                sid, "original_video", file_relpath=rel_video,
                size_bytes=dl["size_bytes"], checksum=dl["checksum"], origin="platform",
            )
            if not self.repo.list_keyframes(sid):
                self._extract_keyframes(sid, local_video_path)

        # 已有转写稿则复用（方案：重新蒸馏不重复转写）
        if self.repo.segment_count(sid) > 0 and not options.get("force"):
            return {"segments": self.repo.segment_count(sid), "source": "cached",
                    "downloaded_video": bool(local_video_path)}
        tr: dict[str, Any] | None = None
        try:
            tr = adapter.get_transcript(extra)
        except BilibiliError as e:
            if e.code == "NO_SUBTITLE" and options.get("subtitle_text"):
                segs = parse_subtitle_file(options.get("subtitle_filename", "import.srt"),
                                           options["subtitle_text"])
                tr_lang, tr_origin = "zh", "user_import"
            elif e.code == "NO_SUBTITLE" and self.asr.is_enabled():
                segs = self._asr_bilibili(sid, url, local_video_path, row["duration_ms"])
                tr_lang = self.settings.raw("asr_language") or "zh"
                tr_origin = "asr"
            elif e.code == "NO_SUBTITLE":
                raise BilibiliError(
                    "NO_SUBTITLE",
                    "该视频没有可直接读取的字幕。你可以：① 在设置页「扫码登录 B站」获取 AI 字幕；"
                    "② 在设置页开启「语音转写（ASR）」自动识别视频语音；③ 手动导入 SRT/VTT 字幕。",
                ) from e
            else:
                raise
        else:
            segs = tr["segments"]
            tr_lang = tr.get("language") or "zh"
            tr_origin = tr.get("origin", "platform")
            self.repo.add_asset(sid, "subtitle", text_content=tr.get("raw"),
                                language=tr_lang, origin=tr_origin)
        if not segs:
            raise ParseError("EMPTY_SUBTITLE", "字幕内容为空")
        self.repo.replace_segments(sid, segs)
        self.repo.add_asset(sid, "transcript", text_content=segments_to_text(segs),
                            language=tr_lang, origin=tr_origin)
        self._cache_cover(sid, (self.db.loads(row["extra"], {}) or {}).get("cover_url")
                          or row["cover_relpath"] or "")
        return {"segments": len(segs), "source": tr_origin,
                "downloaded_video": bool(local_video_path)}

    def _asr_bilibili(
        self,
        sid: str,
        url: str,
        local_video_path: Path | None,
        duration_ms: int | None,
    ) -> list[dict[str, Any]]:
        if local_video_path and local_video_path.is_file():
            return self.asr.transcribe(local_video_path, work_key=sid, duration_ms=duration_ms)
        cache_dir = self.storage.root / "cache" / "audio"
        dl = download_media(
            url,
            cache_dir,
            filename_stem=sid,
            mode="audio",
            cookie=self.settings.raw("bilibili_cookie"),
            ffmpeg_bin=self.settings.raw("ffmpeg_path") or "ffmpeg",
        )
        audio_file = dl["path"]
        try:
            return self.asr.transcribe(audio_file, work_key=sid, duration_ms=duration_ms)
        finally:
            try:
                audio_file.unlink()
            except OSError:
                pass

    def _extract_keyframes(self, sid: str, video_path: Path) -> None:
        kf_dir = self.storage.root / "keyframes" / sid
        frames = local.extract_keyframes_ffmpeg(
            video_path,
            kf_dir,
            ffmpeg_bin=self.settings.raw("ffmpeg_path") or "ffmpeg",
            density=self.settings.raw("keyframe_density") or "standard",
        )
        ocr_on = self.settings.raw("ocr_enabled") == "true"
        for fr in frames:
            rel = f"keyframes/{sid}/{fr['path'].name}"
            ocr_txt = None
            if ocr_on:
                try:
                    ocr_txt = local.ocr_image(fr["path"])
                except local.LocalFileError:
                    ocr_txt = None
            self.repo.add_keyframe(
                sid, timestamp_ms=fr["timestamp_ms"], file_relpath=rel,
                ocr_text=ocr_txt, is_selected=True,
            )

    def _parse_article(self, row) -> dict[str, Any]:
        sid = row["id"]
        if self.repo.segment_count(sid) > 0:
            return {"segments": self.repo.segment_count(sid), "source": "cached"}
        info = ArticleAdapter().resolve_metadata(row["original_url"] or row["canonical_url"])
        self.repo.replace_segments(sid, info["segments"])
        self.repo.add_asset(sid, "article_body", text_content=segments_to_text(
            info["segments"], False), origin="platform")
        self.repo.update_source(sid, {
            "title": row["title"] or info["title"], "author": row["author"] or info["author"],
            "description": row["description"] or info["description"],
            "published_at": row["published_at"] or info["published_at"],
        })
        return {"segments": len(info["segments"]), "source": "web"}

    def _parse_local(self, row, options: dict[str, Any]) -> dict[str, Any]:
        sid = row["id"]
        extra = self.db.loads(row["extra"], {})
        relpath = extra.get("file_relpath")
        if not relpath:
            raise ParseError("NO_FILE", "本地文件记录缺少文件路径")
        abspath = self.storage.root / relpath
        if not abspath.exists():
            raise ParseError("FILE_MISSING", f"本地文件不存在：{relpath}")
        # 用户导入字幕优先
        if options.get("subtitle_text"):
            segs = parse_subtitle_file(options.get("subtitle_filename", "import.srt"),
                                       options["subtitle_text"])
            self.repo.replace_segments(sid, segs)
            self.repo.add_asset(sid, "subtitle", text_content=options["subtitle_text"],
                                origin="user_import")
            self.repo.add_asset(sid, "transcript", text_content=segments_to_text(segs),
                                origin="user_import")
            return {"segments": len(segs), "source": "user_subtitle"}
        if self.repo.segment_count(sid) > 0 and not options.get("force"):
            return {"segments": self.repo.segment_count(sid), "source": "cached"}
        kind = local.classify(Path(relpath).name)
        if kind == "document":
            title, segs = local.parse_document(abspath)
            self.repo.replace_segments(sid, segs)
            self.repo.add_asset(sid, "article_body", text_content=segments_to_text(segs, False))
            self.repo.update_source(sid, {"title": title or row["title"]})
            return {"segments": len(segs), "source": "document"}
        if kind in ("video", "audio"):
            if kind == "video" and not self.repo.list_keyframes(sid):
                self._extract_keyframes(sid, abspath)
            if self.asr.is_enabled():
                segs = self.asr.transcribe(abspath, work_key=sid, duration_ms=row["duration_ms"])
                self.repo.replace_segments(sid, segs)
                self.repo.add_asset(
                    sid, "transcript", text_content=segments_to_text(segs),
                    language=self.settings.raw("asr_language") or "zh", origin="asr",
                )
                return {"segments": len(segs), "source": "asr"}
            raise ParseError(
                "ASR_NOT_CONFIGURED",
                "该媒体文件需要语音转写。请在设置页开启「云端语音转写 API」或「本地 faster-whisper」，"
                "或导入该视频的字幕文件（SRT/VTT）继续。",
            )
        if kind == "image":
            if self.settings.raw("ocr_enabled") != "true":
                raise ParseError("OCR_DISABLED", "图片内容需要启用 OCR：请在设置页开启「启用关键帧 OCR」，或直接粘贴图片文字。")
            ocr_text = local.ocr_image(abspath)
            segs = parse_plain_text(ocr_text)
            if not segs:
                raise ParseError("OCR_EMPTY", "图片未识别到有效文字")
            self.repo.replace_segments(sid, segs)
            self.repo.add_asset(sid, "ocr", text_content=ocr_text, origin="generated")
            return {"segments": len(segs), "source": "ocr"}
        raise ParseError("UNSUPPORTED_TYPE", f"不支持的文件类型：{kind}")

    # ================= 辅助 =================
    def _bilibili(self) -> BilibiliAdapter:
        cookie = self.settings.raw("bilibili_cookie")
        if self._bili_adapter is None or self._bili_cookie_cached != cookie:
            self._bili_adapter = BilibiliAdapter(cookie=cookie)
            self._bili_cookie_cached = cookie
        return self._bili_adapter

    def _cache_cover(self, sid: str, url: str | None) -> None:
        if not url or not url.startswith("http"):
            return
        try:
            data = fetch_bytes(url, max_bytes=8 * 1024 * 1024,
                               headers={"Referer": "https://www.bilibili.com/"})
        except FetchError:
            return
        ext = ".jpg"
        for candidate in (".png", ".webp", ".jpeg"):
            if candidate in url.lower():
                ext = candidate
                break
        relpath = f"media/thumbnails/{sid}{ext}"
        self.storage.write_bytes(relpath, data)
        self.repo.update_source(sid, {"cover_relpath": relpath})

    # ================= 导出 =================
    def transcript_markdown(self, source_id: str) -> str:
        row = self.repo.get_source(source_id)
        if not row:
            raise ParseError("NOT_FOUND", "内容不存在")
        segs = self.repo.list_segments(source_id)
        lines = [f"# {row['title']}", "", f"- 来源：{row['original_url'] or row['platform']}",
                 f"- 类型：{row['source_type']}", f"- 导出时间：{now_iso()}", "",
                 "> 本文件为完整转写/正文，非摘要。", "", "---", ""]
        for s in segs:
            ts = ""
            if s["start_ms"] is not None:
                ms = s["start_ms"]
                ts = f"**[{ms // 60000:02d}:{(ms // 1000) % 60:02d}]** "
            page = f"（第 {s['page_number']} 页）" if s["page_number"] else ""
            lines.append(f"{ts}{page}{s['text']}")
            lines.append("")
        return "\n".join(lines)
