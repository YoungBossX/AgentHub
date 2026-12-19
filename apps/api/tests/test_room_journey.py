"""Same-session HTTP journey, with only the model processes replaced."""

from uuid import uuid4

from sqlmodel import select

from app.models import Artifact, Session, TaskRun
from test_bot_usage import endpoint, set_limit
from test_group_auto_execution import runtime
from test_native_bot_sessions import fake_cli
from test_room_teams import launch, protocol, setup_room


def test_direct_room_then_coordinator_share_one_session_and_dispatch_ledger(runtime, monkeypatch):
    db, source = runtime
    monkeypatch.setattr("app.db.engine", db.get_bind())
    monkeypatch.delenv("AGENTHUB_DEFAULT_CODE_ADAPTER", raising=False)
    client, url, data = setup_room(db, monkeypatch, text="给按钮选一个更清晰的名称")
    sid = db.exec(select(Session)).one().id
    messages = f"/sessions/{sid}/messages"
    set_limit(client, url, maxCalls=4)
    direct = fake_cli(monkeypatch, [str(uuid4())])
    response = client.post(
        messages,
        json=dict(
            contentMd="@alpha change the demo app heading to Home",
            botMode="direct",
            directStart=True,
            context={"nativeSession": "new"},
        ),
    )
    assert response.status_code == 201
    assert len(direct) == 1 and "turn 1" in (source / "styles.css").read_text(encoding="utf8")
    assert db.exec(select(TaskRun)).one().state == "completed"
    assert client.get(endpoint(url)).json()["dispatches"] == 1

    turns = protocol(
        monkeypatch,
        [
            ("ask", "bravo", "Propose a label"),
            ("reply", "parent", "Open Search"),
            ("finish", "all", "Use Open Search"),
        ],
    )
    assert client.post(url + "/teams", json=launch(client, url, data)).is_success
    history = client.get(url).json()
    assert history["team"]["status"] == "completed" and len(turns) == 3
    assert len(db.exec(select(TaskRun)).all()) == 1
    assert "Propose a label" not in client.get(messages).text
    usage = client.get(endpoint(url)).json()
    assert usage["dispatches"] == 4 and usage["remaining"] == 0
    assert sorted(bot["dispatches"] for bot in usage["bots"]) == [1, 3]

    # No additional paid launch is allowed. The built-in demo and review still work.
    response = client.post(
        messages,
        json=dict(contentMd="@frontend @qa for demo app change button to Open Search", botMode="coordinated"),
    )
    assert response.status_code == 201
    db.expire_all()
    runs = db.exec(select(TaskRun).order_by(TaskRun.created_at)).all()
    assert [r.state for r in runs] == ["completed"] * 3, [(r.state, r.error_code) for r in runs]
    assert "Open Search" in (source / "App.tsx").read_text(encoding="utf8")
    assert db.exec(
        select(Artifact).where(Artifact.artifact_type == "review", Artifact.task_run_id == runs[-1].id)
    ).one()
    final = client.get(endpoint(url)).json()
    assert final["mockCount"] == 2 and final["dispatches"] == 4 and final["active"] == 0
    assert len(direct) == 1 and len(turns) == 3
    assert client.get(url).json()["team"]["id"] == history["team"]["id"]
