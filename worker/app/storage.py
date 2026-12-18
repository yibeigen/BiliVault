"""数据目录布局与路径管理（方案 §6.5 存储规范）。"""
from __future__ import annotations

import hashlib
import re
from pathlib import Path

from .config import resolve_data_dir

# 允许通过 /kd-file/<relpath> 静态访问的子目录（防止任意路径读取）
SERVABLE_SUBDIRS = ("media", "transcripts", "keyframes", "knowledge", "exports", "imports")


class Storage:
    """数据根目录管理。所有相对路径均相对数据根目录。"""

    def __init__(self, data_dir: str | Path | None = None) -> None:
        self.root = resolve_data_dir(data_dir)

    # ---------- 目录 ----------
    def ensure_dirs(self) -> None:
        for sub in (
            "database", "media/video", "media/audio", "media/thumbnails",
            "transcripts", "keyframes", "knowledge/summaries", "knowledge/deep-dives",
            "knowledge/learning-guides", "knowledge/transcripts", "knowledge/syntheses",
            "knowledge/creators",
            "cache", "logs", "backups", "exports", "imports",
        ):
            (self.root / sub).mkdir(parents=True, exist_ok=True)

    @property
    def db_path(self) -> Path:
        return self.root / "database" / "knowledge_distiller.sqlite"

    # ---------- 路径安全 ----------
    @staticmethod
    def safe_filename(name: str, max_len: int = 80) -> str:
        """把标题转成安全的文件名（保留中文）。"""
        name = re.sub(r'[\\/:*?"<>|\r\n\t]+', "_", name).strip(" ._")
        name = re.sub(r"\s+", "_", name)
        return (name[:max_len] or "untitled")

    def resolve_rel(self, relpath: str) -> Path | None:
        """解析相对路径并校验其在可服务白名单子目录内（防路径遍历与符号链接逃逸）。"""
        if not relpath or relpath.startswith(("/", "\\")) or "\x00" in relpath:
            return None
        norm = relpath.replace("\\", "/")
        parts = [p for p in norm.split("/") if p]
        if not parts or ".." in parts or parts[0] not in SERVABLE_SUBDIRS:
            return None
        subdir_root = (self.root / parts[0]).resolve()
        resolved = (self.root / "/".join(parts)).resolve()
        try:
            resolved.relative_to(subdir_root)
        except ValueError:
            return None
        return resolved

    # ---------- 文件 ----------
    def write_bytes(self, relpath: str, data: bytes) -> str:
        path = self.resolve_rel(relpath)
        if not path:
            raise ValueError(f"非法存储路径：{relpath}")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        return relpath.replace("\\", "/")

    def write_text(self, relpath: str, text: str) -> str:
        return self.write_bytes(relpath, text.encode("utf-8"))

    def read_text(self, relpath: str) -> str | None:
        path = self.resolve_rel(relpath)
        if path and path.is_file():
            return path.read_text(encoding="utf-8", errors="replace")
        return None

    def delete_rel(self, relpath: str) -> bool:
        path = self.resolve_rel(relpath)
        if path and path.is_file():
            path.unlink()
            return True
        return False

    @staticmethod
    def sha256_file(path: Path) -> str:
        h = hashlib.sha256()
        with open(path, "rb") as f:
            for chunk in iter(lambda: f.read(1 << 20), b""):
                h.update(chunk)
        return h.hexdigest()

    def disk_free_bytes(self) -> int | None:
        import shutil
        try:
            return shutil.disk_usage(self.root).free
        except OSError:
            return None
