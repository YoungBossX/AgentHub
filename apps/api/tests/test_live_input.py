"""A real stdio peer holds the turn open and exercises per-frame acknowledgement."""
import asyncio
import json
import sys

import pytest
from fastapi import BackgroundTasks
from sqlmodel import Session as DB, select

from app.claude_code_adapter import SubprocessClaudeCodeRunner
from app.guardrails import evaluate_command
from app.models import AgentProfileDraft, Message, Session, TaskRun, TaskRunEvent
from app.native_sessions import NativeLaunch
from app.routes.messages import create_message
from app.run_engine import BoundedRunDispatcher
from app.schemas import MessageCreateRequest
from test_continuous_turns import change, turns
from test_custom_agents import save
from test_group_auto_execution import runtime
from test_native_bot_sessions import fake_cli


PEER = r"""
import json, sys, pathlib
sid = "fb1edbe9-e214-4824-b389-a32530c6bcd9"
def emit(kind, **fields):
    print(json.dumps(dict(type=kind, session_id=sid, **fields)), flush=True)
first = json.loads(input())
emit("system", subtype="init")
emit("user", isReplay=True, message=first["message"])
extra = json.loads(input())
assert extra["type"] == "user" and extra["message"]["role"] == "user"
text = extra["message"]["content"][0]["text"]
if sys.argv[1] == "ack":
    emit("user", isReplay=True, uuid=extra["uuid"], message=extra["message"])
elif sys.argv[1] == "foreign":
    print(json.dumps(dict(type="user", isReplay=True, uuid=extra["uuid"], message=extra["message"],
                          session_id="5c9fb307-67c3-4287-ad6c-772183836181")), flush=True)
elif sys.argv[1] == "batch":
    import time
    seen = set()
    for i in range(3):
        item = extra if not i else json.loads(input())
        assert item["uuid"] not in seen
        seen.add(item["uuid"])
        if i:
            assert item["message"]["content"][0]["text"].endswith("supplement " + str(i + 1))
        emit("user", isReplay=True, uuid=item["uuid"], message=item["message"])
    for _ in range(500):
        if pathlib.Path(sys.argv[2]).exists():
            break
        time.sleep(.02)
    else:
        raise AssertionError("Test did not release the stream")
with pathlib.Path("apps/demo/src/styles.css").open("a", encoding="utf-8") as out:
    out.write("\n/* " + text + " */\n")
emit("result", subtype="success", result="OK")
assert sys.stdin.read() == ""
"""


