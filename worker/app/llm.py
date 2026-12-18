"""LLM Provider 抽象（方案 §6.6）。

设计原则：
- API 仅用于「文字 -> 结构化文章」的总结与蒸馏，不强绑语音转写或多模态视觉接口；
- 广泛兼容各类官方厂商与第三方中转站（OneAPI / NewAPI / OpenRouter / DeepSeek / 硅基流动 /
  阿里云百炼 / 火山方舟 / 智谱 / 本地 Ollama / LM Studio / Anthropic Claude 原生协议）；
- 智能 URL 归一化（支持裸域名、/v1、/api/v3、或直接粘贴完整 /chat/completions 地址）；
- 自动剥离推理模型 <think>...</think> 标签、参数不兼容（response_format / temperature）自动降级重试、
  JSON 解析失败自动修复重试；
- DeterministicProvider：未配置 API 时的本地规则摘录兜底。
"""
from __future__ import annotations

import json
import re
import time
import urllib.parse
from typing import Any

import httpx

PROMPT_VERSION = "kd-p2"

_THINK_RE = re.compile(r"<think>.*?</think>", re.S | re.I)


class LLMError(Exception):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


def is_local_api_base(api_base: str) -> bool:
    """判断是否为本机模型服务（Ollama / LM Studio / vLLM 等），本机服务允许免填 API Key。"""
    try:
        host = (urllib.parse.urlparse(api_base.strip()).hostname or "").lower()
    except Exception:
        return False
    return host in {"127.0.0.1", "localhost", "::1", "0.0.0.0", "host.docker.internal"}


def resolve_chat_endpoint(api_base: str, api_format: str = "openai", *, full_url: bool = False) -> str:
    """把用户任意格式的 Base URL 归一化为可用的聊天补全端点。

    当 full_url=True 时完全按用户填写的完整 URL 原样请求，不做任何路径拼接。
    """
    raw = (api_base or "").strip()
    if full_url and raw:
        return raw
    raw = raw.rstrip("/")
    if not raw:
        if api_format == "anthropic":
            return "https://api.anthropic.com/v1/messages"
        if api_format == "openai_responses":
            return "https://api.openai.com/v1/responses"
        return "https://api.openai.com/v1/chat/completions"

    parsed = urllib.parse.urlparse(raw)
    path = (parsed.path or "").rstrip("/")

    if api_format == "anthropic":
        if path.endswith("/messages"):
            return raw
        if path == "" or path == "/":
            return f"{raw}/v1/messages"
        return f"{raw}/messages"

    if api_format == "openai_responses":
        if path.endswith("/responses"):
            return raw
        if path == "" or path == "/":
            return f"{raw}/v1/responses"
        return f"{raw}/responses"

    # OpenAI Chat Completions 格式
    if path.endswith("/chat/completions"):
        return raw
    if path == "" or path == "/":
        return f"{raw}/v1/chat/completions"
    return f"{raw}/chat/completions"


def resolve_models_endpoint(api_base: str, api_format: str = "openai") -> str:
    """推导模型列表接口（GET /models），即使输入的是完整 /chat/completions 或 /responses 也能正确还原。"""
    raw = (api_base or "").strip().rstrip("/")
    if not raw:
        return "https://api.anthropic.com/v1/models" if api_format == "anthropic" \
            else "https://api.openai.com/v1/models"

    for suffix in ("/chat/completions", "/completions", "/responses", "/messages"):
        if raw.endswith(suffix):
            raw = raw[:-len(suffix)].rstrip("/")
            break

    parsed = urllib.parse.urlparse(raw)
    path = (parsed.path or "").rstrip("/")
    if path.endswith("/models"):
        return raw
    if path == "" or path == "/":
        return f"{raw}/v1/models"
    return f"{raw}/models"


