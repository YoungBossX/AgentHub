import sys

from fastapi.testclient import TestClient

from app.main import app
from test_operator_tools import configure


def test_model_is_one_configured_argument(tmp_path, monkeypatch):
    from app import operator_tools
    def fake(argv, env, text, timeout):
        assert argv[1:] == ["--model", "team/example-1"]
        return "accepted"
    monkeypatch.setattr(operator_tools, "invoke", fake)
    bot = dict(provider="custom", executable=sys.executable, accounts=["a"], allowCode=True,
               args=["--model", "{model}"], model="team/example-1")
    configure(tmp_path, monkeypatch, accounts={"a": {}}, analysts={"writer": bot})
    body = dict(path="page.py", source="x", instruction="fix", account="a", confirm=True)
    result = TestClient(app).post("/operator/analysts/writer/code", json=body)
    assert result.json() == {"code": "accepted", "usage": None}


def test_coding_requires_opt_in_and_counts_attempts(tmp_path, monkeypatch):
    client = TestClient(app)
    path = "/operator/analysts/writer/code"
    body = dict(path="src/page.ts", source="old", instruction="change old", account="a", confirm=True)
    program = ("import json,sys; doc=json.load(sys.stdin); "
               "print(json.dumps(dict(code=doc['source'].replace('old','new')+'\\n',"
               "usage=dict(inputTokens=11,outputTokens=4))))")
    bot = dict(provider="custom", executable=sys.executable, args=["-I", "-c", program], accounts=["a"])
    configure(tmp_path, monkeypatch, accounts={"a": {"daily": 1}}, analysts={"writer": bot})
    assert client.post(path, json=body).status_code == 403
    bot.update(allowCode=True, model="local-example", codeFormat="json")
    configure(tmp_path, monkeypatch, accounts={"a": {"daily": 1}}, analysts={"writer": bot})
    for changes in [dict(path=".env"), dict(path="../src/x"), dict(confirm=False), dict(path=".git/config"),
                    dict(path="certs/signing.pem"), dict(path="src/id_ed25519")]:
        assert client.post(path, json={**body, **changes}).status_code == 403
    response = client.post(path, json=body)
    assert response.json() == {"code": "new\n", "usage": {"inputTokens": 11, "outputTokens": 4}}
    assert client.post(path, json=body).status_code == 429
    bot_info = client.get("/operator").json()["analysts"][0]
    assert bot_info["coding"] and bot_info["model"] == "local-example"
    assert bot_info["accounts"][0]["used"] == 1
    assert bot_info["accounts"][0]["reported"] == {"samples": 1, "inputTokens": 11, "outputTokens": 4}


def test_plain_coding_is_not_analysis_or_remote(tmp_path, monkeypatch):
    from app import operator_tools
    def fake(argv, env, text, timeout):
        assert "Return" in argv[2] and "hello" not in str(argv)
        return "  hello\n"
    monkeypatch.setattr(operator_tools, "invoke", fake)
    client = TestClient(app)
    bot = dict(provider="gemini", executable=sys.executable, accounts=["a"], allowCode=True)
    body = dict(path="page.py", source="hello", instruction="indent", account="a", confirm=True)
    path = "/operator/analysts/writer/code"
    configure(tmp_path, monkeypatch, accounts={"a": {}}, analysts={"writer": bot})
    assert client.post(path, json=body).json() == {"code": "  hello\n", "usage": None}
    bot["host"] = "remote"
    configure(tmp_path, monkeypatch, accounts={"a": {}}, analysts={"writer": bot})
    assert client.post(path, json=body).status_code == 403
