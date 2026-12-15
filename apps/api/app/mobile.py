"""Short-lived, single-session mobile grants. The desktop alone issues and revokes."""
import hashlib
import secrets
import threading
import time
from datetime import datetime, timezone
from typing import Literal

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Response
from pydantic import Field
from sqlalchemy import func
from sqlmodel import select

from app.dependencies import get_db
from app.mobile_dispatch import request_start
from app.models import Artifact, Diff, Session, Task, TaskRun
from app.operations import Strict, options
from app.operator_tools import checked
from app.pairing_qr import matrix
from app.routes import messages, task_runs
from app.schemas import ApprovalDecisionRequest, MessageCreateRequest

router = APIRouter(prefix="/mobile")
lock = threading.Lock()
grants = {}


def _permitted(db, session):
    if session.session_type == "project":
        from app.managed_projects import project_target
        try:
            project_target(db, session)
        except ValueError:
            return False
        return True
    return session.session_type == "demo"


def require_session(db, sid):
    session = db.get(Session, sid)
    if not session or session.archived_at or sid not in options().mobile or not _permitted(db, session):
        raise HTTPException(403)
    return session


@router.get("")
def available(db=Depends(get_db)):
    return [{"id": row.id, "title": row.title} for row in db.exec(select(Session).where(
        Session.id.in_(options().mobile), Session.archived_at.is_(None))) if _permitted(db, row)]


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


@router.post("/desktop/{sid}/{action}")
def desktop(sid: str, action: Literal["pair", "revoke"], response: Response, db=Depends(get_db)):
    response.headers["Cache-Control"] = "no-store"
    with lock:
        grants.pop(sid, None)
        if action == "revoke":
            return {"revoked": True}
        require_session(db, sid)
        code = secrets.token_urlsafe(24)
        grants[sid] = ("pair", digest(code), time.monotonic() + 120)
        return {"qr": matrix("http://127.0.0.1:8765/#" + code)}


def safe_text(value):
    try:
        return checked(value)
    except HTTPException:
        return "敏感内容已隐藏"


def describe(db, run):
    approval = task_runs.latest_approval_request(db, run)
    if approval:
        info = approval.model_dump_json(by_alias=True, exclude_none=True)
        if len(info) <= 2048 and safe_text(info) == info:
            if approval.expires_at:
                try:
                    end = datetime.fromisoformat(approval.expires_at)
                    if end.tzinfo is None or end <= datetime.now(timezone.utc):
                        return None
                except ValueError:
                    return None
            return info
    return None


def revision(run, approval):
    return digest(f"{run.id}/{run.updated_at}/{run.state}/{approval}")


def progress(db, session, limit=12, *, message=None):
    query = select(Task, TaskRun).outerjoin(TaskRun, TaskRun.task_id == Task.id).where(Task.session_id == session.id)
    if message:
        query = query.where(Task.created_by_message_id == message)
    rows = db.exec(query.order_by(func.coalesce(TaskRun.updated_at, Task.updated_at).desc(), Task.id).limit(limit)).all()
    items = []
    for task, run in rows:
        patch, approval = "", None
        if run:
            approval = describe(db, run)
            patch = db.exec(select(func.substr(Diff.patch_text, 1, 6001)).join(Artifact, Diff.artifact_id == Artifact.id)
                            .where(Artifact.task_run_id == run.id, Artifact.artifact_type == "diff",
                                   Artifact.status == "ready").order_by(Artifact.created_at.desc()).limit(1)).first() or ""
        items.append({"title": safe_text(task.title[:200]), "state": run.state if run else task.status,
                      "run": run.id if run else None, "revision": revision(run, approval) if run else None,
                      "approval": approval, "diff": safe_text(patch[:6000] + ("\n… 已截断" if len(patch) > 6000 else ""))})
    return items


class Action(Strict):
    token: str = Field(min_length=24, max_length=100)
    action: Literal["pair", "progress", "send", "approve", "deny", "interrupt"]
    run: str = Field(default="", max_length=64)
    revision: str = Field(default="", max_length=64)
    text: str = Field(default="", max_length=2000)
    confirmed: bool = False


@router.post("/action")
def perform(request: Action, background: BackgroundTasks, response: Response, db=Depends(get_db)):
    response.headers["Cache-Control"] = "no-store"
    action = request.action
    kind = "pair" if action == "pair" else "access"
    with lock:
        sid = next((s for s, (stage, value, expiry) in grants.items() if stage == kind
                    and expiry > time.monotonic() and secrets.compare_digest(value, digest(request.token))), None)
        if not sid:
            raise HTTPException(403)
        session = require_session(db, sid)
        if action == "pair":
            token = secrets.token_urlsafe(32)
            grants[sid] = ("access", digest(token), time.monotonic() + 1800)
            return {"token": token}
    if action == "progress":
        return {"session": safe_text(session.title), "items": progress(db, session)}
    if not request.confirmed:
        raise HTTPException(403)
    if action == "send":
        if not request.text.strip():
            raise HTTPException(400)
        sent = messages.create_message(sid, MessageCreateRequest(contentMd=checked(request.text)), background, db)
        planned = db.exec(select(Task).where(Task.session_id == sid, Task.created_by_message_id == sent.id)).all()
        dispatch = request_start(db, planned[0]) if len(planned) == 1 else None
        if dispatch == "queued":
            messages.schedule_task_run_execution(background)
        return {"sent": sent.id, "planned": len(planned), "dispatch": dispatch}
    if action in ("approve", "deny"):
        # Acquire SQLite's write lock before comparing the exact approval shown on the phone.
        db.rollback()
        db.connection().exec_driver_sql("BEGIN IMMEDIATE")
        require_session(db, sid)
    run = db.get(TaskRun, request.run)
    if not run or db.get(Task, run.task_id).session_id != sid:
        raise HTTPException(404)
    approval = describe(db, run)
    if request.revision != revision(run, approval):
        raise HTTPException(409)
    if action == "interrupt":
        task_runs.interrupt_existing_task_run(run.id, db)
    elif not approval:
        raise HTTPException(409)
    elif action == "approve":
        task_runs.approve_existing_task_run(run.id, db)
    else:
        task_runs.deny_existing_task_run(run.id, ApprovalDecisionRequest(reason="手机拒绝"), db)
    return {"ok": True}
