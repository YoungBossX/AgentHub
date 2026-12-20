"""One fresh attempt per approval, same fixed split slots and current peer evidence."""

import json
from pathlib import Path

import pytest
from sqlmodel import select

from app.models import AgentProfileDraft, TaskRun
from test_custom_agents import save
from test_group_auto_execution import runtime
from test_room_assistance import dispatch
from test_room_coding import (
    FakeCodexProcess,
    SubprocessCodexRunner,
    SubprocessClaudeCodeRunner,
    accept,
    git,
    project_room,
    run,
    simulate,
    submit,
)


def setup(runtime, tmp_path, monkeypatch, mode, *, compare=False):
    db, client, url, data, root, source = project_room(runtime, tmp_path, monkeypatch)
    targets = json.loads(db.get(AgentProfileDraft, data["members"][0]).supported_targets_json)
    charlie = save(db, mention_alias="charlie", display_name="接手", supported_targets=targets)
    members = [*data["members"], charlie.id]
    updated = client.put(url, json=dict(members=members, version=data["version"], name="开发组"))
    data.update(version=updated.json()["room"]["version"])
    if compare:
        data.update(mode="compare", assignments=[])
    simulate(monkeypatch, mode=mode)
    endpoint = submit(client, url, data)
    run(db)
    view = client.get(endpoint).json()
    first, second = view["candidates"]
    request = dict(
        runId=second["runId"], memberId=members[2], assignment="只改 src/results.ts，严格比较两个序号。"
    )
    return db, client, endpoint, root, source, first, second, request


def approve(client, endpoint, data):
    result = client.post(endpoint + "/repair", json=data)
    assert result.status_code == 200, result.text
    preview = result.json()
    assert preview["member"]["id"] == data["memberId"]
    assert preview["assignment"] == data["assignment"] and preview["files"] == [
        "src/query.ts",
        "src/results.ts",
    ]
    assert preview["preserved"][0]["files"] == ["src/query.ts"]
    return dict(**data, confirm=True, ticket=preview["ticket"])


@pytest.mark.parametrize("mode", ["overlap", "fail"])
def test_repair_changes_one_attempt_only_then_combines(runtime, tmp_path, monkeypatch, mode):
    db, client, endpoint, root, source, first, second, request = setup(runtime, tmp_path, monkeypatch, mode)
    if mode == "fail":
        request["memberId"] = second["bot"]["id"]
        assert (
            client.post(
                endpoint + "/repair",
                json={**request, "runId": first["runId"], "memberId": first["bot"]["id"]},
            ).status_code
            == 409
        )
    assert (
        client.post(endpoint + "/repair", json={**request, "memberId": first["bot"]["id"]}).status_code == 409
    )
    preview = approve(client, endpoint, request)
    assert len(db.exec(select(TaskRun)).all()) == 2
    db.rollback()
    calls = []

    def start(self, command, cwd, *, input_text, **kwargs):
        codex = isinstance(self, SubprocessCodexRunner)
        calls.append((codex, cwd, input_text))
        assert b"trim" not in (cwd / "src/query.ts").read_bytes()
        (cwd / "src/results.ts").write_bytes(b"export const accepts = (a: number,b: number) => a === b\n")
        answer = (
            {"type": "turn.completed"} if codex else {"type": "result", "subtype": "success", "result": "ok"}
        )
        return FakeCodexProcess(stdout=json.dumps(answer) + "\n")

    for cls in (SubprocessCodexRunner, SubprocessClaudeCodeRunner):
        monkeypatch.setattr(cls, "start", start)
    result = client.post(endpoint + "/repair", json=preview)
    assert result.status_code == 200, result.text
    assert client.post(endpoint + "/repair", json=preview).status_code == 409
    assert len(dispatch(db)) == 1 and not dispatch(db)
    assert len(calls) == 1 and calls[0][0] == (mode == "overlap")
    assert calls[0][1] != Path(db.get(TaskRun, second["runId"]).worktree_path)
    assert "PRIVATE_MEMORY" not in calls[0][2] and "trimStart" not in calls[0][2]
    view = client.get(endpoint).json()
    assert view["state"] == "ready", view
    saved, fixed = view["candidates"]
    assert saved["runId"] == first["runId"] and saved["digest"] == first["digest"]
    assert fixed["bot"]["id"] == request["memberId"] and fixed["runId"] != second["runId"]
    assert fixed["history"][-1]["runId"] == second["runId"]
    assert fixed["history"][-1]["reason"] == "repair"
    assert fixed["assignment"] == request["assignment"]
    assert not git(root, "status", "--porcelain")
    assert client.post(endpoint + "/apply", json={"runIds": [first["runId"], second["runId"]]}).is_error
    db.rollback()
    accept(client, endpoint, [first["runId"], fixed["runId"]])
    assert "trim()" in (root / "src/query.ts").read_text()
    assert "a === b" in (root / "src/results.ts").read_text()
    assert not git(source, "status", "--porcelain")
    assert client.post(endpoint + "/repair", json=request).is_error
    assert client.get(endpoint).json()["state"] == "applied"


def test_peer_change_or_swapped_assignment_invalidates_repair_ticket(runtime, tmp_path, monkeypatch):
    db, client, endpoint, root, _, first, _, data = setup(runtime, tmp_path, monkeypatch, "fail")
    preview = approve(client, endpoint, data)
    assert (
        client.post(endpoint + "/repair", json={**preview, "assignment": "change query"}).status_code == 409
    )
    preview = approve(client, endpoint, data)
    peer = db.get(TaskRun, first["runId"])
    (Path(peer.worktree_path) / "src/query.ts").write_bytes(b"different\n")
    assert client.post(endpoint + "/repair", json=preview).status_code == 409
    assert client.post(endpoint + "/repair", json=data).status_code == 409
    assert len(db.exec(select(TaskRun)).all()) == 2 and not git(root, "status", "--porcelain")


def test_competition_cannot_be_repaired_as_a_split(runtime, tmp_path, monkeypatch):
    db, client, endpoint, _, _, first, second, data = setup(runtime, tmp_path, monkeypatch, "fail", compare=True)
    assert db.get(TaskRun, first["runId"]).state == "completed"
    assert db.get(TaskRun, second["runId"]).error_code == "CLAUDE_CODE_EXIT_ERROR"
    assert client.post(endpoint + "/repair", json=data).status_code == 409
    assert len(db.exec(select(TaskRun)).all()) == 2


def test_changed_peer_after_confirmation_fences_queued_repair(runtime, tmp_path, monkeypatch):
    db, client, endpoint, _, _, first, _, data = setup(runtime, tmp_path, monkeypatch, "fail")
    preview = approve(client, endpoint, data)
    assert client.post(endpoint + "/repair", json=preview).is_success
    peer = db.get(TaskRun, first["runId"])
    (Path(peer.worktree_path) / "src/query.ts").write_bytes(b"late change\n")
    sent = simulate(monkeypatch, barrier=False)
    dispatch(db)
    assert not sent
    assert client.get(endpoint).json()["state"] == "blocked"
