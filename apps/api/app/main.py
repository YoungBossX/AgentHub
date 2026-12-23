import asyncio
from contextlib import AsyncExitStack, asynccontextmanager, suppress
from typing import AsyncIterator

from fastapi import Depends, FastAPI, HTTPException, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.middleware.cors import CORSMiddleware
from sqlmodel import Session as DbSession

from app.config import get_settings, sqlite_path_from_url
from app.maintenance_lease import database_lease
from app.local_request_guard import LocalRequestGuard
from app import automation, operator_tools, remote, mobile
from app.db import engine, init_database
from app.db_migrations import prepare_database, require_current_schema
from app.message_regeneration import recover_interrupted_requests
from app.user_code_edits import recover_user_edits
from app.dependencies import get_db, get_deploy_service, get_preview_service
from app.diffs import collect_task_run_diff
from app.events import EventWriteConflict, list_session_events
from app.ledger import (
    active_agents_for_ledger,
    changed_files_for_ledger,
    refresh_session_ledger,
)
from app.memory_snapshots import MemorySnapshotError
from app.memory_retrieval import MemoryContextBudgetError
from app.mission_trace import build_session_mission_trace
from app.models import SessionExecutionLedger
from app.previews import StoredPreviewArtifact
from app.repositories import get_session
from app.reviews import create_scripted_review_for_task_run
from app.routes import session_events as session_event_routes
from app.routes import task_artifacts as task_artifact_routes
from app.routes import task_runs as task_run_routes
from app.routes.agent_settings import router as agent_settings_router
from app.routes.attachments import router as attachments_router
from app.routes.session_files import router as session_files_router
from app.routes.session_git import router as session_git_router
from app.routes.user_code_edits import router as user_code_edits_router
from app.routes.health import router as health_router
from app.routes.messages import router as messages_router
from app.routes.message_history import router as message_history_router
from app.routes.registries import router as registries_router
from app.routes.sessions import router as sessions_router
from app.routes.targets import router as targets_router
from app.routes.workspaces import router as workspaces_router
from app.routes.bot_home import router as bot_home_router
from app.routes.bot_rooms import router as bot_rooms_router
from app.routes.room_teams import router as room_teams_router
from app.routes.room_threads import router as room_threads_router
from app.routes.room_coding import router as room_coding_router
from app.routes.continuous_turns import router as turns_router
from app.routes.forks import router as forks_router
from app.routes.bot_usage import router as bot_usage_router
from app.routes.skills import router as skills_router
from app.routes.mcp import router as mcp_router
from app.routes.review_repairs import router as review_repairs_router
from app.run_diagnostics import build_session_run_diagnostics_summary
from app.run_engine import (
    adapter_for_type,
    agent_run_request_for,
    interrupt_supervised_task_run,
    schedule_task_run_execution,
    _complete_ready_pipeline_review_tasks,
)
from app.schemas import (
    DeploymentCreateRequest,
    SessionExecutionLedgerResponse,
    SessionMissionTraceResponse,
    SessionRunDiagnosticsSummaryResponse,
)
from app.task_runs import require_task_run_artifact_scope_passed
from app.windows_connection_cleanup import install_windows_connection_cleanup


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    from contextlib import nullcontext
    prepare_database(engine)
    path = sqlite_path_from_url(str(engine.url))
    with database_lease(path, exclusive=False) if path and str(path) != ":memory:" else nullcontext():
        require_current_schema(engine)
        async with _runtime_lifespan():
            yield


@asynccontextmanager
async def _runtime_lifespan() -> AsyncIterator[None]:
    restore_connection_handler = install_windows_connection_cleanup(asyncio.get_running_loop())
    try:
        init_database(seed=True)
        recover_interrupted_requests(engine)
        recover_user_edits(engine)
        from app.group_execution import group_execution_loop

        async with AsyncExitStack() as cleanup:
            for service in (get_preview_service(), get_deploy_service()):
                service.startup()
                cleanup.push_async_callback(asyncio.to_thread, service.shutdown)

            scheduler = asyncio.create_task(automation.schedule(engine))
            cleanup.push_async_callback(_stop_worker, scheduler)
            group_worker = asyncio.create_task(group_execution_loop())
            cleanup.push_async_callback(_stop_worker, group_worker)
            yield
    finally:
        restore_connection_handler()


