"""A real imported Git repository and real scheduler, simulating only native providers."""

import asyncio
import json
from pathlib import Path
import subprocess

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session as DB, select

from app.bot_settings import BotSettings
from app.claude_code_adapter import SubprocessClaudeCodeRunner
from app.codex_adapter import SubprocessCodexRunner
from app.dependencies import get_worktree_service
from app.main import app, get_db
from app.models import AgentProfileDraft, Artifact, Session, Task, TaskRun, Workspace
from app.provider_gateway import ProviderHealthResult
from app.run_engine import BoundedRunDispatcher
from app.worktrees import WorktreeService
from test_codex_adapter import FakeCodexProcess
from test_custom_agents import save
from test_group_auto_execution import runtime


def git(root, *args):
    return subprocess.check_output(["git", "-C", str(root), *args], text=True).strip()


def project_room(
    runtime,
    tmp_path,
    monkeypatch,
    *,
    question="Fix search order and trim the query",
    files=None,
    same_provider=False,
    role="frontend",
):
    db, demo = runtime
    engine = db.get_bind()

    def provide():
        with DB(engine) as other:
            yield other

    service = WorktreeService(repo_root=demo.parents[2])
    monkeypatch.setitem(app.dependency_overrides, get_db, provide)
    monkeypatch.setitem(app.dependency_overrides, get_worktree_service, lambda: service)
    monkeypatch.setattr("app.user_code_edits.WorktreeService", lambda: service)
    monkeypatch.setattr("app.run_engine.schedule_task_run_execution", lambda background: None)
    client = TestClient(app)
    source = tmp_path / "public-example"
    source.mkdir()
    git(source, "init", "--template=")
    git(source, "config", "user.name", "Sample")
    git(source, "config", "user.email", "sample@example.invalid")
    (source / "src").mkdir()
    for name, content in (
        files
        or {
            "query.ts": "export const query = (s: string) => s\n",
            "results.ts": "export const accepts = (a: number,b: number) => true\n",
        }
    ).items():
        (source / "src" / name).write_bytes(content.encode())
    (source / "src/omitted.ts").write_bytes(b"UNAPPROVED\n")
    git(source, "add", "src")
    git(source, "commit", "-m", "fixture")
    workspace_id = db.exec(select(Workspace)).one().id
    endpoint = f"/workspaces/{workspace_id}/external-targets"
    response = client.post(
        endpoint,
        json={
            "targetId": "external-search",
            "name": "Search",
            "rootPath": str(source),
            "projectType": "external-" + role,
            "allowedPaths": ["src"],
            "deniedPaths": ["src/omitted.ts"],
        },
    )
    assert response.is_success, response.text
    project = client.post(endpoint + "/external-search/session", json={"confirm": True}).json()
    target = project[f"active{role.title()}TargetId"]
    a = save(
        db,
        role=role,
        mention_alias="alpha",
        supported_targets=[target],
        bot_settings=BotSettings(memory="PRIVATE_MEMORY"),
    )
    b = save(
        db,
        role=role,
        mention_alias="bravo",
        supported_targets=[target],
        display_name="开发乙",
        **({} if same_provider else {"provider_id": "local-claude-code-cli", "tool_policy": "claude_file_edit"}),
    )
    members = [a.id, b.id]
    rooms = f'/sessions/{project["id"]}/bot-rooms'
    room = client.post(rooms, json=dict(name="Search team", members=members)).json()["room"]
    url = rooms + "/" + room["id"]
    post = client.post(url + "/posts", json=dict(version=room["version"], text=question)).json()
    request = dict(
        postId=post["post"]["id"],
        version=post["room"]["version"],
        mode="split",
        members=members,
        assignments=["Trim input in src/query.ts", "Compare the numbers in src/results.ts"],
    )
    return db, client, url, request, Path(project["worktreePath"]), source


