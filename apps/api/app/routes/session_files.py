import subprocess
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlmodel import Session as DbSession

from app import session_files
from app.dependencies import get_db, get_worktree_service
from app.models import Session
from app.user_patch import MAX_FILE_BYTES, UserPatchConflict
from app.worktrees import WorktreeError, WorktreeService

router = APIRouter(prefix="/sessions/{session_id}/files", tags=["session-files"])


class Browse(BaseModel):
    model_config = ConfigDict(extra="forbid")
    path: str | None = Field(default=None, min_length=1, max_length=512)


class Proposal(BaseModel):
    model_config = ConfigDict(extra="forbid")
    action: Literal["create", "edit", "copy", "move", "delete"]
    path: str = Field(min_length=1, max_length=512)
    destination: str | None = Field(default=None, min_length=1, max_length=512)
    head: str = Field(pattern=r"^(?:[a-f0-9]{40}|[a-f0-9]{64})$")
    sha256: str | None = Field(default=None, pattern=r"^[a-f0-9]{64}$")
    sourceArtifactId: str = Field(min_length=1, max_length=64)
    operationId: str = Field(min_length=36, max_length=36)
    content: str | None = Field(default=None, max_length=MAX_FILE_BYTES)

    @model_validator(mode="after")
    def operation_fields(self):
        if ((self.action in ("copy", "move")) != (self.destination is not None)
                or (self.action in ("create", "edit")) != (self.content is not None)
                or (self.action == "create") != (self.sha256 is None)):
            raise ValueError("Invalid file operation fields.")
        return self


def _call(session_id, request, response, db, worktrees):
    session = db.get(Session, session_id)
    if not session:
        raise HTTPException(404, "找不到会话。")
    response.headers["Cache-Control"] = "no-store"
    try:
        if isinstance(request, Proposal):
            return session_files.prepare(db, session, worktrees, request)
        return session_files.browse(db, session, worktrees, request.path)
    except UserPatchConflict as exc:
        db.rollback()
        raise HTTPException(409, "文件版本或来源有变化、目标已存在或会话正在执行，请刷新后核对。") from exc
    except (ValueError, OSError, WorktreeError, subprocess.SubprocessError) as exc:
        db.rollback()
        raise HTTPException(409, "无法访问该 Demo 工作树或文件，请核对目录、范围、内容和大小限制。") from exc


@router.post("")
def browse(session_id: str, request: Browse, response: Response, db: DbSession = Depends(get_db),
           worktrees: WorktreeService = Depends(get_worktree_service)):
    return _call(session_id, request, response, db, worktrees)


@router.post("/prepare")
def prepare(session_id: str, request: Proposal, response: Response, db: DbSession = Depends(get_db),
            worktrees: WorktreeService = Depends(get_worktree_service)):
    return _call(session_id, request, response, db, worktrees)
