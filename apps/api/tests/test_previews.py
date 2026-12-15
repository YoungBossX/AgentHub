from fixture_database import flush_fixture_rows
import json
import shutil
import subprocess
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

import pytest
import app.main as main_module
from fastapi.testclient import TestClient
from sqlalchemy.pool import StaticPool
from sqlmodel import Session as DbSession
from sqlmodel import SQLModel, select
from app.db_engine import create_runtime_engine as create_engine

from app.main import app, get_db, get_preview_service
from app.external_workspaces import ExternalWorkspaceRegistration, register_external_project_target
from app.models import Agent, Artifact, Preview, Session, Task, TaskRun, TaskRunEvent, Workspace
from app.previews import (
    PreviewError,
    PreviewProcess,
    PreviewProcessDiagnostics,
    PreviewService,
    SubprocessPreviewRunner,
    _preview_process_env,
    _resolve_preview_launch_command,
    _stop_preview_process,
)
import app.previews as previews_module


REPO_ROOT = Path(__file__).resolve().parents[3]


@pytest.mark.parametrize("exhausted", [False, True])
def test_default_preview_allocator_avoids_browser_blocked_low_ports(monkeypatch, exhausted) -> None:
    candidates = iter([0, 65535 - 16384, 50000 - 16384])
    allocations = []

    class CandidateSocket:
        def __enter__(self):
            return self

        def __exit__(self, *_):
            pass

        def bind(self, address):
            assert address[0] == "127.0.0.1"
            assert 16384 <= address[1] <= 65535
            allocations.append(address[1])
            if exhausted or address[1] != 50000:
                raise OSError("candidate occupied")

    monkeypatch.setattr(previews_module.socket, "socket", lambda *_: CandidateSocket())
    monkeypatch.setattr(previews_module.secrets, "randbelow", lambda bound: 0 if exhausted else next(candidates))
    if exhausted:
        with pytest.raises(PreviewError, match="browser-compatible"):
            previews_module.reserve_preview_port()
        assert len(allocations) == 64
    else:
        assert previews_module.reserve_preview_port() == 50000
        assert allocations == [16384, 65535, 50000]


def test_auto_pipeline_uses_the_api_owned_services(monkeypatch):
    from app import run_engine

    received = {}
    monkeypatch.setattr(run_engine._pipeline, "_maybe_auto_preview_and_mock_deploy",
                        lambda db, run, **services: received.update(services))
    run_engine._maybe_auto_preview_and_mock_deploy(None, None)
    assert received["preview_service"] is get_preview_service()
    assert received["deploy_service"] is main_module.get_deploy_service()


@pytest.mark.parametrize("failed_worker", ["scheduler", "group"])
def test_lifespan_cleans_owned_services_even_if_worker_failed(monkeypatch, failed_worker) -> None:
    import asyncio
    import app.group_execution as group_execution

    calls = []

    class LifecycleService:
        def startup(self):
            calls.append("startup")

        def shutdown(self):
            calls.append("shutdown")

    async def scheduler(engine):
        if failed_worker == "scheduler":
            raise RuntimeError("worker failed")
        await asyncio.Event().wait()

    async def group():
        if failed_worker == "group":
            raise RuntimeError("worker failed")
        await asyncio.Event().wait()

    class DeployLifecycle:
        def startup(self):
            calls.append("deploy startup")

        def shutdown(self):
            calls.append("deploy shutdown")

    monkeypatch.setattr(main_module, "init_database", lambda **kwargs: None)
    monkeypatch.setattr(main_module, "get_preview_service", lambda: LifecycleService())
    monkeypatch.setattr(main_module, "get_deploy_service", lambda: DeployLifecycle())
    monkeypatch.setattr(main_module.automation, "schedule", scheduler)
    monkeypatch.setattr(group_execution, "group_execution_loop", group)

    async def exercise_lifespan():
        with pytest.raises(RuntimeError, match="worker failed"):
            async with main_module.lifespan(app):
                await asyncio.sleep(0)

    asyncio.run(exercise_lifespan())
    assert sorted(calls) == ["deploy shutdown", "deploy startup", "shutdown", "startup"]


@pytest.fixture
def demo_worktree(tmp_path: Path) -> Path:
    worktree = tmp_path / "session-worktree"
    shutil.copytree(
        REPO_ROOT / "apps" / "demo",
        worktree / "apps" / "demo",
        ignore=shutil.ignore_patterns("node_modules"),
    )
    return worktree


@pytest.fixture
def db() -> Iterator[DbSession]:
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    SQLModel.metadata.create_all(engine)

    with DbSession(engine) as session:
        yield session


@dataclass
class StartedCommand:
    command: list[str]
    cwd: Path


