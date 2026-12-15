import json
import shlex
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from threading import RLock
from typing import Iterable, Optional

from sqlmodel import Session as DbSession
from sqlmodel import select

from app.artifact_rows import task_artifact_rows
from app.artifact_versions import record_artifact_version
from app.events import append_task_run_event
from app.models import (
    Artifact,
    Deployment,
    Diff,
    Preview,
    Review,
    Task,
    TaskRun,
    Workspace,
    new_id,
    utc_now,
)
from app.models import Session as AgentHubSession
from app.previews import UrlPreviewHealthChecker, reserve_preview_port
from app.process_environment import project_process_env, redact_process_evidence
from app.provider_evidence import provider_evidence_for_task_run
from app.scheduler import DEPENDENCY_COMPLETE_STATUSES, dependency_ids_for_task
from app.target_registry import (
    DEMO_FRONTEND_TARGET_ID,
    TargetProject,
    TargetRegistryError,
    get_target_for_workspace,
    resolve_deploy_config,
)


class DeployError(ValueError):
    pass


@dataclass(frozen=True)
class StoredDeploymentArtifact:
    id: str
    artifact_id: str
    task_run_id: str
    artifact_type: str
    title: str
    status: str
    provider: str
    environment: str
    commit_sha: Optional[str]
    url: Optional[str]
    deploy_log_uri: Optional[str]
    provider_type: Optional[str]
    target_id: Optional[str]
    source_preview_id: Optional[str]
    source_diff_artifact_id: Optional[str]
    source_review_artifact_id: Optional[str]
    logs: tuple[str, ...]
    status_history: tuple[dict[str, str], ...]
    created_at: object
    updated_at: object


@dataclass(frozen=True)
class DeployProviderResult:
    provider_id: str
    provider_type: str
    target_id: str
    build_command: Optional[str]
    deploy_command: Optional[str]
    output_url: Optional[str]
    status: str
    logs: tuple[str, ...]
    status_history: tuple[dict[str, str], ...] = ()
    environment: str = "staging"
    persist_failed: bool = False

    def to_metadata(self) -> dict[str, object]:
        return {
            "providerId": self.provider_id,
            "providerType": self.provider_type,
            "targetId": self.target_id,
            "buildCommand": self.build_command,
            "deployCommand": self.deploy_command,
            "outputUrl": self.output_url,
            "status": self.status,
            "logs": list(self.logs),
            "statusHistory": [dict(item) for item in self.status_history],
            "environment": self.environment,
        }


@dataclass(frozen=True)
class CommandResult:
    exit_code: int
    stdout: str
    stderr: str


@dataclass(frozen=True, eq=False)
class StagingServerProcess:
    # Ownership is by launch identity, never by a possibly recycled PID.
    pid: int
    url: str
    command: str


class SubprocessCommandRunner:
    def run(self, command: str, cwd: Path) -> CommandResult:
        process = subprocess.run(
            shlex.split(command),
            cwd=cwd,
            env=project_process_env(),
            capture_output=True,
            text=True,
            check=False,
        )
        return CommandResult(
            exit_code=process.returncode,
            stdout=process.stdout,
            stderr=process.stderr,
        )


class StaticDirectoryServer:
    def __init__(self) -> None:
        self._children: dict[StagingServerProcess, subprocess.Popen] = {}
        self._lock = RLock()
        self._closed = False

    def startup(self) -> None:
        with self._lock:
            if self._closed and self._children:
                raise DeployError("Previous staging server cleanup is incomplete.")
            self._closed = False

    def start(self, output_dir: Path, port: int) -> StagingServerProcess:
        command = [
            sys.executable,
            "-m",
            "http.server",
            str(port),
            "--bind",
            "127.0.0.1",
            "--directory",
            str(output_dir),
        ]
        with self._lock:
            if self._closed:
                raise DeployError("Staging server is shutting down.")
            process = subprocess.Popen(
                command,
                env=project_process_env(),
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                text=True,
            )
            server = StagingServerProcess(
                pid=process.pid,
                url=f"http://127.0.0.1:{port}",
                command=" ".join(command),
            )
            self._children[server] = process
            return server

    def is_running(self, server: StagingServerProcess) -> bool:
        with self._lock:
            process = self._children.get(server)
            return process is not None and process.poll() is None

    def stop(self, server: StagingServerProcess) -> None:
        with self._lock:
            process = self._children.get(server)
            if process is None:
                return
            if process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=2)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait(timeout=2)
            del self._children[server]

    def close(self) -> None:
        with self._lock:
            self._closed = True
            for server in list(self._children):
                try:
                    self.stop(server)
                except (OSError, subprocess.SubprocessError):
                    # Retain failed handles for a later cleanup attempt.
                    continue
            if self._children:
                raise DeployError(f"Could not stop {len(self._children)} owned staging server(s).")


