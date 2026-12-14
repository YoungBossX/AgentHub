"""Isolated real dispatcher, adapter parsers and Git. CLI processes are deterministic fixtures."""
import asyncio
import json

import pytest
from fastapi.testclient import TestClient
from sqlmodel import select

from app.claude_code_adapter import ClaudeCodeAdapter
from app.codex_adapter import CodexAdapter
from app.group_execution import enqueue_ready_group_tasks, has_pending_automatic_groups
from app.group_summaries import capture_group_evidence
from app.main import app, get_db
from app.models import Message, Session, Task, TaskRun
from app.planning import plan_for_message
from app.run_engine import BoundedRunDispatcher
from app.task_runs import TaskRunLifecycleError, create_task_run, metrics_for_run
from app.worker_dialogue import WAIT, OperatorInput, dialogue_view, operator_action
from test_bot_identities import pair
from test_codex_adapter import FakeCodexProcess
from test_group_auto_execution import runtime


def team(db):
    pair(db)
    msg = Message(session_id=db.exec(select(Session)).one().id, sender_type="user",
                  content_md="@alpha @bravo for demo app change button to Continue",
                  context_json=json.dumps({"interactiveGroup": True, "_botMode": "coordinated"}))
    db.add(msg)
    db.commit()
    tasks = plan_for_message(db, msg, msg.content_md)
    return (msg.session_id, msg.id), tasks


def act(kind, to, text):
    return "AGENTHUB_ACTION " + json.dumps(dict(kind=kind, to=to, text=text))


def simulate(monkeypatch, source, outputs):
    from app.provider_gateway import ProviderHealthResult

    def health(self, provider):
        return ProviderHealthResult(provider_id=provider.provider_id, adapter_type=provider.adapter_type,
                                    status="healthy", available=True, reason="fixture")

    monkeypatch.setattr("app.provider_gateway.ProviderHealthProbe._check_cli_provider", health)
    calls = []

    class Runner:
        def __init__(self, codex):
            self.codex = codex

        def start(self, command, cwd, input_text=None, **kwargs):
            calls.append((self.codex, input_text))
            answer, write = outputs.pop(0)
            if write:
                with (source / "App.tsx").open("a", encoding="utf-8") as f:
                    f.write(f"\n// edit {len(calls)}\n")
            events = [{"type": "item.completed", "item": {"type": "agent_message", "text": answer}},
                      {"type": "turn.completed"}] if self.codex else [
                {"type": "result", "subtype": "success", "result": answer, "is_error": False}]
            return FakeCodexProcess(stdout="".join(json.dumps(e) + "\n" for e in events))

    monkeypatch.setattr("app.run_engine.CodexAdapter", lambda: CodexAdapter(process_runner=Runner(True)))
    monkeypatch.setattr("app.run_engine.ClaudeCodeAdapter",
                        lambda **kw: ClaudeCodeAdapter(process_runner=Runner(False), **kw))
    return calls


def dispatch(db):
    asyncio.run(BoundedRunDispatcher(max_concurrency=1).run_until_idle(db))
    db.expire_all()
    return db.exec(select(TaskRun).order_by(TaskRun.created_at)).all()


def states(runs):
    return [(r.state, r.error_code, r.error_message) for r in runs]


def test_user_answer_once_and_resume(runtime, monkeypatch):
    db, source = runtime
    key, tasks = team(db)
    calls = simulate(monkeypatch, source, [(act("ask", "user", "Which title?"), False),
                                          (act("send", "bravo", "verify heading"), True), ("ok", True)])
    runs = dispatch(db)
    assert len(runs) == 1 and runs[0].error_code == WAIT, states(runs)
    assert capture_group_evidence(db, key[1]) is None
    assert "_workerTurn" not in metrics_for_run(runs[0])
    assert not enqueue_ready_group_tasks(db)
    assert not has_pending_automatic_groups(db)
    with pytest.raises(TaskRunLifecycleError):
        create_task_run(db, tasks[0].id, retry_of_run_id=runs[0].id)
    db.rollback()
    path = f"/sessions/{key[0]}/groups/{key[1]}/dialogue"
    app.dependency_overrides[get_db] = lambda: db
    try:
        client = TestClient(app)
        view = client.get(path).json()
        assert view["waiting"][tasks[0].id]["kind"] == "question", view
        assert client.get(path.replace(key[0], "other")).status_code == 404
        body = dict(kind="answer", revision=view["revision"], taskId=tasks[0].id,
                    runId=runs[0].id, text="New title")
        assert client.post(path, json={**body, "runId": "wrong"}).status_code == 409
        assert client.post(path, json=body).status_code == 200
        assert client.post(path, json=body).status_code == 409
    finally:
        app.dependency_overrides.pop(get_db)
    db.expire_all()
    runs = dispatch(db)
    assert [r.state for r in runs] == ["interrupted", "completed", "completed"], states(runs)
    assert "New title" in calls[1][1] and "verify heading" in calls[2][1]
    assert not has_pending_automatic_groups(db)
    with pytest.raises(TaskRunLifecycleError):
        create_task_run(db, tasks[0].id, retry_of_run_id=runs[0].id)