class RecordingRunner:
    def __init__(
        self,
        diagnostics: Optional[PreviewProcessDiagnostics] = None,
    ) -> None:
        self.started: list[StartedCommand] = []
        self.stopped: list[int] = []
        self._diagnostics = diagnostics or PreviewProcessDiagnostics(running=True)

    def start(self, command: list[str], cwd: Path) -> PreviewProcess:
        self.started.append(StartedCommand(command=command, cwd=cwd))
        return PreviewProcess(pid=4242)

    def stop(self, process_id: int) -> None:
        self.stopped.append(process_id)

    def diagnostics(self, process_id: int) -> PreviewProcessDiagnostics:
        return self._diagnostics


class StaticHealthChecker:
    def __init__(self, healthy: bool = True) -> None:
        self.healthy = healthy
        self.checked_urls: list[str] = []

    def is_healthy(self, url: str) -> bool:
        self.checked_urls.append(url)
        return self.healthy


@pytest.mark.parametrize("recovers", [True, False])
def test_refresh_confirms_failure_before_stopping_preview(db, demo_worktree, recovers):
    from unittest.mock import Mock

    run_id = create_task_run_fixture(db, demo_worktree)
    runner = RecordingRunner()
    checker = Mock()
    checker.is_healthy.side_effect = [True, False, recovers]
    service = PreviewService(process_runner=runner, health_checker=checker, health_attempts=1,
                             health_interval_seconds=0, port_allocator=lambda: 4330)
    original = service.start_task_run_preview(db, run_id)
    refreshed = service.list_task_run_previews(db, run_id)[0]
    assert checker.is_healthy.call_count == 3
    assert refreshed.id == original.id and len(runner.started) == 1
    assert refreshed.status == ("ready" if recovers else "failed")
    assert runner.stopped == ([] if recovers else [4242])
    failures = db.exec(select(TaskRunEvent).where(
        TaskRunEvent.task_run_id == run_id, TaskRunEvent.event_type == "artifact.preview.failed"
    )).all()
    assert len(failures) == (0 if recovers else 1)


def test_explicit_stop_during_refresh_wins_over_probe_failure(db, demo_worktree):
    run_id = create_task_run_fixture(db, demo_worktree)
    runner = RecordingRunner()
    checker = StaticHealthChecker()
    service = PreviewService(process_runner=runner, health_checker=checker, health_attempts=1,
                             health_interval_seconds=0, port_allocator=lambda: 4331)
    original = service.start_task_run_preview(db, run_id)

    def stop_during_check(url):
        with DbSession(db.get_bind()) as other:
            service.stop_preview(other, original.id)
        runner._diagnostics = PreviewProcessDiagnostics(running=False, tracked=False)
        return False

    checker.is_healthy = stop_during_check
    refreshed = service.list_task_run_previews(db, run_id)[0]
    assert refreshed.health_status == "stopped" and refreshed.status == "stopped"
    assert runner.stopped == [4242]
    assert not db.exec(select(TaskRunEvent).where(
        TaskRunEvent.task_run_id == run_id, TaskRunEvent.event_type == "artifact.preview.failed"
    )).all()


def test_refresh_does_not_retry_or_signal_after_losing_ownership(db, demo_worktree):
    run_id = create_task_run_fixture(db, demo_worktree)
    runner = RecordingRunner()
    checker = StaticHealthChecker()
    service = PreviewService(process_runner=runner, health_checker=checker, health_attempts=1,
                             health_interval_seconds=0, port_allocator=lambda: 4331)
    service.start_task_run_preview(db, run_id)

    def lose_process(url):
        assert runner._diagnostics.tracked
        runner._diagnostics = PreviewProcessDiagnostics(running=False, tracked=False)
        return False

    checker.is_healthy = lose_process
    refreshed = service.list_task_run_previews(db, run_id)[0]
    assert "ownership is unavailable" in refreshed.status_reason
    assert runner.stopped == []


def test_untracked_preview_is_not_stopped_or_trusted_and_keeps_history(db, demo_worktree):
    run_id = create_task_run_fixture(db, demo_worktree)
    runner = RecordingRunner()
    health = StaticHealthChecker()
    service = PreviewService(process_runner=runner, health_checker=health, port_allocator=lambda: 4330, health_attempts=1)
    original = service.start_task_run_preview(db, run_id)
    health.checked_urls.clear()
    runner._diagnostics = PreviewProcessDiagnostics(running=False, tracked=False)
    unavailable = service.list_task_run_previews(db, run_id)[0]
    assert unavailable.id == original.id and unavailable.health_status == "unhealthy"
    assert "ownership is unavailable" in unavailable.status_reason
    assert "exited" not in unavailable.status_reason
    assert runner.stopped == [] and health.checked_urls == []
    events = db.exec(select(TaskRunEvent).where(TaskRunEvent.task_run_id == run_id, TaskRunEvent.event_type == "artifact.preview.failed")).all()
    assert len(events) == 1 and json.loads(events[0].payload_json)["processDiagnostics"]["tracked"] is False
    service.list_task_run_previews(db, run_id)
    assert len(db.exec(select(TaskRunEvent).where(TaskRunEvent.task_run_id == run_id, TaskRunEvent.event_type == "artifact.preview.failed")).all()) == 1
    runner._diagnostics = PreviewProcessDiagnostics(running=True)
    recovered = service.start_task_run_preview(db, run_id)
    assert recovered.id != original.id and recovered.health_status == "healthy"
    assert len(service.list_task_run_previews(db, run_id)) == 2