def extract_json(text: str) -> dict[str, Any]:
    """从模型输出中稳健提取 JSON 对象（自动剥离 <think> 思考块与 Markdown 代码围栏）。"""
    text = (text or "").strip()
    text = _THINK_RE.sub("", text).strip()
    text = re.sub(r"^```(?:json)?\s*", "", text, flags=re.I)
    text = re.sub(r"\s*```$", "", text)
    try:
        obj = json.loads(text)
        if isinstance(obj, dict):
            return obj
    except ValueError:
        pass
    start, depth, in_str, esc = None, 0, False, False
    for i, ch in enumerate(text):
        if in_str:
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == '"':
                in_str = False
            continue
        if ch == '"':
            in_str = True
        elif ch == "{":
            if depth == 0:
                start = i
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0 and start is not None:
                try:
                    obj = json.loads(text[start:i + 1])
                    if isinstance(obj, dict):
                        return obj
                except ValueError:
                    start = None
    raise LLMError("INVALID_JSON", "模型响应不是有效 JSON")


def fetch_models(api_base: str, api_key: str, api_format: str = "openai") -> dict[str, Any]:
    """从官方或第三方中转站拉取当前 Key 可用的模型 ID 列表。"""
    url = resolve_models_endpoint(api_base, api_format)
    local_svc = is_local_api_base(api_base)
    if not api_key and not local_svc:
        raise LLMError("NO_API_KEY", "请先填写 API Key（本地 Ollama/LM Studio 可留空）")

    headers: dict[str, str] = {"Accept": "application/json"}
    if api_format == "anthropic":
        if api_key:
            headers["x-api-key"] = api_key
        headers["anthropic-version"] = "2023-06-01"
    elif api_key:
        headers["Authorization"] = f"Bearer {api_key}"

    try:
        with httpx.Client(timeout=20.0, trust_env=True) as client:
            resp = client.get(url, headers=headers)
            # 某些非标准中转站在裸域名下直接挂载 /models 而非 /v1/models
            if resp.status_code == 404 and url.endswith("/v1/models"):
                alt = url[:-len("/v1/models")] + "/models"
                resp = client.get(alt, headers=headers)
                if resp.status_code < 400:
                    url = alt
    except httpx.HTTPError as e:
        raise LLMError("FETCH_MODELS_FAILED", f"拉取模型列表失败：{e}") from e

    if resp.status_code == 401:
        raise LLMError("UNAUTHORIZED", "API Key 无效或无权访问 /models 接口")
    if resp.status_code >= 400:
        raise LLMError(
            "FETCH_MODELS_FAILED",
            f"该服务商不支持拉取模型列表（HTTP {resp.status_code}），可直接在下方手动输入模型名称。",
        )

    try:
        data = resp.json()
    except ValueError as e:
        raise LLMError("FETCH_MODELS_FAILED", "模型列表返回不是有效 JSON，请手动输入模型名称") from e

    raw_items = data.get("data") if isinstance(data, dict) else (data if isinstance(data, list) else [])
    if not isinstance(raw_items, list):
        raw_items = data.get("models") if isinstance(data, dict) and isinstance(data.get("models"), list) else []

    ids: list[str] = []
    seen: set[str] = set()
    for it in raw_items:
        mid = it.get("id") or it.get("name") if isinstance(it, dict) else (str(it) if isinstance(it, str) else "")
        mid = str(mid or "").strip()
        if mid and mid not in seen:
            seen.add(mid)
            ids.append(mid)
    ids.sort()
    return {"models": ids, "endpoint": url}


def _parse_sse_text(raw: str) -> str:
    """兼容强制返回 text/event-stream（SSE）的中转站，把 delta.content 拼回完整文本。"""
    chunks: list[str] = []
    for line in (raw or "").splitlines():
        s = line.strip()
        if not s.startswith("data:"):
            continue
        payload = s[5:].strip()
        if not payload or payload == "[DONE]":
            continue
        try:
            obj = json.loads(payload)
        except ValueError:
            continue
        # Chat Completions SSE
        for ch in obj.get("choices") or []:
            delta = (ch.get("delta") or {}) if isinstance(ch, dict) else {}
            if delta.get("content"):
                chunks.append(str(delta["content"]))
        # Responses API SSE
        if obj.get("type") == "response.output_text.delta" and obj.get("delta"):
            chunks.append(str(obj["delta"]))
    return "".join(chunks).strip()


