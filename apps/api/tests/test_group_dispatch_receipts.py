"""Durable local dispatcher handoff on isolated SQLite and Git fixtures."""
import asyncio
import json
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta

import pytest
from sqlalchemy import event
from sqlmodel import Session as DbSession, select

from app import run_engine
from app.db_engine import create_runtime_engine
from app.group_execution import enqueue_ready_group_tasks
from app.models import Artifact, TaskRun, TaskRunEvent, utc_now
from app.run_engine import BoundedRunDispatcher, _execute_dispatch_claim
from app.task_runs import interrupt_task_run, release_task_run_claim, retry_task_run
from test_group_auto_execution import group, runtime  # noqa: F401


def claim(db):
    dispatcher = BoundedRunDispatcher(dispatcher_id="dispatcher:restart")
    return dispatcher._claim_ready_task_runs(db, excluded_task_run_ids=set())[0]


def expire(db, rid):
    run = db.get(TaskRun, rid)
    run.lease_expires_at = utc_now() - timedelta(minutes=15)
    db.add(run)
    db.commit()


def receipts(db, rid):
    return db.exec(select(TaskRunEvent).where(
        TaskRunEvent.task_run_id == rid, TaskRunEvent.event_type == "run.dispatch_received",
    )).all()


@pytest.mark.parametrize("phase", ["queued", "dispatched"])
def test_reopen_database_resumes_only_undelivered_group_work(runtime, phase):
    db, source = runtime
    task = group(db)[0]
    rid, = enqueue_ready_group_tasks(db)
    old = claim(db) if phase == "dispatched" else None
    expire(db, rid)
    engine = create_runtime_engine(str(db.get_bind().url))
    try:
        with DbSession(engine) as restarted:
            if old:
                assert not asyncio.run(_execute_dispatch_claim(engine, old))
            dispatched = asyncio.run(BoundedRunDispatcher().run_until_idle(restarted))
            assert len(dispatched) == 2 and dispatched[0] == rid
            assert all(restarted.get(TaskRun, run).state == "completed" for run in dispatched)
            item, = receipts(restarted, rid)
            payload = json.loads(item.payload_json)
            assert (payload["sessionId"], payload["groupId"], payload["taskId"]) == (
                task.session_id, task.created_by_message_id, task.id,
            )
            assert b"Automatic Group" in (source / "App.tsx").read_bytes()
            if old:
                assert payload["dispatchId"] != old.worker_id
                assert not asyncio.run(_execute_dispatch_claim(engine, old))
            assert asyncio.run(BoundedRunDispatcher().run_until_idle(restarted)) == []
            assert len(restarted.exec(select(TaskRun)).all()) == 2
            assert len(restarted.exec(select(Artifact).where(
                Artifact.task_run_id == dispatched[1], Artifact.artifact_type == "review",
            )).all()) == 1
    finally:
        engine.dispose()


def test_duplicate_delivery_has_one_winner_and_lost_receipt_owner_requires_retry(runtime, monkeypatch):
    db, _ = runtime
    group(db)
    rid, = enqueue_ready_group_tasks(db)
    delivery = claim(db)
    started = []

    async def before_launch(worker_db, run_id, adapter, *, worker_id):
        started.append(worker_id)
        return True  # Simulate an abrupt worker exit after receipt but before completion.

    monkeypatch.setattr(run_engine, "execute_task_run_background", before_launch)
    engine = db.get_bind()
    with ThreadPoolExecutor(max_workers=2) as pool:
        outcomes = list(pool.map(lambda _: asyncio.run(_execute_dispatch_claim(engine, delivery)), range(2)))
    assert sorted(outcomes) == [False, True]
    assert len(started) == len(receipts(db, rid)) == 1
    assert not release_task_run_claim(db, rid, worker_id=delivery.worker_id, reason="late release")
    db.expire_all()
    assert db.get(TaskRun, rid).runner_id == started[0]
    expire(db, rid)
    with DbSession(engine) as restarted:
        assert asyncio.run(BoundedRunDispatcher().run_until_idle(restarted)) == []
        assert restarted.get(TaskRun, rid).error_code == "TASK_RUN_STALE"
        assert len(started) == 1


def test_cancel_and_retry_do_not_accept_previous_delivery(runtime):
    db, source = runtime
    group(db)
    rid, = enqueue_ready_group_tasks(db)
    old = claim(db)
    interrupt_task_run(db, rid)
    new_id = retry_task_run(db, rid).id
    assert not asyncio.run(_execute_dispatch_claim(db.get_bind(), old))
    assert receipts(db, rid) == []
    assert b"Automatic Group" not in (source / "App.tsx").read_bytes()
    assert asyncio.run(BoundedRunDispatcher().run_until_idle(db))[0] == new_id
    assert db.get(TaskRun, rid).state == "interrupted"
    assert len(receipts(db, new_id)) == 1