def test_runtime_exit_does_not_claim_startup_failure():
    reason = previews_module._preview_failure_reason(PreviewProcessDiagnostics(running=False, exit_code=7), startup=False)
    assert "exit code 7" in reason and "before becoming healthy" not in reason


def test_runner_close_is_owned_idempotent_and_startup_can_reopen(monkeypatch):
    from types import SimpleNamespace
    runner = SubprocessPreviewRunner()
    runner._processes = {12: SimpleNamespace(pid=12), 34: SimpleNamespace(pid=34)}
    stopped = []
    monkeypatch.setattr(previews_module, "_stop_preview_process", lambda process: stopped.append(process.pid))
    assert runner.diagnostics(999).tracked is False
    runner.stop(999)
    runner.close(); runner.close()
    assert stopped == [12, 34] and runner.closed and not runner.has_owned_processes
    with pytest.raises(PreviewError, match="shutting down"):
        runner.start(["pnpm", "dev"], Path("."))
    service = PreviewService(process_runner=runner)
    service.startup()
    assert service.process_runner is not runner and not service.process_runner.closed


def test_runner_cleanup_failure_retains_owned_process_for_retry(monkeypatch):
    from types import SimpleNamespace
    runner = SubprocessPreviewRunner()
    runner._processes = {12: SimpleNamespace(pid=12)}
    def denied(process): raise OSError("Denied")
    monkeypatch.setattr(previews_module, "_stop_preview_process", denied)
    with pytest.raises(PreviewError, match="Could not stop"):
        runner.close()
    assert runner.has_owned_processes
    service = PreviewService(process_runner=runner)
    with pytest.raises(PreviewError, match="cleanup is incomplete"):
        service.startup()
    monkeypatch.setattr(previews_module, "_stop_preview_process", lambda process: None)
    runner.close()
    assert not runner.has_owned_processes


def test_start_racing_close_is_registered_then_cleaned(monkeypatch, tmp_path):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event
    from types import SimpleNamespace
    entered, release, closing = Event(), Event(), Event()
    stopped = []
    def popen(*args, **kwargs):
        entered.set()
        assert release.wait(10)
        return SimpleNamespace(pid=123, poll=lambda: None)
    monkeypatch.setattr(previews_module.subprocess, "Popen", popen)
    monkeypatch.setattr(previews_module, "_stop_preview_process", lambda process: stopped.append(process.pid))
    runner = SubprocessPreviewRunner()
    def close(): closing.set(); runner.close()
    with ThreadPoolExecutor(max_workers=2) as pool:
        start = pool.submit(runner.start, ["pnpm", "dev"], tmp_path)
        assert entered.wait(10)
        shutdown = pool.submit(close)
        assert closing.wait(10)
        release.set()
        process = start.result(timeout=10)
        shutdown.result(timeout=10)
    assert process.pid == 123 and stopped == [123] and runner.closed
    assert not process.log_path.exists()


def test_preview_process_env_prefers_system_node_over_codex_bundled_node() -> None:
    env = _preview_process_env(
        {
            "NODE": "/Applications/Codex.app/Contents/Resources/node",
            "OPENAI_API_KEY": "openai-secret-value",
            "AGENTHUB_DATABASE_URL": "sqlite:///private.sqlite3",
            "VITE_PUBLIC_API": "http://127.0.0.1:5174",
            "PATH": (
                "/Applications/Codex.app/Contents/Resources:"
                "/Users/luotianhang/.npm-global/bin:"
                "/usr/local/bin"
            ),
        }
    )

    assert "NODE" not in env
    assert "OPENAI_API_KEY" not in env
    assert "AGENTHUB_DATABASE_URL" not in env
    assert env["VITE_PUBLIC_API"] == "http://127.0.0.1:5174"
    paths = env["PATH"].split(":")
    assert "/Applications/Codex.app/Contents/Resources" not in paths
    assert paths.index("/Users/luotianhang/.npm-global/bin") < paths.index("/usr/local/bin")