def _decode_api_json(resp: httpx.Response, url: str) -> tuple[dict[str, Any] | None, str]:
    """安全解析响应：区分正常 JSON、SSE 流式响应与误指向网页 HTML 的情况。"""
    ctype = (resp.headers.get("content-type") or "").lower()
    raw = resp.text or ""
    stripped = raw.lstrip()
    if "text/event-stream" in ctype or stripped.startswith("data:"):
        sse_text = _parse_sse_text(raw)
        if sse_text:
            return None, sse_text
    if stripped.lower().startswith(("<!doctype", "<html")):
        raise LLMError(
            "HTML_RESPONSE",
            f"请求地址 {url} 返回了网页 HTML 而非 API JSON，请检查地址是否正确（如是否缺少 /v1，或误开了「完整 URL」）。",
        )
    try:
        return resp.json(), ""
    except ValueError as e:
        raise LLMError("INVALID_RESPONSE", f"接口返回非 JSON 内容：{raw[:180]}") from e


class BaseProvider:
    name = "base"
    model = ""

    def complete_json(self, system: str, user: str, *, timeout: float = 150.0) -> dict[str, Any]:
        raise NotImplementedError


class OpenAICompatibleProvider(BaseProvider):
    """通用 OpenAI 兼容协议客户端（适配绝大多数中转站、国产大模型及本地 Ollama/LM Studio）。"""
    name = "openai_compatible"

    def __init__(self, api_base: str, api_key: str, model: str,
                 temperature: float = 0.3, max_tokens: int = 4096,
                 full_url: bool = False) -> None:
        self.api_base = api_base.rstrip("/")
        self.full_url = full_url
        self.endpoint = resolve_chat_endpoint(api_base, "openai", full_url=full_url)
        self.api_key = (api_key or "").strip()
        self.model = (model or "").strip() or "gpt-4o-mini"
        self.temperature = temperature
        self.max_tokens = max_tokens

    def complete_json(self, system: str, user: str, *, timeout: float = 150.0) -> dict[str, Any]:
        local_svc = is_local_api_base(self.api_base)
        if not self.api_key and not local_svc:
            raise LLMError("NO_API_KEY", "未配置 LLM API Key（本机 Ollama 可留空）")

        url = self.endpoint
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        elif local_svc:
            headers["Authorization"] = "Bearer ollama"

        messages: list[dict[str, str]] = [
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ]
        use_json_format = True
        use_temperature = True
        tokens_field: str | None = "max_tokens"  # 兼容 o1/o3/GPT-5 切换为 max_completion_tokens
        repaired_once = False
        tried_alt_url = False
        last_err: Exception | None = None

        for _ in range(5):
            payload: dict[str, Any] = {
                "model": self.model,
                "messages": messages,
                "stream": False,
            }
            if tokens_field:
                payload[tokens_field] = self.max_tokens
            if use_temperature:
                payload["temperature"] = self.temperature
            if use_json_format:
                payload["response_format"] = {"type": "json_object"}
            try:
                with httpx.Client(timeout=timeout, trust_env=True) as client:
                    resp = client.post(url, json=payload, headers=headers)
                if resp.status_code == 401:
                    raise LLMError("UNAUTHORIZED", "API Key 无效或已过期，请检查 Key 与中转站额度")
                if resp.status_code == 429:
                    raise LLMError("RATE_LIMITED", "模型服务限流或并发超限，请稍后重试")
                if resp.status_code == 404 and not self.full_url and not tried_alt_url and url.endswith("/v1/chat/completions"):
                    # 某些中转站路径未挂 /v1，自动尝试不带 /v1 的地址一次
                    tried_alt_url = True
                    url = url[:-len("/v1/chat/completions")] + "/chat/completions"
                    last_err = LLMError("HTTP_ERROR", f"模型端点 404，已尝试兼容路径 {url}")
                    continue
                if resp.status_code in (400, 422):
                    low = resp.text.lower()
                    downgraded = False
                    if tokens_field == "max_tokens" and "max_completion_tokens" in low:
                        tokens_field = "max_completion_tokens"
                        downgraded = True
                    elif tokens_field and "max_tokens" in low and "unsupported" in low:
                        tokens_field = None
                        downgraded = True
                    if use_temperature and ("temperature" in low or "unsupported" in low):
                        use_temperature = False
                        downgraded = True
                    if use_json_format and (
                        "response_format" in low
                        or "json_object" in low
                        or "json mode" in low
                        or not downgraded
                    ):
                        # 很多中转站对 Claude / Gemini / 推理模型不兼容 response_format=json_object
                        use_json_format = False
                        downgraded = True
                    if downgraded:
                        last_err = LLMError("HTTP_ERROR", f"参数已自动兼容降级重试：{resp.text[:200]}")
                        continue
                if resp.status_code >= 400:
                    detail = resp.text[:320]
                    raise LLMError("HTTP_ERROR", f"模型服务错误 HTTP {resp.status_code}: {detail}")
                data, sse_text = _decode_api_json(resp, url)
                if sse_text:
                    content = sse_text
                else:
                    choice = ((data or {}).get("choices") or [{}])[0]
                    msg = choice.get("message") or {}
                    content = msg.get("content")
                    if isinstance(content, list):
                        # 兼容部分中转站把 content 返回为分段数组
                        content = "\n".join(
                            str(part.get("text") or "") for part in content if isinstance(part, dict)
                        )
                    content = str(content or "").strip()
                    if not content and msg.get("reasoning_content"):
                        content = str(msg.get("reasoning_content") or "").strip()
                try:
                    return extract_json(content)
                except LLMError as je:
                    last_err = je
                    if not repaired_once:
                        repaired_once = True
                        messages = [
                            {"role": "system", "content": "你是 JSON 修复器，只输出一个合法 JSON 对象，不加任何解释或代码围栏。"},
                            {"role": "user", "content": f"请修复下面不合法的 JSON 输出并保持原语义：\n\n{content[:6000]}"},
                        ]
                        continue
                    raise
            except LLMError:
                raise
            except (httpx.HTTPError, KeyError, IndexError, ValueError) as e:
                last_err = LLMError("REQUEST_FAILED", f"模型请求失败：{e}")
                break
        raise last_err or LLMError("REQUEST_FAILED", "模型请求失败")


