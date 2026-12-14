import json
import sys
import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from app import operator_tools as tools
from app.main import app, get_db
from app.operations import Server
from app.bot_settings import BotSettings
from test_custom_agents import db, save, workspace_id


def configure(tmp_path, monkeypatch, **config):
    path = tmp_path / "tools.json"
    path.write_text(json.dumps(config))
    monkeypatch.setenv("AGENTHUB_OPERATIONS_CONFIG", str(path))


def test_analysis_accounts_and_bounds(tmp_path, monkeypatch):
    program = "import os,sys;print(sys.stdin.read(),len(os.environ['ANALYSIS_KEY']),os.getenv('PRIVATE'))"
    configure(tmp_path, monkeypatch,
              accounts={k: {"daily": 1, "variable": "ANALYSIS_KEY"} for k in ("a", "b")},
              analysts={"reader": {"provider": "custom", "executable": sys.executable,
                                    "args": ["-I", "-c", program], "accounts": ["a", "b"]}})
    monkeypatch.setenv("PRIVATE", "private")
    monkeypatch.setenv("AGENTHUB_ACCOUNT_a", "example1")
    monkeypatch.setenv("AGENTHUB_ACCOUNT_b", "example12")
    client = TestClient(app)
    path = "/operator/analysts/reader"
    for k, n in (("a", 8), ("b", 9)):
        body = {"account": k, "text": "hello"}
        assert client.post(path, json=body).json() == {"result": f"hello {n} None"}
        assert client.post(path, json=body).status_code == 429
    assert client.post(path, json={"account": "x", "text": "test"}).status_code == 404
    registry = client.get("/operator")
    assert "example" not in registry.text and "executable" not in registry.text
    assert registry.json()["analysts"][0]["accounts"][0]["used"] == 1
    for code in ("import time;time.sleep(12)", "print('a'*33000)"):
        with pytest.raises(ValueError):
            tools.invoke([sys.executable, "-I", "-c", code], {}, "hello", 1)


@pytest.mark.parametrize("provider", ["gemini", "cursor", "opencode"])
def test_cli_presets(provider, tmp_path, monkeypatch):
    configure(tmp_path, monkeypatch, accounts={"a": {}}, analysts={
        "reader": {"provider": provider, "executable": sys.executable, "accounts": ["a"]}})
    def fake(argv, env, text, timeout):
        assert argv[1:] == tools.PRESETS[provider]
        assert text == "PRIVATE-input" and text not in str(argv)
        return "ok"
    monkeypatch.setattr(tools, "invoke", fake)
    assert tools.consult("reader", "a", "PRIVATE-input") == "ok"


def test_mcp_contract(monkeypatch):
    calls = []
    class Local:
        status = 200
        def __init__(self, host, port, timeout):
            assert host == "127.0.0.1" and port == 19000
        def request(self, method, path, body, headers):
            assert path == "/mcp"
            self.data = json.loads(body)
            calls.append(self.data["method"])
        def getresponse(self):
            return self
        def getheader(self, key):
            return None
        def read(self, size):
            index = self.data["id"]
            results = {1: {"protocolVersion": "2025-03-26"},
                       2: {"tools": [{"name": "read", "annotations": {"readOnlyHint": True}}, {"name": "other"}]},
                       3: {"content": [{"type": "text", "text": "result"}]}}
            return json.dumps({"jsonrpc": "2.0", "id": index, "result": results[index]}).encode()
        def close(self):
            pass
    monkeypatch.setattr(tools, "HTTPConnection", Local)
    server = Server(port=19000, tools=["read", "other"])
    assert tools.mcp_call(server, "read", {}) == "result"
    assert calls == ["initialize", "notifications/initialized", "tools/list", "tools/call"]
    with pytest.raises(ValueError):
        tools.mcp_call(server, "other", {})
    assert calls.count("tools/call") == 1


def test_portable_packages(db):
    ws = workspace_id(db)
    item = save(db, bot_settings=BotSettings(memory="private", duty="design"))
    package = tools.export_package(ws, "bot", item.id, db)
    assert "private" not in str(package)
    package["data"]["mentionAlias"] = "another"
    package["data"]["enabled"] = True
    tools.import_package(ws, tools.Bundle(**package), db)
    from app.models import AgentProfileDraft
    from sqlmodel import select
    assert db.exec(select(AgentProfileDraft).where(AgentProfileDraft.mention_alias == "another")).one().status == "disabled"
    skill = tools.Bundle(version=1, kind="skill", data={"roles": ["frontend"],
        "markdown": "---\nname: local-review\ndescription: Review\n---\nCheck edits.", "defaultAgents": ["frontend"]})
    tools.import_package(ws, skill, db)
    entry = next(p for p in tools.packages(ws, db) if p["kind"] == "skill")
    portable = tools.export_package(ws, "skill", entry["id"], db)
    assert "defaultAgents" not in portable["data"]
    with pytest.raises(HTTPException):
        tools.import_package(ws, skill, db)
    with pytest.raises(HTTPException):
        tools.checked({"systemPrompt": "password=examplevalue"})


def test_operator_secrets_stay_out_of_reports(monkeypatch):
    from app.process_environment import redact_process_evidence
    for name in ("AGENTHUB_ACCOUNT_personal", "AGENTHUB_FEISHU_HOOK", "AGENTHUB_SLACK_HOOK",
                 "AGENTHUB_DINGTALK_HOOK", "AGENTHUB_RELAY_SECRET"):
        value = "fixture-sensitive-marker-" + name
        monkeypatch.setenv(name, value)
        assert value not in redact_process_evidence("log: " + value)
        with pytest.raises(HTTPException):
            tools.checked({"markdown": value})
