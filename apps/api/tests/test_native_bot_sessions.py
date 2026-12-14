"""Isolated SQLite / real dispatcher tests with local CLI protocol fixtures."""
import asyncio
import json
from uuid import uuid4

import pytest
from sqlmodel import Session as DbSession, select

from app.models import Message, Session, TaskRun
from app.planning import plan_for_message
from app.run_engine import BoundedRunDispatcher
from app.task_runs import create_task_run, metrics_for_run
from test_custom_agents import save
from test_group_auto_execution import runtime


def direct(db, alias, mode, title):
    message = Message(session_id=db.exec(select(Session)).one().id, sender_type="user",
                      content_md=f"@{alias} change the demo app heading to {title}",
                      context_json=json.dumps({"_botMode": "direct", "nativeSession": mode}))
    db.add(message)
    db.commit()
    task, = plan_for_message(db, message, message.content_md)
    return create_task_run(db, task.id)


def execute(db, run):
    rid = run.id
    asyncio.run(BoundedRunDispatcher().run_until_idle(db))
    db.expire_all()
    return db.get(TaskRun, rid)


def fake_cli(monkeypatch, identities):
    from app.provider_gateway import ProviderHealthResult
    from app.codex_adapter import SubprocessCodexRunner
    from app.claude_code_adapter import SubprocessClaudeCodeRunner
    from test_codex_adapter import FakeCodexProcess

    commands = []
    def health(self, provider):
        return ProviderHealthResult(provider_id=provider.provider_id, adapter_type=provider.adapter_type,
                                    status="healthy", available=True, reason="fixture")

    def start(self, command, cwd, **kwargs):
        assert kwargs.get("input_text")
        current = identities[len(commands)]
        commands.append(command)
        path = cwd / "apps/demo/src/styles.css"
        with path.open("a", encoding="utf-8") as out:
            out.write(f"\n/* turn {len(commands)} */\n")
        if isinstance(self, SubprocessCodexRunner):
            events = [{"type": "thread.started", "thread_id": current}, {"type": "turn.completed"}]
        else:
            events = [{"type": "system", "subtype": "init", "session_id": current},
                      {"type": "result", "subtype": "success", "session_id": current, "result": "OK"}]
        return FakeCodexProcess(stdout="".join(json.dumps(e)+"\n" for e in events))

    monkeypatch.setattr("app.provider_gateway.ProviderHealthProbe._check_cli_provider", health)
    monkeypatch.setattr(SubprocessCodexRunner, "start", start)
    monkeypatch.setattr(SubprocessClaudeCodeRunner, "start", start)
    return commands


@pytest.mark.parametrize("claude", [False, True])
def test_resume_after_reopen(runtime, monkeypatch, claude):
    db, _ = runtime
    save(db, mention_alias="alpha", **({"provider_id": "local-claude-code-cli",
         "tool_policy": "claude_file_edit"} if claude else {}))
    identity = str(uuid4())
    commands = fake_cli(monkeypatch, [identity, identity])
    run = execute(db, direct(db, "alpha", "new", "Morning"))
    assert run.state == "completed", (run.error_code, run.error_message)
    assert identity not in json.dumps(metrics_for_run(run))
    assert "--ephemeral" not in commands[0] and "--no-session-persistence" not in commands[0]
    with DbSession(db.get_bind()) as reopened:
        resumed = execute(reopened, direct(reopened, "alpha", "resume", "Evening"))
        assert resumed.state == "completed", (resumed.error_code, resumed.error_message)
        assert metrics_for_run(resumed)["nativeSession"]["sourceRunId"] == run.id
        assert identity not in json.dumps(metrics_for_run(resumed))
    assert len(commands) == 2
    assert commands[1][commands[1].index("--resume" if claude else "resume")+1] == identity
    from app.guardrails import evaluate_command
    from app.native_sessions import NativeLaunch

    adapter = "claude_code" if claude else "codex"
    for command, expected in zip(commands, [NativeLaunch(adapter), NativeLaunch(adapter, identity)]):
        args = {"expected_native": expected, "expected_cwd": run.worktree_path}
        assert evaluate_command(command, **args).allowed
        assert not evaluate_command(command, expected_cwd=run.worktree_path).allowed
        for flag in (["--safe-mode", "--restricted", "--strict-mcp-config"] if claude else
                     ["--ignore-rules", "--sandbox", "--ignore-user-config"]):
            assert not evaluate_command([arg for arg in command if arg != flag], **args).allowed
    for bad in ("--last", str(uuid4()), "topic-name"):
        forged = [bad if arg == identity else arg for arg in commands[1]]
        assert not evaluate_command(forged, expected_native=NativeLaunch(adapter, identity),
                                    expected_cwd=run.worktree_path).allowed


