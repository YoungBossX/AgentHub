"""Identity, ownership and CLI contract acceptance in isolated SQLite and Git fixtures."""
import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlmodel import select

from app.agent_runtime_config import upsert_runtime_config
from app.bot_settings import BotSettings, bot_settings
from app.claude_code_adapter import ClaudeCodeAdapter
from app.codex_adapter import CodexAdapter
from app.group_execution import enqueue_ready_group_tasks
from app.group_timeline import group_timeline
from app.guardrails import evaluate_command
from app.handoffs import review_write_dependency
from app.main import app, get_db, task_run_response
from app.models import Message, Session, Task, TaskRun
from app.planning import parse_bot_recipients, plan_for_message
from app.planning_intents import MentionParseError
from app.run_engine import agent_run_request_for
from app.task_runs import create_task_run, transition_task_run
from test_custom_agents import db, save, task, workspace_id
from test_group_auto_execution import group, runtime


def test_policy_inference_api_directory_settings_and_rollback(db):
    wid = workspace_id(db)
    base = f"/workspaces/{wid}"
    settings = {"duty": "可访问性专家", "memory": "personal marker", "effort": "high", "model": "my-model.1"}
    payload = {"displayName": "Alpha", "mentionAlias": "alpha", "providerId": "local-codex-cli",
               "toolPolicy": "codex_coding", "supportedTargets": ["demo-frontend"],
               "capabilityTags": ["code_write"], "botSettings": settings}
    app.dependency_overrides[get_db] = lambda: db
    try:
        client = TestClient(app)
        result = client.post(base + "/custom-agents", json=payload)
        assert result.status_code == 201, result.text
        pid = result.json()["id"]
        assert result.json()["role"] == "frontend"
        assert "personal marker" not in client.get(base + "/agents").text
        assert "personal marker" not in client.get(base + "/runtime-config").text
        assert client.post(base + "/custom-agents", json=payload).status_code == 400
        for invalid in ({"model": "--danger"}, {"effort": "unsafe"}, {"memory": "m" * 2001}, {"shell": True}):
            assert client.put(base + "/custom-agents/" + pid, json={**payload, "botSettings": invalid}).status_code == 422
        upsert_runtime_config(db, wid, {})
        db.expire_all()
        entries = client.get(base + "/agent-directory").json()["entries"]
        assert next(e for e in entries if e["id"] == pid)["botSettings"] == settings
        legacy = {key: v for key, v in payload.items() if key != "botSettings"}
        assert client.put(base + "/custom-agents/" + pid, json={**legacy, "mentionAlias": "renamed"}).status_code == 200
        assert bot_settings(db, wid)[pid].memory == "personal marker"
    finally:
        app.dependency_overrides.pop(get_db)


def test_independent_settings_frozen_native_arguments_and_no_leak(db):
    one = save(db, bot_settings=BotSettings(duty="Design", memory="ONE_NOTE", model="alpha", effort="high"))
    two = save(db, mention_alias="bravo", provider_id="local-claude-code-cli", tool_policy="claude_file_edit",
               bot_settings=BotSettings(duty="Audit", memory="TWO_NOTE", model="sonnet", effort="low"))
    for profile, adapter, wanted, other in [(one, "codex", "ONE_NOTE", "TWO_NOTE"), (two, "claude_code", "TWO_NOTE", "ONE_NOTE")]:
        run = create_task_run(db, task(db, profile).id)
        request = agent_run_request_for(db, run, adapter_type=adapter)
        assert wanted in request.instruction and other not in request.instruction
        assert wanted not in json.dumps(task_run_response(db, run).metrics_json)
        assert request.use_stdin
        cwd = Path(request.worktree_path).resolve()
        args = (CodexAdapter()._build_command(request, cwd) if adapter == "codex"
                else ClaudeCodeAdapter()._build_command(request))
        launch = request.permission_profile["launch"]
        assert wanted not in str(args)
        assert args[1:3] == ["--model", "alpha" if adapter == "codex" else "sonnet"]
        assert args[3:5] == (["-c", 'model_reasoning_effort="high"'] if adapter == "codex" else ["--effort", "low"])
        assert evaluate_command(args, expected_cwd=cwd, expected_launch=launch).allowed
        assert not evaluate_command(args, expected_cwd=cwd).allowed
        assert not evaluate_command([*args[:2], "other", *args[3:]], expected_cwd=cwd, expected_launch=launch).allowed
        assert not evaluate_command([*args[:5], "--tools", "Bash", *args[5:]], expected_cwd=cwd, expected_launch=launch).allowed
        transition_task_run(db, run.id, "failed", error_code="TEST_STOP", error_message="Controlled test stop")


