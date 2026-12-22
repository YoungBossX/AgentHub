"""Interactive room acceptance with the actual FastAPI routes and a sandboxed local browser."""

import json
import os
from pathlib import Path
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor

import pytest
from sqlmodel import Session as DB, select

from app.models import Message, Session, TaskRun
from test_bot_usage import endpoint
from test_room_coding import FakeCodexProcess, SubprocessClaudeCodeRunner, SubprocessCodexRunner, git, project_room, simulate
from test_room_assistance import dispatch, protocol as ask_operator
from test_room_teams import protocol
from test_room_teams_live import sample


@pytest.mark.skipif(os.getenv("AGENTHUB_TEST_ROOM_BROWSER") != "1", reason="Requires an installed browser")
@pytest.mark.parametrize("mode", ["split", "compare", "repair", "assistance", "direct", "live", "branch", "working", "relay"])
def test_room_browser(mode, sample, tmp_path, tmp_path_factory, monkeypatch):
    files = None
    docker_tests = mode == "split" and os.getenv("AGENTHUB_TEST_PROJECT_DOCKER") == "1"
    test_requests = []
    if mode == "split":
        files = {f"extra{i}.ts": "export const value = 0\n" for i in range(69 if docker_tests else 70)}
        files.update({"query.ts": "export const query = (s: string) => s\n",
                      "results.ts": "export const accepts = (a: number,b: number) => true\n"})
        if docker_tests:
            files["search.test.mjs"] = """
import test from "node:test"
import assert from "node:assert/strict"
import {query} from "./query.ts"
import {accepts} from "./results.ts"
test("empty input", () => assert.equal(query("    "), ""))
test("ignore stale", () => assert.equal(accepts(1, 2), false))
test("current response", () => assert.equal(accepts(2, 2), true))
"""
    elif mode == "compare":
        cases = [dict(kind=kind, path="src/query.ts", function="query", args=[s], expected=s.strip())
                 for kind, s in [("behavior", " hello "), ("regression", "a b")]]
        files = {"query.ts": "export const query = (s: string) => s\n",
                 "agenthub.tests.json": json.dumps(dict(version=1, cases=cases))}
    db, client, url, request, root, source = project_room(
        sample, tmp_path, monkeypatch, question="处理编辑器快速输入时搜索结果乱序，同时清除首尾空白", files=files
    )
    suggestions = [
        dict(to="alpha", text="调整 src/query.ts 的输入"),
        dict(to="bravo", text="在 src/results.ts 校验序号"),
    ]
    real_stdio = SubprocessClaudeCodeRunner.start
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
    anchor = None
    live = None
    if mode in {"direct", "live", "branch", "working"}:
        from fastapi import BackgroundTasks
        from app.routes.messages import create_message
        from app.schemas import MessageCreateRequest
        simulate(monkeypatch, barrier=False)
        if mode == "live":
            from test_live_input import PEER
            peer = PEER.replace("apps/demo/src/styles.css", "src/results.ts")
            def start(self, command, cwd, **options):
                assert "--replay-user-messages" in command
                return real_stdio(self, [sys.executable, "-I", "-X", "utf8", "-u", "-c", peer, "ack",
                                         *command[1:]], cwd, **options)
            monkeypatch.setattr(SubprocessClaudeCodeRunner, "start", start)
            create_message(session.id, MessageCreateRequest(contentMd="@bravo fix search handling in src/results.ts",
                           context={"nativeSession": "new", "liveInput": True}, botMode="direct",
                           directStart=True), BackgroundTasks(), db)
        else:
            create_message(session.id, MessageCreateRequest(contentMd="@alpha fix search handling in src/query.ts",
                           botMode="direct", directStart=True), BackgroundTasks(), db)
    if mode in {"direct", "branch", "working"}:
        assert len(dispatch(db)) == 1
        assert db.exec(select(TaskRun)).one().state == "completed"
        message = db.exec(select(Message).where(Message.sender_type == "user")).one()
        anchor = dict(id=message.id, sessionId=session.id, contentMd=message.content_md,
                      senderType="user", streamState="complete", messageKind="chat")
        if mode == "branch":
            speaking = protocol(monkeypatch, [("finish", "all", "保留原始查询，提交时再去除空白")])
    if mode == "relay":
        speaking = protocol(monkeypatch, [
            ("send", "all", "请 @bravo 检查序列号"), ("finish", "all", "只显示最新结果"),
            ("finish", "all", "取消已过期请求"), ("finish", "all", "单独检查边界条件"),
        ])
    repo = Path(__file__).resolve().parents[3]
    writers = None
    pending = False
    dispatched = []
    checks = None
    # A line protocol connects intercepted browser requests directly to this
    # fixture. No listening socket, production server, user database or provider.
    with ThreadPoolExecutor(max_workers=1) as executor, subprocess.Popen(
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
            screenshots = None
            if os.getenv("AGENTHUB_TEST_ROOM_SHOTS") == "1":
                base = tmp_path_factory.getbasetemp()
                assert base.name == "pytest" and base.parent.name.startswith("agenthub-pytest-api.")
                screenshots = base.parent / ("screenshots-" + mode)
                screenshots.mkdir()
            send(dict(mode=mode, workspace=session.workspace_id, session=session.id, anchor=anchor, dockerTests=docker_tests,
                      screenshots=str(screenshots) if screenshots else None))
            for line in browser.stdout:
                command = json.loads(line)
                if "checks" in command:
                    checks = command["checks"]
                    break
                method, path, body = command["method"], command["path"], command["body"]
                assert path.startswith((f"/sessions/{session.id}/bot-", f"/sessions/{session.id}/turns",
                                        f"/sessions/{session.id}/forks")) or path.startswith(
                    f"/workspaces/{session.workspace_id}/bots/"
                )
                if method != "GET":
                    assert command["control"] == "local-workspace"
                if mode == "live" and live is None:
                    engine = db.get_bind()
                    def work():
                        with DB(engine) as worker:
                            return dispatch(worker)
                    live = executor.submit(work)
                if method == "POST" and path.endswith("/teams") and not body.get("confirm"):
                    assert not speaking
                if method == "POST" and path.endswith("/coding"):
                    assert writers is None and body["mode"] == ("compare" if mode in {"compare", "working"} else "split")
                    if mode == "working":
                        assert body["includeWorking"]
                    if body.get("confirm"):
                        writers = (ask_operator(monkeypatch, to="user") if mode == "assistance"
                                   else simulate(monkeypatch, mode="split" if mode == "split" else "overlap"))
                        pending = True
                        if mode == "working":
                            first = SubprocessCodexRunner.start
                            def reformat(self, command, cwd, **options):
                                path = cwd / "src/query.ts"
                                assert b"trim()" in path.read_bytes()
                                process = first(self, command, cwd, **options)
                                path.write_bytes(b"export const query = (s: string) => (s.trim())\n")
                                return process
                            monkeypatch.setattr(SubprocessCodexRunner, "start", reformat)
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
                    assert git(root, "diff", "--name-only") == ("src/query.ts" if mode == "working" else "")
                response = client.request(method, path, json=body)
                assert response.is_success, (method, path, response.status_code)
                if path.endswith("/project-tests"):
                    assert docker_tests and method == "POST"
                    test_requests.append(body.get("confirm", False))
                    if body.get("confirm"):
                        receipt = response.json()["results"][0]["projectTests"]
                        assert receipt["status"] == "passed" and receipt["passed"] == 3 and receipt["cleaned"]
                    else:
                        assert response.json()["tests"] == ["src/search.test.mjs"]
                if mode == "branch" and method == "POST" and path.endswith("/snapshots"):
                    assert body == {"historical": True}
                    (root / "src/query.ts").write_bytes(b"// manually edited after snapshot\n")
                send(dict(status=response.status_code, json=response.json()))
            assert browser.wait(timeout=15) == 0
            if live:
                # A replay receipt confirms input, not completion of the write.
                live.result(timeout=30)
        finally:
            if browser.poll() is None:
                browser.terminate()
            if live and not live.done():
                from app.task_runs import interrupt_task_run
                db.expire_all()
                run = db.exec(select(TaskRun)).one()
                if run.state not in ("completed", "failed", "interrupted", "cancelled"):
                    interrupt_task_run(db, run.id)
    assert not git(source, "status", "--porcelain")
    if mode == "live":
        assert checks == 4 and len(live.result()) == 1
        assert "保留现有接口" in (root / "src/results.ts").read_text(encoding="utf8")
        db.expire_all()
        assert db.exec(select(TaskRun)).one().state == "completed"
        return
    if mode == "branch":
        assert checks == 10 and len(speaking) == 1 and b".trim()" in (root / "src/query.ts").read_bytes()
        assert "manually edited" not in speaking[0][3]
        assert len(db.exec(select(TaskRun)).all()) == 1
        return
    if mode == "working":
        assert checks == 10 and len(dispatched) == len(writers) == 2
        assert b"trimStart().trimEnd()" in (root / "src/query.ts").read_bytes()
        assert not git(root, "diff", "--cached")
        return
    if mode == "relay":
        assert checks == 10 and len(speaking) == 4 and not db.exec(select(TaskRun)).all()
        assert "只显示最新结果" in speaking[2][3]
        assert "取消已过期请求" not in speaking[3][3] and "只显示最新结果" in speaking[3][3]
        return
    assert test_requests == ([False, False, True] if docker_tests else [])
    assert checks == {"split": 32 if docker_tests else 28, "compare": 18, "direct": 6, "repair": 22, "assistance": 22}[mode]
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
