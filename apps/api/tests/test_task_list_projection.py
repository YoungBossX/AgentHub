from datetime import datetime, timezone
import json

import pytest
from fastapi import HTTPException
from sqlalchemy import event
from sqlmodel import Session as DbSession, SQLModel

from app.db_engine import create_runtime_engine
from app.models import (
    Agent, Artifact, PreviewDeployJob, Session, SessionQueueEntry, TargetLock,
    Task, TaskRun, TaskRunEvent, Workspace,
)
from app.repositories import get_session, list_session_tasks
from app.routes.task_runs import read_session_tasks, task_response


def seed_task_list(engine, size):
    stamp = datetime(2026, 12, 1, tzinfo=timezone.utc)
    with DbSession(engine) as db:
        db.add(Workspace(id="ws", name="fixture", repo_url="local", root_path=".", default_branch="main"))
        db.add(Agent(id="a", role="frontend", name="Agent", provider="local", adapter_type="codex"))
        db.flush()
        for sid in ("main", "noise", "empty"):
            db.add(Session(id=sid, workspace_id="ws", title=sid, worktree_path=sid, bound_branch=sid))
        db.flush()
        for n in reversed(range(size + 1)):
            sid = "noise" if n == size else "main"
            key = f"{sid}-{n:04}"
            state = "waiting_approval" if n % 4 == 0 else "completed"
            db.add(Task(id=key, session_id=sid, title=key, intent_type="frontend_change",
                        status=state, priority=n % 2, created_at=stamp,
                        assigned_agent_id="a" if n % 3 else None,
                        depends_on_task_ids='["main-0001"]' if sid == "main" and n > 1 else "[]"))
            db.flush()
            for i, status in ((2, state), (1, "interrupted"), (0, "failed")):
                rid = f"{key}-{i}"
                db.add(TaskRun(id=rid, task_id=key, agent_id="a", state=status, created_at=stamp,
                               worktree_path=sid, error_code="FAILED" if i == 0 else None,
                               metrics_json='{"adapterType":"scripted_mock","skillBinding":"private"}' if i else "{}"))
            db.flush()
            rid = f"{key}-2"
            db.add(SessionQueueEntry(session_id=sid, task_id=key, task_run_id=rid, position=n, state="blocked"))
            for suffix in ("z", "a"):
                db.add(PreviewDeployJob(id=f"{rid}-{suffix}", session_id=sid, source_task_run_id=rid,
                                        job_type="preview", created_at=stamp))
            db.add(TargetLock(lock_key=key, session_id=sid, task_run_id=rid, target_id="demo-frontend"))
            if n % 4 == 0:
                for seq in (2, 1):
                    payload = dict(approvalType="command", riskLevel="high", requestedAction=key, reason=str(seq))
                    db.add(TaskRunEvent(task_run_id=rid, sequence=seq, event_type="approval.requested",
                                        payload_json="bad" if n == 4 and seq == 2 else json.dumps(payload)))
                db.add(TaskRunEvent(task_run_id=rid, sequence=3, event_type="other"))
                db.add(TaskRunEvent(task_run_id=f"{key}-1", sequence=1,
                                    event_type="approval.requested", payload_json=json.dumps(payload)))
        for key, source in (("main-0002", "main-0001-2"), (f"noise-{size:04}", f"noise-{size:04}-2")):
            db.add(Artifact(task_run_id=source, title=key, artifact_type="conflict", status="blocked",
                            meta_json=json.dumps({"joinTaskId": key, "reason": key})))
        db.commit()


def individual_reads(session_id, db):
    assert get_session(db, session_id) is not None
    return [task_response(db, task) for task in list_session_tasks(db, session_id)]


def test_task_list_matches_single_reads_and_batches_sql():
    engine = create_runtime_engine("sqlite://")
    try:
        SQLModel.metadata.create_all(engine)
        seed_task_list(engine, 20)
        with DbSession(engine) as db:
            db.add(Task(id="unstarted", session_id="main", title="draft", intent_type="plan", priority=2))
            db.get(TaskRun, "main-0000-0").metrics_json = "malformed"
            db.get(TaskRun, "main-0002-2").state = "waiting_approval"
            db.get(PreviewDeployJob, "main-0000-2-a").evidence_json = "malformed"
            db.add(Artifact(task_run_id="main-0001-2", title="bad", artifact_type="integration",
                            status="ready", meta_json='{"joinTaskId":[]}'))
            db.add(TargetLock(lock_key="later", session_id="main", task_run_id="main-0000-2",
                              target_id="demo-backend"))
            db.commit()
            assert read_session_tasks("empty", db) == []
            with pytest.raises(HTTPException) as missing:
                read_session_tasks("missing", db)
            assert missing.value.status_code == 404
            expected = individual_reads("main", db)
        statements = []
        with DbSession(engine) as db:
            event.listen(db.connection(), "before_cursor_execute", lambda *args: statements.append(args[2]))
            actual = read_session_tasks("main", db)
        assert actual == expected
        assert len(actual) == 21 and actual[-1].task_runs == []
        assert [task.id for task in actual[:3]] == ["main-0000", "main-0002", "main-0004"]
        failed, interrupted, waiting = actual[0].task_runs
        assert failed.error_code == "FAILED" and failed.adapter_type == "codex"
        assert failed.metrics_json == {} and waiting.preview_deploy_jobs[0]["evidence"] == {}
        assert interrupted.state == "interrupted" and interrupted.approval_request is None
        assert failed.session_queue is None and failed.target_lock is None
        assert waiting.session_queue["state"] == "blocked" and waiting.target_lock["lockKey"] == "main-0000"
        assert waiting.approval_request.reason == "2" and waiting.adapter_type == "scripted_mock"
        assert "skillBinding" not in waiting.metrics_json
        assert [job["jobId"][-1] for job in waiting.preview_deploy_jobs] == ["a", "z"]
        assert actual[1].integration_artifacts[0]["reason"] == "main-0002"
        assert actual[1].task_runs[-1].approval_request is None
        assert actual[2].task_runs[-1].approval_request is None
        assert len(statements) <= 12
    finally:
        engine.dispose()