def pair(db):
    a = save(db, mention_alias="alpha", display_name="Same", bot_settings=BotSettings(memory="FIRST"))
    b = save(db, mention_alias="bravo", display_name="Same", provider_id="local-claude-code-cli",
             tool_policy="claude_file_edit", bot_settings=BotSettings(memory="SECOND"))
    return a, b


def test_two_real_adapter_selections_same_target_and_current_review_dependency(runtime):
    db, _ = runtime
    a, b = pair(db)
    first, second, review = group(db, content="@alpha @bravo @alpha @qa for demo app change button to Continue")
    plans = [json.loads(t.plan_json) for t in (first, second)]
    assert [p["agentProfileId"] for p in plans] == [a.id, b.id]
    assert [p["profileId"] for p in plans[0]["groupAssignment"]["participants"]] == [a.id, b.id, None]
    assert json.loads(second.depends_on_task_ids) == [first.id]
    assert review_write_dependency(db, review, "demo-frontend").id == second.id
    first_id, = enqueue_ready_group_tasks(db)
    assert not enqueue_ready_group_tasks(db)
    first_run = db.get(TaskRun, first_id)
    assert json.loads(first_run.metrics_json)["adapterType"] == "codex"
    assert "FIRST" in agent_run_request_for(db, first_run, adapter_type="codex").instruction
    page = group_timeline(db, first.session_id, first.created_by_message_id, run_id=None, before=None, limit=30)
    assert [t.mentionAlias for t in page.tasks] == ["alpha", "bravo", None]
    assert db.exec(select(TaskRun).where(TaskRun.task_id == second.id)).first() is None
    transition_task_run(db, first_id, "streaming")
    transition_task_run(db, first_id, "completed")
    enqueue_ready_group_tasks(db)
    second_run = db.exec(select(TaskRun).where(TaskRun.task_id == second.id)).one()
    assert json.loads(second_run.metrics_json)["adapterType"] == "claude_code"
    request = agent_run_request_for(db, second_run, adapter_type="claude_code")
    assert "SECOND" in request.instruction and "FIRST" not in request.instruction


def test_same_policy_reviewer_ownership_and_direct_rejections(db):
    for alias in ("review-one", "review-two"):
        save(db, mention_alias=alias, role="review", provider_id="local-claude-code-cli",
             tool_policy="claude_read_only", capability_tags=["code_review"])
    recipients = "@review-one @review-two"
    with pytest.raises(MentionParseError):
        parse_bot_recipients(db, recipients, workspace_id(db), "direct")
    msg = Message(session_id=db.exec(select(Session)).one().id, sender_type="user",
                  content_md=recipients + " review demo app", context_json='{"_botMode":"coordinated"}')
    db.add(msg)
    db.commit()
    tasks = plan_for_message(db, msg, msg.content_md)
    assert [json.loads(t.plan_json)["agentMentionAlias"] for t in tasks] == ["review-one", "review-two"]
    assert all(json.loads(t.plan_json)["readOnly"] for t in tasks)


