import subprocess
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, ConfigDict, Field
from sqlmodel import Session as DbSession

from app import session_commit_message, session_git, session_github, session_merge, session_push, session_remote
from app.dependencies import get_db, get_worktree_service
from app.models import Session
from app.user_code_edits import _reserve
from app.user_patch import UserPatchConflict
from app.worktrees import WorktreeError, WorktreeService

router = APIRouter(prefix="/sessions/{session_id}/git", tags=["session-git"])


class GitAction(BaseModel):
    model_config = ConfigDict(extra="forbid")
    action: Literal["stage", "unstage", "create", "switch", "commit"]
    value: str = Field(min_length=1, max_length=1024)
    revision: str = Field(pattern=r"^[a-f0-9]{64}$")
    confirm: bool = Field(strict=True)


class RemoteAction(BaseModel):
    model_config = ConfigDict(extra="forbid")
    action: Literal["preview", "push"]
    remote: str = Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9_-]{0,39}$")
    repository: str = Field(min_length=3, max_length=146)
    revision: str = Field(pattern=r"^[a-f0-9]{64}$")
    ticket: str | None = Field(default=None, pattern=r"^[a-f0-9]{64}$")
    confirm: bool = Field(strict=True)


class CommitMessageRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    action: Literal["preview", "generate"]
    revision: str = Field(pattern=r"^[a-f0-9]{64}$")
    ticket: str | None = Field(default=None, pattern=r"^[a-f0-9]{64}$")
    confirm: bool


class GitHubDestination(BaseModel):
    model_config = ConfigDict(extra="forbid")
    remote: str = Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9_-]{0,39}$")
    repository: str = Field(min_length=3, max_length=146)
    revision: str = Field(pattern=r"^[a-f0-9]{64}$")
    confirm: bool = Field(strict=True)


class GitHubQuery(GitHubDestination):
    runId: int | None = Field(default=None, strict=True, ge=1, le=2**53-1)


class PullRequest(GitHubDestination):
    action: Literal["preview", "create"]
    base: str = Field(pattern=r"^[a-zA-Z0-9][a-zA-Z0-9._/-]{0,99}$")
    title: str = Field(min_length=1, max_length=140)
    description: str = Field(min_length=1, max_length=4000)
    ticket: str | None = Field(default=None, pattern=r"^[a-f0-9]{64}$")


class Resolution(BaseModel):
    model_config = ConfigDict(extra="forbid")
    choice: Literal["ours", "theirs", "manual"]
    text: str | None = Field(default=None, max_length=524288)


class MergeAction(BaseModel):
    model_config = ConfigDict(extra="forbid")
    action: Literal["preview", "apply"]
    source: str | None = Field(default=None, pattern=r"^[a-z][a-z0-9_-]{0,39}$")
    remote: str | None = Field(default=None, pattern=r"^[A-Za-z0-9][A-Za-z0-9_-]{0,39}$")
    repository: str | None = Field(default=None, min_length=3, max_length=146)
    revision: str = Field(pattern=r"^[a-f0-9]{64}$")
    ticket: str | None = Field(default=None, pattern=r"^[a-f0-9]{64}$")
    decisions: dict[str, Resolution] = Field(default_factory=dict, max_length=32)
    confirm: bool = Field(strict=True)


def _call(session_id, db, worktrees, request=None):
    try:
        if isinstance(request, GitAction):
            _reserve(db, session_id)
        session = db.get(Session, session_id)
        if not session:
            raise HTTPException(status_code=404, detail="找不到会话。")
        if not request:
            snapshot, root, _, _ = session_git.inspect(session, worktrees)
            return {**snapshot, "remotes": {} if snapshot.get("project") else session_remote.destinations(root)}
        if session.session_type == "project" and not isinstance(request, GitAction):
            raise session_git.GitConflict("独立项目支持本地分支与补丁导出。")
        if isinstance(request, CommitMessageRequest):
            return session_commit_message.suggest(db, session, worktrees, request)
        if isinstance(request, PullRequest):
            return session_github.draft_pull(db, session, worktrees, request)
        if isinstance(request, GitHubQuery):
            return session_github.activity(db, session, worktrees, request)
        if isinstance(request, MergeAction):
            return session_merge.integrate(db, session_id, worktrees, request)
        if isinstance(request, RemoteAction):
            return session_push.publish(db, session_id, worktrees, request)
        session_git.apply(db, session, worktrees, request)
        db.commit()
        return {"ok": True}
    except session_git.GitConflict as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except UserPatchConflict as exc:
        raise HTTPException(status_code=409, detail="会话正在执行任务或等待操作，请稍后刷新。") from exc
    except (OSError, ValueError, WorktreeError, subprocess.SubprocessError) as exc:
        raise HTTPException(status_code=409, detail="会话工作树或 Git 操作不可用，请刷新并检查本地状态。") from exc
    finally:
        if request:
            db.rollback()


@router.get("")
def status(session_id: str, response: Response, db: DbSession = Depends(get_db),
           worktrees: WorktreeService = Depends(get_worktree_service)):
    response.headers["Cache-Control"] = "no-store"
    return _call(session_id, db, worktrees)


@router.post("")
def change(session_id: str, request: GitAction, db: DbSession = Depends(get_db),
           worktrees: WorktreeService = Depends(get_worktree_service)):
    return _call(session_id, db, worktrees, request)


@router.post("/commit-message")
def commit_message(session_id: str, request: CommitMessageRequest, response: Response,
                   db: DbSession = Depends(get_db), worktrees: WorktreeService = Depends(get_worktree_service)):
    response.headers["Cache-Control"] = "no-store"
    return _call(session_id, db, worktrees, request)


@router.post("/remote")
def remote(session_id: str, request: RemoteAction, response: Response, db: DbSession = Depends(get_db),
           worktrees: WorktreeService = Depends(get_worktree_service)):
    response.headers["Cache-Control"] = "no-store"
    return _call(session_id, db, worktrees, request)


@router.post("/merge")
def merge(session_id: str, request: MergeAction, response: Response, db: DbSession = Depends(get_db),
          worktrees: WorktreeService = Depends(get_worktree_service)):
    response.headers["Cache-Control"] = "no-store"
    return _call(session_id, db, worktrees, request)


@router.post("/github/pulls")
def draft_pull(session_id: str, request: PullRequest, response: Response, db: DbSession = Depends(get_db),
               worktrees: WorktreeService = Depends(get_worktree_service)):
    response.headers["Cache-Control"] = "no-store"
    return _call(session_id, db, worktrees, request)


@router.post("/github")
def github(session_id: str, request: GitHubQuery, response: Response, db: DbSession = Depends(get_db),
           worktrees: WorktreeService = Depends(get_worktree_service)):
    response.headers["Cache-Control"] = "no-store"
    return _call(session_id, db, worktrees, request)