def test_wrong_provider_session_never_succeeds_and_explicit_restart_is_fresh(runtime, monkeypatch):
    from fastapi.testclient import TestClient
    from app.main import app, get_db
    from app.models import TaskRunEvent

    db, _ = runtime
    save(db, mention_alias="alpha")
    ids = [str(uuid4()) for _ in range(3)]
    commands = fake_cli(monkeypatch, ids)
    first = execute(db, direct(db, "alpha", "new", "Alpha"))
    assert first.state == "completed"
    failed = execute(db, direct(db, "alpha", "resume", "Delta"))
    assert failed.state == "failed" and failed.error_code == "NATIVE_SESSION_MISMATCH"
    assert len(commands) == 2
    assert not any(ids[0] in e.payload_json for e in db.exec(select(TaskRunEvent)))
    monkeypatch.setitem(app.dependency_overrides, get_db, lambda: db)
    monkeypatch.setattr("app.routes.task_runs.schedule_task_run_execution", lambda *_: None)
    path = f"/tasks/{failed.task_id}/native-session/new"
    client = TestClient(app)
    assert client.post(path, json={"previousRunId": first.id}).status_code == 409
    body = {"previousRunId": failed.id}
    response = client.post(path, json=body)
    assert response.status_code == 200, response.text
    assert client.post(path, json=body).status_code == 409
    fresh = execute(db, db.get(TaskRun, response.json()["taskRunId"]))
    assert fresh.state == "completed" and metrics_for_run(fresh)["nativeSession"]["mode"] == "new"
    assert len(commands) == 3 and "resume" not in commands[-1]


def test_unconfirmed_session_cannot_be_reused(runtime, monkeypatch):
    db, _ = runtime
    save(db, mention_alias="alpha")
    commands = fake_cli(monkeypatch, [None])
    run = execute(db, direct(db, "alpha", "new", "Summer"))
    assert run.state == "failed" and run.error_code == "NATIVE_SESSION_UNVERIFIED"
    assert len(commands) == 1


def test_resume_rejects_peer_and_changed_profile(runtime, monkeypatch):
    from app.task_runs import TaskRunLifecycleError

    db, _ = runtime
    profile = save(db, mention_alias="alpha")
    save(db, mention_alias="beta")
    commands = fake_cli(monkeypatch, [str(uuid4())])
    run = execute(db, direct(db, "alpha", "new", "Summer"))
    assert run.state == "completed"
    profile.system_prompt = "Different prompt"
    db.add(profile)
    db.commit()
    with pytest.raises(TaskRunLifecycleError, match="原生会话"):
        direct(db, "alpha", "resume", "Fall")
    from app.native_sessions import _previous
    owner = json.loads(run.metrics_json)["_nativeSession"]["owner"]
    for index in range(4):
        changed = owner.copy()
        changed[index] = str(uuid4())
        assert _previous(db, changed[1], changed) == (None, {})
    assert len(commands) == 1


def test_reject_forged_native_session_context_before_creating_task(runtime, monkeypatch):
    from fastapi.testclient import TestClient
    from app.main import app, get_db
    from app.models import Task

    db, _ = runtime
    save(db, mention_alias="alpha")
    monkeypatch.setitem(app.dependency_overrides, get_db, lambda: db)
    client = TestClient(app)
    path = f"/sessions/{db.exec(select(Session)).one().id}/messages"
    for mode, value in [("direct", "--last"), ("direct", {"id": str(uuid4())}), ("coordinated", "new")]:
        res = client.post(path, json={"contentMd": "@alpha change demo app heading to Sky",
                                      "botMode": mode, "context": {"nativeSession": value}})
        assert res.status_code == 400
    assert not db.exec(select(Task)).all()


