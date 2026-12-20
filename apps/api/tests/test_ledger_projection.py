from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from threading import Barrier

from sqlalchemy import event, insert
from sqlmodel import Session as DbSession, SQLModel, select

from app.db_engine import create_runtime_engine
from app.ledger import active_agents_for_ledger, changed_files_for_ledger, refresh_session_ledger
from app.models import Agent, Artifact, Message, Session, SessionExecutionLedger, Task, TaskRun, Workspace


def seed_ledger_history(engine, size):
    timestamp = datetime(2026, 10, 1, tzinfo=timezone.utc)
    with engine.begin() as conn:
        conn.execute(insert(Workspace.__table__), [dict(id="workspace", name="Fixture", root_path=".", repo_url="local://fixture", default_branch="main", created_at=timestamp)])
        conn.execute(insert(Session.__table__), [
            dict(id=key, workspace_id="workspace", title=key, worktree_path=f"fixture/{key}", bound_branch="main",
                 created_at=timestamp, updated_at=timestamp)
            for key in ("main-session", "other-session")
        ])
        conn.execute(insert(Agent.__table__), [
            dict(id=key, role=key, name=key, adapter_type="codex", provider="local", created_at=timestamp)
            for key in ("frontend", "backend")
        ])
        conn.execute(insert(Message.__table__), [
            dict(id="goal-1", session_id="main-session", sender_type="user", content_md="old goal", created_at=timestamp),
            dict(id="goal-2", session_id="main-session", sender_type="user", content_md="new goal", created_at=timestamp),
            dict(id="goal-3", session_id="other-session", sender_type="user", content_md="foreign", created_at=timestamp),
        ])
        ids = [f"{index:07d}" for index in range(size)] + ["z-foreign"]
        conn.execute(insert(Task.__table__), [
            dict(id=key, session_id="other-session" if key == "z-foreign" else "main-session", title=key,
                 intent_type="frontend_change", priority=int(key) if key.isdigit() else 0,
                 assigned_agent_id="frontend" if index % 2 == 0 else "backend",
                 created_at=timestamp, updated_at=timestamp)
            for index, key in enumerate(ids)
        ])
        conn.execute(insert(TaskRun.__table__), [
            dict(id=key, task_id=key, agent_id="frontend", state="completed" if index == 0 or key == "z-foreign" else "failed",
                 metrics_json='{"adapterType":"claude_code"}' if index == 0 else '{}',
                 worktree_path="fixture", created_at=timestamp, updated_at=timestamp)
            for index, key in enumerate(ids)
        ])
        conn.execute(insert(Artifact.__table__), [
            dict(id=key, task_run_id=run, artifact_type="diff", title=key, status="ready",
                 created_at=timestamp, updated_at=timestamp)
            for key, run in (("diff-1", ids[0]), ("diff-2", ids[-2]), ("foreign-diff", ids[-1]))
        ])


def test_concurrent_first_refresh_keeps_one_session_ledger(tmp_path):
    engine = create_runtime_engine(f"sqlite:///{tmp_path / 'ledger.sqlite3'}")
    first_write = Barrier(2, timeout=10)

    def refresh():
        with DbSession(engine) as db:
            ledger = refresh_session_ledger(db, "main-session")
            return ledger.id, ledger.current_goal

    try:
        SQLModel.metadata.create_all(engine)
        seed_ledger_history(engine, size=3)

        @event.listens_for(engine, "before_cursor_execute")
        def overlap(conn, cursor, statement, parameters, context, executemany):
            if statement.startswith("INSERT INTO sessionexecutionledger "):
                first_write.wait()

        with ThreadPoolExecutor(max_workers=2) as pool:
            futures = [pool.submit(refresh) for _ in range(2)]
            results = [future.result() for future in futures]
        with DbSession(engine) as db:
            row = db.exec(select(SessionExecutionLedger)).one()
            assert row.session_id == "main-session"
            assert results == [(row.id, "new goal")] * 2
    finally:
        engine.dispose()


def test_ledger_selects_equivalent_session_evidence_without_hydrating_history():
    engine = create_runtime_engine("sqlite://")
    try:
        SQLModel.metadata.create_all(engine)
        seed_ledger_history(engine, size=300)
        with DbSession(engine) as db:
            hydrated = []
            event.listen(db, "loaded_as_persistent", lambda _, model: hydrated.append(type(model)))
            ledger = refresh_session_ledger(db, "main-session")
            assert ledger.current_goal == "new goal"
            assert active_agents_for_ledger(ledger) == ["frontend", "backend"]
            assert ledger.latest_task_id == ledger.latest_task_run_id == "0000299"
            assert ledger.latest_diff_artifact_id == "diff-2"
            assert changed_files_for_ledger(ledger) == []
            assert ledger.last_successful_adapter == "claude_code"
            assert sum(model in (Task, TaskRun) for model in hydrated) <= 1
    finally:
        engine.dispose()