class MockDeployProvider:
    provider_id = "mock"
    provider_type = "mock"

    def deploy(
        self,
        *,
        db: DbSession,
        preview: Preview,
        preview_artifact: Artifact,
        task_run: TaskRun,
        deployment_id: str,
    ) -> DeployProviderResult:
        return DeployProviderResult(
            provider_id=self.provider_id,
            provider_type=self.provider_type,
            target_id=DEMO_FRONTEND_TARGET_ID,
            build_command=None,
            deploy_command="mock deploy preview",
            output_url=f"https://mock.agenthub.local/deployments/{deployment_id}",
            status="ready",
            logs=(
                f"Mock deploy accepted healthy preview {preview.id}.",
                f"Source TaskRun {task_run.id} was completed.",
            ),
            status_history=(
                {"status": "queued", "message": "Mock deploy request queued."},
                {"status": "ready", "message": "Mock deployment is ready."},
            ),
            environment="preview",
        )


class ManualExternalDeployProvider:
    provider_id = "manual_external"
    provider_type = "manual_handoff"

    def deploy(
        self,
        *,
        db: DbSession,
        preview: Preview,
        preview_artifact: Artifact,
        task_run: TaskRun,
        deployment_id: str,
    ) -> DeployProviderResult:
        return DeployProviderResult(
            provider_id=self.provider_id,
            provider_type=self.provider_type,
            target_id=_target_id_for_task_run_id(db, task_run),
            build_command=None,
            deploy_command=None,
            output_url=None,
            status="handoff",
            logs=(
                f"Manual external deploy handoff created for preview {preview.id}.",
                "No third-party deploy was executed by AgentHub.",
                "Use this card as context for provider setup or manual deploy follow-up.",
            ),
            status_history=(
                {"status": "queued", "message": "Manual external deploy handoff requested."},
                {"status": "handoff", "message": "Manual handoff card is ready."},
            ),
            environment="external",
            persist_failed=True,
        )


class UnavailableExternalDeployProvider:
    provider_type = "external_static"

    def __init__(
        self,
        *,
        provider_id: str,
        display_name: str,
        reason: str,
    ) -> None:
        self.provider_id = provider_id
        self.display_name = display_name
        self.reason = reason

    def deploy(
        self,
        *,
        db: DbSession,
        preview: Preview,
        preview_artifact: Artifact,
        task_run: TaskRun,
        deployment_id: str,
    ) -> DeployProviderResult:
        return DeployProviderResult(
            provider_id=self.provider_id,
            provider_type=self.provider_type,
            target_id=_target_id_for_task_run_id(db, task_run),
            build_command=None,
            deploy_command=None,
            output_url=None,
            status="blocked",
            logs=(
                f"{self.display_name} deploy request was blocked.",
                self.reason,
                "AgentHub did not execute a third-party production deploy.",
            ),
            status_history=(
                {"status": "queued", "message": f"{self.display_name} deploy requested."},
                {"status": "blocked", "message": self.reason},
            ),
            environment="external",
            persist_failed=True,
        )


