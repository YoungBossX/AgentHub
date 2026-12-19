import asyncio
import json
from uuid import uuid4

import pytest
from fastapi import BackgroundTasks, HTTPException
from sqlmodel import select

from app.mobile_dispatch import enqueue_waiting, request_start
from app.models import Session, Task, TaskRun
from app.routes.messages import create_message
from app.run_engine import BoundedRunDispatcher
from app.schemas import MessageCreateRequest
from app.task_runs import create_task_run, TaskRunLifecycleError
from test_group_auto_execution import runtime
from test_custom_agents import save
from test_native_bot_sessions import fake_cli

TEXT = "change the button to View Orchard in the demo app"


def send(db, start, mode="direct"):
    session = db.exec(select(Session)).one()
    bg = BackgroundTasks()
    create_message(session.id, MessageCreateRequest(
        contentMd=TEXT, context={"codingAssistant":"auto"}, botMode=mode, directStart=start), bg, db)
    return bg


def test_default_assistant_auto_runs_once(runtime, monkeypatch):
    db, source = runtime
    monkeypatch.delenv("AGENTHUB_DEFAULT_CODE_ADAPTER", raising=False)
    assert len(send(db, True).tasks) == 1
    task = db.exec(select(Task)).one()
    assert json.loads(task.plan_json)["desktopDispatch"] == task.created_by_message_id
    assert not enqueue_waiting(db)
    assert len(asyncio.run(BoundedRunDispatcher().run_until_idle(db))) == 1
    assert "View Orchard" in (source/"App.tsx").read_text(encoding="utf8")
    assert len(db.exec(select(TaskRun)).all()) == 1
    with pytest.raises(TaskRunLifecycleError):
        create_task_run(db, task.id)


def test_direct_opt_in_does_not_promote_other_plans(runtime):
    db, _ = runtime
    assert not send(db, False).tasks
    assert not enqueue_waiting(db)
    with pytest.raises(HTTPException):
        send(db, True, "coordinated")
    assert not db.exec(select(TaskRun)).all()
    assert not json.loads(db.exec(select(Task)).one().plan_json)["autoStart"]
    assert request_start(db, db.exec(select(Task)).one(), desktop=True) is None


@pytest.mark.parametrize("claude", [False, True])
def test_direct_auto_start_continuation_with_protocol_fixture(runtime, monkeypatch, claude):
    db, _ = runtime
    sid = db.exec(select(Session)).one().id
    save(db, mention_alias="alpha", **({"provider_id": "local-claude-code-cli",
         "tool_policy": "claude_file_edit"} if claude else {}))
    identity = str(uuid4())
    commands = fake_cli(monkeypatch, [identity, identity])
    for mode, heading in [("new", "Morning"), ("resume", "Evening")]:
        bg = BackgroundTasks()
        create_message(sid, MessageCreateRequest(contentMd=f"@alpha change the demo app heading to {heading}",
                       context={"nativeSession": mode}, botMode="direct", directStart=True), bg, db)
        assert len(bg.tasks) == 1
        assert len(asyncio.run(BoundedRunDispatcher().run_until_idle(db))) == 1
        db.expire_all()
    assert len(commands) == 2
    assert commands[1][commands[1].index("--resume" if claude else "resume") + 1] == identity
    assert [r.state for r in db.exec(select(TaskRun))] == ["completed", "completed"]
