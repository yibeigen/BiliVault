"""本地 Python 知识蒸馏引擎（零大模型 API 依赖）。

基于 jieba 分词 + TextRank / TF-IDF 关键词提取 + 话题边界切分 + MMR 去重选句 + 跨来源句子相似度聚类，
在不调用任何外部大模型 API 的情况下，把文字稿与文章整理为结构化知识文稿，并严格保留来源段落 ID 与时间戳证据。
"""
from __future__ import annotations

import math
import re
from collections import Counter
from typing import Any

try:
    import jieba  # type: ignore
    import jieba.analyse  # type: ignore
    _HAS_JIEBA = True
except ImportError:
    _HAS_JIEBA = False

STOPWORDS = {
    "的", "了", "和", "是", "在", "我", "有", "就", "不", "人", "都", "一", "一个",
    "上", "也", "很", "到", "说", "要", "去", "你", "会", "着", "没有", "看", "好",
    "自己", "这", "那", "就是", "还是", "或者", "因为", "所以", "如果", "但是", "然后",
    "我们", "大家", "今天", "这个", "那个", "什么", "怎么", "为什么", "可以", "能够",
    "进行", "通过", "使用", "以及", "关于", "对于", "一些", "一种", "这样", "那样",
    "这里", "那里", "其实", "非常", "比较", "可能", "应该", "需要", "东西", "时候",
    "问题", "方面", "部分", "内容", "视频", "文章", "老师", "同学", "知道", "觉得",
    "the", "and", "for", "with", "that", "this", "from", "are", "was", "have", "has",
}

_DEF_HINTS = ("是指", "指的是", "就是", "核心是", "本质上", "用于", "用来", "负责", "代表", "定义", "属于", "作用是")
_LIMIT_HINTS = ("注意", "局限", "缺点", "陷阱", "滥用", "坑", "不足", "风险", "慎用", "不要", "避免", "开销", "限制")
_CONFLICT_HINTS = ("但是", "不过", "然而", "相反", "相比", "不同的是", "不如", "优于", "取代", "替代", "反而", "争议")
_METHOD_HINTS = ("步骤", "首先", "其次", "然后", "最后", "第一", "第二", "第三", "方法", "流程", "建议", "做法", "如何")


def tokenize(text: str) -> list[str]:
    """中英文混合分词并过滤停用词。"""
    text = (text or "").strip()
    if not text:
        return []
    tokens: list[str] = []
    if _HAS_JIEBA:
        for w in jieba.cut(text):
            w = w.strip()
            low = w.lower()
            if len(w) >= 2 and low not in STOPWORDS and not re.fullmatch(r"[\d\W_]+", w):
                tokens.append(low)
    else:
        for w in re.findall(r"[\u4e00-\u9fa5]{2,4}|[A-Za-z][A-Za-z0-9_.-]{1,}", text):
            low = w.lower()
            if low not in STOPWORDS:
                tokens.append(low)
    return tokens


def extract_keywords(text: str, top_k: int = 8) -> list[str]:
    """提取核心术语（结合 jieba TF-IDF 与英文专业词识别）。"""
    text = (text or "").strip()
    if not text:
        return []
    scores: Counter[str] = Counter()
    if _HAS_JIEBA:
        for kw, weight in jieba.analyse.extract_tags(text, topK=top_k * 2, withWeight=True):
            low = kw.strip().lower()
            if len(kw.strip()) >= 2 and low not in STOPWORDS and not re.fullmatch(r"\d+", kw):
                scores[kw.strip()] += float(weight)
    # 补充英文/混合专有名词（如 React, MCP, Agent, API, Docker 等）
    for en in re.findall(r"\b[A-Za-z][A-Za-z0-9._-]{1,20}\b", text):
        if en.lower() not in STOPWORDS and not en.isdigit():
            scores[en] += 0.35
    # 合并大小写重复项，保留原始最常见写法
    merged: dict[str, tuple[str, float]] = {}
    for word, sc in scores.items():
        low = word.lower()
        prev = merged.get(low)
        if prev is None or sc > prev[1]:
            merged[low] = (word, sc)
    ranked = sorted(merged.values(), key=lambda x: x[1], reverse=True)
    return [w for w, _ in ranked[:top_k]]


def _cosine(a: Counter[str], b: Counter[str]) -> float:
    if not a or not b:
        return 0.0
    common = set(a) & set(b)
    if not common:
        return 0.0
    dot = sum(a[k] * b[k] for k in common)
    na = math.sqrt(sum(v * v for v in a.values()))
    nb = math.sqrt(sum(v * v for v in b.values()))
    return dot / (na * nb) if na and nb else 0.0


