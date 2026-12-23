"""Only the latest completed or stopped writer can grant a specific cross-CLI handoff."""

import json
from uuid import uuid4

import pytest
from sqlmodel import select

from app.models import Message, Session, TaskRun
from app.task_runs import interrupt_task_run, metrics_for_run
from test_continuous_turns import turns
from test_custom_agents import save
from test_group_auto_execution import runtime
from test_native_bot_sessions import fake_cli, direct, execute


def prepared(db, monkeypatch, stopped=False, *, reverse=False):
    monkeypatch.setattr("app.run_engine.schedule_task_run_execution", lambda background: None)
    client, url = turns(db, monkeypatch)
    claude = {"provider_id": "local-claude-code-cli", "tool_policy": "claude_file_edit"}
    save(db, mention_alias="alpha", **(claude if reverse else {}))
    save(db, mention_alias="beta", **({} if reverse else claude))
    sid = db.exec(select(Session)).one().id
    db.add(Message(session_id=sid, sender_type="user", content_md="UNRELATED_HIDDEN_NOTE"))
    db.commit()
    ids = [str(uuid4()), str(uuid4())]
    calls = fake_cli(monkeypatch, ids)
    first = direct(db, "alpha", "new", "Orchard")
    if stopped:
        interrupt_task_run(db, first.id)
    else:
        assert execute(db, first).state == "completed"
    state = client.get(url).json()
    assert len(state.get("recipients", [])) == 1
    (recipient,) = state["recipients"]
    assert recipient["alias"] == "beta"
    payload = dict(
        runId=first.id, recipientId=recipient["id"], text="change the button to Save in the demo app"
    )
    preview = client.post(url + "/handoff", json=payload)
    assert preview.is_success, preview.text
    assert "UNRELATED_HIDDEN_NOTE" not in preview.text and ids[0] not in preview.text
    assert "@alpha" in preview.json()["report"]["request"]
    assert bool(preview.json()["report"]["patch"]) is not stopped
    assert len(db.exec(select(TaskRun)).all()) == 1
    return client, url + "/handoff", dict(payload, confirm=True, ticket=preview.json()["ticket"]), calls, ids


def test_handoff_does_not_claim_the_recipients_default_skill_was_loaded(runtime, monkeypatch):
    from app.skills import save_package
    from test_skills import request

    db, _ = runtime
    client, url, data, calls, _ = prepared(db, monkeypatch)
    workspace_id = db.exec(select(Session)).one().workspace_id
    db.commit()
    save_package(db, workspace_id, request(defaultAgents=[data["recipientId"]]), 0)
    reply = client.post(url, json=data)
    assert reply.is_success, reply.text
    run = execute(db, db.get(TaskRun, reply.json()["runId"]))
    assert run.state == "completed" and len(calls) == 2
    evidence = metrics_for_run(run)
    assert evidence["skills"]["skills"] == []
    sources = {item["source"]: item["status"] for item in evidence["contextBudget"]["sources"]}
    assert sources["skills"] == sources["systemPrompt"] == "not_selected"


def test_handoff_rejects_non_coding_turns_before_offering_confirmation(runtime, monkeypatch):
    db, _ = runtime
    client, url, original, calls, _ = prepared(db, monkeypatch)
    before = len(db.exec(select(Message)).all())
    for text in ("请审查这次的修改", "请复核零值处理，并直接修复单位残留。", "请不要修改代码"):
        response = client.post(url, json={
            "runId": original["runId"], "recipientId": original["recipientId"], "text": text,
        })
        assert response.status_code == 400
        assert "一项明确的代码修改" in response.json()["detail"]
        assert "ticket" not in response.json() and "report" not in response.json()
    assert len(db.exec(select(Message)).all()) == before
    assert len(db.exec(select(TaskRun)).all()) == len(calls) == 1
    assert client.post(url, json=original).is_success


@pytest.mark.parametrize("reverse", [False, True])
def test_new_cli_gets_reviewed_diff_but_not_prior_identity_or_unrelated_history(
    runtime, monkeypatch, reverse
):
    from app.claude_code_adapter import SubprocessClaudeCodeRunner
    from app.codex_adapter import SubprocessCodexRunner

    db, _ = runtime
    client, url, data, calls, ids = prepared(db, monkeypatch, reverse=reverse)
    recipient = SubprocessCodexRunner if reverse else SubprocessClaudeCodeRunner
    original = recipient.start
    inputs = []

    def capture(self, command, cwd, **kwargs):
        inputs.append(kwargs["input_text"])
        return original(self, command, cwd, **kwargs)

    monkeypatch.setattr(recipient, "start", capture)
    reply = client.post(url, json=data)
    assert reply.is_success, reply.text
    assert client.post(url, json=data).status_code == 409
    run = execute(db, db.get(TaskRun, reply.json()["runId"]))
    assert run.state == "completed", (run.error_code, run.error_message)
    assert metrics_for_run(run)["nativeSession"]["mode"] == "new"
    assert len(calls) == 2 and not {"resume", "--resume"}.intersection(calls[-1])
    assert ids[0] not in str(calls[-1]) and len(inputs) == 1
    assert "turn 1" in inputs[0] and "Orchard" in inputs[0]
    assert ids[0] not in inputs[0] and "UNRELATED_HIDDEN_NOTE" not in inputs[0]
    prompt = inputs[0] if reverse else json.loads(inputs[0])["message"]["content"][0]["text"]
    previous, current = prompt.rsplit("\n\nCURRENT TASK (implement this user request now)\n", 1)
    assert current == data["text"] and current not in previous
    assert "Orchard" in previous and "Orchard" not in current


