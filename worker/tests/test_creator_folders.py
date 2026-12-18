"""博主主页合集/系列读取、两级文件夹归档、本地分目录落盘与全量爬取测试。"""
from __future__ import annotations

import sqlite3
import time
import zipfile

import pytest

from app.adapters.bilibili import BilibiliAdapter
from app.adapters.http_client import FetchError
from app.db import Database


def _wait_job(ctx, jid, timeout=25):
    deadline = time.time() + timeout
    while time.time() < deadline:
        j = ctx.repo.job_json(jid)
        if j["status"] in ("completed", "failed", "cancelled"):
            return j
        time.sleep(0.05)
    raise AssertionError("任务超时未结束")


# ---------------- 1. 链接解析 ----------------
@pytest.mark.parametrize("url,mid,kind,sid", [
    ("https://space.bilibili.com/47439309", "47439309", None, None),
    ("https://space.bilibili.com/47439309/video", "47439309", None, None),
    ("https://space.bilibili.com/2142762/lists/3662502?type=season", "2142762", "season", "3662502"),
    ("https://space.bilibili.com/1958703906/lists/547718?type=series", "1958703906", "series", "547718"),
    ("https://space.bilibili.com/2142762/channel/collectiondetail?sid=57445", "2142762", "season", "57445"),
    ("https://space.bilibili.com/1958703906/channel/seriesdetail?sid=547718&ctype=0", "1958703906", "series", "547718"),
    ("47439309", "47439309", None, None),
])
def test_parse_space_target(url, mid, kind, sid):
    r = BilibiliAdapter.parse_space_target(url)
    assert r["mid"] == mid
    assert r["selected_kind"] == kind
    assert r["selected_id"] == sid


# ---------------- 2. 旧版数据库增量迁移 ----------------
def test_legacy_collections_table_migrates_cleanly(tmp_path):
    db_file = tmp_path / "legacy.sqlite"
    conn = sqlite3.connect(str(db_file))
    conn.execute(
        "CREATE TABLE collections ("
        "id TEXT PRIMARY KEY, name TEXT NOT NULL, description TEXT DEFAULT '', "
        "created_at TEXT NOT NULL, updated_at TEXT NOT NULL)"
    )
    conn.execute(
        "INSERT INTO collections VALUES('col_old', '老分组', '', '2025-01-01T00:00:00Z', '2025-01-01T00:00:00Z')"
    )
    conn.commit()
    conn.close()

    db = Database(db_file)
    try:
        row = db.query_one("SELECT id, name, kind, parent_id, external_key FROM collections WHERE id='col_old'")
        assert row is not None
        assert row["name"] == "老分组"
        assert row["kind"] == "group"
        assert row["parent_id"] is None
        assert row["external_key"] is None
    finally:
        db.close()


# ---------------- 3. 博主概览与 412 优雅降级 ----------------
def test_creator_overview_graceful_fallback_on_uploads_412(monkeypatch):
    monkeypatch.setattr(BilibiliAdapter, "_get_wbi_keys", lambda self: ("img" * 10, "sub" * 10))
    monkeypatch.setattr(BilibiliAdapter, "_guest_cookie", lambda self: "buvid3=fake")
    monkeypatch.setattr("app.adapters.bilibili.time.sleep", lambda *_a, **_k: None)

    def fake_fetch(url, headers=None, timeout=30.0):
        if "/x/web-interface/card" in url:
            return {"code": 0, "data": {
                "card": {"name": "载珠之舟", "face": "//i0.hdslb.com/face.jpg", "sign": "人文地理"},
                "archive_count": 69, "follower": 89000,
            }}
        if "seasons_series_list" in url:
            return {"code": 0, "data": {"items_lists": {
                "page": {"page_num": 1, "page_size": 20, "total": 2},
                "seasons_list": [{
                    "meta": {"season_id": 1001, "name": "合集·国中吾见", "total": 10, "ptime": 1700000000},
                }],
                "series_list": [{
                    "meta": {"series_id": 2001, "name": "番外故事", "total": 3, "mtime": 1700000100},
                }],
            }}}
        if "/x/space/wbi/arc/search" in url:
            raise FetchError("HTTP 412", 412)
        raise AssertionError(f"unexpected url: {url}")

    monkeypatch.setattr("app.adapters.bilibili.fetch_json", fake_fetch)

    ov = BilibiliAdapter().get_creator_overview("https://space.bilibili.com/47439309")
    assert ov["author"] == "载珠之舟"
    assert len(ov["seasons"]) == 1
    assert ov["seasons"][0]["name"] == "合集·国中吾见"
    assert len(ov["series"]) == 1
    assert ov["series"][0]["name"] == "系列·番外故事"
    # 投稿列表被 412 拦截但整体不报错，合集与系列仍可用
    assert ov["uploads"]["blocked"] is True
    assert ov["uploads"]["items"] == []


