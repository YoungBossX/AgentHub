"""Paired mobile authorization is scoped to one newly created direct plan."""
import asyncio
import json

import pytest
from fastapi import BackgroundTasks, Response
from sqlmodel import select

from app import mobile
from app.models import Artifact, Session, Task, TaskRun
from app.routes.messages import create_message
from app.run_engine import BoundedRunDispatcher
from app.schemas import MessageCreateRequest
from app.task_runs import create_task_run, TaskRunLifecycleError
from test_custom_agents import save
from test_group_auto_execution import runtime
from test_operator_tools import configure

TEXT = "@frontend change the button to View Orchard in the demo app"


@pytest.fixture
def phone(runtime, tmp_path, monkeypatch):
    db, source = runtime
    session = db.exec(select(Session)).one()
    configure(tmp_path, monkeypatch, mobile=[session.id])
    monkeypatch.delenv("AGENTHUB_DEFAULT_CODE_ADAPTER", raising=False)
    code = []
    monkeypatch.setattr(mobile, "matrix", lambda url: code.append(url.split("#")[1]))
    mobile.desktop(session.id, "pair", Response(), db)
    token = mobile.perform(mobile.Action(action="pair", token=code[0]), BackgroundTasks(), Response(), db)["token"]
    bg = BackgroundTasks()

    def send(text=TEXT, action="send", confirmed=True):
        return mobile.perform(mobile.Action(action=action, text=text, token=token, confirmed=confirmed),
                              bg, Response(), db)
    yield db, source, session, send, bg
    mobile.grants.pop(session.id, None)


def test_mobile_custom_writer_enqueued_once_without_desktop(phone):
    db, _, session, send, bg = phone
    profile = save(db, mention_alias="mobile-writer")
    result = send(TEXT.replace("@frontend", "@mobile-writer"))
    task = db.exec(select(Task)).one()
    plan = json.loads(task.plan_json)
    assert result["planned"] == 1 and plan["agentProfileId"] == profile.id
    assert len(db.exec(select(TaskRun)).all()) == 1
    assert result["dispatch"] == "queued" and len(bg.tasks) == 1
    assert plan["autoStart"] is True and plan["targetText"] == "View Orchard"
    with pytest.raises(TaskRunLifecycleError, match="already has an attempt"):
        create_task_run(db, task.id)
    assert len(db.exec(select(TaskRun)).all()) == 1


def test_phone_to_scripted_write_and_visible_diff(phone):
    db, source, _, send, bg = phone
    assert send()["dispatch"] == "queued"
    assert len(bg.tasks) == 1
    assert len(asyncio.run(BoundedRunDispatcher().run_until_idle(db))) == 1
    edited = (source / "App.tsx").read_text(encoding="utf-8")
    assert "View Orchard" in edited and "View Orchard in the demo app" not in edited
    row = send(action="progress")["items"][0]
    assert row["state"] == "completed" and "View Orchard" in row["diff"]
    assert "View Orchard in the demo app" not in row["diff"]
    assert db.exec(select(Artifact).where(Artifact.artifact_type == "diff")).first()
    assert asyncio.run(BoundedRunDispatcher().run_until_idle(db)) == []


def test_desktop_plan_and_unconfirmed_requests_stay_manual(phone):
    from fastapi import HTTPException
    db, _, session, send, bg = phone
    with pytest.raises(HTTPException):
        send(confirmed=False)
    assert not db.exec(select(Task)).all()
    create_message(session.id, MessageCreateRequest(contentMd=TEXT, context={"mobileDispatch": True}), bg, db)
    assert json.loads(db.exec(select(Task)).one().plan_json)["autoStart"] is False
    assert not db.exec(select(TaskRun)).all()
    assert not bg.tasks


def test_waiting_task_resumes_once_after_predecessor(phone):
    from app.mobile_dispatch import enqueue_waiting
    db, _, session, send, bg = phone
    create_message(session.id, MessageCreateRequest(contentMd=TEXT), bg, db)
    first = db.exec(select(Task)).one()
    result = send()
    assert result["dispatch"] == "waiting_dependency"
    assert not bg.tasks and not enqueue_waiting(db)
    assert not db.exec(select(TaskRun)).all()
    first.status = "completed"
    db.add(first)
    db.commit()
    assert enqueue_waiting(db)
    assert not enqueue_waiting(db)
    run = db.exec(select(TaskRun)).one()
    assert db.get(Task, run.task_id).created_by_message_id == result["sent"]


def test_waiting_assignment_rechecks_session_and_plan(phone):
    from app.mobile_dispatch import enqueue_waiting
    from app.models import utc_now
    db, _, session, send, bg = phone
    create_message(session.id, MessageCreateRequest(contentMd=TEXT), bg, db)
    first = db.exec(select(Task)).one()
    result = send()
    task = db.exec(select(Task).where(Task.created_by_message_id == result["sent"])).one()
    first.status = "completed"
    session.archived_at = utc_now()
    db.add_all([session, first])
    db.commit()
    assert not enqueue_waiting(db)
    session.archived_at = None
    task.plan_json = json.dumps({**json.loads(task.plan_json), "readOnly": True})
    db.add_all([session, task])
    db.commit()
    assert not enqueue_waiting(db)
    assert not db.exec(select(TaskRun)).all()


@pytest.mark.parametrize("patch", [
    {"readOnly": True}, {"requiresApproval": True}, {"targetId": "external-test"},
    {"targetId": "platform"}, {"files": ["../outside"]}, {"files": ["apps/demo/.env"]},
    {"pmoDecision": {"state": "pending_review"}}, {"planner": "explicit_group_v1"},
])
def test_no_automatic_authorization_for_restricted_plans(phone, patch):
    from app.mobile_dispatch import request_start
    db, _, session, _, bg = phone
    create_message(session.id, MessageCreateRequest(contentMd=TEXT), bg, db)
    task = db.exec(select(Task)).one()
    task.plan_json = json.dumps({**json.loads(task.plan_json), **patch})
    db.add(task)
    db.commit()
    assert request_start(db, task) is None
    assert "mobileDispatch" not in json.loads(task.plan_json)
    assert not db.exec(select(TaskRun)).all()


def test_waiting_writer_starts_after_target_lock_release(phone):
    from app.mobile_dispatch import enqueue_waiting, request_start
    from app.task_runs import transition_task_run
    db, _, session, _, bg = phone
    for _ in range(2):
        create_message(session.id, MessageCreateRequest(contentMd=TEXT), bg, db)
    first, second = db.exec(select(Task).order_by(Task.created_at)).all()
    # Isolate target contention from the default same-conversation dependency.
    second.depends_on_task_ids = "[]"
    db.add(second)
    db.commit()
    run = create_task_run(db, first.id)
    assert request_start(db, second) == "waiting_target_lock"
    assert not enqueue_waiting(db)
    transition_task_run(db, run.id, "completed")
    assert enqueue_waiting(db)
    assert not enqueue_waiting(db)
    assert len(db.exec(select(TaskRun).where(TaskRun.task_id == second.id)).all()) == 1


def test_mobile_review_remains_manual(phone):
    db, _, session, send, bg = phone
    save(db, role="review", mention_alias="checker", provider_id="local-claude-code-cli",
         tool_policy="claude_read_only", capability_tags=["code_review"])
    result = send("@checker review the demo app")
    assert result["dispatch"] is None
    assert not db.exec(select(TaskRun)).all()
    assert not bg.tasks
