from fixture_database import flush_fixture_rows
import json
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlmodel import SQLModel, Session as DbSession, select
from app.db_engine import create_runtime_engine as create_engine

from migration_fixtures import migrate_engine
from app.main import app, get_db
from app.models import (
    Agent, Artifact, ArtifactVersion, Deployment, Diff, MemorySnapshot, Message, MessageAttachment,
    Preview, PreviewDeployJob, Review, Session, SessionExecutionLedger,
    SessionQueueEntry, TargetLock, Task, TaskRun, TaskRunEvent, Workspace,
)
from app.repositories import next_session_title
from app.routes.sessions import organize_session
from app.schemas import SessionOrganizationRequest


@pytest.fixture
def organization(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'organization.sqlite3'}", connect_args={"check_same_thread": False, "timeout": 30})
    SQLModel.metadata.create_all(engine)
    with DbSession(engine) as db:
        workspace = Workspace(name="Organization", repo_url="local://demo", root_path="apps/demo", default_branch="main")
        other = Workspace(name="Other", repo_url="local://other", root_path="apps/demo", default_branch="main")
        now = datetime(2026, 10, 8, 0, 0)
        sessions = [Session(workspace_id=workspace.id, title=f"Session {index}", bound_branch="main", worktree_path=str(tmp_path / str(index)), created_at=now, updated_at=now, last_message_at=now+timedelta(minutes=index)) for index in range(3)]
        foreign = Session(workspace_id=other.id, title="Foreign", bound_branch="main", worktree_path=str(tmp_path / "other"))
        messages = [Message(session_id=session.id, sender_type="user", content_md=f"Key {index}", context_json=json.dumps({"lineage": index}), created_at=now+timedelta(minutes=index)) for index, session in enumerate(sessions)]
        db.add_all([workspace, other, *sessions, foreign, *messages]); flush_fixture_rows(db); db.commit()
        ids = {"workspace": workspace.id, "sessions": [s.id for s in sessions], "messages": [m.id for m in messages]}
    def provide():
        with DbSession(engine) as db: yield db
    app.dependency_overrides[get_db] = provide
    try: yield TestClient(app), engine, ids
    finally: app.dependency_overrides.clear(); engine.dispose()


def test_pins_and_archive_views_are_reversible_idempotent_and_preserve_identity(organization):
    client, engine, ids = organization; sid = ids["sessions"][0]
    with DbSession(engine) as db: before = db.get(Session, sid).model_dump()
    first = client.patch(f"/sessions/{sid}/organization", json={"pinned": True}).json()
    assert first["pinnedAt"] and first["archivedAt"] is None
    assert client.patch(f"/sessions/{sid}/organization", json={"pinned": True}).json()["pinnedAt"] == first["pinnedAt"]
    url = f"/workspaces/{ids['workspace']}/sessions"
    assert [s["id"] for s in client.get(url).json()] == [sid, ids["sessions"][2], ids["sessions"][1]]
    archive = client.patch(f"/sessions/{sid}/organization", json={"archived": True}).json()
    assert archive["archivedAt"] and archive["pinnedAt"] == first["pinnedAt"]
    assert client.patch(f"/sessions/{sid}/organization", json={"archived": True}).json()["archivedAt"] == archive["archivedAt"]
    assert sid not in [s["id"] for s in client.get(url).json()]
    assert [s["id"] for s in client.get(url+"?view=archived").json()] == [sid]
    assert len(client.get(url+"?view=all").json()) == 3
    assert client.get(url+"?view=wrong").status_code == 422
    with DbSession(engine) as db:
        assert next_session_title(db, ids["workspace"]) == "Session 4"
        after = db.get(Session, sid).model_dump()
        assert {k: v for k, v in after.items() if k not in {"pinned_at", "archived_at"}} == {k: v for k, v in before.items() if k not in {"pinned_at", "archived_at"}}
    restored = client.patch(f"/sessions/{sid}/organization", json={"archived": False}).json()
    assert restored["archivedAt"] is None and restored["pinnedAt"] == first["pinnedAt"]
    assert client.get(url).json()[0]["id"] == sid
    assert client.patch(f"/sessions/{sid}/organization", json={"pinned": False}).json()["pinnedAt"] is None


@pytest.mark.parametrize("body", [{}, {"pinned": None}, {"archived": None}, {"pinned": "true"}, {"archived": 1}, {"status": "archived"}, {"pinned": True, "worktreePath": "other"}])
def test_invalid_organization_request_changes_nothing(organization, body):
    client, engine, ids = organization; sid = ids["sessions"][0]
    with DbSession(engine) as db: before = db.get(Session, sid).model_dump()
    assert client.patch(f"/sessions/{sid}/organization", json=body).status_code == 422
    with DbSession(engine) as db: assert db.get(Session, sid).model_dump() == before


