"""本地文件解析：视频 / 音频 / 文档 / 图片（方案 §4.2 本地文件）。"""
from __future__ import annotations

import json
import mimetypes
from pathlib import Path
from typing import Any

VIDEO_EXT = {".mp4", ".mkv", ".mov", ".avi", ".flv", ".webm", ".m4v", ".ts", ".wmv"}
AUDIO_EXT = {".mp3", ".m4a", ".wav", ".flac", ".aac", ".ogg", ".opus", ".wma"}
DOC_EXT = {".pdf", ".docx", ".md", ".txt", ".html", ".htm", ".json", ".csv"}
IMAGE_EXT = {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".tiff"}


class LocalFileError(Exception):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


def classify(filename: str) -> str:
    ext = Path(filename).suffix.lower()
    if ext in VIDEO_EXT:
        return "video"
    if ext in AUDIO_EXT:
        return "audio"
    if ext in IMAGE_EXT:
        return "image"
    if ext in DOC_EXT:
        return "document"
    # 未知类型交给 mimetype
    mime, _ = mimetypes.guess_type(filename)
    if mime:
        if mime.startswith("video/"):
            return "video"
        if mime.startswith("audio/"):
            return "audio"
        if mime.startswith("image/"):
            return "image"
        if mime.startswith("text/"):
            return "document"
    raise LocalFileError("UNSUPPORTED_TYPE", f"不支持的文件类型：{Path(filename).suffix or '无扩展名'}")


def parse_document(path: Path) -> tuple[str, list[dict[str, Any]]]:
    """返回 (标题, segments)。文档类解析保留页码定位。"""
    ext = path.suffix.lower()
    segments: list[dict[str, Any]] = []
    title = path.stem

    if ext == ".pdf":
        from pypdf import PdfReader
        try:
            reader = PdfReader(str(path))
        except Exception as e:  # pypdf 抛出的异常类型不稳定
            raise LocalFileError("PDF_PARSE_FAILED", f"PDF 解析失败：{e}") from e
        seq = 0
        for page_no, page in enumerate(reader.pages, 1):
            try:
                text = (page.extract_text() or "").strip()
            except Exception:
                text = ""
            for para in [p.strip() for p in text.split("\n\n") if p.strip()]:
                for chunk in _split_long(para, 600):
                    seq += 1
                    segments.append({"sequence": seq, "start_ms": None, "end_ms": None,
                                     "text": chunk, "page_number": page_no,
                                     "source_locator": f"page:{page_no}"})
        if not segments:
            raise LocalFileError(
                "PDF_NO_TEXT", "PDF 中没有可提取文字（可能是扫描件）。请改用 OCR 或粘贴文字。")
        return title, segments

    if ext == ".docx":
        from docx import Document
        try:
            doc = Document(str(path))
        except Exception as e:
            raise LocalFileError("DOCX_PARSE_FAILED", f"Word 解析失败：{e}") from e
        seq = 0
        section = None
        for para in doc.paragraphs:
            text = (para.text or "").strip()
            if not text:
                continue
            style = (para.style.name or "").lower() if para.style else ""
            if style.startswith("heading") or style.startswith("标题"):
                section = text
                continue
            for chunk in _split_long(text, 600):
                seq += 1
                segments.append({"sequence": seq, "start_ms": None, "end_ms": None,
                                 "text": chunk, "section_title": section,
                                 "source_locator": f"paragraph:{seq}"})
        for table in doc.tables:
            for row in table.rows:
                cells = [c.text.strip() for c in row.cells if c.text.strip()]
                if cells:
                    seq += 1
                    segments.append({"sequence": seq, "start_ms": None, "end_ms": None,
                                     "text": " | ".join(cells),
                                     "source_locator": f"table-row:{seq}"})
        if not segments:
            raise LocalFileError("DOCX_EMPTY", "Word 文档没有可提取的文字")
        return title, segments

    if ext in (".md", ".txt", ".csv", ".json"):
        from .subtitles import parse_plain_text
        raw = _read_text(path)
        segs = parse_plain_text(raw)
        if not segs:
            raise LocalFileError("EMPTY_FILE", "文件内容为空")
        return title, segs

    if ext in (".html", ".htm"):
        from .article import extract_article
        info = extract_article(_read_text(path), None)
        if not info["segments"]:
            raise LocalFileError("EMPTY_CONTENT", "HTML 中没有提取到正文")
        return info["title"] or title, info["segments"]

    raise LocalFileError("UNSUPPORTED_TYPE", f"不支持的文档类型：{ext}")