# ---------------- 4. 全量目录拉取去重与归类 ----------------
def test_creator_all_catalog_assigns_seasons_series_and_uncategorized(monkeypatch):
    monkeypatch.setattr(BilibiliAdapter, "_get_wbi_keys", lambda self: ("img" * 10, "sub" * 10))
    monkeypatch.setattr(BilibiliAdapter, "_guest_cookie", lambda self: "buvid3=fake")
    monkeypatch.setattr("app.adapters.bilibili.time.sleep", lambda *_a, **_k: None)

    def fake_fetch(url, headers=None, timeout=30.0):
        if "/x/web-interface/card" in url:
            return {"code": 0, "data": {"card": {"name": "载珠之舟", "face": "", "sign": ""}, "archive_count": 3}}
        if "seasons_series_list" in url:
            return {"code": 0, "data": {"items_lists": {
                "page": {"page_num": 1, "page_size": 20, "total": 2},
                "seasons_list": [{"meta": {"season_id": 101, "name": "国中吾见", "total": 1}}],
                "series_list": [{"meta": {"series_id": 202, "name": "番外", "total": 1}}],
            }}}
        if "seasons_archives_list" in url:
            return {"code": 0, "data": {
                "meta": {"name": "国中吾见", "total": 1},
                "page": {"page_num": 1, "page_size": 30, "total": 1},
                "archives": [{"bvid": "BV1season0001", "title": "遇见两淮", "duration": 1800, "pubdate": 1700000001, "pic": "", "stat": {"view": 5000}}],
            }}
        if "/x/series/archives" in url:
            return {"code": 0, "data": {
                "page": {"num": 1, "size": 30, "total": 1},
                "archives": [{"bvid": "BV1series0001", "title": "十年爱情", "duration": 1200, "pubdate": 1700000002, "pic": "", "stat": {"view": 8000}}],
            }}
        if "/x/space/wbi/arc/search" in url:
            return {"code": 0, "data": {
                "page": {"count": 3, "pn": 1, "ps": 50},
                "list": {"vlist": [
                    {"bvid": "BV1season0001", "title": "遇见两淮", "author": "载珠之舟", "length": "30:00", "created": 1700000001, "pic": "", "description": "desc1", "play": 5000},
                    {"bvid": "BV1series0001", "title": "十年爱情", "author": "载珠之舟", "length": "20:00", "created": 1700000002, "pic": "", "description": "desc2", "play": 8000},
                    {"bvid": "BV1loose00001", "title": "单期散篇", "author": "载珠之舟", "length": "10:00", "created": 1700000003, "pic": "", "description": "desc3", "play": 3000},
                ]},
            }}
        raise AssertionError(f"unexpected url: {url}")

    monkeypatch.setattr("app.adapters.bilibili.fetch_json", fake_fetch)
    cat = BilibiliAdapter().list_creator_all_catalog("https://space.bilibili.com/47439309")
    assert cat["total"] == 3
    by_bv = {x["bvid"]: x for x in cat["items"]}
    assert by_bv["BV1season0001"]["group_kind"] == "season"
    assert by_bv["BV1season0001"]["group_name"] == "合集·国中吾见"
    assert by_bv["BV1series0001"]["group_kind"] == "series"
    assert by_bv["BV1series0001"]["group_name"] == "系列·番外"
    assert by_bv["BV1loose00001"]["group_kind"] == "uncategorized"
    assert by_bv["BV1loose00001"]["group_name"] == "未归类投稿"


