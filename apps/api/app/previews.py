import http.client
import json
import os
import secrets
import shutil
import socket
import subprocess
import tempfile
import time
import urllib.parse
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import timedelta
from pathlib import Path
from threading import RLock
from typing import Optional, Protocol

from sqlmodel import Session as DbSession
from sqlmodel import select

from app.artifact_versions import record_artifact_version
from app.events import append_task_run_event
from app.models import Artifact, Preview, Task, TaskRun, Workspace, utc_now
from app.models import Session as AgentHubSession
from app.provider_evidence import provider_evidence_for_task_run
from app.process_environment import project_process_env, redact_process_evidence
from app.scheduler import DEPENDENCY_COMPLETE_STATUSES, dependency_ids_for_task
from app.target_registry import (
    DEMO_FRONTEND_TARGET_ID,
    TargetProject,
    TargetRegistryError,
    get_target_for_workspace,
)


class PreviewError(ValueError):
    pass


@dataclass(frozen=True)
class PreviewProcess:
    pid: int
    log_path: Optional[Path] = None


@dataclass(frozen=True)
class PreviewProcessDiagnostics:
    running: bool
    exit_code: Optional[int] = None
    output_tail: str = ""
    log_path: Optional[Path] = None
    tracked: bool = True


@dataclass(frozen=True)
class StoredPreviewArtifact:
    id: str
    artifact_id: str
    task_run_id: str
    artifact_type: str
    title: str
    status: str
    port: int
    url: str
    command: str
    process_id: Optional[int]
    health_status: str
    status_reason: Optional[str]
    expires_at: Optional[object]
    last_checked_at: Optional[object]


class PreviewProcessRunner(Protocol):
    def start(self, command: list[str], cwd: Path) -> PreviewProcess:
        ...

    def stop(self, process_id: int) -> None:
        ...

    def diagnostics(self, process_id: int) -> PreviewProcessDiagnostics:
        ...


class PreviewHealthChecker(Protocol):
    def is_healthy(self, url: str) -> bool:
        ...


