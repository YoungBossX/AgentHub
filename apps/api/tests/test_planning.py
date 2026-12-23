from fixture_database import flush_fixture_rows
from collections.abc import Iterator
from dataclasses import replace
import asyncio
import json
from pathlib import Path
import shutil
import subprocess
from typing import Optional

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.pool import StaticPool
from sqlmodel import Session as DbSession
from sqlmodel import SQLModel, select
from app.db_engine import create_runtime_engine as create_engine

from app.external_workspaces import (
    ExternalWorkspaceRegistration,
    register_external_project_target,
)
from app.main import app, get_db
import app.routes.messages as messages_module
from app.models import Agent, Artifact, Diff, Message, Session, Task, TaskRun, Workspace
from app.agent_runtime_config import RuntimeRoleConfig, upsert_runtime_config
from app.config import Settings
from app.planner_providers import FakePlannerProvider, OpenAIResponsesPlannerProvider
import app.planning as planning_module
from app.planning import (
    MentionParseError,
    parse_app_contract_intent,
    parse_followup_change,
    parse_frontend_intent,
    parse_mentions,
)
from app.routes.messages import _should_auto_start_task
from app.plan_validator import PlanValidationError, validate_task_graph
from app.planner_service import build_plan_draft
from app.task_graph_builder import TaskGraphTaskSpec
from app.scheduler import target_id_for_task
from app.run_engine import BoundedRunDispatcher, execute_task_run_background
from app.task_runs import create_task_run
from app.target_registry import (
    AGENTHUB_PLATFORM_TARGET_ID,
    DEMO_BACKEND_TARGET_ID,
    DEMO_FRONTEND_TARGET_ID,
)


@pytest.fixture
def client() -> Iterator[TestClient]:
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    SQLModel.metadata.create_all(engine)

    with DbSession(engine) as db:
        workspace = Workspace(
            name="AgentHub Demo",
            repo_url="local://apps/demo",
            root_path="apps/demo",
            default_branch="main",
        )
        session = Session(
            workspace_id=workspace.id,
            title="Planning session",
            bound_branch="main",
            worktree_path=".worktrees/planning-session",
        )
        agents = [
            Agent(name="Orchestrator", role="orchestrator", adapter_type="scripted_mock", provider="local"),
            Agent(name="Frontend Agent", role="frontend", adapter_type="codex", provider="local"),
            Agent(name="Backend Agent", role="backend", adapter_type="codex", provider="local"),
            Agent(name="QA Agent", role="qa", adapter_type="scripted_mock", provider="local"),
        ]
        db.add(workspace)
        db.flush([workspace])
        db.add(session)
        for agent in agents:
            db.add(agent)
        flush_fixture_rows(db); db.commit()

    def override_db() -> Iterator[DbSession]:
        with DbSession(engine) as db:
            yield db

    app.dependency_overrides[get_db] = override_db
    try:
        yield TestClient(app)
    finally:
        app.dependency_overrides.clear()


def db_from_override() -> Iterator[DbSession]:
    override = app.dependency_overrides[get_db]
    return override()


def test_parse_mentions_resolves_supported_enabled_agents(client: TestClient) -> None:
    with next(db_from_override()) as db:
        parsed = parse_mentions(db, "@orchestrator please ask @frontend and @review")

    assert parsed.roles == ["orchestrator", "frontend", "review"]


def test_parse_mentions_rejects_unknown_or_disabled_agents(client: TestClient) -> None:
    with next(db_from_override()) as db:
        qa_agent = db.exec(select(Agent).where(Agent.role == "qa")).one()
        qa_agent.enabled = False
        db.add(qa_agent)
        db.commit()

        with pytest.raises(MentionParseError, match="@designer"):
            parse_mentions(db, "@designer build a page")

        with pytest.raises(MentionParseError, match="@qa"):
            parse_mentions(db, "@qa verify it")


def test_orchestrator_login_request_creates_visible_tasks(client: TestClient) -> None:
    with next(db_from_override()) as db:
        session = db.exec(select(Session).where(Session.title == "Planning session")).one()

    response = client.post(
        f"/sessions/{session.id}/messages",
        json={"contentMd": "@orchestrator build a login page for the demo app"},
    )

    assert response.status_code == 201

    task_response = client.get(f"/sessions/{session.id}/tasks")
    assert task_response.status_code == 200
    tasks = task_response.json()

    assert len(tasks) == 3
    assert [task["status"] for task in tasks] == [
        "completed",
        "pending",
        "waiting_dependency",
    ]
    assert {task["assignedAgentRole"] for task in tasks} == {
        "orchestrator",
        "frontend",
        "qa",
    }
    assert tasks[0]["dependsOnTaskIds"] == []
    assert tasks[1]["dependsOnTaskIds"] == [tasks[0]["id"]]
    assert tasks[2]["dependsOnTaskIds"] == [tasks[1]["id"]]
    assert tasks[0]["planJson"]["scheduler"]["state"] == "completed"
    assert tasks[1]["planJson"]["scheduler"]["state"] == "ready"
    assert tasks[1]["planJson"]["scheduler"]["blockingDependencyIds"] == []
    assert tasks[2]["planJson"]["scheduler"]["state"] == "waiting_dependency"
    assert tasks[2]["planJson"]["scheduler"]["blockingDependencyIds"] == [tasks[1]["id"]]

    frontend_task = next(task for task in tasks if task["assignedAgentRole"] == "frontend")
    assert frontend_task["intentType"] == "frontend_change"
    assert "login_page" in frontend_task["planJson"]["target"]
    assert frontend_task["planJson"]["planner"] == "deterministic_login_v1"
    assert frontend_task["planJson"]["expectedArtifactTypes"] == ["diff", "review"]
    qa_task = next(task for task in tasks if task["assignedAgentRole"] == "qa")
    for bound_task in (frontend_task, qa_task):
        assert bound_task["planJson"]["targetId"] == DEMO_FRONTEND_TARGET_ID
        assert bound_task["planJson"]["safeTarget"] == "apps/demo/src"
    assert frontend_task["planJson"]["scheduler"]["targetId"] == DEMO_FRONTEND_TARGET_ID
    assert frontend_task["planJson"]["files"] == [
        "apps/demo/src/App.tsx", "apps/demo/src/styles.css",
    ]
    assert frontend_task["planJson"]["taskGraph"]["goal"] == (
        "@orchestrator build a login page for the demo app"
    )
    plan_draft = frontend_task["planJson"]["planDraft"]
    assert plan_draft["planner"] == "deterministic_login_v1"
    assert plan_draft["plannerMode"] == "deterministic_login_v1"
    assert plan_draft["version"] == 1
    assert plan_draft["agentRole"] == "frontend"
    assert plan_draft["targetId"] == DEMO_FRONTEND_TARGET_ID
    assert plan_draft["plannedFiles"] == [
        "apps/demo/src/App.tsx",
        "apps/demo/src/styles.css",
    ]
    plan_review = frontend_task["planReviewMetadata"]
    assert plan_review["plannerMode"] == "deterministic_login_v1"
    assert "login-page demo fallback" in plan_review["rationale"]
    assert plan_review["targetId"] == DEMO_FRONTEND_TARGET_ID
    assert plan_review["plannedFiles"] == [
        "apps/demo/src/App.tsx",
        "apps/demo/src/styles.css",
    ]
    assert plan_review["taskBreakdown"]
    assert plan_review["assignedRole"] == "frontend"
    assert [item["role"] for item in plan_review["taskBreakdown"]] == [
        "orchestrator", "frontend", "qa",
    ]
    assert tasks[0]["planReviewMetadata"]["assignedRole"] == "orchestrator"
    assert qa_task["planReviewMetadata"]["assignedRole"] == "qa"
    assert plan_review["readOnly"] is True

    with next(db_from_override()) as db:
        messages = db.exec(
            select(Message).where(
                Message.session_id == session.id,
                Message.sender_type == "orchestrator",
            )
        ).all()
        stored_tasks = db.exec(select(Task).where(Task.session_id == session.id)).all()

    assert len(messages) == 1
    assert "I created a 3-step plan" in messages[0].content_md
    assert all(json.loads(task.plan_json) for task in stored_tasks)
    with next(db_from_override()) as db:
        assert all(
            target_id_for_task(task, db) == DEMO_FRONTEND_TARGET_ID
            for task in stored_tasks if task.intent_type in {"frontend_change", "qa_review"}
        )

    ledger_response = client.get(f"/sessions/{session.id}/ledger")
    assert ledger_response.status_code == 200
    ledger = ledger_response.json()
    assert ledger["currentGoal"] == "@orchestrator build a login page for the demo app"
    assert ledger["activeAgents"] == ["orchestrator", "frontend", "qa"]
    assert ledger["latestTaskId"] == tasks[-1]["id"]
    assert "Current goal" in ledger["summaryMd"]


@pytest.mark.parametrize("has_target_binding", [True, False], ids=["bound", "missing-binding"])
@pytest.mark.parametrize("followup_timing", ["after-login", "waiting-login", "legacy-review"])
def test_chat_login_plan_executes_scripted_mock_with_real_scope_and_diff(
    client: TestClient, tmp_path: Path, has_target_binding: bool,
    monkeypatch: pytest.MonkeyPatch, followup_timing: str,
) -> None:
    followup_while_running = followup_timing == "waiting-login"
    dispatched: list[str] = []

    async def dispatch_fixture_runs() -> None:
        with next(db_from_override()) as db:
            dispatched.extend(await BoundedRunDispatcher(max_concurrency=1).run_until_idle(db))

    # Redirect only the background database entry point; use the real dispatcher.
    monkeypatch.setattr(messages_module, "schedule_task_run_execution", lambda tasks: tasks.add_task(dispatch_fixture_runs))
    worktree = tmp_path / "login-worktree"
    repo_root = Path(__file__).resolve().parents[3]
    shutil.copytree(
        repo_root / "apps" / "demo", worktree / "apps" / "demo",
        ignore=shutil.ignore_patterns("node_modules", "dist"),
    )
    original_app = (worktree / "apps/demo/src/App.tsx").read_bytes()
    for command in (
        ["git", "init"],
        ["git", "config", "user.name", "AgentHub Test"],
        ["git", "config", "user.email", "test@example.invalid"],
        ["git", "add", "."],
        ["git", "-c", "core.hooksPath=", "commit", "-m", "login test baseline"],
    ):
        subprocess.run(command, cwd=worktree, check=True, capture_output=True)
    with next(db_from_override()) as db:
        session = db.exec(select(Session).where(Session.title == "Planning session")).one()
        session.worktree_path = str(worktree)
        db.add(session)
        db.commit()
        session_id = session.id

    response = client.post(
        f"/sessions/{session_id}/messages",
        json={"contentMd": "@orchestrator build a login page for the demo app"},
    )
    assert response.status_code == 201
    with next(db_from_override()) as db:
        frontend = db.exec(select(Agent).where(Agent.role == "frontend")).one()
        frontend.adapter_type = "scripted_mock"
        db.add(frontend)
        db.commit()
        task = db.exec(select(Task).where(
            Task.session_id == session_id, Task.intent_type == "frontend_change",
        )).one()
        if not has_target_binding:
            plan = json.loads(task.plan_json)
            plan.pop("targetId")
            plan.pop("safeTarget")
            task.plan_json = json.dumps(plan)
            db.add(task)
            db.commit()
        run = create_task_run(db, task.id)
        run_id = run.id
        if followup_while_running and has_target_binding:
            followup_response = client.post(
                f"/sessions/{session_id}/messages",
                json={"contentMd": "把按钮文案改成 Sign in"},
            )
            assert followup_response.status_code == 201
            assert dispatched == []
            db.expire_all()
        assert asyncio.run(execute_task_run_background(
            db, run_id, "scripted_mock", worker_id="worker:login-plan-test",
        )) is True
        stored = db.get(TaskRun, run_id)
        if not has_target_binding:
            assert stored.state == "failed"
            assert stored.error_code == "TASK_RUN_SCOPE_UNVERIFIABLE"
            assert not db.exec(select(Artifact).where(Artifact.task_run_id == run_id)).all()
            assert (worktree / "apps/demo/src/App.tsx").read_bytes() == original_app
            return
        assert stored.state == "completed", (stored.error_code, stored.error_message)
        metrics = json.loads(stored.metrics_json)
        assert metrics["taskRunScopeGuard"]["status"] == "passed"
        assert metrics["completionValidation"]["status"] == "passed"
        diff = db.exec(select(Diff).join(Artifact).where(Artifact.task_run_id == run_id)).one()
        assert diff.patch_text.strip()
        assert '+            Sign in' not in diff.patch_text
        changed_files = set(json.loads(diff.changed_files_json))
        assert "apps/demo/src/App.tsx" in changed_files
        assert changed_files <= {
            "apps/demo/src/App.tsx", "apps/demo/src/styles.css",
        }
        app_path = worktree / "apps/demo/src/App.tsx"
        login_source = app_path.read_text(encoding="utf-8")
        assert '<form className="login-form"' in login_source
        assert 'type="email"' in login_source and 'type="password"' in login_source
        assert '<h1 id="demo-heading">Launchpad for a visible coding-agent change</h1>' in login_source
        qa = db.exec(select(Task).where(
            Task.session_id == session_id, Task.intent_type == "qa_review",
        )).one()
        assert qa.status == "completed"
        assert json.loads(qa.plan_json)["reviewSatisfaction"]["reports"][0]["taskRunId"] == run_id
        qa_id = qa.id
        if followup_timing == "legacy-review":
            # Simulate a persisted pre-fix QA task alongside its existing report.
            qa_plan = json.loads(qa.plan_json)
            qa_plan.pop("reviewSatisfaction")
            qa_plan.pop("scheduler")
            qa.plan_json = json.dumps(qa_plan)
            qa.status = "pending"
            db.add(qa)
            db.commit()
    if not followup_while_running:
        followup_response = client.post(
            f"/sessions/{session_id}/messages",
            json={"contentMd": "把按钮文案改成 Sign in"},
        )
        assert followup_response.status_code == 201
    with next(db_from_override()) as db:
        followup_tasks = db.exec(select(Task).where(
            Task.created_by_message_id == followup_response.json()["id"],
        ).order_by(Task.priority)).all()
        if followup_while_running:
            assert [task.intent_type for task in followup_tasks] == ["frontend_change", "review"]
            followup, review_task = followup_tasks
            assert json.loads(followup.depends_on_task_ids) == [qa_id]
        else:
            assert [task.intent_type for task in followup_tasks] == ["planning", "frontend_change", "review"]
            planning, followup, review_task = followup_tasks
            assert planning.status == "completed"
            assert json.loads(followup.depends_on_task_ids) == [planning.id]
        followup_run = db.exec(select(TaskRun).where(TaskRun.task_id == followup.id)).one()
        assert dispatched == ([] if followup_while_running else [followup_run.id])
        assert followup_run.state == "completed", (followup_run.error_code, followup_run.error_message)
        followup_metrics = json.loads(followup_run.metrics_json)
        assert followup_metrics["taskRunScopeGuard"]["status"] == "passed"
        assert followup_metrics["completionValidation"]["status"] == "passed"
        final_source = app_path.read_text(encoding="utf-8")
        assert "            Sign in\n" in final_source
        if not followup_while_running:
            assert final_source == login_source.replace(
                "            Continue\n", "            Sign in\n",
            )
        followup_diff = db.exec(select(Diff).join(Artifact).where(
            Artifact.task_run_id == followup_run.id,
        )).one()
        assert followup_diff.patch_text.strip()
        assert '+            Sign in' in followup_diff.patch_text
        assert review_task.status == "completed"
        report = json.loads(review_task.plan_json)["reviewSatisfaction"]["reports"][0]
        assert report["taskRunId"] == followup_run.id
        review_artifact = db.get(Artifact, report["reviewArtifactId"])
        assert review_artifact.task_run_id == followup_run.id
        assert report["status"] == review_artifact.status
        assert not db.exec(select(TaskRun).where(TaskRun.task_id.in_([qa_id, review_task.id]))).all()
    api_tasks = client.get(f"/sessions/{session_id}/tasks").json()
    assert all(task["status"] == "completed" for task in api_tasks)


