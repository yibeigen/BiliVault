"""媒体下载与 FFmpeg 音频/视频处理（yt-dlp + imageio-ffmpeg 兜底）。"""
from __future__ import annotations

import hashlib
import shutil
import subprocess
from pathlib import Path
from typing import Any

from .http_client import FetchError, validate_public_url


class MediaError(Exception):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


def resolve_ffmpeg(configured: str = "ffmpeg") -> str | None:
    """优先查找用户配置/系统 PATH 中的 ffmpeg，其次回退内置 imageio-ffmpeg。"""
    cand = (configured or "").strip() or "ffmpeg"
    if Path(cand).is_file():
        return str(Path(cand).resolve())
    found = shutil.which(cand)
    if found:
        return found
    try:
        import imageio_ffmpeg  # type: ignore
        exe = imageio_ffmpeg.get_ffmpeg_exe()
        if exe and Path(exe).is_file():
            return exe
    except Exception:
        pass
    return None


def download_media(
    url: str,
    out_dir: Path,
    *,
    filename_stem: str,
    mode: str = "audio",
    cookie: str = "",
    ffmpeg_bin: str | None = None,
) -> dict[str, Any]:
    """使用 yt-dlp 下载音频流或完整视频（支持 B站 Cookie，不绕过付费/权限）。"""
    try:
        validate_public_url(url)
    except FetchError as e:
        raise MediaError("INVALID_URL", str(e)) from e

    try:
        import yt_dlp  # type: ignore
    except ImportError as e:
        raise MediaError("YTDLP_MISSING", "未安装 yt-dlp，无法下载媒体流") from e

    out_dir.mkdir(parents=True, exist_ok=True)
    # 清理同名旧文件避免 yt-dlp 冲突
    for old in out_dir.glob(f"{filename_stem}.*"):
        try:
            old.unlink()
        except OSError:
            pass

    ff = resolve_ffmpeg(ffmpeg_bin or "ffmpeg")
    headers = {
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
            "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
        ),
        "Referer": "https://www.bilibili.com/",
    }
    if cookie.strip():
        headers["Cookie"] = cookie.strip()

    ydl_opts: dict[str, Any] = {
        "quiet": True,
        "no_warnings": True,
        "noplaylist": True,
        "outtmpl": str(out_dir / f"{filename_stem}.%(ext)s"),
        "http_headers": headers,
        "retries": 2,
        "socket_timeout": 30,
    }
    if ff:
        ydl_opts["ffmpeg_location"] = ff

    if mode == "video":
        if ff:
            ydl_opts["format"] = "bestvideo[ext=mp4]+bestaudio[ext=m4a]/best[ext=mp4]/best"
            ydl_opts["merge_output_format"] = "mp4"
        else:
            ydl_opts["format"] = "best[ext=mp4]/best"
    else:
        ydl_opts["format"] = "bestaudio/best"
        if ff:
            ydl_opts["postprocessors"] = [{
                "key": "FFmpegExtractAudio",
                "preferredcodec": "mp3",
                "preferredquality": "64",
            }]

    try:
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(url, download=True)
    except Exception as e:
        msg = str(e)
        if "412" in msg or "403" in msg:
            raise MediaError("MEDIA_FORBIDDEN", f"平台拒绝访问媒体流（{msg[:200]}），建议在设置页扫码登录 B站后重试。") from e
        raise MediaError("MEDIA_DOWNLOAD_FAILED", f"媒体下载失败：{msg[:240]}") from e

    matches = sorted(out_dir.glob(f"{filename_stem}.*"), key=lambda p: p.stat().st_size, reverse=True)
    files = [p for p in matches if p.is_file() and not p.name.endswith((".part", ".ytdl"))]
    if not files:
        raise MediaError("MEDIA_EMPTY", "下载完成但未找到媒体文件")
    target = files[0]
    return {
        "path": target,
        "size_bytes": target.stat().st_size,
        "title": info.get("title") if isinstance(info, dict) else None,
        "duration_ms": int(info.get("duration") * 1000) if isinstance(info, dict) and info.get("duration") else None,
        "checksum": sha256_file(target),
    }


def extract_audio_mp3(
    media_path: Path,
    out_mp3: Path,
    ffmpeg_bin: str = "ffmpeg",
) -> Path:
    """用 FFmpeg 提取 16kHz 单声道低码率 MP3，体积小（每小时 ~21MB），适合 ASR 转写。"""
    ff = resolve_ffmpeg(ffmpeg_bin)
    if not ff:
        raise MediaError("FFMPEG_UNAVAILABLE", "未检测到 FFmpeg，无法从视频提取音频")
    out_mp3.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        ff, "-hide_banner", "-loglevel", "error", "-y",
        "-i", str(media_path),
        "-vn", "-ac", "1", "-ar", "16000", "-b:a", "48k",
        str(out_mp3),
    ]
    try:
        subprocess.run(cmd, check=True, timeout=600)
    except Exception as e:
        raise MediaError("AUDIO_EXTRACT_FAILED", f"提取音频失败：{e}") from e
    if not out_mp3.is_file() or out_mp3.stat().st_size == 0:
        raise MediaError("AUDIO_EXTRACT_FAILED", "提取后的音频文件为空")
    return out_mp3


