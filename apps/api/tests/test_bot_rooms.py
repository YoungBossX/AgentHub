import json
import subprocess
from types import SimpleNamespace
import pytest
from sqlmodel import Session as DbSession, select

from app.models import Agent, BotRoom, BotRoomPost, Message, Task, TaskRun, Session
from app import room_actions
from app.routes import bot_rooms
from app.planning import plan_for_message
from app.planner_providers import ClaudeCliPlannerProvider, _openai_responses_payload, _anthropic_messages_payload
from app.task_runs import create_task_run, metrics_for_run
from test_group_auto_execution import runtime
from test_custom_agents import save
from test_session_organization import organization, delete_request


@pytest.fixture
def rooms(organization):
    client, engine, ids = organization
    with DbSession(engine) as db:
        for role in ("frontend", "backend", "qa", "orchestrator"):
            db.add(Agent(name=role, role=role, adapter_type="scripted_mock", provider="local"))
        db.commit()
    base = "/sessions/" + ids["sessions"][0] + "/bot-rooms"
    bots = {b["alias"]: b["id"] for b in client.get(base).json()["bots"]}
    data = {"name": "搜索", "members": [bots["frontend"], bots["qa"]]}
    room = client.post(base, json=data).json()["room"]
    return client, engine, ids, base, bots, room


def test_persist_rename_and_isolate(rooms):
    client, engine, ids, base, bots, room = rooms
    url = base + "/" + room["id"]
    data = {"name": "重构", "version": room["version"], "members": [bots["qa"], bots["backend"]]}
    assert client.put(url, json=data).is_success
    assert client.put(url, json=data).status_code == 409
    assert client.get(url.replace(ids["sessions"][0], ids["sessions"][1])).status_code == 404
    assert client.get(base).json()["rooms"][0]["members"] == data["members"]
    assert len(client.get(url).json()["posts"]) == 2
    for members in [["unknown", bots["qa"]], [bots["qa"]] * 2, [bots["qa"]]]:
        assert client.post(base, json={"name": "其他", "members": members}).is_error
    with DbSession(engine) as db:
        assert not db.exec(select(Task)).all()
        assert len(db.exec(select(Message)).all()) == 3
    sid = ids["sessions"][0]
    assert client.patch(f"/sessions/{sid}/organization", json={"archived": True}).is_success
    assert client.get(url).status_code == 404
    assert client.request("DELETE", f"/sessions/{sid}", json=delete_request(client, ids)).is_success
    with DbSession(engine) as db:
        assert not db.exec(select(BotRoom)).all()
        assert not db.exec(select(BotRoomPost)).all()


def test_local_mentions_quotes_and_confirmed_reply(rooms, monkeypatch):
    client, engine, _, base, bots, room = rooms
    calls = []

    def generate(payload):
        calls.append(payload)
        return SimpleNamespace(status="succeeded", planner_source="real_llm", raw_output='{"answer":"按请求序号检查。"}')

    provider = SimpleNamespace(provider_id="fixture", planner_source="real_llm", create_plan=generate)
    monkeypatch.setattr(room_actions, "resolve_planner_provider", lambda *a, **kw: provider)
    monkeypatch.setattr(room_actions, "select_no_tool_planner", lambda *a: ({"provider_id":"fixture"}, {}, None, "key"))
    url = base + "/" + room["id"]
    first = {"version": room["version"], "text": "原问题"}
    assert client.post(url + "/posts", json={**first, "text": "@backend 问题"}).status_code == 400
    post = client.post(url + "/posts", json=first).json()
    assert client.post(url + "/posts", json=first).status_code == 409
    other = client.post(base, json={"name": "其他", "members": room["members"]}).json()["room"]
    question = {**first, "text": "@qa @frontend 检查竞态", "quoteId": post["post"]["id"]}
    assert client.post(base + "/" + other["id"] + "/posts", json=question).status_code == 400
    result = client.post(url + "/posts", json={**question, "version": post["room"]["version"]}).json()
    assert result["post"]["quote"]["text"] == "原问题"
    data = {"version": result["room"]["version"], "postId": result["post"]["id"], "botId": bots["qa"]}
    assert client.post(url + "/reply", json={**data, "botId": bots["backend"]}).is_error
    preview = client.post(url + "/reply", json=data).json()
    assert not calls and preview["provider"] == "fixture"
    assert set(preview["preview"]["member"]) == {"name", "alias", "role"}
    confirmed = {**data, "ticket": preview["ticket"], "confirm": True}
    answer = client.post(url + "/reply", json=confirmed).json()
    assert answer["post"]["text"] == "按请求序号检查。"
    assert client.post(url + "/reply", json=confirmed).is_error
    assert calls == [{"agentToolPolicy": "planner_no_tools", "roomQuestion": preview["preview"]}]
    assert len(client.get(url).json()["posts"]) == 4
    with DbSession(engine) as db:
        assert not db.exec(select(Task)).all()


