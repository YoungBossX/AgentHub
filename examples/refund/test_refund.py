from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import socket
import subprocess
import threading
import time

from fastapi.testclient import TestClient
import pytest
import uvicorn

from api import create_app
from serve import build_app

URL = "/api/orders/AH-1048/refunds"
APPLY = dict(role="support", action="apply", key="apply", version=0, reason="退差价", cents=12900)
APPROVE = dict(role="review", action="approve", key="approve", version=1)


@pytest.fixture
def client():
    with TestClient(create_app()) as instance:
        yield instance


def test_request_replay_and_remaining_balance(client):
    def post(data, code=200):
        reply = client.post(URL, json=data)
        assert reply.status_code == code
        return reply.json()

    pending = post(APPLY)
    assert post(APPLY) == pending and pending["refunded"] == 0
    post(dict(APPLY, cents=999), 409)
    post(dict(APPLY, key="new", version=1), 409)
    post(dict(APPROVE, cents=100), 422)
    approved = post(APPROVE)
    assert post(APPROVE) == post(APPLY) == client.get("/api/orders").json()[0] == approved
    assert approved["remaining"] == 57000 and len(approved["records"]) == 1
    post(dict(APPROVE, key="repeat", version=2), 409)
    final = dict(APPLY, key="last", version=2, cents=57000)
    post(dict(final, cents=57001), 422)
    post(final)
    assert post(dict(APPROVE, key="ok", version=3))["remaining"] == 0
    post(dict(APPLY, key="extra", version=4, cents=1), 422)


def test_stale_approval_cannot_target_a_replacement(client):
    assert client.post(URL, json=APPLY).is_success
    rejected = client.post(URL, json=dict(APPROVE, action="reject")).json()
    assert rejected["remaining"] == 69900
    replacement = client.post(URL, json=dict(APPLY, key="other", version=2, cents=1)).json()
    assert client.post(URL, json=dict(APPROVE, key="stale")).status_code == 409
    assert client.get("/api/orders").json()[0] == replacement
    assert [r["status"] for r in replacement["records"]] == ["pending", "rejected"]


@pytest.mark.parametrize("value", [0, -1, 0.1, "20", True, 69901, None])
def test_invalid_cents(client, value):
    assert client.post(URL, json=dict(APPLY, cents=value)).status_code == 422
    assert not client.get("/api/orders").json()[0]["records"]


def test_role_and_order_guards(client):
    assert client.post("/api/orders/missing/refunds", json=APPLY).status_code == 404
    assert client.post(URL, json=dict(APPLY, role="review")).status_code == 403
    client.post(URL, json=APPLY)
    assert client.post(URL, json=dict(APPROVE, role="support")).status_code == 403
    assert client.get("/api/orders").json()[0]["version"] == 1


def test_concurrent_actions(client):
    with ThreadPoolExecutor(6) as pool:
        def submit(i):
            return client.post(URL, json=dict(APPLY, key=str(i))).status_code

        assert sorted(pool.map(submit, range(6))) == [200] + [409] * 5
        results = pool.map(lambda _: client.post(URL, json=APPROVE).json(), range(6))
        assert all(order["refunded"] == 12900 and order["version"] == 2 for order in results)


def test_browser(tmp_path):
    app = build_app(str(tmp_path))
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        url = f"http://127.0.0.1:{sock.getsockname()[1]}"
        server = uvicorn.Server(uvicorn.Config(app, log_level="error", ws="none"))
        thread = threading.Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
        thread.start()
        try:
            for _ in range(200):
                if server.started:
                    break
                time.sleep(.025)
            assert server.started
            script = Path(__file__).with_name("smoke.mjs")
            subprocess.run(["node", str(script), url], check=True, timeout=65)
        finally:
            server.should_exit = True
            thread.join(5)