def _sentence_scores(texts: list[str]) -> list[float]:
    """基于词频 TF-IDF + 位置权重 + 句型信号词打分。"""
    tok_lists = [tokenize(t) for t in texts]
    df: Counter[str] = Counter()
    for toks in tok_lists:
        for w in set(toks):
            df[w] += 1
    n_docs = max(1, len(texts))
    scores: list[float] = []
    for idx, (raw, toks) in enumerate(zip(texts, tok_lists)):
        if not toks:
            scores.append(0.0)
            continue
        tf = Counter(toks)
        base = sum(cnt * math.log((n_docs + 1) / (df[w] + 1)) for w, cnt in tf.items())
        norm = base / (len(raw) ** 0.45 + 1.0)
        # 开头与结尾加权 + 结论/定义/方法信号加权
        pos_bonus = 1.2 if idx < 2 or idx >= len(texts) - 2 else 1.0
        hint_bonus = 1.25 if any(h in raw for h in (_DEF_HINTS + _METHOD_HINTS)) else 1.0
        scores.append(norm * pos_bonus * hint_bonus)
    return scores


def _mmr_select(texts: list[str], scores: list[float], top_n: int, lam: float = 0.72) -> list[int]:
    """最大边际相关性选句（MMR）：高信息量同时避免选出重复句子。"""
    if not texts:
        return []
    vecs = [Counter(tokenize(t)) for t in texts]
    selected: list[int] = []
    candidates = list(range(len(texts)))
    while candidates and len(selected) < top_n:
        best_i = None
        best_val = -1e9
        for i in candidates:
            sim_max = max((_cosine(vecs[i], vecs[j]) for j in selected), default=0.0)
            val = lam * scores[i] - (1.0 - lam) * sim_max * max(scores or [1.0])
            if val > best_val:
                best_val = val
                best_i = i
        if best_i is None:
            break
        selected.append(best_i)
        candidates.remove(best_i)
    return selected


