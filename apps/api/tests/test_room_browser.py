"""Interactive room acceptance with the actual FastAPI routes and a sandboxed local browser."""

import json
import os
from pathlib import Path
import subprocess

import pytest
from sqlmodel import select

from app.models import Session
from test_bot_usage import endpoint
from test_room_coding import git, project_room, run, simulate
from test_room_teams import protocol
from test_room_teams_live import sample


@pytest.mark.skipif(os.getenv("AGENTHUB_TEST_ROOM_BROWSER") != "1", reason="Requires an installed browser")
@pytest.mark.parametrize("mode", ["split", "compare"])
def test_room_browser(mode, sample, tmp_path, monkeypatch):
    db, client, url, request, root, source = project_room(
        sample, tmp_path, monkeypatch, question="处理编辑器快速输入时搜索结果乱序，同时清除首尾空白"
    )
    suggestions = [
        dict(to="alpha", text="调整 src/query.ts 的输入"),
        dict(to="bravo", text="在 src/results.ts 校验序号"),
    ]
    speaking = protocol(
        monkeypatch,
        [
            ("ask", "user", "空白搜索如何处理？"),
            ("delegate", "bravo", "请考虑乱序返回"),
            ("reply", "parent", "只接收最新结果"),
            ("finish", "all", "分别整理字符串、校验请求序号", suggestions),
        ],
    )
    session = db.exec(select(Session)).one()
    repo = Path(__file__).resolve().parents[3]
    writers = None
    dispatched = False
    checks = None
    # A line protocol connects intercepted browser requests directly to this
    # fixture. No listening socket, production server, user database or provider.
    with subprocess.Popen(
        ["node", "scripts/room-teams-browser-check.mjs"],
        cwd=repo,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        text=True,
        encoding="utf8",
    ) as browser:

        def send(value):
            browser.stdin.write(json.dumps(value) + "\n")
            browser.stdin.flush()

        try:
            send(dict(mode=mode, workspace=session.workspace_id, session=session.id))
            for line in browser.stdout:
                command = json.loads(line)
                if "checks" in command:
                    checks = command["checks"]
                    break
                method, path, body = command["method"], command["path"], command["body"]
                assert path.startswith(f"/sessions/{session.id}/bot-") or path.startswith(
                    f"/workspaces/{session.workspace_id}/bots/"
                )
                if method != "GET":
                    assert command["control"] == "local-workspace"
                if method == "POST" and path.endswith("/teams") and not body.get("confirm"):
                    assert not speaking
                if method == "POST" and path.endswith("/coding"):
                    assert writers is None and body["mode"] == mode
                    if body.get("confirm"):
                        writers = simulate(monkeypatch, mode="split" if mode == "split" else "overlap")
                if method == "GET" and "/coding/" in path and not dispatched:
                    assert writers is not None
                    run(db)
                    dispatched = True
                if method == "POST" and path.endswith("/apply"):
                    assert not git(root, "diff", "--name-only")
                response = client.request(method, path, json=body)
                assert response.is_success, (method, path, response.status_code)
                send(dict(status=response.status_code, json=response.json()))
            assert browser.wait(timeout=15) == 0
        finally:
            if browser.poll() is None:
                browser.terminate()
    assert checks == (24 if mode == "split" else 16)
    assert dispatched and len(writers) == 2 and len(speaking) == (4 if mode == "split" else 0)
    assert not git(source, "status", "--porcelain")
    expected = ["src/query.ts", "src/results.ts"] if mode == "split" else ["src/query.ts"]
    assert sorted(git(root, "diff", "--name-only").splitlines()) == expected
    usage = client.get(endpoint(url)).json()
    assert usage["remaining"] == usage["active"] == 0
    assert usage["dispatches"] == len(speaking) + len(writers)
