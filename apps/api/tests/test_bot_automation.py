import hashlib
import hmac
import json
import time
from datetime import datetime

import pytest
from sqlmodel import select

from app import automation
from app.dependencies import get_db, get_worktree_service
from app.main import app
from app.models import Message
from test_sessions import client, temp_repo


def setup_rules(client, tmp_path, monkeypatch, **rules):
    ws = client.get("/workspaces/demo").json()["id"]
    session = client.post(f"/workspaces/{ws}/sessions", json={"title": "Local"}).json()["id"]
    config = tmp_path / "options.json"
    config.write_text(json.dumps({"rules": {k: dict(session=session, **v) for k, v in rules.items()}}))
    monkeypatch.setenv("AGENTHUB_OPERATIONS_CONFIG", str(config))
    return session


def test_daily(client, tmp_path, monkeypatch):
    monkeypatch.delenv("AGENTHUB_OPERATIONS_CONFIG", raising=False)
    assert not client.get("/automations").json()["rules"]
    sid = setup_rules(client, tmp_path, monkeypatch, scan={"trigger": "daily"})
    with next(app.dependency_overrides[get_db]()) as db:
        from app.models import Session
        from pathlib import Path
        root = Path(db.get(Session, sid).worktree_path)
        demo = root / "apps" / "demo" / "src"
        demo.mkdir(exist_ok=True)
        (demo / "App.tsx").write_text("// TODO review\nconsole.log(123)")
        for hour in (8, 10, 12):
            automation.daily(db, app.dependency_overrides[get_worktree_service](), datetime(2026, 1, 1, hour))
            runs = client.get("/automations").json()["runs"]
            assert len(runs) == int(hour >= 9)
        assert "每日静态检查" in runs[0]["report"]
        assert "调试输出" in runs[0]["report"] and "未处理标记" in runs[0]["report"]
        assert runs[0]["status"] == "completed"


def test_relay(client, tmp_path, monkeypatch):
    setup_rules(client, tmp_path, monkeypatch, bugs={"trigger": "issue", "notify": "slack"})
    calls = []

    def fake(platform, name):
        calls.append(platform)
        if len(calls) == 1:
            raise ValueError()

    monkeypatch.setattr(automation, "notify", fake)
    monkeypatch.setenv("AGENTHUB_RELAY_SECRET", "s" * 32)
    body = b'{"action":"opened","issue":{"number":2,"title":"bug PRIVATE"}}'
    stamp = str(int(time.time()))
    sig = hmac.new(b"s" * 32, f"bugs.{stamp}.one.".encode() + body, "sha256").hexdigest()
    headers = {"x-signature": sig, "x-delivery": "one", "x-timestamp": stamp}
    path = "/automations/bugs/"
    assert client.post(path + "events", content=body + b" ", headers=headers).status_code == 403
    client.post(path + "pause")
    assert client.post(path + "events", content=body, headers=headers).status_code == 409
    client.post(path + "resume")
    result = client.post(path + "events", content=body, headers=headers).json()
    assert result["status"] == "failed"
    assert client.post(path + "events", content=body, headers=headers).json()["status"] == "duplicate"
    retry = path + "retry?run=" + result["id"]
    assert client.post(retry).json()["status"] == "completed"
    assert client.post(retry).status_code == 409
    assert calls == ["slack", "slack"]
    assert "PRIVATE" not in client.get("/automations").text
    with next(app.dependency_overrides[get_db]()) as db:
        assert len(db.exec(select(Message).where(Message.content_md.contains("故障排查"))).all()) == 1


def test_classifiers():
    assert "调试输出" in automation.analyze("pr", {"action": "opened", "number": 2,
                                            "files": [{"patch": "+console.log(123)"}]})
    assert "步骤 2" in automation.analyze("ci", {"action": "completed",
        "workflow_run": {"id": 7, "conclusion": "failure"},
        "jobs": [{"conclusion": "failure", "steps": [{"conclusion": "success"}, {"conclusion": "failure"}]}]})
    for kind, body in {"slack": {"event": {"type": "message", "text": "bug"}},
                       "feishu": {"event": {"sender": {"sender_type": "user"}, "message": {"content": '{"text":"bug"}'}}},
                       "dingtalk": {"text": {"content": "bug"}}, "webhook": {"text": "bug"}}.items():
        assert "故障" in automation.analyze(kind, body)
    with pytest.raises(ValueError):
        automation.analyze("issue", {"action": "closed"})

@pytest.mark.parametrize("platform", ["slack", "feishu", "dingtalk"])
def test_fixed_destinations(platform, monkeypatch):
    host, prefix = automation.DESTINATIONS[platform]
    key = "AGENTHUB_" + platform.upper() + "_HOOK"
    monkeypatch.setenv(key, "https://untrusted.invalid")
    with pytest.raises(ValueError):
        automation.notify(platform, "demo")

    class Fake:
        status = 200

        def __init__(self, address, timeout):
            assert address == host

        def request(self, method, path, body, headers):
            assert method == "POST" and path == prefix + "example"
            assert "demo" in str(json.loads(body))

        def getresponse(self):
            return self

        def read(self, limit):
            return b"ok" if platform == "slack" else b'{"code":0,"errcode":0}'

        def close(self):
            pass

    monkeypatch.setattr(automation, "HTTPSConnection", Fake)
    monkeypatch.setenv(key, "https://" + host + prefix + "example")
    automation.notify(platform, "demo")
