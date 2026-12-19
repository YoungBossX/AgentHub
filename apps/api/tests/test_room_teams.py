"""Exercises the real routes, database and adapters. Only the last process boundary is simulated."""

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session as DB, select

from app.bot_settings import BotSettings
from app.claude_code_adapter import SubprocessClaudeCodeRunner
from app.codex_adapter import SubprocessCodexRunner
from app.guardrails import evaluate_command
from app.main import app, get_db
from app.models import AgentProfileDraft, Session, Task, TaskRun
from test_codex_adapter import FakeCodexProcess
from test_custom_agents import save
from test_group_auto_execution import runtime


def setup_room(db, monkeypatch, *, text="分析旧搜索请求覆盖新结果", turns=5, **kwargs):
    sid = db.exec(select(Session)).one().id
    a = save(
        db,
        mention_alias="alpha",
        display_name="界面",
        bot_settings=BotSettings(duty="界面行为", memory="PRIVATE_MEMORY"),
        **kwargs,
    )
    b = save(
        db,
        mention_alias="bravo",
        display_name="复核",
        provider_id="local-claude-code-cli",
        tool_policy="claude_file_edit",
        **kwargs,
    )
    engine = db.get_bind()

    def provide():
        with DB(engine) as other:
            yield other

    monkeypatch.setitem(app.dependency_overrides, get_db, provide)
    client = TestClient(app)
    path = f"/sessions/{sid}/bot-rooms"
    members = [a.id, b.id]
    room = client.post(path, json=dict(name="开发", members=members)).json()["room"]
    url = path + "/" + room["id"]
    result = client.post(url + "/posts", json=dict(text=text, version=room["version"])).json()
    data = dict(version=result["room"]["version"], postId=result["post"]["id"], members=members, maxTurns=turns)
    return client, url, data


def launch(client, url, data):
    preview = client.post(url + "/teams", json=data)
    assert preview.status_code == 200, preview.text
    assert "PRIVATE_MEMORY" not in preview.text
    return {**data, "confirm": True, "ticket": preview.json()["ticket"]}


def protocol(monkeypatch, actions, during=None, unexpected_tool=False):
    calls = []

    def start(self, command, cwd, *, input_text, **kwargs):
        codex = isinstance(self, SubprocessCodexRunner)
        calls.append(("codex" if codex else "claude", command, cwd, input_text))
        assert not [p for p in Path(cwd).iterdir() if p.name != ".git"]
        if during:
            during(len(calls))
        item = actions[len(calls) - 1]
        if item is None:
            return FakeCodexProcess(returncode=1)
        kind, to, text, *extra = item
        message = dict(kind=kind, to=to, text=text)
        if extra:
            if isinstance(extra[0], dict):
                message.update(extra[0])
            else:
                message["assignments"] = extra[0]
        output = "AGENTHUB_ACTION " + json.dumps(message, ensure_ascii=False)
        usage = {
            "input_tokens": 100,
            "output_tokens": 20,
            "cache_read_input_tokens": 0,
            "cache_creation_input_tokens": 0,
        }
        rows = (
            [
                {"type": "item.completed", "item": {"type": "agent_message", "text": output}},
                {"type": "turn.completed", "usage": usage},
            ]
            if codex
            else [
                {"type": "result", "subtype": "success", "result": output, "usage": usage, "total_cost_usd": 0.08}
            ]
        )
        if unexpected_tool:
            rows.insert(
                0,
                (
                    {"type": "item.started", "item": {"type": "command_execution"}}
                    if codex
                    else {"type": "assistant", "message": {"content": [{"type": "tool_use", "name": "Read"}]}}
                ),
            )
        return FakeCodexProcess(stdout="".join(json.dumps(row) + "\n" for row in rows))

    for cls in (SubprocessCodexRunner, SubprocessClaudeCodeRunner):
        monkeypatch.setattr(cls, "start", start)
    return calls


