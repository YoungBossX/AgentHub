"""Same-target Bot groups. Only CLI streams are simulated in the offline workflow."""
import asyncio
import json
from pathlib import Path
import re
import shutil
import subprocess

import pytest
from sqlmodel import select

from app.claude_code_adapter import ClaudeCodeAdapter
from app.codex_adapter import CodexAdapter
from app.group_execution import enqueue_ready_group_tasks
from app.group_summaries import capture_group_evidence
from app.models import Artifact, Message, Session, Task, TaskRun, TargetLock
from app.planning import plan_for_message
from app.provider_gateway import ProviderHealthResult
from app.run_engine import BoundedRunDispatcher
from app.task_runs import retry_task_run
from test_bot_identities import pair
from test_codex_adapter import FakeCodexProcess
from test_group_auto_execution import runtime


def git(root, *args):
    return subprocess.check_output(["git", *args], cwd=root, text=True).strip()


def prepare(source):
    root = source.parents[2]
    platform = Path(__file__).resolve().parents[3]
    for name in ("package.json", "pnpm-lock.yaml", "pnpm-workspace.yaml"):
        shutil.copyfile(platform / name, root / name)
    for name in git(platform, "ls-files", "apps/demo").splitlines():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(platform / name, root / name)
    git(root, "add", ".")
    git(root, "commit", "-m", "Demo validation fixture")
    return root


def group(db, *, reviewer=False, request="update the demo app heading and styles independently", **options):
    msg = Message(session_id=db.exec(select(Session)).one().id, sender_type="user",
                  content_md="@alpha @bravo " + ("@qa " if reviewer else "") + request,
                  context_json=json.dumps({"parallelGroup": True, "_botMode": "coordinated", **options}))
    db.add(msg)
    db.commit()
    return plan_for_message(db, msg, msg.content_md)


def simulate(monkeypatch, mode="pass", expected=2, *, write_patch=None):
    starts = []
    both = asyncio.Event()

    class Output(FakeCodexProcess):
        async def stdout_lines(self):
            await asyncio.wait_for(both.wait(), timeout=18)
            async for value in super().stdout_lines():
                yield value

    class Runner:
        def __init__(self, codex):
            self.codex = codex

        def start(self, command, cwd, **kwargs):
            starts.append((self.codex, cwd))
            if len(starts) == expected:
                both.set()
            src = cwd / "apps/demo/src"
            if mode in ("ask", "delegate", "question") and self.codex and len(starts) <= 2:
                from test_worker_dialogue import act

                text = act("ask", "user", "Which title?") if mode == "question" else act(mode, "bravo", "Check title")
                answer = {"type": "item.completed", "item": {"type": "agent_message", "text": text}}
                return Output(stdout=json.dumps(answer) + '\n{"type":"turn.completed"}\n')
            if not self.codex and len(starts) > 2 and mode in ("ask", "delegate"):
                from test_worker_dialogue import act

                if mode == "delegate":
                    (src / "extra.ts").write_text("export const title = 'extra'\n")
                return Output(stdout=json.dumps({"type": "result", "subtype": "success",
                                                "result": act("reply", "parent", "Ready")}) + "\n")
            if write_patch is not None:
                write_patch(src, self.codex)
            elif self.codex or mode == "conflict":
                path = src / "App.tsx"
                copy = "Alpha" if self.codex else "Bravo"
                path.write_text(path.read_text(encoding="utf-8").replace("Launchpad", copy), encoding="utf-8")
            elif mode != "fail" or len(starts) > 2:
                with (src / "styles.css").open("a", encoding="utf-8") as f:
                    f.write("\n/* Bravo */\n")
            answer = {"type": "turn.completed"} if self.codex else {"type": "result", "subtype": "success", "result": "OK"}
            return Output(stdout=json.dumps(answer) + "\n")

    def health(self, provider):
        return ProviderHealthResult(provider_id=provider.provider_id, adapter_type=provider.adapter_type,
                                    status="healthy", available=True, reason="fixture")

    monkeypatch.setattr("app.provider_gateway.ProviderHealthProbe._check_cli_provider", health)
    monkeypatch.setattr("app.run_engine.CodexAdapter", lambda: CodexAdapter(process_runner=Runner(True)))
    monkeypatch.setattr("app.run_engine.ClaudeCodeAdapter",
                        lambda **kw: ClaudeCodeAdapter(process_runner=Runner(False), **kw))
    return starts