class LocalStagingDeployProvider:
    provider_id = "local_staging"
    provider_type = "local_staging"

    def __init__(
        self,
        *,
        command_runner: Optional[object] = None,
        static_server: Optional[object] = None,
        health_checker: Optional[object] = None,
        port_allocator=None,
        health_attempts: int = 20,
        health_interval_seconds: float = 0.25,
    ) -> None:
        self.command_runner = command_runner or SubprocessCommandRunner()
        self.static_server = static_server or StaticDirectoryServer()
        self.health_checker = health_checker or UrlPreviewHealthChecker()
        self.port_allocator = port_allocator or reserve_preview_port
        self.health_attempts = health_attempts
        self.health_interval_seconds = health_interval_seconds

    def deploy(
        self,
        *,
        db: DbSession,
        preview: Preview,
        preview_artifact: Artifact,
        task_run: TaskRun,
        deployment_id: str,
    ) -> DeployProviderResult:
        target = _target_for_task_run(db, task_run)
        config = resolve_deploy_config(target)
        from app.dag_integration import IntegrationError, delivery_worktree_path

        try:
            delivery_run = task_run.model_copy(update={"worktree_path": delivery_worktree_path(db, task_run)})
        except IntegrationError as exc:
            raise DeployError(str(exc)) from exc
        target_root = _target_root_for_task_run(target, delivery_run)
        logs = [
            f"Local staging deploy requested for preview {preview.id}.",
            f"Target: {target.target_id} ({target.root}).",
            f"Build command: {config.build_command}",
        ]

        build = self.command_runner.run(config.build_command, target_root)
        if build.stdout:
            logs.append(redact_process_evidence(build.stdout))
        if build.stderr:
            logs.append(redact_process_evidence(build.stderr))
        if build.exit_code != 0:
            return DeployProviderResult(
                provider_id=self.provider_id,
                provider_type=self.provider_type,
                target_id=target.target_id,
                build_command=config.build_command,
                deploy_command=config.serve_command,
                output_url=None,
                status="failed",
                logs=tuple([*logs, f"Build command failed with exit code {build.exit_code}."]),
                status_history=(
                    {"status": "queued", "message": "Local staging deploy request queued."},
                    {"status": "building", "message": "Build command started."},
                    {"status": "failed", "message": "Build command failed."},
                ),
                environment="staging",
                persist_failed=True,
            )

        output_dir = _output_dir_for_target(target_root, config.output_dir)
        if not output_dir.exists() or not output_dir.is_dir():
            return DeployProviderResult(
                provider_id=self.provider_id,
                provider_type=self.provider_type,
                target_id=target.target_id,
                build_command=config.build_command,
                deploy_command=config.serve_command,
                output_url=None,
                status="failed",
                logs=tuple([*logs, f"Staging output directory missing: {output_dir}."]),
                status_history=(
                    {"status": "queued", "message": "Local staging deploy request queued."},
                    {"status": "building", "message": "Build command completed."},
                    {"status": "failed", "message": "Staging output directory missing."},
                ),
                environment="staging",
                persist_failed=True,
            )

        port = int(self.port_allocator())
        server = self.static_server.start(output_dir, port)
        logs.append(f"Serving {output_dir} at {server.url}.")
        healthy = False
        try:
            healthy = self._wait_until_healthy(server)
        finally:
            if not healthy and isinstance(self.static_server, StaticDirectoryServer):
                self.static_server.stop(server)
        if not healthy:
            return DeployProviderResult(
                provider_id=self.provider_id,
                provider_type=self.provider_type,
                target_id=target.target_id,
                build_command=config.build_command,
                deploy_command=server.command,
                output_url=server.url,
                status="failed",
                logs=tuple([*logs, "Staging URL did not pass health check."]),
                status_history=(
                    {"status": "queued", "message": "Local staging deploy request queued."},
                    {"status": "building", "message": "Build command completed."},
                    {"status": "deploying", "message": "Static server started."},
                    {"status": "failed", "message": "Staging health check failed."},
                ),
                environment="staging",
                persist_failed=True,
            )

        return DeployProviderResult(
            provider_id=self.provider_id,
            provider_type=self.provider_type,
            target_id=target.target_id,
            build_command=config.build_command,
            deploy_command=server.command,
            output_url=server.url,
            status="ready",
            logs=tuple([*logs, "Local staging deploy is ready."]),
            status_history=(
                {"status": "queued", "message": "Local staging deploy request queued."},
                {"status": "building", "message": "Build command completed."},
                {"status": "deploying", "message": "Static server started."},
                {"status": "ready", "message": "Local staging deploy is ready."},
            ),
            environment="staging",
        )

    def _wait_until_healthy(self, server: StagingServerProcess) -> bool:
        attempts = max(1, self.health_attempts)
        managed = isinstance(self.static_server, StaticDirectoryServer)
        for index in range(attempts):
            if managed and not self.static_server.is_running(server):
                return False
            if self.health_checker.is_healthy(server.url):
                return not managed or self.static_server.is_running(server)
            if index < attempts - 1:
                time.sleep(self.health_interval_seconds)
        return False


