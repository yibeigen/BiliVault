"""B站适配器（方案 §6.2）。

只使用 B站 公开 Web 接口；不实现登录绕过、验证码绕过或付费墙绕过。
AI 大字幕通常需要用户自己的 Cookie；未配置时明确返回 NO_SUBTITLE 并提示手动导入。
"""
from __future__ import annotations

import hashlib
import json
import re
import time
import urllib.parse
from typing import Any

from ..config import USER_AGENT
from .http_client import FetchError, fetch_json

BV_RE = re.compile(r"(BV[0-9A-Za-z]{10})")
AV_RE = re.compile(r"av(\d+)", re.I)
SHORT_RE = re.compile(r"https?://b23\.tv/[0-9A-Za-z]+")

MIXIN_KEY_ENC_TAB = [
    46, 47, 18, 2, 53, 8, 23, 32, 15, 50, 10, 31, 58, 3, 45, 35, 27, 43, 5, 49,
    33, 9, 42, 19, 29, 28, 14, 39, 12, 38, 41, 13, 37, 48, 7, 16, 24, 55, 40, 61,
    26, 17, 0, 1, 60, 51, 30, 4, 22, 25, 54, 21, 56, 59, 6, 63, 57, 62, 11, 36,
    20, 34, 44, 52,
]

API_VIEW = "https://api.bilibili.com/x/web-interface/wbi/view"
API_NAV = "https://api.bilibili.com/x/web-interface/nav"
API_CARD = "https://api.bilibili.com/x/web-interface/card"
API_PLAYER = "https://api.bilibili.com/x/player/wbi/v2"
API_SEASONS = "https://api.bilibili.com/x/polymer/web-space/seasons_series_list"
API_SEASON_ARCHIVES = "https://api.bilibili.com/x/polymer/web-space/seasons_archives_list"
API_SERIES_META = "https://api.bilibili.com/x/series/series"
API_SERIES_ARCHIVES = "https://api.bilibili.com/x/series/archives"
API_ARC_SEARCH = "https://api.bilibili.com/x/space/wbi/arc/search"
API_QR_GENERATE = "https://passport.bilibili.com/x/passport-login/web/qrcode/generate"
API_QR_POLL = "https://passport.bilibili.com/x/passport-login/web/qrcode/poll"
API_TOVIEW = "https://api.bilibili.com/x/v2/history/toview/web"
API_FAV_FOLDERS = "https://api.bilibili.com/x/v3/fav/folder/created/list-all"
API_FAV_RESOURCES = "https://api.bilibili.com/x/v3/fav/resource/list"

# UP 主投稿列表接口对请求头较敏感：缺少浏览器指纹类头会被风控拦截（-352 / HTTP 412）。
_BROWSER_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)
SPACE_MID_RE = re.compile(r"space\.bilibili\.com/(\d+)")
SPACE_LISTS_RE = re.compile(r"space\.bilibili\.com/(\d+)/lists/(\d+)")
# 单页最大 50（ps=100 会被拒绝）
ARC_PAGE_SIZE = 50

_HEADERS_BASE = {
    "User-Agent": USER_AGENT,
    "Referer": "https://www.bilibili.com/",
    "Origin": "https://www.bilibili.com",
    "Accept": "application/json, text/plain, */*",
}


class BilibiliError(Exception):
    """带明确 code 的平台错误，便于前端展示真实原因。"""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


def _mixin_key(orig: str) -> str:
    return "".join(orig[i] for i in MIXIN_KEY_ENC_TAB if i < len(orig))[:32]


def _sign(params: dict[str, Any], img_key: str, sub_key: str) -> dict[str, Any]:
    mixin = _mixin_key(img_key + sub_key)
    params = dict(params)
    params["wts"] = int(time.time())
    params = dict(sorted(params.items()))
    params = {
        k: "".join(ch for ch in str(v) if ch not in "!'()*") for k, v in params.items()
    }
    query = urllib.parse.urlencode(params)
    params["w_rid"] = hashlib.md5((query + mixin).encode()).hexdigest()
    return params


