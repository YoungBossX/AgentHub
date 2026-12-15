import asyncio
import json

import pytest
from fastapi import BackgroundTasks, HTTPException
from fastapi.testclient import TestClient
from sqlmodel import select

from app import mobile_gateway, remote, remote_worker
from app.mobile_dispatch import authorized
from app.models import Session, Task, TaskRun
from app.run_engine import BoundedRunDispatcher
from test_custom_agents import save
from test_group_auto_execution import runtime
from test_operator_tools import configure


def test_remote_confirmation_and_tracking(runtime, tmp_path, monkeypatch):
    db, source = runtime
    from app import task_runs
    create = task_runs.create_task_run
    monkeypatch.setattr(task_runs, "create_task_run", lambda *a, **kw: create(*a, **kw, adapter_type="scripted_mock"))
    session = db.exec(select(Session)).one()
    profile = save(db, mention_alias="writer")
    monkeypatch.delenv("AGENTHUB_DEFAULT_CODE_ADAPTER", raising=False)
    worker = dict(session=session.id, profile=profile.id, allowTasks=True)
    configure(tmp_path, monkeypatch, workers={"desk": worker})
    bg = BackgroundTasks()
    def receive(action, **kwargs):
        return remote.receive(remote.Job(action=action, name="desk", **kwargs), bg, db, None)

    assert "可派单" in receive("health")["result"]
    text = "change the button to View Orchard in the demo app"
    with pytest.raises(HTTPException):
        receive("develop", text=text)
    response = receive("develop", text=text, confirmed=True)
    assert "已入队" in response["result"]
    assert len(db.exec(select(TaskRun)).all()) == 1
    assert len(asyncio.run(BoundedRunDispatcher().run_until_idle(db))) == 1
    assert "View Orchard" in receive("progress", message=response["message"])["result"]
    assert "View Orchard" not in receive("progress", message="foreign")["result"]
    assert "View Orchard" in (source / "App.tsx").read_text(encoding="utf-8")
    task = db.exec(select(Task)).one()
    assert json.loads(task.plan_json)["remoteWorker"] == "desk"
    task.status = "waiting_dependency"
    configure(tmp_path, monkeypatch, workers={"desk": {**worker, "allowTasks": False}}, mobile=[session.id])
    assert not authorized(db, task)


def test_gateway_distinguishes_revocation_from_unconfirmed(monkeypatch):
    client = TestClient(mobile_gateway.app, base_url="http://127.0.0.1:8765")
    for exception, status in ((remote_worker.GrantDenied(), 403), (ValueError(), 409)):
        def rejected(*args):
            raise exception
        monkeypatch.setattr(mobile_gateway, "local_api", rejected)
        assert client.post("/action", json={}, headers={"X-Mobile": "1"}).status_code == status