def simulate(monkeypatch, *, mode="split", barrier=True):
    calls = []
    both = asyncio.Event()

    class Process(FakeCodexProcess):
        async def stdout_lines(self):
            if barrier:
                await asyncio.wait_for(both.wait(), timeout=30)
            async for value in super().stdout_lines():
                yield value

    def start(self, command, cwd, *, input_text, **kwargs):
        codex = isinstance(self, SubprocessCodexRunner)
        # Claude's stream-JSON envelope wraps the same text Codex receives raw.
        prompt = input_text if codex else json.loads(input_text)["message"]["content"][0]["text"]
        calls.append((codex, cwd, prompt))
        if len(calls) == 2:
            both.set()
        assert not (cwd / "src/omitted.ts").exists()
        first = codex if barrier else len(calls) == 1
        query = cwd / "src/query.ts"
        if mode == "backend":
            if first:
                (cwd / "src/query.py").write_bytes(b"def query(s): return s.strip()\n")
            else:
                (cwd / "src/results.py").write_bytes(b"def accepts(a, b): return a == b\n")
        elif first or mode == "overlap":
            query.write_bytes(
                b"export const query = (s: string) => s.trim()\n"
                if first
                else b"export const query = (s: string) => s.trimStart().trimEnd()\n"
            )
        elif mode == "split":
            (cwd / "src/results.ts").write_bytes(b"export const accepts = (a: number,b: number) => a === b\n")
        elif mode == "denied":
            (cwd / "src/omitted.ts").write_bytes(b"wrong\n")
        answer = (
            {"type": "turn.completed", "usage": {"input_tokens": 100, "output_tokens": 17}}
            if codex
            else {"type": "result", "subtype": "success", "result": "OK", "total_cost_usd": 0.02}
        )
        return Process(stdout=json.dumps(answer) + "\n", returncode=1 if mode == "fail" and not first else 0)

    def health(self, provider):
        return ProviderHealthResult(
            provider_id=provider.provider_id,
            adapter_type=provider.adapter_type,
            status="healthy",
            available=True,
            reason="fixture",
        )

    monkeypatch.setattr("app.provider_gateway.ProviderHealthProbe._check_cli_provider", health)
    for cls in (SubprocessCodexRunner, SubprocessClaudeCodeRunner):
        monkeypatch.setattr(cls, "start", start)
    return calls


def preview(client, url, data):
    response = client.post(url + "/coding", json=data)
    assert response.status_code == 200, response.text
    assert "PRIVATE_MEMORY" not in response.text and "UNAPPROVED" not in response.text
    return dict(**data, confirm=True, ticket=response.json()["ticket"])


def submit(client, url, data):
    confirmed = preview(client, url, data)
    result = client.post(url + "/coding", json=confirmed)
    assert result.status_code == 200, result.text
    assert client.post(url + "/coding", json=confirmed).status_code == 409
    return url + "/coding/" + result.json()["post"]["batch"]["id"]


def run(db):
    db.rollback()
    asyncio.run(BoundedRunDispatcher(max_concurrency=2).run_until_idle(db))
    db.expire_all()
    runs = db.exec(select(TaskRun)).all()
    assert len(runs) == 2
    return runs


def accept(client, endpoint, ids):
    data = dict(runIds=ids)
    preview = client.post(endpoint + "/apply", json=data)
    assert preview.status_code == 200, preview.text
    assert preview.json()["patch"]
    confirmed = dict(**data, ticket=preview.json()["ticket"], confirm=True)
    result = client.post(endpoint + "/apply", json=confirmed)
    assert result.status_code == 200, result.text
    assert result.json()["state"] == "applied"
    assert client.post(endpoint + "/apply", json=confirmed).is_error


def test_two_independent_writers_review_then_combine(runtime, tmp_path, monkeypatch):
    db, client, url, data, root, source = project_room(runtime, tmp_path, monkeypatch)
    calls = simulate(monkeypatch)
    endpoint = submit(client, url, data)
    assert not calls
    runs = run(db)
    assert all(r.state == "completed" for r in runs), [(r.state, r.error_code, r.error_message) for r in runs]
    assert len(calls) == len({cwd for _, cwd, _ in calls}) == 2
    assert all(
        not any(s in text for s in ("PRIVATE_MEMORY", "Frozen custom behavior", "UNAPPROVED", str(root)))
        and cwd not in (root, source)
        for _, cwd, text in calls
    )
    assert all(git(cwd, "rev-parse", "HEAD") == git(root, "rev-parse", "HEAD") for _, cwd, _ in calls)
    assert all((data["assignments"][0] in text) == is_codex for is_codex, _, text in calls)
    assert not git(root, "status", "--porcelain")
    result = client.get(endpoint).json()
    assert result["state"] == "ready", result
    assert "trim()" in result["candidates"][0]["patch"] and "===" in result["candidates"][1]["patch"]
    ids = [item["runId"] for item in result["candidates"]]
    assert client.post(endpoint + "/apply", json={"runIds": ids[:1]}).is_error
    accept(client, endpoint, ids)
    assert "trim()" in (root / "src/query.ts").read_text()
    assert "===" in (root / "src/results.ts").read_text()
    assert not git(source, "status", "--porcelain")
    assert client.get(endpoint).json()["state"] == "applied"
    assert db.exec(select(Artifact).where(Artifact.artifact_type == "user_code_edit")).one().status == "applied"
    assert not db.exec(select(Artifact).where(Artifact.artifact_type == "integration")).all()


