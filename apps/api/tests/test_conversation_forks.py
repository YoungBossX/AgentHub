"""Message isolation, revocable text-only forks and exact user file recovery."""
import json

import pytest
from fastapi import BackgroundTasks
from sqlmodel import select

from app.models import AgentProfileDraft, BotRoomPost, Message, Session, Task, TaskRun
from app.routes.messages import create_message
from app.schemas import MessageCreateRequest
from test_desktop_direct import send
from test_group_auto_execution import runtime
from test_native_bot_sessions import execute
from test_room_coding import project_room, simulate
from test_room_teams import protocol, setup_room


def seed(db, sid, text, sender="user"):
    row = Message(session_id=sid, sender_type=sender, content_md=text)
    db.add(row)
    db.commit()
    return row.id


def fork(client, base, message_id, member):
    response = client.post(base + "/forks", json={"messageId": message_id, "botId": member})
    assert response.is_success, response.text
    return base + "/forks/" + response.json()["id"]


def ask(client, url, question):
    body = {"text": question, "version": client.get(url).json()["version"]}
    preview = client.post(url + "/ask", json=body)
    assert preview.is_success, preview.text
    return {**body, "confirm": True, "ticket": preview.json()["ticket"]}, preview.json()


def test_branch_only_sends_history_to_the_selected_message_and_its_own_replies(runtime, monkeypatch):
    db, _ = runtime
    client, room, data = setup_room(db, monkeypatch)
    base = room.split("/bot-rooms")[0]
    sid = base.split("/")[-1]
    seed(db, sid, "Previous user turn")
    anchor = seed(db, sid, "Original answer", "agent")
    seed(db, sid, "FUTURE_MAIN_TURN")
    url = fork(client, base, anchor, data["members"][0])
    calls = protocol(monkeypatch, [("finish", "all", "Check cancellation"), ("finish", "all", "Done")])
    assert client.get(base + "/forks").json()["forks"][0]["id"] == url.split("/")[-1]
    assert len(client.get(base + "/bot-rooms").json()["rooms"]) == 1
    assert client.get(base + "/bot-rooms/" + url.split("/")[-1]).status_code == 404
    body, preview = ask(client, url, "Check the API")
    assert "Previous user turn" in str(preview) and "FUTURE_MAIN_TURN" not in str(preview)
    assert client.post(url + "/ask", json=body).is_success
    assert client.post(url + "/ask", json=body).status_code == 409
    again, preview = ask(client, url, "What about race conditions?")
    assert "Check cancellation" in str(preview)
    assert client.post(url + "/ask", json=again).is_success
    assert len(calls) == 2 and all("Original answer" in c[3] for c in calls)
    assert "Check cancellation" in calls[1][3]
    assert all("FUTURE_MAIN_TURN" not in c[3] and "PRIVATE_MEMORY" not in c[3] for c in calls)
    details = client.get(url).json()
    assert [p["text"] for p in details["posts"] if p["kind"] == "turn"] == ["Check cancellation", "Done"]
    assert len(db.exec(select(Message)).all()) == 3
    assert not db.exec(select(TaskRun)).all()


def test_one_answer_completes_a_fork_even_when_cli_returns_structured_send(runtime, monkeypatch):
    db, _ = runtime
    client, room, data = setup_room(db, monkeypatch)
    base = room.split("/bot-rooms")[0]
    anchor = seed(db, base.split("/")[-1], "The name of this task is Quartz.")
    url = fork(client, base, anchor, data["members"][1])
    calls = protocol(monkeypatch, [("send", "all", "Quartz")])
    body, _ = ask(client, url, "Which task name was specified in the original message? Reply only with the name.")
    assert client.post(url + "/ask", json=body).is_success
    detail = client.get(url).json()
    assert len(calls) == 1 and detail["posts"][-1]["text"] == "Quartz"
    assert detail["status"] == "completed" and not detail["reason"] and detail["activeId"] is None


