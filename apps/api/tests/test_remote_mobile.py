import hashlib
import json
import threading
import time

import pytest
from fastapi.testclient import TestClient
from sqlmodel import select

from app import mobile, mobile_gateway, remote
from app.main import app, get_db
from app.models import Agent, Artifact, Diff, Session, Task, TaskRun, TaskRunEvent
from app.operations import Host
from app.pairing_qr import matrix
from test_sessions import client, temp_repo
from test_operator_tools import configure


def test_fixed_commands_and_fanout(client, tmp_path, monkeypatch):
    hosts = {}
    for platform in ("windows", "linux", "wsl"):
        program = tmp_path / ("wsl.exe" if platform == "wsl" else "ssh.exe")
        program.touch()
        hosts[platform] = {"platform": platform, "alias": "test", "executable": str(program)}
        cmd = remote.command(Host(**hosts[platform]))
        assert cmd[-1] == "app.remote_worker"
        if platform != "wsl":
            assert "-oStrictHostKeyChecking=yes" in cmd and "-oBatchMode=yes" in cmd
    with pytest.raises(ValueError):
        Host(**{**hosts["linux"], "alias": "-opt"})
    configure(tmp_path, monkeypatch, hosts=hosts, peers={"one": "linux", "two": "windows"})
    barrier = threading.Barrier(2)
    def fake(host, body):
        barrier.wait(timeout=3)
        if host == "windows":
            raise ValueError("private")
        assert body["name"] == "one" and body["text"] == ""
        return {"result": "checked"}
    monkeypatch.setattr(remote, "exchange", fake)
    data = {"names": ["one", "two"], "action": "check"}
    response = client.post("/remote/group", json=data)
    assert [r["ok"] for r in response.json()] == [True, False]
    assert "private" not in response.text
    assert client.post("/remote/group", json={**data, "action": "develop", "text": "change"}).status_code == 403
    assert client.post("/remote/group", json={**data, "names": ["missing"]}).status_code == 400


def test_worker_bound_demo(client, tmp_path, monkeypatch):
    ws = client.get("/workspaces/demo").json()["id"]
    session = client.post(f"/workspaces/{ws}/sessions", json={"title": "Test"}).json()["id"]
    configure(tmp_path, monkeypatch, workers={"reader": {"session": session, "profile": "missing"}})
    data = {"name": "reader", "action": "check"}
    assert "每日" in client.post("/remote/worker", json=data).json()["result"]
    assert client.post("/remote/worker", json={**data, "action": "develop", "text": "test"}).status_code == 403


def test_qr_reference():
    # Verified separately against npm's existing QR encoder (version 4-L, mask 0).
    pattern = matrix("http://127.0.0.1:8765/#demo")
    assert hashlib.sha256("".join(pattern).encode()).hexdigest() == (
        "8067aca640643f084d793ced7d3c8d9778f25698fe1811ba49f06246dc27a4f3")


@pytest.fixture
def paired(client, tmp_path, monkeypatch):
    ws = client.get("/workspaces/demo").json()["id"]
    with next(app.dependency_overrides[get_db]()) as db:
        agent = db.exec(select(Agent)).first()
        sessions = []
        for title in ("allowed", "foreign"):
            s = Session(title=title, workspace_id=ws, bound_branch="main", worktree_path=title)
            db.add(s)
            db.flush()
            task = Task(session_id=s.id, title=title, intent_type="frontend_change", plan_json="{}")
            db.add(task)
            db.flush()
            run = TaskRun(task_id=task.id, agent_id=agent.id, state="waiting_approval", worktree_path="PRIVATE")
            db.add(run)
            db.flush()
            db.add(TaskRunEvent(task_run_id=run.id, event_type="approval.requested", sequence=1,
                payload_json=json.dumps({"approvalType": "command", "reason": "check",
                                          "requestedAction": "run check", "riskLevel": "low"})))
            artifact = Artifact(task_run_id=run.id, title="patch", artifact_type="diff", status="ready")
            db.add(artifact)
            db.flush()
            db.add(Diff(artifact_id=artifact.id, base_ref="main", head_ref="WORKTREE", patch_text="+hello"))
            sessions.append((s.id, run.id))
        db.commit()
    sid, run = sessions[0]
    configure(tmp_path, monkeypatch, mobile=[sid])
    assert client.post(f"/mobile/desktop/{sessions[1][0]}/pair").status_code == 403
    urls = []
    monkeypatch.setattr(mobile, "matrix", lambda url: urls.append(url) or matrix(url))
    response = client.post(f"/mobile/desktop/{sid}/pair")
    assert response.status_code == 200 and response.headers["cache-control"] == "no-store"
    body = {"token": urls[0].split("#")[1], "action": "pair"}
    token = client.post("/mobile/action", json=body).json()["token"]
    assert client.post("/mobile/action", json=body).status_code == 403
    yield sid, run, sessions[1][1], token
    mobile.grants.clear()


