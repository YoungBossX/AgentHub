"""Run python -m benchmarks.session_reads from apps/api. Uses only in-memory SQLite."""
import asyncio
import hashlib
import json
from datetime import datetime, timedelta
from statistics import median
from time import perf_counter_ns
from uuid import UUID

from sqlalchemy import insert
from sqlalchemy.pool import StaticPool
from sqlmodel import SQLModel, Session as DbSession, create_engine

from app.artifact_workbench import list_session_artifact_workbench
from app.events import format_session_cursor, latest_session_event_cursor, list_session_events
from app.message_history import message_page
from app.models import Agent, Artifact, ArtifactVersion, Message, Session, Task, TaskRun, TaskRunEvent, Workspace
from app.routes.session_events import stream_session_events

START = datetime(2026, 1, 1)


def setup(db):
    db.add(Workspace(id="w", name="demo", root_path="demo", repo_url="local://demo", default_branch="main"))
    db.add(Agent(id="a", name="demo", role="qa", adapter_type="scripted_mock", provider="scripted"))
    db.flush()
    db.add(Session(id="s", workspace_id="w", title="demo", bound_branch="main", worktree_path="demo"))
    db.flush()
    db.add(Task(id="t", session_id="s", title="demo", intent_type="test"))
    db.flush()
    db.add(TaskRun(id="r", task_id="t", agent_id="a", state="running", worktree_path="demo"))
    db.flush()
    for start in range(0, 50000, 5000):
        db.execute(insert(TaskRunEvent.__table__), [
            dict(id=str(UUID(int=i)), task_run_id="r", event_type="task.state", sequence=i,
                 created_at=START + timedelta(microseconds=i), payload_json="{}")
            for i in range(start + 1, start + 5001)])
    lineage = json.dumps({"schemaVersion": "message_regeneration_v1", "attachmentSourceMessageId": "m000"})
    for i in range(200):
        db.add(Artifact(id=str(i), task_run_id="r", artifact_type="review", title=str(i),
                        status="ready", created_at=START, updated_at=START))
        db.add(Message(id=f"m{i:03}", session_id="s", sender_type="user", content_md=str(i),
                       regeneration_json=lineage if i >= 120 else "{}", created_at=START))
    db.flush()
    for i in range(200):
        db.add(ArtifactVersion(id=f"v{i}", artifact_id=str(i), summary="demo", created_at=START))
    db.commit()


def measure(engine, read):
    def sample():
        with DbSession(engine) as db:
            return read(db)

    queries = []
    with engine.connect() as conn:
        driver = conn.connection.driver_connection
        driver.set_trace_callback(lambda sql: queries.append(sql.split()[0]))
        try:
            value = sample()
        finally:
            driver.set_trace_callback(None)
    digest = hashlib.sha256(json.dumps(value, sort_keys=True, default=str).encode()).hexdigest()[:16]
    times = []
    for _ in range(31):
        start = perf_counter_ns()
        result = sample()
        times.append((perf_counter_ns() - start) / 1e6)
        assert result == value
    return dict(sql=len(queries), median_ms=round(median(times), 4),
                p95_ms=round(sorted(times)[29], 4), digest=digest)


async def stream(db, cursor):
    response = await stream_session_events("s", after=cursor, last_event_id=None, stream=False, db=db)
    frames = [frame async for frame in response.body_iterator]
    assert len(frames) == 100
    return frames


if __name__ == "__main__":
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    SQLModel.metadata.create_all(engine)
    with DbSession(engine) as db:
        setup(db)
        cursor = format_session_cursor(db.get(TaskRunEvent, str(UUID(int=49900))))
        high = latest_session_event_cursor(db, "s")
    runner = asyncio.Runner()
    cases = {
        "high_water": lambda db: latest_session_event_cursor(db, "s"),
        "first_100": lambda db: [e.id for e in list_session_events(db, "s", through=high, limit=100)],
        "resume_100": lambda db: [e.id for e in list_session_events(
            db, "s", after=cursor, through=latest_session_event_cursor(db, "s"), limit=100)],
        "sse_100": lambda db: runner.run(stream(db, cursor)),
        "messages_80": lambda db: message_page(db, "s"),
        "artifacts_200": lambda db: [a.to_payload() for a in list_session_artifact_workbench(db, "s")],
    }
    for label, read in cases.items():
        print(label, measure(engine, read), flush=True)
    runner.close()
    engine.dispose()
