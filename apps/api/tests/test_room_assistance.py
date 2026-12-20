"""Exercise the real queue, isolated Git worktrees and the two CLI protocols."""

import asyncio
import json

import pytest
from sqlmodel import select

from app.bot_usage import records
from app.models import BotServiceCall, TaskRun
from app.run_engine import BoundedRunDispatcher
from test_group_auto_execution import runtime
from test_room_coding import (
    FakeCodexProcess,
    SubprocessCodexRunner,
    SubprocessClaudeCodeRunner,
    project_room,
    simulate,
    submit,
)


def dispatch(db):
    db.rollback()
    ids = asyncio.run(BoundedRunDispatcher(max_concurrency=2).run_until_idle(db))
    db.expire_all()
    return ids


def protocol(monkeypatch, *, kind="ask", to="bravo", response="reply", write=False):
    simulate(monkeypatch, barrier=False)  # install only the local health probe
    sent = []

    def start(self, command, cwd, *, input_text, **kwargs):
        codex = isinstance(self, SubprocessCodexRunner)
        text = input_text if codex else json.loads(input_text)["message"]["content"][0]["text"]
        out = "done"
        if not (cwd / "src").exists():
            sent.append(("discussion", text))
            assert not codex and {p.name for p in cwd.iterdir()} == {".git"}
            out = "AGENTHUB_ACTION " + json.dumps(dict(kind=response, to="parent", text="use both ends"))
        elif codex and not any(k == "question" for k, _ in sent):
            sent.append(("question", text))
            out = "AGENTHUB_ACTION " + json.dumps(dict(kind=kind, to=to, text="which ends?"))
            if write:
                (cwd / "src/query.ts").write_bytes(b"changed first\n")
        elif codex:
            sent.append(("continuation", text))
            (cwd / "src/query.ts").write_bytes(b"export const query = (s: string) => s.trim()\n")
        else:
            sent.append(("writer", text))
            (cwd / "src/results.ts").write_bytes(b"export const accepts = (a: number,b: number) => a === b\n")
        rows = (
            [
                {"type": "item.completed", "item": {"type": "agent_message", "text": out}},
                {"type": "turn.completed", "usage": {"input_tokens": 10, "output_tokens": 8}},
            ]
            if codex
            else [{"type": "result", "subtype": "success", "result": out, "total_cost_usd": 0.02}]
        )
        return FakeCodexProcess(stdout="".join(json.dumps(row) + "\n" for row in rows))

    for cls in (SubprocessCodexRunner, SubprocessClaudeCodeRunner):
        monkeypatch.setattr(cls, "start", start)
    return sent


@pytest.mark.parametrize("kind", ["ask", "delegate"])
def test_split_pauses_sends_only_bounded_question_then_runs_owner_once(runtime, tmp_path, monkeypatch, kind):
    db, client, url, data, root, _ = project_room(runtime, tmp_path, monkeypatch)
    sent = protocol(monkeypatch, kind=kind)
    data["assistance"] = True
    preview = client.post(url + "/coding", json=data)
    assert preview.status_code == 200
    assert preview.json()["maxCalls"] == 6
    endpoint = submit(client, url, data)
    assert len(dispatch(db)) == 3
    assert not dispatch(db)
    assert sorted(k for k, _ in sent) == ["continuation", "discussion", "question", "writer"]
    seen = dict(sent)
    assert "AGENTHUB_ACTION" in seen["question"] and "bravo" in seen["question"]
    assert "which ends?" in seen["discussion"] and "results.ts" not in seen["discussion"]
    assert "use both ends" in seen["continuation"] and "which ends?" in seen["continuation"]
    assert "use both ends" not in seen["writer"] and "PRIVATE_MEMORY" not in str(sent)
    view = client.get(endpoint).json()
    assert view["state"] == "ready"
    first = view["candidates"][0]
    assert first["help"]["kind"] == kind and first["help"]["state"] == "answered"
    assert first["history"][0]["runId"] != first["runId"]
    assert db.get(TaskRun, first["history"][0]["runId"]).state == "interrupted"
    assert db.exec(select(BotServiceCall)).one().state == "completed"
    assert len(list(records(db, url.split("/")[2]))) == 4
    assert "trim()" not in (root / "src/query.ts").read_text()


