"""Direct, bounded room @ conversations. No live model or project is used."""
import json

import pytest
from sqlmodel import select

from app.models import AgentProfileDraft, Task, TaskRun
from test_bot_usage import endpoint, set_limit
from test_custom_agents import save
from test_group_auto_execution import runtime
from test_room_teams import protocol, setup_room


def prepare(client, room, data, text="@alpha 请检查搜索", **extra):
    version = client.get(room).json()["room"]["version"]
    body = dict(version=version, text=text, members=data["members"], maxTurns=5)
    body.update(extra)
    preview = client.post(room + "/threads", json=body)
    assert preview.is_success, preview.text
    return {**body, "ticket": preview.json()["ticket"], "confirm": True}, preview.json()


def start(client, room, data, text="@alpha 请检查搜索", **extra):
    body, _ = prepare(client, room, data, text, **extra)
    response = client.post(room + "/threads", json=body)
    assert response.is_success, response.text
    assert client.post(room + "/threads", json=body).status_code == 409
    return client.get(room).json()


def test_addressed_peer_chain_uses_real_recipients_and_folds_duplicate_edges(runtime, monkeypatch):
    db, _ = runtime
    client, room, data = setup_room(db, monkeypatch, text="PRIVATE_OTHER_THREAD")
    calls = protocol(monkeypatch, [
        ("send", "all", "看一下取消逻辑 @bravo @bravo"),
        ("send", "all", "@alpha 请确认序列号"),
        ("send", "all", "已处理 @bravo"),
    ])
    body, preview = prepare(client, room, data)
    assert not calls and preview["starters"] == [data["members"][0]]
    assert client.post(room + "/threads", json=body).is_success
    assert client.post(room + "/threads", json=body).status_code == 409
    view = client.get(room).json()
    assert view["team"]["status"] == "completed" and view["team"]["reason"]
    assert [c[0] for c in calls] == ["codex", "claude", "codex"]
    assert "取消逻辑" in calls[1][3] and "序列号" in calls[2][3]
    assert all("PRIVATE_OTHER_THREAD" not in c[3] and "PRIVATE_MEMORY" not in c[3] for c in calls)
    items = [p for p in view["posts"] if p.get("threadId")]
    assert [p["kind"] for p in items] == ["user", "turn", "turn", "turn"]
    assert all(p["threadId"] == items[0]["threadId"] for p in items)
    assert [p["parentId"] for p in items[1:]] == [p["id"] for p in items[:-1]]
    assert not db.exec(select(Task)).all() and not db.exec(select(TaskRun)).all()


def test_six_same_role_members_queue_only_the_named_subset(runtime, monkeypatch):
    db, _ = runtime
    client, room, data = setup_room(db, monkeypatch)
    for alias in ["charlie", "delta", "echo", "foxtrot"]:
        data["members"].append(save(db, mention_alias=alias, display_name=alias).id)
    assert client.put(room, json=dict(name="开发", members=data["members"], version=data["version"])).is_success
    calls = protocol(monkeypatch, [
        ("send", "all", "请 @foxtrot 和 @bravo 核对"),
        ("delegate", "delta", "核对顺序"),
        ("send", "all", "请 @delta 补充意见"),
        ("finish", "all", "建议按序号过滤"),
    ])
    result = start(client, room, data)
    turns = [p for p in result["posts"] if p["kind"] == "turn"]
    assert result["team"]["status"] == "completed" and len(calls) == 4
    assert [p["bot"]["alias"] for p in turns] == ["alpha", "foxtrot", "bravo", "delta"]
    assert "核对顺序" in calls[-1][3] and "补充意见" in calls[-1][3]
    assert not db.exec(select(TaskRun)).all()


def test_followup_reuses_only_ancestors_and_fork_gets_just_the_selected_post(runtime, monkeypatch):
    db, _ = runtime
    client, room, data = setup_room(db, monkeypatch, text="UNRELATED")
    calls = protocol(monkeypatch, [
        ("finish", "all", "FIRST_ANSWER"), ("finish", "all", "OTHER_ANSWER"),
        ("finish", "all", "SECOND_ANSWER"), ("finish", "all", "BRANCHED"),
        ("finish", "all", "BACK_TO_ORIGINAL"),
    ])
    initial = start(client, room, data, "@alpha ORIGINAL_REQUEST")
    root = initial["posts"][-1]
    assert len(calls) == 1
    start(client, room, data, "@bravo OTHER_TOPIC")
    followup = start(client, room, data, "@bravo FOLLOWUP", parentId=root["id"])
    second = followup["posts"][-1]
    assert root["threadId"] == second["threadId"]
    assert "FIRST_ANSWER" in calls[2][3] and "ORIGINAL_REQUEST" in calls[2][3]
    assert "OTHER_" not in calls[2][3] and "UNRELATED" not in calls[2][3]
    branched = start(client, room, data, "@alpha FORK_REQUEST", parentId=root["id"], branch=True)
    assert branched["posts"][-1]["threadId"] != root["threadId"]
    assert all(t not in calls[3][3] for t in ("ORIGINAL_REQUEST", "OTHER_TOPIC", "FOLLOWUP", "SECOND_ANSWER"))
    assert "FIRST_ANSWER" in calls[3][3]
    start(client, room, data, "@alpha FINISH_CHECK", parentId=second["id"])
    assert "SECOND_ANSWER" in calls[4][3] and "BRANCHED" not in calls[4][3]
    assert "FORK_REQUEST" not in calls[4][3] and "OTHER_TOPIC" not in calls[4][3]