def test_windows_preview_launch_resolves_only_pnpm_to_cmd(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        "app.previews.shutil.which",
        lambda name, path=None: "C:/tools/pnpm.cmd" if name == "pnpm.cmd" else None,
    )
    command = ["pnpm", "dev", "--host", "127.0.0.1", "--port", "4173"]

    assert _resolve_preview_launch_command(
        command,
        platform_name="nt",
        search_path="C:/tools",
    ) == [
        "C:/tools/pnpm.cmd",
        "dev",
        "--host",
        "127.0.0.1",
        "--port",
        "4173",
    ]
    assert _resolve_preview_launch_command(
        ["pnpm-wrapper", "dev"],
        platform_name="nt",
        search_path="C:/tools",
    ) == ["pnpm-wrapper", "dev"]
    assert _resolve_preview_launch_command(
        command,
        platform_name="posix",
        search_path="/usr/local/bin",
    ) == command


class FakePreviewSubprocess:
    def __init__(self, *, running: bool = True) -> None:
        self.pid = 4242
        self.running = running
        self.terminate_calls = 0
        self.kill_calls = 0
        self.wait_calls: list[int] = []

    def poll(self) -> Optional[int]:
        return None if self.running else 0

    def terminate(self) -> None:
        self.terminate_calls += 1
        self.running = False

    def kill(self) -> None:
        self.kill_calls += 1
        self.running = False

    def wait(self, timeout: int) -> int:
        self.wait_calls.append(timeout)
        self.running = False
        return 0