class DeployService:
    def __init__(self, providers: Optional[Iterable[object]] = None) -> None:
        configured_providers = (
            tuple(providers)
            if providers is not None
            else (
                MockDeployProvider(),
                LocalStagingDeployProvider(),
                ManualExternalDeployProvider(),
                UnavailableExternalDeployProvider(
                    provider_id="vercel",
                    display_name="Vercel",
                    reason="Vercel provider execution is not configured in P24.",
                ),
                UnavailableExternalDeployProvider(
                    provider_id="netlify",
                    display_name="Netlify",
                    reason="Netlify provider execution is not configured in P24.",
                ),
                UnavailableExternalDeployProvider(
                    provider_id="custom_static_host",
                    display_name="Custom static host",
                    reason="Custom static host execution is not configured in P24.",
                ),
            )
        )
        self._providers = {
            str(provider.provider_id): provider for provider in configured_providers
        }
        local = self._providers.get("local_staging")
        server = local.static_server if isinstance(local, LocalStagingDeployProvider) else None
        self._static_server = server if isinstance(server, StaticDirectoryServer) else None

    def startup(self) -> None:
        if self._static_server is not None:
            self._static_server.startup()

    def shutdown(self) -> None:
        if self._static_server is not None:
            self._static_server.close()

    def create_deployment(
        self,
        db: DbSession,
        preview_id: str,
        *,
        provider_id: str = "mock",
        environment: str = "preview",
    ) -> StoredDeploymentArtifact:
        provider = self._providers.get(provider_id)
        if provider is None:
            raise DeployError(f"Unknown deploy provider: {provider_id}")
        if environment.lower() in {"production", "prod"}:
            raise DeployError("Production deploy is not supported in P11.")

        preview, preview_artifact, task_run = _load_deploy_context(db, preview_id)
        _ensure_deploy_prerequisites(db, task_run)
        from app.dag_integration import IntegrationError, delivery_evidence

        try:
            integration_evidence = delivery_evidence(db, task_run)
        except IntegrationError as exc:
            raise DeployError(str(exc)) from exc
        if integration_evidence and _metadata_for_artifact(preview_artifact).get("integration") != integration_evidence:
            raise DeployError("Preview does not reference the current verified integration result.")
        if provider_id != "mock":
            _ensure_staging_deploy_gates(db, task_run, preview)

        deployment_id = new_id()
        provider_result = provider.deploy(
            db=db,
            preview=preview,
            preview_artifact=preview_artifact,
            task_run=task_run,
            deployment_id=deployment_id,
        )
        if provider_result.status != "ready" and not provider_result.persist_failed:
            reason = provider_result.logs[-1] if provider_result.logs else provider_result.status
            raise DeployError(
                f"Deploy provider {provider_result.provider_id} failed with status "
                f"{provider_result.status}: {reason}"
            )

        return self._persist_provider_deployment(
            db,
            preview=preview,
            preview_artifact=preview_artifact,
            task_run=task_run,
            deployment_id=deployment_id,
            provider_result=provider_result,
        )

    def create_mock_deployment(
        self,
        db: DbSession,
        preview_id: str,
    ) -> StoredDeploymentArtifact:
        return self.create_deployment(db, preview_id, provider_id="mock")

    def _persist_provider_deployment(
        self,
        db: DbSession,
        *,
        preview: Preview,
        preview_artifact: Artifact,
        task_run: TaskRun,
        deployment_id: str,
        provider_result: DeployProviderResult,
    ) -> StoredDeploymentArtifact:
        now = utc_now()
        commit_sha = task_run.head_ref or task_run.base_ref or f"worktree:{task_run.id}"
        source = _source_metadata_for_task_run(db, preview, preview_artifact, task_run)
        status_history = _status_history_for_provider_result(provider_result)
        provider_evidence = provider_evidence_for_task_run(
            db,
            task_run,
            changed_files=_latest_changed_files_for_task_run(db, task_run.id),
            logs=list(provider_result.logs),
            artifact_refs={
                "previewId": preview.id,
                "previewArtifactId": preview_artifact.id,
                "diffArtifactId": source.get("diffArtifactId"),
                "reviewArtifactId": source.get("reviewArtifactId"),
            },
        )
        artifact = Artifact(
            task_run_id=task_run.id,
            artifact_type="deployment",
            title=_deployment_title(provider_result),
            status=provider_result.status,
            meta_json=json.dumps(
                {
                    "previewId": preview.id,
                    "previewArtifactId": preview_artifact.id,
                    "provider": provider_result.provider_id,
                    "providerType": provider_result.provider_type,
                    "targetId": provider_result.target_id,
                    "environment": provider_result.environment,
                    "commitSha": commit_sha,
                    "source": source,
                    "logs": list(provider_result.logs),
                    "statusHistory": status_history,
                    "providerResult": provider_result.to_metadata(),
                    "providerEvidence": provider_evidence,
                },
                separators=(",", ":"),
            ),
            created_at=now,
            updated_at=now,
        )
        deployment = Deployment(
            id=deployment_id,
            artifact_id=artifact.id,
            provider=provider_result.provider_id,
            environment=provider_result.environment,
            commit_sha=commit_sha,
            status=provider_result.status,
            created_at=now,
            updated_at=now,
        )
        deployment.url = provider_result.output_url
        deployment.deploy_log_uri = f"{provider_result.provider_id}://deployments/{deployment.id}/logs"

        db.add(artifact)
        db.add(deployment)
        db.commit()
        db.refresh(artifact)
        db.refresh(deployment)

        changed_files = _latest_changed_files_for_task_run(db, task_run.id)
        record_artifact_version(
            db,
            artifact,
            source_task_run_id=task_run.id,
            parent_artifact_id=preview_artifact.id,
            git_base_ref=task_run.base_ref,
            git_head_ref=source.get("integrationCommit") or task_run.head_ref,
            changed_files=changed_files,
            summary=f"{deployment.provider} deployment recorded with status {deployment.status}.",
        )

        append_task_run_event(
            db,
            task_run_id=task_run.id,
            event_type=f"artifact.deploy.{deployment.status}",
            payload_json=json.dumps(
                {
                    "artifactId": artifact.id,
                    "deploymentId": deployment.id,
                    "provider": deployment.provider,
                    "providerType": provider_result.provider_type,
                    "targetId": provider_result.target_id,
                    "environment": deployment.environment,
                    "status": deployment.status,
                    "url": deployment.url,
                    "commitSha": deployment.commit_sha,
                    "logs": list(provider_result.logs),
                    "statusHistory": status_history,
                    "source": source,
                    "providerEvidence": {
                        **provider_evidence,
                        "artifactRefs": {
                            **provider_evidence["artifactRefs"],
                            "deploymentArtifactId": artifact.id,
                            "deploymentId": deployment.id,
                        },
                    },
                },
                separators=(",", ":"),
            ),
        )

        return _to_stored_deployment(artifact, deployment)

    def list_task_run_deployments(
        self,
        db: DbSession,
        task_run_id: str,
    ) -> list[StoredDeploymentArtifact]:
        return [_to_stored_deployment(artifact, deployment)
                for artifact, deployment in task_artifact_rows(db, task_run_id, "deployment", Deployment)]