@pytest.mark.parametrize("body", [{}, {"pinned": None}, {"pinned": "false"}, {"pinned": 1}, {"pinned": True, "contentMd": "tamper"}])
def test_invalid_pin_request_preserves_message(organization, body):
    client, engine, ids = organization; sid, mid = ids["sessions"][0], ids["messages"][0]
    assert client.patch(f"/sessions/{sid}/messages/{mid}/pin", json=body).status_code == 422
    with DbSession(engine) as db: assert db.get(Message, mid).pinned_at is None


def test_key_message_pinning_preserves_content_order_context_and_session_times(organization):
    client, engine, ids = organization; sid, mid = ids["sessions"][0], ids["messages"][0]
    with DbSession(engine) as db:
        before = db.get(Message, mid).model_dump(); session_before = db.get(Session, sid).model_dump()
    url = f"/sessions/{sid}/messages/{mid}/pin"
    response = client.patch(url, json={"pinned": True})
    assert response.status_code == 200 and response.json()["pinnedAt"]
    assert client.patch(url, json={"pinned": True}).json()["pinnedAt"] == response.json()["pinnedAt"]
    assert client.get(f"/sessions/{sid}/messages").json()[0]["pinnedAt"] == response.json()["pinnedAt"]
    with DbSession(engine) as db:
        after = db.get(Message, mid).model_dump()
        assert {k: v for k, v in after.items() if k != "pinned_at"} == {k: v for k, v in before.items() if k != "pinned_at"}
        assert db.get(Session, sid).model_dump() == session_before
    assert client.patch(url, json={"pinned": False}).json()["pinnedAt"] is None


def test_missing_and_foreign_message_boundaries(organization):
    client, engine, ids = organization; sid, mid = ids["sessions"][0], ids["messages"][1]
    assert client.patch("/sessions/missing/organization", json={"pinned": True}).status_code == 404
    assert client.patch(f"/sessions/{sid}/messages/{mid}/pin", json={"pinned": True}).status_code == 404
    assert client.patch(f"/sessions/{sid}/messages/missing/pin", json={"pinned": True}).status_code == 404
    assert client.patch(f"/sessions/missing/messages/{mid}/pin", json={"pinned": True}).status_code == 404
    with DbSession(engine) as db: assert db.get(Message, mid).pinned_at is None


def test_concurrent_column_edits_merge_and_leave_running_task_unchanged(organization):
    client, engine, ids = organization; sid = ids["sessions"][0]
    with DbSession(engine) as db:
        agent = Agent(name="Live fixture", role="frontend", adapter_type="scripted_mock", provider="local")
        task = Task(session_id=sid, title="Live", intent_type="frontend_change", assigned_agent_id=agent.id, plan_json='{"targetId":"demo-frontend"}')
        run = TaskRun(task_id=task.id, agent_id=agent.id, state="streaming", worktree_path=db.get(Session, sid).worktree_path)
        db.add_all([agent, task, run])
        flush_fixture_rows(db)
        db.commit(); run_id = run.id; before = run.model_dump()
    def organize(field):
        with DbSession(engine) as db: return organize_session(sid, SessionOrganizationRequest(**{field: True}), db).id
    with ThreadPoolExecutor(max_workers=2) as pool: assert list(pool.map(organize, ["pinned", "archived"])) == [sid, sid]
    with DbSession(engine) as db:
        session = db.get(Session, sid)
        assert session.pinned_at and session.archived_at
        assert db.get(TaskRun, run_id).model_dump() == before
    assert client.get(f"/sessions/{sid}/messages").status_code == 200