def run_group(db):
    asyncio.run(BoundedRunDispatcher().run_until_idle(db))
    db.expire_all()
    runs = db.exec(select(TaskRun).order_by(TaskRun.created_at)).all()
    print([(r.state, r.error_code) for r in runs])
    assert not db.exec(select(TargetLock).where(TargetLock.state == "held")).all()
    return runs


def request_rework(db, monkeypatch, task, run, conflict, instruction):
    from fastapi.testclient import TestClient
    from app.main import app, get_db

    with monkeypatch.context() as patch:
        patch.setitem(app.dependency_overrides, get_db, lambda: db)
        patch.setattr("app.routes.task_runs.schedule_task_run_execution", lambda *_: None)
        client = TestClient(app)
        path = f"/tasks/{task.id}/integration/rework"
        data = {"previousRunId": run.id, "conflictId": conflict.id, "text": instruction}
        assert client.post(path, json={**data, "conflictId": "stale"}).status_code == 409
        response = client.post(path, json=data)
        assert response.status_code == 200, response.text
        assert client.post(path, json=data).status_code == 409


def test_same_target_parallel_group(runtime, monkeypatch):
    db, source = runtime
    root = prepare(source)
    pair(db)
    tasks = group(db)
    starts = simulate(monkeypatch)
    assert len(enqueue_ready_group_tasks(db)) == 2, [(t.status, json.loads(t.plan_json).get("scheduler")) for t in tasks]
    runs = run_group(db)
    assert len(starts) == 2 and len(set(p for _, p in starts)) == 2
    assert all(r.state == "completed" for r in runs)
    assert max(r.started_at for r in runs) < min(r.ended_at for r in runs)
    assert "Alpha" in (source / "App.tsx").read_text(encoding="utf-8"), json.loads(tasks[-1].plan_json).get("integration")
    assert "Bravo" in (source / "styles.css").read_text(encoding="utf-8")
    assert not git(root, "status", "--porcelain")
    evidence = capture_group_evidence(db, tasks[0].created_by_message_id)
    assert evidence["outcome"] == "completed"
    assert evidence["integration"]["mergeCommit"] == git(root, "rev-parse", "HEAD")
    assert evidence["integration"]["targets"] == [{"targetId": "demo-frontend", "checks": ["check", "build", "test"]}]
    receipt = db.exec(select(Artifact).where(Artifact.artifact_type == "integration")).one()
    meta = json.loads(receipt.meta_json)
    meta["combinedValidation"] = []
    receipt.meta_json = json.dumps(meta)
    db.add(receipt)
    db.commit()
    from app.dag_integration import integration_for_run
    assert integration_for_run(db, runs[0]) is None
    assert capture_group_evidence(db, tasks[0].created_by_message_id) is None