def _load_deploy_context(
    db: DbSession,
    preview_id: str,
) -> tuple[Preview, Artifact, TaskRun]:
    preview = db.get(Preview, preview_id)
    if preview is None:
        raise DeployError(f"Preview not found: {preview_id}")
    if preview.health_status != "healthy":
        raise DeployError("Deployment requires a healthy preview")

    preview_artifact = db.get(Artifact, preview.artifact_id)
    if preview_artifact is None:
        raise DeployError(f"Artifact not found for Preview: {preview_id}")

    task_run = db.get(TaskRun, preview_artifact.task_run_id)
    if task_run is None:
        raise DeployError(f"TaskRun not found for Preview: {preview_id}")
    return preview, preview_artifact, task_run


def _target_for_task_run(db: DbSession, task_run: TaskRun) -> TargetProject:
    task = db.get(Task, task_run.task_id)
    if task is None:
        raise DeployError(f"Task not found for TaskRun: {task_run.id}")
    session = db.get(AgentHubSession, task.session_id)
    if session is None:
        raise DeployError(f"Session not found for TaskRun: {task_run.id}")
    workspace = db.get(Workspace, session.workspace_id)
    if workspace is None:
        raise DeployError(f"Workspace not found for Session: {session.id}")

    target_id = _target_id_for_task(task)
    try:
        return get_target_for_workspace(db, workspace.id, target_id)
    except TargetRegistryError as exc:
        raise DeployError(str(exc)) from exc


def _target_id_for_task(task: Task) -> str:
    try:
        plan = json.loads(task.plan_json)
    except json.JSONDecodeError:
        plan = {}
    if isinstance(plan, dict):
        target_id = plan.get("targetId") or plan.get("frontendTargetId")
        if isinstance(target_id, str) and target_id:
            return target_id
    return DEMO_FRONTEND_TARGET_ID