def split_audio_chunks(
    audio_path: Path,
    out_dir: Path,
    ffmpeg_bin: str = "ffmpeg",
    max_bytes: int = 20 * 1024 * 1024,
    chunk_seconds: int = 900,
) -> list[tuple[Path, int]]:
    """若音频文件过大（>20MB），按固定时长切段，返回 [(切片路径, 起始毫秒)]。"""
    if not audio_path.is_file():
        return []
    if audio_path.stat().st_size <= max_bytes:
        return [(audio_path, 0)]
    ff = resolve_ffmpeg(ffmpeg_bin)
    if not ff:
        return [(audio_path, 0)]
    out_dir.mkdir(parents=True, exist_ok=True)
    pattern = str(out_dir / "chunk_%04d.mp3")
    cmd = [
        ff, "-hide_banner", "-loglevel", "error", "-y",
        "-i", str(audio_path),
        "-f", "segment", "-segment_time", str(chunk_seconds),
        "-vn", "-ac", "1", "-ar", "16000", "-b:a", "48k",
        pattern,
    ]
    try:
        subprocess.run(cmd, check=True, timeout=600)
    except Exception:
        return [(audio_path, 0)]
    chunks = sorted(out_dir.glob("chunk_*.mp3"))
    if not chunks:
        return [(audio_path, 0)]
    return [(p, idx * chunk_seconds * 1000) for idx, p in enumerate(chunks)]


def capture_frames_at_timestamps(
    media_source: str | Path,
    out_dir: Path,
    timestamps_ms: list[int],
    *,
    cookie: str = "",
    ffmpeg_bin: str = "ffmpeg",
    max_frames: int = 8,
) -> list[dict[str, Any]]:
    """按指定毫秒时间点精准截取关键帧（支持本地视频或 yt-dlp 解析后的远程流，免下载完整 MP4）。"""
    ff = resolve_ffmpeg(ffmpeg_bin)
    if not ff or not timestamps_ms:
        return []

    unique_ms: list[int] = []
    seen_sec: set[int] = set()
    for ms in sorted(max(0, int(t)) for t in timestamps_ms):
        sec = ms // 1000
        if sec in seen_sec:
            continue
        seen_sec.add(sec)
        unique_ms.append(ms)
        if len(unique_ms) >= max_frames:
            break

    local_path = Path(media_source) if isinstance(media_source, Path) or not str(media_source).startswith(("http://", "https://")) else None
    extra_hdr: list[str] = []
    input_arg = ""

    if local_path is not None:
        if not local_path.is_file():
            return []
        input_arg = str(local_path)
    else:
        url = str(media_source).strip()
        try:
            validate_public_url(url)
            import yt_dlp  # type: ignore
        except Exception:
            return []
        headers = {
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
            ),
            "Referer": "https://www.bilibili.com/",
        }
        if cookie.strip():
            headers["Cookie"] = cookie.strip()
        ydl_opts: dict[str, Any] = {
            "quiet": True,
            "no_warnings": True,
            "noplaylist": True,
            "format": "bestvideo[ext=mp4][height<=720]/best[ext=mp4][height<=720]/bestvideo/best",
            "http_headers": headers,
            "socket_timeout": 20,
        }
        try:
            with yt_dlp.YoutubeDL(ydl_opts) as ydl:
                info = ydl.extract_info(url, download=False)
        except Exception:
            return []
        if not isinstance(info, dict):
            return []
        stream_url = info.get("url")
        if not stream_url and info.get("requested_formats"):
            for fmt in info["requested_formats"]:
                if isinstance(fmt, dict) and fmt.get("vcodec") != "none" and fmt.get("url"):
                    stream_url = fmt["url"]
                    break
            if not stream_url:
                stream_url = info["requested_formats"][0].get("url")
        if not stream_url:
            return []
        try:
            validate_public_url(stream_url)
        except FetchError:
            return []
        req_headers = info.get("http_headers") or headers
        hdr_str = "".join(f"{k}: {v}\r\n" for k, v in req_headers.items())
        if hdr_str:
            extra_hdr = ["-headers", hdr_str]
        input_arg = stream_url

    out_dir.mkdir(parents=True, exist_ok=True)
    frames: list[dict[str, Any]] = []
    for ts_ms in unique_ms:
        out_path = out_dir / f"sec_{ts_ms // 1000:06d}.jpg"
        if out_path.is_file() and out_path.stat().st_size > 0:
            frames.append({"timestamp_ms": ts_ms, "path": out_path})
            continue
        cmd = [
            ff, "-hide_banner", "-loglevel", "error", "-y",
            *extra_hdr,
            "-ss", f"{ts_ms / 1000.0:.2f}",
            "-i", input_arg,
            "-frames:v", "1",
            "-vf", "scale='min(1280,iw)':-2",
            "-strict", "unofficial",
            "-q:v", "3",
            str(out_path),
        ]
        try:
            subprocess.run(cmd, check=True, timeout=25)
            if out_path.is_file() and out_path.stat().st_size > 0:
                frames.append({"timestamp_ms": ts_ms, "path": out_path})
        except Exception:
            if out_path.is_file():
                try:
                    out_path.unlink()
                except OSError:
                    pass
    return frames


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()