def test_ambiguous_coordinator_and_group_size_are_rejected(db):
    save(db, role="orchestrator", mention_alias="boss", provider_id="claude-cli-planner",
         tool_policy="planner_no_tools", capability_tags=["code_review"])
    with pytest.raises(MentionParseError):
        parse_bot_recipients(db, "@boss @orchestrator @frontend", workspace_id(db), "coordinated")
    for i in range(7):
        save(db, mention_alias=f"writer-{i}")
    msg = Message(session_id=db.exec(select(Session)).one().id, sender_type="user",
                  content_md=" ".join(f"@writer-{i}" for i in range(7)) + " update demo app button")
    db.add(msg)
    db.commit()
    with pytest.raises(MentionParseError, match="6"):
        plan_for_message(db, msg, msg.content_md)
    assert db.exec(select(Task)).all() == []


def test_one_id_can_handle_both_targets_but_rejects_a_forged_binding(runtime):
    db, _ = runtime
    profile = save(db, role="auto", mention_alias="flex", supported_targets=["demo-frontend", "demo-backend"])
    assert json.loads(profile.supported_modes_json) == ["frontend", "backend"]
    for bad in ({"profileId": "wrong"}, {"profileId": profile.id, "mode": "review"}):
        with pytest.raises(MentionParseError):
            parse_bot_recipients(db, "@flex update demo app", workspace_id(db), "direct", {"flex": bad})
    session = db.exec(select(Session)).one()
    msg = Message(session_id=session.id, sender_type="user", content_md="@flex update demo backend API",
                  context_json=json.dumps({"_botMode": "direct", "botBindings": {
                      "flex": {"profileId": profile.id, "mode": "backend"}}}))
    db.add(msg)
    db.commit()
    assignment, = plan_for_message(db, msg, msg.content_md)
    assert json.loads(assignment.plan_json)["targetId"] == "demo-backend"
    run = create_task_run(db, assignment.id)
    selection = json.loads(run.metrics_json)["agentSelection"]["customProfile"]
    assert selection["id"] == profile.id and selection["role"] == "backend"


def test_message_pins_nonprefix_alias_even_after_name_reuse(db):
    from app.custom_agents import save_custom_agent
    from test_custom_agents import value

    profile = save(db, mention_alias="chosen")
    session = db.exec(select(Session)).one()
    app.dependency_overrides[get_db] = lambda: db
    try:
        client = TestClient(app)
        url = f"/sessions/{session.id}/messages"
        payload = {"contentMd": "update demo app button @chosen", "botMode": "coordinated",
                   "context": {"groupExecution": "manual"}}
        response = client.post(url, json=payload)
        assert response.status_code == 201, response.text
        msg = db.get(Message, response.json()["id"])
        expected = {"chosen": {"profileId": profile.id, "mode": "frontend"}}
        assert json.loads(msg.context_json)["botBindings"] == expected
        save_custom_agent(db, workspace_id=workspace_id(db), profile_id=profile.id, value=value(mention_alias="renamed"))
        save(db, mention_alias="chosen")
        with pytest.raises(MentionParseError):
            plan_for_message(db, msg, msg.content_md)
        payload["context"]["botBindings"] = expected
        assert client.post(url, json=payload).status_code == 400
        assert len(db.exec(select(Task)).all()) == 1
    finally:
        app.dependency_overrides.pop(get_db)


def test_retries_and_disabled_peers_never_substitute_same_duty_profiles(runtime):
    from app.task_runs import retry_task_run

    db, _ = runtime
    a, b = pair(db)
    first, second = group(db, content="@alpha @bravo change the demo app button to Next")
    rid, = enqueue_ready_group_tasks(db)
    transition_task_run(db, rid, "failed", error_code="CONTROLLED_STOP", error_message="Stopped before write")
    assert enqueue_ready_group_tasks(db) == []
    retry = retry_task_run(db, rid)
    assert retry.task_id == first.id
    assert json.loads(retry.metrics_json)["agentSelection"]["customProfile"]["id"] == a.id
    b.status = "disabled"
    db.add(b)
    db.commit()
    transition_task_run(db, retry.id, "completed")
    assert not enqueue_ready_group_tasks(db)
    assert db.exec(select(TaskRun).where(TaskRun.task_id == second.id)).first() is None
    db.refresh(second)
    assert json.loads(second.plan_json)["groupExecutionError"]["code"]