def _target_id_for_task_run_id(db: DbSession, task_run: TaskRun) -> str:
    task = db.get(Task, task_run.task_id)
    return _target_id_for_task(task) if task is not None else DEMO_FRONTEND_TARGET_ID


def _target_root_for_task_run(target: TargetProject, task_run: TaskRun) -> Path:
    root = Path(target.root)
    if root.is_absolute():
        return root
    return Path(task_run.worktree_path) / root


def _output_dir_for_target(target_root: Path, output_dir: str) -> Path:
    path = Path(output_dir)
    if path.is_absolute():
        return path
    return target_root / path


def _source_metadata_for_task_run(
    db: DbSession,
    preview: Preview,
    preview_artifact: Artifact,
    task_run: TaskRun,
) -> dict[str, Optional[str]]:
    integration_evidence = _metadata_for_artifact(preview_artifact).get("integration") or {}
    return {
        "taskRunId": task_run.id,
        "previewId": preview.id,
        "previewArtifactId": preview_artifact.id,
        "diffArtifactId": _latest_artifact_id(db, task_run.id, "diff"),
        "reviewArtifactId": _latest_artifact_id(db, task_run.id, "review"),
        **({"integrationArtifactId": integration_evidence["artifactId"],
            "integrationCommit": integration_evidence["mergeCommit"]} if integration_evidence else {}),
    }


def _ensure_staging_deploy_gates(
    db: DbSession,
    task_run: TaskRun,
    preview: Preview,
) -> None:
    if preview.health_status != "healthy":
        raise DeployError("Staging deploy blocked because preview is not healthy.")

    latest_review = _latest_review_for_task_run(db, task_run.id)
    if latest_review is not None and latest_review.status == "failed":
        raise DeployError("Staging deploy blocked because review failed.")
    if latest_review is not None:
        review_artifact = db.get(Artifact, latest_review.artifact_id)
        qa = _metadata_for_artifact(review_artifact).get("qaAssessment") if review_artifact else None
        if isinstance(qa, dict) and qa.get("status") == "blocked":
            raise DeployError("Staging deploy blocked by QA rule, model, or command failures.")
        if isinstance(qa, dict) and isinstance(qa.get("validation"), dict):
            from app.automatic_validation import validation_currentness
            if validation_currentness(db, task_run.id, qa["validation"]) != "current":
                raise DeployError("Staging deploy blocked because validation is stale or unverifiable.")

    target = _target_for_task_run(db, task_run)
    changed_files = _latest_changed_files_for_task_run(db, task_run.id)
    violations = [
        path
        for path in changed_files
        if target.denies_path(path) or not target.allows_path(path)
    ]
    if violations:
        raise DeployError(
            "Staging deploy blocked by target policy violation: "
            + ", ".join(violations)
        )


def _latest_review_for_task_run(
    db: DbSession,
    task_run_id: str,
) -> Optional[Review]:
    artifact = db.exec(
        select(Artifact)
        .where(Artifact.task_run_id == task_run_id, Artifact.artifact_type == "review")
        .order_by(Artifact.created_at.desc(), Artifact.id.desc())
    ).first()
    if artifact is None:
        return None
    return db.exec(select(Review).where(Review.artifact_id == artifact.id)).first()


def _latest_changed_files_for_task_run(
    db: DbSession,
    task_run_id: str,
) -> list[str]:
    artifact = db.exec(
        select(Artifact)
        .where(Artifact.task_run_id == task_run_id, Artifact.artifact_type == "diff")
        .order_by(Artifact.created_at.desc(), Artifact.id.desc())
    ).first()
    if artifact is None:
        return []
    diff = db.exec(select(Diff).where(Diff.artifact_id == artifact.id)).first()
    if diff is None:
        return []
    try:
        parsed = json.loads(diff.changed_files_json)
    except json.JSONDecodeError:
        return []
    return [item for item in parsed if isinstance(item, str)]


def _latest_artifact_id(
    db: DbSession,
    task_run_id: str,
    artifact_type: str,
) -> Optional[str]:
    artifact = db.exec(
        select(Artifact)
        .where(Artifact.task_run_id == task_run_id, Artifact.artifact_type == artifact_type)
        .order_by(Artifact.created_at.desc(), Artifact.id.desc())
    ).first()
    return artifact.id if artifact is not None else None