class OpenAIResponsesProvider(BaseProvider):
    """OpenAI Responses 协议（/responses），适用于新版 OpenAI / Codex / 支持 Responses 的中转站。"""
    name = "openai_responses"

    def __init__(self, api_base: str, api_key: str, model: str,
                 temperature: float = 0.3, max_tokens: int = 4096,
                 full_url: bool = False) -> None:
        self.api_base = api_base.rstrip("/")
        self.full_url = full_url
        self.endpoint = resolve_chat_endpoint(api_base, "openai_responses", full_url=full_url)
        self.api_key = (api_key or "").strip()
        self.model = (model or "").strip() or "gpt-4o-mini"
        self.temperature = temperature
        self.max_tokens = max_tokens

    def complete_json(self, system: str, user: str, *, timeout: float = 150.0) -> dict[str, Any]:
        local_svc = is_local_api_base(self.api_base)
        if not self.api_key and not local_svc:
            raise LLMError("NO_API_KEY", "未配置 API Key（本机服务可留空）")

        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"

        cur_inst = system
        cur_input = user
        use_temperature = True
        repaired_once = False
        last_err: Exception | None = None

        for _ in range(3):
            payload: dict[str, Any] = {
                "model": self.model,
                "instructions": cur_inst,
                "input": cur_input,
                "max_output_tokens": self.max_tokens,
                "stream": False,
            }
            if use_temperature:
                payload["temperature"] = self.temperature
            try:
                with httpx.Client(timeout=timeout, trust_env=True) as client:
                    resp = client.post(self.endpoint, json=payload, headers=headers)
                if resp.status_code == 401:
                    raise LLMError("UNAUTHORIZED", "API Key 无效或已过期")
                if resp.status_code == 429:
                    raise LLMError("RATE_LIMITED", "模型服务限流，请稍后重试")
                if resp.status_code in (400, 422) and use_temperature and "temperature" in resp.text.lower():
                    use_temperature = False
                    last_err = LLMError("HTTP_ERROR", "模型不支持 temperature，已降级重试")
                    continue
                if resp.status_code >= 400:
                    raise LLMError("HTTP_ERROR", f"Responses 接口错误 HTTP {resp.status_code}: {resp.text[:300]}")
                data, sse_text = _decode_api_json(resp, self.endpoint)
                if sse_text:
                    content = sse_text
                else:
                    content = str((data or {}).get("output_text") or "").strip()
                    if not content:
                        chunks: list[str] = []
                        for item in (data or {}).get("output") or []:
                            if not isinstance(item, dict):
                                continue
                            for c in item.get("content") or []:
                                if isinstance(c, dict) and c.get("text"):
                                    chunks.append(str(c["text"]))
                        content = "\n".join(chunks).strip()
                try:
                    return extract_json(content)
                except LLMError as je:
                    last_err = je
                    if not repaired_once:
                        repaired_once = True
                        cur_inst = "你是 JSON 修复器，只输出一个合法 JSON 对象，不加任何解释或代码围栏。"
                        cur_input = f"请修复下面不合法的 JSON 输出并保持原语义：\n\n{content[:6000]}"
                        continue
                    raise
            except LLMError:
                raise
            except (httpx.HTTPError, KeyError, IndexError, ValueError) as e:
                last_err = LLMError("REQUEST_FAILED", f"Responses 请求失败：{e}")
                break
        raise last_err or LLMError("REQUEST_FAILED", "Responses 请求失败")