class SubprocessPreviewRunner:
    def __init__(self) -> None:
        self._processes: dict[int, subprocess.Popen] = {}
        self._log_paths: dict[int, Path] = {}
        self._log_files: dict[int, object] = {}
        self._cache_paths: dict[int, Path] = {}
        self._lock = RLock()
        self._closed = False

    @property
    def closed(self) -> bool:
        with self._lock:
            return self._closed

    @property
    def has_owned_processes(self) -> bool:
        with self._lock:
            return bool(self._processes)

    def close(self) -> None:
        with self._lock:
            self._closed = True
            failures = []
            for process_id in list(self._processes):
                try:
                    self.stop(process_id)
                except (OSError, subprocess.SubprocessError):
                    failures.append(process_id)
            if failures:
                raise PreviewError(f"Could not stop {len(failures)} owned preview process(es).")

    def start(self, command: list[str], cwd: Path) -> PreviewProcess:
        return self.start_bounded(command, cwd)

    def start_bounded(self, command: list[str], cwd: Path, *, denied_paths=(), enable_picker=False) -> PreviewProcess:
        with self._lock:
            if self._closed:
                raise PreviewError("Preview runner is shutting down; restart the API before launching a preview.")
            return self._start(command, cwd, denied_paths=denied_paths, enable_picker=enable_picker)

    def _start(self, command: list[str], cwd: Path, *, denied_paths=(), enable_picker=False) -> PreviewProcess:
        log_file = tempfile.NamedTemporaryFile(
            mode="w+",
            encoding="utf-8",
            prefix="agenthub-preview-",
            suffix=".log",
            delete=False,
        )
        log_path = Path(log_file.name)
        env = _preview_process_env()
        from app.worktrees import repo_root
        profile = repo_root() / "scripts/preview-vite.config.mjs"
        cache_path = Path(tempfile.mkdtemp(prefix="agenthub-preview-cache-"))
        env["AGENTHUB_PREVIEW_PICKER"] = "1" if enable_picker else "0"
        env["AGENTHUB_PREVIEW_CACHE_DIR"] = str(cache_path)
        env["AGENTHUB_PREVIEW_DENIED_PATHS"] = json.dumps(list(denied_paths))
        launch_command = _resolve_preview_launch_command(
            command,
            search_path=env.get("PATH"),
        )
        launch_command += ["--config", str(profile), "--configLoader", "native", "--strictPort"]
        try:
            process = subprocess.Popen(
                launch_command,
                cwd=cwd,
                env=env,
                stdout=log_file,
                stderr=subprocess.STDOUT,
                text=True,
            )
        except OSError:
            _remove_preview_cache(cache_path)
            try:
                log_file.close()
            except OSError:
                pass
            try:
                if log_path.exists():
                    log_path.unlink()
            except OSError:
                pass
            raise
        self._processes[process.pid] = process
        self._log_paths[process.pid] = log_path
        self._log_files[process.pid] = log_file
        self._cache_paths[process.pid] = cache_path
        return PreviewProcess(pid=process.pid, log_path=log_path)

    def stop(self, process_id: int) -> None:
        with self._lock:
            process = self._processes.get(process_id)
            if process is not None:
                _stop_preview_process(process)
                self._processes.pop(process_id, None)
            self._close_log_file(process_id)
            cache_path = self._cache_paths.pop(process_id, None)
            if cache_path:
                _remove_preview_cache(cache_path)

    def diagnostics(self, process_id: int) -> PreviewProcessDiagnostics:
        with self._lock:
            return self._diagnostics(process_id)

    def _diagnostics(self, process_id: int) -> PreviewProcessDiagnostics:
        process = self._processes.get(process_id)
        self._flush_log_file(process_id)
        log_path = self._log_paths.get(process_id)
        if process is None:
            return PreviewProcessDiagnostics(
                running=False,
                tracked=False,
                output_tail=_read_log_tail(log_path),
                log_path=log_path,
            )
        exit_code = process.poll()
        return PreviewProcessDiagnostics(
            running=exit_code is None,
            exit_code=exit_code,
            output_tail=_read_log_tail(log_path),
            log_path=log_path,
        )

    def _close_log_file(self, process_id: int) -> None:
        self._flush_log_file(process_id)
        log_file = self._log_files.pop(process_id, None)
        if log_file is not None:
            try:
                log_file.close()
            except OSError:
                pass
        log_path = self._log_paths.pop(process_id, None)
        if log_path is not None:
            _remove_preview_log(log_path)

    def _flush_log_file(self, process_id: int) -> None:
        log_file = self._log_files.get(process_id)
        if log_file is not None:
            try:
                log_file.flush()
            except OSError:
                pass


class UrlPreviewHealthChecker:
    def __init__(self, timeout_seconds: float = 1.5) -> None:
        self.timeout_seconds = timeout_seconds

    def is_healthy(self, url: str) -> bool:
        parsed = urllib.parse.urlparse(url)
        if parsed.scheme != "http" or parsed.hostname is None or parsed.port is None:
            return False
        connection = http.client.HTTPConnection(
            parsed.hostname,
            parsed.port,
            timeout=self.timeout_seconds,
        )
        try:
            connection.request("HEAD", parsed.path or "/")
            response = connection.getresponse()
            return 200 <= response.status < 500
        except OSError:
            return False
        finally:
            connection.close()