def _read_text(path: Path) -> str:
    raw = path.read_bytes()
    for enc in ("utf-8-sig", "utf-8", "gb18030", "utf-16"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    try:
        from charset_normalizer import from_bytes  # type: ignore
        best = from_bytes(raw).best()
        if best and best.encoding:
            return str(best)
    except Exception:
        pass
    try:
        import chardet  # type: ignore
        guess = chardet.detect(raw)
        return raw.decode(guess.get("encoding") or "utf-8", errors="replace")
    except Exception:
        return raw.decode("utf-8", errors="replace")


def ocr_image(path: Path) -> str:
    """使用 Tesseract OCR 提取图片文字（不可用时明确报错）。"""
    import shutil
    if not shutil.which("tesseract"):
        raise LocalFileError(
            "OCR_UNAVAILABLE",
            "系统未检测到 Tesseract OCR 可执行文件。请安装 Tesseract 后重试，或直接粘贴图片中的文字。",
        )
    try:
        import pytesseract  # type: ignore
        from PIL import Image  # type: ignore
        img = Image.open(path)
        text = (pytesseract.image_to_string(img, lang="chi_sim+eng") or "").strip()
        if not text:
            text = (pytesseract.image_to_string(img) or "").strip()
        return text
    except Exception as e:
        raise LocalFileError("OCR_FAILED", f"图片 OCR 识别失败：{e}") from e


def extract_keyframes_ffmpeg(
    video_path: Path,
    out_dir: Path,
    ffmpeg_bin: str = "ffmpeg",
    density: str = "standard",
) -> list[dict[str, Any]]:
    """当系统或内置 imageio-ffmpeg 存在 FFmpeg 时抽取关键帧（按密度抽帧并记录时间戳）。"""
    import subprocess
    from .media import resolve_ffmpeg
    exe = resolve_ffmpeg(ffmpeg_bin)
    if not exe:
        return []
    fps_map = {"low": "1/30", "standard": "1/12", "high": "1/5"}
    fps = fps_map.get(density, "1/12")
    out_dir.mkdir(parents=True, exist_ok=True)
    pattern = str(out_dir / "kf_%04d.jpg")
    cmd = [
        exe, "-hide_banner", "-loglevel", "error", "-y",
        "-i", str(video_path),
        "-vf", f"fps={fps},scale='min(1280,iw)':-2",
        "-strict", "unofficial",
        "-frames:v", "24",
        "-q:v", "3",
        pattern,
    ]
    try:
        subprocess.run(cmd, check=True, timeout=120)
    except Exception:
        return []
    step_ms = {"low": 30000, "standard": 12000, "high": 5000}.get(density, 12000)
    frames: list[dict[str, Any]] = []
    for idx, f in enumerate(sorted(out_dir.glob("kf_*.jpg"))):
        frames.append({
            "timestamp_ms": idx * step_ms,
            "path": f,
        })
    return frames


def _split_long(text: str, max_len: int) -> list[str]:
    if len(text) <= max_len:
        return [text]
    import re
    parts, buf = [], ""
    for sent in re.split(r"(?<=[。！？!?；;.])", text):
        if buf and len(buf) + len(sent) > max_len:
            parts.append(buf.strip())
            buf = ""
        buf += sent
    if buf.strip():
        parts.append(buf.strip())
    return [p for p in parts if p]