class AnthropicProvider(BaseProvider):
    """Anthropic Claude 原生协议（/v1/messages），适用于官方 Claude 或 Claude 原生中转站。"""
    name = "anthropic"

    def __init__(self, api_base: str, api_key: str, model: str,
                 temperature: float = 0.3, max_tokens: int = 4096,
                 full_url: bool = False) -> None:
        self.api_base = api_base.rstrip("/")
        self.full_url = full_url
        self.endpoint = resolve_chat_endpoint(api_base, "anthropic", full_url=full_url)
        self.api_key = (api_key or "").strip()
        self.model = (model or "").strip() or "claude-3-5-sonnet-latest"
        self.temperature = temperature
        self.max_tokens = max_tokens

    def complete_json(self, system: str, user: str, *, timeout: float = 150.0) -> dict[str, Any]:
        if not self.api_key and not is_local_api_base(self.api_base):
            raise LLMError("NO_API_KEY", "未配置 Anthropic API Key")

        headers = {
            "Content-Type": "application/json",
            "anthropic-version": "2023-06-01",
        }
        if self.api_key:
            headers["x-api-key"] = self.api_key

        cur_system = system
        messages: list[dict[str, str]] = [{"role": "user", "content": user}]
        last_err: Exception | None = None

        for attempt in range(2):
            payload = {
                "model": self.model,
                "max_tokens": self.max_tokens,
                "temperature": self.temperature,
                "system": cur_system,
                "messages": messages,
            }
            try:
                with httpx.Client(timeout=timeout, trust_env=True) as client:
                    resp = client.post(self.endpoint, json=payload, headers=headers)
                if resp.status_code == 401:
                    raise LLMError("UNAUTHORIZED", "Anthropic API Key 无效或已过期")
                if resp.status_code == 429:
                    raise LLMError("RATE_LIMITED", "模型服务限流，请稍后重试")
                if resp.status_code >= 400:
                    raise LLMError("HTTP_ERROR", f"Anthropic 接口错误 HTTP {resp.status_code}: {resp.text[:300]}")
                data, _ = _decode_api_json(resp, self.endpoint)
                blocks = (data or {}).get("content") or []
                content = "\n".join(
                    str(b.get("text") or "")
                    for b in blocks
                    if isinstance(b, dict) and b.get("type") == "text"
                ).strip()
                try:
                    return extract_json(content)
                except LLMError as je:
                    last_err = je
                    if attempt == 0:
                        cur_system = "你是 JSON 修复器，只输出一个合法 JSON 对象，不加任何解释或代码围栏。"
                        messages = [{"role": "user", "content": f"请修复下面不合法的 JSON 输出并保持原语义：\n\n{content[:6000]}"}]
                        continue
                    raise
            except LLMError:
                raise
            except (httpx.HTTPError, KeyError, IndexError, ValueError) as e:
                last_err = LLMError("REQUEST_FAILED", f"Anthropic 请求失败：{e}")
                break
        raise last_err or LLMError("REQUEST_FAILED", "Anthropic 请求失败")