class PreviewService:
    def __init__(
        self,
        process_runner: Optional[PreviewProcessRunner] = None,
        health_checker: Optional[PreviewHealthChecker] = None,
        port_allocator=None,
        health_attempts: int = 60,
        health_interval_seconds: float = 0.25,
    ) -> None:
        self.process_runner = process_runner or SubprocessPreviewRunner()
        self.health_checker = health_checker or UrlPreviewHealthChecker()
        self.port_allocator = port_allocator or reserve_preview_port
        self.health_attempts = health_attempts
        self.health_interval_seconds = health_interval_seconds

    def startup(self) -> None:
        if isinstance(self.process_runner, SubprocessPreviewRunner) and self.process_runner.closed:
            if self.process_runner.has_owned_processes:
                raise PreviewError("Previous preview process cleanup is incomplete.")
            self.process_runner = SubprocessPreviewRunner()

    def shutdown(self) -> None:
        if isinstance(self.process_runner, SubprocessPreviewRunner):
            self.process_runner.close()

    def start_task_run_preview(self, db: DbSession, task_run_id: str) -> StoredPreviewArtifact:
        task_run = db.get(TaskRun, task_run_id)
        if task_run is None:
            raise PreviewError(f"TaskRun not found: {task_run_id}")
        _ensure_preview_prerequisites(db, task_run)

        preview_target = _preview_target_for_task_run(db, task_run)
        _ensure_previewable_target(preview_target)
        from app.dag_integration import IntegrationError, delivery_evidence, delivery_worktree_path

        try:
            integration_evidence = delivery_evidence(db, task_run)
            delivery_run = task_run.model_copy(update={"worktree_path": delivery_worktree_path(db, task_run)})
        except IntegrationError as exc:
            raise PreviewError(str(exc)) from exc
        preview_root = _target_root_for_preview(preview_target, delivery_run)
        if not preview_root.exists():
            raise PreviewError(f"Vite React preview root does not exist: {preview_root}")

        port = int(self.port_allocator())
        command = preview_command(port)
        url = f"http://127.0.0.1:{port}"
        try:
            if isinstance(self.process_runner, SubprocessPreviewRunner):
                process = self.process_runner.start_bounded(
                    command, preview_root, denied_paths=preview_target.denied_paths,
                    enable_picker=preview_target.target_id == DEMO_FRONTEND_TARGET_ID,
                )
            else:
                process = self.process_runner.start(command, preview_root)
        except OSError as exc:
            raise PreviewError(f"Preview process could not start: {exc}") from exc
        checked_at = utc_now()
        healthy = self._wait_until_healthy(url, process.pid)
        diagnostics = self.process_runner.diagnostics(process.pid)
        healthy = healthy and diagnostics.running
        health_status = "healthy" if healthy else "unhealthy"
        status_reason = None if healthy else _preview_failure_reason(diagnostics)
        artifact_status = "ready" if healthy else "failed"
        process_id = process.pid if healthy else None
        if not healthy:
            self.process_runner.stop(process.pid)
        now = utc_now()
        provider_evidence = provider_evidence_for_task_run(
            db,
            task_run,
            logs=_preview_evidence_logs(health_status, diagnostics),
        )
        from app.user_edit_fences import user_revision_after_run

        user_revision = user_revision_after_run(db, task_run)
        if user_revision:
            provider_evidence = {
                "actor": "user", "userEditId": user_revision.id,
                "sourceTaskRunId": task_run.id, "validation": "preview_process_health_only",
            }

        artifact = Artifact(
            task_run_id=task_run.id,
            artifact_type="preview",
            title="Vite React preview",
            status=artifact_status,
            meta_json=json.dumps(
                {
                    "port": port,
                    "url": url,
                    "command": command_text(command),
                    "healthStatus": health_status,
                    "statusReason": status_reason,
                    "processDiagnostics": _diagnostics_metadata(diagnostics),
                    "providerEvidence": provider_evidence,
                    **({"integration": integration_evidence} if integration_evidence else {}),
                },
                separators=(",", ":"),
            ),
            created_at=now,
            updated_at=now,
        )
        db.add(artifact)
        db.commit()
        db.refresh(artifact)

        preview = Preview(
            artifact_id=artifact.id,
            port=port,
            url=url,
            command=command_text(command),
            process_id=process_id,
            health_status=health_status,
            status_reason=status_reason,
            expires_at=now + timedelta(hours=2),
            last_checked_at=checked_at,
            created_at=now,
            updated_at=now,
        )
        db.add(preview)
        db.commit()
        db.refresh(preview)

        record_artifact_version(
            db,
            artifact,
            source_task_run_id=task_run.id,
            git_base_ref=task_run.base_ref,
            git_head_ref=integration_evidence.get("mergeCommit", task_run.head_ref),
            summary=f"Preview became {health_status} at {url}.",
        )

        if healthy:
            append_task_run_event(
                db,
                task_run_id=task_run.id,
                event_type="artifact.preview.ready",
                payload_json=json.dumps(
                    {
                        "artifactId": artifact.id,
                        "previewId": preview.id,
                        "url": url,
                        "port": port,
                        "healthStatus": health_status,
                        "providerEvidence": {
                            **provider_evidence,
                            "artifactRefs": {"previewArtifactId": artifact.id},
                        },
                    },
                    separators=(",", ":"),
                ),
            )

        if not healthy:
            append_task_run_event(
                db,
                task_run_id=task_run.id,
                event_type="artifact.preview.failed",
                payload_json=json.dumps(
                    {
                        "artifactId": artifact.id,
                        "previewId": preview.id,
                        "url": url,
                        "port": port,
                        "healthStatus": health_status,
                        "statusReason": status_reason,
                        "processDiagnostics": _diagnostics_metadata(diagnostics),
                        "providerEvidence": {
                            **provider_evidence,
                            "artifactRefs": {"previewArtifactId": artifact.id},
                        },
                    },
                    separators=(",", ":"),
                ),
            )

        return _to_stored_preview(artifact, preview)

    def _wait_until_healthy(self, url: str, process_id: Optional[int] = None) -> bool:
        attempts = max(1, self.health_attempts)
        for index in range(attempts):
            if process_id is not None and not self.process_runner.diagnostics(process_id).running:
                return False
            if self.health_checker.is_healthy(url):
                return True
            if index < attempts - 1:
                time.sleep(self.health_interval_seconds)
        return False

    def list_task_run_previews(
        self,
        db: DbSession,
        task_run_id: str,
    ) -> list[StoredPreviewArtifact]:
        artifacts = db.exec(
            select(Artifact)
            .where(Artifact.task_run_id == task_run_id, Artifact.artifact_type == "preview")
            .order_by(Artifact.created_at, Artifact.id)
        ).all()
        previews: list[StoredPreviewArtifact] = []
        for artifact in artifacts:
            preview = db.exec(select(Preview).where(Preview.artifact_id == artifact.id)).first()
            if preview is not None:
                self._refresh_preview_health(db, artifact, preview)
                previews.append(_to_stored_preview(artifact, preview))
        return previews

    def stop_preview(self, db: DbSession, preview_id: str) -> StoredPreviewArtifact:
        preview = db.get(Preview, preview_id)
        if preview is None:
            raise PreviewError(f"Preview not found: {preview_id}")

        artifact = db.get(Artifact, preview.artifact_id)
        if artifact is None:
            raise PreviewError(f"Artifact not found for Preview: {preview_id}")

        if preview.process_id is not None:
            self.process_runner.stop(preview.process_id)

        now = utc_now()
        preview.health_status = "stopped"
        preview.status_reason = "Preview process was stopped."
        preview.last_checked_at = now
        preview.updated_at = now
        artifact.status = "stopped"
        artifact.updated_at = now
        db.add(preview)
        db.add(artifact)
        db.commit()
        db.refresh(preview)
        db.refresh(artifact)
        return _to_stored_preview(artifact, preview)

    def _refresh_preview_health(
        self,
        db: DbSession,
        artifact: Artifact,
        preview: Preview,
    ) -> None:
        if preview.health_status == "stopped" or preview.process_id is None:
            return

        checked_at = utc_now()
        diagnostics = self.process_runner.diagnostics(preview.process_id)
        if not diagnostics.running:
            if diagnostics.tracked:
                self.process_runner.stop(preview.process_id)
            preview.process_id = None
            preview.health_status = "unhealthy"
            preview.status_reason = _preview_failure_reason(diagnostics, startup=False)
            preview.last_checked_at = checked_at
            preview.updated_at = checked_at
            artifact.status = "failed"
            artifact.updated_at = checked_at
            db.add(preview)
            db.add(artifact)
            db.commit()
            db.refresh(preview)
            db.refresh(artifact)
            append_task_run_event(
                db,
                task_run_id=artifact.task_run_id,
                event_type="artifact.preview.failed",
                payload_json=json.dumps(
                    {
                        "artifactId": artifact.id,
                        "previewId": preview.id,
                        "url": preview.url,
                        "port": preview.port,
                        "healthStatus": preview.health_status,
                        "statusReason": preview.status_reason,
                        "processDiagnostics": _diagnostics_metadata(diagnostics),
                    },
                    separators=(",", ":"),
                ),
            )
            return

        healthy = self.health_checker.is_healthy(preview.url)
        if healthy and preview.health_status != "healthy":
            preview.health_status = "healthy"
            preview.status_reason = None
            preview.last_checked_at = checked_at
            preview.updated_at = checked_at
            artifact.status = "ready"
            artifact.updated_at = checked_at
            db.add(preview)
            db.add(artifact)
            db.commit()
            db.refresh(preview)
            db.refresh(artifact)
            append_task_run_event(
                db,
                task_run_id=artifact.task_run_id,
                event_type="artifact.preview.ready",
                payload_json=json.dumps(
                    {
                        "artifactId": artifact.id,
                        "previewId": preview.id,
                        "url": preview.url,
                        "port": preview.port,
                        "healthStatus": preview.health_status,
                    },
                    separators=(",", ":"),
                ),
            )
            return

        if not healthy:
            self.process_runner.stop(preview.process_id)
            preview.process_id = None
            preview.health_status = "unhealthy"
            preview.status_reason = _preview_failure_reason(diagnostics)
            preview.last_checked_at = checked_at
            preview.updated_at = checked_at
            artifact.status = "failed"
            artifact.updated_at = checked_at
            db.add(preview)
            db.add(artifact)
            db.commit()
            db.refresh(preview)
            db.refresh(artifact)
            append_task_run_event(
                db,
                task_run_id=artifact.task_run_id,
                event_type="artifact.preview.failed",
                payload_json=json.dumps(
                    {
                        "artifactId": artifact.id,
                        "previewId": preview.id,
                        "url": preview.url,
                        "port": preview.port,
                        "healthStatus": preview.health_status,
                        "statusReason": preview.status_reason,
                        "processDiagnostics": _diagnostics_metadata(diagnostics),
                    },
                    separators=(",", ":"),
                ),
            )