# ---------------- 5. 端到端：全量入库建目录 + 蒸馏落盘 + 文件夹树 + ZIP 导出 ----------------
def test_crawl_all_collect_then_distill_disk_folders_and_zip(client, ctx, monkeypatch, sample_segments):
    fake_catalog = {
        "creator": {"mid": "47439309", "name": "载珠之舟", "face": None, "sign": "人文地理", "space_url": "https://space.bilibili.com/47439309"},
        "seasons": [{"kind": "season", "id": "101", "name": "合集·国中吾见", "total": 1, "description": "", "cover_url": None}],
        "series": [],
        "items": [
            {
                "bvid": "BV1season0001", "title": "遇见两淮", "url": "https://www.bilibili.com/video/BV1season0001",
                "author": "载珠之舟", "duration_ms": 1800000, "published_at": "2025-08-20T00:00:00Z",
                "cover_url": None, "description": "", "play": 1500000,
                "group_kind": "season", "group_id": "101", "group_name": "合集·国中吾见",
                "groups": [{"kind": "season", "id": "101", "name": "合集·国中吾见"}],
            },
            {
                "bvid": "BV1loose00001", "title": "普通家族的77年", "url": "https://www.bilibili.com/video/BV1loose00001",
                "author": "载珠之舟", "duration_ms": 1200000, "published_at": "2025-09-01T00:00:00Z",
                "cover_url": None, "description": "", "play": 130000,
                "group_kind": "uncategorized", "group_id": None, "group_name": "未归类投稿",
                "groups": [{"kind": "uncategorized", "id": None, "name": "未归类投稿"}],
            },
        ],
        "total": 2,
        "uploads_blocked_reason": None,
    }
    monkeypatch.setattr(BilibiliAdapter, "list_creator_all_catalog", lambda self, *a, **k: fake_catalog)

    # 第一步：全部入库（仅建目录与链接）
    r1 = client.post("/api/creator/crawl-all", {"url": "https://space.bilibili.com/47439309", "mode": "collect_only"})
    job1 = _wait_job(ctx, r1["job_id"])
    assert job1["status"] == "completed", job1["error_message"]
    summary1 = job1["meta"]["summary"]
    assert summary1["mode"] == "collect_only"
    assert summary1["succeeded"] == 2
    creator_col_id = summary1["creator_folder_id"]
    assert creator_col_id

    # 检查磁盘真实文件夹已创建
    creators_root = ctx.storage.root / "knowledge" / "creators"
    assert (creators_root / "载珠之舟" / "合集·国中吾见").is_dir()
    assert (creators_root / "载珠之舟" / "未归类投稿").is_dir()

    # 检查文件夹树 API 与筛选 API
    tree = client.get("/api/folders/tree")
    assert len(tree["creators"]) == 1
    cnode = tree["creators"][0]
    assert cnode["name"] == "载珠之舟"
    assert cnode["source_count"] == 2
    child_map = {ch["name"]: ch for ch in cnode["children"]}
    assert child_map["合集·国中吾见"]["source_count"] == 1
    assert child_map["未归类投稿"]["source_count"] == 1

    all_in_creator = client.get(f"/api/sources?collection_id={creator_col_id}")
    assert all_in_creator["total"] == 2
    only_season = client.get(f"/api/sources?collection_id={child_map['合集·国中吾见']['id']}")
    assert only_season["total"] == 1
    assert only_season["items"][0]["title"] == "遇见两淮"
    assert only_season["items"][0]["folder"]["creator_name"] == "载珠之舟"
    assert only_season["items"][0]["folder"]["group_name"] == "合集·国中吾见"

    # 第二步：一键全量蒸馏，验证 Markdown 笔记落盘到对应两级文件夹中
    def fake_parse(self, source_id, *, options=None):
        self.repo.replace_segments(source_id, sample_segments)
        self.repo.update_source(source_id, {"status": "parsed"})
        return {"segments": len(sample_segments)}

    monkeypatch.setattr("app.services.parse.ParseService.parse_source", fake_parse)
    monkeypatch.setattr("app.services.distill.DistillService._ensure_section_keyframes", lambda *a, **k: None)
    r2 = client.post("/api/creator/crawl-all", {
        "url": "https://space.bilibili.com/47439309",
        "mode": "distill",
        "outputs": ["summary", "transcript"],
        "synthesize": True,
        "topic": "载珠之舟全集",
    })
    job2 = _wait_job(ctx, r2["job_id"])
    assert job2["status"] == "completed", job2["error_message"]

    # 检查两级磁盘目录下的真实 .md 文件
    season_mds = list((creators_root / "载珠之舟" / "合集·国中吾见").glob("*.md"))
    loose_mds = list((creators_root / "载珠之舟" / "未归类投稿").glob("*.md"))
    synth_mds = list((creators_root / "载珠之舟").glob("*.md"))
    assert any("遇见两淮" in p.name and "精华摘要" in p.name for p in season_mds)
    assert any("普通家族的77年" in p.name and "精华摘要" in p.name for p in loose_mds)
    assert any("综合蒸馏" in p.name for p in synth_mds)

    # 第三步：再次触发同产出蒸馏 -> 断点续传自动跳过已生成视频（不重复调用 parse）
    parse_calls = {"n": 0}

    def counted_parse(self, source_id, *, options=None):
        parse_calls["n"] += 1
        return {"segments": len(sample_segments)}

    monkeypatch.setattr("app.services.parse.ParseService.parse_source", counted_parse)
    r3 = client.post("/api/creator/crawl-all", {
        "url": "https://space.bilibili.com/47439309",
        "mode": "distill",
        "outputs": ["summary", "transcript"],
    })
    job3 = _wait_job(ctx, r3["job_id"])
    assert job3["status"] == "completed"
    assert job3["meta"]["summary"]["skipped_distilled"] == 2
    assert parse_calls["n"] == 0

    # 第四步：文档按目录筛选 + ZIP 打包导出（保留 博主名/合集名/*.md 结构）
    docs_in_season = client.get(f"/api/documents?collection_id={child_map['合集·国中吾见']['id']}")
    assert len(docs_in_season["items"]) == 2
    docs_in_creator = client.get(f"/api/documents?collection_id={creator_col_id}")
    assert len(docs_in_creator["items"]) == 5
    zres = client.post(f"/api/folders/{creator_col_id}/export-zip", {})
    assert zres["documents"] == 5
    zip_path = ctx.storage.resolve_rel(zres["relpath"])
    assert zip_path and zip_path.is_file()
    with zipfile.ZipFile(zip_path, "r") as zf:
        names = zf.namelist()
    assert any(n.startswith("载珠之舟/合集·国中吾见/") for n in names)
    assert any(n.startswith("载珠之舟/未归类投稿/") for n in names)