class DeterministicProvider(BaseProvider):
    """本地 Python 规则摘录引擎（零 API Key 依赖）：基于 jieba TextRank、主题分段与跨来源相似度聚类。"""
    name = "local_python"
    model = "jieba-textrank-v2"

    def complete_json(self, system: str, user: str, *, timeout: float = 150.0) -> dict[str, Any]:
        payload = json.loads(user.split("<<<CONTENT>>>", 1)[-1]) if "<<<CONTENT>>>" in user else {}
        kind = payload.get("task", "extract")
        if kind == "synthesize":
            return self._synthesize(payload)
        if kind == "chunk":
            return self._chunk(payload)
        segments: list[dict[str, Any]] = payload.get("segments", [])
        if not segments and payload.get("chunk_summaries"):
            return self._from_chunks(payload)
        return self._single(payload, segments)

    @staticmethod
    def _rank_texts(texts: list[str]) -> list[int]:
        from .local_nlp import _sentence_scores
        scores = _sentence_scores(texts)
        return sorted(range(len(texts)), key=lambda i: scores[i], reverse=True)

    def _chunk(self, payload: dict[str, Any]) -> dict[str, Any]:
        from .local_nlp import _mmr_select, _sentence_scores, extract_keywords
        unit = payload.get("unit") or {}
        text = unit.get("text") or ""
        ts_re = re.compile(r"^\[(\d{1,2}):(\d{2})(?::(\d{2}))?\]\s*")
        lines: list[str] = []
        line_ms: list[int | None] = []
        for raw_ln in text.splitlines():
            s = raw_ln.strip()
            if not s:
                continue
            m = ts_re.match(s)
            ms_val = unit.get("start_ms")
            if m:
                if m.group(3) is not None:
                    ms_val = (int(m.group(1)) * 3600 + int(m.group(2)) * 60 + int(m.group(3))) * 1000
                else:
                    ms_val = (int(m.group(1)) * 60 + int(m.group(2))) * 1000
                s = s[m.end():].strip()
            if s:
                lines.append(s)
                line_ms.append(ms_val)
        clean_text = "\n".join(lines)
        scores = _sentence_scores(lines) if lines else []
        picked = sorted(_mmr_select(lines, scores, top_n=min(4, len(lines)))) if lines else []
        claims = [lines[i] for i in picked]
        kws = extract_keywords(clean_text, top_k=3)
        seg_ids = unit.get("segment_ids") or []
        return {
            "section_guess": " · ".join(kws[:2]) if kws else (payload.get("title") or "片段"),
            "summary": (claims[0] if claims else "")[:200],
            "concepts": [{"term": k, "definition": next((ln for ln in lines if k.lower() in ln.lower()), k)[:140]} for k in kws],
            "claims": claims,
            "cases": [],
            "data_points": [],
            "quoted_evidence": [
                {
                    "segment_id": sid,
                    "start_ms": line_ms[i] if i < len(line_ms) else unit.get("start_ms"),
                    "text": (lines[i] if i < len(lines) else "")[:120],
                }
                for i, sid in enumerate(seg_ids[:3])
            ],
        }

    def _from_chunks(self, payload: dict[str, Any]) -> dict[str, Any]:
        title = payload.get("title") or "内容摘要"
        chunks = payload.get("chunk_summaries") or []
        lead_points = [
            ch["claims"][0] for ch in chunks if ch.get("claims")
        ][:5]
        concepts: list[dict[str, str]] = []
        seen_terms: set[str] = set()
        for ch in chunks:
            for c in ch.get("concepts") or []:
                term = str(c.get("term") or "").strip()
                if term and term.lower() not in seen_terms:
                    seen_terms.add(term.lower())
                    concepts.append({"term": term, "definition": str(c.get("definition") or term)})
        sections = []
        for idx, ch in enumerate(chunks, 1):
            ev = [
                {"segment_id": q.get("segment_id"), "start_ms": q.get("start_ms")}
                for q in (ch.get("quoted_evidence") or []) if q.get("segment_id")
            ]
            ch_claims = [c for c in (ch.get("claims") or []) if c]
            body = "\n".join(f"- {c}" for c in ch_claims) if ch_claims else (ch.get("summary") or "")
            sections.append({
                "heading": ch.get("section_guess") or f"第 {idx} 部分",
                "content": body[:1200],
                "knowledge_type": "summary",
                "evidence": ev[:3],
                "is_ai_supplement": False,
            })
        overview = "；".join(ch.get("summary", "") for ch in chunks[:2] if ch.get("summary"))[:260]
        return {
            "title": title,
            "summary": overview or (lead_points[0] if lead_points else title),
            "key_points": lead_points,
            "sections": sections,
            "concepts": concepts[:5],
            "prerequisites": [f"核心术语：{', '.join(c['term'] for c in concepts[:4])}"] if concepts else [],
            "learning_order": [s["heading"] for s in sections],
            "quiz": [{"question": f"请结合原文阐述：{kp[:80]}", "hint": kp} for kp in lead_points[:4]],
            "open_questions": [],
            "ai_supplements": [],
            "limitations": [],
        }

    def _single(self, payload: dict[str, Any], segments: list[dict[str, Any]]) -> dict[str, Any]:
        from .local_nlp import distill_single_local
        title = payload.get("title") or "内容摘要"
        texts = [s["text"] for s in segments if s.get("text")]
        if not texts:
            raise LLMError("EMPTY_CONTENT", "没有可用于蒸馏的内容")
        return distill_single_local(title, segments)

    def _synthesize(self, payload: dict[str, Any]) -> dict[str, Any]:
        from .local_nlp import synthesize_local
        topic = payload.get("topic") or "综合主题"
        sources = payload.get("sources", [])
        return synthesize_local(topic, sources)