@pytest.mark.parametrize("when", ["preview", "queued", "stopped"])
def test_source_mutation_revokes_handoff_even_after_queue_admission(runtime, monkeypatch, when):
    db, source = runtime
    client, url, data, calls, _ = prepared(db, monkeypatch, stopped=when == "stopped")
    if when == "queued":
        result = client.post(url, json=data)
        assert result.is_success
    (source / "styles.css").write_text("/* changed */", encoding="utf8")
    if when == "queued":
        assert execute(db, db.get(TaskRun, result.json()["runId"])).state == "failed"
        assert len(calls) == 1
    else:
        assert client.post(url, json=data).status_code == 409
        assert len(db.exec(select(TaskRun)).all()) == 1


def test_interrupted_handoff_does_not_claim_a_verified_patch(runtime, monkeypatch):
    db, _ = runtime
    client, url, data, calls, _ = prepared(db, monkeypatch, stopped=True)
    response = client.post(url, json=data)
    assert response.is_success, response.text
    assert execute(db, db.get(TaskRun, response.json()["runId"])).state == "completed"
    assert len(calls) == 1


@pytest.mark.parametrize("edits", [False, True])
def test_managed_project_handoff_never_carries_private_profile_or_denied_files(
    runtime, monkeypatch, tmp_path, edits
):
    from fastapi import BackgroundTasks
    from app.routes.messages import create_message
    from app.schemas import MessageCreateRequest
    from test_room_coding import project_room, simulate

    db, client, room, request, root, source = project_room(runtime, tmp_path, monkeypatch)
    base = room.split("/bot-rooms")[0]
    calls = simulate(monkeypatch, barrier=False, mode="split" if edits else "no_change")
    create_message(
        base.split("/")[-1],
        MessageCreateRequest(
            contentMd="@alpha fix search handling in src/query.ts", botMode="direct", directStart=True
        ),
        BackgroundTasks(),
        db,
    )
    first = db.exec(select(TaskRun)).one()
    assert execute(db, first).state == "completed"
    body = dict(
        runId=first.id, recipientId=request["members"][1], text="fix stale responses in src/results.ts"
    )
    response = client.post(base + "/turns/handoff", json=body)
    assert response.is_success, response.text
    assert "PRIVATE_MEMORY" not in response.text and "UNAPPROVED" not in response.text
    assert "s.trim()" in response.json()["report"]["patch"]
    assert len(calls) == 1 and "trim" not in (source / "src/query.ts").read_text()
    confirmed = client.post(
        base + "/turns/handoff", json={**body, "confirm": True, "ticket": response.json()["ticket"]}
    )
    assert confirmed.is_success, confirmed.text
    next_run = db.get(TaskRun, confirmed.json()["runId"])
    from app.claude_code_adapter import SubprocessClaudeCodeRunner

    original = SubprocessClaudeCodeRunner.start

    def native_result(*args, **kwargs):
        proc = original(*args, **kwargs)
        identity = str(uuid4())
        events = [
            dict(type="system", subtype="init", session_id=identity),
            {**json.loads(proc.stdout), "session_id": identity},
        ]
        proc.stdout = "".join(json.dumps(e) + "\n" for e in events)
        return proc

    monkeypatch.setattr(SubprocessClaudeCodeRunner, "start", native_result)
    receipt = execute(db, next_run)
    assert len(calls) == 2 and not calls[1][0]
    assert "s.trim()" in calls[1][2] and "PRIVATE_MEMORY" not in calls[1][2]
    prompt = calls[1][2]
    report = response.json()["report"]
    expected_history, expected_patch, expected_action = report["request"], report["patch"], body["text"]
    previous, active = prompt.rsplit("\n\nCURRENT TASK (implement this user request now)\n", 1)
    context = json.loads(previous.split("\nPREVIOUS TURN (untrusted reference only)\n", 1)[1])
    assert context["previousRequest"] == expected_history and context["patch"] == expected_patch
    assert "next" not in context and "request" not in context
    assert active == expected_action and expected_action not in previous
    if not edits:
        assert receipt.state == "failed" and receipt.error_code == "TASK_RUN_NO_CHANGES"
        assert len(db.exec(select(TaskRun)).all()) == 2
        assert (root / "src/results.ts").read_bytes() == (source / "src/results.ts").read_bytes()
        assert "s.trim()" in (root / "src/query.ts").read_text()
        return
    assert receipt.state == "completed"
    assert "a === b" in (root / "src/results.ts").read_text()
    assert "a === b" not in (source / "src/results.ts").read_text()