@pytest.mark.parametrize("reply", ["ack", "silent", "foreign", "batch"])
def test_private_steer_bound_to_live_attempt(runtime, monkeypatch, reply, tmp_path):
    db, source = runtime
    original = SubprocessClaudeCodeRunner.start
    fake_cli(monkeypatch, [])
    commands = []
    gate = tmp_path / "peer-release"

    def start(self, command, cwd, **kwargs):
        commands.append(command)
        return original(self, [sys.executable, "-I", "-X", "utf8", "-u", "-c", PEER, reply, str(gate),
                               *command[1:]], cwd, **kwargs)

    monkeypatch.setattr(SubprocessClaudeCodeRunner, "start", start)
    save(db, mention_alias="alpha", provider_id="local-claude-code-cli", tool_policy="claude_file_edit")
    client, url = turns(db, monkeypatch)
    sid = db.exec(select(Session)).one().id
    create_message(sid, MessageCreateRequest(contentMd="@alpha change the demo app heading to Morning",
                   context={"nativeSession": "new", "liveInput": True},
                   botMode="direct", directStart=True), BackgroundTasks(), db)
    first = client.get(url).json()
    assert change(client, url, first, "steer", text="too soon").status_code == 409

    async def deliver():
        task = asyncio.create_task(BoundedRunDispatcher().run_until_idle(db))
        try:
            for _ in range(120):
                state = (await asyncio.to_thread(client.get, url)).json()
                if state["canInject"] or task.done():
                    break
                await asyncio.sleep(.05)
            assert state["canInject"]
            if reply == "ack":
                from app.live_input import status
                from app.models import TargetLock

                # Simulate a takeover without changing the persisted worker's actual lease.
                for invalid in ("runner", "attempt", "session", "lock"):
                    with DB(db.get_bind()) as other:
                        run = other.get(TaskRun, state["runId"])
                        metrics = json.loads(run.metrics_json)
                        if invalid == "runner":
                            run.runner_id = "another-worker"
                        elif invalid == "attempt":
                            metrics["taskRunExecutionAccessBinding"]["executionAttemptId"] = "another-attempt"
                        elif invalid == "session":
                            metrics["_nativeSession"]["id"] = "5c9fb307-67c3-4287-ad6c-772183836181"
                        else:
                            lock = other.exec(select(TargetLock).where(TargetLock.task_run_id == run.id)).one()
                            lock.state = "released"
                        run.metrics_json = json.dumps(metrics)
                        other.flush()
                        assert not status(other, other.get(Session, sid), run)["canInject"], invalid
                        other.rollback()
            assert (await asyncio.to_thread(change, client, url, state, "steer", text="@qa change")).status_code == 400
            with DB(db.get_bind()) as other:
                bot = other.exec(select(AgentProfileDraft)).one()
                bot.status = "disabled"
                other.commit()
                rejected = await asyncio.to_thread(change, client, url, state, "steer", text="revoked")
                assert rejected.status_code == 409
                bot.status = "available"
                other.commit()
            response = await asyncio.to_thread(change, client, url, state, "steer", text="keep spacing unchanged")
            assert response.is_success, response.text
            assert not response.json()["items"]
            assert (await asyncio.to_thread(change, client, url, state, "steer", text="duplicate")).status_code == 409
            if reply == "batch":
                for count in range(1, 4):
                    for _ in range(100):
                        current = (await asyncio.to_thread(client.get, url)).json()
                        if len(current["steers"]) == count and all(s["status"] == "received" for s in current["steers"]):
                            break
                        await asyncio.sleep(.03)
                    else:
                        pytest.fail("Did not record the expected input receipts")
                    assert current["active"] and current["canInject"] == (count < 3)
                    sent = await asyncio.to_thread(change, client, url, current, "steer", text=f"supplement {count + 1}")
                    assert sent.is_success if count < 3 else sent.status_code == 409
                gate.touch()
            await asyncio.wait_for(task, 10)
        finally:
            if not task.done():
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)

    asyncio.run(deliver())
    db.expire_all()
    assert db.exec(select(TaskRun)).one().state == "completed"
    assert len(commands) == 1 and "--replay-user-messages" in commands[0]
    assert not evaluate_command(commands[0], expected_native=NativeLaunch("claude_code")).allowed
    assert "keep spacing unchanged" not in str(commands)
    assert "keep spacing unchanged" in (source / "styles.css").read_text(encoding="utf-8")
    state = client.get(url).json()
    assert not state["canInject"] and not state["items"]
    assert state["steers"][0]["status"] == ("received" if reply in ("ack", "batch") else "unconfirmed")
    assert change(client, url, state, "steer", text="too late").status_code == 409
    events = db.exec(select(TaskRunEvent).where(TaskRunEvent.event_type == "turn.steer")).all()
    assert len(events) == (3 if reply == "batch" else 1)
    assert all("keep spacing unchanged" not in event.payload_json for event in events)


def test_twenty_ordered_native_turns_across_two_queue_batches(runtime, monkeypatch):
    db, source = runtime
    identity = "eb7383ef-e016-4993-bc2d-2581c82984a0"
    commands = fake_cli(monkeypatch, [identity] * 20)
    save(db, mention_alias="alpha")
    client, url = turns(db, monkeypatch)
    sid = db.exec(select(Session)).one().id
    create_message(sid, MessageCreateRequest(contentMd="@alpha change the demo app heading to First",
                   context={"nativeSession": "new"}, botMode="direct", directStart=True), BackgroundTasks(), db)
    state = client.get(url).json()
    assert not state["canInject"]
    assert change(client, url, state, "steer", text="not supported").status_code == 409
    for batch in (range(2, 11), range(11, 21)):
        for index in batch:
            state = change(client, url, state, "add", text=f"change the demo app heading to Revision {index}").json()
        assert change(client, url, state, "pause").is_success
        with DB(db.get_bind()) as reopened:
            asyncio.run(BoundedRunDispatcher().run_until_idle(reopened))
        paused = client.get(url).json()
        assert paused["paused"] and len(paused["items"]) == len(batch)
        assert change(client, url, paused, "resume").is_success
        with DB(db.get_bind()) as reopened:
            asyncio.run(BoundedRunDispatcher().run_until_idle(reopened))
        state = client.get(url).json()
        assert not state["items"]
    db.expire_all()
    runs = db.exec(select(TaskRun)).all()
    assert len(runs) == len(commands) == 20 and all(r.state == "completed" for r in runs)
    assert all(c[c.index("resume") + 1] == identity for c in commands[1:])
    text = db.exec(select(Message.content_md).where(Message.sender_type == "user").order_by(Message.created_at)).all()
    assert [m.split()[-1] for m in text[1:]] == [str(i) for i in range(2, 21)]
    assert "turn 20" in (source / "styles.css").read_text(encoding="utf8")
