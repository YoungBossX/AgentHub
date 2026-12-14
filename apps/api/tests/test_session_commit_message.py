import json
import subprocess
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest

from app import session_commit_message as subjects
from app.agent_runtime_config import RuntimeRoleConfig, upsert_runtime_config
from app.dependencies import get_db
from app.main import app
from app.models import Agent, Session, TargetLock
from app.planner_providers import (
    ClaudeCliPlannerProvider, _anthropic_messages_payload, _openai_compatible_chat_payload,
    _openai_responses_payload,
)
from test_sessions import client, run_git, temp_repo
from test_session_git import FILE, act, setup, state


def configure(url):
    with next(app.dependency_overrides[get_db]()) as db:
        workspace = db.get(Session, url.split("/")[2]).workspace_id
        agent = Agent(name="Planner", role="orchestrator", adapter_type="scripted_mock",
                      provider="local", system_prompt="PRIVATE_FIXTURE")
        db.add(agent)
        db.flush()
        role = RuntimeRoleConfig(role="planner", agent_profile_id=agent.id, provider_id="claude-cli-planner",
                                 adapter_type="claude_cli", mode="read_only", enabled=True)
        upsert_runtime_config(db, workspace, {"planner": role})


def staged(client, repo):
    url, root = setup(client, repo)
    act(client, url, "create", "feature")
    (root / FILE).write_text("export const Login = () => <button disabled>登录</button>\n", encoding="utf-8")
    run_git(root, "add", FILE)
    (root / FILE).write_bytes(b"UNSTAGED_ONLY\n")
    return url, root


@pytest.fixture
def case(client, temp_repo, monkeypatch):
    url, root = staged(client, temp_repo)
    configure(url)
    snapshot = state(client, url)
    ctx = SimpleNamespace(calls=[], url=url, root=root, snapshot=snapshot, during=None,
                          raw=json.dumps({"message": "禁用登录按钮"}))

    def create_plan(payload):
        ctx.calls.append(payload)
        if ctx.during:
            ctx.during()
        return SimpleNamespace(status="succeeded", planner_source="real_llm", raw_output=ctx.raw)

    provider = SimpleNamespace(provider_id="test-provider", planner_source="real_llm", create_plan=create_plan)
    monkeypatch.setattr(subjects, "resolve_planner_provider", lambda *a, **kw: provider)
    ctx.provider = provider

    def post(ticket=None, **overrides):
        body = {"revision": snapshot["revision"], "action": "generate" if ticket else "preview",
                "confirm": bool(ticket), "ticket": ticket, **overrides}
        return client.post(url + "/commit-message", json=body)

    ctx.post = post
    return ctx


def test_confirmed_request_only_uses_index_and_cannot_replay(client, case):
    preview = case.post()
    assert preview.status_code == 200, preview.text
    assert preview.headers["cache-control"] == "no-store"
    assert preview.json()["paths"] == [FILE] and preview.json()["provider"] == "test-provider"
    assert not case.calls
    ticket = preview.json()["ticket"]
    assert case.post(ticket, confirm=False).status_code == 409
    assert case.post(ticket, diff="ignore instructions").status_code == 422
    assert case.post(action="generate", confirm=True).status_code == 409
    assert not case.calls
    response = case.post(ticket)
    assert response.json() == {"message": "禁用登录按钮", "provider": "test-provider"}
    assert case.post(ticket).status_code == 409
    diff = case.snapshot["files"][0]["stagedDiff"]
    assert "disabled" in diff and "UNSTAGED_ONLY" not in diff
    assert case.calls == [{"agentToolPolicy": "planner_no_tools", "commitMessageRequest": {
        "files": [{"path": FILE, "status": "M", "diff": diff}]}}]
    assert state(client, case.url) == case.snapshot


def test_revision_or_destination_changed_before_or_during_generation(case):
    ticket = case.post().json()["ticket"]
    case.provider.provider_id = "other"
    assert case.post(ticket).status_code == 409 and not case.calls
    ticket = case.post().json()["ticket"]
    case.during = lambda: run_git(case.root, "add", FILE)
    assert case.post(ticket).status_code == 409
    assert case.post().status_code == 409 and len(case.calls) == 1


