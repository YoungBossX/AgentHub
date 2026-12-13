"""Bounded reconnect work with SQLite's real indexes, not timing assertions."""

from datetime import datetime, timedelta
from uuid import UUID

import pytest
from sqlalchemy import insert
from sqlmodel import SQLModel, Session as DbSession, create_engine

from app.events import format_session_cursor, list_session_events
from app.models import Agent, Session, Task, TaskRun, TaskRunEvent, Workspace


START = datetime(2026, 1, 1)


@pytest.fixture
def replay_db(tmp_path):
    engine = create_engine(f"sqlite:///{(tmp_path / 'replay.sqlite3').as_posix()}")
    SQLModel.metadata.create_all(engine)
    try:
        with DbSession(engine, expire_on_commit=False) as db:
            workspace = Workspace(name="replay", root_path="fixture", repo_url="local://fixture", default_branch="main")
            agent = Agent(name="fixture", role="fixture", adapter_type="scripted_mock", provider="scripted")
            db.add_all([workspace, agent])
            db.flush()
            scopes = []
            for name in ("selected", "unrelated"):
                session = Session(workspace_id=workspace.id, title=name, bound_branch="main", worktree_path=name)
                db.add(session)
                db.flush()
                runs = []
                for index in range(2):
                    task = Task(session_id=session.id, title=f"{name}-{index}", intent_type="test")
                    db.add(task)
                    db.flush()
                    run = TaskRun(task_id=task.id, agent_id=agent.id, state="running", worktree_path=name)
                    db.add(run)
                    db.flush()
                    runs.append(run.id)
                scopes.append((session.id, runs))
            db.commit()
            yield db, scopes
    finally:
        engine.dispose()


def event_row(index, run_id, timestamp_index=None):
    return {
        "id": str(UUID(int=index + 1)),
        "task_run_id": run_id,
        "event_type": "task.state",
        "payload_json": "{}",
        "sequence": index + 1,
        "created_at": START + timedelta(microseconds=index if timestamp_index is None else timestamp_index),
    }


def cursor(row):
    return format_session_cursor(TaskRunEvent(**row))


def insert_events(db, rows):
    db.execute(insert(TaskRunEvent.__table__), rows)
    db.commit()


def test_recent_window_does_not_walk_a_long_session(replay_db):
    db, ((selected, runs), _) = replay_db
    for start in range(0, 50_000, 5_000):
        insert_events(db, [event_row(i, runs[i % 2]) for i in range(start, start + 5_000)])
    connection = db.connection().connection.driver_connection
    ticks = 0

    def count_steps():
        nonlocal ticks
        ticks += 1

    connection.set_progress_handler(count_steps, 100)
    try:
        events = list_session_events(
            db, selected, after=cursor(event_row(49_899, runs[1])),
            through=cursor(event_row(49_999, runs[1])), limit=100,
        )
    finally:
        connection.set_progress_handler(None, 0)
    assert [event.sequence for event in events] == list(range(49_901, 50_001))
    assert ticks < 150, f"read used at least {ticks * 100:,} SQLite VM instructions"


def test_sparse_prefix_does_not_lose_later_matching_events(replay_db):
    db, ((selected, runs), (_, others)) = replay_db
    rows = [event_row(i, runs[i % 2] if i in (0, 5, 550, 551, 650) else others[i % 2])
            for i in range(651)]
    insert_events(db, rows)
    assert [e.sequence for e in list_session_events(db, selected, after=cursor(rows[0]),
                                                    through=cursor(rows[551]), limit=3)] == [6, 551, 552]


def test_window_handles_ties_bounds_and_multiple_runs(replay_db):
    db, ((selected, runs), (_, others)) = replay_db
    rows = [event_row(i, others[0] if i == 2 else runs[i % 2], timestamp_index=0) for i in range(6)]
    insert_events(db, rows[::-1])
    after, through = cursor(rows[0]), cursor(rows[4])
    assert [e.id for e in list_session_events(db, selected, after=after, through=through, limit=2)] == [
        rows[1]["id"], rows[3]["id"]
    ]
    assert [e.id for e in list_session_events(db, selected, after=cursor(rows[3]), through=through, limit=10)] == [
        rows[4]["id"]
    ]
    assert list_session_events(db, selected, after=through, through=through, limit=10) == []
    assert list_session_events(db, selected, after=cursor(rows[5]), through=through, limit=10) == []
    with pytest.raises(ValueError, match="positive"):
        list_session_events(db, selected, after=through, through=through, limit=0)