def preview_command(port: int) -> list[str]:
    return ["pnpm", "dev", "--host", "127.0.0.1", "--port", str(port)]


def _resolve_preview_launch_command(
    command: list[str],
    *,
    platform_name: Optional[str] = None,
    search_path: Optional[str] = None,
) -> list[str]:
    platform = os.name if platform_name is None else platform_name
    if platform != "nt" or not command or Path(command[0]).name.lower() != "pnpm":
        return list(command)
    pnpm_cmd = shutil.which("pnpm.cmd", path=search_path)
    if pnpm_cmd is None:
        return list(command)
    return [pnpm_cmd, *command[1:]]


def _stop_preview_process(
    process: subprocess.Popen,
    *,
    platform_name: Optional[str] = None,
) -> None:
    if process.poll() is not None:
        return

    platform = os.name if platform_name is None else platform_name
    if platform == "nt":
        try:
            result = subprocess.run(
                ["taskkill", "/PID", str(process.pid), "/T", "/F"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                check=False,
                timeout=10,
            )
        except (OSError, subprocess.TimeoutExpired):
            result = None
        if result is not None and result.returncode == 0:
            try:
                process.wait(timeout=5)
                return
            except subprocess.TimeoutExpired:
                pass

    process.terminate()
    try:
        process.wait(timeout=5)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait(timeout=5)


def _remove_preview_log(log_path: Path) -> None:
    for attempt in range(20):
        try:
            log_path.unlink(missing_ok=True)
            return
        except OSError:
            if attempt == 19:
                raise
            time.sleep(0.05)


def _remove_preview_cache(cache_path: Path) -> None:
    # Delete only a freshly allocated, server-owned temporary directory. Never
    # follow a replaced root link into dependencies or another host directory.
    if cache_path.parent.resolve() != Path(tempfile.gettempdir()).resolve() or not cache_path.name.startswith("agenthub-preview-cache-"):
        raise PreviewError("Preview cache is outside its assigned temporary directory.")
    if cache_path.is_symlink() or (cache_path.exists() and getattr(cache_path.stat(follow_symlinks=False), "st_file_attributes", 0) & 0x400):
        raise PreviewError("Preview cache root was replaced by a link.")
    shutil.rmtree(cache_path)


def command_text(command: list[str]) -> str:
    return " ".join(command)


def _preview_process_env(base_env: Optional[Mapping[str, str]] = None) -> dict[str, str]:
    env = project_process_env(os.environ if base_env is None else base_env)
    env.pop("NODE", None)

    current_path = env.get("PATH", "")
    path_separator = (
        ":"
        if current_path.startswith("/") and ":" in current_path
        else os.pathsep
    )
    current_path_items = current_path.split(path_separator)
    preferred_npm_paths = [
        item
        for item in current_path_items
        if item.replace("\\", "/").endswith("/.npm-global/bin")
    ]
    path_candidates = [
        (
            str(Path.home() / ".npm-global" / "bin")
            if path_separator == os.pathsep
            else ""
        ),
        *preferred_npm_paths,
        "/opt/homebrew/bin",
        "/usr/local/bin",
        "/usr/bin",
        "/bin",
        "/usr/sbin",
        "/sbin",
        *current_path_items,
    ]
    deduped_paths: list[str] = []
    for item in path_candidates:
        if not item or _is_codex_bundled_runtime_path(item) or item in deduped_paths:
            continue
        deduped_paths.append(item)
    env["PATH"] = path_separator.join(deduped_paths)
    return env


def _is_codex_bundled_runtime_path(path: str) -> bool:
    return "/Applications/Codex.app/Contents/Resources" in path


def reserve_preview_port() -> int:
    # Windows can allocate low ephemeral ports such as Chromium-blocked 1719.
    # Bind high candidates directly; the host's ephemeral range may stay low.
    for _ in range(64):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            port = 16384 + secrets.randbelow(65536 - 16384)
            try:
                sock.bind(("127.0.0.1", port))
            except OSError:
                continue
            return port
    raise PreviewError("Could not allocate a browser-compatible local preview port; retry the preview.")


def _read_log_tail(log_path: Optional[Path], limit: int = 2000) -> str:
    if log_path is None or not log_path.exists():
        return ""
    try:
        return log_path.read_text(encoding="utf-8", errors="replace")[-limit:].strip()
    except OSError:
        return ""


def _preview_failure_reason(diagnostics: PreviewProcessDiagnostics, *, startup: bool = True) -> str:
    if not diagnostics.tracked:
        return "Preview process ownership is unavailable after API restart. The old process cannot be verified or stopped by this instance; explicitly restart the preview."
    phase = " before becoming healthy" if startup else ""
    if diagnostics.exit_code is not None:
        base = f"Preview process exited{phase} (exit code {diagnostics.exit_code})."
    elif not diagnostics.running:
        base = f"Preview process exited{phase}."
    else:
        base = "Preview did not respond to the health check."
    output = _compact_log_excerpt(diagnostics.output_tail)
    if output:
        return f"{base} Recent preview output: {output}"
    return base


def _preview_evidence_logs(
    health_status: str,
    diagnostics: PreviewProcessDiagnostics,
) -> list[str]:
    logs = [f"Preview health status: {health_status}."]
    output = _compact_log_excerpt(diagnostics.output_tail)
    if output:
        logs.append(f"Preview output: {output}")
    return logs


def _diagnostics_metadata(diagnostics: PreviewProcessDiagnostics) -> dict[str, object]:
    return {
        "tracked": diagnostics.tracked,
        "running": diagnostics.running,
        "exitCode": diagnostics.exit_code,
        "outputTail": _compact_log_excerpt(diagnostics.output_tail),
    }


def _compact_log_excerpt(value: str, limit: int = 1000) -> str:
    safe_value = redact_process_evidence(value)
    text = " ".join(safe_value.replace("\r", "\n").split())
    if len(text) <= limit:
        return text
    return text[:limit].rstrip() + "..."


def _preview_target_for_task_run(db: DbSession, task_run: TaskRun) -> TargetProject:
    task = db.get(Task, task_run.task_id)
    if task is None:
        raise PreviewError(f"Task not found for TaskRun: {task_run.id}")
    session = db.get(AgentHubSession, task.session_id)
    if session is None:
        raise PreviewError(f"Session not found for TaskRun: {task_run.id}")
    workspace = db.get(Workspace, session.workspace_id)
    if workspace is None:
        raise PreviewError(f"Workspace not found for Session: {session.id}")

    target_id = _target_id_for_task(task)
    try:
        target = get_target_for_workspace(db, workspace.id, target_id)
    except TargetRegistryError as exc:
        raise PreviewError(str(exc)) from exc
    return target


def _ensure_previewable_target(target: TargetProject) -> None:
    if target.type != "frontend" or not target.preview_command:
        raise PreviewError(
            f"Target {target.target_id} does not support Vite preview. "
            "Start preview from a frontend Vite target instead."
        )
    framework = (target.detected_framework or target.project_type or "").lower()
    if framework and "vite" not in framework:
        raise PreviewError(
            f"Target {target.target_id} does not support Vite preview "
            f"(detected framework: {framework})."
        )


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


def _target_root_for_preview(target: TargetProject, task_run: TaskRun) -> Path:
    root = Path(target.root)
    if root.is_absolute():
        return root
    return Path(task_run.worktree_path) / root


def _ensure_preview_prerequisites(db: DbSession, task_run: TaskRun) -> None:
    from app.user_edit_fences import pending_user_edit

    owner = db.get(Task, task_run.task_id)
    if owner and pending_user_edit(db, owner.session_id):
        raise PreviewError("Resolve the interrupted user edit before starting a preview.")
    from app.dag_integration import IntegrationError, delivery_worktree_path

    try:
        delivery_worktree_path(db, task_run)
    except IntegrationError as exc:
        raise PreviewError("Preview requires integration of isolated execution outputs.") from exc
    if task_run.state != "completed":
        raise PreviewError("Preview requires a completed TaskRun.")

    task = db.get(Task, task_run.task_id)
    if task is None:
        raise PreviewError(f"Task not found for TaskRun: {task_run.id}")

    incomplete_dependencies: list[str] = []
    for dependency_id in dependency_ids_for_task(task):
        dependency = db.get(Task, dependency_id)
        if dependency is None or dependency.status not in DEPENDENCY_COMPLETE_STATUSES:
            incomplete_dependencies.append(dependency_id)
    if incomplete_dependencies:
        raise PreviewError(
            "Preview blocked by failed prerequisite or incomplete dependency: "
            + ", ".join(incomplete_dependencies)
        )


def _to_stored_preview(artifact: Artifact, preview: Preview) -> StoredPreviewArtifact:
    return StoredPreviewArtifact(
        id=preview.id,
        artifact_id=artifact.id,
        task_run_id=artifact.task_run_id,
        artifact_type=artifact.artifact_type,
        title=artifact.title,
        status=artifact.status,
        port=preview.port,
        url=preview.url,
        command=preview.command,
        process_id=preview.process_id,
        health_status=preview.health_status,
        status_reason=preview.status_reason,
        expires_at=preview.expires_at,
        last_checked_at=preview.last_checked_at,
    )
