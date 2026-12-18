"""应用上下文：装配 DB / 仓储 / 服务 / 任务队列，并注册任务处理器。"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Callable

from .config import setting_int
from .db import Database
from .llm import LLM
from .repo import Repo
from .services.distill import DistillService
from .services.parse import ParseService
from .settings import Settings
from .storage import Storage
from .taskqueue import TaskQueue


class Context:
    def __init__(self, data_dir: str | Path | None = None) -> None:
        self.storage = Storage(data_dir)
        self.storage.ensure_dirs()
        self.db = Database(self.storage.db_path)
        self.repo = Repo(self.db)
        self.settings = Settings(self.db)
        self.llm = LLM(self.settings)
        self.parse = ParseService(self.db, self.repo, self.storage, self.settings)
        self.distill = DistillService(self.db, self.repo, self.storage, self.settings, self.llm)
        # 启动时幂等整理历史存量 B站素材到「博主 → 合集/未归类投稿」文件夹
        try:
            self.repo.backfill_creator_folders(storage=self.storage, distill_service=self.distill)
        except Exception:
            pass
        concurrency = min(4, max(1, setting_int(self.settings.all(), "concurrency_llm", 1)))
        self.queue = TaskQueue(self.db, self.repo, concurrency=concurrency)
        self._register_handlers()

    def _register_handlers(self) -> None:
        self.queue.register("parse", self._handle_parse)
        self.queue.register("fetch_transcript", self._handle_parse)
        self.queue.register("distill_single", self._handle_distill_single)
        self.queue.register("distill_multi_source", self._handle_distill_multi)
        self.queue.register("creator_batch", self._handle_creator_batch)
        self.queue.register("creator_collect", self._handle_creator_batch)
        self.queue.register("creator_crawl_all", self._handle_creator_batch)

    # ---------- 任务处理器 ----------
    def _handle_parse(self, job_id: str, on_stage: Callable[[str, str], None], cancel) -> dict:
        job = self.repo.job_json(job_id)
        assert job
        srcs = job["input_source_ids"]
        if not srcs:
            raise RuntimeError("任务缺少来源 ID")
        on_stage("parse", "开始解析")
        result = self.parse.parse_source(srcs[0])
        on_stage("done", "解析完成")
        return result

    def _handle_distill_single(self, job_id: str, on_stage, cancel) -> dict:
        job = self.repo.job_json(job_id)
        assert job
        src_id = job["input_source_ids"][0]
        outputs = job["selected_outputs"] or ["summary", "deep_dive"]
        return self.distill.distill_single(src_id, outputs, on_stage=on_stage, job_id=job_id)

    def _handle_distill_multi(self, job_id: str, on_stage, cancel) -> dict:
        job = self.repo.job_json(job_id)
        assert job
        return self.distill.distill_multi(
            job["input_source_ids"], job["topic"] or "综合专题",
            job["selected_outputs"] or ["synthesis"],
            audience=job["audience"], questions=job["questions"],
            on_stage=on_stage, job_id=job_id)

    def _prepare_creator_folders(
        self,
        creator: dict[str, Any] | None,
        work_items: list[dict[str, Any]],
        extra_groups: list[dict[str, Any]] | None = None,
    ) -> tuple[str | None, str | None, dict[tuple[str, str | None], tuple[str, str]]]:
        """根据博主与合集/系列清单创建数据库两级文件夹和本地磁盘目录。"""
        if not creator or not creator.get("mid"):
            return None, None, {}
        mid = str(creator["mid"])
        c_name = (creator.get("name") or creator.get("author") or "").strip() or f"UID_{mid}"
        creator_col_id = self.repo.ensure_creator_folder(
            mid,
            c_name,
            space_url=creator.get("space_url"),
            face=creator.get("face"),
            sign=creator.get("sign"),
        )
        self.parse.ensure_creator_disk_dir(c_name)
        sub_map: dict[tuple[str, str | None], tuple[str, str]] = {}

        def _ensure_sub(kind: str, gid: str | None, name: str, desc: str = "", cover: str | None = None) -> tuple[str, str]:
            norm_kind = kind if kind in ("season", "series", "uncategorized") else "uncategorized"
            norm_gid = str(gid) if (norm_kind != "uncategorized" and gid is not None) else None
            key = (norm_kind, norm_gid)
            if key in sub_map:
                return sub_map[key]
            sub_name = "未归类投稿" if norm_kind == "uncategorized" else (name or f"{norm_kind}_{norm_gid}")
            sub_id = self.repo.ensure_creator_subfolder(
                creator_col_id,
                mid,
                kind=norm_kind,
                group_id=norm_gid,
                name=sub_name,
                description=desc,
                cover_url=cover,
            )
            self.parse.ensure_creator_disk_dir(c_name, sub_name)
            sub_map[key] = (sub_id, sub_name)
            return sub_map[key]

        for g in extra_groups or []:
            if g.get("kind") in ("season", "series") and g.get("id"):
                _ensure_sub(g["kind"], str(g["id"]), g.get("name") or "", g.get("description") or "", g.get("cover_url"))

        for it in work_items:
            groups = it.get("groups") or []
            if groups:
                for g in groups:
                    _ensure_sub(
                        g.get("kind") or "uncategorized",
                        g.get("id"),
                        g.get("name") or "未归类投稿",
                        g.get("description") or "",
                        g.get("cover_url"),
                    )
            else:
                g_kind = it.get("group_kind") or "uncategorized"
                _ensure_sub(g_kind, it.get("group_id"), it.get("group_name") or "未归类投稿")

        return creator_col_id, c_name, sub_map

    def _assign_item_folders(
        self,
        sid: str,
        item: dict[str, Any],
        creator: dict[str, Any] | None,
        creator_col_id: str | None,
        creator_name: str | None,
        sub_map: dict[tuple[str, str | None], tuple[str, str]],
    ) -> None:
        if not creator or not creator_col_id or not creator_name:
            return
        mid = str(creator["mid"])
        groups = item.get("groups") or []
        if not groups:
            groups = [{
                "kind": item.get("group_kind") or "uncategorized",
                "id": item.get("group_id"),
                "name": item.get("group_name") or "未归类投稿",
            }]
        primary = groups[0]
        p_kind = primary.get("kind") if primary.get("kind") in ("season", "series", "uncategorized") else "uncategorized"
        p_gid = str(primary["id"]) if (p_kind != "uncategorized" and primary.get("id") is not None) else None
        sub_entry = sub_map.get((p_kind, p_gid))
        if not sub_entry:
            return
        sub_id, sub_name = sub_entry
        self.repo.assign_source_to_creator_folder(
            sid,
            creator_col_id,
            sub_id,
            sub_kind=p_kind,
            creator_name=creator_name,
            sub_name=sub_name,
            mid=mid,
            group_id=p_gid,
        )
        # 若视频同时属于多个合集/系列，补充附加到其他子文件夹中
        for extra_g in groups[1:]:
            ek = extra_g.get("kind")
            egid = str(extra_g["id"]) if extra_g.get("id") is not None else None
            if ek in ("season", "series") and (ek, egid) in sub_map:
                self.repo.add_sources_to_collection(sub_map[(ek, egid)][0], [sid])
        # 若该视频以前已生成过笔记，归类变更后同步迁移本地 Markdown 文件到对应文件夹
        self.distill.relocate_source_documents(sid)

    def _handle_creator_batch(self, job_id: str, on_stage, cancel) -> dict:
        """UP 主批量 / 全部入库 / 全量蒸馏：发现目录 → 建文件夹 → 采集/解析/蒸馏，支持断点续传。"""
        job = self.repo.job_json(job_id)
        assert job
        meta = job.get("meta") or json.loads(job["questions"] or "{}")
        mode = (meta.get("mode") or "distill").strip().lower()
        crawl_all = bool(meta.get("crawl_all"))
        creator_url = (meta.get("creator_url") or "").strip()
        creator = dict(meta["creator"]) if isinstance(meta.get("creator"), dict) else None
        raw_groups = list(meta.get("groups") or [])
        raw_items = list(meta.get("items") or [])
        raw_urls = list(meta.get("urls") or [])
        outputs = job["selected_outputs"] or ["summary", "transcript", "deep_dive"]
        want_synthesis = bool(meta.get("synthesize")) and mode != "collect_only"
        download_video = bool(meta.get("download_video")) and mode != "collect_only"

        uploads_blocked_reason: str | None = None
        discovered_groups: list[dict[str, Any]] = []
        work_items: list[dict[str, Any]] = []

        # 阶段 1：解析全量目录或展开整包勾选的合集/系列
        if crawl_all:
            if not creator_url and creator and creator.get("mid"):
                creator_url = str(creator["mid"])
            catalog = self.parse._bilibili().list_creator_all_catalog(
                creator_url, on_progress=on_stage, cancel=cancel,
            )
            creator = catalog["creator"]
            discovered_groups = [*(catalog.get("seasons") or []), *(catalog.get("series") or [])]
            work_items = catalog.get("items") or []
            uploads_blocked_reason = catalog.get("uploads_blocked_reason")
            # 缓存已发现的条目到 job meta，便于暂停恢复后继续
            meta = {
                **meta,
                "creator": creator,
                "discovered_total": len(work_items),
                "uploads_blocked_reason": uploads_blocked_reason,
            }
            self.repo.update_job(job_id, {"meta_json": meta})
        else:
            by_key: dict[str, dict[str, Any]] = {}
            adapter = self.parse._bilibili() if raw_groups else None
            c_mid = str((creator or {}).get("mid") or "")
            c_author = (creator or {}).get("name") or (creator or {}).get("author")

            for idx, g in enumerate(raw_groups, 1):
                if cancel.is_set():
                    break
                g_kind = g.get("kind")
                g_id = str(g.get("id") or "")
                g_name = g.get("name") or ""
                if not adapter or not c_mid or g_kind not in ("season", "series") or not g_id:
                    continue
                on_stage("discover", f"展开{('合集' if g_kind == 'season' else '系列')} [{idx}/{len(raw_groups)}] {g_name}")
                if g_kind == "season":
                    res = adapter.list_season_videos(
                        c_mid, g_id, fetch_all=True, author=c_author, group_name=g_name, cancel=cancel,
                    )
                else:
                    res = adapter.list_series_videos(
                        c_mid, g_id, fetch_all=True, author=c_author, group_name=g_name, cancel=cancel,
                    )
                discovered_groups.append({
                    "kind": g_kind, "id": g_id, "name": res["group_name"],
                    "description": res.get("description") or "", "cover_url": res.get("cover_url"),
                })
                for v in res["items"]:
                    key = v.get("bvid") or v["url"]
                    g_ref = {"kind": g_kind, "id": g_id, "name": res["group_name"], "cover_url": res.get("cover_url")}
                    if key not in by_key:
                        v["groups"] = [g_ref]
                        by_key[key] = v
                    else:
                        by_key[key].setdefault("groups", []).append(g_ref)

            for it in raw_items:
                if not isinstance(it, dict) or not (it.get("url") or "").strip():
                    continue
                key = it.get("bvid") or it["url"].strip()
                if key in by_key:
                    continue
                item_copy = dict(it)
                if creator and not item_copy.get("group_kind"):
                    item_copy["group_kind"] = "uncategorized"
                    item_copy["group_name"] = "未归类投稿"
                by_key[key] = item_copy

            for u in raw_urls:
                if not isinstance(u, str) or not u.strip():
                    continue
                clean_u = u.strip()
                if clean_u not in by_key and not any(v.get("url") == clean_u for v in by_key.values()):
                    entry: dict[str, Any] = {"url": clean_u, "_raw_url": True}
                    if creator:
                        entry["group_kind"] = "uncategorized"
                        entry["group_name"] = "未归类投稿"
                    by_key[clean_u] = entry

            work_items = list(by_key.values())

        if not work_items:
            raise RuntimeError("没有发现可处理的视频条目")

        # 阶段 2：建立博主主文件夹 + 合集/系列/未归类子文件夹（数据库 + 本地磁盘）
        creator_col_id: str | None = None
        creator_name: str | None = None
        sub_map: dict[tuple[str, str | None], tuple[str, str]] = {}
        if creator and creator.get("mid"):
            on_stage("organize", f"正在建立「{creator.get('name') or creator.get('mid')}」文件夹与合集目录")
            creator_col_id, creator_name, sub_map = self._prepare_creator_folders(
                creator, work_items, extra_groups=discovered_groups,
            )

        ok_ids: list[str] = []
        created_count = 0
        existing_count = 0
        skipped_distilled = 0
        failed: list[dict] = []
        total = len(work_items)

        def _inner_stage(prefix: str):
            def _cb(_s: str, _n: str) -> None:
                on_stage("distill", f"{prefix} · {_n}")
            return _cb

        # 阶段 3：逐条入库（collect_only）或采集 + 解析 + 蒸馏（distill）
        for i, item in enumerate(work_items, 1):
            if cancel.is_set():
                break
            url = (item.get("url") or "").strip()
            has_catalog_meta = bool(not item.get("_raw_url") and item.get("title") and item.get("bvid"))
            title_hint = (item.get("title") or url)[:32]
            on_stage("collect", f"[{i}/{total}] {'入库归类' if mode == 'collect_only' else '采集视频'}《{title_hint}》")
            try:
                if has_catalog_meta:
                    created = self.parse.upsert_source_from_catalog_item(item, cache_cover=True)
                else:
                    created = self.parse.create_source_from_url(url, fetch_now=True)
            except Exception as e:
                failed.append({"url": url, "title": item.get("title"), "stage": "collect", "error": str(e)})
                continue

            sid = created["id"]
            if created.get("duplicate"):
                existing_count += 1
            else:
                created_count += 1

            # 归入博主主文件夹 → 对应合集/系列/未归类子文件夹
            try:
                self._assign_item_folders(sid, item, creator, creator_col_id, creator_name, sub_map)
            except Exception:
                pass

            if mode == "collect_only":
                ok_ids.append(sid)
                continue

            # 断点续传：若所选产出均已存在且无需补下视频，直接复用跳过
            if not download_video and all(self.repo.source_has_doc_type(sid, o) for o in outputs):
                skipped_distilled += 1
                ok_ids.append(sid)
                continue

            try:
                on_stage("parse", f"[{i}/{total}] 获取字幕/转写" + ("并下载视频" if download_video else ""))
                self.parse.parse_source(sid, options={"download_video": download_video})
            except Exception as e:
                failed.append({"url": url, "title": created.get("title") or item.get("title"),
                               "stage": "parse", "error": str(e)})
                continue

            try:
                title_short = (created.get("title") or item.get("title") or url)[:30]
                on_stage("distill", f"[{i}/{total}] 蒸馏《{title_short}》")
                self.distill.distill_single(
                    sid, outputs, on_stage=_inner_stage(f"[{i}/{total}]"), job_id=job_id
                )
                ok_ids.append(sid)
            except Exception as e:
                failed.append({"url": url, "title": created.get("title") or item.get("title"),
                               "stage": "distill", "error": str(e)})

        synthesis_id = None
        if want_synthesis and len(ok_ids) >= 2 and not cancel.is_set():
            on_stage("synthesize", f"综合 {len(ok_ids)} 条来源")
            try:
                res = self.distill.distill_multi(
                    ok_ids, job["topic"] or (f"{creator_name} 专题蒸馏" if creator_name else "UP 主专题蒸馏"),
                    ["synthesis"],
                    on_stage=_inner_stage("综合专题"), job_id=job_id)
                synthesis_id = res["documents"].get("synthesis")
            except Exception as e:
                failed.append({"stage": "synthesize", "error": str(e)})

        summary = {
            "mode": mode,
            "crawl_all": crawl_all,
            "succeeded": len(ok_ids),
            "created": created_count,
            "existing": existing_count,
            "skipped_distilled": skipped_distilled,
            "failed": failed,
            "source_ids": ok_ids,
            "synthesis_document_id": synthesis_id,
            "creator_folder_id": creator_col_id,
            "creator_name": creator_name,
            "folder_count": len(sub_map),
            "uploads_blocked_reason": uploads_blocked_reason,
        }
        summary_json = json.dumps(summary, ensure_ascii=False)
        next_meta = {**meta, "summary": summary}
        self.repo.update_job(job_id, {
            "meta_json": next_meta,
            "audience": summary_json,
        })
        if failed and not ok_ids:
            first = failed[0]
            raise RuntimeError(f"全部 {total} 条失败。首条原因：{first.get('error')}")

        if mode == "collect_only":
            note = f"完成 {len(ok_ids)}/{total} 条入库"
            if sub_map:
                note += f"（已归入 {len(sub_map)} 个子文件夹）"
            if uploads_blocked_reason:
                note += " · 普通投稿受风控未全拉"
        else:
            note = f"成功 {len(ok_ids)}/{total}"
            if skipped_distilled:
                note += f"（复用已有 {skipped_distilled} 条）"
            if failed:
                note += f"，失败 {len(failed)} 条"
        self.repo.update_job(job_id, {
            "progress_note": note,
            "stage": "done" if (not failed and not uploads_blocked_reason) else "partial",
        })
        on_stage("done", note)
        return summary

    # ---------- 便捷：创建任务 ----------
    def enqueue_parse(self, source_ids: list[str], job_type: str = "parse") -> str:
        jid = self.repo.create_job(mode="single", job_type=job_type,
                                   input_source_ids=source_ids)
        self.queue.enqueue(jid)
        return jid

    def enqueue_distill_single(self, source_id: str, outputs: list[str]) -> str:
        jid = self.repo.create_job(mode="single", job_type="distill_single",
                                   input_source_ids=[source_id], selected_outputs=outputs)
        self.queue.enqueue(jid)
        return jid

    def enqueue_distill_multi(self, source_ids: list[str], topic: str,
                              outputs: list[str], audience: str | None = None,
                              questions: str | None = None) -> str:
        jid = self.repo.create_job(
            mode="multi_source", job_type="distill_multi_source",
            input_source_ids=source_ids, topic=topic, audience=audience,
            questions=questions, selected_outputs=outputs, priority=4)
        self.queue.enqueue(jid)
        return jid

    def enqueue_creator_batch(
        self,
        urls: list[str],
        outputs: list[str],
        topic: str | None = None,
        synthesize: bool = False,
        download_video: bool = False,
        *,
        creator: dict[str, Any] | None = None,
        items: list[dict[str, Any]] | None = None,
        groups: list[dict[str, Any]] | None = None,
        mode: str = "distill",
    ) -> str:
        """UP 主批量任务：支持勾选视频/整包合集，支持仅入库建目录或批量蒸馏。"""
        norm_mode = "collect_only" if mode == "collect_only" else "distill"
        meta: dict[str, Any] = {
            "urls": urls,
            "items": items or [],
            "groups": groups or [],
            "creator": creator,
            "mode": norm_mode,
            "crawl_all": False,
            "synthesize": bool(synthesize) and norm_mode != "collect_only",
            "download_video": bool(download_video) and norm_mode != "collect_only",
        }
        payload = json.dumps(meta, ensure_ascii=False)
        job_type = "creator_collect" if norm_mode == "collect_only" else "creator_batch"
        jid = self.repo.create_job(
            mode="multi_source",
            job_type=job_type,
            input_source_ids=[],
            topic=topic,
            questions=payload,
            selected_outputs=[] if norm_mode == "collect_only" else outputs,
            priority=3,
            meta_json=meta,
        )
        self.queue.enqueue(jid)
        return jid

    def enqueue_creator_crawl_all(
        self,
        creator_url: str,
        *,
        mode: str = "collect_only",
        outputs: list[str] | None = None,
        topic: str | None = None,
        synthesize: bool = False,
        download_video: bool = False,
        creator: dict[str, Any] | None = None,
    ) -> str:
        """一键全量拉取博主所有视频（合集 + 系列 + 未归类投稿），支持仅入库建目录或全量蒸馏。"""
        norm_mode = "collect_only" if mode == "collect_only" else "distill"
        meta: dict[str, Any] = {
            "creator_url": creator_url,
            "creator": creator,
            "mode": norm_mode,
            "crawl_all": True,
            "synthesize": bool(synthesize) and norm_mode != "collect_only",
            "download_video": bool(download_video) and norm_mode != "collect_only",
        }
        payload = json.dumps(meta, ensure_ascii=False)
        job_type = "creator_collect" if norm_mode == "collect_only" else "creator_crawl_all"
        jid = self.repo.create_job(
            mode="multi_source",
            job_type=job_type,
            input_source_ids=[],
            topic=topic,
            questions=payload,
            selected_outputs=[] if norm_mode == "collect_only" else (outputs or ["summary", "transcript", "deep_dive"]),
            priority=3,
            meta_json=meta,
        )
        self.queue.enqueue(jid)
        return jid

    def start(self) -> None:
        self.queue.start()

    def close(self) -> None:
        self.queue.stop()
        self.db.close()