async def _stop_worker(worker: asyncio.Task) -> None:
    worker.cancel()
    with suppress(asyncio.CancelledError):
        await worker


settings = get_settings()
SESSION_EVENT_POLL_INTERVAL_SECONDS = 1.0
SESSION_EVENT_HEARTBEAT_INTERVAL_SECONDS = 15.0
SESSION_EVENT_HEARTBEAT_FRAME = ": keep-alive\n\n"

LOCAL_FRONTEND_ORIGINS = {
    "http://127.0.0.1:3000",
    "http://localhost:3000",
    settings.frontend_origin,
}


# Compatibility bridges keep established app.main monkeypatch/import surfaces
# working while route ownership lives in focused modules.
task_run_routes.schedule_task_run_execution = (
    lambda background_tasks: schedule_task_run_execution(background_tasks)
)
task_run_routes.interrupt_supervised_task_run = (
    lambda task_run_id: interrupt_supervised_task_run(task_run_id)
)
task_artifact_routes.collect_task_run_diff = (
    lambda *args, **kwargs: collect_task_run_diff(*args, **kwargs)
)
task_artifact_routes.create_scripted_review_for_task_run = (
    lambda *args, **kwargs: create_scripted_review_for_task_run(*args, **kwargs)
)
task_artifact_routes.require_task_run_artifact_scope_passed = (
    lambda *args, **kwargs: require_task_run_artifact_scope_passed(*args, **kwargs)
)
session_event_routes.list_session_events = (
    lambda *args, **kwargs: list_session_events(*args, **kwargs)
)
session_event_routes.session_event_poll_interval_seconds = (
    lambda: SESSION_EVENT_POLL_INTERVAL_SECONDS
)
session_event_routes.session_event_heartbeat_interval_seconds = (
    lambda: SESSION_EVENT_HEARTBEAT_INTERVAL_SECONDS
)
session_event_routes.session_event_heartbeat_frame = (
    lambda: SESSION_EVENT_HEARTBEAT_FRAME
)


app = FastAPI(title=settings.app_name, lifespan=lifespan)


@app.exception_handler(RequestValidationError)
async def request_validation_error(_request: Request, error: RequestValidationError) -> JSONResponse:
    # A model-level error can carry the entire draft, history or provider configuration.
    # Expose the documented field diagnostics without reflecting the input or exception.
    detail = [{key: issue[key] for key in ("type", "loc", "msg")} for issue in error.errors()]
    return JSONResponse(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, content={"detail": detail})


@app.exception_handler(EventWriteConflict)
async def event_write_conflict_handler(_request: Request, _error: EventWriteConflict) -> JSONResponse:
    return JSONResponse(
        status_code=status.HTTP_409_CONFLICT,
        content={"detail": "Event write is busy; retry using a fresh database transaction.",
                 "code": EventWriteConflict.code},
    )


@app.exception_handler(MemoryContextBudgetError)
async def memory_budget_error_handler(
    _request: Request, error: MemoryContextBudgetError
) -> JSONResponse:
    return JSONResponse(
        status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
        content={"detail": error.message, "code": error.error_code},
    )


@app.exception_handler(MemorySnapshotError)
async def memory_snapshot_error_handler(
    _request: Request, _error: MemorySnapshotError
) -> JSONResponse:
    return JSONResponse(
        status_code=status.HTTP_409_CONFLICT,
        content={
            "detail": "Memory snapshot is unavailable or invalid; explicitly refresh the session snapshot before retrying.",
            "code": "MEMORY_SNAPSHOT_INVALID",
        },
    )