def test_windows_preview_stop_terminates_process_tree(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    process = FakePreviewSubprocess()
    calls: list[list[str]] = []

    def fake_run(command: list[str], **kwargs: object) -> subprocess.CompletedProcess:
        calls.append(command)
        return subprocess.CompletedProcess(command, 0)

    monkeypatch.setattr("app.previews.subprocess.run", fake_run)

    _stop_preview_process(process, platform_name="nt")  # type: ignore[arg-type]

    assert calls == [["taskkill", "/PID", "4242", "/T", "/F"]]
    assert process.wait_calls == [5]
    assert process.terminate_calls == 0
    assert process.kill_calls == 0


def test_preview_runner_stop_removes_temporary_log(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    process = FakePreviewSubprocess()
    log_path = tmp_path / "agenthub-preview-test.log"
    log_file = log_path.open("w+", encoding="utf-8")
    log_file.write("ready")
    runner = SubprocessPreviewRunner()
    runner._processes[process.pid] = process  # type: ignore[assignment]
    runner._log_paths[process.pid] = log_path
    runner._log_files[process.pid] = log_file
    monkeypatch.setattr(
        "app.previews.subprocess.run",
        lambda command, **kwargs: subprocess.CompletedProcess(command, 0),
    )

    runner.stop(process.pid)

    assert not log_path.exists()
    assert process.pid not in runner._processes
    assert process.pid not in runner._log_paths
    assert process.pid not in runner._log_files


def create_task_run_fixture(db: DbSession, worktree_path: Path) -> str:
    workspace = Workspace(
        name="AgentHub Demo",
        repo_url="local://apps/demo",
        root_path="apps/demo",
        default_branch="main",
    )
    session = Session(
        workspace_id=workspace.id,
        title="Preview session",
        bound_branch="main",
        worktree_path=str(worktree_path),
    )
    agent = Agent(
        name="Frontend Agent",
        role="frontend",
        adapter_type="scripted_mock",
        provider="local",
    )
    task = Task(
        session_id=session.id,
        title="Build login page",
        intent_type="frontend_change",
        assigned_agent_id=agent.id,
    )
    task_run = TaskRun(
        task_id=task.id,
        agent_id=agent.id,
        state="completed",
        worktree_path=session.worktree_path,
    )
    db.add(workspace)
    db.flush([workspace])
    db.add(session)
    db.add(agent)
    db.add(task)
    db.add(task_run)
    flush_fixture_rows(db); db.commit()
    db.refresh(task_run)
    return task_run.id


def create_external_task_run_fixture(
    db: DbSession,
    *,
    workspace_worktree: Path,
    external_root: Path,
) -> str:
    external_root.mkdir(parents=True, exist_ok=True)
    package_json = external_root / "package.json"
    if not package_json.exists():
        package_json.write_text(
            '{"scripts":{"dev":"vite --host 127.0.0.1"}}\n',
            encoding="utf-8",
        )
    workspace = Workspace(
        name="AgentHub Demo",
        repo_url="local://apps/demo",
        root_path="apps/demo",
        default_branch="main",
    )
    db.add(workspace)
    db.flush([workspace])
    flush_fixture_rows(db); db.commit()
    db.refresh(workspace)
    register_external_project_target(
        db,
        workspace,
        ExternalWorkspaceRegistration(
            target_id="external-vite-app",
            name="External Vite App",
            root_path=str(external_root),
            project_type="vite-react",
            allowed_paths=["src", "package.json", "index.html"],
            dev_command="pnpm dev --host 127.0.0.1 --port <port>",
            check_command="pnpm check",
            build_command="pnpm build",
            preview_command="pnpm dev --host 127.0.0.1 --port <port>",
            staging_output_dir="dist",
            staging_serve_command=(
                "python -m http.server <port> --bind 127.0.0.1 --directory dist"
            ),
            deploy_provider_ids=["local_staging"],
            package_manager="pnpm",
            detected_framework="vite-react",
        ),
    )
    session = Session(
        workspace_id=workspace.id,
        title="External preview session",
        bound_branch="main",
        worktree_path=str(workspace_worktree),
    )
    agent = Agent(
        name="Frontend Agent",
        role="frontend",
        adapter_type="codex",
        provider="local",
    )
    task = Task(
        session_id=session.id,
        title="Build external Vite app",
        intent_type="frontend_change",
        assigned_agent_id=agent.id,
        plan_json=json.dumps({"targetId": "external-vite-app"}, separators=(",", ":")),
    )
    task_run = TaskRun(
        task_id=task.id,
        agent_id=agent.id,
        state="completed",
        worktree_path=str(external_root),
    )
    db.add(session)
    db.add(agent)
    db.add(task)
    db.add(task_run)
    flush_fixture_rows(db); db.commit()
    db.refresh(task_run)
    return task_run.id


def create_external_backend_task_run_fixture(
    db: DbSession,
    *,
    workspace_worktree: Path,
    external_root: Path,
) -> str:
    workspace = Workspace(
        name="AgentHub Demo",
        repo_url="local://apps/demo",
        root_path="apps/demo",
        default_branch="main",
    )
    db.add(workspace)
    db.flush([workspace])
    flush_fixture_rows(db); db.commit()
    db.refresh(workspace)
    register_external_project_target(
        db,
        workspace,
        ExternalWorkspaceRegistration(
            target_id="external-backend-app",
            name="External Backend App",
            root_path=str(external_root),
            project_type="fastapi",
            allowed_paths=["app", "tests", "pyproject.toml", "requirements.txt"],
            dev_command="uvicorn app.main:app --reload --host 127.0.0.1 --port <port>",
            check_command="python -m compileall .",
            preview_command=None,
            package_manager="pip",
            detected_framework="fastapi",
        ),
    )
    session = Session(
        workspace_id=workspace.id,
        title="External backend preview session",
        bound_branch="main",
        worktree_path=str(workspace_worktree),
    )
    agent = Agent(
        name="Backend Agent",
        role="backend",
        adapter_type="codex",
        provider="local",
    )
    task = Task(
        session_id=session.id,
        title="Build external FastAPI app",
        intent_type="backend_change",
        assigned_agent_id=agent.id,
        plan_json=json.dumps({"targetId": "external-backend-app"}, separators=(",", ":")),
    )
    task_run = TaskRun(
        task_id=task.id,
        agent_id=agent.id,
        state="completed",
        worktree_path=str(external_root),
    )
    db.add(session)
    db.add(agent)
    db.add(task)
    db.add(task_run)
    flush_fixture_rows(db); db.commit()
    db.refresh(task_run)
    return task_run.id


def test_start_preview_persists_vite_command_health_and_ready_event(
    db: DbSession,
    demo_worktree: Path,
) -> None:
    task_run_id = create_task_run_fixture(db, demo_worktree)
    runner = RecordingRunner()
    health = StaticHealthChecker(healthy=True)
    service = PreviewService(
        process_runner=runner,
        health_checker=health,
        port_allocator=lambda: 4317,
        health_attempts=1,
    )

    stored = service.start_task_run_preview(db, task_run_id)

    preview = db.get(Preview, stored.id)
    artifact = db.get(Artifact, stored.artifact_id)
    event = db.exec(
        select(TaskRunEvent).where(
            TaskRunEvent.task_run_id == task_run_id,
            TaskRunEvent.event_type == "artifact.preview.ready",
        )
    ).one()

    assert preview is not None
    assert artifact is not None
    assert artifact.artifact_type == "preview"
    assert artifact.status == "ready"
    assert preview.port == 4317
    assert preview.url == "http://127.0.0.1:4317"
    assert preview.command == "pnpm dev --host 127.0.0.1 --port 4317"
    assert preview.process_id == 4242
    assert preview.health_status == "healthy"
    assert preview.last_checked_at is not None
    metadata = json.loads(artifact.meta_json)
    payload = json.loads(event.payload_json)
    assert metadata["providerEvidence"]["taskRunId"] == task_run_id
    assert metadata["providerEvidence"]["adapterType"] == "scripted_mock"
    assert payload["providerEvidence"]["adapterType"] == "scripted_mock"
    assert runner.started == [
        StartedCommand(
            command=["pnpm", "dev", "--host", "127.0.0.1", "--port", "4317"],
            cwd=demo_worktree / "apps" / "demo",
        )
    ]
    assert "install" not in runner.started[0].command
    assert health.checked_urls == ["http://127.0.0.1:4317"]
    assert json.loads(event.payload_json)["previewId"] == preview.id


def test_start_preview_uses_external_target_root(
    db: DbSession,
    tmp_path: Path,
) -> None:
    external_root = tmp_path / "external-vite-app"
    external_root.mkdir()
    task_run_id = create_external_task_run_fixture(
        db,
        workspace_worktree=tmp_path / "session-worktree",
        external_root=external_root,
    )
    runner = RecordingRunner()
    service = PreviewService(
        process_runner=runner,
        health_checker=StaticHealthChecker(healthy=True),
        port_allocator=lambda: 4323,
        health_attempts=1,
    )

    stored = service.start_task_run_preview(db, task_run_id)

    assert stored.health_status == "healthy"
    assert runner.started == [
        StartedCommand(
            command=["pnpm", "dev", "--host", "127.0.0.1", "--port", "4323"],
            cwd=external_root.resolve(),
        )
    ]


@pytest.mark.parametrize("external", [True, False])
def test_only_builtin_demo_enables_picker(db, demo_worktree, tmp_path, monkeypatch, external):
    if external:
        root = tmp_path / "other-vite-app"
        root.mkdir()
        run_id = create_external_task_run_fixture(db, workspace_worktree=tmp_path / "canonical", external_root=root)
    else:
        run_id = create_task_run_fixture(db, demo_worktree)
    runner = SubprocessPreviewRunner()
    recorded = RecordingRunner()
    flags = []

    def start(command, cwd, **options):
        flags.append(options["enable_picker"])
        return recorded.start(command, cwd)

    monkeypatch.setattr(runner, "start_bounded", start)
    monkeypatch.setattr(runner, "diagnostics", recorded.diagnostics)
    service = PreviewService(process_runner=runner, health_checker=StaticHealthChecker(healthy=True),
                             port_allocator=lambda: 4325, health_attempts=1)
    service.start_task_run_preview(db, run_id)
    assert flags == [not external]


def test_preview_rejects_backend_target_before_starting_process(
    db: DbSession,
    tmp_path: Path,
) -> None:
    external_root = tmp_path / "external-fastapi-app"
    external_root.mkdir()
    task_run_id = create_external_backend_task_run_fixture(
        db,
        workspace_worktree=tmp_path / "session-worktree",
        external_root=external_root,
    )
    runner = RecordingRunner()
    health = StaticHealthChecker(healthy=True)
    service = PreviewService(
        process_runner=runner,
        health_checker=health,
        port_allocator=lambda: 4326,
        health_attempts=1,
    )

    with pytest.raises(PreviewError, match="does not support Vite preview"):
        service.start_task_run_preview(db, task_run_id)

    assert runner.started == []
    assert health.checked_urls == []


def test_preview_api_starts_lists_and_stops_preview(
    db: DbSession,
    demo_worktree: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        main_module,
        "require_task_run_artifact_scope_passed",
        lambda db, task_run_id: None,
    )
    task_run_id = create_task_run_fixture(db, demo_worktree)
    runner = RecordingRunner()
    service = PreviewService(
        process_runner=runner,
        health_checker=StaticHealthChecker(healthy=True),
        port_allocator=lambda: 4318,
        health_attempts=1,
    )

    def override_db() -> Iterator[DbSession]:
        yield db

    app.dependency_overrides[get_db] = override_db
    app.dependency_overrides[get_preview_service] = lambda: service
    try:
        client = TestClient(app)
        create_response = client.post(f"/task-runs/{task_run_id}/preview")
        list_response = client.get(f"/task-runs/{task_run_id}/previews")
        task_run = db.get(TaskRun, task_run_id)
        assert task_run is not None
        task = db.get(Task, task_run.task_id)
        assert task is not None
        ledger_response = client.get(f"/sessions/{task.session_id}/ledger")
        preview_id = create_response.json()["id"]
        stop_response = client.post(f"/previews/{preview_id}/stop")
    finally:
        app.dependency_overrides.clear()

    assert create_response.status_code == 201
    assert list_response.status_code == 200
    assert stop_response.status_code == 200
    assert create_response.json()["healthStatus"] == "healthy"
    assert list_response.json()[0]["url"] == "http://127.0.0.1:4318"
    assert ledger_response.status_code == 200
    assert ledger_response.json()["latestPreviewId"] == preview_id
    assert ledger_response.json()["latestPreviewUrl"] == "http://127.0.0.1:4318"
    assert ledger_response.json()["latestPreviewHealth"] == "healthy"
    assert stop_response.json()["healthStatus"] == "stopped"
    assert runner.stopped == [4242]


def test_unhealthy_preview_persists_health_status_without_ready_event(
    db: DbSession,
    demo_worktree: Path,
) -> None:
    task_run_id = create_task_run_fixture(db, demo_worktree)
    runner = RecordingRunner(
        diagnostics=PreviewProcessDiagnostics(
            running=False,
            exit_code=1,
            output_tail="Cannot find native binding.",
        )
    )
    service = PreviewService(
        process_runner=runner,
        health_checker=StaticHealthChecker(healthy=False),
        port_allocator=lambda: 4319,
        health_attempts=1,
    )

    stored = service.start_task_run_preview(db, task_run_id)

    preview = db.get(Preview, stored.id)
    ready_events = db.exec(
        select(TaskRunEvent).where(
            TaskRunEvent.task_run_id == task_run_id,
            TaskRunEvent.event_type == "artifact.preview.ready",
        )
    ).all()

    assert preview is not None
    assert preview.health_status == "unhealthy"
    assert preview.process_id is None
    assert "exit code 1" in str(preview.status_reason)
    assert "Cannot find native binding" in str(preview.status_reason)
    assert runner.stopped == [4242]
    artifact = db.get(Artifact, stored.artifact_id)
    assert artifact is not None
    metadata = json.loads(artifact.meta_json)
    assert metadata["processDiagnostics"]["exitCode"] == 1
    assert "Cannot find native binding" in metadata["processDiagnostics"]["outputTail"]
    assert ready_events == []
    failed_events = db.exec(
        select(TaskRunEvent).where(
            TaskRunEvent.task_run_id == task_run_id,
            TaskRunEvent.event_type == "artifact.preview.failed",
        )
    ).all()
    assert len(failed_events) == 1


def test_unhealthy_preview_redacts_diagnostics_before_persistence(
    db: DbSession,
    demo_worktree: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    task_run_id = create_task_run_fixture(db, demo_worktree)
    monkeypatch.setenv("CUSTOM_SERVICE_TOKEN", "custom-secret-value")
    runner = RecordingRunner(
        diagnostics=PreviewProcessDiagnostics(
            running=False,
            exit_code=1,
            output_tail="vite leaked custom-secret-value",
        )
    )
    service = PreviewService(
        process_runner=runner,
        health_checker=StaticHealthChecker(healthy=False),
        port_allocator=lambda: 4328,
        health_attempts=1,
    )

    stored = service.start_task_run_preview(db, task_run_id)

    artifact = db.get(Artifact, stored.artifact_id)
    assert artifact is not None
    metadata = json.loads(artifact.meta_json)
    assert metadata["processDiagnostics"]["outputTail"] == "vite leaked [redacted]"
    assert "custom-secret-value" not in artifact.meta_json
    assert "custom-secret-value" not in str(stored.status_reason)


def test_start_preview_returns_quickly_when_process_exits(
    db: DbSession,
    demo_worktree: Path,
) -> None:
    task_run_id = create_task_run_fixture(db, demo_worktree)
    runner = RecordingRunner(
        diagnostics=PreviewProcessDiagnostics(
            running=False,
            exit_code=1,
            output_tail="vite failed during startup.",
        )
    )
    health = StaticHealthChecker(healthy=False)
    service = PreviewService(
        process_runner=runner,
        health_checker=health,
        port_allocator=lambda: 4327,
        health_attempts=10,
        health_interval_seconds=10,
    )

    stored = service.start_task_run_preview(db, task_run_id)

    assert stored.health_status == "unhealthy"
    assert "vite failed during startup" in str(stored.status_reason)
    assert health.checked_urls == []
    assert runner.stopped == [4242]


def test_listing_failed_preview_does_not_reanimate_stale_port(
    db: DbSession,
    demo_worktree: Path,
) -> None:
    task_run_id = create_task_run_fixture(db, demo_worktree)
    runner = RecordingRunner(
        diagnostics=PreviewProcessDiagnostics(
            running=False,
            exit_code=1,
            output_tail="Cannot find native binding.",
        )
    )
    service = PreviewService(
        process_runner=runner,
        health_checker=StaticHealthChecker(healthy=True),
        port_allocator=lambda: 4324,
        health_attempts=1,
    )
    artifact = Artifact(
        task_run_id=task_run_id,
        artifact_type="preview",
        title="Vite React preview",
        status="ready",
        meta_json="{}",
    )
    db.add(artifact)
    db.commit()
    db.refresh(artifact)
    created = Preview(
        artifact_id=artifact.id,
        port=4324,
        url="http://127.0.0.1:4324",
        command="pnpm dev --host 127.0.0.1 --port 4324",
        process_id=4242,
        health_status="healthy",
    )
    db.add(created)
    db.commit()
    db.refresh(created)

    listed = service.list_task_run_previews(db, task_run_id)

    preview = db.get(Preview, created.id)
    artifact = db.get(Artifact, artifact.id)
    assert listed[0].health_status == "unhealthy"
    assert preview is not None
    assert preview.health_status == "unhealthy"
    assert preview.process_id is None
    assert "exit code 1" in str(preview.status_reason)
    assert runner.stopped == [4242]
    assert artifact is not None
    assert artifact.status == "failed"


def test_listing_healthy_preview_downgrades_when_health_check_fails(
    db: DbSession,
    demo_worktree: Path,
) -> None:
    task_run_id = create_task_run_fixture(db, demo_worktree)
    runner = RecordingRunner()
    service = PreviewService(
        process_runner=runner,
        health_checker=StaticHealthChecker(healthy=False),
        port_allocator=lambda: 4325,
        health_attempts=1,
    )
    artifact = Artifact(
        task_run_id=task_run_id,
        artifact_type="preview",
        title="Vite React preview",
        status="ready",
        meta_json="{}",
    )
    db.add(artifact)
    db.commit()
    db.refresh(artifact)
    created = Preview(
        artifact_id=artifact.id,
        port=4325,
        url="http://127.0.0.1:4325",
        command="pnpm dev --host 127.0.0.1 --port 4325",
        process_id=4242,
        health_status="healthy",
    )
    db.add(created)
    db.commit()
    db.refresh(created)

    listed = service.list_task_run_previews(db, task_run_id)

    preview = db.get(Preview, created.id)
    artifact = db.get(Artifact, artifact.id)
    assert listed[0].health_status == "unhealthy"
    assert preview is not None
    assert preview.health_status == "unhealthy"
    assert preview.process_id is None
    assert preview.status_reason == "Preview did not respond to the health check."
    assert runner.stopped == [4242]
    assert artifact is not None
    assert artifact.status == "failed"
    failed_events = db.exec(
        select(TaskRunEvent).where(
            TaskRunEvent.task_run_id == task_run_id,
            TaskRunEvent.event_type == "artifact.preview.failed",
        )
    ).all()
    assert len(failed_events) == 1


def test_preview_rejects_failed_task_run(
    db: DbSession,
    demo_worktree: Path,
) -> None:
    task_run_id = create_task_run_fixture(db, demo_worktree)
    task_run = db.get(TaskRun, task_run_id)
    assert task_run is not None
    task_run.state = "failed"
    db.add(task_run)
    db.commit()
    service = PreviewService(
        process_runner=RecordingRunner(),
        health_checker=StaticHealthChecker(healthy=True),
        port_allocator=lambda: 4321,
        health_attempts=1,
    )

    with pytest.raises(PreviewError, match="completed TaskRun"):
        service.start_task_run_preview(db, task_run_id)


def test_preview_rejects_failed_dependency_prerequisite(
    db: DbSession,
    demo_worktree: Path,
) -> None:
    task_run_id = create_task_run_fixture(db, demo_worktree)
    task_run = db.get(TaskRun, task_run_id)
    assert task_run is not None
    task = db.get(Task, task_run.task_id)
    assert task is not None
    upstream = Task(
        session_id=task.session_id,
        title="Failed upstream",
        intent_type="backend_change",
        status="failed",
        assigned_agent_id=task.assigned_agent_id,
    )
    db.add(upstream)
    db.commit()
    db.refresh(upstream)
    task.depends_on_task_ids = json.dumps([upstream.id], separators=(",", ":"))
    db.add(task)
    db.commit()
    service = PreviewService(
        process_runner=RecordingRunner(),
        health_checker=StaticHealthChecker(healthy=True),
        port_allocator=lambda: 4322,
        health_attempts=1,
    )

    with pytest.raises(PreviewError, match="failed prerequisite"):
        service.start_task_run_preview(db, task_run_id)


def test_listing_preview_refreshes_health_and_emits_ready_event(
    db: DbSession,
    demo_worktree: Path,
) -> None:
    task_run_id = create_task_run_fixture(db, demo_worktree)
    health = StaticHealthChecker(healthy=False)
    runner = RecordingRunner()
    service = PreviewService(
        process_runner=runner,
        health_checker=health,
        port_allocator=lambda: 4320,
        health_attempts=1,
    )
    artifact = Artifact(
        task_run_id=task_run_id,
        artifact_type="preview",
        title="Vite React preview",
        status="unhealthy",
        meta_json="{}",
    )
    db.add(artifact)
    db.commit()
    db.refresh(artifact)
    created = Preview(
        artifact_id=artifact.id,
        port=4320,
        url="http://127.0.0.1:4320",
        command="pnpm dev --host 127.0.0.1 --port 4320",
        process_id=4242,
        health_status="unhealthy",
    )
    db.add(created)
    db.commit()
    db.refresh(created)

    health.healthy = True
    listed = service.list_task_run_previews(db, task_run_id)

    preview = db.get(Preview, created.id)
    artifact = db.get(Artifact, artifact.id)
    ready_events = db.exec(
        select(TaskRunEvent).where(
            TaskRunEvent.task_run_id == task_run_id,
            TaskRunEvent.event_type == "artifact.preview.ready",
        )
    ).all()
    assert listed[0].health_status == "healthy"
    assert preview is not None
    assert preview.health_status == "healthy"
    assert artifact is not None
    assert artifact.status == "ready"
    assert len(ready_events) == 1