def test_confirm_transfer_same_role_preserves_task_and_start_uses_new_bot(runtime):
    db, _ = runtime
    sid = db.exec(select(Session)).one().id
    a, b = save(db, mention_alias="anna"), save(db, mention_alias="ben")
    room = bot_rooms.create(sid, bot_rooms.RoomInput(name="组", members=[a.id, b.id]), db)["room"]
    msg = Message(session_id=sid, sender_type="user", content_md="@anna change the demo app heading to Orchard",
                  context_json=json.dumps({"_botMode": "direct"}))
    db.add(msg)
    db.commit()
    task, = plan_for_message(db, msg, msg.content_md)
    tid = task.id
    choice, = bot_rooms.choices(sid, room["id"], db)
    assert choice["targets"] == [b.id]
    data = bot_rooms.Transfer(taskId=tid, version=room["version"], botId=b.id,
                              revision=choice["revision"], confirm=False)
    from fastapi import HTTPException
    with pytest.raises(HTTPException):
        bot_rooms.transfer(sid, room["id"], data, db)
    db.rollback()
    data.confirm = True
    before = task.plan_json
    task.plan_json = json.dumps({**json.loads(before), "nativeSession": "new"})
    db.commit()
    assert not bot_rooms.choices(sid, room["id"], db)
    with pytest.raises(HTTPException):
        bot_rooms.transfer(sid, room["id"], data, db)
    db.rollback()
    task.plan_json = before
    db.commit()
    bot_rooms.transfer(sid, room["id"], data, db)
    assert not db.exec(select(TaskRun)).all()
    assert task.status == "pending" and json.loads(task.plan_json)["agentProfileId"] == b.id
    assert db.exec(select(Task)).one().id == tid
    run = create_task_run(db, tid)
    assert metrics_for_run(run)["agentSelection"]["customProfile"]["id"] == b.id
    assert not bot_rooms.choices(sid, room["id"], db)


def test_disabled_member_and_private_content_cannot_be_sent(rooms):
    client, engine, _, base, bots, room = rooms
    url = base + "/" + room["id"]
    message = {"version": room["version"], "text": "@qa sk-" + "x" * 24}
    posted = client.post(url + "/posts", json=message).json()
    question = dict(postId=posted["post"]["id"], botId=bots["qa"], version=posted["room"]["version"])
    assert client.post(url + "/reply", json=question).status_code == 400
    with DbSession(engine) as db:
        db.get(Agent, bots["qa"]).enabled = False
        db.commit()
    assert client.post(url + "/reply", json=question).status_code == 409
    assert client.post(url + "/posts", json={"text":"@qa 消息", "version":question["version"]}).status_code == 400
    assert client.post(url + "/posts", json={"text":"普通消息", "version":question["version"], "kind":"answer"}).status_code == 422


def test_room_reply_transport_is_text_only_and_disables_tools():
    payload = {"agentToolPolicy": "planner_no_tools", "roomQuestion": {"message": "LOCAL_SAMPLE"}}

    def run(command, *, timeout, input_text):
        assert "LOCAL_SAMPLE" in input_text and "LOCAL_SAMPLE" not in str(command)
        assert all(flag in command for flag in ("--strict-mcp-config", "--safe-mode", "--no-session-persistence"))
        assert all(command[command.index(flag) + 1] == "" for flag in ("--tools", "--allowedTools"))
        output = json.dumps({"type": "result", "result": json.dumps({"answer": "检查序号"})})
        return subprocess.CompletedProcess(command, 0, stdout=output, stderr="")

    provider = ClaudeCliPlannerProvider(command_runner=SimpleNamespace(run=run))
    assert room_actions.Answer.model_validate_json(provider.create_plan(payload).raw_output).answer == "检查序号"
    schema = _openai_responses_payload("model", payload)["text"]["format"]["schema"]
    assert schema["required"] == ["answer"] and not schema["additionalProperties"]
    assert _anthropic_messages_payload("model", payload)["tools"][0]["input_schema"] == schema
