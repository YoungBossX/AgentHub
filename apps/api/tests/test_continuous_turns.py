"""Follow-ups are private until dispatched, versioned, and never sent after a failed turn."""

import asyncio
from uuid import uuid4

import pytest
from fastapi import BackgroundTasks
from fastapi.testclient import TestClient
from sqlmodel import Session as DB, select

from app.main import app, get_db
from app.models import Message, Session, TaskRun
from app.routes.messages import create_message
from app.run_engine import BoundedRunDispatcher
from app.schemas import MessageCreateRequest
from app.task_runs import interrupt_task_run
from test_custom_agents import save
from test_desktop_direct import send
from test_group_auto_execution import runtime
from test_native_bot_sessions import fake_cli


def turns(db, monkeypatch):
    def provide():
        with DB(db.get_bind()) as other:
            yield other

    monkeypatch.setitem(app.dependency_overrides, get_db, provide)
    sid = db.exec(select(Session)).one().id
    return TestClient(app), f"/sessions/{sid}/turns"


def change(client, url, state, action, **options):
    return client.post(
        url, json=dict(action=action, version=state["version"], runId=state["runId"], **options)
    )


def test_edit_move_withdraw_and_restart_only_dispatches_final_order(runtime, monkeypatch):
    db, source = runtime
    monkeypatch.delenv("AGENTHUB_DEFAULT_CODE_ADAPTER", raising=False)
    send(db, True)
    client, url = turns(db, monkeypatch)
    response = client.get(url)
    assert response.status_code == 200
    state = response.json()
    assert state["active"] and not state["canInject"]
    a = change(client, url, state, "add", text="change the demo app button to Later").json()
    assert change(client, url, state, "add", text="duplicate").status_code == 409
    assert change(client, url, a, "add", text="@qa review").status_code >= 400
    b = change(client, url, a, "add", text="change the button to Earlier in the demo app").json()
    c = change(client, url, b, "up", id=b["items"][1]["id"]).json()
    d = change(
        client, url, c, "edit", id=c["items"][1]["id"], text="change the button to Final in the demo app"
    ).json()
    e = change(client, url, d, "add", text="change the demo app button to Withdrawn").json()
    assert change(client, url, e, "remove", id=e["items"][2]["id"]).is_success
    with DB(db.get_bind()) as reopened:
        assert len(reopened.exec(select(TaskRun)).all()) == 1
        assert all("Earlier" not in m.content_md for m in reopened.exec(select(Message)))
        assert len(asyncio.run(BoundedRunDispatcher().run_until_idle(reopened))) == 3
        runs = reopened.exec(select(TaskRun)).all()
        assert all(r.state == "completed" for r in runs)
        texts = reopened.exec(
            select(Message.content_md).where(Message.sender_type == "user").order_by(Message.created_at)
        ).all()
        assert texts[1:] == [
            "change the button to Earlier in the demo app",
            "change the button to Final in the demo app",
        ]
        assert "Final" in (source / "App.tsx").read_text(encoding="utf8")
    assert not client.get(url).json()["items"]


def test_interruption_pauses_until_explicit_resume(runtime, monkeypatch):
    db, _ = runtime
    monkeypatch.delenv("AGENTHUB_DEFAULT_CODE_ADAPTER", raising=False)
    send(db, True)
    client, url = turns(db, monkeypatch)
    state = client.get(url).json()
    assert "runId" in state
    assert change(client, url, state, "add", text="change the button to Rescue in the demo app").is_success
    interrupt_task_run(db, state["runId"])
    assert not asyncio.run(BoundedRunDispatcher().run_until_idle(db))
    stalled = client.get(url).json()
    assert stalled["paused"] and len(stalled["items"]) == 1
    assert change(client, url, stalled, "resume").is_success
    assert len(asyncio.run(BoundedRunDispatcher().run_until_idle(db))) == 1
    assert db.exec(select(TaskRun).order_by(TaskRun.created_at.desc())).first().state == "completed"
    assert not client.get(url).json()["items"]


