"""极简 HTTP 框架（标准库 http.server，含本地 Origin 校验与 Range 流式传输）。"""
from __future__ import annotations

import json
import mimetypes
import re
import traceback
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Callable

from .storage import Storage

ALLOWED_ORIGIN_RE = re.compile(
    r"^(https?://(127\.0\.0\.1|localhost)(:\d+)?|tauri://localhost|https?://tauri\.localhost)$",
    re.I,
)
STREAM_CHUNK_SIZE = 64 * 1024


class ApiError(Exception):
    def __init__(self, status: int, code: str, message: str) -> None:
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message


class Request:
    def __init__(self, method: str, path: str, query: dict[str, list[str]],
                 headers: dict[str, str], body: bytes) -> None:
        self.method = method
        self.path = path
        self.query = query
        self.headers = headers
        self.body = body
        self._json: dict[str, Any] | None = None
        self._form: dict[str, Any] | None = None

    def json(self) -> dict[str, Any]:
        if self._json is None:
            if not self.body:
                self._json = {}
            else:
                try:
                    self._json = json.loads(self.body.decode("utf-8"))
                except (ValueError, UnicodeDecodeError) as e:
                    raise ApiError(400, "BAD_JSON", f"请求体不是有效 JSON：{e}") from e
            if not isinstance(self._json, dict):
                raise ApiError(400, "BAD_JSON", "请求体必须是 JSON 对象")
        return self._json

    def q(self, name: str, default: str | None = None) -> str | None:
        vals = self.query.get(name)
        return vals[0] if vals else default

    def qi(self, name: str, default: int) -> int:
        try:
            return int(self.q(name) or default)
        except ValueError:
            return default

    def form(self) -> dict[str, Any]:
        """解析 multipart/form-data（仅支持单文件 + 文本字段）。"""
        if self._form is not None:
            return self._form
        ctype = self.headers.get("content-type", "")
        if "multipart/form-data" not in ctype:
            raise ApiError(400, "BAD_FORM", "需要 multipart/form-data")
        m = re.search(r'boundary="?([^";]+)"?', ctype)
        if not m:
            raise ApiError(400, "BAD_FORM", "缺少 boundary")
        boundary = ("--" + m.group(1)).encode()
        parts = self.body.split(boundary)
        fields: dict[str, Any] = {"files": []}
        for part in parts:
            if b"\r\n\r\n" not in part:
                continue
            head, data = part.split(b"\r\n\r\n", 1)
            if data.endswith(b"\r\n"):
                data = data[:-2]
            text = head.decode("utf-8", errors="replace")
            nm = re.search(r'name="([^"]*)"', text)
            if not nm:
                continue
            name = nm.group(1)
            fn = re.search(r'filename="([^"]*)"', text)
            if fn:
                fields["files"].append({"field": name, "filename": fn.group(1),
                                        "data": data})
            else:
                fields[name] = data.decode("utf-8", errors="replace")
        self._form = fields
        return fields


Handler = Callable[[Request, dict[str, str]], Any]


class Router:
    def __init__(self) -> None:
        self.routes: list[tuple[str, re.Pattern[str], Handler]] = []

    def add(self, method: str, pattern: str, handler: Handler) -> None:
        # /api/sources/{id} -> 命名分组
        regex = re.sub(r"\{(\w+)\}", r"(?P<\1>[^/]+)", pattern)
        self.routes.append((method.upper(), re.compile("^" + regex + "$"), handler))

    def match(self, method: str, path: str) -> tuple[Handler, dict[str, str]] | None:
        for m, rx, handler in self.routes:
            if m != method:
                continue
            found = rx.match(path)
            if found:
                return handler, {k: urllib.parse.unquote(v) for k, v in found.groupdict().items()}
        return None