def test_receipt_rollback_leaves_original_dispatch_deliverable(runtime):
    db, source = runtime
    group(db)
    rid, = enqueue_ready_group_tasks(db)
    delivery = claim(db)
    engine = db.get_bind()

    def reject(conn, cursor, statement, parameters, context, executemany):
        if statement.lower().startswith("insert into taskrunevent ") and "run.dispatch_received" in parameters:
            raise RuntimeError("receipt failure")

    event.listen(engine, "before_cursor_execute", reject)
    try:
        with pytest.raises(RuntimeError, match="receipt failure"):
            asyncio.run(_execute_dispatch_claim(engine, delivery))
    finally:
        event.remove(engine, "before_cursor_execute", reject)
    with DbSession(engine) as observer:
        assert observer.get(TaskRun, rid).runner_id == delivery.worker_id
        assert receipts(observer, rid) == []
    assert b"Automatic Group" not in (source / "App.tsx").read_bytes()
    assert asyncio.run(_execute_dispatch_claim(engine, delivery))
    assert len(receipts(db, rid)) == 1


def test_stale_scan_cannot_overwrite_concurrent_group_interrupt(runtime, monkeypatch):
    from app import task_runs

    db, _ = runtime
    group(db)
    rid, = enqueue_ready_group_tasks(db)
    delivery = claim(db)
    assert task_runs.receive_group_dispatch(db, rid, delivery.worker_id, delivery.adapter_type)
    expire(db, rid)
    original = task_runs.stale_task_runs

    def scan(*args, **kwargs):
        candidates = original(*args, **kwargs)
        assert [candidate.id for candidate in candidates] == [rid]
        with DbSession(db.get_bind()) as control:
            interrupt_task_run(control, rid)
        return candidates

    monkeypatch.setattr(task_runs, "stale_task_runs", scan)
    recovered = run_engine.RunWorker().recover_stale_runs(db)
    assert recovered["staleRunIds"] == []
    with DbSession(db.get_bind()) as observer:
        assert observer.get(TaskRun, rid).state == "interrupted"


@pytest.mark.parametrize("mode", ["direct", "manual"])
def test_manual_or_direct_cancel_before_delivery_never_starts(runtime, monkeypatch, mode):
    from app.task_runs import create_task_run

    db, _ = runtime
    mention = "@frontend" if mode == "direct" else "@frontend @qa"
    task = group(db, execution="manual", content=f"{mention} for demo app change button to Cancelled")[0]
    assert ("groupAssignment" in json.loads(task.plan_json)) == (mode == "manual")
    assert enqueue_ready_group_tasks(db) == []
    rid = create_task_run(db, task.id).id
    delivery = claim(db)
    interrupt_task_run(db, rid)

    async def forbidden(*args, **kwargs):
        pytest.fail("dispatcher re-entered a cancelled attempt")

    monkeypatch.setattr(run_engine, "execute_task_run_background", forbidden)
    assert not asyncio.run(_execute_dispatch_claim(db.get_bind(), delivery))
    assert db.get(TaskRun, rid).state == "interrupted"
    assert receipts(db, rid) == []


def test_refused_gate_requeues_with_new_dispatch_identity(runtime, monkeypatch):
    db, _ = runtime
    group(db)
    rid, = enqueue_ready_group_tasks(db)
    old = claim(db)
    gates = []

    async def gate(worker_db, run_id, adapter, *, worker_id):
        gates.append(worker_id)
        return len(gates) > 1

    monkeypatch.setattr(run_engine, "execute_task_run_background", gate)
    assert not asyncio.run(_execute_dispatch_claim(db.get_bind(), old))
    successor = claim(db)
    assert successor.worker_id != old.worker_id
    assert not asyncio.run(_execute_dispatch_claim(db.get_bind(), old))
    assert asyncio.run(_execute_dispatch_claim(db.get_bind(), successor))
    assert len(gates) == len(set(gates)) == len(receipts(db, rid)) == 2


def test_receiver_rechecks_expiry_after_reserving_database_writer(runtime, monkeypatch):
    from app import task_runs

    db, _ = runtime
    group(db)
    rid, = enqueue_ready_group_tasks(db)
    delivery = claim(db)
    engine = db.get_bind()
    before = utc_now()
    expiry = db.get(TaskRun, rid).lease_expires_at
    clock = [before]
    monkeypatch.setattr(task_runs, "utc_now", lambda: clock[0])

    def waited_for_writer(conn, cursor, statement, parameters, context, executemany):
        if statement.lower().startswith("update taskrun "):
            clock[0] = expiry + timedelta(seconds=1)

    event.listen(engine, "before_cursor_execute", waited_for_writer)
    try:
        with DbSession(engine) as worker:
            assert task_runs.receive_group_dispatch(worker, rid, delivery.worker_id, delivery.adapter_type) is None
    finally:
        event.remove(engine, "before_cursor_execute", waited_for_writer)
    assert clock[0] > expiry
    db.expire_all()
    assert db.get(TaskRun, rid).runner_id == delivery.worker_id
    assert receipts(db, rid) == []