@pytest.mark.parametrize("claude", [False, True])
def test_native_queue_keeps_owner_and_resumes_only_its_success(runtime, monkeypatch, claude):
    db, _ = runtime
    settings = {"provider_id": "local-claude-code-cli", "tool_policy": "claude_file_edit"} if claude else {}
    save(db, mention_alias="alpha", **settings)
    identity = str(uuid4())
    commands = fake_cli(monkeypatch, [identity, identity])
    sid = db.exec(select(Session)).one().id
    create_message(
        sid,
        MessageCreateRequest(
            contentMd="@alpha change the demo app heading to Morning",
            context={"nativeSession": "new"},
            botMode="direct",
            directStart=True,
        ),
        BackgroundTasks(),
        db,
    )
    client, url = turns(db, monkeypatch)
    state = client.get(url).json()
    assert state.get("alias") == "alpha"
    assert change(client, url, state, "add", text="change the demo app heading to Evening").is_success
    assert len(asyncio.run(BoundedRunDispatcher().run_until_idle(db))) == 2
    assert len(commands) == 2
    assert commands[-1][commands[-1].index("--resume" if claude else "resume") + 1] == identity
    assert all(run.state == "completed" for run in db.exec(select(TaskRun)))
    assert identity not in client.get(url).text


def test_budget_refusal_rolls_back_unsent_message_and_allows_exactly_one_resume(runtime, monkeypatch):
    db, _ = runtime
    save(db, mention_alias="alpha")
    identity = str(uuid4())
    commands = fake_cli(monkeypatch, [identity, identity])
    client, url = turns(db, monkeypatch)
    sid = db.exec(select(Session)).one().id
    create_message(
        sid,
        MessageCreateRequest(
            contentMd="@alpha change the demo app heading to Morning",
            context={"nativeSession": "new"},
            botMode="direct",
            directStart=True,
        ),
        BackgroundTasks(),
        db,
    )
    usage = f"/sessions/{sid}/bot-usage"
    assert client.put(usage, json=dict(version=0, limits={"maxCalls": 1})).is_success
    state = client.get(url).json()
    assert change(client, url, state, "add", text="change the demo app heading to Evening").is_success
    assert len(asyncio.run(BoundedRunDispatcher().run_until_idle(db))) == 1
    db.expire_all()
    assert len(commands) == 1
    assert len(db.exec(select(Message).where(Message.sender_type == "user")).all()) == 1
    paused = client.get(url).json()
    assert paused["paused"] and len(paused["items"]) == 1
    assert client.put(usage, json=dict(version=1, limits={"maxCalls": 2})).is_success
    assert not asyncio.run(BoundedRunDispatcher().run_until_idle(db))
    assert change(client, url, paused, "resume").is_success
    assert change(client, url, paused, "resume").status_code == 409
    assert len(asyncio.run(BoundedRunDispatcher().run_until_idle(db))) == 1
    assert len(commands) == 2


def test_priority_pauses_and_revocation_never_reuses_previous_consent(runtime, monkeypatch):
    from app.models import AgentProfileDraft

    db, _ = runtime
    save(db, mention_alias="alpha")
    client, url = turns(db, monkeypatch)
    sid = db.exec(select(Session)).one().id
    create_message(
        sid,
        MessageCreateRequest(
            contentMd="@alpha change the demo app heading to Morning", botMode="direct", directStart=True
        ),
        BackgroundTasks(),
        db,
    )
    now = client.get(url).json()
    one = change(client, url, now, "add", text="change button to Later").json()
    two = change(client, url, one, "priority", text="change button to Priority").json()
    assert two["paused"] and two["items"][0]["text"].endswith("Priority")
    interrupt_task_run(db, now["runId"])
    profile = db.exec(select(AgentProfileDraft)).one()
    profile.status = "disabled"
    db.add(profile)
    db.commit()
    assert change(client, url, two, "resume").status_code == 409
    assert not asyncio.run(BoundedRunDispatcher().run_until_idle(db))


