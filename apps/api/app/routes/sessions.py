import subprocess
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.responses import Response
from pydantic import BaseModel, StrictBool
from sqlalchemy import func, update
from sqlmodel import Session as DbSession

from app.dependencies import get_db, get_worktree_service
from app.managed_projects import PREFIX, create_project, export_patch
from app.memory_snapshots import (
    MemorySnapshotError,
    create_memory_snapshot,
    ensure_session_memory_snapshot,
    refresh_session_memory_snapshot,
)
from app.models import Session as AgentHubSession
from app.models import utc_now
from app.repositories import (
    get_session,
    get_workspace,
    list_workspace_sessions,
    next_session_title,
    persist_session,
)
from app.schemas import (
    SessionCreateRequest,
    SessionDeleteRequest,
    SessionResponse,
    SessionTargetSelectionRequest,
    SessionUpdateRequest,
    SessionOrganizationRequest,
)
from app.session_deletion import delete_session_records
from app.session_repository import managed_head
from app.user_code_edits import _idle
from app.user_edit_fences import pending_user_edit
from app.user_patch import UserPatchConflict
from app.source_archive import DEMO_FILES, source_archive
from app.target_registry import TargetRegistryError, get_target_for_workspace
from app.worktrees import WorktreeError, WorktreeService

router = APIRouter()


@router.get("/workspaces/{workspace_id}/activity")
def activity(workspace_id: str, response: Response, db: DbSession = Depends(get_db)):
    from app.workspace_activity import workspace_activity
    if get_workspace(db, workspace_id) is None:
        raise HTTPException(404, "Workspace not found")
    response.headers["Cache-Control"] = "no-store"
    return workspace_activity(db, workspace_id)


@router.get(
    "/workspaces/{workspace_id}/sessions",
    response_model=list[SessionResponse],
)
def read_workspace_sessions(
    workspace_id: str,
    view: Literal["active", "archived", "all"] = "active",
    db: DbSession = Depends(get_db),
) -> list[AgentHubSession]:
    if get_workspace(db, workspace_id) is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Workspace not found")
    return list_workspace_sessions(db, workspace_id, view=view)


@router.post(
    "/workspaces/{workspace_id}/sessions",
    response_model=SessionResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_workspace_session(
    workspace_id: str,
    request: SessionCreateRequest,
    db: DbSession = Depends(get_db),
    worktrees: WorktreeService = Depends(get_worktree_service),
) -> AgentHubSession:
    workspace = get_workspace(db, workspace_id)
    if workspace is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Workspace not found")

    now = utc_now()
    session = AgentHubSession(
        workspace_id=workspace.id,
        title=request.title or next_session_title(db, workspace.id),
        session_type="demo",
        bound_branch=workspace.default_branch,
        memory_snapshot_id=create_memory_snapshot(
            db,
            workspace_id=workspace.id,
            reason="session_create",
        ).id,
        worktree_path=str(worktrees.session_path(workspace.id, "")),
        status="active",
        last_message_at=now,
        created_at=now,
        updated_at=now,
    )
    try:
        worktree_path = worktrees.create_session_worktree(workspace, session.id)
    except WorktreeError as exc:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Could not create session worktree: {exc}",
        ) from exc

    session.worktree_path = str(worktree_path)
    return persist_session(db, session)


class ProjectImport(BaseModel, extra="forbid"):
    confirm: StrictBool


class ProjectPatch(BaseModel, extra="forbid"):
    head: str


@router.post("/workspaces/{workspace_id}/external-targets/{target_id}/session",
             response_model=SessionResponse, status_code=201)
def import_project(workspace_id: str, target_id: str, request: ProjectImport, db: DbSession = Depends(get_db),
                   worktrees: WorktreeService = Depends(get_worktree_service)):
    workspace = get_workspace(db, workspace_id)
    if not workspace:
        raise HTTPException(404, "找不到工作区。")
    if not request.confirm:
        raise HTTPException(409, "请确认创建独立项目快照。")
    try:
        session = create_project(db, worktrees, workspace, target_id)
        session.memory_snapshot_id = create_memory_snapshot(db, workspace_id=workspace.id, reason="session_create").id
        return persist_session(db, session)
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        raise HTTPException(409, "请检查项目类型、独立 Git 仓库与授权路径。最多导入 2,048 个候选文件、合计 16 MiB。") from exc


@router.post("/sessions/{session_id}/project-patch", response_class=Response)
def project_patch(session_id: str, request: ProjectPatch, db: DbSession = Depends(get_db),
                  worktrees: WorktreeService = Depends(get_worktree_service)):
    session = get_session(db, session_id)
    if not session:
        raise HTTPException(404, "找不到会话。")
    try:
        patch = export_patch(db, session, worktrees, request.head)
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        raise HTTPException(409, "请刷新并核对项目提交、文件范围和补丁大小。") from exc
    return Response(patch, media_type="text/x-patch", headers={
        "Content-Disposition": f'attachment; filename="project-{session.id}.patch"', "Cache-Control": "no-store"})


@router.get("/sessions/{session_id}/terminal-context")
def terminal_context(
    session_id: str,
    response: Response,
    db: DbSession = Depends(get_db),
    worktrees: WorktreeService = Depends(get_worktree_service),
):
    """Validate the starting directory only. There is no HTTP shell or input channel."""
    session = get_session(db, session_id)
    if not session:
        raise HTTPException(404, "找不到会话。")
    if session.session_type not in ("demo", "project") or session.archived_at or pending_user_edit(db, session_id):
        raise HTTPException(409, "当前会话不支持打开终端。")
    try:
        _idle(db, session_id)
        root, head, _ = managed_head(session, worktrees)
    except (OSError, ValueError, UserPatchConflict, WorktreeError, subprocess.SubprocessError) as exc:
        raise HTTPException(409, "工作树不可用或会话正在执行任务。") from exc
    response.headers["Cache-Control"] = "no-store"
    return {"sessionId": session.id, "workspaceId": session.workspace_id, "cwd": str(root), "head": head}