def test_batch_whole_group_and_doc_relocation(client, ctx, monkeypatch, sample_segments):
    """整包勾选合集时自动展开并归类，且能把原在「未归类投稿」的旧笔记迁移到真实合集目录。"""
    creator = {"mid": "47439309", "name": "载珠之舟", "space_url": "https://space.bilibili.com/47439309"}
    video_item = {
        "bvid": "BV1move000001", "title": "迁徙测试视频", "url": "https://www.bilibili.com/video/BV1move000001",
        "author": "载珠之舟", "duration_ms": 600000, "published_at": "2025-08-20T00:00:00Z",
        "cover_url": None, "description": "", "play": 1000,
    }

    def fake_parse(self, source_id, *, options=None):
        self.repo.replace_segments(source_id, sample_segments)
        self.repo.update_source(source_id, {"status": "parsed"})
        return {"segments": len(sample_segments)}

    monkeypatch.setattr("app.services.parse.ParseService.parse_source", fake_parse)
    monkeypatch.setattr("app.services.distill.DistillService._ensure_section_keyframes", lambda *a, **k: None)

    # 先作为单选视频落入「未归类投稿」并生成摘要
    r1 = client.post("/api/creator/batch-distill", {
        "creator": creator,
        "items": [video_item],
        "mode": "distill",
        "outputs": ["summary"],
    })
    j1 = _wait_job(ctx, r1["job_id"])
    assert j1["status"] == "completed", j1["error_message"]
    creators_root = ctx.storage.root / "knowledge" / "creators"
    assert list((creators_root / "载珠之舟" / "未归类投稿").glob("*.md"))

    # 随后整包勾选包含该视频的「合集·国中吾见」仅入库归类 -> 自动从「未归类投稿」迁入合集目录并移动 .md
    monkeypatch.setattr(BilibiliAdapter, "list_season_videos", lambda self, *a, **k: {
        "mid": "47439309", "kind": "season", "group_id": "101", "group_name": "合集·国中吾见",
        "description": "", "cover_url": None, "total": 1, "page": 1, "has_more": False,
        "items": [{**video_item, "group_kind": "season", "group_id": "101", "group_name": "合集·国中吾见"}],
    })
    r2 = client.post("/api/creator/batch-distill", {
        "creator": creator,
        "groups": [{"kind": "season", "id": "101", "name": "合集·国中吾见", "total": 1}],
        "mode": "collect_only",
    })
    j2 = _wait_job(ctx, r2["job_id"])
    assert j2["status"] == "completed", j2["error_message"]

    # 确认笔记已迁至「合集·国中吾见」，原「未归类投稿」中不再有该文件与素材
    assert list((creators_root / "载珠之舟" / "合集·国中吾见").glob("*.md"))
    assert not list((creators_root / "载珠之舟" / "未归类投稿").glob("*.md"))
    tree = client.get("/api/folders/tree")
    child_map = {ch["name"]: ch for ch in tree["creators"][0]["children"]}
    assert child_map["合集·国中吾见"]["source_count"] == 1
    assert child_map["未归类投稿"]["source_count"] == 0


