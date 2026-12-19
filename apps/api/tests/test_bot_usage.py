"""Usage attribution and SQLite budget reservations across independent entry points."""

from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace

import pytest
from sqlmodel import Session as DB, select

from app.models import BotBudget, BotServiceCall, Session, TaskRun
from app.task_runs import create_task_run, TaskRunLifecycleError
from test_custom_agents import task
from test_group_auto_execution import runtime
from test_room_coding import project_room, simulate
from test_room_teams import setup_room, protocol, launch


def endpoint(url):
    return url.split("/bot-rooms")[0] + "/bot-usage"


def set_limit(client, url, version=0, **limits):
    result = client.put(endpoint(url), json=dict(version=version, limits=limits))
    assert result.status_code == 200, result.text
    return result.json()


@pytest.mark.parametrize(
    "request_text",
    [
        "@orchestrator build a login page for the demo app",
        "@frontend @qa for demo app change button to Open Search",
    ],
)
def test_budget_pause_explains_model_planning_without_fallback(runtime, monkeypatch, request_text):
    from app.config import Settings
    from app.models import Message, Task
    from app.planner_providers import ClaudeCliPlannerProvider

    db, _ = runtime
    client, url, _ = setup_room(db, monkeypatch)
    sid = db.exec(select(Session)).one().id
    set_limit(client, url, maxCalls=0)
    provider = ClaudeCliPlannerProvider(
        command_runner=SimpleNamespace(
            run=lambda *a, **k: pytest.fail("Budgeted planner attempted to start a process")
        )
    )
    for module in ("planning", "group_planner"):
        monkeypatch.setattr("app." + module + ".resolve_planner_provider", lambda *a, **kw: provider)
        monkeypatch.setattr("app." + module + ".get_settings", lambda: Settings(llm_planner_enabled=True))
    response = client.post(f"/sessions/{sid}/messages", json=dict(contentMd=request_text, botMode="coordinated"))
    assert response.status_code == 201, response.text
    assert not db.exec(select(Task)).all() and not db.exec(select(BotServiceCall)).all()
    reply = db.exec(select(Message).where(Message.sender_type == "orchestrator")).one()
    assert "预算" in reply.content_md and "用量与预算" in reply.content_md


def test_limits_version_and_missing_measurements(runtime, monkeypatch):
    db, _ = runtime
    client, url, data = setup_room(db, monkeypatch)
    budget = set_limit(client, url, maxCalls=2)
    assert budget["version"] == 1 and budget["remaining"] == 2
    assert client.put(endpoint(url), json=dict(version=0, limits={})).status_code == 409
    for limits in [{"maxCalls": -1}, {"maxCalls": True}, {"pauseAtUsd": -1}, {"pauseAtTokens": 0}, {"extend": 50}]:
        assert client.put(endpoint(url), json=dict(version=1, limits=limits)).status_code == 422
    calls = protocol(monkeypatch, [("delegate", "bravo", "Check"), ("reply", "parent", "OK")])
    client.post(url + "/teams", json=launch(client, url, data))
    history = client.get(url).json()
    assert len(calls) == 2 and history["team"]["status"] == "limited"
    usage = client.get(endpoint(url)).json()
    assert usage["dispatches"] == 2 and usage["remaining"] == 0 and usage["blocked"]
    assert usage["tokens"] == {"known": 2, "unknown": 0, "sum": 240}
    assert usage["usd"] == {"known": 1, "unknown": 1, "sum": 0.08} and not usage["billingVerified"]
    assert {bot["id"] for bot in usage["bots"]} == set(data["members"])
    assert all(item["kind"] == "discussion" for item in usage["recent"])
    assert "PRIVATE_MEMORY" not in str(usage) and "Check" not in str(usage)
    assert set_limit(client, url, 1, pauseAtUsd=2)["blocked"]
    assert set_limit(client, url, 2, pauseAtTokens=240)["blocked"]
    assert not set_limit(client, url, 3, pauseAtTokens=241)["blocked"]