app.add_middleware(LocalRequestGuard, frontend_origins=LOCAL_FRONTEND_ORIGINS)
app.add_middleware(
    CORSMiddleware,
    allow_origins=sorted(LOCAL_FRONTEND_ORIGINS),
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["*"],
)
app.include_router(health_router)
app.include_router(agent_settings_router)
app.include_router(registries_router)
app.include_router(messages_router)
app.include_router(message_history_router)
app.include_router(attachments_router)
app.include_router(remote.router)
app.include_router(mobile.router)
app.include_router(operator_tools.router)
app.include_router(automation.router)
app.include_router(session_files_router)
app.include_router(session_git_router)
app.include_router(user_code_edits_router)
app.include_router(sessions_router)
app.include_router(targets_router)
app.include_router(workspaces_router)
app.include_router(bot_home_router)
app.include_router(bot_rooms_router)
app.include_router(forks_router)
app.include_router(room_teams_router)
app.include_router(room_threads_router)
app.include_router(room_coding_router)
app.include_router(turns_router)
app.include_router(bot_usage_router)
app.include_router(skills_router)
app.include_router(mcp_router)
app.include_router(review_repairs_router)
app.include_router(task_run_routes.router)
app.include_router(task_artifact_routes.router)
app.include_router(session_event_routes.router)


def ledger_response(
    ledger: SessionExecutionLedger,
) -> SessionExecutionLedgerResponse:
    return SessionExecutionLedgerResponse(
        id=ledger.id,
        sessionId=ledger.session_id,
        currentGoal=ledger.current_goal,
        activeAgents=active_agents_for_ledger(ledger),
        latestTaskId=ledger.latest_task_id,
        latestTaskRunId=ledger.latest_task_run_id,
        latestDiffArtifactId=ledger.latest_diff_artifact_id,
        latestChangedFiles=changed_files_for_ledger(ledger),
        latestPreviewId=ledger.latest_preview_id,
        latestPreviewUrl=ledger.latest_preview_url,
        latestPreviewHealth=ledger.latest_preview_health,
        latestDeploymentId=ledger.latest_deployment_id,
        latestDeploymentProvider=ledger.latest_deployment_provider,
        latestDeploymentStatus=ledger.latest_deployment_status,
        lastSuccessfulAdapter=ledger.last_successful_adapter,
        summaryMd=ledger.summary_md,
        updatedAt=ledger.updated_at,
    )


@app.get(
    "/sessions/{session_id}/ledger",
    response_model=SessionExecutionLedgerResponse,
)
def read_session_execution_ledger(
    session_id: str,
    db: DbSession = Depends(get_db),
) -> SessionExecutionLedgerResponse:
    if get_session(db, session_id) is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Session not found")
    return ledger_response(refresh_session_ledger(db, session_id))


@app.get(
    "/sessions/{session_id}/mission-trace",
    response_model=SessionMissionTraceResponse,
)
def read_session_mission_trace(
    session_id: str,
    db: DbSession = Depends(get_db),
) -> SessionMissionTraceResponse:
    if get_session(db, session_id) is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Session not found")
    return build_session_mission_trace(db, session_id)


@app.get(
    "/sessions/{session_id}/run-diagnostics-summary",
    response_model=SessionRunDiagnosticsSummaryResponse,
)
def read_session_run_diagnostics_summary(
    session_id: str,
    db: DbSession = Depends(get_db),
) -> SessionRunDiagnosticsSummaryResponse:
    if get_session(db, session_id) is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Session not found")
    return build_session_run_diagnostics_summary(db, session_id)


# Compatibility exports for tests and existing internal callers.
task_run_response = task_run_routes.task_run_response
collect_diff_for_task_run = task_artifact_routes.collect_diff_for_task_run
create_review_for_task_run = task_artifact_routes.create_review_for_task_run
start_preview_for_task_run = task_artifact_routes.start_preview_for_task_run
create_mock_deployment_for_preview = (
    task_artifact_routes.create_mock_deployment_for_preview
)
_require_artifact_scope_passed = task_artifact_routes._require_artifact_scope_passed
stream_session_events = session_event_routes.stream_session_events