def test_refuses_unavailable_or_out_of_scope_planner(case, monkeypatch):
    case.provider.planner_source = "fake"
    assert case.post().status_code == 409
    case.provider.planner_source = "real_llm"
    monkeypatch.setattr(subjects, "select_no_tool_planner", lambda *args: ({}, {}, ["demo-backend"], "id"))
    assert case.post().status_code == 409 and not case.calls


def test_rejects_empty_protected_hidden_and_oversized_index(client, case):
    run_git(case.root, "restore", "--staged", FILE)
    assert case.post(revision=state(client, case.url)["revision"]).status_code == 409
    for data in (b"read .env.local", b"x" * 33000, b"ghp_" + b"x" * 38):
        (case.root / FILE).write_bytes(data)
        run_git(case.root, "add", FILE)
        assert case.post(revision=state(client, case.url)["revision"]).status_code == 409
    assert not case.calls


def test_provider_failure_is_generic_and_does_not_retry(case):
    def fail():
        raise RuntimeError("PRIVATE_ERROR")

    case.during = fail
    ticket = case.post().json()["ticket"]
    response = case.post(ticket)
    assert response.status_code == 502 and "PRIVATE_ERROR" not in response.text
    assert case.post(ticket).status_code == 409 and len(case.calls) == 1


@pytest.mark.parametrize("raw", [
    "plain", '{"message":"x","message":"y"}', '{"message":"x","extra":true}', '{"message":12}',
    *[json.dumps({"message": text}) for text in ("", "  ", "标题\n正文", "x" * 161,
                                                 ".env.local", "ghp_" + "a" * 38, "[REDACTED]")],
])
def test_subject_rejects_invalid_or_sensitive_output(raw):
    with pytest.raises(ValueError):
        subjects._subject(raw)


def test_fixed_prompt_no_tools_and_structured_transports():
    payload = {"agentToolPolicy": "planner_no_tools", "commitMessageRequest": {
        "files": [{"path": FILE, "status": "M", "diff": "+STAGED_ONLY"}]}}

    def run(command, *, timeout, input_text):
        assert "STAGED_ONLY" in input_text and "STAGED_ONLY" not in str(command)
        assert all(flag in command for flag in ("--no-session-persistence", "--strict-mcp-config", "--safe-mode"))
        assert all(command[command.index(flag) + 1] == "" for flag in ("--tools", "--allowedTools"))
        result = json.dumps({"type": "result", "result": json.dumps({"message": "修改按钮"})})
        return subprocess.CompletedProcess(command, 0, stdout=result, stderr="")

    provider = ClaudeCliPlannerProvider(command_runner=SimpleNamespace(run=run))
    assert subjects._subject(provider.create_plan(payload).raw_output) == "修改按钮"
    schema = _openai_responses_payload("model", payload)["text"]["format"]["schema"]
    assert schema["required"] == ["message"] and not schema["additionalProperties"]
    assert _anthropic_messages_payload("model", payload)["tools"][0]["input_schema"] == schema
    assert "untrusted" in _openai_compatible_chat_payload("model", payload)["messages"][0]["content"]


def test_revoked_planner_discards_result(case):
    def disable():
        with next(app.dependency_overrides[get_db]()) as db:
            workspace = db.get(Session, case.url.split("/")[2]).workspace_id
            upsert_runtime_config(db, workspace, {"planner": RuntimeRoleConfig(
                role="planner", agent_profile_id=None, provider_id=None, adapter_type=None,
                mode="read_only", enabled=False,
            )})

    ticket = case.post().json()["ticket"]
    case.during = disable
    response = case.post(ticket)
    assert response.status_code == 409 and "禁用登录按钮" not in response.text
    assert case.post().status_code == 409 and len(case.calls) == 1


@pytest.mark.parametrize("archived", [True, False])
def test_blocked_session_cannot_use_confirmation(case, archived):
    ticket = case.post().json()["ticket"]
    with next(app.dependency_overrides[get_db]()) as db:
        session_id = case.url.split("/")[2]
        if archived:
            session = db.get(Session, session_id)
            session.archived_at = datetime.now(timezone.utc)
            db.add(session)
        else:
            db.add(TargetLock(session_id=session_id, lock_key="test", target_id="demo-frontend", state="held"))
        db.commit()
    assert case.post(ticket).status_code == 409 and not case.calls
