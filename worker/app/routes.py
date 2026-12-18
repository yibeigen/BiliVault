"""REST 路由定义。"""
from __future__ import annotations

import json
import shutil
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .api import ApiError, App, Request
from .context import Context
from .services.parse import extract_urls


def _row(row) -> dict[str, Any]:
    return dict(row)


def build_app(ctx: Context) -> App:
    from .config import PROJECT_ROOT
    dist = PROJECT_ROOT / "frontend" / "dist"
    app = App(ctx.storage, frontend_dist=dist if dist.exists() else None)

    # ================= 健康 / 元信息 =================
    @app.route("GET", "/api/health")
    def health(req: Request, _p):
        from .adapters.media import resolve_ffmpeg
        from .config import WORKER_VERSION
        import shutil as sh
        ffmpeg = resolve_ffmpeg(ctx.settings.raw("ffmpeg_path") or "ffmpeg")
        tesseract = sh.which("tesseract")
        return {
            "ok": True, "version": WORKER_VERSION,
            "data_dir": str(ctx.storage.root),
            "ffmpeg": ffmpeg,
            "tesseract": tesseract,
            "asr": ctx.settings.raw("asr_engine"),
            "llm": ctx.settings.raw("llm_provider"),
            "llm_model": ctx.settings.raw("llm_display_name") or ctx.settings.raw("llm_model"),
            "bilibili_logged_in": bool(ctx.settings.raw("bilibili_cookie")),
            "disk_free": ctx.storage.disk_free_bytes(),
        }

    # ================= B站扫码登录 =================
    @app.route("POST", "/api/bilibili/qr/start")
    def bilibili_qr_start(req: Request, _p):
        from .adapters.bilibili import BilibiliAdapter, BilibiliError
        try:
            return BilibiliAdapter.qr_generate()
        except BilibiliError as e:
            raise ApiError(400, e.code, e.message) from e

    @app.route("GET", "/api/bilibili/qr/poll")
    def bilibili_qr_poll(req: Request, _p):
        from .adapters.bilibili import BilibiliAdapter, BilibiliError
        qkey = (req.q("qrcode_key") or "").strip()
        try:
            res = BilibiliAdapter.qr_poll(qkey)
        except BilibiliError as e:
            raise ApiError(400, e.code, e.message) from e
        if res.get("status") == "confirmed" and res.get("cookie"):
            ctx.settings.update({"bilibili_cookie": res["cookie"]})
            # 清除已缓存的匿名适配器，下次请求立即使用新 Cookie
            ctx.parse._bili_adapter = None
            ctx.parse._bili_cookie_cached = None
            return {
                "status": "confirmed",
                "message": "登录成功，B站 Cookie 已加密保存在本地配置中",
                "bilibili_cookie": ctx.settings.public().get("bilibili_cookie", ""),
            }
        return res

    @app.route("GET", "/api/bilibili/me")
    def bilibili_me(req: Request, _p):
        from .adapters.bilibili import BilibiliError
        try:
            return ctx.parse._bilibili().get_account_info()
        except BilibiliError as e:
            return {"logged_in": False, "mid": None, "uname": None, "face": None, "vip_label": None, "error": e.message}

    @app.route("GET", "/api/bilibili/watch-later")
    def bilibili_watch_later(req: Request, _p):
        from .adapters.bilibili import BilibiliError
        try:
            result = ctx.parse._bilibili().list_watch_later()
        except BilibiliError as e:
            raise ApiError(400, e.code, e.message) from e
        for it in result["items"]:
            row = ctx.repo.url_exists(it["url"])
            it["collected"] = bool(row)
            it["source_id"] = row["id"] if row else None
            it["status"] = row["status"] if row else None
        return result

    @app.route("GET", "/api/bilibili/favorites")
    def bilibili_favorites(req: Request, _p):
        from .adapters.bilibili import BilibiliError
        try:
            folders = ctx.parse._bilibili().list_fav_folders()
        except BilibiliError as e:
            raise ApiError(400, e.code, e.message) from e
        return {"folders": folders}

    @app.route("GET", "/api/bilibili/favorites/{media_id}")
    def bilibili_favorite_videos(req: Request, p):
        from .adapters.bilibili import BilibiliError
        try:
            result = ctx.parse._bilibili().list_fav_videos(
                p["media_id"], page=req.qi("page", 1), page_size=req.qi("page_size", 20)
            )
        except BilibiliError as e:
            raise ApiError(400, e.code, e.message) from e
        for it in result["items"]:
            row = ctx.repo.url_exists(it["url"])
            it["collected"] = bool(row)
            it["source_id"] = row["id"] if row else None
            it["status"] = row["status"] if row else None
        return result

    # ================= 设置 =================
    @app.route("GET", "/api/settings")
    def get_settings(req: Request, _p):
        return ctx.settings.public()

    @app.route("POST", "/api/settings")
    def post_settings(req: Request, _p):
        items = req.json()
        ctx.settings.update({k: "" if v is None else str(v) for k, v in items.items()})
        return ctx.settings.public()

    @app.route("POST", "/api/settings/test-llm")
    def test_llm(req: Request, _p):
        from .llm import LLMError
        body = req.json()
        overrides = dict(body) if isinstance(body, dict) else {}
        # 编辑已有模型配置时，未重填密钥则从该模型配置读取已存密钥
        pid = str(overrides.pop("profile_id", "") or "").strip()
        raw_key = str(overrides.get("llm_api_key") or "").strip()
        if pid and (not raw_key or raw_key.startswith("configured:")):
            saved_k = ctx.settings.get_profile_secret_key(pid)
            if saved_k:
                overrides["llm_api_key"] = saved_k
        try:
            return ctx.llm.test_connection(overrides=overrides or None)
        except LLMError as e:
            raise ApiError(400, e.code, e.message) from e

    @app.route("POST", "/api/settings/fetch-models")
    def fetch_llm_models(req: Request, _p):
        from .llm import LLMError, fetch_models
        body = req.json() if isinstance(req.json(), dict) else {}
        api_base = (body.get("llm_api_base") or ctx.settings.raw("llm_api_base") or "").strip()
        api_format = (body.get("llm_api_format") or ctx.settings.raw("llm_api_format") or "openai").strip().lower()
        pid = str(body.get("profile_id") or "").strip()
        raw_key = str(body.get("llm_api_key") or "").strip()
        if not raw_key or raw_key.startswith("configured:"):
            raw_key = (ctx.settings.get_profile_secret_key(pid) if pid else "") or ctx.settings.raw("llm_api_key")
        try:
            return fetch_models(api_base, raw_key, api_format)
        except LLMError as e:
            raise ApiError(400, e.code, e.message) from e

    @app.route("GET", "/api/llm/models")
    def list_llm_models(req: Request, _p):
        return ctx.settings.list_llm_profiles()

    @app.route("POST", "/api/llm/models")
    def save_llm_model(req: Request, _p):
        from .llm import is_local_api_base
        body = req.json() if isinstance(req.json(), dict) else {}
        api_base = str(body.get("api_base") or "").strip()
        model = str(body.get("model") or "").strip()
        if not api_base or not api_base.startswith(("http://", "https://")):
            raise ApiError(400, "INVALID_URL", "请填写以 http:// 或 https:// 开头的请求地址")
        if not model:
            raise ApiError(400, "NO_MODEL", "请填写模型 ID")
        pid = str(body.get("id") or "").strip()
        incoming_key = str(body.get("api_key") or "").strip()
        has_existing = bool(pid and ctx.settings.get_profile_secret_key(pid))
        if not incoming_key and not has_existing and not is_local_api_base(api_base):
            raise ApiError(400, "NO_API_KEY", "请填写 API 密钥（本机 Ollama 可留空）")
        activate = bool(body.get("activate", True))
        return ctx.settings.save_llm_profile(body, activate=activate)

    @app.route("POST", "/api/llm/models/{mid}/activate")
    def activate_llm_model(req: Request, p):
        try:
            return ctx.settings.activate_llm_profile(p["mid"])
        except KeyError as e:
            raise ApiError(404, "NOT_FOUND", "模型配置不存在") from e

    @app.route("DELETE", "/api/llm/models/{mid}")
    def delete_llm_model(req: Request, p):
        return ctx.settings.delete_llm_profile(p["mid"])

    # ================= 工作台 =================
    @app.route("GET", "/api/stats")
    def stats(req: Request, _p):
        s = ctx.db.stats()
        seg_counts = ctx.repo.segment_counts_map()
        recent = [_row(r) for r in ctx.repo.list_sources(limit=6)]
        for r in recent:
            r["tags"] = ctx.db.loads(r["tags"], [])
            r["segment_count"] = seg_counts.get(r["id"], 0)
        docs = [{"id": d["id"], "title": d["title"], "document_type": d["document_type"],
                 "created_at": d["created_at"]} for d in
                ctx.repo.list_documents()[:5]]
        cols = [{"id": c["id"], "name": c["name"], "count": len(c["source_ids"]),
                 "created_at": c["created_at"]} for c in ctx.repo.list_collections()[:4]]
        s["recent_sources"] = recent
        s["recent_documents"] = docs
        s["recent_collections"] = cols
        s["active_job_list"] = [{
            "id": j["id"], "job_type": j["job_type"], "status": j["status"],
            "stage": j["stage"], "progress_note": j["progress_note"],
            "topic": j["topic"],
        } for j in ctx.repo.list_jobs(limit=20) if j["status"] in ("queued", "running", "paused")][:5]
        return s

    # ================= 采集：URL =================
    @app.route("POST", "/api/parse-urls")
    def parse_urls(req: Request, _p):
        body = req.json()
        text = (body.get("text") or "").strip()
        urls = extract_urls(text)
        if not urls:
            raise ApiError(400, "NO_URL", "没有识别到有效链接")
        if len(urls) > 100:
            raise ApiError(400, "TOO_MANY", "单次最多 100 条链接")
        created, duplicates, failed = [], [], []
        for u in urls:
            try:
                r = ctx.parse.create_source_from_url(u, fetch_now=bool(body.get("preview", True)))
            except Exception as e:
                failed.append({"url": u, "error": str(e)})
                continue
            (duplicates if r["duplicate"] else created).append(r)
        return {"created": created, "duplicates": duplicates, "failed": failed,
                "total": len(urls)}

    @app.route("POST", "/api/preview-url")
    def preview_url(req: Request, _p):
        url = (req.json().get("url") or "").strip()
        if not url:
            raise ApiError(400, "NO_URL", "请提供链接")
        try:
            return ctx.parse.preview_url(url)
        except Exception as e:
            raise ApiError(400, getattr(e, "code", "PREVIEW_FAILED"),
                           getattr(e, "message", str(e))) from e

    @app.route("POST", "/api/collections/resolve")
    def resolve_collection(req: Request, _p):
        from .adapters.bilibili import BilibiliAdapter
        url = (req.json().get("url") or "").strip()
        if not url:
            raise ApiError(400, "NO_URL", "请提供合集链接")
        if not BilibiliAdapter.can_handle(url):
            raise ApiError(400, "UNSUPPORTED", "目前仅支持 B站 合集 / 分P / 收藏夹列表解析")
        try:
            items = ctx.parse._bilibili().resolve_collection(url)
        except Exception as e:
            raise ApiError(400, getattr(e, "code", "COLLECTION_FAILED"),
                           getattr(e, "message", str(e))) from e
        # 标注是否已采集
        for it in items:
            row = ctx.repo.url_exists(it["url"])
            it["collected"] = bool(row)
        return {"items": items, "total": len(items)}

    # ================= UP 主：主页结构 / 合集与系列 / 批量与全量 =================
    def _annotate_bili_items(items: list[dict[str, Any]]) -> None:
        for it in items:
            row = ctx.repo.url_exists(it["url"])
            it["collected"] = bool(row)
            it["source_id"] = row["id"] if row else None
            it["status"] = row["status"] if row else None

    @app.route("POST", "/api/creator/overview")
    def creator_overview(req: Request, _p):
        """第一步轻量读取：博主名片 + 合集/系列目录 + 全部投稿第 1 页。"""
        body = req.json()
        target = (body.get("url") or body.get("mid") or "").strip()
        if not target:
            raise ApiError(400, "NO_CREATOR", "请填写 UP 主主页链接或 UID")
        try:
            page_num = max(1, int(body.get("page") or 1))
        except (TypeError, ValueError):
            page_num = 1
        try:
            result = ctx.parse._bilibili().get_creator_overview(target, page=page_num)
        except Exception as e:
            raise ApiError(400, getattr(e, "code", "UPLOADS_FAILED"),
                           getattr(e, "message", str(e))) from e
        _annotate_bili_items((result.get("uploads") or {}).get("items") or [])
        # 标注已存在的博主文件夹 ID（方便 UI 显示「已建文件夹」直达链接）
        existing_col = ctx.repo.get_collection_by_key(f"bili:creator:{result['mid']}")
        result["folder_id"] = existing_col["id"] if existing_col else None
        return result

    @app.route("POST", "/api/creator/group-videos")
    def creator_group_videos(req: Request, _p):
        """按需读取某个合集（season）或系列（series）内的视频清单。"""
        body = req.json()
        mid = str(body.get("mid") or "").strip()
        kind = (body.get("kind") or "").strip().lower()
        group_id = str(body.get("group_id") or body.get("id") or "").strip()
        if not mid or not group_id or kind not in ("season", "series"):
            raise ApiError(400, "INVALID_GROUP", "缺少有效的博主 UID、分类类型或合集/系列 ID")
        try:
            page_num = max(1, int(body.get("page") or 1))
            page_size = max(1, min(int(body.get("page_size") or 30), 30))
        except (TypeError, ValueError):
            page_num, page_size = 1, 30
        fetch_all = bool(body.get("fetch_all", False))
        author = (body.get("author") or "").strip() or None
        group_name = (body.get("group_name") or "").strip() or None
        try:
            bili = ctx.parse._bilibili()
            if kind == "season":
                result = bili.list_season_videos(
                    mid, group_id, page=page_num, page_size=page_size,
                    fetch_all=fetch_all, author=author, group_name=group_name,
                )
            else:
                result = bili.list_series_videos(
                    mid, group_id, page=page_num, page_size=page_size,
                    fetch_all=fetch_all, author=author, group_name=group_name,
                )
        except Exception as e:
            raise ApiError(400, getattr(e, "code", "GROUP_FAILED"),
                           getattr(e, "message", str(e))) from e
        _annotate_bili_items(result.get("items") or [])
        return result

    @app.route("POST", "/api/creator/uploads")
    def creator_uploads(req: Request, _p):
        """输入 UP 主主页链接或 UID，返回可勾选的投稿清单。"""
        body = req.json()
        target = (body.get("url") or body.get("mid") or "").strip()
        if not target:
            raise ApiError(400, "NO_CREATOR", "请填写 UP 主主页链接或 UID")
        try:
            max_videos = int(body.get("max_videos") or 50)
        except (TypeError, ValueError):
            max_videos = 50
        try:
            min_duration_s = int(body.get("min_duration_s") or 0)
        except (TypeError, ValueError):
            min_duration_s = 0
        try:
            page_raw = body.get("page")
            page_num = int(page_raw) if page_raw is not None else None
        except (TypeError, ValueError):
            page_num = None
        try:
            result = ctx.parse._bilibili().list_uploads(
                target, max_videos=max_videos,
                keyword=(body.get("keyword") or "").strip(),
                min_duration_s=min_duration_s,
                page=page_num)
        except Exception as e:
            raise ApiError(400, getattr(e, "code", "UPLOADS_FAILED"),
                           getattr(e, "message", str(e))) from e
        _annotate_bili_items(result["items"])
        return result

    @app.route("POST", "/api/creator/batch-distill")
    def creator_batch_distill(req: Request, _p):
        """把勾选的视频或整包合集/系列加入队列（支持仅入库建目录或批量蒸馏）。"""
        body = req.json()
        mode = (body.get("mode") or "distill").strip().lower()
        if mode not in ("distill", "collect_only"):
            mode = "distill"
        urls = [u for u in (body.get("urls") or []) if isinstance(u, str) and u.strip()]
        items = [it for it in (body.get("items") or []) if isinstance(it, dict) and (it.get("url") or "").strip()]
        groups = [g for g in (body.get("groups") or []) if isinstance(g, dict) and g.get("kind") in ("season", "series") and g.get("id")]
        creator = body.get("creator") if isinstance(body.get("creator"), dict) else None

        if not urls and not items and not groups:
            raise ApiError(400, "NO_VIDEO", "请至少勾选一个视频或合集/系列")
        max_limit = 2000 if (creator or items or groups) else 100
        if len(urls) + len(items) > max_limit:
            raise ApiError(400, "TOO_MANY", f"单次最多 {max_limit} 个视频")

        outputs: list[str] = []
        if mode != "collect_only":
            outputs = [o for o in (body.get("outputs") or ["summary", "transcript", "deep_dive"])
                       if o in {"summary", "transcript", "deep_dive", "learning_guide"}]
            if not outputs:
                raise ApiError(400, "NO_OUTPUT", "请至少选择一种产出")

        jid = ctx.enqueue_creator_batch(
            urls,
            outputs,
            topic=(body.get("topic") or "").strip() or None,
            synthesize=bool(body.get("synthesize")),
            download_video=bool(body.get("download_video")),
            creator=creator,
            items=items,
            groups=groups,
            mode=mode,
        )
        est_count = len(items) or len(urls)
        for g in groups:
            try:
                est_count += int(g.get("total") or 0)
            except (TypeError, ValueError):
                pass
        return {"job_id": jid, "videos": est_count or len(groups), "mode": mode}

    @app.route("POST", "/api/creator/crawl-all")
    def creator_crawl_all(req: Request, _p):
        """一键爬取该博主全部视频（自动识别所有合集/系列与未归类投稿并建立两级文件夹）。"""
        body = req.json()
        target = (body.get("url") or body.get("mid") or "").strip()
        creator = body.get("creator") if isinstance(body.get("creator"), dict) else None
        if not target and creator and creator.get("mid"):
            target = str(creator["mid"])
        if not target:
            raise ApiError(400, "NO_CREATOR", "请填写 UP 主主页链接或 UID")
        try:
            ctx.parse._bilibili().extract_mid(target)
        except Exception as e:
            raise ApiError(400, getattr(e, "code", "NO_MID"), getattr(e, "message", str(e))) from e
        mode = (body.get("mode") or "collect_only").strip().lower()
        if mode not in ("collect_only", "distill"):
            mode = "collect_only"
        outputs: list[str] = []
        if mode == "distill":
            outputs = [o for o in (body.get("outputs") or ["summary", "transcript", "deep_dive"])
                       if o in {"summary", "transcript", "deep_dive", "learning_guide"}]
            if not outputs:
                raise ApiError(400, "NO_OUTPUT", "请至少选择一种产出")
        c_name = (creator or {}).get("name") or (creator or {}).get("author") or ""
        default_topic = (
            f"{c_name} · 全部视频入库" if mode == "collect_only" else f"{c_name} · 全部视频蒸馏"
        ) if c_name else ("博主全部视频入库" if mode == "collect_only" else "博主全部视频蒸馏")
        jid = ctx.enqueue_creator_crawl_all(
            target,
            mode=mode,
            outputs=outputs,
            topic=(body.get("topic") or "").strip() or default_topic,
            synthesize=bool(body.get("synthesize")),
            download_video=bool(body.get("download_video")),
            creator=creator,
        )
        return {"job_id": jid, "mode": mode}

    # ================= 采集：文本 / 本地文件 =================
    @app.route("POST", "/api/sources/text")
    def create_text(req: Request, _p):
        body = req.json()
        title = (body.get("title") or "").strip() or "手动录入内容"
        text = (body.get("text") or "").strip()
        if len(text) < 20:
            raise ApiError(400, "TOO_SHORT", "正文太短（至少 20 字）")
        sid = ctx.parse.create_source_from_text(title, text)
        return {"id": sid}

    @app.route("POST", "/api/sources/upload")
    def upload(req: Request, _p):
        form = req.form()
        created = []
        for f in form.get("files", []):
            if not f["data"]:
                continue
            try:
                r = ctx.parse.import_local_file(f["filename"], f["data"])
            except Exception as e:
                created.append({"filename": f["filename"], "error": str(e)})
                continue
            created.append({"filename": f["filename"], **r})
        if not created:
            raise ApiError(400, "NO_FILE", "没有收到文件")
        return {"created": created}

    @app.route("POST", "/api/subtitles/import")
    def import_subtitle(req: Request, _p):
        """手动导入字幕：存为资产 + 生成 Segment，并触发解析完成。"""
        form = req.form()
        sid = form.get("source_id")
        if not sid:
            raise ApiError(400, "NO_SOURCE", "缺少 source_id")
        files = form.get("files", [])
        if not files:
            raise ApiError(400, "NO_FILE", "请选择字幕文件")
        f = files[0]
        text = f["data"].decode("utf-8", errors="replace")
        try:
            from .adapters.subtitles import parse_subtitle_file, segments_to_text
            segs = parse_subtitle_file(f["filename"], text)
            if not segs:
                raise ApiError(400, "EMPTY_SUBTITLE", "字幕文件为空或格式无法识别")
            ctx.repo.replace_segments(sid, segs)
            ctx.repo.add_asset(sid, "subtitle", text_content=text, origin="user_import",
                               language=form.get("language") or "zh")
            ctx.repo.add_asset(sid, "transcript",
                               text_content=segments_to_text(segs), origin="user_import")
            ctx.repo.update_source(sid, {"status": "parsed", "parse_error": None})
        except ApiError:
            raise
        except Exception as e:
            raise ApiError(400, "SUBTITLE_PARSE_FAILED", f"字幕解析失败：{e}") from e
        return {"ok": True, "segments": len(segs)}

    # ================= 内容列表 / 详情 =================
    @app.route("GET", "/api/sources")
    def list_sources(req: Request, _p):
        rows = ctx.repo.list_sources(
            status=req.q("status") or None, source_type=req.q("type") or None,
            platform=req.q("platform") or None, search=req.q("search") or None,
            collection_id=req.q("collection_id") or None,
            limit=req.qi("limit", 500), offset=req.qi("offset", 0))
        seg_counts = ctx.repo.segment_counts_map()
        doc_map = ctx.repo.document_summaries_by_source()
        folder_map = ctx.repo.source_folder_map()
        out = []
        for r in rows:
            d = _row(r)
            d["tags"] = ctx.db.loads(d["tags"], [])
            d["extra"] = ctx.db.loads(d["extra"], {})
            d["segment_count"] = seg_counts.get(d["id"], 0)
            d["documents"] = doc_map.get(d["id"], [])
            d["folder"] = folder_map.get(d["id"])
            out.append(d)
        return {"items": out, "total": len(out)}

    @app.route("GET", "/api/sources/{sid}")
    def get_source(req: Request, p):
        r = ctx.repo.get_source(p["sid"])
        if not r:
            raise ApiError(404, "NOT_FOUND", "内容不存在")
        d = _row(r)
        d["tags"] = ctx.db.loads(d["tags"], [])
        d["extra"] = ctx.db.loads(d["extra"], {})
        d["segments"] = [dict(s) for s in ctx.repo.list_segments(p["sid"])]
        d["assets"] = [dict(a) for a in ctx.repo.list_assets(p["sid"])]
        d["keyframes"] = [dict(k) for k in ctx.repo.list_keyframes(p["sid"])]
        docs = []
        for doc in ctx.repo.list_documents(source_id=p["sid"]):
            doc["evidence_count"] = len(ctx.repo.list_evidence(doc["id"]))
            docs.append(doc)
        d["documents"] = docs
        d["jobs"] = [j for j in ctx.repo.list_jobs(limit=100)
                     if p["sid"] in j["input_source_ids"]]
        return d

    @app.route("PATCH", "/api/sources/{sid}")
    def patch_source(req: Request, p):
        body = req.json()
        ok = ctx.repo.update_source(p["sid"], body)
        if not ok:
            raise ApiError(400, "NO_FIELDS", "没有可更新的字段")
        return {"ok": True}

    @app.route("DELETE", "/api/sources/{sid}")
    def delete_source(req: Request, p):
        """删除内容。delete_files 明确控制是否删除关联文件（方案 §6.5）。"""
        delete_files = req.q("delete_files", "false").lower() == "true"
        src = ctx.repo.get_source(p["sid"])
        if not src:
            raise ApiError(404, "NOT_FOUND", "内容不存在")
        paths: list[str] = []
        if delete_files:
            extra = ctx.db.loads(src["extra"], {})
            if extra.get("file_relpath"):
                paths.append(extra["file_relpath"])
            paths += [a["file_relpath"] for a in ctx.repo.list_assets(p["sid"]) if a["file_relpath"]]
            paths += ctx.repo.delete_keyframes(p["sid"])
            for doc in ctx.repo.list_documents(source_id=p["sid"]):
                if doc.get("markdown_relpath"):
                    paths.append(doc["markdown_relpath"])
            if src["cover_relpath"]:
                paths.append(src["cover_relpath"])
        ctx.repo.delete_source(p["sid"])
        removed = 0
        for rel in set(paths):
            if ctx.storage.delete_rel(rel):
                removed += 1
        return {"ok": True, "files_removed": removed}

    @app.route("POST", "/api/sources/batch-delete")
    def batch_delete_sources(req: Request, _p):
        body = req.json()
        ids = [s for s in (body.get("source_ids") or []) if isinstance(s, str) and s.strip()]
        delete_files = bool(body.get("delete_files", False))
        if not ids:
            raise ApiError(400, "NO_SOURCE", "请选择要删除的内容")
        deleted, removed = 0, 0
        for sid in ids:
            src = ctx.repo.get_source(sid)
            if not src:
                continue
            paths: list[str] = []
            if delete_files:
                extra = ctx.db.loads(src["extra"], {})
                if extra.get("file_relpath"):
                    paths.append(extra["file_relpath"])
                paths += [a["file_relpath"] for a in ctx.repo.list_assets(sid) if a["file_relpath"]]
                paths += ctx.repo.delete_keyframes(sid)
                for doc in ctx.repo.list_documents(source_id=sid):
                    if doc.get("markdown_relpath"):
                        paths.append(doc["markdown_relpath"])
                if src["cover_relpath"]:
                    paths.append(src["cover_relpath"])
            if ctx.repo.delete_source(sid):
                deleted += 1
            for rel in set(paths):
                if ctx.storage.delete_rel(rel):
                    removed += 1
        return {"ok": True, "deleted": deleted, "files_removed": removed}

    @app.route("GET", "/api/sources/{sid}/transcript")
    def transcript(req: Request, p):
        md = ctx.parse.transcript_markdown(p["sid"])
        sid = p["sid"]
        rel = f"exports/transcript_{sid}.md"
        ctx.storage.write_text(rel, md)
        return {"markdown": md, "relpath": rel,
                "download_url": f"/kd-file/{rel}"}

    # ================= 解析 / 蒸馏任务 =================
    @app.route("POST", "/api/sources/{sid}/parse")
    def parse_source(req: Request, p):
        body = req.json()
        src = ctx.repo.get_source(p["sid"])
        if not src:
            raise ApiError(404, "NOT_FOUND", "内容不存在")
        # 同步解析：这些来源本地即可完成，避免小任务排队等待
        try:
            result = ctx.parse.parse_source(p["sid"], options=body)
        except Exception as e:
            raise ApiError(400, getattr(e, "code", "PARSE_FAILED"),
                           getattr(e, "message", str(e))) from e
        return {"ok": True, **result}

    @app.route("POST", "/api/sources/{sid}/distill")
    def distill_single(req: Request, p):
        body = req.json()
        if "outputs" not in body:
            raise ApiError(400, "NO_OUTPUT", "请至少选择一种产出")
        outputs = body["outputs"] or []
        allowed = {"summary", "transcript", "deep_dive", "learning_guide"}
        outputs = [o for o in outputs if o in allowed]
        if not outputs:
            raise ApiError(400, "NO_OUTPUT", "请至少选择一种产出")
        if ctx.repo.segment_count(p["sid"]) == 0:
            raise ApiError(400, "NOT_PARSED", "该内容尚未解析出文字，请先解析或导入字幕")
        jid = ctx.enqueue_distill_single(p["sid"], outputs)
        return {"job_id": jid}

    @app.route("POST", "/api/distill/synthesize")
    def synthesize(req: Request, p):
        body = req.json()
        source_ids = body.get("source_ids") or []
        topic = (body.get("topic") or "").strip()
        if len(source_ids) < 2:
            raise ApiError(400, "NEED_MORE", "综合蒸馏至少选择 2 条来源")
        if not topic:
            raise ApiError(400, "NO_TOPIC", "请填写专题名称")
        outputs = body.get("outputs") or ["synthesis"]
        if "synthesis" not in outputs:
            outputs.append("synthesis")
        jid = ctx.enqueue_distill_multi(source_ids, topic, outputs,
                                       audience=body.get("audience"),
                                       questions=body.get("questions"))
        return {"job_id": jid}

    # ================= 任务中心 =================
    @app.route("GET", "/api/jobs")
    def list_jobs(req: Request, _p):
        jobs = ctx.repo.list_jobs(status=req.q("status") or None, limit=req.qi("limit", 100))
        by_job = ctx.repo.documents_by_job_map()
        by_src = ctx.repo.document_summaries_by_source()
        for j in jobs:
            titles = []
            for sid in j["input_source_ids"]:
                r = ctx.repo.get_source(sid)
                titles.append(r["title"] if r else sid)
            j["source_titles"] = titles
            docs = list(by_job.get(j["id"], []))
            if not docs and len(j["input_source_ids"]) == 1:
                docs = list(by_src.get(j["input_source_ids"][0], []))
            j["result_documents"] = docs
        return {"items": jobs}

    @app.route("GET", "/api/jobs/{jid}")
    def get_job(req: Request, p):
        j = ctx.repo.job_json(p["jid"])
        if not j:
            raise ApiError(404, "NOT_FOUND", "任务不存在")
        j["source_titles"] = [(ctx.repo.get_source(s) or {"title": s})["title"]
                              for s in j["input_source_ids"]]
        return j

    @app.route("POST", "/api/jobs/{jid}/cancel")
    def cancel_job(req: Request, p):
        if not ctx.queue.cancel(p["jid"]):
            raise ApiError(400, "CANNOT_CANCEL", "该任务当前状态不可取消")
        return {"ok": True}

    @app.route("POST", "/api/jobs/{jid}/pause")
    def pause_job(req: Request, p):
        if not ctx.queue.pause(p["jid"]):
            raise ApiError(400, "CANNOT_PAUSE", "只有排队中或执行中的任务可以暂停")
        return {"ok": True}

    @app.route("POST", "/api/jobs/{jid}/resume")
    def resume_job(req: Request, p):
        if not ctx.queue.resume(p["jid"]):
            raise ApiError(400, "CANNOT_RESUME", "只有已暂停的任务可以恢复")
        return {"ok": True}

    @app.route("POST", "/api/jobs/{jid}/retry")
    def retry_job(req: Request, p):
        if not ctx.queue.retry(p["jid"]):
            raise ApiError(400, "CANNOT_RETRY", "只有失败或已取消的任务可以重试")
        return {"ok": True}

    @app.route("DELETE", "/api/jobs/{jid}")
    def delete_job(req: Request, p):
        if not ctx.repo.delete_job(p["jid"]):
            raise ApiError(400, "CANNOT_DELETE", "进行中或排队中的任务不可删除，请先取消")
        return {"ok": True}

    @app.route("POST", "/api/jobs/clear-finished")
    def clear_finished_jobs(req: Request, _p):
        removed = ctx.repo.clear_finished_jobs()
        return {"ok": True, "removed": removed}

    # ================= 知识库 =================
    @app.route("GET", "/api/documents")
    def list_documents(req: Request, _p):
        docs = ctx.repo.list_documents(source_id=req.q("source_id") or None,
                                       document_type=req.q("type") or None,
                                       collection_id=req.q("collection_id") or None)
        folder_map = ctx.repo.source_folder_map()
        for d in docs:
            src = ctx.repo.get_source(d["source_id"]) if d["source_id"] else None
            d["source_title"] = src["title"] if src else "（多来源专题）"
            d["folder"] = folder_map.get(d["source_id"]) if d["source_id"] else None
            d["markdown"] = ctx.storage.read_text(d["markdown_relpath"] or "") or d.get("markdown_content") or ""
        return {"items": docs}

    @app.route("GET", "/api/documents/{did}")
    def get_document(req: Request, p):
        d = ctx.repo.get_document(p["did"])
        if not d:
            raise ApiError(404, "NOT_FOUND", "文档不存在")
        d["markdown"] = ctx.storage.read_text(d["markdown_relpath"] or "") or d.get("markdown_content") or ""
        d["evidence"] = [dict(e) for e in ctx.repo.list_evidence(p["did"])]
        src = ctx.repo.get_source(d["source_id"]) if d["source_id"] else None
        d["source"] = dict(src) if src else None
        return d

    @app.route("DELETE", "/api/documents/{did}")
    def delete_document(req: Request, p):
        d = ctx.repo.get_document(p["did"])
        if not d:
            raise ApiError(404, "NOT_FOUND", "文档不存在")
        rel = d.get("markdown_relpath")
        ctx.repo.delete_document(p["did"])
        if rel:
            ctx.storage.delete_rel(rel)
        return {"ok": True}

    @app.route("GET", "/api/search")
    def search(req: Request, _p):
        q = (req.q("q") or "").strip()
        if not q:
            return {"items": []}
        return {"items": ctx.db.search(q, limit=req.qi("limit", 50))}

    @app.route("POST", "/api/documents/{did}/export")
    def export_document(req: Request, p):
        d = ctx.repo.get_document(p["did"])
        if not d:
            raise ApiError(404, "NOT_FOUND", "文档不存在")
        body = req.json()
        fmt = (body.get("format") or req.q("format") or "md").strip().lower()
        content = ctx.storage.read_text(d["markdown_relpath"] or "") or d.get("markdown_content") or ""
        from .storage import Storage as S
        name = S.safe_filename(d["title"])
        src = ctx.repo.get_source(d["source_id"]) if d.get("source_id") else None
        folder_dirs = ctx.parse.resolve_source_folder_dirs(src) if src else None
        export_prefix = f"exports/{folder_dirs[0]}/{folder_dirs[1]}" if folder_dirs else "exports"
        if fmt == "html":
            from .services.render import render_illustrated_html
            src_url = src["original_url"] if src else None
            html_doc = render_illustrated_html(d["title"], content, ctx.storage, source_url=src_url)
            rel = f"{export_prefix}/{name}_{d['id']}.html"
            ctx.storage.write_text(rel, html_doc)
            return {"download_url": f"/kd-file/{rel}", "relpath": rel, "format": "html", "content": html_doc}
        rel = f"{export_prefix}/{name}_{d['id']}.md"
        ctx.storage.write_text(rel, content)
        return {"download_url": f"/kd-file/{rel}", "relpath": rel, "format": "md"}

    # ================= 文件夹树与打包导出 =================
    @app.route("GET", "/api/folders/tree")
    def folders_tree(req: Request, _p):
        return ctx.repo.folder_tree(storage_root=ctx.storage.root)

    @app.route("POST", "/api/folders/{cid}/export-zip")
    def export_folder_zip(req: Request, p):
        """把指定博主主文件夹或合集/系列子文件夹内的全部 Markdown 笔记按层级打包为 ZIP。"""
        import zipfile
        from .storage import Storage as S

        col = ctx.repo.get_collection(p["cid"])
        if not col:
            raise ApiError(404, "NOT_FOUND", "文件夹不存在")
        docs = ctx.repo.list_documents(collection_id=p["cid"])
        if not docs:
            raise ApiError(400, "EMPTY_FOLDER", "该文件夹下还没有已生成的笔记可导出")
        folder_map = ctx.repo.source_folder_map()
        root_name = S.safe_filename(col["name"], 60)
        rel = f"exports/{root_name}_{col['id']}.zip"
        abs_zip = ctx.storage.resolve_rel(rel)
        if not abs_zip:
            raise ApiError(500, "EXPORT_FAILED", "导出路径无效")
        abs_zip.parent.mkdir(parents=True, exist_ok=True)
        used_arcnames: set[str] = set()
        with zipfile.ZipFile(abs_zip, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            for doc in docs:
                md = ctx.storage.read_text(doc.get("markdown_relpath") or "") or doc.get("markdown_content") or ""
                if not md:
                    continue
                finfo = folder_map.get(doc["source_id"]) if doc.get("source_id") else None
                fname = S.safe_filename(doc["title"], 72) + ".md"
                if col.get("kind") == "creator" and finfo and finfo.get("group_name"):
                    arc = f"{root_name}/{S.safe_filename(finfo['group_name'], 60)}/{fname}"
                else:
                    arc = f"{root_name}/{fname}"
                if arc in used_arcnames:
                    arc = arc[:-3] + f"_{doc['id'][-6:]}.md"
                used_arcnames.add(arc)
                zf.writestr(arc, md.encode("utf-8"))
        return {"download_url": f"/kd-file/{rel}", "relpath": rel, "documents": len(used_arcnames)}

    # ================= 专题 =================
    @app.route("GET", "/api/collections")
    def list_collections(req: Request, _p):
        cols = ctx.repo.list_collections()
        for c in cols:
            c["titles"] = [(ctx.repo.get_source(s) or {"title": s})["title"] for s in c["source_ids"]]
        return {"items": cols}

    @app.route("POST", "/api/collections")
    def create_collection(req: Request, _p):
        body = req.json()
        name = (body.get("name") or "").strip()
        if not name:
            raise ApiError(400, "NO_NAME", "请填写专题名称")
        cid = ctx.repo.create_collection(name, body.get("description") or "")
        if body.get("source_ids"):
            ctx.repo.add_sources_to_collection(cid, body["source_ids"])
        return {"id": cid}

    @app.route("PATCH", "/api/collections/{cid}")
    def patch_collection(req: Request, p):
        body = req.json()
        name = body.get("name")
        if name is not None and not str(name).strip():
            raise ApiError(400, "NO_NAME", "专题名称不能为空")
        ok = ctx.repo.update_collection(
            p["cid"],
            name=str(name).strip() if name is not None else None,
            description=body.get("description"),
            source_ids=body.get("source_ids"),
        )
        if not ok:
            raise ApiError(404, "NOT_FOUND", "专题不存在")
        return {"ok": True}

    @app.route("POST", "/api/collections/{cid}/sources")
    def add_to_collection(req: Request, p):
        ids = req.json().get("source_ids") or []
        if not ctx.repo.get_collection(p["cid"]):
            raise ApiError(404, "NOT_FOUND", "专题不存在")
        n = ctx.repo.add_sources_to_collection(p["cid"], ids)
        return {"added": n}

    @app.route("DELETE", "/api/collections/{cid}")
    def delete_collection(req: Request, p):
        if not ctx.repo.delete_collection(p["cid"]):
            raise ApiError(404, "NOT_FOUND", "专题不存在")
        return {"ok": True}

    # ================= 数据管理 =================
    @app.route("GET", "/api/settings/storage")
    def storage_info(req: Request, _p):
        root = ctx.storage.root
        total = 0
        for path in root.rglob("*"):
            if path.is_file():
                try:
                    total += path.stat().st_size
                except OSError:
                    pass
        return {"root": str(root), "used_bytes": total,
                "free_bytes": ctx.storage.disk_free_bytes()}

    @app.route("POST", "/api/settings/cleanup")
    def cleanup(req: Request, _p):
        """清理临时目录（cache/）。明确只动 cache。"""
        cache = ctx.storage.root / "cache"
        removed = 0
        if cache.exists():
            for p in cache.rglob("*"):
                if p.is_file():
                    p.unlink()
                    removed += 1
        return {"removed": removed}

    return app