def test_quoted_mentions_emails_and_nonparticipants_cannot_dispatch(runtime, monkeypatch):
    db, _ = runtime
    client, room, data = setup_room(db, monkeypatch)
    calls = protocol(monkeypatch, [("send", "all", "x@bravo.io、" + chr(96) + "@bravo" + chr(96) + "\n> @bravo\n「@bravo」")])
    base = dict(version=data["version"], members=data["members"], maxTurns=2)
    for fields in (
        dict(text="「@alpha」"), dict(text="> @alpha"), dict(text="@unknown"),
        dict(text="@bravo", members=data["members"][:1]), dict(text="@alpha", branch=True),
        dict(text="@alpha", parentId="not-a-post"), dict(text="@alpha @bravo", maxTurns=1),
        dict(text="@alpha", members=[data["members"][0]] * 2), dict(text="@alpha password=FAKE_EXAMPLE"),
    ):
        assert client.post(room + "/threads", json={**base, **fields}).is_error
    result = start(client, room, data, "@alpha " + chr(96) + "@bravo" + chr(96))
    assert result["team"]["status"] == "completed" and len(calls) == 1


def test_unstructured_answer_is_visible_but_cannot_wake_a_peer(runtime, monkeypatch):
    from test_room_coding import FakeCodexProcess, SubprocessCodexRunner

    db, _ = runtime
    client, room, data = setup_room(db, monkeypatch)
    peers = protocol(monkeypatch, [("finish", "all", "unexpected")])
    text = "建议参照 @bravo 的输入格式。"

    def plain(self, command, cwd, **options):
        return FakeCodexProcess(stdout=json.dumps({
            "type": "item.completed", "item": {"type": "agent_message", "text": text}
        }) + '\n{"type":"turn.completed"}\n')

    monkeypatch.setattr(SubprocessCodexRunner, "start", plain)
    result = start(client, room, data)
    assert not peers and result["team"]["status"] == "completed"
    assert [p["text"] for p in result["posts"] if p["kind"] == "turn"] == [text]


def test_shared_session_budget_blocks_peer_and_forks(runtime, monkeypatch):
    db, _ = runtime
    client, room, data = setup_room(db, monkeypatch)
    set_limit(client, room, maxCalls=1)
    calls = protocol(monkeypatch, [("send", "all", "请 @bravo 复核")])
    response = start(client, room, data)
    assert response["team"]["status"] == "limited" and len(calls) == 1
    assert client.get(endpoint(room)).json()["remaining"] == 0
    parent = next(post for post in response["posts"] if post.get("threadId"))
    exhausted = dict(text="@alpha 再检查", version=response["room"]["version"], members=data["members"],
                     maxTurns=2, parentId=parent["id"], branch=True)
    assert client.post(room + "/threads", json=exhausted).status_code == 409
    assert len(calls) == 1


def test_mention_gaps_and_fenced_code_are_not_authorization():
    from app.room_threads import mentions
    members = [{"id": "a", "alias": "alpha"}, {"id": "b", "alias": "bravo"}]
    for block in ["~~~ts\n@bravo\n~~~", "```js\n@bravo", "\\@bravo", "> @bravo", "    @bravo"]:
        assert mentions("@alpha 看代码\n" + block, members) == ["a"]


@pytest.mark.parametrize("condition", ["limit", "forbidden", "changed", "stop", "revoked"])
def test_call_guard_stops_before_another_model_starts(runtime, monkeypatch, condition):
    db, _ = runtime
    client, room, data = setup_room(db, monkeypatch)
    members = data["members"][:1] if condition == "forbidden" else data["members"]

    def interrupt(_):
        if condition == "stop":
            team = client.get(room).json()["team"]
            assert client.post(room + "/teams/" + team["id"], json={"version": 1, "action": "stop"}).is_success
        if condition == "revoked":
            db.get(AgentProfileDraft, data["members"][1]).status = "disabled"
            db.commit()
    calls = protocol(monkeypatch, [("send", "all", "@bravo LATE")], interrupt)
    body, _ = prepare(client, room, data, members=members, maxTurns=1 if condition == "limit" else 4)
    if condition == "changed":
        assert client.post(room + "/threads", json={**body, "maxTurns": 3}).status_code == 409
        assert not calls
        return
    assert client.post(room + "/threads", json=body).is_success
    team = client.get(room).json()["team"]
    assert len(calls) == 1 and team["status"] == {"limit": "limited", "stop": "stopped"}.get(condition, "failed")
    if condition != "limit":
        assert "LATE" not in client.get(room).text


def test_recipient_order_and_operator_answer_return_to_the_same_thread(runtime, monkeypatch):
    db, _ = runtime
    client, room, data = setup_room(db, monkeypatch)
    calls = protocol(monkeypatch, [
        ("ask", "user", "需要哪种测试？"), ("finish", "all", "收到"), ("finish", "all", "补充风险")
    ])
    result = start(client, room, data, "@bravo @alpha @bravo 给出意见")
    assert result["team"]["status"] == "waiting" and len(calls) == 1
    answer = dict(version=result["room"]["version"], action="answer", text="使用边界测试")
    assert client.post(room + "/teams/" + result["team"]["id"], json=answer).is_success
    assert [c[0] for c in calls] == ["claude", "claude", "codex"]
    view = client.get(room).json()
    posts = [p for p in view["posts"] if p.get("threadId")]
    assert [p["kind"] for p in posts] == ["user", "turn", "intervention", "turn", "turn"]
    assert len({p["threadId"] for p in posts}) == 1 and "使用边界测试" in calls[2][3]