@pytest.mark.parametrize("kind", ["ask", "delegate"])
def test_peer_and_resume(runtime, monkeypatch, kind):
    db, source = runtime
    key, tasks = team(db)
    calls = simulate(monkeypatch, source, [(act(kind, "bravo", "check theme"), False),
                                          (act("reply", "parent", "theme checked"), kind == "delegate"),
                                          ("ok", True), ("done", True)])
    runs = dispatch(db)
    assert [r.state for r in runs] == ["interrupted", "completed", "completed", "completed"], states(runs)
    assert [c[0] for c in calls] == [True, False, True, False]
    assert "check theme" in calls[1][1] and "theme checked" in calls[2][1]
    assert runs[1].task_id not in [t.id for t in tasks]
    assert capture_group_evidence(db, key[1])["outcome"] == "completed"
    assert not dialogue_view(db, *key)["waiting"]


def test_running_instruction_inserts_ordered_followup(runtime, monkeypatch):
    db, source = runtime
    key, (first, second) = team(db)
    run_id, = enqueue_ready_group_tasks(db)
    view = dialogue_view(db, *key)
    operator_action(db, *key, OperatorInput(kind="instruct", taskId=first.id, runId=run_id,
                                          revision=view["revision"], text="Add a subtitle"))
    pending = dialogue_view(db, *key)
    assert len(pending["tasks"]) == 3
    child = pending["tasks"][-1]
    assert child["parentId"] == first.id
    assert "deliveredRunId" not in pending["messages"][-1]
    assert child["id"] in json.loads(second.depends_on_task_ids)
    calls = simulate(monkeypatch, source, [("one", True), ("two", True), ("three", True)])
    runs = dispatch(db)
    assert [r.task_id for r in runs] == [first.id, child["id"], second.id], states(runs)
    assert all(r.state == "completed" for r in runs), states(runs)
    assert "Add a subtitle" not in calls[0][1] and "Add a subtitle" in calls[1][1]
    assert dialogue_view(db, *key)["messages"][-1]["deliveredRunId"] == runs[1].id


def test_stop_cancels_queued_and_prevents_restart(runtime):
    db, _ = runtime
    key, tasks = team(db)
    run_id, = enqueue_ready_group_tasks(db)
    app.dependency_overrides[get_db] = lambda: db
    try:
        path = f"/sessions/{key[0]}/groups/{key[1]}/dialogue"
        client = TestClient(app)
        body = dict(kind="stop", revision=dialogue_view(db, *key)["revision"])
        response = client.post(path, json=body)
        assert response.status_code == 200 and response.json()["stopped"]
    finally:
        app.dependency_overrides.pop(get_db)
    db.expire_all()
    assert db.get(TaskRun, run_id).state == "interrupted"
    assert not has_pending_automatic_groups(db)
    assert not enqueue_ready_group_tasks(db)
    with pytest.raises(TaskRunLifecycleError):
        create_task_run(db, tasks[0].id, retry_of_run_id=run_id)


@pytest.mark.parametrize("answer,write", [
    (act("delegate", "stranger", "edit"), False),
    (act("ask", "user", "verify"), True),
    ('AGENTHUB_ACTION {"kind":"delegate","to":"bravo","text":"patch","target":"other"}', False),
])
def test_fail_closed(runtime, monkeypatch, answer, write):
    db, source = runtime
    key, _ = team(db)
    simulate(monkeypatch, source, [(answer, write)])
    runs = dispatch(db)
    assert len(runs) == 1 and runs[0].error_code == "WORKER_ACTION_REJECTED", states(runs)
    view = dialogue_view(db, *key)
    assert not view["waiting"] and len(view["tasks"]) == 2 and not view["messages"]


