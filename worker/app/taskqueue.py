"""任务队列（方案 §6.4）：持久化、并发控制、暂停/恢复、取消、重试、重启恢复。"""
from __future__ import annotations

import queue
import threading
import traceback
from typing import Any, Callable

from .db import Database, now_iso
from .repo import Repo


class Cancelled(Exception):
    pass


class Paused(Exception):
    pass


def row_stage_after(job_id: str, repo: Repo) -> str:
    """保留 handler 自己写入的阶段（如批量任务的 partial），否则用 done。"""
    row = repo.get_job(job_id)
    stage = row["stage"] if row else None
    return stage if stage in ("partial", "done") else "done"


def row_note_after(job_id: str, repo: Repo) -> str:
    """批量任务会写入「成功 x/y」等明细，完成时不覆盖它。"""
    row = repo.get_job(job_id)
    note = row["progress_note"] if row else None
    if note and note not in ("开始执行",) and (
            note.startswith("成功 ") or note.startswith("完成 ")):
        return note
    return "已完成"


class TaskQueue:
    """单进程内的持久化任务队列。

    - 队列状态落库（distillation_jobs），重启后 recover_running_jobs 把 running 改回 queued；
    - 每个 job 在独立线程执行；并发由 concurrency 控制；
    - 原子抢占（claim_queued_job）确保高并发下同任务绝不重复执行；
    - 取消与暂停通过协作式 Event 中断（阶段间检查）。
    """

    def __init__(self, db: Database, repo: Repo, concurrency: int = 1) -> None:
        self.db = db
        self.repo = repo
        self.concurrency = max(1, concurrency)
        self._q: "queue.Queue[str]" = queue.Queue()
        self._cancel: dict[str, threading.Event] = {}
        self._pause: dict[str, threading.Event] = {}
        self._lock = threading.RLock()
        self._workers: list[threading.Thread] = []
        self._running = False
        self._recovered = 0
        self._handlers: dict[str, Callable[[str, Callable[[str, str], None], threading.Event],
                                           dict[str, Any]]] = {}

    # ---------- 注册 handler ----------
    def register(self, job_type: str, handler) -> None:
        self._handlers[job_type] = handler

    # ---------- 生命周期 ----------
    def start(self) -> None:
        if self._running:
            return
        self._running = True
        recovered = self.db.recover_running_jobs()
        self._recovered = recovered
        # 启动恢复：把 queued 的任务重新放回内存队列
        for row in self.db.query(
                "SELECT id FROM distillation_jobs WHERE status='queued' ORDER BY priority, created_at"):
            self.enqueue(row["id"])
        self._workers = []
        for i in range(self.concurrency):
            t = threading.Thread(target=self._worker_loop, name=f"kd-worker-{i}", daemon=True)
            t.start()
            self._workers.append(t)

    def stop(self) -> None:
        self._running = False
        with self._lock:
            for ev in self._cancel.values():
                ev.set()
        for _ in self._workers:
            self._q.put("__stop__")
        for t in self._workers:
            t.join(timeout=3.0)
        self._workers = []

    def recovered_count(self) -> int:
        return self._recovered

    # ---------- 入队 / 控制 ----------
    def enqueue(self, job_id: str) -> None:
        with self._lock:
            self._cancel[job_id] = threading.Event()
            self._pause[job_id] = threading.Event()
        self._q.put(job_id)

    def cancel(self, job_id: str) -> bool:
        with self._lock:
            row = self.repo.get_job(job_id)
            if not row:
                return False
            ev = self._cancel.setdefault(job_id, threading.Event())
            if row["status"] in ("queued", "paused"):
                ev.set()
                self.repo.update_job(job_id, {
                    "status": "cancelled", "completed_at": now_iso(), "progress_note": "已取消",
                })
                return True
            if row["status"] == "running":
                ev.set()
                self.repo.update_job(job_id, {"progress_note": "正在取消…"})
                return True
            return False

    def pause(self, job_id: str) -> bool:
        with self._lock:
            row = self.repo.get_job(job_id)
            if not row:
                return False
            if row["status"] == "queued":
                pev = self._pause.setdefault(job_id, threading.Event())
                pev.set()
                self.repo.update_job(job_id, {"status": "paused", "progress_note": "已暂停"})
                return True
            if row["status"] == "running":
                pev = self._pause.setdefault(job_id, threading.Event())
                pev.set()
                self.repo.update_job(job_id, {"progress_note": "正在暂停…"})
                return True
            return False

    def resume(self, job_id: str) -> bool:
        with self._lock:
            row = self.repo.get_job(job_id)
            if not row or row["status"] != "paused":
                return False
            self.repo.update_job(job_id, {
                "status": "queued", "progress_note": "已恢复排队", "error_message": None,
            })
            self.enqueue(job_id)
            return True

    def retry(self, job_id: str) -> bool:
        with self._lock:
            row = self.repo.get_job(job_id)
            if not row or row["status"] not in ("failed", "cancelled"):
                return False
            self.repo.update_job(job_id, {
                "status": "queued", "error_message": None, "stage": None,
                "progress_note": None, "started_at": None, "completed_at": None,
            })
            self.enqueue(job_id)
            return True

    def is_cancelled(self, job_id: str) -> bool:
        with self._lock:
            ev = self._cancel.get(job_id)
            return bool(ev and ev.is_set())

    # ---------- 执行 ----------
    def _worker_loop(self) -> None:
        while self._running:
            try:
                job_id = self._q.get(timeout=0.5)
            except queue.Empty:
                continue
            if job_id == "__stop__":
                break
            try:
                self._run_job(job_id)
            except Exception:  # 兜底：worker 不能死
                traceback.print_exc()

    def _run_job(self, job_id: str) -> None:
        with self._lock:
            ev = self._cancel.setdefault(job_id, threading.Event())
            pev = self._pause.setdefault(job_id, threading.Event())
            if ev.is_set():
                row = self.repo.get_job(job_id)
                if row and row["status"] == "queued":
                    self.repo.update_job(job_id, {"status": "cancelled", "completed_at": now_iso()})
                return
            if pev.is_set():
                return

        if not self.repo.claim_queued_job(job_id, now_iso()):
            return

        row = self.repo.get_job(job_id)
        if not row:
            return
        handler = self._handlers.get(row["job_type"])
        if not handler:
            self.repo.update_job(job_id, {
                "status": "failed", "error_message": f"未注册的任务类型：{row['job_type']}",
                "completed_at": now_iso()})
            return

        def on_stage(stage: str, note: str) -> None:
            if ev.is_set():
                raise Cancelled()
            if pev.is_set():
                raise Paused()
            self.repo.update_job(job_id, {"stage": stage, "progress_note": note})

        try:
            handler(job_id, on_stage, ev)
            if ev.is_set():
                self.repo.update_job(job_id, {"status": "cancelled", "completed_at": now_iso(),
                                              "progress_note": "已取消"})
            elif pev.is_set():
                self.repo.update_job(job_id, {"status": "paused", "progress_note": "已暂停"})
            else:
                self.repo.update_job(job_id, {"status": "completed", "completed_at": now_iso(),
                                              "stage": row_stage_after(job_id, self.repo),
                                              "progress_note": row_note_after(job_id, self.repo)})
        except Cancelled:
            self.repo.update_job(job_id, {"status": "cancelled", "completed_at": now_iso(),
                                          "progress_note": "已取消"})
        except Paused:
            self.repo.update_job(job_id, {"status": "paused", "progress_note": "已暂停"})
        except Exception as e:
            code = getattr(e, "code", type(e).__name__)
            msg = getattr(e, "message", str(e))
            self.repo.update_job(job_id, {
                "status": "failed", "completed_at": now_iso(),
                "error_message": f"{code}: {msg}", "progress_note": "失败"})
        finally:
            with self._lock:
                self._cancel.pop(job_id, None)
                self._pause.pop(job_id, None)