def test_two_codex_profiles_of_same_role_have_separate_assignments_and_receipts(runtime, tmp_path, monkeypatch):
    db, client, url, data, root, source = project_room(runtime, tmp_path, monkeypatch, same_provider=True)
    calls = simulate(monkeypatch, barrier=False)
    batch = submit(client, url, data)
    assert all(r.state == "completed" for r in run(db))
    assert len(calls) == 2 and all(codex for codex, _, _ in calls)
    assert len({cwd for _, cwd, _ in calls}) == 2
    payloads = [json.loads(text.rsplit("\n", 1)[-1]) for _, _, text in calls]
    assert {(p["member"]["alias"], p["assignment"]) for p in payloads} == set(
        zip(("alpha", "bravo"), data["assignments"])
    )
    assert client.get(batch).json()["state"] == "ready"
    usage = client.get(url.split("/bot-rooms")[0] + "/bot-usage").json()
    assert {b["id"]: b["dispatches"] for b in usage["bots"]} == {member: 1 for member in data["members"]}
    assert not git(root, "status", "--porcelain") and not git(source, "status", "--porcelain")


def test_four_candidates_on_two_dispatch_slots_keep_the_same_input(runtime, tmp_path, monkeypatch):
    db, client, url, data, root, source = project_room(runtime, tmp_path, monkeypatch)
    targets = json.loads(db.get(AgentProfileDraft, data["members"][0]).supported_targets_json)
    for alias in ("charlie", "delta"):
        profile = save(db, mention_alias=alias, display_name=alias, supported_targets=targets)
        data["members"].append(profile.id)
    room = client.put(url, json=dict(name="四人开发", members=data["members"], version=data["version"]))
    data.update(version=room.json()["room"]["version"], mode="compare", assignments=[])
    calls = simulate(monkeypatch, mode="overlap", barrier=False)
    batch = submit(client, url, data)
    db.rollback()
    asyncio.run(BoundedRunDispatcher(max_concurrency=2).run_until_idle(db))
    assert len(calls) == len({cwd for _, cwd, _ in calls}) == 4
    assert len({prompt for _, _, prompt in calls}) == 1
    result = client.get(batch).json()
    assert result["state"] == "ready"
    assert [c["bot"]["id"] for c in result["candidates"]] == data["members"]
    assert all(c["patch"] for c in result["candidates"])
    winner = result["candidates"][-1]["runId"]
    accept(client, batch, [winner])
    assert client.get(batch).json()["selected"] == [winner]
    assert git(root, "diff", "--name-only") == "src/query.ts" and not git(source, "status", "--porcelain")


def test_backend_pair_on_an_imported_python_project(runtime, tmp_path, monkeypatch):
    files = {"query.py": "def query(s): return s\n", "results.py": "def accepts(a, b): return True\n"}
    db, client, url, data, root, source = project_room(runtime, tmp_path, monkeypatch, files=files, role="backend")
    data["assignments"] = ["Trim in src/query.py", "Match request IDs in src/results.py"]
    calls = simulate(monkeypatch, mode="backend")
    batch = submit(client, url, data)
    runs = run(db)
    assert len(calls) == 2 and all(r.state == "completed" for r in runs)
    view = client.get(batch).json()
    assert view["state"] == "ready"
    accept(client, batch, [item["runId"] for item in view["candidates"]])
    assert b"strip()" in (root / "src/query.py").read_bytes()
    assert b"a == b" in (root / "src/results.py").read_bytes()
    assert not git(source, "status", "--porcelain")