def test_service_reservation_accounts_for_failure_and_refuses_again(runtime, monkeypatch):
    from app import room_actions

    db, _ = runtime
    client, url, data = setup_room(db, monkeypatch, text="@alpha 检查")
    set_limit(client, url, maxCalls=1)
    calls = []

    def generate(payload):
        calls.append(payload)
        raise RuntimeError("provider_failure_content")

    provider = SimpleNamespace(provider_id="fixture", planner_source="real_llm", create_plan=generate)
    monkeypatch.setattr(room_actions, "resolve_planner_provider", lambda *a, **k: provider)
    monkeypatch.setattr(
        room_actions, "select_no_tool_planner", lambda *a: ({"provider_id": "fixture"}, {}, None, "key")
    )
    request = {"version": data["version"], "postId": data["postId"], "botId": data["members"][0]}
    for expected in (502, 409):
        ticket = client.post(url + "/reply", json=request).json()["ticket"]
        response = client.post(url + "/reply", json={**request, "confirm": True, "ticket": ticket})
        assert response.status_code == expected
    view = client.get(endpoint(url)).json()
    assert len(calls) == 1 and view["dispatches"] == 1 and view["recent"][0]["state"] == "failed"
    assert view["bots"][0]["id"] == request["botId"] and view["bots"][0]["name"] == "@alpha"
    assert view["recent"][0]["adapter"] == "planner"
    assert "provider_failure_content" not in str(view) and view["tokens"]["sum"] is None


def test_service_and_task_compete_for_one_slot(runtime, monkeypatch):
    from threading import Barrier
    from app.bot_usage import call_service, BudgetExceeded
    from app.models import AgentProfileDraft

    db, _ = runtime
    client, url, data = setup_room(db, monkeypatch)
    sid = db.exec(select(Session)).one().id
    assignment = task(db, db.get(AgentProfileDraft, data["members"][0])).id
    set_limit(client, url, maxCalls=1)
    engine = db.get_bind()
    gate = Barrier(2, timeout=10)
    sends = []
    provider = SimpleNamespace(create_plan=lambda _: sends.append(True), planner_source="real_llm")

    def compete(kind):
        with DB(engine) as connection:
            gate.wait()
            try:
                if kind == "task":
                    create_task_run(connection, assignment)
                else:
                    call_service(connection, sid, "summary", "coordinator", provider, {})
                return True
            except (BudgetExceeded, TaskRunLifecycleError) as exc:
                assert "预算" in str(exc)
                return False

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(compete, ("task", "service"))) == [False, True]
    view = client.get(endpoint(url)).json()
    assert view["dispatches"] == 1 and view["blocked"]
    assert len(sends) + len(db.exec(select(TaskRun)).all()) == 1


def test_two_simultaneous_claims_share_last_slot(runtime, monkeypatch):
    from app.bot_usage import call_service, BudgetExceeded

    db, _ = runtime
    client, url, data = setup_room(db, monkeypatch)
    sid = db.exec(select(Session)).one().id
    set_limit(client, url, maxCalls=1)
    engine = db.get_bind()
    calls = []

    def generate(_):
        calls.append(True)
        return SimpleNamespace(status="succeeded", provider_usage={"tokenTotal": 0, "estimatedCostUsd": 0})

    provider = SimpleNamespace(create_plan=generate, planner_source="real_llm")

    def send(_):
        with DB(engine) as other:
            try:
                call_service(other, sid, "planner", "coordinator", provider, {})
                return True
            except BudgetExceeded:
                return False

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(send, range(2))) == [False, True]
    assert len(calls) == 1
    usage = client.get(endpoint(url)).json()
    assert usage["usd"] == {"sum": 0, "known": 1, "unknown": 0}
    assert usage["tokens"]["sum"] == 0 and usage["active"] == 0


def test_group_budget_atomic_and_task_receipts_not_double_counted(runtime, tmp_path, monkeypatch):
    db, client, url, data, root, _ = project_room(runtime, tmp_path, monkeypatch)
    calls = simulate(monkeypatch)
    set_limit(client, url, maxCalls=1)
    assert client.post(url + "/coding", json=data).status_code == 409
    assert not calls and not db.exec(select(TaskRun)).all()
    set_limit(client, url, 1, maxCalls=2)
    from test_room_coding import submit, run

    submit(client, url, data)
    view = client.get(endpoint(url)).json()
    assert view["active"] == 2 and view["dispatches"] == 2 and view["blocked"]
    run(db)
    view = client.get(endpoint(url)).json()
    assert view["dispatches"] == 2 and view["active"] == 0 and len(calls) == 2
    assert {item["kind"] for item in view["recent"]} == {"split"}
    assert view["tokens"]["sum"] == 117 and view["usd"]["sum"] == 0.02