class LLM:
    """根据设置或临时草稿构造 provider。"""

    def __init__(self, settings) -> None:
        self.settings = settings

    def build_provider(self, overrides: dict[str, Any] | None = None) -> BaseProvider:
        s = self.settings.all()
        if overrides:
            for k, v in overrides.items():
                if v is None:
                    continue
                val = str(v)
                if k == "llm_api_key" and (val == "" or val.startswith("configured:")):
                    # 临时测试未重填 Key 时沿用已保存的真实 Key
                    continue
                s[k] = val

        provider = s.get("llm_provider", "deterministic")
        if provider == "openai_compatible":
            api_base = s.get("llm_api_base") or "https://api.openai.com/v1"
            api_key = (s.get("llm_api_key") or "").strip()
            api_format = (s.get("llm_api_format") or "openai").strip().lower()
            full_url = str(s.get("llm_full_url") or "").strip().lower() in ("1", "true", "yes", "on")
            model = s.get("llm_model") or ("claude-3-5-sonnet-latest" if api_format == "anthropic" else "gpt-4o-mini")
            temp = float(s.get("llm_temperature") or 0.3)
            max_tok = int(float(s.get("llm_max_tokens") or 4096))

            if not api_key and not is_local_api_base(api_base):
                raise LLMError(
                    "NO_API_KEY",
                    "已选择 AI 大模型总结但未填写 API Key。请在设置页填写你的官方或中转站 API Key，"
                    "或使用本机 Ollama（免 Key），或切换为「本地规则摘录」。",
                )
            if api_format == "anthropic":
                return AnthropicProvider(api_base, api_key, model, temperature=temp, max_tokens=max_tok, full_url=full_url)
            if api_format == "openai_responses":
                return OpenAIResponsesProvider(api_base, api_key, model, temperature=temp, max_tokens=max_tok, full_url=full_url)
            return OpenAICompatibleProvider(api_base, api_key, model, temperature=temp, max_tokens=max_tok, full_url=full_url)
        return DeterministicProvider()

    def provider(self) -> BaseProvider:
        return self.build_provider()

    def test_connection(self, overrides: dict[str, Any] | None = None) -> dict[str, Any]:
        """连通性测试（支持未保存的草稿参数），返回实际端点与响应耗时。"""
        opts = dict(overrides or {})
        if opts.get("llm_api_base") or opts.get("llm_api_key") or opts.get("llm_model"):
            opts.setdefault("llm_provider", "openai_compatible")
        prov = self.build_provider(opts)
        t0 = time.perf_counter()
        res = prov.complete_json(
            '只返回一个 JSON 对象：{"ok": true, "reply": "pong"}',
            '请连通性测试，返回 {"ok": true, "reply": "pong"}',
            timeout=25.0,
        )
        ms = int((time.perf_counter() - t0) * 1000)
        return {
            "ok": True,
            "provider": prov.name,
            "model": prov.model,
            "endpoint": getattr(prov, "endpoint", ""),
            "latency_ms": ms,
            "result": res,
        }

    def count_tokens_estimate(self, text: str) -> int:
        cjk = len(re.findall(r"[\u4e00-\u9fa5]", text))
        return int(cjk + (len(text) - cjk) * 0.3)
