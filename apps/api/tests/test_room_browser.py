"""Interactive room acceptance with the actual FastAPI routes and a sandboxed local browser."""

import json
import os
from pathlib import Path
import subprocess

import pytest
from sqlmodel import select

from app.models import Session, TaskRun
from test_bot_usage import endpoint
from test_room_coding import FakeCodexProcess, SubprocessClaudeCodeRunner, git, project_room, simulate
from test_room_assistance import dispatch, protocol as ask_operator
from test_room_teams import protocol
from test_room_teams_live import sample


@pytest.mark.skipif(os.getenv("AGENTHUB_TEST_ROOM_BROWSER") != "1", reason="Requires an installed browser")
@pytest.mark.parametrize("mode", ["split", "compare", "repair", "assistance", "direct"])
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
    if mode == "direct":
        from fastapi import BackgroundTasks
        from app.routes.messages import create_message
        from app.schemas import MessageCreateRequest
        simulate(monkeypatch, barrier=False)
        create_message(session.id, MessageCreateRequest(contentMd="@alpha fix search handling in src/query.ts",
                       botMode="direct", directStart=True), BackgroundTasks(), db)
        assert len(dispatch(db)) == 1
        assert db.exec(select(TaskRun)).one().state == "completed"
    repo = Path(__file__).resolve().parents[3]
    writers = None
    pending = False
    dispatched = []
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
                assert path.startswith((f"/sessions/{session.id}/bot-", f"/sessions/{session.id}/turns")) or path.startswith(
                    f"/workspaces/{session.workspace_id}/bots/"
                )
                if method != "GET":
                    assert command["control"] == "local-workspace"
                if method == "POST" and path.endswith("/teams") and not body.get("confirm"):
                    assert not speaking
                if method == "POST" and path.endswith("/coding"):
                    assert writers is None and body["mode"] == ("compare" if mode == "compare" else "split")
                    if body.get("confirm"):
                        writers = (ask_operator(monkeypatch, to="user") if mode == "assistance"
                                   else simulate(monkeypatch, mode="split" if mode == "split" else "overlap"))
                        pending = True
                if method == "POST" and path.endswith(("/help", "/repair")) and body.get("confirm"):
                    if mode == "repair":
                        def retry(self, command, cwd, **kwargs):
                            writers.append(("repair", cwd))
                            (cwd / "src/results.ts").write_bytes(b"export const accepts = (a: number,b: number) => a === b\n")
                            return FakeCodexProcess(stdout='{"type":"result","subtype":"success","result":"done"}\n')
                        monkeypatch.setattr(SubprocessClaudeCodeRunner, "start", retry)
                    pending = True
                if method == "GET" and "/coding/" in path and pending:
                    assert writers is not None
                    dispatched.extend(dispatch(db))
                    pending = False
                if method == "POST" and path.endswith("/apply"):
                    assert not git(root, "diff", "--name-only")
                response = client.request(method, path, json=body)
                assert response.is_success, (method, path, response.status_code)
                send(dict(status=response.status_code, json=response.json()))
            assert browser.wait(timeout=15) == 0
        finally:
            if browser.poll() is None:
                browser.terminate()
    assert not git(source, "status", "--porcelain")
    assert checks == {"split": 28, "compare": 18, "direct": 6, "repair": 22, "assistance": 22}[mode]
    if mode == "direct":
        db.expire_all()
        assert sorted(r.state for r in db.exec(select(TaskRun)).all()) == ["completed", "queued"]
        return
    assert len(dispatched) == len(writers) == (3 if mode in {"repair", "assistance"} else 2)
    assert len(speaking) == (4 if mode == "split" else 0)
    expected = ["src/query.ts", "src/results.ts"] if mode != "compare" else ["src/query.ts"]
    assert sorted(git(root, "diff", "--name-only").splitlines()) == expected
    usage = client.get(endpoint(url)).json()
    assert usage["active"] == 0 and usage["remaining"] == (3 if mode == "assistance" else 0)
    assert usage["dispatches"] == len(speaking) + len(writers)