def test_queued_wakeup_recovery(runtime, monkeypatch):
    from app.continuous_turns import advance_waiting

    db, _ = runtime
    monkeypatch.delenv("AGENTHUB_DEFAULT_CODE_ADAPTER", raising=False)
    send(db, True)
    client, url = turns(db, monkeypatch)
    now = client.get(url).json()
    assert change(client, url, now, "add", text="change the button to Later in the demo app").is_success
    with DB(db.get_bind()) as restarted:
        assert advance_waiting(restarted)  # a wake must drain already queued work after restart
        assert len(restarted.exec(select(TaskRun)).all()) == 1
        assert len(asyncio.run(BoundedRunDispatcher().run_until_idle(restarted))) == 2


@pytest.mark.parametrize("final_turn", [False, True])
def test_expired_writer_wakes_recovery_without_replaying(runtime, monkeypatch, final_turn):
    from datetime import timedelta

    from app.continuous_turns import advance_waiting
    from app.models import utc_now
    from app.task_runs import transition_task_run

    db, _ = runtime
    monkeypatch.delenv("AGENTHUB_DEFAULT_CODE_ADAPTER", raising=False)
    send(db, True)
    client, url = turns(db, monkeypatch)
    first = client.get(url).json()
    assert change(client, url, first, "add", text="change the button to Later in the demo app").is_success
    if final_turn:
        assert len(asyncio.run(BoundedRunDispatcher().run_once(db))) == 1
        assert advance_waiting(db)
    current = client.get(url).json()
    assert current["active"] and len(current["items"]) == (0 if final_turn else 1)
    run = transition_task_run(db, current["runId"], "streaming")
    with DB(db.get_bind()) as healthy:
        assert not advance_waiting(healthy)
    run.lease_expires_at = utc_now() - timedelta(minutes=1)
    db.add(run)
    db.commit()
    with DB(db.get_bind()) as restarted:
        assert advance_waiting(restarted)
        assert not asyncio.run(BoundedRunDispatcher().run_until_idle(restarted))
        attempts = restarted.exec(select(TaskRun)).all()
        assert len(attempts) == (2 if final_turn else 1)
        assert restarted.get(TaskRun, current["runId"]).error_code == "TASK_RUN_STALE"
    queue = client.get(url).json()
    assert not queue["active"] and queue["items"] == current["items"]
    if not final_turn:
        assert queue["paused"]


def test_archive_then_immediate_restore_still_requires_manual_reactivation(runtime, monkeypatch):
    db, _ = runtime
    monkeypatch.delenv("AGENTHUB_DEFAULT_CODE_ADAPTER", raising=False)
    send(db, True)
    client, url = turns(db, monkeypatch)
    state = client.get(url).json()
    assert change(client, url, state, "add", text="change the button to Resume in the demo app").is_success
    org = url.replace("/turns", "/organization")
    assert client.patch(org, json={"archived": True}).is_success
    assert client.get(url).status_code == 404
    assert client.patch(org, json={"archived": False}).is_success
    assert client.get(url).json()["paused"]
    assert len(asyncio.run(BoundedRunDispatcher().run_until_idle(db))) == 1


def test_managed_queue_does_not_overwrite_same_file_changed_after_admission(runtime, tmp_path, monkeypatch):
    from app.continuous_turns import advance
    from test_room_coding import project_room, simulate
    from test_room_assistance import dispatch

    db, client, room, _, root, _ = project_room(runtime, tmp_path, monkeypatch)
    sid = room.split("/")[2]
    url = room.split("/bot-rooms")[0] + "/turns"
    calls = simulate(monkeypatch, barrier=False)
    create_message(
        sid,
        MessageCreateRequest(
            contentMd="@alpha fix search handling in src/query.ts", botMode="direct", directStart=True
        ),
        BackgroundTasks(),
        db,
    )
    assert len(dispatch(db)) == 1
    assert change(
        client, url, client.get(url).json(), "add", text="fix stale responses in src/results.ts"
    ).is_success
    assert advance(db, sid)
    (root / "src/query.ts").write_bytes(b"// local edit\n")
    dispatch(db)
    assert len(calls) == 1
    assert (root / "src/query.ts").read_bytes() == b"// local edit\n"