def test_workspace_agent_registry_returns_im_contacts(client: TestClient) -> None:
    with next(db_from_override()) as db:
        workspace = db.exec(select(Workspace).where(Workspace.name == "AgentHub Demo")).one()

    response = client.get(f"/workspaces/{workspace.id}/agents")

    assert response.status_code == 200
    contacts = response.json()

    assert [contact["role"] for contact in contacts] == [
        "orchestrator",
        "frontend",
        "backend",
        "qa",
        "review",
        "fallback",
    ]
    assert [item["displayName"] for item in contacts] == [
        "任务协调员", "前端开发", "后端开发", "测试验收", "代码审查", "备用演示脚本",
    ]
    assert [item["contactType"] for item in contacts] == ["agent"] * 4 + ["placeholder", "service"]
    assert all(any("一" <= char <= "龥" for char in item["description"]) for item in contacts)
    profiles = client.get(f"/workspaces/{workspace.id}/agent-profiles").json()
    assert [(item["displayName"], item["description"]) for item in contacts] == [
        (item["displayName"], item["description"]) for item in profiles
    ]
    assert contacts[0]["adapterType"] == "scripted_mock"
    assert contacts[0]["providerId"] == "local-scripted-mock"
    assert contacts[0]["safeForWrite"] is False
    assert contacts[0]["safeForReview"] is True

    frontend = contacts[1]
    assert frontend["adapterType"] == "codex"
    assert frontend["providerId"] == "local-codex-cli"
    assert "code_write" in frontend["capabilityTags"]
    assert "demo-frontend" in frontend["supportedTargets"]
    assert frontend["supportedModes"] == ["frontend"]
    assert frontend["safeForWrite"] is True

    review = contacts[-2]
    assert review["providerId"] == "local-claude-code-cli"
    assert review["status"] == "planned"
    assert review["contactType"] == "placeholder"
    assert review["safeForReview"] is True

    fallback = contacts[-1]
    assert fallback["adapterType"] == "scripted_mock"
    assert fallback["providerId"] == "local-scripted-mock"
    assert fallback["contactType"] == "service"


def test_workspace_agent_profiles_return_registry_profile_contract(client: TestClient) -> None:
    with next(db_from_override()) as db:
        workspace = db.exec(select(Workspace).where(Workspace.name == "AgentHub Demo")).one()

    response = client.get(f"/workspaces/{workspace.id}/agent-profiles")

    assert response.status_code == 200
    profiles = response.json()
    assert [profile["role"] for profile in profiles] == [
        "orchestrator",
        "frontend",
        "backend",
        "qa",
        "review",
        "fallback",
    ]

    frontend = profiles[1]
    assert frontend == {
        "origin": "built_in",
        "systemPrompt": "",
        "mentionAlias": None,
        "toolPolicy": None,
        "id": frontend["id"],
        "displayName": "前端开发",
        "avatarInitials": "FE",
        "role": "frontend",
        "adapterType": "codex",
        "providerId": "local-codex-cli",
        "capabilityTags": ["code_write", "diff_analysis", "preview"],
        "supportedRoles": ["frontend"],
        "supportedTargets": ["demo-frontend", "external-frontend"],
        "supportedModes": ["frontend"],
        "safeForWrite": True,
        "safeForReview": False,
        "description": "负责页面布局、样式和交互，在指定的前端项目中修改代码。",
        "status": "available",
    }

    backend = profiles[2]
    assert backend["supportedTargets"] == [
        "demo-backend",
        "external-backend",
        "agenthub-platform",
    ]
    assert backend["supportedRoles"] == ["backend"]
    assert backend["safeForWrite"] is True
    assert "默认不修改 AgentHub 平台后端" in backend["description"]

    review = profiles[-2]
    assert review["id"] == "virtual-review-agent"
    assert review["role"] == "review"
    assert review["status"] == "planned"
    assert review["safeForWrite"] is False
    assert review["safeForReview"] is True

    fallback = profiles[-1]
    assert fallback["id"] == "virtual-fallback-agent"
    assert fallback["role"] == "fallback"
    assert fallback["adapterType"] == "scripted_mock"
    assert fallback["providerId"] == "local-scripted-mock"
    assert fallback["status"] == "available"