@pytest.mark.parametrize("mode", ["conflict", "invalid"])
def test_blocked_join_never_promotes(runtime, monkeypatch, mode):
    from app.dag_integration import IntegrationError

    db, source = runtime
    root = prepare(source)
    before = git(root, "rev-parse", "HEAD")
    pair(db)
    tasks = group(db, interactiveGroup=mode == "conflict")
    starts = simulate(monkeypatch, mode)
    if mode == "invalid":
        def reject(*args):
            raise IntegrationError("Combined checks failed")
        monkeypatch.setattr("app.dag_integration.validate_combined", reject)
    runs = run_group(db)
    assert len(starts) == 2 and all(r.state == "completed" for r in runs)
    assert git(root, "rev-parse", "HEAD") == before and not git(root, "status", "--porcelain")
    conflicts = db.exec(select(Artifact).where(Artifact.artifact_type == "conflict")).all()
    assert len(conflicts) == 1
    if mode == "conflict":
        assert "apps/demo/src/App.tsx" in json.loads(conflicts[0].meta_json)["conflictingFiles"]
    evidence = capture_group_evidence(db, tasks[0].created_by_message_id)
    assert evidence["outcome"] != "completed" and evidence["tasks"][-1]["errorCode"] == "INTEGRATION_BLOCKED"
    assert not asyncio.run(BoundedRunDispatcher().run_until_idle(db))
    if mode == "conflict":
        request_rework(db, monkeypatch, tasks[1], runs[1], conflicts[0], "Only edit styles")
        simulate(monkeypatch, "fail", expected=1)
        failed = run_group(db)[-1]
        assert failed.state == "failed" and failed.task_id == tasks[1].id
        retry = retry_task_run(db, failed.id)
        assert json.loads(retry.metrics_json)["_parallelRework"]["text"] == "Only edit styles"
        assert "_workerTurn" not in json.loads(retry.metrics_json)
        reruns = simulate(monkeypatch, expected=1)
        updated = run_group(db)
        assert len(reruns) == 1 and reruns[-1][0] is False and len(updated) == 4
        assert updated[-1].state == "completed"
        assert capture_group_evidence(db, tasks[0].created_by_message_id)["outcome"] == "completed"


def test_retry_only_failed_branch(runtime, monkeypatch):
    db, source = runtime
    root = prepare(source)
    pair(db)
    first, second = group(db)
    starts = simulate(monkeypatch, "fail")
    runs = run_group(db)
    assert [r.state for r in runs] == ["completed", "failed"]
    assert not git(root, "status", "--porcelain")
    previous = runs[1]
    retried = retry_task_run(db, previous.id)
    assert retried.worktree_path != previous.worktree_path
    runs = run_group(db)
    assert len(starts) == 3 and len([r for r in runs if r.task_id == first.id]) == 1
    assert runs[-1].state == "completed" and runs[-1].task_id == second.id
    assert capture_group_evidence(db, first.created_by_message_id)["outcome"] == "completed"