def test_mobile_session_scope_and_expiry(client, paired, monkeypatch):
    sid, run, foreign, token = paired
    def post(action, **data):
        return client.post("/mobile/action", json={"action": action, "token": token, **data})
    response = post("progress")
    assert "PRIVATE" not in response.text and "foreign" not in response.text
    row = response.json()["items"][0]
    assert row["diff"] == "+hello" and "run check" in row["approval"]
    assert post("approve", run=foreign, confirmed=True).status_code == 404
    assert post("approve", run=run, confirmed=True, revision="old").status_code == 409
    assert post("approve", run=run, revision=row["revision"]).status_code == 403
    assert post("approve", run=run, revision=row["revision"], confirmed=True).status_code == 200
    assert post("approve", run=run, revision=row["revision"], confirmed=True).status_code == 409
    assert post("progress").json()["items"][0]["state"] == "queued"
    mobile.grants[sid] = ("access", mobile.digest(token), time.monotonic() - 1)
    assert post("progress").status_code == 403


def test_send_interrupt_revoke(client, paired, monkeypatch):
    sid, run, foreign, token = paired
    def post(action, **data):
        return client.post("/mobile/action", json={"action": action, "token": token, "confirmed": True, **data})
    captured = []
    monkeypatch.setattr(mobile.messages, "dispatch_message", lambda db, row, bg: captured.append(row.session_id))
    assert post("send", text="test").json()["planned"] == 0
    assert captured == [sid]
    with next(app.dependency_overrides[get_db]()) as db:
        row = db.get(TaskRun, run)
        row.state = "streaming"
        db.add(row)
        db.commit()
    rev = post("progress").json()["items"][0]["revision"]
    assert post("interrupt", run=run, revision=rev).status_code == 200
    assert post("progress").json()["items"][0]["state"] == "interrupted"
    client.post(f"/mobile/desktop/{sid}/revoke")
    assert post("progress").status_code == 403


def test_companion_has_no_desktop_access(monkeypatch):
    client = TestClient(mobile_gateway.app, base_url="http://127.0.0.1:8765")
    assert "AgentHub" in client.get("/").text
    assert client.get("/", headers={"Host": "wrong"}).status_code == 403
    assert client.post("/mobile/desktop/a/pair").status_code == 404
    assert client.post("/action", json={}).status_code == 403
    monkeypatch.setattr(mobile_gateway, "local_api", lambda route, body: {"route": route})
    assert client.post("/action", json={}, headers={"X-Mobile": "1"}).json() == {"route": "/mobile/action"}


def test_remote_develop_plans_on_bound_profile(client, tmp_path, monkeypatch):
    from app.models import Message
    from test_custom_agents import save
    ws = client.get("/workspaces/demo").json()["id"]
    sid = client.post(f"/workspaces/{ws}/sessions", json={"title": "Remote"}).json()["id"]
    with next(app.dependency_overrides[get_db]()) as db:
        pid = save(db).id
    configure(tmp_path, monkeypatch, workers={"demo": {"session": sid, "profile": pid, "allowTasks": True}})
    monkeypatch.setattr(mobile.messages, "auto_start_safe_tasks", lambda *args: None)
    monkeypatch.setattr(mobile.messages, "schedule_task_run_execution", lambda *args: None)
    payload = {"name": "demo", "action": "develop", "text": "build a login page", "confirmed": True}
    assert client.post("/remote/worker", json={**payload, "text": "@another"}).status_code == 403
    assert "未生成执行任务" in client.post("/remote/worker", json=payload).json()["result"]
    payload["text"] = "change the button to Custom in the demo app"
    reply = client.post("/remote/worker", json=payload)
    assert reply.status_code == 200 and "已生成 1 个任务" in reply.text, reply.text
    with next(app.dependency_overrides[get_db]()) as db:
        message = db.exec(select(Message).where(Message.session_id == sid, Message.sender_type == "user", Message.content_md.contains("Custom"))).one()
        assert pid in message.context_json
        assert db.exec(select(Task).where(Task.session_id == sid)).first()
    assert "暂无任务" not in client.post("/remote/worker", json={"name": "demo", "action": "progress"}).text


def test_deny_and_changed_approval(client, paired):
    sid, run, _, token = paired
    def post(action, **data):
        return client.post("/mobile/action", json={"action": action, "token": token, "confirmed": True, **data})
    rev = post("progress").json()["items"][0]["revision"]
    with next(app.dependency_overrides[get_db]()) as db:
        item = db.exec(select(TaskRunEvent).where(TaskRunEvent.task_run_id == run)).first()
        db.add(TaskRunEvent(task_run_id=run, event_type="approval.requested", sequence=2,
                            payload_json=item.payload_json.replace("run check", "run test")))
        db.commit()
    assert post("approve", run=run, revision=rev).status_code == 409
    updated = post("progress").json()["items"][0]
    assert post("deny", run=run, revision=updated["revision"]).status_code == 200
    assert post("progress").json()["items"][0]["state"] == "failed"
