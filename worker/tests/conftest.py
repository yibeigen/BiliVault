"""共享测试夹具：临时数据目录 + 独立 Context（已启动队列）。"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

WORKER_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(WORKER_ROOT))


@pytest.fixture
def ctx(tmp_path):
    import time
    from app.context import Context
    c = Context(tmp_path / "data")
    c.queue.start()
    yield c
    # 等待进行中的任务结束，避免后台线程访问已关闭的连接
    deadline = time.time() + 20
    while time.time() < deadline:
        busy = c.db.query_one(
            "SELECT COUNT(*) AS n FROM distillation_jobs "
            "WHERE status IN ('queued','running')")
        if not busy or busy["n"] == 0:
            break
        time.sleep(0.05)
    c.queue.stop()
    c.db.close()


@pytest.fixture
def raw_ctx(tmp_path):
    """未启动队列的 Context（用于恢复/重启测试）。"""
    from app.context import Context
    c = Context(tmp_path / "data")
    yield c
    c.close()


@pytest.fixture
def client(ctx):
    """进程内调用 API 的轻量客户端（不走真实 socket）。"""
    from app.api import ApiError, Request
    from app.routes import build_app
    app = build_app(ctx)

    class Client:
        def request(self, method: str, path: str, body=None, query=None):
            import json as _json
            import urllib.parse
            from urllib.parse import urlparse
            parsed = urlparse(path)
            q = {k: [v] for k, v in urllib.parse.parse_qsl(parsed.query)}
            if query:
                q.update({k: [str(v)] for k, v in query.items()})
            raw = b"" if body is None else (
                body if isinstance(body, bytes)
                else _json.dumps(body, ensure_ascii=False).encode())
            ctype = "application/json"
            if isinstance(body, bytes):
                import re as _re
                found = _re.search(rb"--(\S+)\r\n", body[:200])
                ctype = ("multipart/form-data; boundary=" + found.group(1).decode()) \
                    if found else "application/octet-stream"
            req = Request(method.upper(), parsed.path, q,
                          {"content-type": ctype}, raw)
            matched = app.router.match(method.upper(), parsed.path)
            assert matched, f"route not found: {method} {path}"
            fn, params = matched
            try:
                return fn(req, params)
            except ApiError as e:
                raise AssertionError(f"API {method} {path} -> {e.status} {e.code}: {e.message}")

        def get(self, path, **q):
            return self.request("GET", path, query=q)

        def post(self, path, body=None):
            return self.request("POST", path, body)

        def patch(self, path, body=None):
            return self.request("PATCH", path, body)

        def delete(self, path, **q):
            return self.request("DELETE", path, query=q)

    return Client()


@pytest.fixture
def sample_segments():
    return [
        {"sequence": 1, "start_ms": 0, "end_ms": 4200,
         "text": "今天讲 React 性能优化。核心是减少不必要的渲染。"},
        {"sequence": 2, "start_ms": 4200, "end_ms": 12000,
         "text": "React.memo 用于缓存组件，避免父组件更新时子组件重渲染。"},
        {"sequence": 3, "start_ms": 12000, "end_ms": 20000,
         "text": "useMemo 缓存计算结果，useCallback 缓存函数引用。"},
        {"sequence": 4, "start_ms": 20000, "end_ms": 30000,
         "text": "注意：滥用 memo 反而增加比较开销，应先用 Profiler 定位瓶颈。"},
    ]