def test_consultation_can_resume_while_peer_holds_target_lock(runtime, tmp_path, monkeypatch):
    from app import room_assistance, run_engine
    from app.models import TargetLock

    db, client, url, data, *_ = project_room(runtime, tmp_path, monkeypatch)
    sent = protocol(monkeypatch, kind="delegate")
    endpoint = submit(client, url, {**data, "assistance": True})
    peer_started, answered = asyncio.Event(), asyncio.Event()
    execute, drive = run_engine.execute_task_run, room_assistance.drive
    locks = []

    async def run(session, task_run, *, adapter_type, **kwargs):
        if adapter_type == "claude_code":
            peer_started.set()
            await asyncio.wait_for(answered.wait(), timeout=30)
            locks.append(session.exec(select(TargetLock.state).where(TargetLock.task_run_id == task_run.id)).one())
        else:
            await asyncio.wait_for(peer_started.wait(), timeout=30)
        return await execute(session, task_run, adapter_type=adapter_type, **kwargs)

    async def answer(engine, run_id):
        try:
            await drive(engine, run_id)
        finally:
            answered.set()

    monkeypatch.setattr(run_engine, "execute_task_run", run)
    monkeypatch.setattr(room_assistance, "drive", answer)
    dispatched = dispatch(db)
    assert locks == ["held"]
    assert db.exec(select(BotServiceCall)).one().state == "completed"
    assert len(dispatched) == 3 and not dispatch(db)
    assert [kind for kind, _ in sent] == ["question", "discussion", "writer", "continuation"]
    assert client.get(endpoint).json()["state"] == "ready"


def test_user_reply_requires_exact_preview_and_is_not_replayed(runtime, tmp_path, monkeypatch):
    db, client, url, data, *_ = project_room(runtime, tmp_path, monkeypatch)
    sent = protocol(monkeypatch, to="user")
    endpoint = submit(client, url, {**data, "assistance": True})
    assert len(dispatch(db)) == 2
    view = client.get(endpoint).json()
    assert view["state"] == "waiting"
    owner = view["candidates"][0]
    assert owner["help"]["state"] == "user" and len(sent) == 2
    action = dict(runId=owner["runId"], text="both ends", action="reply")
    review = client.post(endpoint + "/help", json=action).json()
    assert "ticket" in review and len(sent) == 2
    confirm = {**action, "ticket": review["ticket"], "confirm": True}
    assert client.post(endpoint + "/help", json=confirm).is_success
    assert client.post(endpoint + "/help", json=confirm).status_code == 409
    assert len(dispatch(db)) == 1 and "both ends" in dict(sent)["continuation"]
    assert client.get(endpoint).json()["state"] == "ready"


@pytest.mark.parametrize(
    "opts",
    [
        {"to": "alpha"},
        {"to": "other"},
        {"write": True},
        {"to": "user", "kind": "delegate"},
        {"response": "ask"},
    ],
)
def test_invalid_or_nested_request_never_relaunches_writer(runtime, tmp_path, monkeypatch, opts):
    db, client, url, data, *_ = project_room(runtime, tmp_path, monkeypatch)
    sent = protocol(monkeypatch, **opts)
    endpoint = submit(client, url, {**data, "assistance": True})
    assert len(dispatch(db)) == 2 and not dispatch(db)
    assert len(sent) == (3 if "response" in opts else 2)
    assert client.get(endpoint).json()["state"] == "blocked"


def test_assistance_not_available_to_independent_candidates(runtime, tmp_path, monkeypatch):
    _, client, url, data, *_ = project_room(runtime, tmp_path, monkeypatch)
    data.update(mode="compare", assignments=[], assistance=True)
    assert client.post(url + "/coding", json=data).status_code == 409


def test_consultation_limit_checked_at_preview_and_again_before_call(runtime, tmp_path, monkeypatch):
    from test_bot_usage import set_limit

    db, client, url, data, *_ = project_room(runtime, tmp_path, monkeypatch)
    sent = protocol(monkeypatch)
    data["assistance"] = True
    set_limit(client, url, maxCalls=5)
    assert client.post(url + "/coding", json=data).status_code == 409
    set_limit(client, url, version=1, maxCalls=6)
    endpoint = submit(client, url, data)
    set_limit(client, url, version=2, maxCalls=2)
    assert len(dispatch(db)) == 2
    assert len(sent) == 2 and not db.exec(select(BotServiceCall)).first()
    assert client.get(endpoint).json()["candidates"][0]["help"]["state"] == "failed"


def test_stop_while_peer_thinks_rejects_late_answer(runtime, tmp_path, monkeypatch):
    db, client, url, data, *_ = project_room(runtime, tmp_path, monkeypatch)
    sent = protocol(monkeypatch)
    endpoint = submit(client, url, {**data, "assistance": True})
    checked = []

    async def stop(sid, job, still_owned):
        assert still_owned()
        view = client.get(endpoint).json()
        item = view["candidates"][0]
        assert item["help"]["state"] == "asking"
        action = dict(action="stop", runId=item["runId"])
        ticket = client.post(endpoint + "/help", json=action).json()["ticket"]
        assert client.post(endpoint + "/help", json={**action, "confirm": True, "ticket": ticket}).is_success
        checked.append(still_owned())
        return {"discussion": dict(kind="reply", to="parent", text="late")}

    monkeypatch.setattr("app.room_teams.invoke", stop)
    assert len(dispatch(db)) == 2
    assert checked == [False] and len(sent) == 2
    assert not dispatch(db)
    assert client.get(endpoint).json()["candidates"][0]["help"]["state"] == "stopped"
    assert db.exec(select(BotServiceCall)).one().state != "running"