def test_old_sqlite_upgrade_preserves_rows_and_is_idempotent(tmp_path):
    from migrations.baseline_v1 import frozen_metadata
    engine = create_engine(f"sqlite:///{tmp_path / 'legacy.sqlite3'}")
    with engine.begin() as conn:
        workspace_table = frozen_metadata().tables['workspace']
        workspace_table.create(conn)
        conn.execute(workspace_table.insert().values(id='ws', name='Legacy', root_path='apps/demo', repo_url='local://apps/demo', default_branch='main', created_at=datetime(2026, 1, 1)))
        conn.execute(text("CREATE TABLE session (id TEXT PRIMARY KEY, workspace_id TEXT NOT NULL, title TEXT NOT NULL, session_type TEXT NOT NULL, bound_branch TEXT NOT NULL, worktree_path TEXT NOT NULL, status TEXT NOT NULL, last_message_at DATETIME, created_at DATETIME NOT NULL, updated_at DATETIME NOT NULL)"))
        conn.execute(text("CREATE TABLE message (id TEXT PRIMARY KEY, session_id TEXT NOT NULL, sender_type TEXT NOT NULL, sender_id TEXT, content_md TEXT NOT NULL, message_kind TEXT NOT NULL, parent_message_id TEXT, stream_state TEXT NOT NULL, created_at DATETIME NOT NULL)"))
        conn.execute(text("INSERT INTO session VALUES ('s','ws','Legacy','demo','main','original-worktree','active',NULL,'2026-01-01','2026-01-01')"))
        conn.execute(text("INSERT INTO message VALUES ('m','s','user',NULL,'Original content','chat',NULL,'complete','2026-01-01')"))
    migrate_engine(engine); migrate_engine(engine)
    with DbSession(engine) as db:
        session, message = db.get(Session, "s"), db.get(Message, "m")
        assert session.title == "Legacy" and session.worktree_path == "original-worktree"
        assert session.pinned_at is None and session.archived_at is None
        assert message.content_md == "Original content" and message.pinned_at is None and message.context_json == "{}"
    engine.dispose()


def delete_request(client, ids, **changes):
    sid = ids["sessions"][0]
    session = client.get(f"/workspaces/{ids['workspace']}/sessions?view=all").json()
    target = next(item for item in session if item["id"] == sid)
    return dict({"workspaceId": ids["workspace"], "expectedTitle": target["title"],
                 "expectedUpdatedAt": target["updatedAt"], "confirm": True}, **changes)


def deletion_graph(engine, ids):
    sid, mid = ids["sessions"][0], ids["messages"][0]
    with DbSession(engine) as db:
        session = db.get(Session, sid)
        root = Path(session.worktree_path)
        root.mkdir()
        (root / "keep.txt").write_text("user file", encoding="utf-8")
        agent = Agent(name="Fixture", role="frontend", adapter_type="scripted_mock", provider="local")
        task = Task(session_id=sid, title="Demo", intent_type="frontend_change", status="completed",
                    created_by_message_id=mid, assigned_agent_id=agent.id)
        run = TaskRun(task_id=task.id, agent_id=agent.id, state="completed", worktree_path=str(root))
        artifact = Artifact(task_run_id=run.id, artifact_type="diff", title="Fixture", status="ready")
        version = ArtifactVersion(artifact_id=artifact.id, source_task_run_id=run.id)
        preview = Preview(artifact_id=artifact.id, port=5173, url="local", command="demo",
                          process_id=123, health_status="stopped")
        deployment = Deployment(artifact_id=artifact.id, provider="mock", environment="demo", status="completed")
        records = [
            task, run, artifact, version, preview, deployment,
            Message(session_id=sid, sender_type="agent", parent_message_id=mid, content_md="response"),
            MessageAttachment(session_id=sid, message_id=mid, filename="fixture.txt", kind="text",
                              media_type="text/plain", byte_size=1, sha256="a"*64, extraction_status="ok", payload=b"a"),
            ArtifactVersion(artifact_id=artifact.id, version=2, parent_version_id=version.id),
            Review(artifact_id=artifact.id, reviewed_diff_artifact_id=artifact.id, adapter_type="mock",
                   status="completed", risk_level="low", summary="ok"),
            Diff(artifact_id=artifact.id, base_ref="a", head_ref="b", patch_text="patch"),
            SessionExecutionLedger(session_id=sid, latest_task_id=task.id, latest_task_run_id=run.id,
                                   latest_diff_artifact_id=artifact.id, latest_preview_id=preview.id,
                                   latest_deployment_id=deployment.id),
            TaskRunEvent(task_run_id=run.id, event_type="done", sequence=1),
            SessionQueueEntry(session_id=sid, task_id=task.id, task_run_id=run.id, position=1, state="completed"),
            TargetLock(session_id=sid, task_run_id=run.id, target_id="demo", lock_key="demo", state="released"),
            PreviewDeployJob(session_id=sid, source_task_run_id=run.id, job_type="preview", state="completed"),
        ]
        db.add_all([agent, *records])
        flush_fixture_rows(db)
        keys = [(type(record), record.id) for record in records] + [(Message, mid), (Session, sid)]
        agent_id = agent.id
        db.commit()
        return root, keys, agent_id