@pytest.mark.parametrize("scenario", ["retry", "conflict"])
@pytest.mark.parametrize("example", ["refund", "code-search"])
def test_module_recovery(runtime, monkeypatch, scenario, example):
    """Replay real example files through the dispatcher with deterministic CLI streams."""
    db, source = runtime
    root = prepare(source)
    baseline = git(root, "rev-parse", "HEAD")
    project = Path(__file__).resolve().parents[3]
    if example == "code-search":
        modules = project / "examples/code-search"
        primary, secondary = "latest.ts", "match.ts"
        symbol, alternate = "createGate", "createSearchGate"
        request = "fix stale code search results and literal matching in the demo app"
    else:
        modules = project / "examples/refund/src"
        primary, secondary = "amount.ts", "actions.ts"
        symbol, alternate = "parseCents", "parseRefundCents"
        request = "add refund amount parsing and role actions to the demo app"
    pair(db)
    first, second = group(db, interactiveGroup=scenario == "conflict",
                          request=request)
    attempts = []

    def write_patch(src, is_alpha):
        name = primary if is_alpha else secondary
        attempts.append(name)
        if is_alpha or attempts.count(name) > 1:
            shutil.copyfile(modules / name, src / name)
        elif scenario == "conflict":
            # Both branches create the same path with different content.
            content = (modules / primary).read_text(encoding="utf-8")
            assert symbol in content
            (src / primary).write_text(content.replace(symbol, alternate), encoding="utf-8")
            shutil.copyfile(modules / name, src / name)

    starts = simulate(monkeypatch, write_patch=write_patch)
    runs = run_group(db)
    worktrees = {cwd for _, cwd in starts}
    assert len(worktrees) == 2
    assert max(r.started_at for r in runs) < min(r.ended_at for r in runs)
    previous = next(r for r in runs if r.task_id == second.id)
    states = [next(r.state for r in runs if r.task_id == task.id) for task in (first, second)]
    assert states == ["completed", "failed" if scenario == "retry" else "completed"]
    unchanged = git(root, "rev-parse", "HEAD") == baseline and not git(root, "status", "--porcelain")
    assert unchanged
    conflicts = db.exec(select(Artifact).where(Artifact.artifact_type == "conflict")).all()
    conflict_files = []
    if scenario == "retry":
        assert not conflicts
        retry_task_run(db, previous.id)
    else:
        conflict, = conflicts
        conflict_files = json.loads(conflict.meta_json)["conflictingFiles"]
        assert conflict_files == [f"apps/demo/src/{primary}"]
        request_rework(db, monkeypatch, second, previous, conflict, f"Only edit {secondary}")
    updated = run_group(db)
    assert len(updated) == 3 and updated[-1].task_id == second.id
    assert updated[-1].worktree_path != previous.worktree_path
    assert sorted(attempts) == sorted([primary, secondary, secondary])
    evidence = capture_group_evidence(db, first.created_by_message_id)
    assert evidence["outcome"] == "completed"
    assert evidence["integration"]["mergeCommit"] == git(root, "rev-parse", "HEAD") != baseline
    assert evidence["integration"]["targets"] == [{"targetId": "demo-frontend", "checks": ["check", "build", "test"]}]
    for name in set(attempts):
        assert (source / name).read_text(encoding="utf-8") == (modules / name).read_text(encoding="utf-8")
    if example != "code-search":
        return
    diff = git(root, "diff", "--numstat", baseline, "HEAD")
    changes = {}
    for line in diff.splitlines():
        added, removed, filename = line.split("\t")
        assert removed == "0" and filename in (f"apps/demo/src/{primary}", f"apps/demo/src/{secondary}")
        changes[Path(filename).name] = int(added)
    # Only stable, public fields. Never embed actual run IDs, prompts or host paths.
    facts = {
        "worktrees": len(worktrees), "initial": states, "error": previous.error_code,
        "conflicts": [Path(path).name for path in conflict_files], "unchanged": unchanged,
        "attempts": [row["attemptCount"] for row in evidence["tasks"][:2]],
        "checks": evidence["integration"]["targets"][0]["checks"], "added": changes,
    }
    homepage = (project / "index.html").read_text(encoding="utf-8")
    receipt, = re.findall(r'<script type="application/json" id="search-facts">(.*?)</script>', homepage, re.S)
    assert json.loads(receipt)[scenario] == facts


def test_parallel_rejects_dirty_baseline_and_manual_execution(runtime):
    from app.planning_intents import MentionParseError
    db, source = runtime
    pair(db)
    for flags in ({"groupExecution": "manual"}, {"interactiveGroup": True, "groupExecution": "manual"}):
        with pytest.raises(MentionParseError):
            group(db, **flags)
    (source / "draft.txt").write_text("user work", encoding="utf-8")
    with pytest.raises(MentionParseError, match="Git"):
        group(db)
    assert not db.exec(select(Task)).all()
    assert (source / "draft.txt").read_text() == "user work"


@pytest.mark.parametrize("mode", ["delegate", "ask", "question"])
def test_parallel_dialogue_preserves_independent_branches_and_validates_all_writes(runtime, monkeypatch, mode):
    from app.worker_dialogue import OperatorInput, dialogue_view, operator_action
    from app.native_reviews import capture_native_review_binding

    db, source = runtime
    root = prepare(source)
    base = git(root, "rev-parse", "HEAD")
    pair(db)
    first, other, reviewer = group(db, interactiveGroup=True, reviewer=True)
    starts = simulate(monkeypatch, mode)
    runs = run_group(db)
    if mode == "question":
        assert {r.task_id: r.state for r in runs} == {first.id: "interrupted", other.id: "completed"}
        assert git(root, "rev-parse", "HEAD") == base
        key = first.session_id, first.created_by_message_id
        view = dialogue_view(db, *key)
        operator_action(db, *key, OperatorInput(kind="answer", revision=view["revision"], taskId=first.id,
                         runId=view["waiting"][first.id]["runId"], text="Alpha"))
        runs = run_group(db)
    assert len([r for r in runs if r.task_id == other.id]) == 1
    assert len(starts) == len({cwd for _, cwd in starts})
    assert runs[-1].task_id == reviewer.id and runs[-1].state == "completed", [(r.state, r.error_code) for r in runs]
    binding = capture_native_review_binding(db, runs[-1])
    refs = binding["handoffDiff"]["parallelSources"]
    assert len(refs) == (3 if mode == "delegate" else 2)
    assert ("extra.ts" in binding["handoffPatch"]) == (mode == "delegate")
    assert (source / "extra.ts").exists() == (mode == "delegate")
    assert not git(root, "status", "--porcelain")
    assert capture_group_evidence(db, first.created_by_message_id)["outcome"] == "completed"