def test_fork_refuses_foreign_anchor_and_disabled_bot(runtime, monkeypatch):
    db, _ = runtime
    client, room, data = setup_room(db, monkeypatch)
    base = room.split("/bot-rooms")[0]
    session = db.exec(select(Session)).one()
    other = Session(workspace_id=session.workspace_id, title="elsewhere", bound_branch="main",
                    worktree_path=session.worktree_path + "-foreign")
    db.add(other)
    db.commit()
    member = data["members"][1]
    foreign = seed(db, other.id, "not visible")
    assert client.post(base + "/forks", json=dict(messageId=foreign, botId=member)).status_code == 404
    url = fork(client, base, seed(db, session.id, "Main"), member)
    body, _ = ask(client, url, "Review")
    bot = db.get(AgentProfileDraft, member)
    bot.status = "disabled"
    db.commit()
    calls = protocol(monkeypatch, [])
    assert client.post(url + "/ask", json=body).status_code == 409
    assert not calls


def test_side_question_can_run_and_stop_while_a_main_turn_is_active(runtime, monkeypatch):
    db, _ = runtime
    client, room, data = setup_room(db, monkeypatch)
    base = room.split("/bot-rooms")[0]
    send(db, True)
    main = db.exec(select(TaskRun)).one()
    before = main.id, main.state
    anchor = db.get(Task, main.task_id).created_by_message_id
    url = fork(client, base, anchor, data["members"][1])

    def stop(_):
        team = client.get(url).json()["activeId"]
        assert client.post(url + "/stop/" + team, json={}).is_success
        assert client.post(url + "/stop/" + team, json={}).status_code == 409

    calls = protocol(monkeypatch, [("finish", "all", "DO_NOT_PUBLISH")], stop)
    request, _ = ask(client, url, "A second opinion")
    assert client.post(url + "/ask", json=request).is_success
    assert len(calls) == 1 and calls[0][0] == "claude"
    detail = client.get(url)
    assert detail.json()["status"] == "stopped" and "DO_NOT_PUBLISH" not in detail.text
    db.refresh(main)
    assert (main.id, main.state) == before
    assert client.post(url + "/snapshots", json={"historical": True}).status_code == 409


def test_only_a_reviewed_question_is_sent_and_snapshot_content_never_enters_context(
        runtime, tmp_path, monkeypatch):
    db, client, room, data, root, _, anchor = direct_project(runtime, tmp_path, monkeypatch)
    base = room.split("/bot-rooms")[0]
    url = fork(client, base, anchor, data["members"][1])
    listing = client.get(url + "/files")
    assert listing.is_success and "omitted" not in listing.text
    (root / "src/query.ts").write_bytes(b"// LOCAL_ONLY\n")
    assert client.post(url + "/snapshots", json={"paths": ["src/query.ts"]}).is_success
    calls = protocol(monkeypatch, [("finish", "all", "ok")])
    request, preview = ask(client, url, "Review")
    assert "LOCAL_ONLY" not in str(preview)
    assert client.post(url + "/ask", json={**request, "text": "Change it"}).status_code == 409
    assert client.post(url + "/ask", json=request).status_code == 409
    assert not calls
    request, _ = ask(client, url, "Review again")
    assert client.post(url + "/ask", json=request).is_success
    assert len(calls) == 1 and "LOCAL_ONLY" not in calls[0][3]
    assert client.post(url + "/ask", json={"version": client.get(url).json()["version"],
                       "text": "api_key=DEMO_VALUE"}).status_code == 400


def direct_project(runtime, tmp_path, monkeypatch):
    db, client, room, request, root, source = project_room(runtime, tmp_path, monkeypatch)
    base = room.split("/bot-rooms")[0]
    simulate(monkeypatch, barrier=False)
    create_message(base.split("/")[-1],
                   MessageCreateRequest(contentMd="@alpha fix search handling in src/query.ts",
                                        botMode="direct", directStart=True), BackgroundTasks(), db)
    first = db.exec(select(TaskRun)).one()
    assert execute(db, first).state == "completed"
    anchor = db.get(Task, first.task_id).created_by_message_id
    return db, client, room, request, root, source, anchor