def _status_history_for_provider_result(
    provider_result: DeployProviderResult,
) -> list[dict[str, str]]:
    if provider_result.status_history:
        return [dict(item) for item in provider_result.status_history]
    return [{"status": provider_result.status, "message": provider_result.status}]


def _deployment_title(provider_result: DeployProviderResult) -> str:
    if provider_result.provider_id == "mock":
        return "Mock deploy"
    if provider_result.provider_type == "local_staging":
        return "Staging deploy"
    if provider_result.status == "handoff":
        return "Manual deploy handoff"
    if provider_result.status == "blocked":
        return "Blocked deployment request"
    return "Deployment request"


def _metadata_for_artifact(artifact: Artifact) -> dict[str, object]:
    try:
        parsed = json.loads(artifact.meta_json)
    except json.JSONDecodeError:
        return {}
    return parsed if isinstance(parsed, dict) else {}


def _string_value(value: object) -> Optional[str]:
    return value if isinstance(value, str) else None


def _string_list(value: object) -> tuple[str, ...]:
    if not isinstance(value, list):
        return ()
    return tuple(item for item in value if isinstance(item, str))


def _status_history_list(value: object) -> tuple[dict[str, str], ...]:
    if not isinstance(value, list):
        return ()
    history: list[dict[str, str]] = []
    for item in value:
        if not isinstance(item, dict):
            continue
        status = item.get("status")
        message = item.get("message")
        if isinstance(status, str):
            history.append(
                {
                    "status": status,
                    "message": message if isinstance(message, str) else status,
                }
            )
    return tuple(history)


def _ensure_deploy_prerequisites(db: DbSession, task_run: TaskRun) -> None:
    from app.user_edit_fences import user_revision_after_run

    if user_revision_after_run(db, task_run):
        raise DeployError("Current files include later user edits; run and validate the current revision before deployment.")
    from app.dag_integration import IntegrationError, delivery_worktree_path

    try:
        delivery_worktree_path(db, task_run)
    except IntegrationError as exc:
        raise DeployError("Deployment requires integration of isolated execution outputs.") from exc
    if task_run.state != "completed":
        raise DeployError("Deployment requires a completed TaskRun.")

    task = db.get(Task, task_run.task_id)
    if task is None:
        raise DeployError(f"Task not found for TaskRun: {task_run.id}")

    incomplete_dependencies: list[str] = []
    for dependency_id in dependency_ids_for_task(task):
        dependency = db.get(Task, dependency_id)
        if dependency is None or dependency.status not in DEPENDENCY_COMPLETE_STATUSES:
            incomplete_dependencies.append(dependency_id)
    if incomplete_dependencies:
        raise DeployError(
            "Deployment blocked by failed prerequisite or incomplete dependency: "
            + ", ".join(incomplete_dependencies)
        )


def _to_stored_deployment(
    artifact: Artifact,
    deployment: Deployment,
) -> StoredDeploymentArtifact:
    metadata = _metadata_for_artifact(artifact)
    provider_result = metadata.get("providerResult")
    if not isinstance(provider_result, dict):
        provider_result = {}
    source = metadata.get("source")
    if not isinstance(source, dict):
        source = {}
    return StoredDeploymentArtifact(
        id=deployment.id,
        artifact_id=artifact.id,
        task_run_id=artifact.task_run_id,
        artifact_type=artifact.artifact_type,
        title=artifact.title,
        status=artifact.status,
        provider=deployment.provider,
        environment=deployment.environment,
        commit_sha=deployment.commit_sha,
        url=deployment.url,
        deploy_log_uri=deployment.deploy_log_uri,
        provider_type=_string_value(metadata.get("providerType") or provider_result.get("providerType")),
        target_id=_string_value(metadata.get("targetId") or provider_result.get("targetId")),
        source_preview_id=_string_value(source.get("previewId")),
        source_diff_artifact_id=_string_value(source.get("diffArtifactId")),
        source_review_artifact_id=_string_value(source.get("reviewArtifactId")),
        logs=_string_list(metadata.get("logs") or provider_result.get("logs")),
        status_history=_status_history_list(
            metadata.get("statusHistory") or provider_result.get("statusHistory")
        ),
        created_at=deployment.created_at,
        updated_at=deployment.updated_at,
    )