def test_discuss_delegate_then_review_and_deliver(runtime, tmp_path, monkeypatch):
    from test_room_teams import protocol, launch
    from test_bot_usage import set_limit, endpoint as usage_url

    db, client, url, request, root, source = project_room(runtime, tmp_path, monkeypatch)
    set_limit(client, url, maxCalls=5)
    contributions = [dict(to=alias, text=text) for alias, text in zip(("alpha", "bravo"), request["assignments"])]
    dialogue = protocol(
        monkeypatch,
        [
            ("delegate", "bravo", "Check timing"),
            ("reply", "parent", "Check ids"),
            ("finish", "all", "Fix reversed searches", contributions),
        ],
    )
    data = dict(postId=request["postId"], members=request["members"], version=request["version"], maxTurns=3)
    assert client.post(url + "/teams", json=launch(client, url, data)).is_success
    thread = client.get(url).json()
    assert thread["team"]["status"] == "completed" and len(dialogue) == 3
    last = thread["posts"][-1]
    assert [s["botId"] for s in last["suggestions"]] == request["members"]
    assert not db.exec(select(Task)).all() and not git(root, "status", "--porcelain")
    request.update(
        postId=last["id"], version=thread["room"]["version"], assignments=[s["text"] for s in last["suggestions"]]
    )
    writers = simulate(monkeypatch)
    batch = submit(client, url, request)
    run(db)
    assert len(writers) == 2
    assert all("Fix reversed searches" in p and "Check timing" not in p for _, _, p in writers)
    view = client.get(batch).json()
    assert view["state"] == "ready"
    accept(client, batch, [c["runId"] for c in view["candidates"]])
    assert not git(source, "status", "--porcelain")
    usage = client.get(usage_url(url)).json()
    assert usage["remaining"] == 0 and usage["dispatches"] == 5
    assert sorted(bot["dispatches"] for bot in usage["bots"]) == [2, 3]


def test_stale_ticket_wrong_member_dirty_project(runtime, tmp_path, monkeypatch):
    db, client, url, data, root, source = project_room(runtime, tmp_path, monkeypatch)
    calls = simulate(monkeypatch)
    consent = preview(client, url, data)
    consent["assignments"] = list(reversed(data["assignments"]))
    assert client.post(url + "/coding", json=consent).status_code == 409
    assert client.post(url + "/coding", json={**data, "members": [data["members"][0]] * 2}).is_error
    assert client.post(url + "/coding", json={**data, "members": [data["members"][0], "not-a-member"]}).is_error
    (root / "src/query.ts").write_bytes(b"local\n")
    assert client.post(url + "/coding", json=data).status_code == 409
    assert not db.exec(select(TaskRun)).all() and not calls


@pytest.mark.parametrize("mode", ["overlap", "denied", "noop", "fail"])
def test_split_rejects_bad_or_overlapping_outputs(runtime, tmp_path, monkeypatch, mode):
    db, client, url, data, root, source = project_room(runtime, tmp_path, monkeypatch)
    calls = simulate(monkeypatch, mode=mode)
    endpoint = submit(client, url, data)
    run(db)
    view = client.get(endpoint).json()
    assert len(calls) == 2
    assert view["state"] == ("conflict" if mode == "overlap" else "blocked"), view
    if mode == "noop":
        assert view["candidates"][1]["outcome"] == "no_patch"
        assert view["candidates"][1]["state"] == "failed"
    assert client.post(endpoint + "/apply", json={"runIds": [c["runId"] for c in view["candidates"]]}).is_error
    assert not git(root, "status", "--porcelain") and not git(source, "status", "--porcelain")
    assert view["candidates"][0]["patch"]


def test_queued_member_revocation_never_launches_or_retries(runtime, tmp_path, monkeypatch):
    from app.task_runs import TaskRunLifecycleError, create_task_run

    db, client, url, data, root, source = project_room(runtime, tmp_path, monkeypatch)
    calls = simulate(monkeypatch, barrier=False)
    endpoint = submit(client, url, data)
    db.get(AgentProfileDraft, data["members"][0]).status = "disabled"
    db.commit()
    runs = run(db)
    assert len(calls) == 1 and not calls[0][0]
    assert sorted(r.state for r in runs) == ["completed", "failed"]
    assert all(r.error_code != "TASK_RUN_SCOPE_UNVERIFIABLE" for r in runs)
    assert client.get(endpoint).json()["state"] == "blocked"
    for attempt in runs:
        with pytest.raises(TaskRunLifecycleError):
            create_task_run(db, attempt.task_id, retry_of_run_id=attempt.id)
    assert not git(root, "status", "--porcelain")


