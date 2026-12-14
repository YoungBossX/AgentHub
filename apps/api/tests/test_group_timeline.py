"""Read-only, session-bound coordinator history over persisted facts."""
import json

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import event
from sqlmodel import Session as DbSession, select

from app.db_engine import create_runtime_engine
from app.events import append_task_run_event
from app.main import app, get_db
from app.models import Message, Session
from app.task_runs import (
    claim_task_run_for_worker, create_task_run, release_task_run_claim,
    retry_task_run, transition_task_run,
)
from test_group_auto_execution import group, runtime  # noqa: F401


@pytest.fixture
def client(runtime, monkeypatch):
    db, _ = runtime
    # Use a separate connection pool, like a restarted API, not the fixture identity map.
    reader = create_runtime_engine(str(db.get_bind().url))
    writes = []

    def observe(conn, cursor, statement, parameters, context, executemany):
        if statement.lstrip().split()[0].upper() in {"INSERT", "DELETE", "UPDATE", "REPLACE"}:
            writes.append(statement)

    def read_db():
        with DbSession(reader) as connection:
            yield connection

    event.listen(reader, "before_cursor_execute", observe)
    monkeypatch.setitem(app.dependency_overrides, get_db, read_db)
    browser = TestClient(app)
    try:
        yield browser
    finally:
        browser.close()
        reader.dispose()
    assert not writes


def endpoint(task):
    return f"/sessions/{task.session_id}/groups/{task.created_by_message_id}/timeline"


def test_replays_claims_and_release_without_raw_payload_or_side_effect(runtime, client):
    db, _ = runtime
    tasks = group(db)
    url = endpoint(tasks[0])
    initial = client.get(url)
    assert initial.status_code == 200, initial.text
    assert initial.json()["execution"] == "automatic"
    assert initial.json()["events"] == []
    assert [row["taskId"] for row in initial.json()["tasks"]] == [task.id for task in tasks]
    assert initial.json()["tasks"][0]["latestRunId"] is None

    run = create_task_run(db, tasks[0].id)
    run_id = run.id
    worker_id = "worker:synthetic-not-public"
    claim_task_run_for_worker(db, run_id, worker_id=worker_id)
    assert release_task_run_claim(db, run_id, worker_id=worker_id, reason="DO-NOT-ECHO")
    append_task_run_event(db, run_id, "task.heartbeat", '{"ignored":true}')
    response = client.get(url)
    assert client.get(url).json() == response.json()
    assert "DO-NOT-ECHO" not in response.text and worker_id not in response.text
    data = response.json()
    assert data["tasks"][0]["latestRunId"] == run_id
    assert data["tasks"][0]["latestRunState"] == "queued"
    assert data["tasks"][0]["attention"] is None
    assert [e["eventType"] for e in data["events"][:2]] == ["run.claim_released", "run.claimed"]
    assert all(e["runId"] == run_id and e["taskId"] == tasks[0].id for e in data["events"])
    assert not any(e["eventType"] == "task.heartbeat" for e in data["events"])
    assert data["nextBefore"] is None


def test_dispatch_and_receipt_are_distinct_and_never_expose_private_fields(runtime, client):
    db, _ = runtime
    task = group(db)[0]
    rid = create_task_run(db, task.id).id
    for kind in ("run.claimed", "run.dispatch_received"):
        append_task_run_event(db, rid, kind, json.dumps({
            "dispatchId": "private-dispatch", "workerId": "private-worker",
            "state": "completed", "details": "private-provider",
        }))
    response = client.get(endpoint(task), params={"runId": rid, "limit": 1})
    assert response.status_code == 200
    assert "private-" not in response.text
    item, = response.json()["events"]
    assert item["eventType"] == "run.dispatch_received"
    assert item["state"] is None
    older = client.get(endpoint(task), params={"runId": rid, "before": item["eventId"]})
    assert older.json()["events"][0]["eventType"] == "run.claimed"
    assert "private-" not in older.text


def test_latest_attempt_not_confused_with_failed_history_and_approval(runtime, client):
    db, _ = runtime
    task = group(db, execution="manual")[0]
    url = endpoint(task)
    first_id = create_task_run(db, task.id).id
    transition_task_run(db, first_id, "failed", error_code="TEST", error_message="not-public")
    assert client.get(url).json()["tasks"][0]["attention"] == "retry"
    new_id = retry_task_run(db, first_id).id
    transition_task_run(db, new_id, "waiting_approval")
    result = client.get(url, params={"runId": first_id})
    data = result.json()
    assert data["execution"] == "manual"
    assert data["tasks"][0]["latestRunId"] == new_id
    assert data["tasks"][0]["attention"] == "approval"
    assert all(row["runId"] == first_id for row in data["events"])
    assert any(row["state"] == "failed" for row in data["events"])
    assert "not-public" not in result.text
    assert client.get(url, params={"runId": new_id, "before": data["events"][0]["eventId"]}).status_code == 400