def test_same_provider_keeps_fifo_and_unrelated_lock_blocked(runtime):
    from app.session_queue import queue_gate_for_task_run
    from app.target_locks import acquire_target_lock
    from test_custom_agents import save

    db, _ = runtime
    for name in ["alpha", "bravo"]:
        save(db, mention_alias=name)
    tasks = group(db)
    ids = enqueue_ready_group_tasks(db)
    assert len(ids) == 2
    assert not queue_gate_for_task_run(db, ids[1]).runnable
    def take(run_id):
        return acquire_target_lock(db, session_id=tasks[0].session_id, task_run_id=run_id,
                                   worker_id="test", target_id="demo-frontend", lease_expires_at=None)
    assert take(ids[0]).acquired
    assert not take(ids[1]).acquired
    assert not take("unrelated-writer").acquired


def test_review_waits_for_combined_result(runtime, monkeypatch):
    db, source = runtime
    prepare(source)
    pair(db)
    tasks = group(db, reviewer=True)
    assert set(json.loads(tasks[-1].depends_on_task_ids)) == {tasks[0].id, tasks[1].id}
    assert len(enqueue_ready_group_tasks(db)) == 2
    simulate(monkeypatch)
    runs = run_group(db)
    assert len(runs) == 3 and runs[-1].task_id == tasks[-1].id
    assert runs[-1].started_at > max(r.ended_at for r in runs[:2])
    from app.native_reviews import capture_native_review_binding
    binding = capture_native_review_binding(db, runs[-1])
    refs = binding["handoffDiff"]["parallelSources"]
    assert [r["taskId"] for r in refs] == [t.id for t in tasks[:2]]
    assert "Alpha" in binding["handoffPatch"] and "Bravo" in binding["handoffPatch"]
    assert all(r.state == "completed" for r in runs)
    assert capture_group_evidence(db, tasks[0].created_by_message_id)["outcome"] == "completed"


def test_delayed_scheduler_refresh_cannot_erase_join(runtime):
    from sqlmodel import Session as DbSession
    from app.scheduler import apply_scheduler_decision, evaluate_scheduler_readiness

    db, _ = runtime
    pair(db)
    anchor = group(db)[-1]
    with DbSession(db.get_bind()) as stale_db:
        stale = stale_db.get(Task, anchor.id)
        decision = evaluate_scheduler_readiness(stale_db, stale)
        anchor.status = "completed"
        marker = {"status": "blocked", "artifactId": "conflict"}
        anchor.plan_json = json.dumps({**json.loads(anchor.plan_json), "integration": marker})
        db.add(anchor)
        db.commit()
        apply_scheduler_decision(stale_db, stale, decision)
        db.refresh(anchor)
        assert json.loads(anchor.plan_json).get("integration") == marker
        assert anchor.status == "completed"


def test_parallel_planner_preserves_explicit_independence(runtime, monkeypatch):
    from app.planner_contracts import planner_conversation_system_prompt
    from app.planning_intents import MentionParseError
    from test_group_planning import native_provider

    db, _ = runtime
    pair(db)
    def sequential(value):
        value["planDraft"]["tasks"][1]["dependsOn"] = ["1-frontend-frontend_change"]
    captured = native_provider(db, monkeypatch, mutate=sequential)
    with pytest.raises(MentionParseError, match="依赖"):
        group(db)
    assignments = captured[0]["explicitGroupAssignments"]
    assert "independently" in planner_conversation_system_prompt(group_assignments=assignments)
    assert not db.exec(select(Task)).all()


