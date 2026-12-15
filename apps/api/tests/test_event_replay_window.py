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


@pytest.mark.parametrize("latest", [True, False])
def test_session_edges_use_time_index(replay_db, latest):
    from app.events import latest_session_event_cursor

    db, ((selected, runs), (_, others)) = replay_db
    rows = [event_row(i, others[0] if i % 5 == 0 else runs[i % 2]) for i in range(5001)]
    insert_events(db, rows)
    driver = db.connection().connection.driver_connection
    # Abort if the lookup walks the full history. No timing-dependent assertions.
    driver.set_progress_handler(lambda: 1, 25000)
    try:
        if latest:
            assert latest_session_event_cursor(db, selected) == cursor(rows[-2])
        else:
            page = list_session_events(db, selected, through=cursor(rows[-2]), limit=100)
            assert [e.id for e in page] == [r["id"] for r in rows[:125] if r["task_run_id"] in runs]
    finally:
        driver.set_progress_handler(None, 0)


def test_latest_cursor_falls_back_across_foreign_burst_and_ties(replay_db):
    from app.events import latest_session_event_cursor

    db, ((selected, runs), (_, others)) = replay_db
    assert latest_session_event_cursor(db, selected) is None
    rows = [event_row(i, others[0] if i > 1 else runs[i], timestamp_index=0) for i in range(200)]
    insert_events(db, rows[::-1])
    assert latest_session_event_cursor(db, selected) == cursor(rows[1])


def test_peer_burst_does_not_resort_entire_session(replay_db):
    from app.events import latest_session_event_cursor

    db, ((selected, runs), (_, peers)) = replay_db
    rows = [event_row(i, runs[i % 2] if i < 19000 else peers[0]) for i in range(20000)]
    insert_events(db, rows)
    driver = db.connection().connection.driver_connection
    driver.set_progress_handler(lambda: 1, 110000)
    try:
        assert latest_session_event_cursor(db, selected) == cursor(rows[18999])
    finally:
        driver.set_progress_handler(None, 0)


def test_cold_session_outside_probe_keeps_tied_cursor(replay_db):
    from app.events import latest_session_event_cursor

    db, ((selected, runs), (_, peers)) = replay_db
    rows = [event_row(i, runs[i % 2] if i < 1500 else peers[0], max(i, 1499)) for i in range(20000)]
    insert_events(db, rows[::-1])
    assert latest_session_event_cursor(db, selected) == cursor(rows[1499])


@pytest.mark.parametrize("kind", ["diff", "review", "deployment", "preview"])
def test_task_artifact_lists_read_details_together_and_preserve_scope(replay_db, kind):
    from app.deployments import DeployService
    from app.diffs import list_task_run_diffs
    from app.models import Artifact, Deployment, Diff, Preview, Review
    from app.previews import PreviewService
    from app.reviews import list_task_run_reviews

    db, ((_, runs), (_, peers)) = replay_db
    readers = {"diff": list_task_run_diffs, "review": list_task_run_reviews,
               "preview": PreviewService().list_task_run_previews,
               "deployment": DeployService().list_task_run_deployments}
    for i in reversed(range(8)):
        db.add(Artifact(id=f"a{i}", task_run_id=peers[0] if i == 7 else runs[0],
                        artifact_type=kind, title=kind, status="ready", created_at=START))
    db.flush()
    # Missing a6 and repeated a0 must not add cards. Keep the original first detail.
    for i in [0, 1, 2, 3, 4, 5, 7, 8]:
        keys = dict(id=f"d{i}", artifact_id=f"a{i % 8}")
        details = {
            "diff": Diff(**keys, base_ref="a", head_ref="b", patch_text="test"),
            "review": Review(**keys, reviewed_diff_artifact_id="a1", adapter_type="scripted_mock",
                             status="passed", risk_level="low", summary="test"),
            "preview": Preview(**keys, port=4330, url="http://127.0.0.1:4330", command="vite",
                               health_status="stopped"),
            "deployment": Deployment(**keys, provider="mock", environment="test", status="ready"),
        }
        db.add(details[kind])
    db.commit()
    driver = db.connection().connection.driver_connection
    statements = []
    driver.set_trace_callback(statements.append)
    try:
        results = readers[kind](db, runs[0])
    finally:
        driver.set_trace_callback(None)
    assert [item.id for item in results] == [f"d{i}" for i in range(6)]
    assert len(statements) == 1


def test_idle_event_stream_releases_pool_connection(replay_db):
    import asyncio
    from app.routes.session_events import stream_session_events

    db, ((sid, _), _) = replay_db
    pool = db.get_bind().pool

    async def check():
        response = await stream_session_events(sid, after=None, last_event_id=None, stream=True, db=db)
        try:
            assert pool.checkedout() == 0
        finally:
            await response.body_iterator.aclose()

    asyncio.run(check())


def test_artifact_versions_use_constant_queries_and_keep_session_scope(replay_db):
    from app.artifact_workbench import list_session_artifact_workbench
    from app.models import Artifact, ArtifactVersion

    db, ((sid, runs), (_, others)) = replay_db
    for i in range(22):
        db.add(Artifact(id=f"a{i:02}", task_run_id=others[0] if i == 21 else runs[i % 2],
                        artifact_type="user_code_edit" if i == 20 else "review",
                        title="artifact", status="ready", created_at=START))
    db.flush()
    for i in range(1, 22):
        for v in [2, 1]:
            db.add(ArtifactVersion(artifact_id=f"a{i:02}", version=v, content_md=f"{i}/{v}",
                                   changed_files_json='["app.ts",3]' if v == 1 else "invalid"))
    db.commit()
    driver = db.connection().connection.driver_connection
    queries = []
    driver.set_trace_callback(queries.append)
    try:
        items = list_session_artifact_workbench(db, sid)
    finally:
        driver.set_trace_callback(None)
    assert [a.artifact_id for a in items] == [f"a{i:02}" for i in range(20)]
    assert items[0].versions == []
    for i, item in enumerate(items[1:], 1):
        assert [(v.content_md, v.changed_files) for v in item.versions] == [(f"{i}/1", ["app.ts"]), (f"{i}/2", [])]
    assert len(queries) <= 2