def test_cycle_rejected_parent_waits_then_retry(runtime, monkeypatch):
    db, source = runtime
    key, tasks = team(db)
    calls = simulate(monkeypatch, source, [(act("delegate", "bravo", "Child"), False),
                                          (act("delegate", "alpha", "Cycle"), False),
                                          (act("reply", "parent", "fixed"), True),
                                          ("ok", True), ("ok", True)])
    runs = dispatch(db)
    assert len(runs) == 2 and runs[1].error_code == "WORKER_ACTION_REJECTED", states(runs)
    assert dialogue_view(db, *key)["waiting"][tasks[0].id]["kind"] == "child"
    assert not enqueue_ready_group_tasks(db)
    create_task_run(db, runs[1].task_id, retry_of_run_id=runs[1].id)
    runs = dispatch(db)
    assert len(runs) == 5 and runs[-1].state == "completed", states(runs)
    assert "fixed" in calls[3][1]


def test_strict_output_and_unselected_group():
    from types import SimpleNamespace
    from app.worker_dialogue import worker_output

    text = act("ask", "user", "Which button?")
    assert not worker_output(SimpleNamespace(worker_dialogue=False), text)
    enabled = SimpleNamespace(worker_dialogue=True)
    assert not worker_output(enabled, "Example: " + text)
    assert worker_output(enabled, text + "\n" + text)["workerAction"]["invalid"]
    assert worker_output(enabled, text)["workerAction"]["kind"] == "ask"


def test_http_group_pending_inbox_and_stale_revision(runtime, monkeypatch):
    db, _ = runtime
    session = db.exec(select(Session)).one()
    a, b = pair(db)
    bindings = {p.mention_alias: {"profileId": p.id, "mode": "frontend"} for p in (a, b)}
    monkeypatch.setattr("app.routes.messages.schedule_task_run_execution", lambda *_: None)
    app.dependency_overrides[get_db] = lambda: db
    try:
        client = TestClient(app)
        path = f"/sessions/{session.id}"
        res = client.post(path + "/messages", json={
            "botMode": "coordinated", "contentMd": "@alpha @bravo for demo app change button to Continue",
            "context": {"botBindings": bindings, "interactiveGroup": True, "_workerDialogue": {"stopped": True}},
        })
        assert res.status_code == 201, res.text
        path += "/groups/" + res.json()["id"]
        data = client.get(path + "/dialogue").json()
        assert not data["stopped"] and len(data["tasks"]) == 2
        task = data["tasks"][1]
        assert task["alias"] == "bravo" and not task["runId"]
        body = {"kind": "instruct", "revision": data["revision"], "taskId": task["id"], "text": "Use blue"}
        assert client.post(path + "/dialogue", json={**body, "text": "platform maintenance"}).status_code == 409
        receipt = client.post(path + "/dialogue", json=body)
        assert receipt.status_code == 200 and len(receipt.json()["tasks"]) == 2
        assert receipt.json()["messages"][-1]["to"] == task["id"]
        assert client.post(path + "/dialogue", json=body).status_code == 409
        assert client.get(path + "/timeline").status_code == 200
    finally:
        app.dependency_overrides.pop(get_db)


def test_six_task_limit_and_parent_depth(runtime):
    from app.worker_dialogue import DialogueError, _load, _spawn
    from test_custom_agents import save

    db, _ = runtime
    pair(db)
    for name in ("charlie", "delta"):
        save(db, mention_alias=name)
    msg = Message(session_id=db.exec(select(Session)).one().id, sender_type="user",
                  content_md="@alpha @bravo @charlie @delta change demo app button",
                  context_json='{"interactiveGroup":true}')
    db.add(msg)
    db.commit()
    a, b, c, d = plan_for_message(db, msg, msg.content_md)
    _, _, summary, tasks = _load(db, msg.session_id, msg.id)
    first = _spawn(db, tasks, summary, a, b, "delegate", "First")
    second = _spawn(db, tasks, summary, first, c, "delegate", "Second")
    with pytest.raises(DialogueError, match="六个"):
        _spawn(db, tasks, summary, a, d, "delegate", "Seventh")
    with pytest.raises(DialogueError, match="两层"):
        _spawn(db, {k: t for k, t in tasks.items() if k != b.id}, summary, second, d, "delegate", "Third")
    db.rollback()