@pytest.mark.parametrize("kind", ["ask", "delegate"])
def test_distinct_private_turns_and_return_to_sender(runtime, monkeypatch, kind):
    db, _ = runtime
    client, url, data = setup_room(db, monkeypatch)
    calls = protocol(
        monkeypatch,
        [
            (kind, "bravo", "Check ordering"),
            ("reply", "parent", "Add a generation"),
            ("finish", "all", "完成分析"),
        ],
    )
    confirmed = launch(client, url, data)
    assert not calls
    assert client.post(url + "/teams", json=confirmed).is_success
    result = client.get(url).json()
    assert result["team"]["status"] == "completed", result
    assert [c[0] for c in calls] == ["codex", "claude", "codex"]
    assert len({str(c[2]) for c in calls}) == 3
    assert "Check ordering" in calls[1][3] and "Add a generation" in calls[2][3]
    assert "PRIVATE_MEMORY" not in json.dumps(calls, default=str) and "Frozen custom behavior" not in str(calls)
    assert [p["bot"]["alias"] for p in result["posts"] if p["kind"] == "turn"] == ["alpha", "bravo", "alpha"]
    for provider, cmd, cwd, prompt in calls:
        assert prompt and prompt not in str(cmd)
        adapter = "codex" if provider == "codex" else "claude_code"
        assert evaluate_command(cmd, expected_cwd=cwd, expected_discussion=adapter).allowed
        assert not evaluate_command(cmd, expected_cwd=cwd).allowed
        assert not evaluate_command(cmd + ["--model", "x"], expected_cwd=cwd, expected_discussion=adapter).allowed
        if provider == "codex":
            assert cmd[cmd.index("--sandbox") + 1] == "read-only" and "shell_tool" in cmd
        else:
            assert cmd[cmd.index("--tools") + 1] == "" and "--no-session-persistence" in cmd
    assert client.post(url + "/teams", json=confirmed).is_error
    assert len(calls) == 3
    assert not db.exec(select(Task)).all() and not db.exec(select(TaskRun)).all()


def test_speaking_order_follows_group_not_random_profile_ids(runtime, monkeypatch):
    db, _ = runtime
    client, url, data = setup_room(db, monkeypatch)
    for members in (data["members"], list(reversed(data["members"]))):
        version = client.get(url).json()["room"]["version"]
        assert client.put(url, json=dict(version=version, name="开发", members=members)).is_success
        assert [m["id"] for m in client.get(url).json()["speakers"]] == members


def test_six_same_role_members_keep_their_identities_across_a_full_round(runtime, monkeypatch):
    db, _ = runtime
    client, url, data = setup_room(db, monkeypatch, turns=6)
    aliases = ["alpha", "bravo", "charlie", "delta", "echo", "foxtrot"]
    for alias in aliases[2:]:
        data["members"].append(save(db, mention_alias=alias, display_name=alias).id)
    edit = client.put(url, json=dict(name="开发", members=data["members"], version=data["version"]))
    data["version"] = edit.json()["room"]["version"]
    calls = protocol(monkeypatch, [("send", "all", name) for name in aliases[:-1]] + [("finish", "all", "完成")])
    assert client.post(url + "/teams", json={**data, "maxTurns": 5}).status_code == 400
    assert client.post(url + "/teams", json=launch(client, url, data)).is_success
    result = client.get(url).json()
    assert result["team"]["status"] == "completed"
    assert [c["botId"] for c in result["team"]["calls"]] == data["members"]
    assert len(calls) == 6
    for index, (provider, _, _, instruction) in enumerate(calls):
        if provider == "claude":
            instruction = json.loads(instruction)["message"]["content"][0]["text"]
        envelope = json.loads(instruction.rsplit("\n", 1)[-1])
        assert envelope["me"]["alias"] == aliases[index]
        assert [item["sender"] for item in envelope["priorTurns"]] == aliases[:index]
        assert envelope["callsRemainingIncludingThisOne"] == 6 - index


def test_human_pause_and_answer_only_once(runtime, monkeypatch):
    db, _ = runtime
    client, url, data = setup_room(db, monkeypatch)
    calls = protocol(
        monkeypatch, [("ask", "user", "支持旧版吗"), ("send", "all", "不支持旧版"), ("finish", "all", "同意")]
    )
    client.post(url + "/teams", json=launch(client, url, data))
    history = client.get(url).json()
    team = history["team"]
    assert team["status"] == "waiting" and len(calls) == 1
    control = url + "/teams/" + team["id"]
    action = {"action": "answer", "version": history["room"]["version"], "text": "Only modern"}
    assert client.post(control, json=action).is_success
    assert client.post(control, json=action).is_error
    assert len(calls) == 3 and "Only modern" in calls[1][3]
    assert client.get(url).json()["team"]["status"] == "completed"


@pytest.mark.parametrize("bad", [None, ("delegate", "outsider", "do it"), ("ask", "alpha", "self")])
def test_fail_closed_no_fallback_or_retry(runtime, monkeypatch, bad):
    db, _ = runtime
    client, url, data = setup_room(db, monkeypatch)
    calls = protocol(monkeypatch, [bad])
    client.post(url + "/teams", json=launch(client, url, data))
    assert client.get(url).json()["team"]["status"] == "failed"
    assert len(calls) == 1


def test_revoked_or_stale_consent(runtime, monkeypatch):
    db, _ = runtime
    client, url, data = setup_room(db, monkeypatch)
    calls = protocol(monkeypatch, [])
    confirmed = launch(client, url, data)
    assert client.post(url + "/teams", json={**confirmed, "maxTurns": 6}).is_error
    confirmed = launch(client, url, data)
    db.get(AgentProfileDraft, data["members"][1]).status = "disabled"
    db.commit()
    assert client.post(url + "/teams", json=confirmed).is_error
    assert not calls