@router.get("/sessions/{session_id}", response_model=SessionResponse)
def read_session(
    session_id: str,
    db: DbSession = Depends(get_db),
) -> AgentHubSession:
    session = get_session(db, session_id)
    if session is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Session not found")
    ensure_session_memory_snapshot(db, session)
    return session


@router.post("/sessions/{session_id}/memory-snapshot/refresh", response_model=SessionResponse)
def refresh_memory_snapshot_for_session(
    session_id: str,
    db: DbSession = Depends(get_db),
) -> AgentHubSession:
    session = get_session(db, session_id)
    if session is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Session not found")
    try:
        refresh_session_memory_snapshot(db, session_id)
    except MemorySnapshotError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    refreshed = get_session(db, session_id)
    if refreshed is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Session not found")
    return refreshed


@router.delete("/sessions/{session_id}", status_code=204)
def delete_session(session_id: str, request: SessionDeleteRequest, db: DbSession = Depends(get_db)) -> Response:
    delete_session_records(db, session_id, request)
    return Response(status_code=204)


@router.patch("/sessions/{session_id}", response_model=SessionResponse)
def update_session(
    session_id: str,
    request: SessionUpdateRequest,
    db: DbSession = Depends(get_db),
) -> AgentHubSession:
    session = get_session(db, session_id)
    if session is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Session not found")

    if request.title is not None:
        session.title = request.title
    if request.status is not None:
        session.status = request.status

    return persist_session(db, session)


@router.patch("/sessions/{session_id}/organization", response_model=SessionResponse)
def organize_session(session_id: str, request: SessionOrganizationRequest, db: DbSession = Depends(get_db)) -> AgentHubSession:
    if request.archived:
        from app.room_teams import require_inactive
        from app.user_code_edits import _reserve
        _reserve(db, session_id)
        require_inactive(db, session_id)
        # Never revive old paid follow-ups on a quick archive/restore.
        from app.models import BotTurnQueue
        db.execute(update(BotTurnQueue).where(BotTurnQueue.id == session_id, BotTurnQueue.status == "waiting")
                   .values(status="paused", version=BotTurnQueue.version + 1))
    session = get_session(db, session_id)
    if session is None:
        raise HTTPException(status_code=404, detail="Session not found")
    now = utc_now()
    changes = {}
    for field, column in [("pinned", AgentHubSession.pinned_at), ("archived", AgentHubSession.archived_at)]:
        if field in request.model_fields_set:
            changes[column.key] = func.coalesce(column, now) if getattr(request, field) else None
    # Column updates avoid overwriting a concurrent execution or organization edit.
    db.execute(update(AgentHubSession).where(AgentHubSession.id == session_id).values(**changes).execution_options(synchronize_session=False))
    db.commit()
    db.refresh(session)
    return session


@router.patch("/sessions/{session_id}/target-selection", response_model=SessionResponse)
def update_session_target_selection(
    session_id: str,
    request: SessionTargetSelectionRequest,
    db: DbSession = Depends(get_db),
) -> AgentHubSession:
    session = get_session(db, session_id)
    if session is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Session not found")

    if session.session_type == "project" or any(
        value and value.startswith(PREFIX) for value in (request.frontend_target_id, request.backend_target_id)
    ):
        raise HTTPException(409, "独立项目固定使用本会话的工作目录。")
    if request.frontend_target_id is not None:
        _validate_session_target(
            db,
            session.workspace_id,
            request.frontend_target_id,
            expected_type="frontend",
        )
        session.active_frontend_target_id = request.frontend_target_id
    if request.backend_target_id is not None:
        _validate_session_target(
            db,
            session.workspace_id,
            request.backend_target_id,
            expected_type="backend",
        )
        session.active_backend_target_id = request.backend_target_id

    return persist_session(db, session)


def _validate_session_target(
    db: DbSession,
    workspace_id: str,
    target_id: str,
    *,
    expected_type: str,
) -> None:
    try:
        target = get_target_for_workspace(db, workspace_id, target_id)
    except TargetRegistryError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        ) from exc
    if target.type != expected_type:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Target {target_id} is not a {expected_type} target.",
        )


@router.post(
    "/sessions/{session_id}/source-archive/{target_id}",
    response_class=Response,
    responses={200: {"content": {"application/zip": {"schema": {"type": "string", "format": "binary"}}}}},
)
def download_source_archive(
    session_id: str,
    target_id: str,
    db: DbSession = Depends(get_db),
    worktrees: WorktreeService = Depends(get_worktree_service),
) -> Response:
    session = get_session(db, session_id)
    if session is None or target_id not in DEMO_FILES:
        raise HTTPException(status_code=404, detail="Session or source target not found.")
    try:
        head, content = source_archive(session, worktrees, target_id)
    except (OSError, ValueError, WorktreeError, subprocess.SubprocessError) as exc:
        raise HTTPException(status_code=409, detail="Committed demo snapshot unavailable.") from exc
    return Response(content, media_type="application/zip", headers={
        "Content-Disposition": f'attachment; filename="{target_id}-{head}.zip"',
        "Cache-Control": "no-store",
        "X-Content-Type-Options": "nosniff",
    })
