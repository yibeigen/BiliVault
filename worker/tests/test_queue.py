"""任务队列测试：持久化、取消、重试、重启恢复、并发隔离。"""
from __future__ import annotations

import threading
import time

import pytest

from app.db import Database
from app.repo import Repo
from app.taskqueue import TaskQueue


def _wait_status(ctx, jid, target, timeout=10.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        row = ctx.repo.get_job(jid)
        if row and row["status"] in (target if isinstance(target, (list, tuple, set)) else [target]):
            return row
        time.sleep(0.02)
    row = ctx.repo.get_job(jid)
    raise AssertionError(f"任务未到达 {target}，当前 {row['status'] if row else None}"
                         f" 错误 {row['error_message'] if row else ''}")


def test_job_completes_and_records_stage(ctx, sample_segments):
    sid = ctx.repo.create_source({"title": "t", "platform": "local"})
    ctx.repo.replace_segments(sid, sample_segments)
    jid = ctx.enqueue_distill_single(sid, ["summary"])
    row = _wait_status(ctx, jid, "completed")
    assert row["started_at"] and row["completed_at"]
    assert ctx.repo.list_documents(source_id=sid, document_type="summary")


def test_job_failure_records_real_reason(ctx):
    # 未解析的内容 -> NOT_PARSED
    sid = ctx.repo.create_source({"title": "空", "platform": "web"})
    jid = ctx.enqueue_distill_single(sid, ["summary"])
    row = _wait_status(ctx, jid, "failed")
    assert "NOT_PARSED" in row["error_message"]


def test_retry_failed_job_succeeds_after_fix(ctx, sample_segments):
    sid = ctx.repo.create_source({"title": "t", "platform": "local"})
    jid = ctx.enqueue_distill_single(sid, ["summary"])
    _wait_status(ctx, jid, "failed")
    # 补齐内容后重试
    ctx.repo.replace_segments(sid, sample_segments)
    assert ctx.queue.retry(jid) is True
    row = _wait_status(ctx, jid, "completed")
    assert row["error_message"] is None


def test_cancel_queued_job(ctx):
    sid = ctx.repo.create_source({"title": "t", "platform": "local"})
    jid = ctx.repo.create_job(mode="single", job_type="parse", input_source_ids=[sid])
    # 未入队即取消
    assert ctx.queue.cancel(jid) is True
    assert ctx.repo.get_job(jid)["status"] == "cancelled"


def test_cancel_running_job_is_cooperative(ctx):
    started = threading.Event()
    finished = threading.Event()
    jid_holder = {}

    def slow_handler(job_id, on_stage, ev):
        started.set()
        for _ in range(500):
            if ev.is_set():
                from app.taskqueue import Cancelled
                raise Cancelled()
            time.sleep(0.01)
        finished.set()

    ctx.queue.register("slow_test", slow_handler)
    jid = ctx.repo.create_job(mode="single", job_type="slow_test", input_source_ids=["x"])
    jid_holder["jid"] = jid
    ctx.queue.enqueue(jid)
    assert started.wait(5), "任务未开始"
    assert ctx.queue.cancel(jid) is True
    row = _wait_status(ctx, jid, "cancelled")
    assert row["progress_note"] in ("已取消", "正在取消…")
    assert not finished.is_set()


def test_restart_recovers_running_jobs(tmp_path, sample_segments):
    """模拟应用崩溃：running 任务重启后回到 queued 并被重新执行。"""
    from app.context import Context
    data = tmp_path / "d"
    c1 = Context(data)
    c1.queue.start()
    sid = c1.repo.create_source({"title": "t", "platform": "local"})
    c1.repo.replace_segments(sid, sample_segments)
    jid = c1.repo.create_job(mode="single", job_type="distill_single",
                             input_source_ids=[sid], selected_outputs=["summary"])
    c1.repo.update_job(jid, {"status": "running", "stage": "model"})
    c1.queue.stop()
    c1.db.close()

    # 重新打开：应把 running 恢复为 queued 并处理
    c2 = Context(data)
    c2.queue.start()
    try:
        row = _wait_status(c2, jid, "completed", timeout=15)
        assert row["status"] == "completed"
    finally:
        c2.close()


def test_multiple_jobs_do_not_corrupt_data(ctx, sample_segments):
    ids = []
    for i in range(4):
        sid = ctx.repo.create_source({"title": f"源{i}", "platform": "local"})
        ctx.repo.replace_segments(sid, [
            {"sequence": j + 1, "start_ms": j * 1000, "end_ms": j * 1000 + 900,
             "text": f"这是第{i}个来源的第{j}段内容，用于验证多任务隔离。"}
            for j in range(5)])
        ids.append(sid)
    jids = [ctx.enqueue_distill_single(sid, ["summary"]) for sid in ids]
    for jid in jids:
        _wait_status(ctx, jid, "completed")
    for i, sid in enumerate(ids):
        docs = ctx.repo.list_documents(source_id=sid, document_type="summary")
        assert len(docs) == 1
        md = ctx.storage.read_text(docs[0]["markdown_relpath"])
        assert f"第{i}个来源" in md
        # 不能串到别的来源
        for other in range(4):
            if other != i:
                assert f"第{other}个来源" not in md


def test_recover_running_count(ctx):
    jid = ctx.repo.create_job(mode="single", job_type="parse", input_source_ids=["a"])
    ctx.repo.update_job(jid, {"status": "running"})
    assert ctx.db.recover_running_jobs() == 1


def test_queue_survives_handler_exception(ctx):
    def boom(job_id, on_stage, ev):
        raise RuntimeError("handler exploded")

    ctx.queue.register("boom_test", boom)
    jid = ctx.repo.create_job(mode="single", job_type="boom_test", input_source_ids=["x"])
    ctx.queue.enqueue(jid)
    row = _wait_status(ctx, jid, "failed")
    assert "handler exploded" in row["error_message"]
    # worker 仍然存活
    sid = ctx.repo.create_source({"title": "t", "platform": "local"})
    ctx.repo.replace_segments(sid, [{"sequence": 1, "start_ms": 0, "end_ms": 100,
                                     "text": "存活测试内容足够长。"}])
    jid2 = ctx.enqueue_distill_single(sid, ["summary"])
    _wait_status(ctx, jid2, "completed")


def test_unregistered_job_type_fails_clearly(ctx):
    jid = ctx.repo.create_job(mode="single", job_type="unknown_type", input_source_ids=["x"])
    ctx.queue.enqueue(jid)
    row = _wait_status(ctx, jid, "failed")
    assert "未注册" in row["error_message"]
