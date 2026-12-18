"""字幕/转写解析：SRT、WebVTT、B站 JSON 字幕、纯文本（方案 §4.4）。"""
from __future__ import annotations

import json
import re
from typing import Any

_TIME_SRT = re.compile(r"(\d+):(\d+):(\d+)[,.](\d+)")
_TIME_VTT = re.compile(r"(?:(\d+):)?(\d+):(\d+)[.](\d+)")


def _hms_to_ms(h: str, m: str, s: str, ms: str) -> int:
    return (int(h) * 3600 + int(m) * 60 + int(s)) * 1000 + int(ms.ljust(3, "0")[:3])


def parse_srt(content: str) -> list[dict[str, Any]]:
    segments = []
    blocks = re.split(r"\n\s*\n", content.replace("\r\n", "\n").replace("\r", "\n").strip())
    seq = 0
    for block in blocks:
        lines = [ln.strip() for ln in block.split("\n") if ln.strip()]
        if not lines:
            continue
        # 序号行（可选）
        if lines and re.fullmatch(r"\d+", lines[0]):
            lines = lines[1:]
        if not lines:
            continue
        m = _TIME_SRT.search(lines[0])
        if not m or "-->" not in lines[0]:
            # 无时间轴时按纯文本处理
            text = " ".join(lines).strip()
            if text:
                seq += 1
                segments.append({"sequence": seq, "start_ms": None, "end_ms": None, "text": text})
            continue
        start = _hms_to_ms(*m.groups())
        m2 = _TIME_SRT.findall(lines[0].split("-->")[1]) if "-->" in lines[0] else []
        end = _hms_to_ms(*m2[0]) if m2 else None
        text = " ".join(lines[1:]).strip()
        if text:
            seq += 1
            segments.append({"sequence": seq, "start_ms": start, "end_ms": end, "text": text})
    return segments


def parse_vtt(content: str) -> list[dict[str, Any]]:
    text = content.replace("\r\n", "\n").replace("\r", "\n")
    text = re.sub(r"^WEBVTT[^\n]*\n", "", text.strip())
    text = re.sub(r"NOTE[^\n]*\n(?:[^\n]*\n)*?\n", "", text)  # 注释块
    segments = []
    seq = 0
    for block in re.split(r"\n\s*\n", text.strip()):
        lines = [ln.strip() for ln in block.split("\n") if ln.strip()]
        if not lines:
            continue
        if "-->" in lines[0]:
            timeline, body = lines[0], lines[1:]
        elif len(lines) >= 2 and "-->" in lines[1]:
            timeline, body = lines[1], lines[2:]  # cue identifier 行
        else:
            body_text = " ".join(lines).strip()
            if body_text:
                seq += 1
                segments.append({"sequence": seq, "start_ms": None, "end_ms": None,
                                 "text": body_text})
            continue
        times = _TIME_VTT.findall(timeline)
        start = end = None
        if times:
            h, m, s, ms = times[0]
            start = _hms_to_ms(h or "0", m, s, ms)
        if len(times) > 1:
            h, m, s, ms = times[1]
            end = _hms_to_ms(h or "0", m, s, ms)
        # 去除 VTT 内联标签
        body_text = re.sub(r"<[^>]+>", "", " ".join(body)).strip()
        if body_text:
            seq += 1
            segments.append({"sequence": seq, "start_ms": start, "end_ms": end, "text": body_text})
    return segments


def parse_bilibili_subtitle(payload: str | dict) -> list[dict[str, Any]]:
    """B站字幕 JSON：{body: [{from, to, content, ...}]}，时间单位为秒。"""
    data = json.loads(payload) if isinstance(payload, str) else payload
    body = data.get("body") or data.get("data", {}).get("body") or []
    segments = []
    for i, item in enumerate(body, 1):
        text = (item.get("content") or "").strip()
        if not text:
            continue
        start = item.get("from")
        end = item.get("to")
        segments.append({
            "sequence": i,
            "start_ms": int(round(float(start) * 1000)) if start is not None else None,
            "end_ms": int(round(float(end) * 1000)) if end is not None else None,
            "text": text,
        })
    return segments


def parse_plain_text(content: str, max_len: int = 400) -> list[dict[str, Any]]:
    """无时间轴文本：按空行分段，过长段按句末标点二次切分。"""
    segments = []
    seq = 0
    paragraphs = [p.strip() for p in re.split(r"\n\s*\n", content.replace("\r\n", "\n")) if p.strip()]
    for para in paragraphs:
        if len(para) <= max_len:
            seq += 1
            segments.append({"sequence": seq, "start_ms": None, "end_ms": None, "text": para})
            continue
        sentences = re.split(r"(?<=[。！？!?；;])", para)
        buf = ""
        for sent in sentences:
            if not sent.strip():
                continue
            if buf and len(buf) + len(sent) > max_len:
                seq += 1
                segments.append({"sequence": seq, "start_ms": None, "end_ms": None,
                                 "text": buf.strip()})
                buf = ""
            buf += sent
        if buf.strip():
            seq += 1
            segments.append({"sequence": seq, "start_ms": None, "end_ms": None, "text": buf.strip()})
    return segments


def parse_subtitle_file(filename: str, content: str) -> list[dict[str, Any]]:
    """按扩展名自动选择解析器。"""
    lower = filename.lower()
    if lower.endswith(".srt"):
        return parse_srt(content)
    if lower.endswith(".vtt"):
        return parse_vtt(content)
    if lower.endswith(".json"):
        return parse_bilibili_subtitle(content)
    if "-->" in content:
        return parse_srt(content) if re.search(r"\d+:\d+:\d+[,.]\d+", content) else parse_vtt(content)
    return parse_plain_text(content)


def segments_to_text(segments: list[dict[str, Any]], with_timestamps: bool = True) -> str:
    lines = []
    for seg in segments:
        if with_timestamps and seg.get("start_ms") is not None:
            lines.append(f"[{format_timestamp(seg['start_ms'])}] {seg['text']}")
        else:
            lines.append(seg["text"])
    return "\n\n".join(lines)


def format_timestamp(ms: int) -> str:
    total = ms // 1000
    h, rem = divmod(total, 3600)
    m, s = divmod(rem, 60)
    return f"{h:02d}:{m:02d}:{s:02d}" if h else f"{m:02d}:{s:02d}"
