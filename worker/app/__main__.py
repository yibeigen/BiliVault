"""Worker 启动入口。

python -m app
python -m app --port 8765 --data-dir D:/KD
"""
from __future__ import annotations

import argparse
import json
import socket
import sys
from pathlib import Path

from .context import Context
from .routes import build_app


def find_free_port(host: str, start: int = 8765) -> int:
    for port in range(start, start + 50):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            try:
                s.bind((host, port))
                return port
            except OSError:
                continue
    raise RuntimeError("找不到可用端口")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Knowledge Distiller Worker")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=0, help="0 表示自动选择")
    parser.add_argument("--data-dir", default=None)
    parser.add_argument("--print-port", action="store_true",
                        help="启动后把实际端口写入 stdout 的 JSON 行（供 Tauri 读取）")
    args = parser.parse_args(argv)

    ctx = Context(args.data_dir)
    ctx.start()
    app = build_app(ctx)
    port = args.port or find_free_port(args.host)
    server = app.serve(args.host, port)
    info = {"event": "ready", "host": args.host, "port": port,
            "data_dir": str(ctx.storage.root)}
    print(json.dumps(info, ensure_ascii=False), flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.shutdown()
        ctx.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