class App:
    def __init__(self, storage: Storage, frontend_dist: Path | None = None) -> None:
        self.router = Router()
        self.storage = storage
        self.frontend_dist = frontend_dist

    def route(self, method: str, pattern: str):
        def deco(fn: Handler) -> Handler:
            self.router.add(method, pattern, fn)
            return fn
        return deco

    def make_handler(self):
        app = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"
            server_version = "KnowledgeDistiller/0.1"

            def log_message(self, fmt, *args):  # 不打印含 Key 的请求行
                pass

            # ---- CORS（仅允许本机端口与 Tauri 桌面壳，拒绝外部网页跨源调用） ----
            def _is_allowed_origin(self) -> tuple[bool, str | None]:
                origin = self.headers.get("Origin")
                if not origin:
                    # 浏览器跨站表单/无 Origin 变更探测拦截
                    if self.command in ("POST", "PUT", "PATCH", "DELETE"):
                        sfs = (self.headers.get("Sec-Fetch-Site") or "").lower()
                        if sfs == "cross-site":
                            return False, None
                    return True, None
                if ALLOWED_ORIGIN_RE.match(origin.strip()):
                    return True, origin.strip()
                return False, origin.strip()

            def _cors(self) -> None:
                ok, origin = self._is_allowed_origin()
                if ok and origin:
                    self.send_header("Access-Control-Allow-Origin", origin)
                    self.send_header("Vary", "Origin")
                self.send_header("Access-Control-Allow-Methods",
                                 "GET, POST, PUT, PATCH, DELETE, OPTIONS")
                self.send_header("Access-Control-Allow-Headers", "Content-Type")
                self.send_header("Access-Control-Max-Age", "86400")

            def _send(self, status: int, body: bytes, ctype: str,
                      extra: dict[str, str] | None = None) -> None:
                self.send_response(status)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "no-store")
                self.send_header("X-Content-Type-Options", "nosniff")
                self._cors()
                for k, v in (extra or {}).items():
                    self.send_header(k, v)
                self.end_headers()
                if self.command != "HEAD":
                    self.wfile.write(body)

            def _send_json(self, status: int, payload: Any) -> None:
                body = json.dumps(payload, ensure_ascii=False, default=str).encode("utf-8")
                self._send(status, body, "application/json; charset=utf-8")

            def _read_body(self) -> bytes:
                length = int(self.headers.get("content-length") or 0)
                if length <= 0:
                    return b""
                if length > 512 * 1024 * 1024:
                    raise ApiError(413, "TOO_LARGE", "请求体过大")
                buf = bytearray()
                remaining = length
                while remaining > 0:
                    chunk = self.rfile.read(min(remaining, 1 << 20))
                    if not chunk:
                        break
                    buf.extend(chunk)
                    remaining -= len(chunk)
                return bytes(buf)

            def _dispatch(self) -> None:
                parsed = urllib.parse.urlparse(self.path)
                path = parsed.path
                query = urllib.parse.parse_qs(parsed.query)
                try:
                    ok_origin, _ = self._is_allowed_origin()
                    if not ok_origin:
                        raise ApiError(403, "FORBIDDEN_ORIGIN", "拒绝来自外部站点的跨源请求")
                    # 静态文件：/kd-file/<relpath>
                    if path.startswith("/kd-file/"):
                        return self._serve_file(path[len("/kd-file/"):])
                    body = self._read_body() if self.command in ("POST", "PUT", "PATCH", "DELETE") else b""
                    headers = {k.lower(): v for k, v in self.headers.items()}
                    req = Request(self.command, path, query, headers, body)
                    matched = app.router.match(self.command, path)
                    if not matched:
                        # 非 API 路径尝试托管前端（SPA）
                        if not path.startswith("/api/") and self._serve_frontend(path):
                            return
                        raise ApiError(404, "NOT_FOUND", f"接口不存在：{self.command} {path}")
                    handler, params = matched
                    result = handler(req, params)
                    if isinstance(result, tuple) and len(result) == 2:
                        status, payload = result
                        self._send_json(status, payload)
                    else:
                        self._send_json(200, result)
                except ApiError as e:
                    self._send_json(e.status, {"error": e.code, "message": e.message})
                except BrokenPipeError:
                    pass
                except Exception as e:
                    traceback.print_exc()
                    self._send_json(500, {"error": "INTERNAL", "message": f"{type(e).__name__}: {e}"})

            def _serve_file(self, relpath: str) -> None:
                target = app.storage.resolve_rel(urllib.parse.unquote(relpath))
                if not target or not target.is_file():
                    return self._send_json(404, {"error": "NOT_FOUND", "message": "文件不存在"})
                ctype = mimetypes.guess_type(str(target))[0] or "application/octet-stream"
                size = target.stat().st_size
                range_hdr = self.headers.get("Range")
                start, end = 0, max(0, size - 1)
                status = 200
                if range_hdr and size > 0:
                    m = re.match(r"bytes=(\d*)-(\d*)", range_hdr.strip())
                    if not m:
                        return self._send(416, b"", ctype, {"Content-Range": f"bytes */{size}"})
                    s_str, e_str = m.group(1), m.group(2)
                    if s_str == "" and e_str != "":
                        suffix = int(e_str)
                        start = max(0, size - suffix)
                        end = size - 1
                    elif s_str != "":
                        start = int(s_str)
                        end = int(e_str) if e_str else size - 1
                    if start >= size or end < start:
                        return self._send(416, b"", ctype, {"Content-Range": f"bytes */{size}"})
                    end = min(end, size - 1)
                    status = 206

                content_len = (end - start + 1) if size > 0 else 0
                self.send_response(status)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(content_len))
                self.send_header("Accept-Ranges", "bytes")
                self.send_header("Cache-Control", "no-store")
                self.send_header("X-Content-Type-Options", "nosniff")
                if status == 206:
                    self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
                self._cors()
                self.end_headers()
                if self.command == "HEAD" or content_len == 0:
                    return
                with open(target, "rb") as f:
                    f.seek(start)
                    remaining = content_len
                    while remaining > 0:
                        chunk = f.read(min(remaining, STREAM_CHUNK_SIZE))
                        if not chunk:
                            break
                        self.wfile.write(chunk)
                        remaining -= len(chunk)

            def _serve_frontend(self, path: str) -> bool:
                """托管前端构建产物（dist/）。SPA 未命中路由回退到 index.html。"""
                root = app.frontend_dist
                if not root or not root.exists():
                    return False
                clean = path.lstrip("/")
                target = (root / clean).resolve() if clean else root / "index.html"
                try:
                    target.relative_to(root.resolve())
                except ValueError:
                    return False
                if target.is_dir() or not target.is_file():
                    if clean.startswith("assets/"):
                        return self._send_json(404, {"error": "NOT_FOUND", "message": "资源不存在"}) or True
                    target = root / "index.html"
                if not target.is_file():
                    return False
                ctype = mimetypes.guess_type(str(target))[0] or "application/octet-stream"
                self._send(200, target.read_bytes(), ctype)
                return True

            def do_OPTIONS(self):  # noqa: N802
                ok_origin, _ = self._is_allowed_origin()
                if not ok_origin:
                    self._send_json(403, {"error": "FORBIDDEN_ORIGIN", "message": "拒绝来自外部站点的预检请求"})
                    return
                self.send_response(204)
                self._cors()
                self.send_header("Content-Length", "0")
                self.end_headers()

            def do_GET(self):  # noqa: N802
                self._dispatch()

            def do_POST(self):  # noqa: N802
                self._dispatch()

            def do_PUT(self):  # noqa: N802
                self._dispatch()

            def do_PATCH(self):  # noqa: N802
                self._dispatch()

            def do_DELETE(self):  # noqa: N802
                self._dispatch()

        return Handler

    def serve(self, host: str, port: int) -> ThreadingHTTPServer:
        server = ThreadingHTTPServer((host, port), self.make_handler())
        server.daemon_threads = True
        return server