def test_restore_is_all_or_nothing_for_a_multifile_preview(runtime, tmp_path, monkeypatch):
    db, client, room, data, root, original, anchor = direct_project(runtime, tmp_path, monkeypatch)
    url = fork(client, room.split("/bot-rooms")[0], anchor, data["members"][1])
    paths = ["src/results.ts", "src/query.ts"]
    previous = [(root / p).read_bytes() for p in paths]
    saved = client.post(url + "/snapshots", json={"paths": paths})
    assert saved.is_success and saved.json()["paths"] == paths
    endpoint = url + "/snapshots/" + saved.json()["id"] + "/restore"
    (root / paths[0]).write_bytes(b"// edit 1\n")
    (root / paths[1]).write_bytes(b"// edit 2\n")
    before = client.post(endpoint, json={}).json()
    assert all("diff --git a/" + path in before["patch"] for path in paths)
    (root / paths[1]).write_bytes(b"// last minute change\n")
    assert client.post(endpoint, json={"ticket": before["ticket"], "confirm": True}).status_code == 409
    assert (root / paths[0]).read_bytes() == b"// edit 1\n"
    assert (root / paths[1]).read_bytes() == b"// last minute change\n"
    after = client.post(endpoint, json={}).json()
    result = client.post(endpoint, json={"ticket": after["ticket"], "confirm": True})
    assert result.is_success and result.json()["state"] == "applied"
    assert [(root / p).read_bytes() for p in paths] == previous
    assert b".trim()" not in (original / paths[1]).read_bytes()


@pytest.mark.parametrize("historical", [False, True])
def test_restore_requires_bound_preview_never_replays_and_keeps_manual_changes(
    runtime, tmp_path, monkeypatch, historical
):
    db, client, room, data, root, original, anchor = direct_project(runtime, tmp_path, monkeypatch)
    base = room.split("/bot-rooms")[0]
    url = fork(client, base, anchor, data["members"][1])
    file = root / "src/query.ts"
    old = file.read_bytes()
    assert b".trim()" in old
    assert client.post(url + "/snapshots", json={"paths": ["src/omitted.ts"]}).status_code == 409
    if historical:
        file.write_bytes(b"// later\n")
    saved = client.post(url + "/snapshots", json={"historical": True} if historical else {"paths": ["src/query.ts"]})
    assert saved.is_success, saved.text
    assert ".trim()" not in client.get(url).text
    file.write_bytes(b"// manual version\n")
    endpoint = url + "/snapshots/" + saved.json()["id"] + "/restore"
    def preview():
        response = client.post(endpoint, json={})
        assert response.is_success, response.text
        assert "+export" in response.json()["patch"]
        return dict(confirm=True, ticket=response.json()["ticket"])

    stale = preview()
    assert file.read_bytes() == b"// manual version\n"
    file.write_bytes(b"// new manual version\n")
    assert client.post(endpoint, json=stale).status_code == 409
    assert file.read_bytes() == b"// new manual version\n"
    confirm = preview()
    applied = client.post(endpoint, json=confirm)
    assert applied.is_success and applied.json()["state"] == "applied"
    assert applied.json()["actor"] == "user"
    assert file.read_bytes() == old and b"trim" not in (original / "src/query.ts").read_bytes()
    assert client.post(endpoint, json=confirm).status_code == 409
    assert len(db.exec(select(TaskRun)).all()) == 1
    snap = db.get(BotRoomPost, saved.json()["id"])
    info = json.loads(snap.metadata_json)
    info["files"]["src/query.ts"] = "modified"
    snap.metadata_json = json.dumps(info)
    db.commit()
    assert client.post(endpoint, json={}).status_code == 409
    detail = client.get(url)
    assert detail.is_success and detail.json()["posts"]
    assert detail.json()["snapshots"] == [{"id": snap.id, "unavailable": True}]