def test_budget_blocks_direct_then_releases(runtime, monkeypatch):
    from app.models import AgentProfileDraft

    db, _ = runtime
    client, url, data = setup_room(db, monkeypatch)
    sid = db.exec(select(Session)).one().id
    profile = db.get(AgentProfileDraft, data["members"][0])
    assignment = task(db, profile)
    set_limit(client, url, maxCalls=0)
    with pytest.raises(TaskRunLifecycleError, match="预算"):
        create_task_run(db, assignment.id)
    db.rollback()
    assert not db.exec(select(TaskRun)).all()
    set_limit(client, url, 1, maxCalls=1)
    run = create_task_run(db, assignment.id)
    assert client.get(endpoint(url)).json()["recent"][0]["id"] == run.id
    assert db.get(BotBudget, sid).version == 2


def test_service_in_flight_blocks_deletion_then_removes_only_owner_receipts(runtime, monkeypatch):
    from app.bot_usage import call_service

    db, _ = runtime
    client, url, _ = setup_room(db, monkeypatch)
    owner = db.exec(select(Session)).one()
    other = Session(
        workspace_id=owner.workspace_id,
        title="Separate",
        bound_branch="other",
        worktree_path=owner.worktree_path + "-other",
    )
    db.add(other)
    db.commit()
    sid, other_id = owner.id, other.id
    path = url.split("/bot-rooms")[0]
    set_limit(client, url, maxCalls=1)
    set_limit(client, "/sessions/" + other_id, maxCalls=2)

    def remove():
        session = db.get(Session, sid, populate_existing=True)
        return client.request(
            "DELETE",
            path,
            json=dict(
                workspaceId=session.workspace_id,
                confirm=True,
                expectedTitle=session.title,
                expectedUpdatedAt=session.updated_at.isoformat(),
            ),
        )

    def generate(payload):
        assert client.get(endpoint(url)).json()["active"] == 1
        assert remove().status_code == 409
        assert client.patch(path + "/organization", json={"archived": True}).status_code == 409
        return SimpleNamespace(status="succeeded")

    provider = SimpleNamespace(create_plan=generate, planner_source="real_llm")
    call_service(db, sid, "planner", "coordinator", provider, {})
    provider.create_plan = lambda payload: SimpleNamespace(status="succeeded")
    call_service(db, other_id, "summary", "coordinator", provider, {})
    assert remove().is_success
    db.expire_all()
    assert client.get(endpoint(url)).status_code == 404
    assert db.exec(select(BotBudget.id)).all() == [other_id]
    assert db.exec(select(BotServiceCall.session_id)).all() == [other_id]


def test_budget_blocks_summary_without_marking_completed_tasks_failed(runtime, monkeypatch):
    import asyncio
    from app.group_summaries import execute_group_summary, prepare_group_summary, public_group_summary
    from test_group_result_summary import native, settled, summaries

    db, _ = runtime
    group = settled(db)
    client, url, _ = setup_room(db, monkeypatch)
    set_limit(client, url, maxCalls=0)
    native(db, group, monkeypatch)
    provider = SimpleNamespace(
        planner_source="real_llm", create_plan=lambda _: pytest.fail("Blocked summary attempted to call a model")
    )
    monkeypatch.setattr("app.group_summaries.resolve_planner_provider", lambda *a, **kw: provider)
    job = prepare_group_summary(db, group)
    asyncio.run(execute_group_summary(db.get_bind(), job))
    message = summaries(db)[0]
    receipt = public_group_summary(db, message)
    assert receipt["evidence"]["outcome"] == "completed"
    assert receipt["errorCode"] == "GROUP_SUMMARY_BUDGET_EXCEEDED"
    assert "用量与预算" in message.content_md and "任务组执行已完成" in message.content_md
    assert not db.exec(select(BotServiceCall)).all()