class BilibiliAdapter:
    platform = "bilibili"
    source_type = "video"

    def __init__(self, cookie: str = "") -> None:
        self.cookie = cookie.strip()
        self._wbi: tuple[str, str] | None = None

    # ---------- 识别 ----------
    @staticmethod
    def can_handle(url: str) -> bool:
        raw = (url or "").strip()
        if re.fullmatch(r"BV[0-9A-Za-z]{10}", raw):
            return True
        low = raw.lower()
        return (
            "bilibili.com/video/" in low
            or "bilibili.com/list/" in low
            or "space.bilibili.com" in low
            or "b23.tv" in low
        )

    @staticmethod
    def capabilities() -> dict[str, Any]:
        return {
            "metadata": True,
            "collection": True,
            "subtitle": True,   # 需要视频本身有字幕；AI 字幕需要 Cookie
            "audio": True,      # 支持通过 yt-dlp 拉取音频流配合 ASR 转写
            "video": True,      # 支持勾选同时下载原视频
            "requires_login": False,
            "notes": "AI 大字幕需要登录 B站；无字幕时可开启语音转写（ASR）或勾选下载原视频。",
        }

    # ---------- 官方扫码登录 ----------
    @staticmethod
    def qr_generate() -> dict[str, str]:
        """调用 B站官方 Web 扫码登录接口生成二维码及 qrcode_key。"""
        import base64
        import io
        data = fetch_json(API_QR_GENERATE, headers=_HEADERS_BASE)
        if data.get("code") != 0:
            raise BilibiliError("QR_FAILED", f"生成登录二维码失败：{data.get('message') or data.get('code')}")
        d = data.get("data") or {}
        qr_url = d.get("url") or ""
        qr_key = d.get("qrcode_key") or ""
        if not qr_url or not qr_key:
            raise BilibiliError("QR_FAILED", "B站未返回有效二维码链接")
        qr_image = ""
        try:
            import qrcode  # type: ignore
            img = qrcode.make(qr_url, box_size=6, border=2)
            buf = io.BytesIO()
            img.save(buf, format="PNG")
            qr_image = "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode("ascii")
        except Exception:
            qr_image = ""
        return {"qrcode_key": qr_key, "url": qr_url, "qr_image": qr_image}

    @staticmethod
    def qr_poll(qrcode_key: str) -> dict[str, Any]:
        """轮询扫码状态；确认登录后提取 Set-Cookie 返回给调用方保存。"""
        import httpx
        from .http_client import validate_public_url
        key = (qrcode_key or "").strip()
        if not key:
            raise BilibiliError("QR_MISSING_KEY", "缺少 qrcode_key")
        url = f"{API_QR_POLL}?{urllib.parse.urlencode({'qrcode_key': key})}"
        validate_public_url(url)
        try:
            with httpx.Client(timeout=15.0, follow_redirects=True, trust_env=True) as client:
                resp = client.get(url, headers=_HEADERS_BASE)
                data = resp.json()
                jar = dict(client.cookies)
        except Exception as e:
            raise BilibiliError("QR_POLL_FAILED", f"查询扫码状态失败：{e}") from e
        if data.get("code") != 0:
            raise BilibiliError("QR_POLL_FAILED", f"查询扫码状态异常：{data.get('message') or data.get('code')}")
        d = data.get("data") or {}
        code = d.get("code")
        if code == 86101:
            return {"status": "waiting", "message": "等待手机 B站 App 扫码"}
        if code == 86090:
            return {"status": "scanned", "message": "已扫码，请在手机上点击确认登录"}
        if code == 86038:
            return {"status": "expired", "message": "二维码已过期，请重新生成"}
        if code == 0:
            # 补充从回调 url 查询参数中兜底提取 SESSDATA / bili_jct
            cb_url = d.get("url") or ""
            if cb_url and not jar.get("SESSDATA"):
                qs = urllib.parse.parse_qs(urllib.parse.urlparse(cb_url).query)
                for ck in ("SESSDATA", "bili_jct", "DedeUserID", "DedeUserID__ckMd5"):
                    if qs.get(ck):
                        jar[ck] = qs[ck][0]
            cookie_str = "; ".join(f"{k}={v}" for k, v in jar.items() if v)
            if not cookie_str:
                raise BilibiliError("QR_NO_COOKIE", "登录已确认但未获取到 Cookie，请尝试手动复制 Cookie")
            return {"status": "confirmed", "cookie": cookie_str, "message": "登录成功"}
        return {"status": "waiting", "message": d.get("message") or f"状态码 {code}"}

    # ---------- 基础请求 ----------
    def _headers(self, extra: dict[str, str] | None = None) -> dict[str, str]:
        h = dict(_HEADERS_BASE)
        if self.cookie:
            h["Cookie"] = self.cookie
        if extra:
            h.update(extra)
        return h

    def _get_wbi_keys(self) -> tuple[str, str]:
        if self._wbi:
            return self._wbi
        try:
            data = fetch_json(API_NAV, headers=self._headers())
        except FetchError as e:
            raise BilibiliError("WBI_UNAVAILABLE", f"获取 B站签名密钥失败：{e}") from e
        wbi = (data.get("data") or {}).get("wbi_img") or {}
        img = wbi.get("img_url", "")
        sub = wbi.get("sub_url", "")
        if not img or not sub:
            raise BilibiliError("WBI_UNAVAILABLE", "无法获取 B站签名密钥（wbi_img 为空）")
        img_key = img.rsplit("/", 1)[-1].split(".")[0]
        sub_key = sub.rsplit("/", 1)[-1].split(".")[0]
        self._wbi = (img_key, sub_key)
        return self._wbi

    # ---------- 链接解析 ----------
    def normalize_url(self, url: str) -> str:
        url = url.strip()
        if re.fullmatch(r"BV[0-9A-Za-z]{10}", url):
            return f"https://www.bilibili.com/video/{url}"
        if SHORT_RE.match(url):
            # 短链：跟随重定向拿真实地址（优先 HEAD，避免下载整页 HTML）
            import httpx
            from .http_client import _redirect_guard, validate_public_url
            validate_public_url(url)
            try:
                with httpx.Client(
                    follow_redirects=True,
                    timeout=15,
                    trust_env=True,
                    headers={"User-Agent": USER_AGENT},
                    event_hooks={"response": [_redirect_guard]},
                ) as c:
                    resp = c.head(url)
                    if resp.status_code >= 400:
                        resp = c.get(url)
                return str(resp.url)
            except (httpx.HTTPError, FetchError) as e:
                raise BilibiliError("SHORTLINK_FAILED", f"短链解析失败：{e}") from e
        return url

    @staticmethod
    def extract_bvid(url: str) -> str:
        m = BV_RE.search(url)
        if m:
            return m.group(1)
        m = AV_RE.search(url)
        if m:
            raise BilibiliError("NEED_BVID", f"暂不支持 av 号直链，请使用 BV 号链接：{m.group(0)}")
        raise BilibiliError("NO_BVID", "链接中未找到 BV 号，请粘贴完整视频链接")

    @staticmethod
    def extract_page(url: str) -> int:
        parsed = urllib.parse.urlparse(url)
        qs = urllib.parse.parse_qs(parsed.query)
        try:
            return max(1, int(qs.get("p", ["1"])[0]))
        except (ValueError, IndexError):
            return 1

    # ---------- 元数据 ----------
    def resolve_metadata(self, url: str) -> dict[str, Any]:
        real = self.normalize_url(url)
        bvid = self.extract_bvid(real)
        page = self.extract_page(real)
        img_key, sub_key = self._get_wbi_keys()
        params = _sign({"bvid": bvid}, img_key, sub_key)
        try:
            data = fetch_json(
                f"{API_VIEW}?{urllib.parse.urlencode(params)}", headers=self._headers())
        except FetchError as e:
            raise BilibiliError("API_FAILED", f"获取视频信息失败：{e}") from e
        if data.get("code") != 0:
            raise BilibiliError(
                f"API_CODE_{data.get('code')}",
                f"B站接口返回错误：{data.get('message') or data.get('code')}",
            )
        d = data.get("data") or {}
        pages = d.get("pages") or []
        cid = d.get("cid")
        part_title = None
        if pages and 1 <= page <= len(pages):
            cid = pages[page - 1].get("cid") or cid
            if len(pages) > 1:
                part_title = pages[page - 1].get("part")
        duration_s = d.get("duration") or 0
        title = d.get("title") or "(无标题)"
        if part_title:
            title = f"{title} - P{page} {part_title}"
        owner = d.get("owner") or {}
        ugc_season = d.get("ugc_season") or {}
        extra: dict[str, Any] = {
            "bvid": bvid,
            "aid": d.get("aid"),
            "cid": cid,
            "page": page,
            "page_count": len(pages),
            "pages": [
                {"page": i + 1, "cid": p.get("cid"), "part": p.get("part"), "duration": p.get("duration")}
                for i, p in enumerate(pages)
            ],
            "stat": d.get("stat"),
        }
        if owner.get("mid") is not None:
            extra["owner_mid"] = str(owner["mid"])
        if owner.get("face"):
            extra["owner_face"] = _https(owner.get("face"))
        if ugc_season.get("id") and ugc_season.get("title"):
            extra["ugc_season_id"] = str(ugc_season["id"])
            extra["ugc_season_title"] = self._format_group_name(
                "season", str(ugc_season["title"]), str(ugc_season["id"])
            )
            if ugc_season.get("cover"):
                extra["ugc_season_cover"] = _https(ugc_season.get("cover"))
        return {
            "title": title,
            "author": owner.get("name"),
            "description": (d.get("desc") or "").strip(),
            "cover_url": _https(d.get("pic")),
            "duration_ms": int(duration_s) * 1000 if duration_s else None,
            "published_at": _ts_to_iso(d.get("pubdate")),
            "canonical_url": f"https://www.bilibili.com/video/{bvid}"
                             + (f"?p={page}" if page > 1 else ""),
            "extra": extra,
        }

    # ---------- 字幕 ----------
    def get_transcript(self, extra: dict[str, Any]) -> dict[str, Any]:
        """优先取已有字幕（人工/AI）。找不到时抛 BilibiliError 说明原因。"""
        bvid = extra.get("bvid")
        cid = extra.get("cid")
        if not bvid or not cid:
            raise BilibiliError("MISSING_IDS", "缺少 bvid 或 cid，无法获取字幕")
        img_key, sub_key = self._get_wbi_keys()
        params = _sign({"bvid": bvid, "cid": cid}, img_key, sub_key)
        try:
            data = fetch_json(
                f"{API_PLAYER}?{urllib.parse.urlencode(params)}", headers=self._headers())
        except FetchError as e:
            raise BilibiliError("API_FAILED", f"获取字幕列表失败：{e}") from e
        if data.get("code") != 0:
            raise BilibiliError(
                f"API_CODE_{data.get('code')}",
                f"B站字幕接口返回 {data.get('code')}：{data.get('message')}",
            )
        subtitle = (data.get("data") or {}).get("subtitle") or {}
        items = subtitle.get("subtitles") or []
        if not items:
            if not self.cookie:
                raise BilibiliError(
                    "NO_SUBTITLE",
                    "该视频没有可直接读取的字幕。AI 字幕需要登录 Cookie：请在设置页配置 B站 Cookie，"
                    "或手动导入 SRT/VTT 字幕文件；也可导入本地音频走 ASR。",
                )
            raise BilibiliError(
                "NO_SUBTITLE",
                "该视频没有字幕（平台未提供）。请手动导入 SRT/VTT 字幕，或导入本地音频走 ASR。",
            )
        # 语言优先：中文 > 用户语言 > 第一个
        chosen = _pick_subtitle(items)
        sub_url = _https(chosen.get("subtitle_url") or "")
        if not sub_url:
            raise BilibiliError("SUBTITLE_URL_MISSING", "字幕地址为空，无法下载")
        try:
            payload = fetch_json(sub_url, headers=self._headers({"Referer": "https://www.bilibili.com/"}))
        except FetchError as e:
            raise BilibiliError("SUBTITLE_DOWNLOAD_FAILED", f"字幕文件下载失败：{e}") from e
        from .subtitles import parse_bilibili_subtitle
        segments = parse_bilibili_subtitle(payload)
        origin = "platform_ai" if "ai" in (chosen.get("lan") or "").lower() else "platform"
        raw_text = json.dumps(payload, ensure_ascii=False)
        return {
            "segments": segments,
            "language": chosen.get("lan") or "zh",
            "origin": origin,
            "raw": raw_text if len(raw_text) <= 500000 else "",
            "label": chosen.get("lan_doc") or chosen.get("lan"),
        }

    # ---------- UP 主投稿列表 / 合集与系列 ----------
    @staticmethod
    def extract_mid(url_or_id: str) -> str:
        """从主页链接或纯 UID 中取出 mid。"""
        text = (url_or_id or "").strip()
        if re.fullmatch(r"\d{1,20}", text):
            return text
        m = SPACE_MID_RE.search(text)
        if m:
            return m.group(1)
        raise BilibiliError(
            "NO_MID",
            "无法识别 UP 主主页。请粘贴 https://space.bilibili.com/数字 形式的链接，或直接填 UID。",
        )

    @classmethod
    def parse_space_target(cls, url_or_id: str) -> dict[str, Any]:
        """解析 UP 主主页、合集或系列链接，返回 mid 及可选的定位合集/系列信息。"""
        text = (url_or_id or "").strip()
        mid = cls.extract_mid(text)
        selected_kind: str | None = None
        selected_id: str | None = None
        parsed = urllib.parse.urlparse(text)
        qs = urllib.parse.parse_qs(parsed.query)
        low_path = (parsed.path or "").lower()
        m_list = SPACE_LISTS_RE.search(text)
        if m_list:
            selected_id = m_list.group(2)
            t = (qs.get("type", [""])[0] or "").lower()
            selected_kind = "series" if t == "series" else "season"
        elif "seriesdetail" in low_path:
            sid = qs.get("sid", [None])[0]
            if sid and str(sid).isdigit():
                selected_kind = "series"
                selected_id = str(sid)
        elif "collectiondetail" in low_path or qs.get("sid") or qs.get("season_id"):
            sid = qs.get("sid", [None])[0] or qs.get("season_id", [None])[0]
            if sid and str(sid).isdigit():
                selected_kind = "season"
                selected_id = str(sid)
        return {"mid": mid, "selected_kind": selected_kind, "selected_id": selected_id}

    def _space_headers(self, mid: str, referer_suffix: str = "/lists") -> dict[str, str]:
        h = {
            "User-Agent": _BROWSER_UA,
            "Referer": f"https://space.bilibili.com/{mid}{referer_suffix}",
            "Origin": "https://space.bilibili.com",
            "Accept": "application/json, text/plain, */*",
            "Accept-Language": "zh-CN,zh;q=0.9",
        }
        if self.cookie:
            h["Cookie"] = self.cookie
        return h

    def get_creator_profile(self, mid: str) -> dict[str, Any]:
        """读取 UP 主名片信息（昵称、头像、简介、投稿总数）。"""
        url = f"{API_CARD}?{urllib.parse.urlencode({'mid': mid})}"
        try:
            data = fetch_json(url, headers=self._space_headers(mid, ""))
        except FetchError:
            return {
                "mid": mid,
                "author": None,
                "face": None,
                "sign": "",
                "archive_count": None,
                "fans": None,
                "space_url": f"https://space.bilibili.com/{mid}",
            }
        if data.get("code") != 0:
            return {
                "mid": mid,
                "author": None,
                "face": None,
                "sign": "",
                "archive_count": None,
                "fans": None,
                "space_url": f"https://space.bilibili.com/{mid}",
            }
        d = data.get("data") or {}
        card = d.get("card") or {}
        return {
            "mid": str(mid),
            "author": card.get("name") or None,
            "face": _https(card.get("face")),
            "sign": (card.get("sign") or "").strip(),
            "archive_count": d.get("archive_count"),
            "fans": d.get("follower"),
            "space_url": f"https://space.bilibili.com/{mid}",
        }

    @staticmethod
    def _format_group_name(kind: str, raw_name: str, gid: str) -> str:
        clean = (raw_name or "").strip()
        if kind == "season":
            if not clean:
                return f"合集·{gid}"
            return clean if clean.startswith(("合集·", "合集・", "合集:")) else f"合集·{clean}"
        if not clean:
            return f"系列·{gid}"
        return clean if clean.startswith(("系列·", "系列・", "系列:")) else f"系列·{clean}"

    def list_seasons_series(self, mid: str, *, max_pages: int = 20) -> dict[str, list[dict[str, Any]]]:
        """分页拉取 UP 主主页创建的全部「合集（Season）」和「系列（Series）」目录。"""
        seasons: list[dict[str, Any]] = []
        series: list[dict[str, Any]] = []
        seen_seasons: set[str] = set()
        seen_series: set[str] = set()
        headers = self._space_headers(mid, "/lists")
        page_size = 20

        for pn in range(1, max_pages + 1):
            qs = urllib.parse.urlencode({"mid": mid, "page_num": pn, "page_size": page_size})
            try:
                data = fetch_json(f"{API_SEASONS}?{qs}", headers=headers)
            except FetchError as e:
                if pn == 1:
                    raise BilibiliError("COLLECTION_FAILED", f"获取合集与系列列表失败：{e}") from e
                break
            if data.get("code") != 0:
                if pn == 1:
                    raise BilibiliError(
                        f"API_CODE_{data.get('code')}",
                        f"获取合集与系列列表失败：{data.get('message') or data.get('code')}",
                    )
                break
            il = (data.get("data") or {}).get("items_lists") or {}
            page_info = il.get("page") or {}
            total = int(page_info.get("total") or 0)
            s_list = il.get("seasons_list") or []
            sr_list = il.get("series_list") or []

            for s in s_list:
                meta = s.get("meta") or {}
                sid = str(meta.get("season_id") or "")
                if not sid or sid in seen_seasons:
                    continue
                seen_seasons.add(sid)
                raw_name = (meta.get("name") or meta.get("title") or "").strip()
                seasons.append({
                    "kind": "season",
                    "id": sid,
                    "name": self._format_group_name("season", raw_name, sid),
                    "raw_name": raw_name,
                    "description": (meta.get("description") or "").strip(),
                    "cover_url": _https(meta.get("cover")),
                    "total": int(meta.get("total") or len(s.get("archives") or [])),
                    "updated_at": _ts_to_iso(meta.get("ptime")),
                })

            for sr in sr_list:
                meta = sr.get("meta") or {}
                sid = str(meta.get("series_id") or "")
                if not sid or sid in seen_series:
                    continue
                seen_series.add(sid)
                raw_name = (meta.get("name") or "").strip()
                series.append({
                    "kind": "series",
                    "id": sid,
                    "name": self._format_group_name("series", raw_name, sid),
                    "raw_name": raw_name,
                    "description": (meta.get("description") or "").strip(),
                    "cover_url": _https(meta.get("cover")),
                    "total": int(meta.get("total") or len(sr.get("archives") or [])),
                    "updated_at": _ts_to_iso(meta.get("mtime") or meta.get("ctime")),
                })

            fetched = len(s_list) + len(sr_list)
            if fetched == 0 or (total and pn * page_size >= total):
                break
            time.sleep(0.25)

        return {"seasons": seasons, "series": series}

    def list_season_videos(
        self,
        mid: str,
        season_id: str,
        *,
        page: int = 1,
        page_size: int = 30,
        fetch_all: bool = False,
        author: str | None = None,
        group_name: str | None = None,
        cancel: Any = None,
    ) -> dict[str, Any]:
        """读取指定合集（Season）内的视频列表。"""
        pn = max(1, int(page or 1))
        ps = max(1, min(int(page_size or 30), 30))
        headers = self._space_headers(mid, f"/lists/{season_id}?type=season")
        items: list[dict[str, Any]] = []
        seen: set[str] = set()
        total = 0
        resolved_name = group_name or ""
        meta_out: dict[str, Any] = {}

        while pn <= 100:
            if cancel is not None and cancel.is_set():
                break
            qs = urllib.parse.urlencode({
                "mid": mid,
                "season_id": season_id,
                "sort_reverse": "false",
                "page_num": pn,
                "page_size": ps,
            })
            try:
                data = fetch_json(f"{API_SEASON_ARCHIVES}?{qs}", headers=headers)
            except FetchError as e:
                if not items:
                    raise BilibiliError("SEASON_FAILED", f"获取合集视频列表失败：{e}") from e
                break
            if data.get("code") != 0:
                if not items:
                    raise BilibiliError(
                        f"API_CODE_{data.get('code')}",
                        f"获取合集视频列表失败：{data.get('message') or data.get('code')}",
                    )
                break
            payload = data.get("data") or {}
            meta = payload.get("meta") or {}
            if not meta_out and meta:
                meta_out = meta
            if not resolved_name:
                resolved_name = self._format_group_name(
                    "season", meta.get("name") or meta.get("title") or "", str(season_id)
                )
            pinfo = payload.get("page") or {}
            total = int(pinfo.get("total") or meta.get("total") or total)
            archives = payload.get("archives") or []
            if not archives:
                break
            for ep in archives:
                bvid = ep.get("bvid")
                if not bvid or bvid in seen:
                    continue
                seen.add(bvid)
                dur = _parse_length(ep.get("duration"))
                stat = ep.get("stat") or {}
                items.append({
                    "bvid": bvid,
                    "title": ep.get("title") or "(无标题)",
                    "url": f"https://www.bilibili.com/video/{bvid}",
                    "author": author,
                    "duration_ms": dur * 1000 if dur else None,
                    "published_at": _ts_to_iso(ep.get("pubdate") or ep.get("ctime")),
                    "cover_url": _https(ep.get("pic")),
                    "description": "",
                    "play": stat.get("view"),
                    "group_kind": "season",
                    "group_id": str(season_id),
                    "group_name": resolved_name,
                })
            if not fetch_all or (total and pn * ps >= total) or len(archives) < ps:
                break
            pn += 1
            time.sleep(0.3)

        has_more = bool(not fetch_all and total and pn * ps < total)
        return {
            "mid": str(mid),
            "kind": "season",
            "group_id": str(season_id),
            "group_name": resolved_name or self._format_group_name("season", "", str(season_id)),
            "description": (meta_out.get("description") or "").strip(),
            "cover_url": _https(meta_out.get("cover")),
            "total": total or len(items),
            "page": pn,
            "has_more": has_more,
            "items": items,
        }

    def list_series_videos(
        self,
        mid: str,
        series_id: str,
        *,
        page: int = 1,
        page_size: int = 30,
        fetch_all: bool = False,
        author: str | None = None,
        group_name: str | None = None,
        cancel: Any = None,
    ) -> dict[str, Any]:
        """读取指定系列（Series）内的视频列表。"""
        pn = max(1, int(page or 1))
        ps = max(1, min(int(page_size or 30), 30))
        headers = self._space_headers(mid, f"/lists/{series_id}?type=series")
        resolved_name = group_name or ""
        desc = ""
        if not resolved_name:
            try:
                meta_resp = fetch_json(
                    f"{API_SERIES_META}?{urllib.parse.urlencode({'series_id': series_id})}",
                    headers=headers,
                )
                smeta = (meta_resp.get("data") or {}).get("meta") or {}
                resolved_name = self._format_group_name("series", smeta.get("name") or "", str(series_id))
                desc = (smeta.get("description") or "").strip()
            except FetchError:
                resolved_name = self._format_group_name("series", "", str(series_id))

        items: list[dict[str, Any]] = []
        seen: set[str] = set()
        total = 0

        while pn <= 100:
            if cancel is not None and cancel.is_set():
                break
            qs = urllib.parse.urlencode({
                "mid": mid,
                "series_id": series_id,
                "only_normal": "true",
                "sort": "desc",
                "pn": pn,
                "ps": ps,
            })
            try:
                data = fetch_json(f"{API_SERIES_ARCHIVES}?{qs}", headers=headers)
            except FetchError as e:
                if not items:
                    raise BilibiliError("SERIES_FAILED", f"获取系列视频列表失败：{e}") from e
                break
            if data.get("code") != 0:
                if not items:
                    raise BilibiliError(
                        f"API_CODE_{data.get('code')}",
                        f"获取系列视频列表失败：{data.get('message') or data.get('code')}",
                    )
                break
            payload = data.get("data") or {}
            pinfo = payload.get("page") or {}
            total = int(pinfo.get("total") or total)
            archives = payload.get("archives") or []
            if not archives:
                break
            for ep in archives:
                bvid = ep.get("bvid")
                if not bvid or bvid in seen:
                    continue
                seen.add(bvid)
                dur = _parse_length(ep.get("duration"))
                stat = ep.get("stat") or {}
                items.append({
                    "bvid": bvid,
                    "title": ep.get("title") or "(无标题)",
                    "url": f"https://www.bilibili.com/video/{bvid}",
                    "author": author,
                    "duration_ms": dur * 1000 if dur else None,
                    "published_at": _ts_to_iso(ep.get("pubdate") or ep.get("ctime")),
                    "cover_url": _https(ep.get("pic")),
                    "description": "",
                    "play": stat.get("view"),
                    "group_kind": "series",
                    "group_id": str(series_id),
                    "group_name": resolved_name,
                })
            if not fetch_all or (total and pn * ps >= total) or len(archives) < ps:
                break
            pn += 1
            time.sleep(0.3)

        has_more = bool(not fetch_all and total and pn * ps < total)
        return {
            "mid": str(mid),
            "kind": "series",
            "group_id": str(series_id),
            "group_name": resolved_name,
            "description": desc,
            "cover_url": items[0]["cover_url"] if items else None,
            "total": total or len(items),
            "page": pn,
            "has_more": has_more,
            "items": items,
        }

    def get_creator_overview(self, url_or_id: str, *, page: int = 1) -> dict[str, Any]:
        """第一步轻量读取：博主名片 + 合集/系列目录 + 全部投稿第 1 页。

        若「全部投稿」触发未登录 412 风控但该博主拥有合集/系列，仍返回合集与系列目录，
        方便用户不登录也能先按合集勾选蒸馏，同时保留清晰的风控提示。
        """
        target = self.parse_space_target(url_or_id)
        mid = target["mid"]
        profile = self.get_creator_profile(mid)

        seasons: list[dict[str, Any]] = []
        series: list[dict[str, Any]] = []
        collections_error: str | None = None
        try:
            ss = self.list_seasons_series(mid)
            seasons = ss["seasons"]
            series = ss["series"]
        except BilibiliError as e:
            collections_error = e.message

        uploads_payload: dict[str, Any]
        try:
            up = self.list_uploads(mid, page=page)
            if not profile.get("author") and up.get("author"):
                profile["author"] = up["author"]
            uploads_payload = {
                "total": up["total"],
                "page": up.get("page") or page,
                "has_more": bool(up.get("has_more")),
                "items": up["items"],
                "partial": bool(up.get("partial")),
                "blocked": False,
                "blocked_reason": up.get("blocked_reason"),
            }
        except BilibiliError as e:
            # 没有任何合集/系列且投稿接口被风控时，保留原始明确报错
            if not seasons and not series:
                raise
            uploads_payload = {
                "total": int(profile.get("archive_count") or 0),
                "page": page,
                "has_more": False,
                "items": [],
                "partial": True,
                "blocked": True,
                "blocked_reason": e.message,
            }

        return {
            "mid": mid,
            "author": profile.get("author"),
            "face": profile.get("face"),
            "sign": profile.get("sign") or "",
            "archive_count": profile.get("archive_count") or uploads_payload["total"],
            "fans": profile.get("fans"),
            "space_url": profile.get("space_url") or f"https://space.bilibili.com/{mid}",
            "selected_kind": target.get("selected_kind"),
            "selected_id": target.get("selected_id"),
            "seasons": seasons,
            "series": series,
            "collections_error": collections_error,
            "uploads": uploads_payload,
        }

    def list_creator_all_catalog(
        self,
        url_or_id: str,
        *,
        on_progress: Any = None,
        cancel: Any = None,
    ) -> dict[str, Any]:
        """全量拉取博主的所有合集、系列和全部投稿，按 bvid 去重并分配所属子文件夹。"""
        target = self.parse_space_target(url_or_id)
        mid = target["mid"]
        if on_progress:
            on_progress("discover", "正在读取博主名片与合集/系列目录")
        profile = self.get_creator_profile(mid)
        author = profile.get("author")

        seasons: list[dict[str, Any]] = []
        series: list[dict[str, Any]] = []
        try:
            ss = self.list_seasons_series(mid)
            seasons = ss["seasons"]
            series = ss["series"]
        except BilibiliError:
            pass

        by_bvid: dict[str, dict[str, Any]] = {}
        group_count = len(seasons) + len(series)
        group_idx = 0

        for s in seasons:
            if cancel is not None and cancel.is_set():
                break
            group_idx += 1
            if on_progress:
                on_progress("discover", f"拉取合集 [{group_idx}/{group_count}] {s['name']}")
            try:
                res = self.list_season_videos(
                    mid, s["id"], fetch_all=True, author=author, group_name=s["name"], cancel=cancel,
                )
            except BilibiliError:
                continue
            for v in res["items"]:
                bvid = v["bvid"]
                g_ref = {"kind": "season", "id": s["id"], "name": res["group_name"], "cover_url": s.get("cover_url")}
                if bvid not in by_bvid:
                    v["groups"] = [g_ref]
                    by_bvid[bvid] = v
                else:
                    by_bvid[bvid].setdefault("groups", []).append(g_ref)

        for sr in series:
            if cancel is not None and cancel.is_set():
                break
            group_idx += 1
            if on_progress:
                on_progress("discover", f"拉取系列 [{group_idx}/{group_count}] {sr['name']}")
            try:
                res = self.list_series_videos(
                    mid, sr["id"], fetch_all=True, author=author, group_name=sr["name"], cancel=cancel,
                )
            except BilibiliError:
                continue
            for v in res["items"]:
                bvid = v["bvid"]
                g_ref = {"kind": "series", "id": sr["id"], "name": res["group_name"], "cover_url": sr.get("cover_url")}
                if bvid not in by_bvid:
                    v["groups"] = [g_ref]
                    by_bvid[bvid] = v
                else:
                    by_bvid[bvid].setdefault("groups", []).append(g_ref)

        # 再翻页拉取「全部投稿」，将不在任何合集/系列里的散篇归入「未归类投稿」
        uploads_blocked_reason: str | None = None
        if cancel is None or not cancel.is_set():
            if on_progress:
                on_progress("discover", "正在翻页读取博主全部投稿以识别未归类视频")
            try:
                def _on_up_page(fetched: int, tot: int | None) -> None:
                    if on_progress:
                        label = f"已拉取全部投稿 {fetched}/{tot}" if tot else f"已拉取全部投稿 {fetched} 条"
                        on_progress("discover", label)

                up = self.list_uploads(mid, max_videos=2000, on_page=_on_up_page)
                author = author or up.get("author")
                if up.get("partial") and up.get("blocked_reason"):
                    uploads_blocked_reason = up["blocked_reason"]
                for v in up["items"]:
                    bvid = v.get("bvid")
                    if not bvid:
                        continue
                    if bvid in by_bvid:
                        # 补充 description / play / author 等更完整的字段
                        existing = by_bvid[bvid]
                        if not existing.get("description") and v.get("description"):
                            existing["description"] = v["description"]
                        if not existing.get("author") and v.get("author"):
                            existing["author"] = v["author"]
                        if existing.get("play") is None and v.get("play") is not None:
                            existing["play"] = v["play"]
                    else:
                        v["group_kind"] = "uncategorized"
                        v["group_id"] = None
                        v["group_name"] = "未归类投稿"
                        v["groups"] = [{"kind": "uncategorized", "id": None, "name": "未归类投稿"}]
                        by_bvid[bvid] = v
            except BilibiliError as e:
                uploads_blocked_reason = e.message
                if not by_bvid:
                    raise

        # 补齐作者名
        items = list(by_bvid.values())
        for v in items:
            if not v.get("author") and author:
                v["author"] = author
        return {
            "creator": {
                "mid": mid,
                "name": author or f"UID_{mid}",
                "face": profile.get("face"),
                "sign": profile.get("sign") or "",
                "space_url": profile.get("space_url") or f"https://space.bilibili.com/{mid}",
            },
            "seasons": seasons,
            "series": series,
            "items": items,
            "total": len(items),
            "uploads_blocked_reason": uploads_blocked_reason,
        }

    def _browser_headers(self, mid: str, cookie: str) -> dict[str, str]:
        """投稿列表接口需要的完整浏览器请求头（缺头会被风控拦截）。"""
        return {
            "User-Agent": _BROWSER_UA,
            "Referer": f"https://space.bilibili.com/{mid}/video",
            "Origin": "https://space.bilibili.com",
            "Cookie": cookie,
            "Accept": "application/json, text/plain, */*",
            "Accept-Language": "zh-CN,zh;q=0.9",
            "Sec-Fetch-Dest": "empty",
            "Sec-Fetch-Mode": "cors",
            "Sec-Fetch-Site": "same-site",
            "sec-ch-ua": '"Chromium";v="131", "Not_A Brand";v="24"',
            "sec-ch-ua-mobile": "?0",
            "sec-ch-ua-platform": '"Windows"',
        }

    def _guest_cookie(self) -> str:
        """访问 B站 首页与公开 SPI 接口获取匿名访客标识（buvid3 / buvid4 / b_nut）。"""
        import httpx
        jar: dict[str, str] = {}
        try:
            with httpx.Client(timeout=20, follow_redirects=True, trust_env=True) as client:
                client.get("https://www.bilibili.com/",
                           headers={"User-Agent": _BROWSER_UA,
                                    "Accept-Language": "zh-CN,zh;q=0.9"})
                jar.update(dict(client.cookies))
                if not jar.get("buvid4"):
                    try:
                        spi = client.get(
                            "https://api.bilibili.com/x/frontend/finger/spi",
                            headers={"User-Agent": _BROWSER_UA, "Referer": "https://www.bilibili.com/"},
                        )
                        if spi.status_code == 200:
                            d = (spi.json() or {}).get("data") or {}
                            if d.get("b_3") and not jar.get("buvid3"):
                                jar["buvid3"] = str(d["b_3"])
                            if d.get("b_4"):
                                jar["buvid4"] = str(d["b_4"])
                    except Exception:
                        pass
        except httpx.HTTPError as e:
            raise BilibiliError("COOKIE_FAILED", f"获取 B站 访客标识失败：{e}") from e
        return "; ".join(f"{k}={v}" for k, v in jar.items() if v)

    def list_uploads(self, url_or_id: str, *, max_videos: int = 50,
                     keyword: str = "", min_duration_s: int = 0,
                     page: int | None = None,
                     on_page: Any = None) -> dict[str, Any]:
        """拉取 UP 主投稿清单。

        平台风控较严：单次请求可能返回 -352 / HTTP 412，需要退避重试并降低频率。
        只使用公开投稿接口，不做登录绕过或反爬规避；失败时抛出真实原因。
        """
        mid = self.extract_mid(url_or_id)
        single_page = page is not None and int(page) >= 1
        limit = ARC_PAGE_SIZE if single_page else max(1, min(int(max_videos or 50), 2000))
        img_key, sub_key = self._get_wbi_keys()
        # 用户自己的 Cookie 优先（更稳定），否则用匿名访客 Cookie
        cookie = self.cookie or self._guest_cookie()
        headers = self._browser_headers(mid, cookie)

        videos: list[dict[str, Any]] = []
        total: int | None = None
        author: str | None = None
        pn = int(page) if single_page else 1
        blocked: str | None = None
        max_pn = max(20, (limit + ARC_PAGE_SIZE - 1) // ARC_PAGE_SIZE + 2)
        while len(videos) < limit and pn <= max_pn:
            params = {
                "mid": mid, "ps": ARC_PAGE_SIZE, "pn": pn, "order": "pubdate",
                "tid": 0, "keyword": keyword or "", "order_avoided": "true",
                "platform": "web", "web_location": 1550101,
            }
            data: dict[str, Any] | None = None
            for attempt in range(3):
                if attempt:
                    # 风控退避：递增等待，并重新取访客 Cookie
                    time.sleep(2.0 * attempt)
                    if not self.cookie:
                        cookie = self._guest_cookie()
                        headers = self._browser_headers(mid, cookie)
                signed = _sign(params, img_key, sub_key)
                url = f"{API_ARC_SEARCH}?{urllib.parse.urlencode(signed)}"
                try:
                    data = fetch_json(url, headers=headers)
                except FetchError as e:
                    blocked = (
                        f"HTTP {e.status_code}（平台风控拦截）"
                        if e.status_code
                        else str(e)
                    )
                    data = None
                    # 412 属于明确限流拦截，连续高频重试反而延长冷却，直接快速返回提示用户
                    if e.status_code == 412:
                        break
                    continue
                if data.get("code") == 0:
                    blocked = None
                    break
                blocked = f"{data.get('code')}：{data.get('message')}"
                data = None
            if data is None:
                break

            payload = data.get("data") or {}
            page_info = payload.get("page") or {}
            total = page_info.get("count") if total is None else total
            vlist = (payload.get("list") or {}).get("vlist") or []
            if not vlist:
                break
            for v in vlist:
                author = author or v.get("author")
                dur = _parse_length(v.get("length"))
                if min_duration_s and dur is not None and dur < min_duration_s:
                    continue
                videos.append({
                    "bvid": v.get("bvid"),
                    "title": v.get("title") or "(无标题)",
                    "url": f"https://www.bilibili.com/video/{v.get('bvid')}",
                    "author": v.get("author"),
                    "duration_ms": dur * 1000 if dur else None,
                    "published_at": _ts_to_iso(v.get("created")),
                    "cover_url": _https(v.get("pic")),
                    "description": (v.get("description") or "").strip(),
                    "play": v.get("play"),
                })
                if len(videos) >= limit:
                    break
            if on_page:
                on_page(len(videos), total)
            if single_page or (total is not None and pn * ARC_PAGE_SIZE >= total):
                break
            pn += 1
            # 控制请求频率，降低被风控概率
            time.sleep(2.0)

        if not videos and blocked:
            raise BilibiliError(
                "UPLOADS_BLOCKED",
                f"B站暂时拒绝了「UP 主投稿列表」请求（{blocked}）。B站对未登录的个人空间列表接口有频率风控："
                "请点击下方「扫码登录 B站」（或在设置页更新 B站 Cookie）后重试；"
                "如果不想登录，也可以直接复制单条/多条视频链接通过「+ 添加其他内容」批量导入（单视频不触发 412，可正常本地转写）。",
            )
        has_more = bool(total is not None and pn * ARC_PAGE_SIZE < total)
        return {
            "mid": mid,
            "author": author,
            "space_url": f"https://space.bilibili.com/{mid}",
            "total": total if total is not None else len(videos),
            "items": videos,
            "page": pn,
            "has_more": has_more,
            "partial": bool(blocked),
            "blocked_reason": blocked,
        }

    # ---------- 账号信息 / 稍后再看 / 收藏夹 ----------
    def get_account_info(self) -> dict[str, Any]:
        """查询当前 Cookie 对应的 B站账号信息（昵称、UID、大会员状态）。"""
        if not self.cookie:
            return {"logged_in": False, "mid": None, "uname": None, "face": None, "vip_label": None}
        try:
            data = fetch_json(API_NAV, headers=self._headers())
        except FetchError as e:
            raise BilibiliError("NAV_FAILED", f"校验 B站登录态失败：{e}") from e
        d = data.get("data") or {}
        if data.get("code") != 0 or not d.get("isLogin"):
            return {"logged_in": False, "mid": None, "uname": None, "face": None, "vip_label": None}
        vip_label = ((d.get("vip_label") or {}).get("text") or "").strip() or None
        return {
            "logged_in": True,
            "mid": str(d.get("mid")) if d.get("mid") is not None else None,
            "uname": d.get("uname") or None,
            "face": _https(d.get("face")),
            "vip_label": vip_label,
        }

    def list_watch_later(self) -> dict[str, Any]:
        """读取当前登录账号的「稍后再看」视频列表。"""
        if not self.cookie:
            raise BilibiliError("LOGIN_REQUIRED", "读取「稍后再看」需要先扫码登录 B站（或配置 Cookie）。")
        try:
            data = fetch_json(API_TOVIEW, headers=self._headers({"Referer": "https://www.bilibili.com/watchlater/list"}))
        except FetchError as e:
            raise BilibiliError("TOVIEW_FAILED", f"读取稍后再看列表失败：{e}") from e
        if data.get("code") != 0:
            code = data.get("code")
            if code == -101:
                raise BilibiliError("LOGIN_EXPIRED", "B站登录态已失效，请重新扫码登录。")
            raise BilibiliError(f"API_CODE_{code}", f"读取稍后再看失败：{data.get('message') or code}")
        payload = data.get("data") or {}
        raw_list = payload.get("list") or []
        items: list[dict[str, Any]] = []
        for v in raw_list:
            bvid = v.get("bvid")
            if not bvid:
                continue
            dur = _parse_length(v.get("duration"))
            stat = v.get("stat") or {}
            owner = v.get("owner") or {}
            items.append({
                "bvid": bvid,
                "title": v.get("title") or "(无标题)",
                "url": f"https://www.bilibili.com/video/{bvid}",
                "author": owner.get("name"),
                "duration_ms": dur * 1000 if dur else None,
                "published_at": _ts_to_iso(v.get("pubdate")),
                "cover_url": _https(v.get("pic")),
                "description": (v.get("desc") or "").strip(),
                "play": stat.get("view"),
            })
        return {"total": payload.get("count") or len(items), "items": items}

    def list_fav_folders(self) -> list[dict[str, Any]]:
        """读取当前登录账号创建的收藏夹目录列表。"""
        if not self.cookie:
            raise BilibiliError("LOGIN_REQUIRED", "读取 B站收藏夹需要先扫码登录 B站（或配置 Cookie）。")
        acct = self.get_account_info()
        if not acct.get("logged_in") or not acct.get("mid"):
            raise BilibiliError("LOGIN_EXPIRED", "B站登录态未生效或已过期，请重新扫码登录。")
        url = f"{API_FAV_FOLDERS}?{urllib.parse.urlencode({'up_mid': acct['mid']})}"
        try:
            data = fetch_json(url, headers=self._headers({"Referer": f"https://space.bilibili.com/{acct['mid']}/favlist"}))
        except FetchError as e:
            raise BilibiliError("FAV_LIST_FAILED", f"读取收藏夹目录失败：{e}") from e
        if data.get("code") != 0:
            raise BilibiliError(f"API_CODE_{data.get('code')}", f"读取收藏夹目录失败：{data.get('message') or data.get('code')}")
        folders = (data.get("data") or {}).get("list") or []
        return [
            {
                "id": str(f.get("id")),
                "title": f.get("title") or "默认收藏夹",
                "media_count": int(f.get("media_count") or 0),
            }
            for f in folders
            if f.get("id") is not None
        ]

    def list_fav_videos(self, media_id: str, *, page: int = 1, page_size: int = 20) -> dict[str, Any]:
        """分页读取指定收藏夹内的公开视频列表。"""
        mid = str(media_id or "").strip()
        if not mid.isdigit():
            raise BilibiliError("INVALID_MEDIA_ID", "收藏夹 ID 无效")
        pn = max(1, int(page or 1))
        ps = max(1, min(int(page_size or 20), 20))
        params = urllib.parse.urlencode({
            "media_id": mid,
            "pn": pn,
            "ps": ps,
            "order": "mtime",
            "type": 0,
            "tid": 0,
            "platform": "web",
        })
        try:
            data = fetch_json(f"{API_FAV_RESOURCES}?{params}", headers=self._headers({"Referer": "https://www.bilibili.com/"}))
        except FetchError as e:
            raise BilibiliError("FAV_VIDEOS_FAILED", f"读取收藏夹视频失败：{e}") from e
        if data.get("code") != 0:
            raise BilibiliError(f"API_CODE_{data.get('code')}", f"读取收藏夹视频失败：{data.get('message') or data.get('code')}")
        payload = data.get("data") or {}
        info = payload.get("info") or {}
        medias = payload.get("medias") or []
        items: list[dict[str, Any]] = []
        for m in medias:
            bvid = m.get("bvid") or m.get("bv_id")
            # attr == 9 表示已失效视频
            if not bvid or m.get("attr") == 9:
                continue
            dur = _parse_length(m.get("duration"))
            cnt_info = m.get("cnt_info") or {}
            upper = m.get("upper") or {}
            items.append({
                "bvid": bvid,
                "title": m.get("title") or "(无标题)",
                "url": f"https://www.bilibili.com/video/{bvid}",
                "author": upper.get("name"),
                "duration_ms": dur * 1000 if dur else None,
                "published_at": _ts_to_iso(m.get("pubtime") or m.get("ctime")),
                "cover_url": _https(m.get("cover")),
                "description": (m.get("intro") or "").strip(),
                "play": cnt_info.get("play"),
            })
        return {
            "media_id": mid,
            "folder_title": info.get("title") or f"收藏夹 {mid}",
            "total": int(info.get("media_count") or len(items)),
            "page": pn,
            "has_more": bool(payload.get("has_more")),
            "items": items,
        }

    # ---------- 合集 / 分P / 收藏夹 ----------
    def resolve_collection(self, url: str) -> list[dict[str, Any]]:
        real = self.normalize_url(url)
        parsed = urllib.parse.urlparse(real)
        qs = urllib.parse.parse_qs(parsed.query)
        # 收藏夹链接（favlist?fid=...）
        fid = qs.get("fid", [None])[0] or qs.get("media_id", [None])[0]
        if fid and str(fid).isdigit():
            res = self.list_fav_videos(str(fid), page=1, page_size=20)
            return res["items"]
        # 合集（season）或系列（series）链接
        mid = SPACE_MID_RE.search(real)
        if mid:
            target = self.parse_space_target(real)
            sel_kind = target.get("selected_kind")
            sel_id = target.get("selected_id")
            if sel_kind == "season" and sel_id:
                res = self.list_season_videos(mid.group(1), sel_id, fetch_all=True)
                if res["items"]:
                    return res["items"]
            elif sel_kind == "series" and sel_id:
                res = self.list_series_videos(mid.group(1), sel_id, fetch_all=True)
                if res["items"]:
                    return res["items"]
            else:
                # UP 主主页（没有 sid）：走投稿列表，而不是要求 BV 号
                result = self.list_uploads(real, max_videos=100)
                return result["items"]

        # 单视频多P（直接复用 resolve_metadata 返回的 pages，不再重复请求 API_VIEW）
        bvid = self.extract_bvid(real)
        meta = self.resolve_metadata(f"https://www.bilibili.com/video/{bvid}")
        pages = meta["extra"].get("pages") or []
        if len(pages) > 1:
            return [{
                "title": f"P{i + 1} {p.get('part') or ''}".strip(),
                "url": f"https://www.bilibili.com/video/{bvid}?p={i + 1}",
                "duration_ms": int(p.get("duration") or 0) * 1000,
                "published_at": meta.get("published_at"),
                "cover_url": meta.get("cover_url"),
                "author": meta.get("author"),
            } for i, p in enumerate(pages)]

        return [{
            "title": meta["title"],
            "url": meta["canonical_url"],
            "duration_ms": meta.get("duration_ms"),
            "published_at": meta.get("published_at"),
            "cover_url": meta.get("cover_url"),
            "author": meta.get("author"),
        }]

    def _seasons(self, mid: str) -> list[dict[str, Any]]:
        try:
            data = fetch_json(
                f"{API_SEASONS}?mid={mid}&page_num=1&page_size=20", headers=self._headers())
        except FetchError as e:
            raise BilibiliError("COLLECTION_FAILED", f"获取合集列表失败：{e}") from e
        if data.get("code") != 0:
            raise BilibiliError(
                f"API_CODE_{data.get('code')}",
                f"获取合集列表失败：{data.get('message')}")
        return ((data.get("data") or {}).get("items_lists") or {}).get("seasons_list") or []


def _https(url: str | None) -> str | None:
    if not url:
        return None
    if url.startswith("//"):
        return "https:" + url
    if url.startswith("http://"):
        return "https://" + url[len("http://"):]
    return url


def _parse_length(value: Any) -> int | None:
    """把 "12:34" / "1:02:03" / 秒数 转成秒。"""
    if value is None or value == "":
        return None
    if isinstance(value, (int, float)):
        return int(value)
    parts = str(value).strip().split(":")
    try:
        nums = [int(p) for p in parts]
    except ValueError:
        return None
    total = 0
    for n in nums:
        total = total * 60 + n
    return total


def _ts_to_iso(ts: Any) -> str | None:
    if not ts:
        return None
    try:
        return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(int(ts)))
    except (ValueError, OSError):
        return None


def _pick_subtitle(items: list[dict[str, Any]]) -> dict[str, Any]:
    def score(item: dict[str, Any]) -> tuple[int, int]:
        lan = (item.get("lan") or "").lower()
        zh = 2 if lan.startswith("zh") else (1 if lan.startswith("en") else 0)
        ai = 0 if "ai" in lan else 1
        return (zh, ai)
    return sorted(items, key=score, reverse=True)[0]