def test_changed_worktree_fails_before_launch(runtime, monkeypatch, tmp_path):
    from app.native_sessions import launch_for
    from app.task_run_scope import TaskRunScopeError
    from app.models import Task

    db, _ = runtime
    save(db, mention_alias="alpha")
    save(db, mention_alias="bravo")
    commands = fake_cli(monkeypatch, [str(uuid4())])
    first = execute(db, direct(db, "alpha", "new", "Morning"))
    assert first.state == "completed"
    follow = direct(db, "alpha", "resume", "Evening")
    session = db.exec(select(Session)).one()
    session.worktree_path = str(tmp_path)
    db.add(session)
    db.commit()
    with pytest.raises(TaskRunScopeError, match="原生会话"):
        launch_for(db, session, db.get(Task, follow.task_id), follow, json.loads(follow.metrics_json), "codex")
    assert len(commands) == 1


def test_http_explicit_start_after_missing_session_and_duplicate_click(runtime, monkeypatch):
    from fastapi.testclient import TestClient
    from app.main import app, get_db
    from app.models import Task

    db, _ = runtime
    save(db, mention_alias="alpha")
    monkeypatch.setitem(app.dependency_overrides, get_db, lambda: db)
    monkeypatch.setattr("app.routes.task_runs.schedule_task_run_execution", lambda *_: None)
    client = TestClient(app)
    path = f"/sessions/{db.exec(select(Session)).one().id}/messages"
    res = client.post(path, json={"contentMd": "@alpha change the demo app heading to Sky",
                                 "botMode": "direct", "context": {"nativeSession": "resume"}})
    assert res.status_code == 201, res.text
    task = db.exec(select(Task)).one()
    path = f"/tasks/{task.id}"
    rejected = client.post(path + "/runs")
    assert rejected.status_code == 400 and "新建并保留" in rejected.text
    assert not db.exec(select(TaskRun)).all()
    fresh = path + "/native-session/new"
    assert client.post(fresh, json={"previousRunId": None}).status_code == 200
    assert client.post(fresh, json={"previousRunId": None}).status_code == 409
    assert len(db.exec(select(TaskRun)).all()) == 1


def test_other_same_role_bot_cannot_resume(runtime, monkeypatch):
    from app.task_runs import TaskRunLifecycleError

    db, _ = runtime
    save(db, mention_alias="alpha")
    save(db, mention_alias="bravo")
    commands = fake_cli(monkeypatch, [str(uuid4())])
    assert execute(db, direct(db, "alpha", "new", "Morning")).state == "completed"
    with pytest.raises(TaskRunLifecycleError, match="原生会话"):
        direct(db, "bravo", "resume", "Evening")
    assert len(commands) == 1


def test_new_python_process_can_resolve_saved_thread_without_launching_cli(runtime, monkeypatch):
    import subprocess
    import sys
    from pathlib import Path

    db, _ = runtime
    save(db, mention_alias="alpha")
    identity = str(uuid4())
    commands = fake_cli(monkeypatch, [identity])
    assert execute(db, direct(db, "alpha", "new", "Morning")).state == "completed"
    queued = direct(db, "alpha", "resume", "Evening")
    script = """
import hashlib, json, sys
from sqlmodel import Session as DbSession
from app.db_engine import create_runtime_engine
from app.models import TaskRun, Task, Session
from app.native_sessions import launch_for
engine = create_runtime_engine(sys.argv[1])
with DbSession(engine) as db:
    run = db.get(TaskRun, sys.argv[2])
    task = db.get(Task, run.task_id)
    session = db.get(Session, task.session_id)
    native = launch_for(db, session, task, run, json.loads(run.metrics_json), "codex")
    print(hashlib.sha256(native.resume_id.encode()).hexdigest())
engine.dispose()
"""
    import hashlib
    result = subprocess.run([sys.executable, "-B", "-c", script, str(db.get_bind().url), queued.id],
                            cwd=Path(__file__).resolve().parents[1], capture_output=True,
                            text=True, timeout=30, check=True)
    assert result.stdout.strip() == hashlib.sha256(identity.encode()).hexdigest()
    assert len(commands) == 1