@pytest.mark.parametrize("drift", ["candidate", "project", "registration"])
def test_change_after_preview_never_applies(runtime, tmp_path, monkeypatch, drift):
    db, client, url, data, root, source = project_room(runtime, tmp_path, monkeypatch)
    calls = simulate(monkeypatch)
    endpoint = submit(client, url, data)
    run(db)
    view = client.get(endpoint).json()
    ids = dict(runIds=[c["runId"] for c in view["candidates"]])
    confirm = client.post(endpoint + "/apply", json=ids)
    assert confirm.status_code == 200, view
    if drift == "registration":
        (root / ".git/agenthub-project.json").write_bytes(b"{}")
    else:
        path = calls[0][1] if drift == "candidate" else root
        (path / "src/query.ts").write_bytes(b"local\n")
    assert client.post(
        endpoint + "/apply", json={**ids, "confirm": True, "ticket": confirm.json()["ticket"]}
    ).is_error
    assert "===" not in (root / "src/results.ts").read_text() and not git(source, "status", "--porcelain")


def test_room_lists_only_writers_for_this_registered_project(runtime, tmp_path, monkeypatch):
    db, client, url, data, root, source = project_room(runtime, tmp_path, monkeypatch)
    assert {w["id"] for w in client.get(url).json()["writers"]} == set(data["members"])
    db.get(AgentProfileDraft, data["members"][1]).safe_for_write = False
    db.commit()
    assert len(client.get(url).json()["writers"]) == 1
    assert client.post(url + "/coding", json=data).is_error


def test_candidate_context_is_sealed_even_while_queued(runtime, tmp_path, monkeypatch):
    db, client, url, data, root, _ = project_room(runtime, tmp_path, monkeypatch)
    simulate(monkeypatch)
    submit(client, url, data)
    runs = db.exec(select(TaskRun)).all()
    assert len(runs) == 2
    for run_record in runs:
        metrics = json.loads(run_record.metrics_json)
        assert (
            "PRIVATE_MEMORY" not in run_record.metrics_json
            and "Frozen custom behavior" not in run_record.metrics_json
        )
        assert metrics["skills"]["skills"] == [] and "mcpBinding" not in metrics
    task = db.get(Task, runs[0].task_id)
    plan = json.loads(task.plan_json)
    plan["roomInput"]["topic"]["message"] = "unreviewed"
    task.plan_json = json.dumps(plan)
    db.commit()
    from app.room_coding import validated_input

    with pytest.raises(ValueError):
        validated_input(db, task, db.get(Session, task.session_id), runs[0])


@pytest.mark.parametrize("change", ["extra", "edited", "hidden-index"])
def test_unapproved_files_in_queued_worktree_never_reach_adapter(runtime, tmp_path, monkeypatch, change):
    db, client, url, data, root, _ = project_room(runtime, tmp_path, monkeypatch)
    launches = simulate(monkeypatch, barrier=False)
    batch = submit(client, url, data)
    first = db.exec(select(TaskRun)).first()
    directory = Path(first.worktree_path)
    if change == "hidden-index":
        git(directory, "update-index", "--assume-unchanged", "src/query.ts")
    (directory / "src" / ("extra.ts" if change == "extra" else "query.ts")).write_bytes(b"unapproved text\n")
    if change == "hidden-index":
        assert not git(directory, "status", "--porcelain")
    runs = run(db)
    assert all(cwd != directory for _, cwd, _ in launches)
    assert len(launches) == 1 and any(r.state == "completed" for r in runs)
    assert db.get(TaskRun, first.id).state == "failed"
    assert db.get(TaskRun, first.id).error_code != "TASK_RUN_SCOPE_UNVERIFIABLE"
    assert client.get(batch).json()["state"] == "blocked"
    assert not git(root, "status", "--porcelain")


