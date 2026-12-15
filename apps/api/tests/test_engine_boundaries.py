import json
from pathlib import Path

import pytest

from app import run_engine, task_run_scope, task_runs
from app.models import Message, Session, Task, Workspace
from sqlmodel import select
from test_group_auto_execution import runtime


def test_execution_boundaries_reuse_the_same_lease_and_runtime_state():
    from app import finalizer_fence, scope_evidence, scope_runtime

    assert run_engine._FinalizerCommitFence is finalizer_fence._FinalizerCommitFence
    assert task_runs._public_scope_guard is scope_evidence._public_scope_guard
    assert task_run_scope.TaskRunScopeError is scope_runtime.TaskRunScopeError
    assert task_run_scope.get_task_run_scope_runtime_context is scope_runtime.get_task_run_scope_runtime_context


def test_other_session_cannot_start_managed_project_task(monkeypatch):
    session = Session(id="other", session_type="demo")
    task = Task(id="task", session_id=session.id, plan_json=json.dumps({"targetId": "external-session-p"}))
    monkeypatch.setattr(task_runs, "_task_or_raise", lambda *_: task)
    monkeypatch.setattr(task_runs, "_session_or_raise", lambda *_: session)
    with pytest.raises(task_runs.TaskRunLifecycleError, match="project"):
        task_runs.create_task_run(None, task.id)


def test_project_group_uses_only_its_snapshot(runtime, tmp_path, monkeypatch):
    from app.external_workspaces import ExternalWorkspaceRegistration, register_external_project_target
    from app.managed_projects import create_project
    from app.planning import plan_for_message
    from app.worktrees import WorktreeService
    from test_custom_agents import save
    from test_sessions import run_git
    from test_worker_dialogue import act, dispatch, simulate

    db, _ = runtime
    workspace = db.exec(select(Workspace)).one()
    source = tmp_path / "original"
    (source / "src").mkdir(parents=True)
    (source / "src/App.tsx").write_text("export {}\n")
    run_git(source, "init")
    run_git(source, "add", ".")
    run_git(source, "-c", "user.name=Fixture", "-c", "user.email=group@example.invalid", "commit", "-m", "seed")
    target = register_external_project_target(db, workspace, ExternalWorkspaceRegistration(
        name="External", target_id="external-test", root_path=str(source), project_type="external-frontend",
        allowed_paths=["src"]))
    session = create_project(db, WorktreeService(tmp_path), workspace, target.target_id)
    save(db, mention_alias="alpha", supported_targets=[session.active_frontend_target_id])
    save(db, mention_alias="bravo", supported_targets=[session.active_frontend_target_id],
         provider_id="local-claude-code-cli", tool_policy="claude_file_edit")
    root = Path(session.worktree_path)
    message = Message(session_id=session.id, sender_type="user", content_md="@alpha @bravo update the page",
                      context_json=json.dumps({"interactiveGroup": True, "_botMode": "coordinated"}))
    db.add(message)
    db.commit()
    first, second = plan_for_message(db, message, message.content_md)
    plan = json.loads(second.plan_json)
    second.plan_json = json.dumps({**plan, "targetId": target.target_id})
    with pytest.raises(task_runs.TaskRunLifecycleError, match="assigned project"):
        task_runs.create_task_run(db, second.id)
    db.rollback()
    calls = simulate(monkeypatch, root / "src", [(act("ask", "bravo", "Which title?"), False),
                     (act("reply", "parent", "Title"), False), ("done", True), ("done", True)])
    runs = dispatch(db)
    assert [r.state for r in runs] == ["interrupted", "completed", "completed", "completed"], [
        (r.state, r.error_code) for r in runs]
    assert len(calls) == 4 and all(Path(r.worktree_path) == root for r in runs)
    assert (source / "src/App.tsx").read_text() == "export {}\n"
    assert (root / "src/App.tsx").read_text().count("// edit") == 2
    (root / ".git/agenthub-project.json").write_text("{}")
    assert run_engine._expected_task_run_worktree_path(
        db, second, session, session.active_frontend_target_id, runs[-1]) is None