def test_api_creator_overview_and_group_videos(client, monkeypatch):
    monkeypatch.setattr(BilibiliAdapter, "get_creator_overview", lambda self, *a, **k: {
        "mid": "47439309", "author": "载珠之舟", "face": None, "sign": "", "archive_count": 10,
        "fans": 1000, "space_url": "https://space.bilibili.com/47439309",
        "selected_kind": None, "selected_id": None,
        "seasons": [{"kind": "season", "id": "101", "name": "合集·国中吾见", "total": 10, "description": "", "cover_url": None, "updated_at": None}],
        "series": [], "collections_error": None,
        "uploads": {"total": 10, "page": 1, "has_more": False, "items": [], "partial": False, "blocked": False, "blocked_reason": None},
    })
    monkeypatch.setattr(BilibiliAdapter, "list_season_videos", lambda self, *a, **k: {
        "mid": "47439309", "kind": "season", "group_id": "101", "group_name": "合集·国中吾见",
        "description": "", "cover_url": None, "total": 1, "page": 1, "has_more": False,
        "items": [{"bvid": "BV1g0000001", "title": "测试EP1", "url": "https://www.bilibili.com/video/BV1g0000001"}],
    })

    ov = client.post("/api/creator/overview", {"url": "https://space.bilibili.com/47439309"})
    assert ov["author"] == "载珠之舟"
    assert len(ov["seasons"]) == 1
    gv = client.post("/api/creator/group-videos", {"mid": "47439309", "kind": "season", "group_id": "101"})
    assert gv["total"] == 1
    assert gv["items"][0]["collected"] is False


def test_backfill_legacy_bilibili_sources_and_upgrade_with_mid(ctx):
    """历史存量 B站视频自动按作者建文件夹，后续收到真实 UID 时原地升级不重名。"""
    s1 = ctx.repo.create_source({
        "source_type": "video", "platform": "bilibili", "title": "旧视频1", "author": "艺杯羹",
        "original_url": "https://www.bilibili.com/video/BV1legacy0001", "status": "parsed",
    })
    s2 = ctx.repo.create_source({
        "source_type": "video", "platform": "bilibili", "title": "旧视频2", "author": "罗翔说刑法",
        "original_url": "https://www.bilibili.com/video/BV1legacy0002", "status": "parse_failed",
    })
    s3 = ctx.repo.create_source({
        "source_type": "article", "platform": "local", "title": "本地笔记", "status": "parsed",
    })

    moved = ctx.repo.backfill_creator_folders(storage=ctx.storage, distill_service=ctx.distill)
    assert moved == 2
    tree = ctx.repo.folder_tree(ctx.storage.root)
    names = {c["name"]: c for c in tree["creators"]}
    assert set(names.keys()) == {"艺杯羹", "罗翔说刑法"}
    assert names["艺杯羹"]["source_count"] == 1
    assert names["罗翔说刑法"]["failed_count"] == 1
    assert tree["ungrouped_source_count"] == 1
    assert s1 and s2 and s3

    # 后续用真实 UID 514304087 访问「艺杯羹」时应原地升级，不产生第二个「艺杯羹」文件夹
    upgraded_id = ctx.repo.ensure_creator_folder("514304087", "艺杯羹")
    assert upgraded_id == names["艺杯羹"]["id"]
    tree2 = ctx.repo.folder_tree(ctx.storage.root)
    assert len([c for c in tree2["creators"] if c["name"] == "艺杯羹"]) == 1


def test_single_video_with_ugc_season_auto_assigns_season_folder(ctx, monkeypatch):
    """单链接导入自带 ugc_season 时自动落入「博主 / 合集」两级目录。"""
    monkeypatch.setattr(
        "app.services.parse.ParseService.preview_url",
        lambda self, url: {
            "title": "遇见两淮", "platform": "bilibili", "source_type": "video",
            "canonical_url": url, "author": "载珠之舟", "duration_ms": 1800000,
            "description": "", "cover_url": None, "published_at": None,
            "extra": {
                "bvid": "BV1single0001", "cid": 123,
                "owner_mid": "47439309",
                "ugc_season_id": "999", "ugc_season_title": "合集·国中吾见",
            },
            "capabilities": {},
        },
    )
    res = ctx.parse.create_source_from_url("https://www.bilibili.com/video/BV1single0001", fetch_now=True)
    assert res["duplicate"] is False
    tree = ctx.repo.folder_tree(ctx.storage.root)
    c = next(x for x in tree["creators"] if x["name"] == "载珠之舟")
    assert any(ch["name"] == "合集·国中吾见" and ch["source_count"] == 1 for ch in c["children"])