def test_long_execution_path_reports_a_safe_remedy_without_queueing(runtime, tmp_path, monkeypatch):
    from app.execution_worktrees import ExecutionPathTooLong

    db, client, url, data, root, _ = project_room(runtime, tmp_path, monkeypatch)
    calls = simulate(monkeypatch)

    def reject(*args, **kwargs):
        raise ExecutionPathTooLong()

    monkeypatch.setattr("app.task_runs.allocate_execution_worktree", reject)
    response = client.post(url + "/coding", json=preview(client, url, data))
    assert response.status_code == 409 and "缩短" in response.json()["detail"]
    assert str(root) not in response.json()["detail"]
    db.rollback()
    assert not calls and not db.exec(select(TaskRun)).all() and not db.exec(select(Task)).all()


def test_admission_is_atomic_when_second_candidate_fails(runtime, tmp_path, monkeypatch):
    db, client, url, data, root, _ = project_room(runtime, tmp_path, monkeypatch)
    calls = simulate(monkeypatch)
    from app import task_runs

    original = task_runs.create_task_run
    seen = []

    def fail_second(*args, **kwargs):
        seen.append(args[1])
        if len(seen) == 2:
            raise ValueError("second rejected")
        return original(*args, **kwargs)

    monkeypatch.setattr(task_runs, "create_task_run", fail_second)
    assert client.post(url + "/coding", json=preview(client, url, data)).status_code == 409
    db.rollback()
    assert len(seen) == 2 and not calls and not db.exec(select(TaskRun)).all() and not db.exec(select(Task)).all()
    assert not any(p["kind"] == "batch" for p in client.get(url).json()["posts"])


def compare(data):
    return {**data, "mode": "compare", "assignments": []}


def test_same_question_accepts_only_reviewed_winner(runtime, tmp_path, monkeypatch):
    db, client, url, data, root, source = project_room(runtime, tmp_path, monkeypatch, question="Trim query text")
    calls = simulate(monkeypatch, mode="overlap")
    assert client.post(url + "/coding", json={**data, "mode": "compare"}).is_error
    endpoint = submit(client, url, compare(data))
    run(db)
    assert len(calls) == 2 and calls[0][2] == calls[1][2] and "Trim query text" in calls[0][2]
    assert not any(word in calls[0][2] for word in ("alpha", "bravo", "PRIVATE_MEMORY", "trimStart"))
    view = client.get(endpoint).json()
    assert view["state"] == "ready" and view["mode"] == "compare", view
    first, second = view["candidates"]
    assert ".trim()" in first["patch"] and "trimStart()" in second["patch"]
    assert all(c["added"] == c["removed"] == 1 for c in view["candidates"])
    a, b = first["runId"], second["runId"]
    for ids in ([a, b], [b, b], ["invalid"]):
        assert client.post(endpoint + "/apply", json={"runIds": ids}).is_error
    ticket = client.post(endpoint + "/apply", json={"runIds": [a]}).json()["ticket"]
    assert client.post(endpoint + "/apply", json={"runIds": [b], "ticket": ticket, "confirm": True}).is_error
    assert not git(root, "status", "--porcelain")
    accept(client, endpoint, [b])
    assert "trimStart()" in (root / "src/query.ts").read_text()
    assert ".trim()" not in (root / "src/query.ts").read_text()
    assert not git(source, "status", "--porcelain")
    history = client.get(endpoint).json()
    assert history["selected"] == [b] and len(history["candidates"]) == 2
    assert ".trim()" in history["candidates"][0]["patch"]
    assert client.post(endpoint + "/apply", json={"runIds": [a]}).is_error


def test_valid_candidate_can_win_after_peer_failure(runtime, tmp_path, monkeypatch):
    db, client, url, data, root, source = project_room(runtime, tmp_path, monkeypatch)
    calls = simulate(monkeypatch, mode="fail")
    endpoint = submit(client, url, compare(data))
    run(db)
    view = client.get(endpoint).json()
    assert view["state"] == "ready" and len(calls) == 2
    first, second = view["candidates"]
    assert second["state"] == "failed" and not second["patch"]
    assert client.post(endpoint + "/apply", json={"runIds": [second["runId"]]}).is_error
    accept(client, endpoint, [first["runId"]])
    assert "trim()" in (root / "src/query.ts").read_text() and not git(source, "status", "--porcelain")