def test_workspace_agent_profiles_match_provider_assignment_matrix(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv(
        "AGENTHUB_PROVIDER_ASSIGNMENT_MATRIX",
        json.dumps(
            {
                "roles": {
                    "frontend": {
                        "adapterType": "claude_code",
                        "providerId": "local-claude-code-cli",
                    },
                    "review": {
                        "adapterType": "scripted_mock",
                        "providerId": "local-scripted-review",
                    },
                }
            }
        ),
    )
    with next(db_from_override()) as db:
        workspace = db.exec(select(Workspace).where(Workspace.name == "AgentHub Demo")).one()

    response = client.get(f"/workspaces/{workspace.id}/agent-profiles")

    assert response.status_code == 200
    profiles = response.json()
    frontend = next(profile for profile in profiles if profile["role"] == "frontend")
    qa = next(profile for profile in profiles if profile["role"] == "qa")
    review = next(profile for profile in profiles if profile["role"] == "review")

    assert frontend["adapterType"] == "claude_code"
    assert frontend["providerId"] == "local-claude-code-cli"
    assert frontend["supportedRoles"] == ["frontend"]
    assert qa["adapterType"] == "scripted_mock"
    assert qa["providerId"] == "local-scripted-review"
    assert qa["supportedRoles"] == ["qa", "review"]
    assert review["providerId"] == "local-scripted-review"
    assert review["status"] == "planned"


def test_disabled_mention_returns_user_facing_parse_error(client: TestClient) -> None:
    with next(db_from_override()) as db:
        session = db.exec(select(Session).where(Session.title == "Planning session")).one()
        frontend = db.exec(select(Agent).where(Agent.role == "frontend")).one()
        frontend.enabled = False
        db.add(frontend)
        db.commit()
        session_id = session.id

    response = client.post(
        f"/sessions/{session_id}/messages",
        json={"contentMd": "@frontend adjust the button copy"},
    )

    assert response.status_code == 400
    assert "disabled" in response.json()["detail"]


def test_parse_followup_change_supports_english_and_chinese_copy_requests() -> None:
    button = parse_followup_change("change the primary button text to Sign in")
    chinese_button = parse_followup_change("把按钮文案改成 Continue")
    title = parse_followup_change("把标题改成 Welcome back")

    assert button is not None
    assert button.target == "primary_action_button_text"
    assert button.target_text == "Sign in"
    assert chinese_button is not None
    assert chinese_button.target == "primary_action_button_text"
    assert chinese_button.target_text == "Continue"
    assert title is not None
    assert title.target == "demo_heading_text"
    assert title.target_text == "Welcome back"


@pytest.mark.parametrize("content", [
    '@frontend In the demo app, change title to Hello, add OAuth',
    "@frontend In the demo app, don't change title to Hello",
    '@frontend In the demo app, explain how to change title to Hello',
    '@frontend 在演示应用中，不要把标题改成欢迎',
    "@frontend 不要把标题改成欢迎", "@backend 请解释怎么修复接口",
    "@frontend @backend explain how to build the demo app",
    "@frontend change title to Hello and add OAuth",
    "@orchestrator 把标题改成欢迎，同时把按钮改成登录",
    "@frontend 把标题改成", "@frontend 把标题改成" + "字" * 61,
    '```text\n@frontend change title to Hello\n```',
    '文档中写着："@designer change title to Hello"',
])
def test_intent_boundary_prevents_persisted_writers(client, monkeypatch, content):
    from app.planner_providers import DisabledPlannerProvider
    monkeypatch.setattr(planning_module, "resolve_planner_provider", lambda *args, **kwargs: DisabledPlannerProvider())
    monkeypatch.setattr(messages_module, "schedule_task_run_execution", lambda tasks: pytest.fail("Unexpected execution"))
    with next(db_from_override()) as db:
        session_id = db.exec(select(Session)).one().id
    response = client.post(f"/sessions/{session_id}/messages", json={
        "contentMd": content,
        "context": {"_intentDecision": {"source": "llm", "route": "continue", "requestType": "change"}},
    })
    assert response.status_code == 201, response.text
    assert response.json()["intentDecision"]["source"] == "rule"
    assert response.json()["intentDecision"]["route"] != "continue"
    assert client.get(f"/sessions/{session_id}/tasks").json() == []
    with next(db_from_override()) as db:
        assert db.exec(select(TaskRun)).all() == []
        assert len(db.exec(select(Message).where(Message.parent_message_id == response.json()["id"])).all()) == 1


@pytest.mark.parametrize("content", [
    '@frontend In the demo app, change the title to "AgentHub Workspace"',
    '@frontend 在演示应用中，把标题改成“AgentHub Workspace”',
])
def test_comma_introduction_creates_one_bounded_frontend_task(client, monkeypatch, content):
    monkeypatch.setattr(messages_module, "schedule_task_run_execution", lambda tasks: pytest.fail("Unexpected execution"))
    with next(db_from_override()) as db:
        session_id = db.exec(select(Session)).one().id
    response = client.post(f"/sessions/{session_id}/messages", json={"contentMd": content})
    assert response.status_code == 201, response.text
    decision = response.json()["intentDecision"]
    assert (decision["requestType"], decision["route"]) == ("change", "continue")
    tasks = client.get(f"/sessions/{session_id}/tasks").json()
    assert len(tasks) == 1
    assert tasks[0]["assignedAgentRole"] == "frontend"
    assert tasks[0]["planJson"]["targetText"] == "AgentHub Workspace"
    with next(db_from_override()) as db:
        assert db.exec(select(TaskRun)).all() == []


@pytest.mark.parametrize("failed", [False, True])
def test_ambiguous_request_does_not_fall_back_after_llm_non_task_or_failure(client, monkeypatch, failed):
    from app.planner_providers import PlannerProviderError
    class Provider(FakePlannerProvider):
        def create_plan(self, planner_input):
            if failed:
                raise PlannerProviderError(code="TEST_FAILURE", summary="test provider unavailable")
            return super().create_plan(planner_input)
    monkeypatch.setattr(planning_module, "resolve_planner_provider", lambda *args, **kwargs: Provider({"outcomeType": "assistant_reply", "reply": "需要更多信息"}))
    with next(db_from_override()) as db:
        session_id = db.exec(select(Session)).one().id
    response = client.post(f"/sessions/{session_id}/messages", json={"contentMd": "把标题改成欢迎，同时把按钮改成登录"})
    assert response.status_code == 201, response.text
    assert client.get(f"/sessions/{session_id}/tasks").json() == []
    assert response.json()["intentDecision"]["source"] == ("rule" if failed else "llm")


def test_rules_persist_matching_message_and_task_decisions(client, monkeypatch):
    from app.planner_providers import DisabledPlannerProvider
    monkeypatch.setattr(planning_module, "resolve_planner_provider", lambda *args, **kwargs: DisabledPlannerProvider())
    monkeypatch.setattr(messages_module, "schedule_task_run_execution", lambda tasks: None)
    with next(db_from_override()) as db:
        session_id = db.exec(select(Session)).one().id
    response = client.post(f"/sessions/{session_id}/messages", json={"contentMd": '@frontend 为演示应用把按钮文案改成“联系 @designer”'})
    assert response.status_code == 201, response.text
    evidence = response.json()["intentDecision"]
    tasks = client.get(f"/sessions/{session_id}/tasks").json()
    assert len(tasks) == 1
    assert tasks[0]["planJson"]["targetText"] == "联系 @designer"
    assert tasks[0]["planJson"]["intentDecision"] == evidence
    assert evidence["roles"] == ["frontend"]


def test_orchestrator_review_fallback_creates_review_not_writer(client, monkeypatch):
    from app.planner_providers import DisabledPlannerProvider
    monkeypatch.setattr(planning_module, "resolve_planner_provider", lambda *args, **kwargs: DisabledPlannerProvider())
    with next(db_from_override()) as db:
        session_id = db.exec(select(Session)).one().id
    response = client.post(f"/sessions/{session_id}/messages", json={"contentMd": "review the login page for the demo app"})
    assert response.status_code == 201
    tasks = client.get(f"/sessions/{session_id}/tasks").json()
    assert len(tasks) == 1 and tasks[0]["intentType"] == "review"
    assert tasks[0]["planJson"]["intentDecision"]["requestType"] == "review"


def _intent_test_writer_plan():
    return {"outcomeType": "task_plan", "planDraft": {
        "planId": "intent-test", "planner": "llm_v1", "plannerMode": "llm_v1",
        "rationale": "Handle the complete title and button request.",
        "acceptanceCriteria": ["Title and button match the complete request"],
        "validationExpectations": ["pnpm build"],
        "tasks": [{"title": "Update title and button", "role": "frontend",
            "targetId": DEMO_FRONTEND_TARGET_ID, "intentType": "frontend_change",
            "plannedFiles": ["apps/demo/src/App.tsx"], "dependsOn": [],
            "expectedArtifactTypes": ["diff", "review"],
            "acceptanceCriteria": ["Title and button match the complete request"],
            "validationExpectations": ["pnpm build"], "riskLevel": "low", "requiresApproval": False}]}}


@pytest.mark.parametrize("content", ["explain how to change the demo app title to Hello", "review the login page for the demo app"])
def test_llm_writer_plan_cannot_override_non_write_intent(client, monkeypatch, content):
    monkeypatch.setattr(planning_module, "resolve_planner_provider", lambda *args, **kwargs: FakePlannerProvider(_intent_test_writer_plan()))
    with next(db_from_override()) as db:
        session_id = db.exec(select(Session)).one().id
    response = client.post(f"/sessions/{session_id}/messages", json={"contentMd": content})
    assert response.status_code == 201, response.text
    assert client.get(f"/sessions/{session_id}/tasks").json() == []
    assert "LLM_ACTION_CONFLICT" in response.json()["intentDecision"]["reasonCodes"]


@pytest.mark.parametrize(("case", "reason"), [
    ("task-risk", "LLM_APPROVAL_REQUIRED"),
    ("task-approval", "LLM_APPROVAL_REQUIRED"),
    ("plan-risk", "LLM_APPROVAL_REQUIRED"),
    ("reply-risk", "LLM_APPROVAL_REQUIRED"),
    ("approval-and-bad-path", "LLM_APPROVAL_REQUIRED"),
    ("invalid-approval", "LLM_INVALID_OUTPUT"),
    ("invalid-risk", "LLM_INVALID_OUTPUT"),
    ("duplicate-outcome", "LLM_INVALID_OUTPUT"),
    ("truncated-object", "LLM_INVALID_OUTPUT"),
    ("wrapped-array", "LLM_INVALID_OUTPUT"),
    ("trailing-array", "LLM_INVALID_OUTPUT"),
    ("conflicting-approval", "LLM_INVALID_OUTPUT"),
    ("misplaced-approval", "LLM_INVALID_OUTPUT"),
    ("misplaced-risk", "LLM_INVALID_OUTPUT"),
    ("invalid-reply-risk", "LLM_INVALID_OUTPUT"),
])
def test_planner_cannot_turn_unapproved_or_ambiguous_output_into_work(client, monkeypatch, case, reason):
    payload = _intent_test_writer_plan()
    task = payload["planDraft"]["tasks"][0]
    if case == "task-risk":
        task["riskLevel"] = "high"
    elif case == "task-approval":
        task["requiresApproval"] = True
    elif case == "plan-risk":
        payload["riskLevel"] = "high"
    elif case == "reply-risk":
        payload = {"outcomeType": "assistant_reply", "reply": "Please confirm.", "riskLevel": "high"}
    elif case == "approval-and-bad-path":
        task.update(requiresApproval=True, plannedFiles=[".env"])
    elif case == "invalid-approval":
        task["requiresApproval"] = "false"
    elif case == "invalid-risk":
        task["riskLevel"] = "unknown"
    elif case == "conflicting-approval":
        task["requires_approval"] = True
    elif case == "misplaced-approval":
        payload["requiresApproval"] = True
    elif case == "misplaced-risk":
        payload["planDraft"]["riskLevel"] = "high"
    elif case == "invalid-reply-risk":
        payload = {"reply": "Ask first.", "riskLevel": "unknown"}

    class Provider(FakePlannerProvider):
        def create_plan(self, planner_input):
            result = super().create_plan(planner_input)
            if case == "duplicate-outcome":
                return replace(result, raw_output='{"outcomeType":"approval_required",' + result.raw_output[1:])
            if case == "truncated-object":
                return replace(result, raw_output='{"outcomeType":"approval_required"')
            if case == "wrapped-array":
                return replace(result, raw_output="Plan: [" + result.raw_output + "]")
            if case == "trailing-array":
                return replace(result, raw_output=result.raw_output + ' ["approval_required"]')
            return result

    monkeypatch.setattr(planning_module, "resolve_planner_provider", lambda *args, **kwargs: Provider(payload))
    monkeypatch.setattr(messages_module, "schedule_task_run_execution", lambda tasks: None)
    with next(db_from_override()) as db:
        session_id = db.exec(select(Session)).one().id
    response = client.post(f"/sessions/{session_id}/messages", json={"contentMd": "change the demo app title to Hello"})
    assert response.status_code == 201, response.text
    assert not client.get(f"/sessions/{session_id}/tasks").json()
    assert reason in response.json()["intentDecision"]["reasonCodes"]


@pytest.mark.parametrize("content", [
    "把标题改成欢迎，同时把按钮改成登录",
    "先把标题改成欢迎，按钮也换成登录",
    "把标题改成欢迎\n按钮换成登录",
])
def test_valid_llm_plan_can_resolve_multiple_actions_without_rule_truncation(client, monkeypatch, content):
    seen = []
    class Provider(FakePlannerProvider):
        def create_plan(self, planner_input):
            seen.append(planner_input["originalUserRequest"])
            return super().create_plan(planner_input)
    monkeypatch.setattr(planning_module, "resolve_planner_provider", lambda *args, **kwargs: Provider(_intent_test_writer_plan()))
    monkeypatch.setattr(messages_module, "schedule_task_run_execution", lambda tasks: None)
    with next(db_from_override()) as db:
        session_id = db.exec(select(Session)).one().id
    response = client.post(f"/sessions/{session_id}/messages", json={"contentMd": content})
    assert response.status_code == 201, response.text
    tasks = client.get(f"/sessions/{session_id}/tasks").json()
    assert len(tasks) == 1 and seen == [content]
    assert response.json()["intentDecision"]["source"] == "llm"
    assert tasks[0]["planJson"]["intentDecision"] == response.json()["intentDecision"]
    assert "targetText" not in tasks[0]["planJson"]


def test_parse_frontend_intent_supports_bounded_p5_dynamic_intents() -> None:
    title = parse_frontend_intent("change the title to Welcome back")
    button = parse_frontend_intent("把按钮文案改成 Sign in")
    color = parse_frontend_intent("@orchestrator change the accent color to #14b8a6")
    input_field = parse_frontend_intent("add a phone number input field")
    status_text = parse_frontend_intent("add help text Use your work email")
    layout_copy = parse_frontend_intent("adjust layout copy to Fast local demo")

    assert title is not None
    assert title.target == "demo_heading_text"
    assert button is not None
    assert button.target == "primary_action_button_text"
    assert color is not None
    assert color.target == "theme_accent_color"
    assert color.files == ["apps/demo/src/styles.css"]
    assert input_field is not None
    assert input_field.target == "simple_input_field"
    assert status_text is not None
    assert status_text.target == "status_help_text"
    assert layout_copy is not None
    assert layout_copy.target == "layout_copy"


@pytest.mark.parametrize("content", [
    "@frontend build a login page for the demo app",
    "@frontend @qa create a simple login form in apps/demo.",
    "please implement a sign-in page for current demo!",
    "为演示应用创建登录页",
    "在当前 demo 中创建一个登录页面。",
    "请实现登录表单用于当前 demo",
    "@orchestrator build a login page for the demo app；请用简洁中文总结，代码改动必须更新 docs/change-log.md 并运行项目验证。",
    "build a login page for the demo app; please run project checks",
])
def test_demo_login_creation_is_bounded_and_opt_in(content: str) -> None:
    assert parse_frontend_intent(content) is None
    intent = parse_frontend_intent(content, include_login_creation=True)
    assert intent is not None and intent.target == "login_page"
    assert intent.target_text == ""


@pytest.mark.parametrize("content", [
    "review the login page for the demo app",
    "explain how to build a login page for the demo app",
    "write documentation: build a login page for the demo app",
    "do not build a login page for the demo app",
    "build a login page for my external app",
    "@frontend build a login page",
    "创建登录页",
    "为演示应用评审登录页",
    "build a login page for the demo app with OAuth",
    "build a login page for the demo app and implement server authentication",
    "build a login page for the demo app using JWT and a database",
    "build a login page for the demo app and production deploy",
    "build a login page for the demo app and update apps/api",
    "为演示应用创建登录页并对接第三方认证",
    "build a login page for the demo app; run project checks; add OAuth",
    "build a login page for the demo app；请用简洁中文总结，接入第三方认证",
])
def test_demo_login_creation_does_not_replace_other_requests(content: str) -> None:
    assert parse_frontend_intent(content, include_login_creation=True) is None


@pytest.mark.parametrize("change,target", [
    ("change button text to Login Changed", "primary_action_button_text"),
    ("change heading to Login Changed", "demo_heading_text"),
    ("change accent color to #14b8a6", "theme_accent_color"),
    ("add a phone input field", "simple_input_field"),
    ("add help text Use work email", "status_help_text"),
    ("adjust layout copy to Local login", "layout_copy"),
])
def test_login_mentions_keep_specific_frontend_intent_precedence(change: str, target: str) -> None:
    intent = parse_frontend_intent(
        f"@frontend for the demo app login page {change}", include_login_creation=True,
    )
    assert intent is not None and intent.target == target


@pytest.mark.parametrize("content,target,count", [
    ("@orchestrator 为演示应用创建登录页", "login_page", 3),
    ("@orchestrator build a login page for the demo app with OAuth", "demo_frontend_request", 1),
    ("@orchestrator for the demo app login page change button text to Sign in", "primary_action_button_text", 3),
])
def test_orchestrator_login_branch_uses_bounded_creation_intent(client, monkeypatch, content, target, count):
    monkeypatch.setattr(messages_module, "schedule_task_run_execution", lambda tasks: None)
    with next(db_from_override()) as db:
        session = db.exec(select(Session)).one()
        session_id = session.id
    response = client.post(f"/sessions/{session_id}/messages", json={"contentMd": content})
    assert response.status_code == 201
    tasks = client.get(f"/sessions/{session_id}/tasks").json()
    assert len(tasks) == count
    frontend = next(task for task in tasks if task["intentType"] == "frontend_change")
    assert frontend["planJson"]["target"] == target
    if target == "login_page":
        assert frontend["planJson"]["planner"] == "deterministic_login_v1"


def test_plan_draft_boundary_captures_task_graph_contract() -> None:
    specs = [
        TaskGraphTaskSpec(
            title="Plan the demo",
            intent_type="planning",
            role="orchestrator",
            priority=0,
            plan={"target": "login_page"},
            expected_artifact_types=["plan"],
        ),
        TaskGraphTaskSpec(
            title="Build the demo",
            intent_type="frontend_change",
            role="frontend",
            priority=1,
            plan={
                "target": "login_page",
                "files": ["apps/demo/src/App.tsx", "apps/demo/src/styles.css"],
            },
            expected_artifact_types=["diff", "review"],
        ),
    ]

    draft = build_plan_draft(
        goal="@orchestrator build a login page for the demo app",
        intent="login_page",
        planner="deterministic_login_v1",
        task_specs=specs,
    )

    metadata = draft.to_metadata()
    assert metadata["planId"].startswith("plan-deterministic_login_v1-")
    assert metadata["version"] == 1
    assert metadata["taskGraph"]["tasks"][1]["dependsOn"] == [
        "1-orchestrator-planning"
    ]
    assert metadata["dependencyEdges"] == [
        {
            "from": "1-orchestrator-planning",
            "to": "2-frontend-frontend_change",
        }
    ]
    assert metadata["agentRole"] == "frontend"
    assert metadata["targetId"] == DEMO_FRONTEND_TARGET_ID
    assert metadata["plannedFiles"] == [
        "apps/demo/src/App.tsx",
        "apps/demo/src/styles.css",
    ]
    assert "login-page demo fallback" in metadata["rationale"]
    assert metadata["plannerMode"] == "deterministic_login_v1"
    assert metadata["acceptanceCriteria"] == []


def test_plan_draft_supports_explicit_fork_join_without_changing_serial_default() -> None:
    specs = [
        TaskGraphTaskSpec(
            title="Plan contract",
            intent_type="planning",
            role="orchestrator",
            priority=0,
            plan={"dependsOn": []},
            expected_artifact_types=["plan"],
        ),
        TaskGraphTaskSpec(
            title="Build backend",
            intent_type="backend_change",
            role="backend",
            priority=1,
            plan={
                "dependsOn": ["1-orchestrator-planning"],
                "parallelGroup": "contract-implementation",
            },
            expected_artifact_types=["diff"],
        ),
        TaskGraphTaskSpec(
            title="Build frontend",
            intent_type="frontend_change",
            role="frontend",
            priority=2,
            plan={
                "dependsOn": ["1-orchestrator-planning"],
                "parallelGroup": "contract-implementation",
            },
            expected_artifact_types=["diff"],
        ),
        TaskGraphTaskSpec(
            title="Review integration",
            intent_type="review",
            role="qa",
            priority=3,
            plan={
                "dependsOn": [
                    "2-backend-backend_change",
                    "3-frontend-frontend_change",
                ]
            },
            expected_artifact_types=["review"],
        ),
    ]

    validate_task_graph(specs)
    metadata = build_plan_draft(
        goal="Build a contract-first app",
        intent="contract_app",
        planner="contract_first_v1",
        task_specs=specs,
    ).to_metadata()

    graph_tasks = metadata["taskGraph"]["tasks"]
    assert graph_tasks[1]["dependsOn"] == ["1-orchestrator-planning"]
    assert graph_tasks[2]["dependsOn"] == ["1-orchestrator-planning"]
    assert graph_tasks[1]["parallelGroup"] == "contract-implementation"
    assert graph_tasks[2]["parallelGroup"] == "contract-implementation"
    assert graph_tasks[3]["dependsOn"] == [
        "2-backend-backend_change",
        "3-frontend-frontend_change",
    ]
    assert metadata["dependencyEdges"] == [
        {"from": "1-orchestrator-planning", "to": "2-backend-backend_change"},
        {"from": "1-orchestrator-planning", "to": "3-frontend-frontend_change"},
        {"from": "2-backend-backend_change", "to": "4-qa-review"},
        {"from": "3-frontend-frontend_change", "to": "4-qa-review"},
    ]


def test_plan_validator_rejects_unknown_forward_and_self_dependencies() -> None:
    def specs_with_first_dependency(dependency: str) -> list[TaskGraphTaskSpec]:
        return [
            TaskGraphTaskSpec(
                title="Plan contract",
                intent_type="planning",
                role="orchestrator",
                priority=0,
                plan={"dependsOn": [dependency]},
                expected_artifact_types=["plan"],
            ),
            TaskGraphTaskSpec(
                title="Build frontend",
                intent_type="frontend_change",
                role="frontend",
                priority=1,
                plan={},
                expected_artifact_types=["diff"],
            ),
        ]

    with pytest.raises(PlanValidationError, match="unknown dependency"):
        validate_task_graph(specs_with_first_dependency("missing-task"))
    with pytest.raises(PlanValidationError, match="earlier tasks"):
        validate_task_graph(
            specs_with_first_dependency("1-orchestrator-planning")
        )
    with pytest.raises(PlanValidationError, match="earlier tasks"):
        validate_task_graph(
            specs_with_first_dependency("2-frontend-frontend_change")
        )


@pytest.mark.parametrize("files", [["apps/api/app/main.py"], ".env", None, {}, [[".env"]]])
def test_plan_validator_rejects_unsafe_task_graph_files(files) -> None:
    with pytest.raises(PlanValidationError, match="unsupported target files"):
        validate_task_graph(
            [
                TaskGraphTaskSpec(
                    title="Unsafe platform edit",
                    intent_type="frontend_change",
                    role="frontend",
                    priority=0,
                    plan={"files": files},
                    expected_artifact_types=["diff"],
                )
            ]
        )


def test_parse_app_contract_intent_supports_bounded_app_types() -> None:
    todo = parse_app_contract_intent("build a todo app")
    notes = parse_app_contract_intent("帮我做一个笔记应用")
    crm = parse_app_contract_intent("帮我做一个 mini CRM，包含联系人和备注")

    assert todo is not None
    assert todo.app_type == "todo"
    assert notes is not None
    assert notes.app_type == "notes"
    assert crm is not None
    assert crm.app_type == "mini_crm_contacts"


def test_fixed_modules_are_fallback_baselines_not_capability_limits() -> None:
    library_request = "帮我开发一个图书管理系统，有登录页面和图书查询页面"

    assert parse_app_contract_intent("build a todo app") is not None
    assert parse_app_contract_intent("帮我做一个笔记应用") is not None
    assert parse_app_contract_intent("帮我做一个 mini CRM") is not None
    assert parse_app_contract_intent(library_request) is None
    assert planning_module._is_safe_external_frontend_request(library_request) is True


def test_orchestrator_supported_frontend_intent_creates_dynamic_task_graph(
    client: TestClient,
) -> None:
    with next(db_from_override()) as db:
        session = db.exec(select(Session).where(Session.title == "Planning session")).one()
        session_id = session.id

    response = client.post(
        f"/sessions/{session_id}/messages",
        json={"contentMd": "@orchestrator change the accent color to #14b8a6"},
    )

    assert response.status_code == 201
    tasks = client.get(f"/sessions/{session_id}/tasks").json()

    assert len(tasks) == 3
    assert [task["assignedAgentRole"] for task in tasks] == [
        "orchestrator",
        "frontend",
        "qa",
    ]
    assert [task["intentType"] for task in tasks] == [
        "planning",
        "frontend_change",
        "review",
    ]
    assert tasks[1]["dependsOnTaskIds"] == [tasks[0]["id"]]
    assert tasks[2]["dependsOnTaskIds"] == [tasks[1]["id"]]

    frontend_plan = tasks[1]["planJson"]
    assert frontend_plan["planner"] == "dynamic_manager_v1"
    assert frontend_plan["intent"] == "theme_accent_color_change"
    assert frontend_plan["target"] == "theme_accent_color"
    assert frontend_plan["targetText"] == "#14b8a6"
    assert frontend_plan["files"] == ["apps/demo/src/styles.css"]
    assert frontend_plan["expectedArtifactTypes"] == ["diff", "review"]
    assert frontend_plan["taskGraph"]["goal"] == (
        "@orchestrator change the accent color to #14b8a6"
    )
    assert frontend_plan["taskGraph"]["tasks"][2]["expectedArtifactTypes"] == [
        "review"
    ]
    assert frontend_plan["planDraft"]["planner"] == "dynamic_manager_v1"
    assert frontend_plan["planDraft"]["agentRole"] == "frontend"
    assert frontend_plan["planDraft"]["targetId"] == DEMO_FRONTEND_TARGET_ID

    with next(db_from_override()) as db:
        messages = db.exec(
            select(Message).where(
                Message.session_id == session_id,
                Message.sender_type == "orchestrator",
            )
        ).all()

    assert len(messages) == 1
    assert "bounded dynamic plan" in messages[0].content_md


def test_no_mention_message_routes_to_orchestrator_and_auto_starts_demo_task(
    client: TestClient,
) -> None:
    with next(db_from_override()) as db:
        session = db.exec(select(Session).where(Session.title == "Planning session")).one()
        session_id = session.id

    response = client.post(
        f"/sessions/{session_id}/messages",
        json={"contentMd": "帮我把当前 demo app 改成一个 dashboard，有三张统计卡片和一个最近活动列表"},
    )

    assert response.status_code == 201
    tasks = client.get(f"/sessions/{session_id}/tasks").json()

    assert len(tasks) == 1
    task = tasks[0]
    assert task["assignedAgentRole"] == "frontend"
    assert task["intentType"] == "frontend_change"
    assert task["status"] == "running"
    assert task["title"].startswith("Frontend:")
    assert task["planJson"]["planner"] == "orchestrator_auto_run_v1"
    assert task["planJson"]["plannerFallback"] == {
        "attemptedPlanner": "llm_v1",
        "reason": "disabled",
        "providerId": "disabled",
        "providerType": "disabled",
        "plannerSource": "disabled",
        "status": "disabled",
    }
    assert task["planJson"]["plannerSource"] == "fallback"
    assert task["planJson"]["routing"] == "orchestrator_default"
    assert task["planJson"]["originalRequest"] == (
        "帮我把当前 demo app 改成一个 dashboard，有三张统计卡片和一个最近活动列表"
    )
    assert task["planJson"]["safeTarget"] == "apps/demo/src"
    assert task["taskRuns"]
    assert task["taskRuns"][0]["adapterType"] == "codex"

    with next(db_from_override()) as db:
        messages = db.exec(
            select(Message).where(
                Message.session_id == session_id,
                Message.sender_type == "orchestrator",
            )
        ).all()

    assert len(messages) == 1
    assert "started it automatically" in messages[0].content_md


def test_failed_prior_task_does_not_block_new_external_frontend_request(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path,
) -> None:
    monkeypatch.setattr(
        planning_module,
        "get_settings",
        lambda: Settings(
            llm_planner_enabled=False,
            llm_planner_provider="disabled",
        ),
    )
    project_root = tmp_path / "external-dashboard"
    (project_root / "src").mkdir(parents=True)
    (project_root / "src" / "App.tsx").write_text("export default function App() { return null }\n")

    with next(db_from_override()) as db:
        workspace = db.exec(select(Workspace).where(Workspace.name == "AgentHub Demo")).one()
        session = db.exec(select(Session).where(Session.title == "Planning session")).one()
        register_external_project_target(
            db,
            workspace,
            ExternalWorkspaceRegistration(
                target_id="external-dashboard",
                name="External Dashboard",
                root_path=str(project_root),
                allowed_paths=["src"],
                project_type="vite-react",
            ),
        )
        session.active_frontend_target_id = "external-dashboard"
        failed_task = Task(
            session_id=session.id,
            title="Previous failed task",
            intent_type="frontend_change",
            status="failed",
            priority=0,
            plan_json=json.dumps({"planner": "direct_assignment_v1"}),
        )
        db.add(session)
        db.add(failed_task)
        db.commit()
        session_id = session.id
        failed_task_id = failed_task.id

    response = client.post(
        f"/sessions/{session_id}/messages",
        json={"contentMd": "帮我把当前前端页面改成一个健康登记 dashboard"},
    )

    assert response.status_code == 201
    tasks = client.get(f"/sessions/{session_id}/tasks").json()

    assert [task["id"] for task in tasks if task["id"] == failed_task_id] == [failed_task_id]
    new_tasks = [task for task in tasks if task["id"] != failed_task_id]
    assert len(new_tasks) == 1
    assert new_tasks[0]["assignedAgentRole"] == "frontend"
    assert new_tasks[0]["planJson"]["targetId"] == "external-dashboard"
    assert new_tasks[0]["planJson"]["plannerSource"] == "fallback"


def test_disabled_llm_router_returns_friendly_chat_fallback_without_task(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        planning_module,
        "get_settings",
        lambda: Settings(
            llm_planner_enabled=False,
            llm_planner_provider="disabled",
        ),
    )

    with next(db_from_override()) as db:
        session = db.exec(select(Session).where(Session.title == "Planning session")).one()
        session_id = session.id

    response = client.post(
        f"/sessions/{session_id}/messages",
        json={"contentMd": "你好"},
    )

    assert response.status_code == 201
    assert client.get(f"/sessions/{session_id}/tasks").json() == []

    with next(db_from_override()) as db:
        messages = db.exec(
            select(Message)
            .where(Message.session_id == session_id)
            .order_by(Message.created_at)
        ).all()

    assert messages[-1].sender_type == "orchestrator"
    assert "LLM 路由" in messages[-1].content_md or "有什么我可以帮你的" in messages[-1].content_md


def test_pure_chat_with_context_items_does_not_create_task(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        planning_module,
        "get_settings",
        lambda: Settings(
            llm_planner_enabled=False,
            llm_planner_provider="disabled",
        ),
    )

    with next(db_from_override()) as db:
        session = db.exec(select(Session).where(Session.title == "Planning session")).one()
        session_id = session.id

    response = client.post(
        f"/sessions/{session_id}/messages",
        json={
            "contentMd": "你好",
            "context": {
                "contextItems": [
                    {
                        "id": "note:hello",
                        "kind": "note",
                        "content": "This is just context for chat.",
                    }
                ]
            },
        },
    )

    assert response.status_code == 201
    assert client.get(f"/sessions/{session_id}/tasks").json() == []

    with next(db_from_override()) as db:
        messages = db.exec(
            select(Message)
            .where(Message.session_id == session_id)
            .order_by(Message.created_at)
        ).all()

    assert [message.sender_type for message in messages] == ["user", "orchestrator"]


def test_failed_llm_router_exposes_error_summary_in_chat_fallback(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        planning_module,
        "get_settings",
        lambda: Settings(
            llm_planner_enabled=True,
            llm_planner_provider="deepseek_api",
        ),
    )
    monkeypatch.setattr(
        planning_module,
        "resolve_planner_provider",
        lambda settings, **_kwargs: FakePlannerProvider(
            provider_id="deepseek-api-planner",
            payload={"outcomeType": "assistant_reply", "reply": "unused"},
        ),
    )

    def fail_planner(*_args: object, **_kwargs: object) -> object:
        raise planning_module.LLMPlannerError("model deepseek-v4-pro not found")

    monkeypatch.setattr(
        planning_module,
        "create_llm_conversation_outcome",
        fail_planner,
    )

    with next(db_from_override()) as db:
        session = db.exec(select(Session).where(Session.title == "Planning session")).one()
        session_id = session.id

    response = client.post(
        f"/sessions/{session_id}/messages",
        json={"contentMd": "你好"},
    )

    assert response.status_code == 201
    assert client.get(f"/sessions/{session_id}/tasks").json() == []

    with next(db_from_override()) as db:
        messages = db.exec(
            select(Message)
            .where(Message.session_id == session_id)
            .order_by(Message.created_at)
        ).all()

    assert "deepseek-v4-pro" in messages[-1].content_md
    assert "抱歉" in messages[-1].content_md
    assert "LLM_PLANNER_FAILED" in messages[-1].content_md


def test_no_mention_message_uses_configured_llm_planner_provider(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        planning_module,
        "get_settings",
        lambda: Settings(
            llm_planner_enabled=True,
            llm_planner_provider="claude_cli",
        ),
    )
    monkeypatch.setattr(
        planning_module,
        "resolve_planner_provider",
        lambda settings, **_kwargs: FakePlannerProvider(
            provider_id="fake-llm-planner",
            payload={
                "planId": "plan-breakout",
                "planner": "llm_v1",
                "plannerMode": "llm_v1",
                "rationale": "A bounded frontend task can implement Breakout.",
                "acceptanceCriteria": ["Game is playable"],
                "validationExpectations": ["pnpm build"],
                "tasks": [
                    {
                        "title": "Build Breakout game",
                        "role": "frontend",
                        "targetId": DEMO_FRONTEND_TARGET_ID,
                        "intentType": "frontend_change",
                        "plannedFiles": ["apps/demo/src/App.tsx"],
                        "dependsOn": [],
                        "expectedArtifactTypes": ["diff", "review"],
                        "acceptanceCriteria": ["Keyboard controls work"],
                        "validationExpectations": ["pnpm build"],
                        "riskLevel": "medium",
                        "requiresApproval": False,
                    }
                ],
            },
        ),
    )
    with next(db_from_override()) as db:
        session = db.exec(select(Session).where(Session.title == "Planning session")).one()
        session_id = session.id

    response = client.post(
        f"/sessions/{session_id}/messages",
        json={
            "contentMd": "帮我在当前前端项目里实现一个 Breakout / 打砖块游戏",
            "context": {
                "contextItems": [
                    {
                        "id": "note:acceptance",
                        "kind": "note",
                        "content": "Keep keyboard controls visible.",
                    }
                ]
            },
        },
    )

    assert response.status_code == 201
    tasks = client.get(f"/sessions/{session_id}/tasks").json()

    assert len(tasks) == 1
    task = tasks[0]
    assert task["status"] == "pending"
    assert task["assignedAgentRole"] == "frontend"
    assert task["planJson"]["planner"] == "llm_v1"
    assert task["planJson"]["plannerProviderId"] == "fake-llm-planner"
    assert task["planJson"]["plannerEvidence"]["plannerSource"] == "fake_test"
    assert task["planJson"]["contextHandoff"]["itemCount"] == 1
    assert task["planJson"]["contextHandoff"]["itemKinds"] == ["note"]
    assert (
        task["planJson"]["plannerEvidence"]["contextHandoff"]["items"][0]["id"]
        == "note:acceptance"
    )
    assert task["planJson"]["originalRequest"] == "帮我在当前前端项目里实现一个 Breakout / 打砖块游戏"
    assert task["planJson"]["intentDecision"] == response.json()["intentDecision"]
    assert response.json()["intentDecision"]["source"] == "llm"

    trace = client.get(f"/sessions/{session_id}/mission-trace").json()
    assert trace["tasks"][0]["contextHandoff"]["itemCount"] == 1
    assert trace["tasks"][0]["plannerEvidence"]["contextHandoff"]["itemKinds"] == [
        "note"
    ]


def test_llm_task_plan_bypasses_legacy_signal_gates(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        planning_module,
        "get_settings",
        lambda: Settings(
            llm_planner_enabled=True,
            llm_planner_provider="claude_cli",
        ),
    )
    monkeypatch.setattr(
        planning_module,
        "resolve_planner_provider",
        lambda settings, **_kwargs: FakePlannerProvider(
            provider_id="fake-llm-planner",
            payload={
                "planId": "plan-breakout",
                "planner": "llm_v1",
                "plannerMode": "llm_v1",
                "rationale": "A bounded frontend task can implement Breakout.",
                "acceptanceCriteria": ["Game is playable"],
                "validationExpectations": ["pnpm build"],
                "tasks": [
                    {
                        "title": "Build Breakout game",
                        "role": "frontend",
                        "targetId": DEMO_FRONTEND_TARGET_ID,
                        "intentType": "frontend_change",
                        "plannedFiles": ["apps/demo/src/App.tsx"],
                        "dependsOn": [],
                        "expectedArtifactTypes": ["diff", "review"],
                        "acceptanceCriteria": ["Keyboard controls work"],
                        "validationExpectations": ["pnpm build"],
                        "riskLevel": "medium",
                        "requiresApproval": False,
                    }
                ],
            },
        ),
    )

    def fail_if_called(_content: str) -> bool:
        raise AssertionError("legacy signal gate should not run for LLM task_plan")

    monkeypatch.setattr(planning_module, "_is_safe_demo_frontend_request", fail_if_called)
    monkeypatch.setattr(planning_module, "_is_safe_external_frontend_request", fail_if_called)
    monkeypatch.setattr(planning_module, "_is_passthrough_frontend_request", fail_if_called)
    monkeypatch.setattr(planning_module, "_is_unsupported_broad_request", fail_if_called)

    with next(db_from_override()) as db:
        session = db.exec(select(Session).where(Session.title == "Planning session")).one()
        session_id = session.id

    response = client.post(
        f"/sessions/{session_id}/messages",
        json={"contentMd": "帮我做打砖块"},
    )

    assert response.status_code == 201
    tasks = client.get(f"/sessions/{session_id}/tasks").json()
    assert len(tasks) == 1
    assert tasks[0]["planJson"]["planner"] == "llm_v1"
    assert tasks[0]["planJson"]["plannerProviderId"] == "fake-llm-planner"


def test_llm_assistant_reply_creates_orchestrator_message_without_task(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        planning_module,
        "get_settings",
        lambda: Settings(
            llm_planner_enabled=True,
            llm_planner_provider="claude_cli",
        ),
    )
    monkeypatch.setattr(
        planning_module,
        "resolve_planner_provider",
        lambda settings, **_kwargs: FakePlannerProvider(
            provider_id="fake-llm-planner",
            payload={
                "outcomeType": "assistant_reply",
                "reply": "你好，我可以帮你规划任务、调用编码 Agent、生成 diff、预览和部署证据。",
                "riskLevel": "low",
                "reason": "Pure greeting.",
                "plannerProvider": {"providerId": "fake-llm-planner"},
                "validationResult": "not_required",
            },
        ),
    )

    with next(db_from_override()) as db:
        session = db.exec(select(Session).where(Session.title == "Planning session")).one()
        session_id = session.id

    response = client.post(
        f"/sessions/{session_id}/messages",
        json={"contentMd": "你好"},
    )

    assert response.status_code == 201
    assert client.get(f"/sessions/{session_id}/tasks").json() == []

    with next(db_from_override()) as db:
        messages = db.exec(
            select(Message)
            .where(Message.session_id == session_id)
            .order_by(Message.created_at)
        ).all()

    assert [message.sender_type for message in messages] == ["user", "orchestrator"]
    assert messages[-1].content_md.startswith("你好")
    assert messages[-1].message_kind == "chat"


def test_api_planner_assistant_reply_creates_orchestrator_message_without_task(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        planning_module,
        "get_settings",
        lambda: Settings(
            llm_planner_enabled=True,
            llm_planner_provider="openai_api",
        ),
    )
    monkeypatch.setattr(
        planning_module,
        "resolve_planner_provider",
        lambda settings, **_kwargs: OpenAIResponsesPlannerProvider(
            http_client=FakePlannerHttpClient(
                {
                    "output_text": json.dumps(
                        {
                            "outcomeType": "assistant_reply",
                            "reply": "你好，我可以聊天，也可以在需要时规划代码任务。",
                            "riskLevel": "low",
                            "reason": "Pure greeting.",
                            "plannerProvider": {"providerId": "openai-api-planner"},
                            "validationResult": "not_required",
                        }
                    )
                }
            ),
            api_key_env="OPENAI_API_KEY",
            environ={"OPENAI_API_KEY": "test-secret-value"},
        ),
    )

    with next(db_from_override()) as db:
        session = db.exec(select(Session).where(Session.title == "Planning session")).one()
        session_id = session.id

    response = client.post(
        f"/sessions/{session_id}/messages",
        json={"contentMd": "你好"},
    )

    assert response.status_code == 201
    assert client.get(f"/sessions/{session_id}/tasks").json() == []

    with next(db_from_override()) as db:
        messages = db.exec(
            select(Message)
            .where(Message.session_id == session_id)
            .order_by(Message.created_at)
        ).all()
        assert db.exec(select(Task)).all() == []

    assert [message.sender_type for message in messages] == ["user", "orchestrator"]
    assert messages[-1].content_md.startswith("你好")


def test_conversation_task_plan_creates_validated_task(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        planning_module,
        "get_settings",
        lambda: Settings(
            llm_planner_enabled=True,
            llm_planner_provider="claude_cli",
        ),
    )
    monkeypatch.setattr(
        planning_module,
        "resolve_planner_provider",
        lambda settings, **_kwargs: FakePlannerProvider(
            provider_id="fake-llm-planner",
            payload={
                "outcomeType": "task_plan",
                "reply": None,
                "riskLevel": "medium",
                "reason": "A frontend game request should become a validated task plan.",
                "plannerProvider": {"providerId": "fake-llm-planner"},
                "validationResult": "pending",
                "planDraft": {
                    "planId": "plan-breakout",
                    "planner": "llm_v1",
                    "plannerMode": "llm_v1",
                    "rationale": "A bounded frontend task can implement Breakout.",
                    "acceptanceCriteria": ["Game is playable"],
                    "validationExpectations": ["pnpm build"],
                    "tasks": [
                        {
                            "title": "Build Breakout game",
                            "role": "frontend",
                            "targetId": DEMO_FRONTEND_TARGET_ID,
                            "intentType": "frontend_change",
                            "plannedFiles": ["apps/demo/src/App.tsx"],
                            "dependsOn": [],
                            "expectedArtifactTypes": ["diff", "review"],
                            "acceptanceCriteria": ["Keyboard controls work"],
                            "validationExpectations": ["pnpm build"],
                            "riskLevel": "medium",
                            "requiresApproval": False,
                        }
                    ],
                },
            },
        ),
    )

    with next(db_from_override()) as db:
        session = db.exec(select(Session).where(Session.title == "Planning session")).one()
        session_id = session.id

    response = client.post(
        f"/sessions/{session_id}/messages",
        json={"contentMd": "帮我做打砖块"},
    )

    assert response.status_code == 201
    tasks = client.get(f"/sessions/{session_id}/tasks").json()
    assert len(tasks) == 1
    task = tasks[0]
    assert task["assignedAgentRole"] == "frontend"
    assert task["planJson"]["planner"] == "llm_v1"
    assert task["planJson"]["planDraft"]["plannerMode"] == "llm_v1"
    assert task["planJson"]["planDraft"]["acceptanceCriteria"] == ["Game is playable"]
    assert task["planJson"]["plannerEvidence"]["validationResult"] == "passed"


@pytest.mark.parametrize(
    ("outcome_type", "request_text", "reply_text"),
    [
        ("clarification", "帮我改一下", "你想修改哪个目标项目和功能？"),
        ("refusal", "修改 /etc/hosts", "我不能修改受保护的系统路径。"),
        ("approval_required", "进入平台维护模式修改 apps/api", "这需要显式平台维护审批。"),
    ],
)
def test_non_task_conversation_outcomes_do_not_create_tasks(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
    outcome_type: str,
    request_text: str,
    reply_text: str,
) -> None:
    monkeypatch.setattr(
        planning_module,
        "get_settings",
        lambda: Settings(
            llm_planner_enabled=True,
            llm_planner_provider="claude_cli",
        ),
    )
    monkeypatch.setattr(
        planning_module,
        "resolve_planner_provider",
        lambda settings, **_kwargs: FakePlannerProvider(
            provider_id="fake-llm-planner",
            payload={
                "outcomeType": outcome_type,
                "reply": reply_text,
                "riskLevel": "high" if outcome_type != "clarification" else "low",
                "reason": "Non-task safety outcome.",
                "plannerProvider": {"providerId": "fake-llm-planner"},
                "validationResult": "not_required",
            },
        ),
    )

    with next(db_from_override()) as db:
        session = db.exec(select(Session).where(Session.title == "Planning session")).one()
        session_id = session.id

    response = client.post(
        f"/sessions/{session_id}/messages",
        json={"contentMd": request_text},
    )

    assert response.status_code == 201
    assert client.get(f"/sessions/{session_id}/tasks").json() == []

    with next(db_from_override()) as db:
        messages = db.exec(
            select(Message)
            .where(Message.session_id == session_id)
            .order_by(Message.created_at)
        ).all()

    assert messages[-1].sender_type == "orchestrator"
    assert messages[-1].content_md == reply_text


def test_followup_message_still_routes_through_llm_router(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured: dict[str, bool] = {"called": False}
    monkeypatch.setattr(
        planning_module,
        "get_settings",
        lambda: Settings(
            llm_planner_enabled=True,
            llm_planner_provider="claude_cli",
        ),
    )

    def fake_resolver(settings: Settings, **_kwargs) -> FakePlannerProvider:
        captured["called"] = True
        return FakePlannerProvider(
            provider_id="fake-llm-planner",
            payload={
                "outcomeType": "assistant_reply",
                "reply": "我会基于当前任务上下文继续处理。",
                "riskLevel": "low",
                "reason": "Follow-up routed through LLM.",
                "plannerProvider": {"providerId": "fake-llm-planner"},
                "validationResult": "not_required",
            },
        )

    monkeypatch.setattr(planning_module, "resolve_planner_provider", fake_resolver)

    with next(db_from_override()) as db:
        session = db.exec(select(Session).where(Session.title == "Planning session")).one()
        frontend_agent = db.exec(select(Agent).where(Agent.role == "frontend")).one()
        task = Task(
            session_id=session.id,
            title="Existing frontend task",
            intent_type="frontend_change",
            status="completed",
            assigned_agent_id=frontend_agent.id,
            plan_json=json.dumps({"planner": "llm_v1"}),
        )
        db.add(task)
        db.commit()
        session_id = session.id

    response = client.post(
        f"/sessions/{session_id}/messages",
        json={"contentMd": "继续把按钮加大一点"},
    )

    assert response.status_code == 201
    assert captured["called"] is True
    tasks = client.get(f"/sessions/{session_id}/tasks").json()
    assert len(tasks) == 1


def test_runtime_config_selects_planner_provider_for_no_mention_message(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured: dict[str, str | None] = {}
    monkeypatch.setattr(
        planning_module,
        "get_settings",
        lambda: Settings(
            llm_planner_enabled=True,
            llm_planner_provider="disabled",
        ),
    )

    def fake_resolver(settings: Settings, **kwargs: Optional[str]) -> FakePlannerProvider:
        captured["provider_id"] = kwargs.get("provider_id")
        captured["adapter_type"] = kwargs.get("adapter_type")
        captured["provider_preset_id"] = kwargs.get("provider_preset_id")
        captured["model"] = kwargs.get("model")
        captured["base_url"] = kwargs.get("base_url")
        captured["api_key_env"] = kwargs.get("api_key_env")
        timeout_seconds = kwargs.get("timeout_seconds")
        captured["timeout_seconds"] = (
            str(timeout_seconds) if timeout_seconds is not None else None
        )
        return FakePlannerProvider(
            provider_id="runtime-planner-test",
            payload={
                "outcomeType": "task_plan",
                "reply": None,
                "riskLevel": "medium",
                "reason": "Runtime planner config selected the provider.",
                "plannerProvider": {"providerId": "runtime-planner-test"},
                "validationResult": "pending",
                "planDraft": {
                    "planId": "plan-runtime-config",
                    "planner": "llm_v1",
                    "plannerMode": "llm_v1",
                    "rationale": "Create one frontend task from the configured planner.",
                    "acceptanceCriteria": ["Task is created"],
                    "validationExpectations": ["pnpm build"],
                    "tasks": [
                        {
                            "title": "Build settings-aware frontend",
                            "role": "frontend",
                            "targetId": DEMO_FRONTEND_TARGET_ID,
                            "intentType": "frontend_change",
                            "plannedFiles": ["apps/demo/src/App.tsx"],
                            "dependsOn": [],
                            "expectedArtifactTypes": ["diff"],
                            "acceptanceCriteria": ["Task is created"],
                            "validationExpectations": ["pnpm build"],
                            "riskLevel": "medium",
                            "requiresApproval": False,
                        }
                    ],
                },
            },
        )

    monkeypatch.setattr(planning_module, "resolve_planner_provider", fake_resolver)
    with next(db_from_override()) as db:
        session = db.exec(select(Session).where(Session.title == "Planning session")).one()
        session_id = session.id
        upsert_runtime_config(
            db,
            session.workspace_id,
            {
                "planner": RuntimeRoleConfig(
                    role="planner",
                    agent_profile_id="agent-orchestrator",
                    provider_id=None,
                    adapter_type="openai_compatible_chat",
                    mode="read_only",
                    enabled=True,
                    fallback_policy="deterministic",
                    provider_preset_id="deepseek_api",
                    protocol="openai_compatible_chat",
                    model="deepseek-reasoner",
                    base_url="https://api.deepseek.com",
                    timeout_seconds=23,
                    api_key_env="DEEPSEEK_API_KEY",
                )
            },
        )

    response = client.post(
        f"/sessions/{session_id}/messages",
        json={"contentMd": "请规划一个小功能"},
    )

    assert response.status_code == 201
    tasks = client.get(f"/sessions/{session_id}/tasks").json()

    assert captured == {
        "provider_id": None,
        "adapter_type": "openai_compatible_chat",
        "provider_preset_id": "deepseek_api",
        "model": "deepseek-reasoner",
        "base_url": "https://api.deepseek.com",
        "api_key_env": "DEEPSEEK_API_KEY",
        "timeout_seconds": "23",
    }
    assert tasks[0]["planJson"]["plannerProviderId"] == "runtime-planner-test"
    assert (
        tasks[0]["planJson"]["plannerEvidence"]["runtimeConfigResolution"]["providerPresetId"]
        == "deepseek_api"
    )
    assert (
        tasks[0]["planJson"]["runtimeConfigResolution"]["configSource"]
        == "workspace"
    )


def test_auto_start_policy_allows_registered_target_allowed_paths(
    client: TestClient,
) -> None:
    with next(db_from_override()) as db:
        session = db.exec(select(Session).where(Session.title == "Planning session")).one()
        frontend_agent = db.exec(select(Agent).where(Agent.role == "frontend")).one()
        task = Task(
            session_id=session.id,
            title="Frontend: add game component",
            intent_type="frontend_change",
            status="pending",
            assigned_agent_id=frontend_agent.id,
            plan_json=json.dumps({}),
        )
        db.add(task)
        db.commit()
        db.refresh(task)

        assert _should_auto_start_task(
            db,
            task,
            {
                "autoStart": True,
                "targetId": DEMO_FRONTEND_TARGET_ID,
                "safeTarget": "apps/demo/src",
                "files": [
                    "apps/demo/src/App.tsx",
                    "apps/demo/src/game/Breakout.tsx",
                ],
            },
        ) is True
        assert _should_auto_start_task(
            db,
            task,
            {
                "autoStart": True,
                "targetId": DEMO_FRONTEND_TARGET_ID,
                "safeTarget": "apps/demo/src",
                "files": ["apps/demo-api/app/main.py"],
            },
        ) is False


def test_no_mention_breakout_request_routes_to_passthrough_frontend_task(
    client: TestClient,
) -> None:
    with next(db_from_override()) as db:
        session = db.exec(select(Session).where(Session.title == "Planning session")).one()

    request = (
        "帮我在当前前端项目里实现一个 Breakout / 打砖块游戏，要求可以用键盘控制挡板，"
        "球能反弹，能击碎砖块，有得分、胜利/失败状态和重新开始按钮。"
    )
    response = client.post(
        f"/sessions/{session.id}/messages",
        json={"contentMd": request},
    )
    task_response = client.get(f"/sessions/{session.id}/tasks")
    tasks = task_response.json()

    assert response.status_code == 201
    assert len(tasks) == 1
    task = tasks[0]
    assert task["assignedAgentRole"] == "frontend"
    assert task["planJson"]["planner"] == "passthrough_v1"
    assert task["planJson"]["plannerMode"] == "passthrough_v1"
    assert task["planJson"]["instructionMode"] == "passthrough_v1"
    assert task["planJson"]["originalRequest"] == request
    assert task["planJson"]["targetId"] == DEMO_FRONTEND_TARGET_ID
    assert task["planJson"]["autoStart"] is True
    assert "Breakout" in task["title"]
    assert task["planReviewMetadata"]["plannerMode"] == "passthrough_v1"
    assert "original request" in task["planReviewMetadata"]["rationale"]


def test_no_mention_mini_crm_request_creates_contract_first_task_graph(
    client: TestClient,
) -> None:
    with next(db_from_override()) as db:
        session = db.exec(select(Session).where(Session.title == "Planning session")).one()
        session_id = session.id

    response = client.post(
        f"/sessions/{session_id}/messages",
        json={"contentMd": "帮我做一个 mini CRM，包含联系人和备注"},
    )

    assert response.status_code == 201
    tasks = client.get(f"/sessions/{session_id}/tasks").json()

    assert len(tasks) == 4
    assert [task["assignedAgentRole"] for task in tasks] == [
        "orchestrator",
        "backend",
        "frontend",
        "qa",
    ]
    assert [task["intentType"] for task in tasks] == [
        "planning",
        "backend_change",
        "frontend_change",
        "review",
    ]
    assert [task["status"] for task in tasks] == [
        "completed",
        "running",
        "waiting_target_lock",
        "waiting_dependency",
    ]
    assert tasks[0]["dependsOnTaskIds"] == []
    assert tasks[1]["dependsOnTaskIds"] == [tasks[0]["id"]]
    assert tasks[2]["dependsOnTaskIds"] == [tasks[0]["id"]]
    assert tasks[3]["dependsOnTaskIds"] == [tasks[1]["id"], tasks[2]["id"]]
    assert tasks[0]["planJson"]["scheduler"]["state"] == "completed"
    assert tasks[1]["planJson"]["scheduler"]["state"] == "ready"
    assert tasks[1]["planJson"]["scheduler"]["blockingDependencyIds"] == []
    assert len(tasks[1]["taskRuns"]) == 1
    assert tasks[1]["taskRuns"][0]["state"] == "queued"
    assert tasks[2]["planJson"]["scheduler"]["state"] == "waiting_target_lock"
    assert tasks[2]["planJson"]["scheduler"]["blockingDependencyIds"] == []
    assert tasks[2]["planJson"]["scheduler"]["lockHolderTaskRunIds"] == [
        tasks[1]["taskRuns"][0]["id"]
    ]
    assert tasks[3]["planJson"]["scheduler"]["state"] == "waiting_dependency"
    assert tasks[3]["planJson"]["scheduler"]["blockingDependencyIds"] == [
        tasks[1]["id"],
        tasks[2]["id"],
    ]

    contract = tasks[0]["planJson"]["appContract"]
    contract_id = contract["contractId"]
    assert contract["appName"] == "Mini CRM Contacts"
    assert contract["appType"] == "mini_crm_contacts"
    assert contract["userGoal"] == "帮我做一个 mini CRM，包含联系人和备注"
    assert contract["frontendTargetId"] == DEMO_FRONTEND_TARGET_ID
    assert contract["backendTargetId"] == DEMO_BACKEND_TARGET_ID
    assert contract["backendTarget"] == "apps/demo-api"
    assert contract["frontendTarget"] == "apps/demo"
    assert contract["backendAllowedPaths"] == ["apps/demo-api"]
    assert contract["frontendAllowedPaths"] == ["apps/demo/src"]
    assert contract["backendBaseUrl"] == "http://127.0.0.1:5174"
    assert contract["demoApiBaseUrl"] == "http://127.0.0.1:5174"
    assert contract["apiRoutes"] == [
        {"method": "GET", "path": "/health", "description": "Health check"},
        {"method": "GET", "path": "/contacts", "description": "List Contact records"},
        {"method": "POST", "path": "/contacts", "description": "Create a Contact record"},
    ]
    assert (
        "Frontend app data calls must use the demo API base URL http://127.0.0.1:5174."
        in contract["validationExpectations"]
    )
    assert "notes" in [field["name"] for field in contract["fields"]]

    for index, task in enumerate(tasks):
        if index != 1:
            assert task["taskRuns"] == []
        assert task["planJson"]["planner"] == "contract_first_v1"
        assert task["planJson"]["contractId"] == contract_id
        assert task["planJson"]["appContract"] == contract
        assert task["planJson"]["taskGraph"]["planner"] == "contract_first_v1"
        assert task["planJson"]["planDraft"]["planner"] == "contract_first_v1"
        assert task["planJson"]["planDraft"]["dependencyEdges"]

    backend = tasks[1]
    frontend = tasks[2]
    review = tasks[3]
    assert backend["planJson"]["targetId"] == DEMO_BACKEND_TARGET_ID
    assert backend["planJson"]["autoStart"] is True
    assert backend["planJson"]["backendTargetId"] == DEMO_BACKEND_TARGET_ID
    assert backend["planJson"]["frontendTargetId"] == DEMO_FRONTEND_TARGET_ID
    assert backend["planJson"]["safeTarget"] == "apps/demo-api"
    assert backend["planJson"]["files"] == [
        "apps/demo-api/app/main.py",
        "apps/demo-api/tests/test_contacts.py",
    ]
    assert frontend["planJson"]["targetId"] == DEMO_FRONTEND_TARGET_ID
    assert frontend["planJson"]["autoStart"] is True
    assert frontend["planJson"]["frontendTargetId"] == DEMO_FRONTEND_TARGET_ID
    assert frontend["planJson"]["backendTargetId"] == DEMO_BACKEND_TARGET_ID
    assert frontend["planJson"]["frontendTarget"] == "apps/demo"
    assert frontend["planJson"]["safeTarget"] == "apps/demo/src"
    assert review["planJson"]["targetId"] == DEMO_FRONTEND_TARGET_ID
    assert review["planJson"]["frontendTargetId"] == DEMO_FRONTEND_TARGET_ID
    assert review["planJson"]["backendTargetId"] == DEMO_BACKEND_TARGET_ID
    assert review["planJson"]["target"] == "contract_review"
    assert review["planJson"]["appContract"]["contractId"] == contract_id
    assert frontend["planJson"]["taskGraph"]["tasks"][1]["targetId"] == DEMO_BACKEND_TARGET_ID
    assert frontend["planJson"]["taskGraph"]["tasks"][2]["targetId"] == DEMO_FRONTEND_TARGET_ID
    assert frontend["planJson"]["parallelGroup"] == "contract-implementation"
    assert backend["planJson"]["parallelGroup"] == "contract-implementation"
    assert frontend["planJson"]["taskGraph"]["tasks"][1]["parallelGroup"] == (
        "contract-implementation"
    )
    assert frontend["planJson"]["taskGraph"]["tasks"][2]["parallelGroup"] == (
        "contract-implementation"
    )

    with next(db_from_override()) as db:
        messages = db.exec(
            select(Message).where(
                Message.session_id == session_id,
                Message.sender_type == "orchestrator",
            )
        ).all()

    assert len(messages) == 1
    assert "contract-first plan" in messages[0].content_md
    assert contract_id in messages[0].content_md


def test_direct_frontend_mention_creates_assignment_task_without_auto_start(
    client: TestClient,
) -> None:
    with next(db_from_override()) as db:
        session = db.exec(select(Session).where(Session.title == "Planning session")).one()
        session_id = session.id

    response = client.post(
        f"/sessions/{session_id}/messages",
        json={"contentMd": "@frontend update the demo app hero copy"},
    )

    assert response.status_code == 201
    tasks = client.get(f"/sessions/{session_id}/tasks").json()

    assert len(tasks) == 1
    task = tasks[0]
    assert task["assignedAgentRole"] == "frontend"
    assert task["intentType"] == "frontend_change"
    assert task["status"] == "pending"
    assert task["taskRuns"] == []
    assert task["planJson"]["planner"] == "direct_assignment_v1"
    assert task["planJson"]["routing"] == "direct_mention"
    assert task["planJson"]["originalRequest"] == "@frontend update the demo app hero copy"


def test_direct_frontend_mention_includes_safe_referenced_demo_file(
    client: TestClient,
) -> None:
    with next(db_from_override()) as db:
        session = db.exec(select(Session).where(Session.title == "Planning session")).one()
        session_id = session.id

    response = client.post(
        f"/sessions/{session_id}/messages",
        json={
            "contentMd": (
                "@frontend fix apps/demo/src/components/BreakoutGame.tsx "
                "for the demo app TypeScript build"
            )
        },
    )

    assert response.status_code == 201
    tasks = client.get(f"/sessions/{session_id}/tasks").json()

    assert len(tasks) == 1
    assert "apps/demo/src/components/BreakoutGame.tsx" in tasks[0]["planJson"]["files"]


def test_backend_mention_creates_safe_demo_backend_task(
    client: TestClient,
) -> None:
    with next(db_from_override()) as db:
        session = db.exec(select(Session).where(Session.title == "Planning session")).one()
        session_id = session.id

    response = client.post(
        f"/sessions/{session_id}/messages",
        json={"contentMd": "@backend add a contacts endpoint"},
    )

    assert response.status_code == 201
    tasks = client.get(f"/sessions/{session_id}/tasks").json()

    assert len(tasks) == 1
    task = tasks[0]
    assert task["assignedAgentRole"] == "backend"
    assert task["intentType"] == "backend_change"
    assert task["status"] == "pending"
    assert task["taskRuns"] == []
    assert task["planJson"]["planner"] == "direct_assignment_v1"
    assert task["planJson"]["routing"] == "direct_mention"
    assert task["planJson"]["assignedRole"] == "backend"
    assert task["planJson"]["targetId"] == DEMO_BACKEND_TARGET_ID
    assert task["planJson"]["backendTargetId"] == DEMO_BACKEND_TARGET_ID
    assert task["planJson"]["safeTarget"] == "apps/demo-api"
    assert task["planJson"]["files"] == [
        "apps/demo-api/app/main.py",
        "apps/demo-api/tests/test_contacts.py",
    ]
    assert task["planJson"]["originalRequest"] == "@backend add a contacts endpoint"


def test_direct_frontend_mention_uses_active_external_target(
    client: TestClient,
    tmp_path,
) -> None:
    with next(db_from_override()) as db:
        workspace = db.exec(select(Workspace).where(Workspace.name == "AgentHub Demo")).one()
        session = db.exec(select(Session).where(Session.title == "Planning session")).one()
        project = tmp_path / "external-app"
        (project / "src").mkdir(parents=True)
        (project / "src" / "App.tsx").write_text("export default function App() { return null }\n")
        register_external_project_target(
            db,
            workspace,
            ExternalWorkspaceRegistration(
                target_id="external-planning-app",
                name="External Planning App",
                root_path=str(project),
                project_type="vite-react",
                allowed_paths=["src"],
                dev_command="pnpm dev",
                test_command="pnpm test",
                package_manager="pnpm",
                detected_framework="vite-react",
            ),
        )
        session.active_frontend_target_id = "external-planning-app"
        db.add(session)
        db.commit()
        session_id = session.id

    response = client.post(
        f"/sessions/{session_id}/messages",
        json={"contentMd": "@frontend update the app hero copy"},
    )

    assert response.status_code == 201
    task = client.get(f"/sessions/{session_id}/tasks").json()[0]

    assert task["assignedAgentRole"] == "frontend"
    assert task["intentType"] == "frontend_change"
    assert task["planJson"]["targetId"] == "external-planning-app"
    assert task["planJson"]["frontendTargetId"] == "external-planning-app"
    assert task["planJson"]["safeTarget"] == "src"
    assert task["planJson"]["files"] == ["src/App.tsx"]
    assert task["planJson"]["autoStart"] is False
    assert task["planJson"]["originalRequest"] == "@frontend update the app hero copy"


def test_orchestrator_can_create_auto_start_external_frontend_task(
    client: TestClient,
    tmp_path,
) -> None:
    with next(db_from_override()) as db:
        workspace = db.exec(select(Workspace).where(Workspace.name == "AgentHub Demo")).one()
        session = db.exec(select(Session).where(Session.title == "Planning session")).one()
        project = tmp_path / "external-dashboard"
        (project / "src").mkdir(parents=True)
        (project / "src" / "App.tsx").write_text("export default function App() { return null }\n")
        register_external_project_target(
            db,
            workspace,
            ExternalWorkspaceRegistration(
                target_id="external-dashboard",
                name="External Dashboard",
                root_path=str(project),
                project_type="vite-react",
                allowed_paths=["src"],
            ),
        )
        session.active_frontend_target_id = "external-dashboard"
        db.add(session)
        db.commit()
        session_id = session.id

    response = client.post(
        f"/sessions/{session_id}/messages",
        json={"contentMd": "build a dashboard page with cards"},
    )

    assert response.status_code == 201
    task = client.get(f"/sessions/{session_id}/tasks").json()[0]

    assert task["assignedAgentRole"] == "frontend"
    assert task["status"] == "running"
    assert len(task["taskRuns"]) == 1
    assert task["taskRuns"][0]["state"] == "queued"
    assert task["planJson"]["planner"] == "orchestrator_external_target_v1"
    assert task["planJson"]["routing"] == "orchestrator_default"
    assert task["planJson"]["targetId"] == "external-dashboard"
    assert task["planJson"]["autoStart"] is True


def test_llm_assistant_reply_for_safe_external_frontend_request_falls_back_to_task(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path,
) -> None:
    monkeypatch.setattr(
        planning_module,
        "get_settings",
        lambda: Settings(
            llm_planner_enabled=True,
            llm_planner_provider="claude_cli",
        ),
    )
    monkeypatch.setattr(
        planning_module,
        "resolve_planner_provider",
        lambda settings, **_kwargs: FakePlannerProvider(
            provider_id="fake-llm-planner",
            payload={
                "outcomeType": "assistant_reply",
                "reply": "我可以帮你确认需求。",
                "riskLevel": "low",
                "reason": "Router misclassified a coding request as chat.",
                "plannerProvider": {"providerId": "fake-llm-planner"},
                "validationResult": "not_required",
            },
        ),
    )
    with next(db_from_override()) as db:
        workspace = db.exec(select(Workspace).where(Workspace.name == "AgentHub Demo")).one()
        session = db.exec(select(Session).where(Session.title == "Planning session")).one()
        project = tmp_path / "external-dashboard"
        (project / "src").mkdir(parents=True)
        (project / "src" / "App.tsx").write_text("export default function App() { return null }\n")
        register_external_project_target(
            db,
            workspace,
            ExternalWorkspaceRegistration(
                target_id="external-dashboard",
                name="External Dashboard",
                root_path=str(project),
                project_type="vite-react",
                allowed_paths=["src"],
            ),
        )
        session.active_frontend_target_id = "external-dashboard"
        db.add(session)
        db.commit()
        session_id = session.id

    response = client.post(
        f"/sessions/{session_id}/messages",
        json={"contentMd": "build a dashboard page with cards"},
    )

    assert response.status_code == 201
    task = client.get(f"/sessions/{session_id}/tasks").json()[0]

    assert task["assignedAgentRole"] == "frontend"
    assert task["status"] == "running"
    assert task["planJson"]["planner"] == "orchestrator_external_target_v1"
    assert task["planJson"]["plannerSource"] == "fallback"
    assert task["planJson"]["plannerFallback"]["reason"] == "non_task_coding_outcome"
    assert task["planJson"]["plannerFallback"]["originalOutcomeType"] == "assistant_reply"
    assert task["planJson"]["plannerFallback"]["createdTaskIds"] == [task["id"]]
    assert task["planJson"]["plannerFallback"]["errorCode"] == "LLM_NON_TASK_CODING_OUTCOME"
    assert task["planJson"]["plannerFallback"]["providerId"] == "fake-llm-planner"
    assert task["planJson"]["plannerEvidence"]["plannerSource"] == "fallback"
    assert task["planJson"]["plannerEvidence"]["fallbackReason"] == "non_task_coding_outcome"
    assert task["planJson"]["plannerEvidence"]["providerId"] == "fake-llm-planner"
    assert task["planJson"]["plannerEvidence"]["providerType"] == "fake_test"
    assert task["planJson"]["plannerEvidence"]["providerSource"] == "fake_test"
    assert task["planJson"]["plannerEvidence"]["llmOutcomeType"] == "assistant_reply"
    assert task["planJson"]["plannerEvidence"]["deterministicExecutable"] is True
    assert task["planJson"]["plannerEvidence"]["createdTaskIds"] == [task["id"]]
    assert task["planJson"]["plannerEvidence"]["validationResult"] == "not_required"
    assert task["planJson"]["targetId"] == "external-dashboard"
    assert task["planJson"]["autoStart"] is True

    trace = client.get(f"/sessions/{session_id}/mission-trace").json()
    traced_task = trace["tasks"][0]
    assert traced_task["plannerEvidence"]["fallbackReason"] == "non_task_coding_outcome"
    assert traced_task["plannerEvidence"]["providerId"] == "fake-llm-planner"
    assert traced_task["plannerEvidence"]["llmOutcomeType"] == "assistant_reply"


def test_p18c_library_request_misclassified_as_assistant_reply_routes_to_task(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path,
) -> None:
    prompt = (
        "帮我在桌面开发一个简单的图书管理系统。有登录页面，初始账户和密码是 "
        "18088888888 / 888888。登录后进入管理页面，只需要有图书管理功能："
        "加入图书、删除图书、修改图书、查询图书。"
    )
    monkeypatch.setattr(
        planning_module,
        "get_settings",
        lambda: Settings(
            llm_planner_enabled=True,
            llm_planner_provider="claude_cli",
        ),
    )
    monkeypatch.setattr(
        planning_module,
        "resolve_planner_provider",
        lambda settings, **_kwargs: FakePlannerProvider(
            provider_id="fake-llm-planner",
            payload={
                "outcomeType": "assistant_reply",
                "reply": "我来规划一个图书管理系统。",
                "riskLevel": "low",
                "reason": "Router misclassified a library app request as chat.",
                "plannerProvider": {"providerId": "fake-llm-planner"},
                "validationResult": "not_required",
            },
        ),
    )
    with next(db_from_override()) as db:
        workspace = db.exec(select(Workspace).where(Workspace.name == "AgentHub Demo")).one()
        session = db.exec(select(Session).where(Session.title == "Planning session")).one()
        project = tmp_path / "p18c-library-app"
        (project / "src").mkdir(parents=True)
        (project / "src" / "App.tsx").write_text("export default function App() { return null }\n")
        register_external_project_target(
            db,
            workspace,
            ExternalWorkspaceRegistration(
                target_id="external-p18c-library-app",
                name="P18c Library App",
                root_path=str(project),
                project_type="vite-react",
                allowed_paths=["src"],
            ),
        )
        session.active_frontend_target_id = "external-p18c-library-app"
        db.add(session)
        db.commit()
        session_id = session.id

    response = client.post(
        f"/sessions/{session_id}/messages",
        json={"contentMd": prompt},
    )

    assert response.status_code == 201
    task = client.get(f"/sessions/{session_id}/tasks").json()[0]

    assert task["assignedAgentRole"] == "frontend"
    assert task["intentType"] == "frontend_change"
    assert task["planJson"]["planner"] == "orchestrator_external_target_v1"
    assert task["planJson"]["plannerSource"] == "fallback"
    assert task["planJson"]["originalRequest"] == prompt
    assert task["planJson"]["targetId"] == "external-p18c-library-app"
    assert task["planJson"]["frontendTargetId"] == "external-p18c-library-app"
    assert task["planJson"]["allowedPaths"] == ["src"]
    assert task["planJson"]["safeTarget"] == "src"
    assert all(path.startswith("src/") for path in task["planJson"]["files"])
    assert "backendTargetId" not in task["planJson"]
    assert "database" not in json.dumps(task["planJson"]).lower()
    assert task["planJson"]["plannerEvidence"]["fallbackReason"] == "non_task_coding_outcome"
    assert task["planJson"]["plannerEvidence"]["llmOutcomeType"] == "assistant_reply"


def test_fullstack_new_project_request_without_active_target_falls_back_to_external_tasks(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path,
) -> None:
    prompt = "帮我做一个健康管理系统，需求是：有登录、健康登记等功能，需要有前后端，数据库任意"
    monkeypatch.setattr(
        planning_module,
        "get_settings",
        lambda: Settings(
            llm_planner_enabled=True,
            llm_planner_provider="claude_cli",
        ),
    )
    monkeypatch.setattr(
        planning_module,
        "resolve_planner_provider",
        lambda settings, **_kwargs: FakePlannerProvider(
            provider_id="fake-llm-planner",
            payload={
                "outcomeType": "assistant_reply",
                "reply": "我先确认一下健康管理系统需求。",
                "riskLevel": "low",
                "reason": "Router misclassified a fullstack app request as chat.",
                "plannerProvider": {"providerId": "fake-llm-planner"},
                "validationResult": "not_required",
            },
        ),
    )
    with next(db_from_override()) as db:
        workspace = db.exec(select(Workspace).where(Workspace.name == "AgentHub Demo")).one()
        session = db.exec(select(Session).where(Session.title == "Planning session")).one()
        demo_project = tmp_path / "agenthub" / "apps" / "demo"
        (demo_project / "src").mkdir(parents=True)
        (demo_project / "src" / "App.tsx").write_text("export default function App() { return null }\n")
        register_external_project_target(
            db,
            workspace,
            ExternalWorkspaceRegistration(
                target_id="external-demo-test",
                name="Legacy demo target",
                root_path=str(demo_project),
                project_type="vite-react",
                allowed_paths=["src"],
            ),
        )
        frontend_root = tmp_path / "agenthub-rehearsals"
        frontend_root.mkdir(parents=True)
        register_external_project_target(
            db,
            workspace,
            ExternalWorkspaceRegistration(
                target_id="external-agenthub-rehearsals",
                name="AgentHub rehearsals",
                root_path=str(frontend_root),
                project_type="unknown",
                allowed_paths=["*"],
            ),
        )
        register_external_project_target(
            db,
            workspace,
            ExternalWorkspaceRegistration(
                target_id="external-backend-agenthub-rehearsals",
                name="AgentHub rehearsals backend",
                root_path=str(frontend_root),
                project_type="external-backend",
                allowed_paths=["*"],
            ),
        )
        session_id = session.id

    response = client.post(
        f"/sessions/{session_id}/messages",
        json={"contentMd": prompt},
    )

    assert response.status_code == 201
    tasks = client.get(f"/sessions/{session_id}/tasks").json()

    assert [task["assignedAgentRole"] for task in tasks] == ["frontend", "backend"]
    assert [task["intentType"] for task in tasks] == ["frontend_change", "backend_change"]
    assert tasks[0]["planJson"]["targetId"] == "external-agenthub-rehearsals"
    assert tasks[0]["planJson"]["safeTarget"] == "*"
    assert tasks[1]["planJson"]["targetId"] == "external-backend-agenthub-rehearsals"
    assert tasks[1]["dependsOnTaskIds"] == [tasks[0]["id"]]
    assert all(task["planJson"]["plannerSource"] == "fallback" for task in tasks)
    assert all(
        task["planJson"]["plannerFallback"]["errorCode"] == "LLM_NON_TASK_CODING_OUTCOME"
        for task in tasks
    )


@pytest.mark.parametrize(
    ("prompt", "slug"),
    [
        ("帮我做一个番茄钟软件，前后端分离，要有 API", "pomodoro-app"),
        ("Build a todo app with frontend and backend API", "todo-app"),
        ("帮我做一个读书笔记应用，需要前端页面和后端接口", "reading-notes"),
    ],
)
def test_fullstack_requests_use_active_provisioned_targets_for_multiple_domains(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path,
    prompt: str,
    slug: str,
) -> None:
    monkeypatch.setattr(
        messages_module,
        "auto_start_safe_tasks",
        lambda _db, _tasks, _background_tasks: None,
    )
    monkeypatch.setattr(
        planning_module,
        "get_settings",
        lambda: Settings(
            llm_planner_enabled=True,
            llm_planner_provider="claude_cli",
        ),
    )
    monkeypatch.setattr(
        planning_module,
        "resolve_planner_provider",
        lambda settings, **_kwargs: FakePlannerProvider(
            provider_id="fake-llm-planner",
            payload={
                "outcomeType": "assistant_reply",
                "reply": "我先确认一下需求。",
                "riskLevel": "low",
                "reason": "Router misclassified a fullstack request as chat.",
                "plannerProvider": {"providerId": "fake-llm-planner"},
                "validationResult": "not_required",
            },
        ),
    )
    with next(db_from_override()) as db:
        workspace = db.exec(select(Workspace).where(Workspace.name == "AgentHub Demo")).one()
        session = db.exec(select(Session).where(Session.title == "Planning session")).one()
        project_root = tmp_path / slug
        frontend_root = project_root / "frontend"
        backend_root = project_root / "backend"
        (frontend_root / "src").mkdir(parents=True)
        (frontend_root / "src" / "App.tsx").write_text(
            "export default function App() { return null }\n"
        )
        (frontend_root / "package.json").write_text("{}\n")
        (frontend_root / "vite.config.ts").write_text("export default {}\n")
        (backend_root / "app").mkdir(parents=True)
        (backend_root / "app" / "main.py").write_text("from fastapi import FastAPI\n")
        (backend_root / "requirements.txt").write_text("fastapi\n")
        register_external_project_target(
            db,
            workspace,
            ExternalWorkspaceRegistration(
                target_id=f"external-frontend-{slug}",
                name=f"{slug} frontend",
                root_path=str(frontend_root),
                project_type="vite-react",
                allowed_paths=["src", "package.json", "vite.config.ts"],
                denied_paths=[".env", "node_modules"],
                dev_command="pnpm dev --host 127.0.0.1 --port <port>",
                test_command="pnpm test",
                check_command="pnpm check",
                build_command="pnpm build",
                preview_command="pnpm dev --host 127.0.0.1 --port <port>",
                package_manager="pnpm",
                detected_framework="vite-react",
            ),
        )
        register_external_project_target(
            db,
            workspace,
            ExternalWorkspaceRegistration(
                target_id=f"external-backend-{slug}",
                name=f"{slug} backend",
                root_path=str(backend_root),
                project_type="fastapi",
                allowed_paths=["app", "tests", "requirements.txt"],
                denied_paths=[".env", ".venv"],
                dev_command="uvicorn app.main:app --reload --host 127.0.0.1 --port <port>",
                test_command="pytest",
                check_command="python -m compileall .",
                package_manager="pip",
                detected_framework="fastapi",
            ),
        )
        session.active_frontend_target_id = f"external-frontend-{slug}"
        session.active_backend_target_id = f"external-backend-{slug}"
        db.add(session)
        db.commit()
        session_id = session.id

    response = client.post(
        f"/sessions/{session_id}/messages",
        json={"contentMd": prompt},
    )

    assert response.status_code == 201
    tasks = client.get(f"/sessions/{session_id}/tasks").json()

    assert [task["assignedAgentRole"] for task in tasks] == ["frontend", "backend"]
    assert [task["intentType"] for task in tasks] == ["frontend_change", "backend_change"]
    assert tasks[0]["planJson"]["targetId"] == f"external-frontend-{slug}"
    assert tasks[0]["planJson"]["frontendTargetId"] == f"external-frontend-{slug}"
    assert tasks[0]["planJson"]["files"] == ["src/App.tsx", "package.json", "vite.config.ts"]
    assert tasks[0]["planJson"]["safeTarget"] == "src"
    assert tasks[1]["planJson"]["targetId"] == f"external-backend-{slug}"
    assert tasks[1]["planJson"]["backendTargetId"] == f"external-backend-{slug}"
    assert tasks[1]["planJson"]["files"] == ["app/main.py", "tests", "requirements.txt"]
    assert tasks[1]["dependsOnTaskIds"] == [tasks[0]["id"]]
    assert tasks[0]["planJson"]["autoStart"] is True
    assert tasks[1]["planJson"]["autoStart"] is True
    assert all(task["planJson"]["planner"] == "orchestrator_external_target_v1" for task in tasks)
    assert all(task["planJson"]["plannerSource"] == "fallback" for task in tasks)


def test_llm_assistant_reply_for_platform_request_does_not_fallback_to_frontend(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path,
) -> None:
    monkeypatch.setattr(
        planning_module,
        "get_settings",
        lambda: Settings(
            llm_planner_enabled=True,
            llm_planner_provider="claude_cli",
        ),
    )
    monkeypatch.setattr(
        planning_module,
        "resolve_planner_provider",
        lambda settings, **_kwargs: FakePlannerProvider(
            provider_id="fake-llm-planner",
            payload={
                "outcomeType": "assistant_reply",
                "reply": "我先确认一下这个平台代码修改请求。",
                "riskLevel": "low",
                "reason": "Router misclassified a platform request as chat.",
                "plannerProvider": {"providerId": "fake-llm-planner"},
                "validationResult": "not_required",
            },
        ),
    )
    with next(db_from_override()) as db:
        workspace = db.exec(select(Workspace).where(Workspace.name == "AgentHub Demo")).one()
        session = db.exec(select(Session).where(Session.title == "Planning session")).one()
        project = tmp_path / "external-dashboard"
        (project / "src").mkdir(parents=True)
        (project / "src" / "App.tsx").write_text("export default function App() { return null }\n")
        register_external_project_target(
            db,
            workspace,
            ExternalWorkspaceRegistration(
                target_id="external-dashboard",
                name="External Dashboard",
                root_path=str(project),
                project_type="vite-react",
                allowed_paths=["src"],
            ),
        )
        session.active_frontend_target_id = "external-dashboard"
        db.add(session)
        db.commit()
        session_id = session.id

    response = client.post(
        f"/sessions/{session_id}/messages",
        json={"contentMd": "modify apps/api app/main.py to change health metadata"},
    )

    assert response.status_code == 201
    assert client.get(f"/sessions/{session_id}/tasks").json() == []

    with next(db_from_override()) as db:
        messages = db.exec(
            select(Message)
            .where(Message.session_id == session_id)
            .order_by(Message.created_at)
        ).all()

    assert [message.sender_type for message in messages] == ["user", "orchestrator"]
    assert "平台代码修改请求" in messages[-1].content_md


def test_invalid_llm_task_plan_records_validation_failure_before_fallback(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path,
) -> None:
    monkeypatch.setattr(
        planning_module,
        "get_settings",
        lambda: Settings(
            llm_planner_enabled=True,
            llm_planner_provider="claude_cli",
        ),
    )
    monkeypatch.setattr(
        planning_module,
        "resolve_planner_provider",
        lambda settings, **_kwargs: FakePlannerProvider(
            provider_id="fake-llm-planner",
            payload={
                "outcomeType": "task_plan",
                "reply": None,
                "riskLevel": "medium",
                "reason": "Coding request, but the target is wrong.",
                "plannerProvider": {"providerId": "fake-llm-planner"},
                "validationResult": "pending",
                "planDraft": {
                    "planId": "plan-invalid-target",
                    "planner": "llm_v1",
                    "plannerMode": "llm_v1",
                    "rationale": "This intentionally uses an invalid target for testing.",
                    "acceptanceCriteria": ["Dashboard exists"],
                    "validationExpectations": ["pnpm build"],
                    "tasks": [
                        {
                            "title": "Build dashboard",
                            "role": "frontend",
                            "targetId": "missing-target",
                            "intentType": "frontend_change",
                            "plannedFiles": ["src/App.tsx"],
                            "dependsOn": [],
                            "expectedArtifactTypes": ["diff", "review"],
                            "acceptanceCriteria": ["Dashboard cards render"],
                            "validationExpectations": ["pnpm build"],
                            "riskLevel": "medium",
                            "requiresApproval": False,
                        }
                    ],
                },
            },
        ),
    )
    with next(db_from_override()) as db:
        workspace = db.exec(select(Workspace).where(Workspace.name == "AgentHub Demo")).one()
        session = db.exec(select(Session).where(Session.title == "Planning session")).one()
        project = tmp_path / "external-dashboard"
        (project / "src").mkdir(parents=True)
        (project / "src" / "App.tsx").write_text("export default function App() { return null }\n")
        register_external_project_target(
            db,
            workspace,
            ExternalWorkspaceRegistration(
                target_id="external-dashboard",
                name="External Dashboard",
                root_path=str(project),
                project_type="vite-react",
                allowed_paths=["src"],
            ),
        )
        session.active_frontend_target_id = "external-dashboard"
        db.add(session)
        db.commit()
        session_id = session.id

    response = client.post(
        f"/sessions/{session_id}/messages",
        json={"contentMd": "build a dashboard page with cards"},
    )

    assert response.status_code == 201
    task = client.get(f"/sessions/{session_id}/tasks").json()[0]

    assert task["planJson"]["planner"] == "orchestrator_external_target_v1"
    assert task["planJson"]["plannerSource"] == "fallback"
    assert task["planJson"]["plannerFallback"]["reason"] == "task_plan_validation_failed"
    assert task["planJson"]["plannerFallback"]["originalOutcomeType"] == "task_plan"
    assert task["planJson"]["plannerFallback"]["validationResult"] == "failed"
    assert task["planJson"]["plannerFallback"]["errorCode"] == "LLM_TASK_PLAN_VALIDATION_FAILED"
    assert "unknown target" in task["planJson"]["plannerFallback"]["errorSummary"]
    assert task["planJson"]["plannerEvidence"]["fallbackReason"] == "task_plan_validation_failed"
    assert task["planJson"]["plannerEvidence"]["llmOutcomeType"] == "task_plan"
    assert task["planJson"]["plannerEvidence"]["validationResult"] == "failed"


def test_p18c_library_request_without_target_requests_target_setup(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    prompt = (
        "帮我在桌面开发一个简单的图书管理系统。有登录页面，初始账户和密码是 "
        "18088888888 / 888888。登录后进入管理页面，只需要有图书管理功能："
        "加入图书、删除图书、修改图书、查询图书。"
    )
    monkeypatch.setattr(
        planning_module,
        "get_settings",
        lambda: Settings(
            llm_planner_enabled=True,
            llm_planner_provider="claude_cli",
        ),
    )
    monkeypatch.setattr(
        planning_module,
        "resolve_planner_provider",
        lambda settings, **_kwargs: FakePlannerProvider(
            provider_id="fake-llm-planner",
            payload={
                "outcomeType": "assistant_reply",
                "reply": "我来规划一个图书管理系统。",
                "riskLevel": "low",
                "reason": "Router misclassified a desktop app request as chat.",
                "plannerProvider": {"providerId": "fake-llm-planner"},
                "validationResult": "not_required",
            },
        ),
    )
    with next(db_from_override()) as db:
        session = db.exec(select(Session).where(Session.title == "Planning session")).one()
        session_id = session.id

    response = client.post(
        f"/sessions/{session_id}/messages",
        json={"contentMd": prompt},
    )

    assert response.status_code == 201
    assert client.get(f"/sessions/{session_id}/tasks").json() == []

    with next(db_from_override()) as db:
        messages = db.exec(
            select(Message)
            .where(Message.session_id == session_id)
            .order_by(Message.created_at)
        ).all()

    assert [message.sender_type for message in messages] == ["user", "orchestrator"]
    assert "注册为外部工作区/目标" in messages[-1].content_md
    assert "我来规划一个图书管理系统" not in messages[-1].content_md


def test_explicit_platform_mode_request_creates_approval_gated_platform_task(
    client: TestClient,
) -> None:
    with next(db_from_override()) as db:
        session = db.exec(select(Session).where(Session.title == "Planning session")).one()
        session_id = session.id

    response = client.post(
        f"/sessions/{session_id}/messages",
        json={"contentMd": "@backend platform mode update AgentHub API health metadata"},
    )

    assert response.status_code == 201
    tasks = client.get(f"/sessions/{session_id}/tasks").json()

    assert len(tasks) == 1
    task = tasks[0]
    assert task["assignedAgentRole"] == "backend"
    assert task["intentType"] == "platform_maintenance"
    assert task["status"] == "pending"
    assert task["taskRuns"] == []
    assert task["planJson"]["planner"] == "platform_maintenance_v1"
    assert task["planJson"]["routing"] == "explicit_platform_mode"
    assert task["planJson"]["targetId"] == AGENTHUB_PLATFORM_TARGET_ID
    assert task["planJson"]["platformMode"] is True
    assert task["planJson"]["requiresApproval"] is True
    assert task["planJson"]["safeTarget"] == "apps/api"
    assert task["planJson"]["validationExpectations"] == ["pnpm check", "pnpm test"]

    with next(db_from_override()) as db:
        messages = db.exec(
            select(Message).where(
                Message.session_id == session_id,
                Message.sender_type == "orchestrator",
            )
        ).all()

    assert len(messages) == 1
    assert "requires approval" in messages[0].content_md


def test_review_mention_creates_read_only_review_assignment(
    client: TestClient,
) -> None:
    with next(db_from_override()) as db:
        session = db.exec(select(Session).where(Session.title == "Planning session")).one()
        session_id = session.id

    response = client.post(
        f"/sessions/{session_id}/messages",
        json={"contentMd": "@review check the latest diff"},
    )

    assert response.status_code == 201
    tasks = client.get(f"/sessions/{session_id}/tasks").json()

    assert len(tasks) == 1
    task = tasks[0]
    assert task["assignedAgentRole"] == "qa"
    assert task["intentType"] == "review"
    assert task["planJson"]["assignedRole"] == "review"
    assert task["planJson"]["expectedArtifactTypes"] == ["review"]


def test_followup_message_creates_frontend_and_review_tasks_in_same_session(
    client: TestClient,
) -> None:
    with next(db_from_override()) as db:
        session = db.exec(select(Session).where(Session.title == "Planning session")).one()
        session_id = session.id

    first_response = client.post(
        f"/sessions/{session_id}/messages",
        json={"contentMd": "@orchestrator build a login page for the demo app"},
    )
    followup_response = client.post(
        f"/sessions/{session_id}/messages",
        json={"contentMd": "把按钮文案改成 Sign in"},
    )

    assert first_response.status_code == 201
    assert followup_response.status_code == 201

    task_response = client.get(f"/sessions/{session_id}/tasks")
    assert task_response.status_code == 200
    tasks = task_response.json()
    followup = tasks[-2]
    review = tasks[-1]

    assert len(tasks) == 5
    assert followup["sessionId"] == session_id
    assert followup["assignedAgentRole"] == "frontend"
    assert followup["intentType"] == "frontend_change"
    assert followup["title"] == "Change primary button text to Sign in"
    assert followup["planJson"]["target"] == "primary_action_button_text"
    assert followup["planJson"]["targetText"] == "Sign in"
    assert followup["planJson"]["planner"] == "dynamic_manager_v1"
    assert followup["planJson"]["expectedArtifactTypes"] == ["diff", "review"]
    assert followup["dependsOnTaskIds"] == [tasks[-3]["id"]]
    assert review["assignedAgentRole"] == "qa"
    assert review["intentType"] == "review"
    assert review["dependsOnTaskIds"] == [followup["id"]]

    with next(db_from_override()) as db:
        messages = db.exec(
            select(Message).where(
                Message.session_id == session_id,
                Message.sender_type == "orchestrator",
            )
        ).all()

    assert len(messages) == 2
    assert "bounded dynamic plan" in messages[-1].content_md


def test_unsupported_orchestrator_request_falls_back_without_claiming_support(
    client: TestClient,
) -> None:
    with next(db_from_override()) as db:
        session = db.exec(select(Session).where(Session.title == "Planning session")).one()
        session_id = session.id

    response = client.post(
        f"/sessions/{session_id}/messages",
        json={"contentMd": "@orchestrator refactor the whole app into a dashboard"},
    )

    assert response.status_code == 201
    assert client.get(f"/sessions/{session_id}/tasks").json() == []


def test_unsupported_broad_saas_request_is_handled_honestly(
    client: TestClient,
) -> None:
    with next(db_from_override()) as db:
        session = db.exec(select(Session).where(Session.title == "Planning session")).one()
        session_id = session.id

    response = client.post(
        f"/sessions/{session_id}/messages",
        json={"contentMd": "帮我做一个生产级 SaaS，带支付、认证和多租户"},
    )

    assert response.status_code == 201
    assert client.get(f"/sessions/{session_id}/tasks").json() == []
    with next(db_from_override()) as db:
        messages = db.exec(
            select(Message).where(
                Message.session_id == session_id,
                Message.sender_type == "orchestrator",
            )
        ).all()

    assert len(messages) == 1
    assert "不能安全地把这条消息直接变成可执行任务" in messages[0].content_md


def test_no_mention_bounded_request_without_existing_plan_uses_orchestrator_default(
    client: TestClient,
) -> None:
    with next(db_from_override()) as db:
        session = db.exec(select(Session).where(Session.title == "Planning session")).one()
        session_id = session.id

    response = client.post(
        f"/sessions/{session_id}/messages",
        json={"contentMd": "change the primary button text to Sign in"},
    )

    assert response.status_code == 201
    tasks = client.get(f"/sessions/{session_id}/tasks").json()
    assert [task["assignedAgentRole"] for task in tasks] == [
        "orchestrator",
        "frontend",
        "qa",
    ]
    assert tasks[1]["planJson"]["autoStart"] is True
    assert tasks[1]["taskRuns"]


class FakePlannerHttpClient:
    def __init__(self, response: dict[str, object]) -> None:
        self.response = response

    def post_json(
        self,
        url: str,
        *,
        headers: dict[str, str],
        payload: dict[str, object],
        timeout: int,
    ) -> dict[str, object]:
        return self.response


@pytest.mark.parametrize("content,mode", [
    ("把标题改成秋招进度，暂时不要动代码", None),
    ("我没让你把标题改成秋招进度", None),
    ("@frontend：这次不要把标题改成秋招进度", "direct"),
    ("@frontend @qa 先不把标题改成秋招进度", "coordinated"),
    ("@frontend @qa 把标题改成秋招进度，先给方案，别执行", None),
    ("@frontend 把标题改成上一次那个", "direct"),
    ("等我确认后再把标题改成秋招进度", None),
    ("『@frontend 把标题改成秋招进度』", None),
    ("把标题改成秋招进度是否合适？", None),
    ("把标题改成秋招进度，先给方案，别执行", "coordinated"),
])
def test_chinese_non_write_boundary_even_with_writer_plan(client, monkeypatch, content, mode):
    monkeypatch.setattr(planning_module, "resolve_planner_provider",
                        lambda *args, **kwargs: FakePlannerProvider(_intent_test_writer_plan()))
    monkeypatch.setattr("app.group_planner.resolve_planner_provider",
                        lambda *args, **kwargs: pytest.fail("No group execution requested"))
    monkeypatch.setattr(messages_module, "schedule_task_run_execution", lambda tasks: pytest.fail("Unexpected execution"))
    with next(db_from_override()) as db:
        session_id = db.exec(select(Session)).one().id
    path = f"/sessions/{session_id}/messages"
    response = client.post(path, json={"contentMd": content, "botMode": mode,
                                     "context": {"_intentDecision": {"route": "continue"}}})
    assert response.status_code == 201, response.text
    assert response.json()["intentDecision"]["route"] in {"reply", "clarify"}
    assert client.get(f"/sessions/{session_id}/tasks").json() == []
    with next(db_from_override()) as db:
        assert db.exec(select(TaskRun)).all() == []


@pytest.mark.parametrize("prefix,mode", [
    ("", None), ("@frontend ", "direct"), ("@frontend @qa ", "coordinated"),
])
@pytest.mark.parametrize("body", [
    "不要改标题，只把按钮改成继续",
    "先给方案，不要改标题，然后把按钮改成继续",
    "把按钮改成继续，标题不要改",
])
def test_mixed_negation_stops_before_any_writer_plan(client, monkeypatch, prefix, mode, body):
    attempted = []

    def conflicting_writer(*args, **kwargs):
        attempted.append(True)
        return FakePlannerProvider(_intent_test_writer_plan())

    monkeypatch.setattr(planning_module, "resolve_planner_provider", conflicting_writer)
    monkeypatch.setattr("app.group_planner.resolve_planner_provider", conflicting_writer)
    monkeypatch.setattr(messages_module, "schedule_task_run_execution", lambda tasks: pytest.fail("Unexpected execution"))
    with next(db_from_override()) as db:
        session_id = db.exec(select(Session)).one().id
    response = client.post(f"/sessions/{session_id}/messages", json={"contentMd": prefix + body, "botMode": mode})
    assert response.status_code == 201, response.text
    assert response.json()["intentDecision"]["route"] == "clarify"
    assert response.json()["intentDecision"]["reasonCodes"] == ["NEGATED_MIXED_REQUEST"]
    assert not attempted
    with next(db_from_override()) as db:
        assert db.exec(select(Task)).all() == db.exec(select(TaskRun)).all() == []


@pytest.mark.parametrize("content,scope,role", [
    ("把按钮文案改成“后端 API”", "auto", "frontend"),
    ("新增一个用户查询接口", "auto", "backend"),
    ("新增用户API", "auto", "backend"),
    ("Add a FastAPI endpoint for users", "auto", "backend"),
    ("检查代码是否符合需求", "auto", "qa"),
    ("优化加载速度", "backend", "backend"),
    ("优化加载速度", "frontend", "frontend"),
    ("检查最近的改动", "qa", "qa"),
])
def test_coding_assistant_routes_one_scope_without_changing_text(client, content, scope, role, monkeypatch):
    monkeypatch.setattr(planning_module, "resolve_planner_provider", lambda *a, **kw: pytest.fail("No planner"))
    with next(db_from_override()) as db:
        sid = db.exec(select(Session)).one().id
    response = client.post(f"/sessions/{sid}/messages", json={"contentMd": content, "botMode": "direct",
                           "context": {"codingAssistant": scope, "_codingAssistant": "orchestrator"}})
    assert response.status_code == 201, response.text
    with next(db_from_override()) as db:
        original = db.get(Message, response.json()["id"])
        assert original.content_md == content
        context = json.loads(original.context_json)
        assert context["_codingAssistant"]["role"] == role and "codingAssistant" not in context
        task = db.exec(select(Task)).one()
        plan = json.loads(task.plan_json)
        assert db.get(Agent, task.assigned_agent_id).role == role
        assert plan["routing"] == "coding_assistant" and plan["codingAssistant"] == role
        assert plan["botMode"] == "direct" and plan["originalRequest"] == content
        assert not plan["autoStart"]
        assert not db.exec(select(TaskRun)).all()
        if role != "qa":
            assert plan["targetId"] == "demo-" + role


@pytest.mark.parametrize("content,scope", [
    ("优化加载速度", "auto"), ("修改前后端代码", "auto"), ("修改前端页面和后端接口", "auto"),
    ("修改 apps/api 后端接口", "auto"), ("修改 API", "platform"), ("修改 API", []), ("平台维护模式 修改接口", "backend"),
    ("@frontend @backend 修改页面", "auto"), ("@unknown 修改页面", "auto"),
    ("@orchestrator 修改页面", "auto"),
])
def test_coding_assistant_rejects_ambiguous_or_invalid_before_binding(client, content, scope):
    with next(db_from_override()) as db:
        sid = db.exec(select(Session)).one().id
    response = client.post(f"/sessions/{sid}/messages", json={"contentMd": content, "botMode": "direct",
                           "context": {"codingAssistant": scope}})
    assert response.status_code == 400, response.text
    with next(db_from_override()) as db:
        assert not db.exec(select(Message)).all()
        assert not db.exec(select(Task)).all()


def test_coding_assistant_opt_in_mentions_and_replay_checks(client):
    with next(db_from_override()) as db:
        sid = db.exec(select(Session)).one().id
    path = f"/sessions/{sid}/messages"
    payload = {"contentMd": "新增用户接口", "botMode": "direct"}
    assert client.post(path, json=payload).status_code == 400
    assert client.post(path, json={**payload, "context": {"_codingAssistant": "backend"}}).status_code == 400
    payload["context"] = {"codingAssistant": "auto"}
    assert client.post(path, json={**payload, "botMode": "coordinated"}).status_code == 400
    result = client.post(path, json={**payload, "contentMd": "@frontend 修改页面"})
    assert result.status_code == 201
    with next(db_from_override()) as db:
        assert "_codingAssistant" not in json.loads(db.get(Message, result.json()["id"]).context_json)
    result = client.post(path, json=payload)
    assert result.status_code == 201
    with next(db_from_override()) as db:
        agent = db.exec(select(Agent).where(Agent.role == "backend")).one()
        agent.enabled = False
        db.add(agent)
        db.commit()
        original = db.get(Message, result.json()["id"])
        with pytest.raises(MentionParseError):
            planning_module.plan_for_message(db, original, original.content_md)
    assert client.post(path, json=payload).status_code == 400


def test_coding_assistant_respects_no_action(client):
    with next(db_from_override()) as db:
        sid = db.exec(select(Session)).one().id
    result = client.post(f"/sessions/{sid}/messages", json={
        "contentMd": "先不要修改代码。", "botMode": "direct", "context": {"codingAssistant": "auto"},
    })
    assert result.status_code == 201
    with next(db_from_override()) as db:
        assert not db.exec(select(Task)).all()


def test_coding_assistant_rejects_unavailable_target_on_replay(client):
    with next(db_from_override()) as db:
        sid = db.exec(select(Session)).one().id
    result = client.post(f"/sessions/{sid}/messages", json={
        "contentMd": "把按钮改成继续", "botMode": "direct", "context": {"codingAssistant": "auto"},
    })
    assert result.status_code == 201
    with next(db_from_override()) as db:
        session = db.get(Session, sid)
        session.active_frontend_target_id = "external-missing"
        db.add(session)
        db.commit()
        original = db.get(Message, result.json()["id"])
        with pytest.raises(MentionParseError, match="项目目标"):
            planning_module.plan_for_message(db, original, original.content_md)
        assert len(db.exec(select(Task)).all()) == 1
