"""字幕解析器测试。"""
from __future__ import annotations

import json

from app.adapters.subtitles import (format_timestamp, parse_bilibili_subtitle,
                                    parse_plain_text, parse_srt, parse_subtitle_file,
                                    parse_vtt, segments_to_text)

SRT = """1
00:00:00,000 --> 00:00:04,200
今天讲 React 性能优化。

2
00:00:04,200 --> 00:00:12,000
React.memo 用于缓存组件。
"""

VTT = """WEBVTT

00:00:00.000 --> 00:00:04.200
今天讲 React 性能优化。

NOTE this is a comment

00:00:04.200 --> 00:00:12.000
React.memo <b>用于</b>缓存组件。
"""


def test_parse_srt_timestamps():
    segs = parse_srt(SRT)
    assert len(segs) == 2
    assert segs[0]["start_ms"] == 0
    assert segs[0]["end_ms"] == 4200
    assert segs[1]["start_ms"] == 4200
    assert segs[1]["end_ms"] == 12000
    assert "React.memo" in segs[1]["text"]
    assert [s["sequence"] for s in segs] == [1, 2]


def test_parse_vtt_strips_tags_and_notes():
    segs = parse_vtt(VTT)
    assert len(segs) == 2
    assert segs[1]["text"] == "React.memo 用于缓存组件。"
    assert segs[1]["end_ms"] == 12000


def test_parse_bilibili_subtitle():
    payload = {"body": [{"from": 1.5, "to": 3.25, "content": "第一句"},
                        {"from": 3.25, "to": 5.0, "content": "  "},
                        {"from": 5.0, "to": 7.5, "content": "第二句"}]}
    segs = parse_bilibili_subtitle(json.dumps(payload))
    assert len(segs) == 2  # 空文本被跳过
    assert segs[0]["start_ms"] == 1500
    assert segs[1]["start_ms"] == 5000


def test_parse_plain_text_splits_paragraphs():
    text = "第一段内容。\n\n第二段内容。"
    segs = parse_plain_text(text)
    assert [s["text"] for s in segs] == ["第一段内容。", "第二段内容。"]
    assert all(s["start_ms"] is None for s in segs)


def test_parse_plain_text_long_paragraph_split():
    long = "这是一个很长的句子。" * 60
    segs = parse_plain_text(long, max_len=200)
    assert len(segs) > 1
    assert all(len(s["text"]) <= 220 for s in segs)


def test_dispatch_by_extension():
    assert len(parse_subtitle_file("a.srt", SRT)) == 2
    assert len(parse_subtitle_file("a.vtt", VTT)) == 2
    assert parse_subtitle_file("a.txt", "纯文本内容")


def test_segments_to_text_with_timestamp():
    segs = parse_srt(SRT)
    out = segments_to_text(segs)
    assert "[00:00] 今天讲 React 性能优化。" in out
    assert "00:00:04" not in out  # 小于 1 小时用 mm:ss


def test_format_timestamp_hours():
    assert format_timestamp(3723000) == "01:02:03"
    assert format_timestamp(63000) == "01:03"