@pytest.mark.parametrize(
    "answer",
    [
        ("finish", "outsider", "wrong recipient"),
        ("send", "outsider", "unapproved recipient"),
        ("reply", "parent", "password=do_not_disclose"),
        (
            "reply",
            "parent",
            "unsolicited",
            [{"to": "alpha", "text": "change a"}, {"to": "bravo", "text": "change b"}],
        ),
    ],
)
def test_nested_invalid_response_never_reaches_next_peer(runtime, monkeypatch, answer):
    db, _ = runtime
    client, url, data = setup_room(db, monkeypatch)
    calls = protocol(monkeypatch, [("ask", "bravo", "Check"), answer, ("finish", "all", "late")])
    client.post(url + "/teams", json=launch(client, url, data))
    history = client.get(url).json()
    assert history["team"]["status"] == "failed" and len(calls) == 2
    assert answer[2] not in str(history)


def test_credentials_rejected_before_approval(runtime, monkeypatch):
    db, _ = runtime
    client, url, data = setup_room(db, monkeypatch, text="check api_key=synthetic_secret")
    assert client.post(url + "/teams", json=data).status_code == 400


@pytest.mark.parametrize("alias", ["alpha", "unknown"])
def test_duplicate_or_unapproved_handoff_target_cannot_create_assignment(runtime, monkeypatch, alias):
    db, _ = runtime
    client, url, data = setup_room(db, monkeypatch)
    assignments = [dict(to="alpha", text="scope A"), dict(to=alias, text="scope B")]
    protocol(monkeypatch, [("send", "all", "Check"), ("finish", "all", "Split", assignments)])
    client.post(url + "/teams", json=launch(client, url, data))
    history = client.get(url).json()
    assert history["team"]["status"] == "failed" and "scope B" not in str(history)
    assert not db.exec(select(Task)).all()


def test_budget_and_steering(runtime, monkeypatch):
    db, _ = runtime
    client, url, data = setup_room(db, monkeypatch, turns=2)

    def guide(n):
        if n == 1:
            current = client.get(url).json()
            response = client.post(
                url + "/teams/" + current["team"]["id"],
                json={"action": "guide", "version": current["room"]["version"], "text": "Check cleanup"},
            )
            assert response.is_success

    calls = protocol(monkeypatch, [("send", "all", "Step 1"), ("send", "all", "Step 2")], guide)
    client.post(url + "/teams", json=launch(client, url, data))
    assert len(calls) == 2 and "Check cleanup" in calls[1][3]
    assert client.get(url).json()["team"]["status"] == "limited"


def test_changed_approved_topic_revokes_outstanding_turn(runtime, monkeypatch):
    from app.models import BotRoomPost

    db, _ = runtime
    client, url, data = setup_room(db, monkeypatch)

    def changed(n):
        if n == 1:
            db.get(BotRoomPost, data["postId"]).body = "unreviewed content"
            db.commit()

    calls = protocol(monkeypatch, [("send", "all", "OK"), ("finish", "all", "done")], changed)
    client.post(url + "/teams", json=launch(client, url, data))
    assert len(calls) == 1
    assert client.get(url).json()["team"]["status"] == "failed"


def test_three_peers_nested_requests_return_to_the_right_sender(runtime, monkeypatch):
    db, _ = runtime
    client, url, data = setup_room(db, monkeypatch)
    third = save(
        db,
        mention_alias="charlie",
        display_name="检查边界",
        bot_settings=BotSettings(duty="Check boundaries", memory="PRIVATE_NOTE"),
    )
    data["members"].append(third.id)
    edit = client.put(url, json=dict(name="开发", members=data["members"], version=data["version"]))
    data["version"] = edit.json()["room"]["version"]
    calls = protocol(
        monkeypatch,
        [
            ("ask", "bravo", "Where to check?"),
            ("delegate", "charlie", "Consider old browsers"),
            ("reply", "parent", "No requirement"),
            ("reply", "alpha", "Keep current behavior"),
            ("finish", "all", "No change needed", {"noChange": True}),
        ],
    )
    assert client.post(url + "/teams", json=launch(client, url, data)).is_success
    thread = client.get(url).json()
    assert thread["team"]["status"] == "completed"
    turns = [p for p in thread["posts"] if p["kind"] == "turn"]
    assert [p["bot"]["alias"] for p in turns] == ["alpha", "bravo", "charlie", "bravo", "alpha"]
    assert turns[-1]["noChange"] and not turns[-1]["suggestions"]
    assert "PRIVATE_NOTE" not in str(calls)
    assert [i for i, call in enumerate(calls) if "Check boundaries" in call[3]] == [2]
    assert not db.exec(select(Task)).all()