def test_combined_backend_validation():
    from app.dag_integration import validate_combined

    result, = validate_combined(Path(__file__).resolve().parents[3], {"demo-backend"})
    assert result["status"] == "passed" and result["checks"] == ["check", "test"]


def test_unsupported_validation_backend_rejected_before_dispatch(runtime, monkeypatch):
    from app.planning_intents import MentionParseError
    db, _ = runtime
    pair(db)
    monkeypatch.setattr("app.validation_policy.resolve_backend_settings", lambda: {"backend": "docker"})
    with pytest.raises(MentionParseError, match="原生联合验证"):
        group(db)
    assert not db.exec(select(Task)).all()


def test_tampered_sibling_cannot_overlap(runtime):
    from app.execution_worktrees import can_overlap_writes
    db, _ = runtime
    pair(db)
    group(db)
    left, right = [db.get(TaskRun, rid) for rid in enqueue_ready_group_tasks(db)]
    assert can_overlap_writes(db, left, right)
    right.worktree_path = left.worktree_path
    assert not can_overlap_writes(db, left, right)
    db.rollback()


def test_dynamic_parallel_writer_cannot_drop_isolation(runtime):
    from app.task_runs import TaskRunLifecycleError, create_task_run

    db, _ = runtime
    pair(db)
    first, _ = group(db, interactiveGroup=True)
    plan = json.loads(first.plan_json)
    plan.pop("executionMode")
    first.plan_json = json.dumps(plan)
    db.add(first)
    db.commit()
    with pytest.raises(TaskRunLifecycleError, match="隔离"):
        create_task_run(db, first.id)
    assert not db.exec(select(TaskRun)).all()


def test_http_retry_join_only_without_restarting_writers(runtime, monkeypatch):
    from fastapi.testclient import TestClient
    from app.main import app, get_db
    from app import dag_integration

    db, source = runtime
    root = prepare(source)
    base = git(root, "rev-parse", "HEAD")
    writers = pair(db)
    path = f"/sessions/{db.exec(select(Session)).one().id}"
    starts = simulate(monkeypatch)
    monkeypatch.setitem(app.dependency_overrides, get_db, lambda: db)
    monkeypatch.setattr("app.routes.messages.schedule_task_run_execution", lambda *_: None)
    monkeypatch.setattr("app.routes.task_runs.schedule_task_run_execution", lambda *_: None)
    client = TestClient(app)
    response = client.post(path + "/messages", json={
        "contentMd": "@alpha @bravo update demo app heading and styles independently",
        "botMode": "coordinated",
        "context": {"parallelGroup": True, "botBindings": {
            p.mention_alias: {"profileId": p.id, "mode": "frontend"} for p in writers}},
    })
    assert response.status_code == 201, response.text
    with monkeypatch.context() as unavailable:
        unavailable.setattr(dag_integration, "validate_combined", lambda *_: [])
        run_group(db)
    assert len(starts) == 2 and git(root, "rev-parse", "HEAD") == base
    tasks = client.get(path + "/tasks").json()
    anchor = next(t for t in tasks if t["id"] == t["planJson"]["groupAssignment"]["parallel"]["joinId"])
    assert anchor["planJson"]["integration"]["status"] == "blocked"
    assert any(r["artifactType"] == "conflict" for r in anchor["integrationArtifacts"])
    result = client.post("/tasks/" + anchor["id"] + "/integration/retry")
    assert result.status_code == 200 and result.json()["status"] == "ready"
    updated = next(t for t in client.get(path + "/tasks").json() if t["id"] == anchor["id"])
    receipt = next(r for r in updated["integrationArtifacts"] if r["verified"])
    assert receipt["combinedValidation"][0]["checks"] == ["check", "build", "test"]
    assert len(db.exec(select(TaskRun)).all()) == len(starts) == 2
    assert git(root, "rev-parse", "HEAD") == receipt["mergeCommit"] != base