def test_cursor_is_strictly_ordered_and_bound_to_group(runtime, client):
    db, _ = runtime
    first = group(db, execution="manual")[0]
    rid = create_task_run(db, first.id).id
    first_url = endpoint(first)
    for i in range(4):
        append_task_run_event(db, rid, "run.claimed", json.dumps({"workerId": str(i)}))
    initial = client.get(first_url).json()["events"]
    first_page = client.get(first_url, params={"limit": 2}).json()
    assert first_page["events"] == initial[:2]
    token = first_page["nextBefore"]
    assert token == initial[1]["eventId"]
    append_task_run_event(db, rid, "run.claim_released")
    remaining = client.get(first_url, params={"before": token}).json()
    assert remaining["events"] == initial[2:]
    assert not remaining["nextBefore"]
    second = group(db, execution="manual")[0]
    other_url = endpoint(second)
    assert client.get(other_url, params={"before": token}).status_code == 400
    assert client.get(other_url, params={"runId": rid}).status_code == 404
    assert client.get(other_url).json()["events"] == []
    assert client.get(first_url, params={"limit": 101}).status_code == 422
    assert client.get(first_url, params={"limit": 0}).status_code == 422
    assert client.get(first_url, params={"before": "not-an-event"}).status_code == 400


def test_unknown_or_cross_session_group_and_invalid_bindings_fail_closed(runtime, client):
    db, _ = runtime
    tasks = group(db)
    original = db.exec(select(Session)).one()
    neighbor = Session(workspace_id=original.workspace_id, title="Other",
                       bound_branch="other", worktree_path=original.worktree_path + "-other")
    db.add(neighbor)
    db.commit()
    url = endpoint(tasks[0])
    assert client.get(url.replace(original.id, neighbor.id)).status_code == 404
    assert client.get(url.replace(tasks[0].created_by_message_id, "unknown")).status_code == 404
    plan = json.loads(tasks[-1].plan_json)
    plan["groupAssignment"]["id"] = "foreign-request"
    tasks[-1].plan_json = json.dumps(plan)
    db.add(tasks[-1])
    db.commit()
    assert client.get(url).status_code == 404
    tasks[-1].plan_json = '{"planner":"explicit_group_v1","groupAssignment":42}'
    db.add(tasks[-1])
    db.commit()
    assert client.get(url).status_code == 404


def test_blocked_without_run_and_malformed_history_are_safe(runtime, client):
    db, _ = runtime
    tasks = group(db)
    tasks[-1].status = "blocked"
    db.add(tasks[-1])
    db.commit()
    run = create_task_run(db, tasks[0].id)
    append_task_run_event(db, run.id, "task.state", '{"state":"private-string"}')
    append_task_run_event(db, run.id, "task.state", '{"state":[]}')
    append_task_run_event(db, run.id, "task.state", "not-json")
    result = client.get(endpoint(tasks[0]))
    assert result.status_code == 200
    assert "private-string" not in result.text
    assert result.json()["tasks"][-1]["attention"] == "blocked"
    assert all(item["state"] is None for item in result.json()["events"][:3])


def test_non_group_request_is_not_coordinator_history(runtime, client):
    db, _ = runtime
    tasks = group(db, content="@frontend for demo app change button to Direct Request")
    assert tasks and client.get(endpoint(tasks[0])).status_code == 404


def test_tied_timestamps_have_no_gaps_and_skip_foreign_preparation_diagnostics(runtime, client):
    db, _ = runtime
    task = group(db, execution="manual")[0]
    run_id = create_task_run(db, task.id).id
    a = append_task_run_event(db, run_id, "run.claimed")
    b = append_task_run_event(db, run_id, "run.claim_released")
    b.created_at = a.created_at
    db.add(b)
    db.commit()
    # Preparation rejection can be stored on an upstream run from an older group.
    append_task_run_event(db, run_id, "group.task.preparation_rejected", '{"taskId":"foreign"}')
    old_page = client.get(endpoint(task), params={"limit": 1}).json()
    next_page = client.get(endpoint(task), params={"limit": 1, "before": old_page["nextBefore"]}).json()
    assert [old_page["events"][0]["eventId"], next_page["events"][0]["eventId"]] == sorted(
        (a.id, b.id), reverse=True,
    )


def test_explicit_group_must_match_full_coordinator_plan(runtime, client):
    db, _ = runtime
    tasks = group(db, execution="manual")
    plan_id = json.loads(tasks[0].plan_json)["groupAssignment"]["coordinatorMessageId"]
    plan = db.get(Message, plan_id)
    context = json.loads(plan.context_json)
    context["_groupSummary"]["taskIds"].pop()
    plan.context_json = json.dumps(context)
    db.add(plan)
    db.commit()
    assert client.get(endpoint(tasks[0])).status_code == 404