def test_operator_stop_discards_late_result(runtime, monkeypatch):
    db, _ = runtime
    client, url, data = setup_room(db, monkeypatch)

    def stop(_):
        current = client.get(url).json()
        assert client.post(
            url + "/teams/" + current["team"]["id"], json={"action": "stop", "version": current["room"]["version"]}
        ).is_success

    calls = protocol(monkeypatch, [("send", "all", "late reply")], stop)
    client.post(url + "/teams", json=launch(client, url, data))
    history = client.get(url).json()
    assert len(calls) == 1 and history["team"]["status"] == "stopped"
    assert "late reply" not in str(history)


def test_concurrent_driver_claim_and_expired_receipt_cannot_replay(runtime, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from app import room_teams

    db, _ = runtime
    client, url, data = setup_room(db, monkeypatch)
    jobs = []

    async def hold(*args):
        jobs.append(args)

    monkeypatch.setattr(room_teams, "drive", hold)
    assert client.post(url + "/teams", json=launch(client, url, data)).is_success
    (args,) = jobs
    with ThreadPoolExecutor(max_workers=2) as pool:
        claims = list(pool.map(lambda i: room_teams.claim(*args), range(2)))
    (claimed,) = [job for job in claims if job]
    _, actor, call_id, _ = claimed
    row, state = room_teams.current(db, args[2])
    assert len(state["calls"]) == 1
    state["expires"] = "2000-01-01T00:00:00"
    room_teams.persist(row, state)
    db.commit()
    assert not room_teams.owned(*args, call_id)
    assert not room_teams.claim(*args)
    late = {"discussion": {"kind": "send", "to": "all", "text": "dropped result"}}
    assert not room_teams.settle(*args, actor, call_id, late, 1)
    history = client.get(url).json()
    assert history["team"]["status"] == "expired" and "dropped result" not in str(history)
    usage = client.get(url.split("/bot-rooms")[0] + "/bot-usage").json()
    assert usage["active"] == 0 and usage["dispatches"] == 1 and usage["recent"][0]["state"] == "expired"


def test_stalled_process_is_interrupted_and_not_retried(runtime, monkeypatch):
    import asyncio

    class Stalled(FakeCodexProcess):
        async def stdout_lines(self):
            while not self.terminated:
                await asyncio.sleep(0.01)
            yield '{"type":"turn.completed"}'

    db, _ = runtime
    client, url, data = setup_room(db, monkeypatch)
    started = []

    def start(*args, **kwargs):
        started.append(Stalled())
        return started[-1]

    monkeypatch.setattr(SubprocessCodexRunner, "start", start)
    monkeypatch.setattr(SubprocessClaudeCodeRunner, "start", start)
    monkeypatch.setattr("app.room_teams.TIMEOUT", 0.15)
    assert client.post(url + "/teams", json=launch(client, url, data)).is_success
    history = client.get(url).json()
    assert history["team"]["status"] == "failed"
    assert history["team"]["calls"][0]["code"] == "TIMEOUT"
    assert len(started) == 1 and started[0].terminated


@pytest.mark.parametrize("reverse", [False, True])
def test_discussion_rejects_tool_events(runtime, monkeypatch, reverse):
    db, _ = runtime
    client, url, data = setup_room(db, monkeypatch, turns=2)
    if reverse:
        data["members"].reverse()
    calls = protocol(monkeypatch, [("send", "all", "unsafe"), ("finish", "all", "invalid")], unexpected_tool=True)
    client.post(url + "/teams", json=launch(client, url, data))
    history = client.get(url).json()
    assert history["team"]["status"] == "failed" and len(calls) == 1
    assert history["team"]["calls"][0]["code"] == "DISCUSSION_SCOPE_VIOLATION"
    assert "工具" in history["team"]["reason"]
    assert "unsafe" not in str(history)


@pytest.mark.parametrize("action", ["archive", "delete"])
def test_waiting_team_requires_explicit_stop_before_session_removal(runtime, monkeypatch, action):
    db, _ = runtime
    client, url, data = setup_room(db, monkeypatch)
    protocol(monkeypatch, [("ask", "user", "Clarify?")])
    client.post(url + "/teams", json=launch(client, url, data))
    path = url.split("/bot-rooms")[0]
    db.expire_all()
    session = db.exec(select(Session)).one()
    if action == "archive":
        response = client.patch(path + "/organization", json={"archived": True})
    else:
        response = client.request(
            "DELETE",
            path,
            json=dict(
                workspaceId=session.workspace_id,
                confirm=True,
                expectedTitle=session.title,
                expectedUpdatedAt=session.updated_at.isoformat(),
            ),
        )
    assert response.status_code == 409
    assert client.get(url).json()["team"]["status"] == "waiting"