def _split_topics(segments: list[dict[str, Any]]) -> list[tuple[str, list[dict[str, Any]]]]:
    """把段落切分为带主题小标题的章节。"""
    if not segments:
        return []
    # 1. 如果原内容已有 section_title（例如文章/DOCX），优先按原章节聚合
    has_titles = sum(1 for s in segments if s.get("section_title")) >= max(2, len(segments) // 3)
    if has_titles:
        groups: list[tuple[str, list[dict[str, Any]]]] = []
        cur_title = segments[0].get("section_title") or "概览"
        buf: list[dict[str, Any]] = []
        for s in segments:
            t = s.get("section_title") or cur_title
            if t != cur_title and buf:
                groups.append((cur_title, buf))
                buf = []
                cur_title = t
            buf.append(s)
        if buf:
            groups.append((cur_title, buf))
        if len(groups) >= 2:
            return groups

    # 2. 无标题转写稿：按话题相似度谷值 + 长度均衡切分（3~6 章）
    n = len(segments)
    target_chapters = 1 if n <= 2 else min(5, max(2, round(n / 6)))
    if target_chapters == 1:
        kws = extract_keywords(" ".join(s.get("text", "") for s in segments), top_k=2)
        return [("核心内容" if not kws else " · ".join(kws), segments)]

    vecs = [Counter(tokenize(s.get("text", ""))) for s in segments]
    # 找相邻段落相似度最低的切分点（受最小步长约束）
    min_step = max(1, n // (target_chapters + 1)) if n < 8 else max(2, n // (target_chapters + 1))
    cuts = [0]
    for _ in range(target_chapters - 1):
        prev = cuts[-1]
        start = prev + min_step
        end = n - (target_chapters - len(cuts)) * min_step
        if start > end:
            break
        best_pos = min(range(start, end + 1), key=lambda k: _cosine(vecs[k - 1], vecs[k]))
        cuts.append(best_pos)
    cuts.append(n)

    chapters: list[tuple[str, list[dict[str, Any]]]] = []
    for idx in range(len(cuts) - 1):
        chunk = segments[cuts[idx]:cuts[idx + 1]]
        if not chunk:
            continue
        kws = extract_keywords(" ".join(s.get("text", "") for s in chunk), top_k=2)
        heading = " · ".join(kws) if kws else f"第 {len(chapters) + 1} 部分"
        chapters.append((heading, chunk))
    return chapters


def _seg_ids_of(seg: dict[str, Any]) -> list[str]:
    if seg.get("segment_ids"):
        return [str(x) for x in seg["segment_ids"] if x]
    if seg.get("id"):
        return [str(seg["id"])]
    return []


def _guess_knowledge_type(text: str) -> str:
    if any(h in text for h in _METHOD_HINTS):
        return "method"
    if any(h in text for h in _DEF_HINTS):
        return "concept"
    if re.search(r"\d+%|\d+\s*(秒|分钟|小时|ms|MB|GB|倍|元|万)", text):
        return "data"
    return "conclusion"


def distill_single_local(title: str, segments: list[dict[str, Any]]) -> dict[str, Any]:
    """单条内容本地蒸馏：关键词术语、主题分章、MMR 要点、局限与自测题。"""
    texts = [s["text"] for s in segments if (s.get("text") or "").strip()]
    if not texts:
        return {}
    full_text = "\n".join(texts)
    scores = _sentence_scores(texts)
    top_idxs = _mmr_select(texts, scores, top_n=min(6, len(texts)))
    # 摘要按原文先后顺序拼接前 3 句高分句，读起来更连贯
    summary_idxs = sorted(top_idxs[: min(3, len(top_idxs))])
    summary = " ".join(texts[i] for i in summary_idxs)[:600]
    key_points = [texts[i] for i in top_idxs]

    # 提取术语与原文上下文定义
    kws = extract_keywords(full_text, top_k=8)
    concepts: list[dict[str, str]] = []
    for kw in kws:
        low_kw = kw.lower()
        matching = [t for t in texts if low_kw in t.lower()]
        if not matching:
            continue
        # 优先挑含定义信号词、长度适中的句子
        best_def = max(
            matching,
            key=lambda t: (2 if any(h in t for h in _DEF_HINTS) else 0) + min(len(t), 160) / 160.0,
        )
        concepts.append({"term": kw, "definition": best_def[:200]})
        if len(concepts) >= 6:
            break

    # 按话题切分章节
    chapters = _split_topics(segments)
    sections: list[dict[str, Any]] = []
    for idx, (heading, grp) in enumerate(chapters, 1):
        grp_texts = [g["text"] for g in grp if g.get("text")]
        grp_scores = _sentence_scores(grp_texts)
        pick = sorted(_mmr_select(grp_texts, grp_scores, top_n=min(4, len(grp_texts))))
        body_lines = [grp_texts[i] for i in pick] if pick else grp_texts[:3]
        content = "\n".join(f"- {ln}" for ln in body_lines) if len(body_lines) > 1 else (body_lines[0] if body_lines else "")
        ev_ids: list[str] = []
        for g in (grp[i] for i in pick) if pick else grp[:3]:
            ev_ids.extend(_seg_ids_of(g))
        sections.append({
            "heading": heading,
            "content": content[:1400],
            "knowledge_type": _guess_knowledge_type(" ".join(body_lines)),
            "evidence": [{"segment_id": sid} for sid in list(dict.fromkeys(ev_ids))[:4]],
            "is_ai_supplement": False,
        })

    limitations = [t for t in texts if any(h in t for h in _LIMIT_HINTS)][:3]

    quiz = [
        {"question": f"「{c['term']}」在本文中的核心含义或作用是什么？", "hint": c["definition"]}
        for c in concepts[:3]
    ] + [
        {"question": f"请结合原文阐述：{kp[:70]}", "hint": kp}
        for kp in key_points[:2]
    ]

    return {
        "title": title,
        "summary": summary,
        "key_points": key_points,
        "sections": sections,
        "concepts": concepts,
        "prerequisites": [f"了解基础概念：{', '.join(kws[:4])}"] if kws else [],
        "learning_order": [f"{s['heading']}" for s in sections],
        "quiz": quiz[:5],
        "open_questions": [],
        "ai_supplements": [],
        "limitations": limitations,
    }


def synthesize_local(topic: str, sources: list[dict[str, Any]]) -> dict[str, Any]:
    """多来源本地综合蒸馏：跨来源共识聚类、独特贡献、冲突信号识别。"""
    source_entries: list[dict[str, Any]] = []
    all_sents: list[tuple[str, str, str, Counter[str], float]] = []  # (sid, title, text, vec, score)

    for s in sources:
        sid = str(s.get("source_id") or "")
        stitle = str(s.get("title") or sid)
        raw_text = str(s.get("text") or "")
        sents = [ln.strip() for ln in re.split(r"[\n。！？!?]+", raw_text) if len(ln.strip()) >= 8]
        if not sents:
            sents = [raw_text[:200]] if raw_text else []
        scores = _sentence_scores(sents) if sents else []
        top_idxs = _mmr_select(sents, scores, top_n=min(5, len(sents))) if sents else []
        source_entries.append({
            "source_id": sid,
            "title": stitle,
            "sents": sents,
            "top_sents": [sents[i] for i in sorted(top_idxs)],
        })
        for idx, sent in enumerate(sents):
            all_sents.append((sid, stitle, sent, Counter(tokenize(sent)), scores[idx]))

    # 1. 共同结论：找在 >=2 个来源中都有高相似度句子的命题
    common_conclusions: list[dict[str, Any]] = []
    used_kw_topics: set[str] = set()
    kw_to_sources: dict[str, set[str]] = {}
    for sid, _, sent, vec, _ in all_sents:
        for w in vec:
            kw_to_sources.setdefault(w, set()).add(sid)

    shared_words = sorted(
        [(w, sids) for w, sids in kw_to_sources.items() if len(sids) >= 2],
        key=lambda x: len(x[1]),
        reverse=True,
    )
    for sid, stitle, sent, vec, sc in sorted(all_sents, key=lambda x: x[4], reverse=True):
        matched_sids = {sid}
        for o_sid, _, _, o_vec, _ in all_sents:
            if o_sid != sid and _cosine(vec, o_vec) >= 0.28:
                matched_sids.add(o_sid)
        if len(matched_sids) >= 2:
            sig = " ".join(sorted(list(vec)[:3]))
            if sig not in used_kw_topics:
                used_kw_topics.add(sig)
                common_conclusions.append({
                    "statement": sent[:180],
                    "source_ids": list(matched_sids),
                })
        if len(common_conclusions) >= 5:
            break

    if not common_conclusions and shared_words:
        for w, sids in shared_words[:4]:
            common_conclusions.append({
                "statement": f"多个来源均围绕「{w}」展开重点分析",
                "source_ids": list(sids),
            })

    # 2. 各来源独特贡献（选出与其他来源重合度较低的高分句）
    unique_contributions: list[dict[str, str]] = []
    for entry in source_entries:
        sid = entry["source_id"]
        others = [x for x in all_sents if x[0] != sid]
        best_sent = entry["top_sents"][0] if entry["top_sents"] else ""
        best_novel = -1.0
        for sent in entry["sents"][:20]:
            v = Counter(tokenize(sent))
            max_sim = max((_cosine(v, o[3]) for o in others), default=0.0)
            novelty = (1.0 - max_sim) * min(len(sent), 120)
            if novelty > best_novel:
                best_novel = novelty
                best_sent = sent
        unique_contributions.append({
            "source_id": sid,
            "contribution": f"《{entry['title']}》：{best_sent[:180]}" if best_sent else entry["title"],
        })

    # 3. 潜在观点差异 / 对比点
    conflicts: list[dict[str, Any]] = []
    for w, sids in shared_words[:5]:
        positions: list[dict[str, str]] = []
        for target_sid in list(sids)[:3]:
            cands = [
                (sent, sc) for x_sid, _, sent, vec, sc in all_sents
                if x_sid == target_sid and w in vec
            ]
            if not cands:
                continue
            # 优先挑含转折/对比词的句子
            cands.sort(key=lambda x: (1 if any(h in x[0] for h in _CONFLICT_HINTS) else 0, x[1]), reverse=True)
            positions.append({"source_id": target_sid, "view": cands[0][0][:140]})
        if len(positions) >= 2 and any(any(h in p["view"] for h in _CONFLICT_HINTS) for p in positions):
            conflicts.append({
                "topic": f"关于「{w}」的不同侧重或观点",
                "positions": positions,
                "note": "由本地规则根据对比句式与共同主题自动识别，建议结合原上下文核对。",
            })
        if len(conflicts) >= 3:
            break

    sections: list[dict[str, Any]] = []
    if common_conclusions:
        sections.append({
            "heading": "跨来源共同要点",
            "content": "\n".join(f"- {c['statement']}" for c in common_conclusions),
            "knowledge_type": "consensus",
            "evidence": [{"source_id": sid} for sid in list(dict.fromkeys(
                s for c in common_conclusions for s in c["source_ids"]
            ))],
            "is_ai_supplement": False,
        })
    for entry in source_entries:
        sections.append({
            "heading": f"来源：{entry['title']}",
            "content": "\n".join(f"- {x}" for x in entry["top_sents"]) if entry["top_sents"] else "（内容较短）",
            "knowledge_type": "distinct",
            "evidence": [{"source_id": entry["source_id"]}],
            "is_ai_supplement": False,
        })

    summary_kws = [w for w, _ in shared_words[:5]]
    return {
        "title": topic,
        "summary": (
            f"已使用本地 Python 文本引擎对 {len(sources)} 个来源进行关键词聚合、共识提取与差异分析"
            + (f"（高频共同主题：{'、'.join(summary_kws)}）" if summary_kws else "")
            + "。"
        ),
        "sections": sections,
        "common_conclusions": common_conclusions,
        "unique_contributions": unique_contributions,
        "conflicts": conflicts,
        "learning_path": [f"1. 掌握共同结论（{len(common_conclusions)} 条）"] + [
            f"{i}. 精读《{e['title']}》的核心贡献" for i, e in enumerate(source_entries, 2)
        ],
        "open_questions": [
            "提示：当前为离线本地 NLP 综合模式；如需更深层的语义重写与逻辑推演，可在设置页可选接入大模型 API。"
        ],
        "ai_supplements": [],
    }