def test_delete_archived_session_removes_only_its_owned_rows(organization):
    client, engine, ids = organization
    sid = ids["sessions"][0]
    root, keys, agent = deletion_graph(engine, ids)
    url = f"/sessions/{sid}"
    assert client.patch(url + "/organization", json={"archived": True, "pinned": True}).is_success
    body = delete_request(client, ids)
    assert client.request("DELETE", url, json=body).status_code == 204
    assert client.request("DELETE", url, json=body).status_code == 404
    assert client.get(url).status_code == 404
    assert len(client.get(f"/workspaces/{ids['workspace']}/sessions?view=all").json()) == 2
    with DbSession(engine) as db:
        assert all(db.get(model, key) is None for model, key in keys)
        assert db.get(Agent, agent) and db.get(Workspace, ids["workspace"])
        assert db.get(Message, ids["messages"][1]).content_md == "Key 1"
        assert len(db.exec(select(Session)).all()) == 3
        assert db.execute(text("PRAGMA foreign_key_check")).all() == []
    assert (root / "keep.txt").read_text(encoding="utf-8") == "user file"


def test_delete_rejects_stale_foreign_or_unconfirmed_requests(organization):
    client, engine, ids = organization
    url = "/sessions/" + ids["sessions"][0]
    assert client.delete(url).status_code == 422
    for patch, code in [({"confirm": False}, 400), ({"confirm": 1}, 422), ({"workspaceId": "other"}, 404),
                        ({"expectedTitle": "other"}, 409), ({"expectedUpdatedAt": "2024-01-01T12:00:00"}, 409),
                        ({"deleteFiles": True}, 422)]:
        assert client.request("DELETE", url, json=delete_request(client, ids, **patch)).status_code == code
    with DbSession(engine) as db:
        assert db.get(Message, ids["messages"][0]) is not None
    assert client.request("DELETE", url, json=delete_request(client, ids)).status_code == 204


@pytest.mark.parametrize("model,field,value", [
    (TaskRun, "state", "streaming"), (SessionQueueEntry, "state", "queued"), (TargetLock, "state", "held"),
    (PreviewDeployJob, "state", "running"), (Preview, "health_status", "healthy"),
    (Message, "stream_state", "streaming"), (Message, "regeneration_json", '{"state":"preparing"}'),
    (Artifact, "status", "unresolved"),
])
def test_delete_rejects_active_work(organization, model, field, value):
    client, engine, ids = organization
    _, keys, _ = deletion_graph(engine, ids)
    with DbSession(engine) as db:
        row = db.get(model, next(key for kind, key in keys if kind == model))
        setattr(row, field, value)
        if model is Artifact:
            row.artifact_type = "user_code_edit"
        db.commit()
    result = client.request("DELETE", "/sessions/" + ids["sessions"][0], json=delete_request(client, ids))
    assert result.status_code == 409
    with DbSession(engine) as db:
        assert all(db.get(kind, key) is not None for kind, key in keys)


def test_foreign_reference_rolls_back_all_deletion(organization):
    client, engine, ids = organization
    _, keys, _ = deletion_graph(engine, ids)
    with DbSession(engine) as db:
        db.get(Message, ids["messages"][1]).parent_message_id = ids["messages"][0]
        db.commit()
    result = client.request("DELETE", "/sessions/" + ids["sessions"][0], json=delete_request(client, ids))
    assert result.status_code == 409
    with DbSession(engine) as db:
        assert all(db.get(kind, key) is not None for kind, key in keys)
        assert db.get(Message, ids["messages"][1]).parent_message_id == ids["messages"][0]


@pytest.mark.parametrize("shared", [True, False])
def test_delete_only_removes_exclusive_session_snapshot(organization, shared):
    client, engine, ids = organization
    sid = ids["sessions"][0]
    with DbSession(engine) as db:
        snapshot = MemorySnapshot(workspace_id=ids["workspace"], agents_md_hash="a", claude_md_hash="b",
                                  project_memory_version="c", user_preference_version="d",
                                  target_registry_version="e", runtime_config_version="f",
                                  context_pack_hash="g", meta_json='{"reason":"session_create"}')
        db.add(snapshot)
        db.flush()
        snapshot_id = snapshot.id
        db.get(Session, sid).memory_snapshot_id = snapshot_id
        if shared:
            db.get(Session, ids["sessions"][1]).memory_snapshot_id = snapshot_id
        db.commit()
    result = client.request("DELETE", f"/sessions/{sid}", json=delete_request(client, ids))
    assert result.status_code == 204
    with DbSession(engine) as db:
        assert (db.get(MemorySnapshot, snapshot_id) is not None) == shared
