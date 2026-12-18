"""统一 HTTP 客户端（httpx 同步，含 SSRF 防护与重定向校验）。"""
from __future__ import annotations

import ipaddress
import json
import socket
import urllib.parse
from typing import Any

import httpx

from ..config import USER_AGENT

DEFAULT_HEADERS = {
    "User-Agent": USER_AGENT,
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
}


class FetchError(Exception):
    def __init__(self, message: str, status_code: int | None = None) -> None:
        super().__init__(message)
        self.status_code = status_code


_FAKE_IP_NET = ipaddress.ip_network("198.18.0.0/15")


def _is_forbidden_ip(ip_str: str, *, allow_fake_ip: bool = False) -> bool:
    try:
        ip = ipaddress.ip_address(ip_str)
    except ValueError:
        return True
    if allow_fake_ip and ip.version == 4 and ip in _FAKE_IP_NET:
        return False
    return (
        ip.is_private
        or ip.is_loopback
        or ip.is_link_local
        or ip.is_multicast
        or ip.is_reserved
        or ip.is_unspecified
    )


def validate_public_url(url: str) -> str:
    """校验 URL 协议与目标地址，拦截内网/回环/元数据 SSRF 探测（兼容 TUN 代理 Fake-IP）。"""
    parsed = urllib.parse.urlparse((url or "").strip())
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise FetchError(f"不支持或无效的 URL：{url}")
    host = parsed.hostname.strip().lower()
    if host in ("localhost", "ip6-localhost", "metadata.google.internal") or host.endswith(".local"):
        raise FetchError(f"禁止访问本地或内网地址：{host}")
    try:
        ipaddress.ip_address(host)
    except ValueError:
        try:
            infos = socket.getaddrinfo(host, parsed.port or (443 if parsed.scheme == "https" else 80),
                                       type=socket.SOCK_STREAM)
        except socket.gaierror:
            return url
        for info in infos:
            addr = info[4][0]
            if _is_forbidden_ip(addr, allow_fake_ip=True):
                raise FetchError(f"禁止访问内网或受限 IP（{host} -> {addr}）")
    else:
        if _is_forbidden_ip(host, allow_fake_ip=False):
            raise FetchError(f"禁止访问内网或回环地址：{host}")
    return url


def _redirect_guard(response: httpx.Response) -> None:
    if response.is_redirect and "location" in response.headers:
        target = urllib.parse.urljoin(str(response.url), response.headers["location"])
        validate_public_url(target)


def fetch_text(url: str, *, headers: dict[str, str] | None = None,
               timeout: float = 30.0, max_bytes: int = 20 * 1024 * 1024) -> str:
    validate_public_url(url)
    merged = dict(DEFAULT_HEADERS)
    if headers:
        merged.update(headers)
    try:
        with httpx.Client(
            follow_redirects=True,
            timeout=timeout,
            trust_env=True,
            event_hooks={"response": [_redirect_guard]},
        ) as client:
            with client.stream("GET", url, headers=merged) as resp:
                if resp.status_code != 200:
                    raise FetchError(f"HTTP {resp.status_code}: {url}", resp.status_code)
                chunks: list[bytes] = []
                total = 0
                for chunk in resp.iter_bytes():
                    total += len(chunk)
                    if total > max_bytes:
                        raise FetchError(f"响应超过大小限制（{max_bytes} 字节）: {url}")
                    chunks.append(chunk)
                raw = b"".join(chunks)
                encoding = resp.encoding or "utf-8"
                try:
                    return raw.decode(encoding, errors="replace")
                except LookupError:
                    return raw.decode("utf-8", errors="replace")
    except FetchError:
        raise
    except httpx.HTTPError as e:
        raise FetchError(f"网络请求失败: {e}") from e


def fetch_json(url: str, *, headers: dict[str, str] | None = None,
               timeout: float = 30.0) -> Any:
    text = fetch_text(url, headers=headers, timeout=timeout, max_bytes=10 * 1024 * 1024)
    try:
        return json.loads(text)
    except json.JSONDecodeError as e:
        raise FetchError(f"响应不是有效 JSON（可能遇到风控或登录页）: {url}") from e


def fetch_bytes(url: str, *, headers: dict[str, str] | None = None,
                timeout: float = 60.0, max_bytes: int = 512 * 1024 * 1024,
                on_progress=None) -> bytes:
    validate_public_url(url)
    merged = dict(DEFAULT_HEADERS)
    if headers:
        merged.update(headers)
    try:
        with httpx.Client(
            follow_redirects=True,
            timeout=timeout,
            trust_env=True,
            event_hooks={"response": [_redirect_guard]},
        ) as client:
            with client.stream("GET", url, headers=merged) as resp:
                if resp.status_code != 200:
                    raise FetchError(f"HTTP {resp.status_code}: {url}", resp.status_code)
                chunks: list[bytes] = []
                total = 0
                for chunk in resp.iter_bytes():
                    total += len(chunk)
                    if total > max_bytes:
                        raise FetchError(f"下载超过大小限制: {url}")
                    chunks.append(chunk)
                    if on_progress:
                        on_progress(total)
                return b"".join(chunks)
    except FetchError:
        raise
    except httpx.HTTPError as e:
        raise FetchError(f"下载失败: {e}") from e
