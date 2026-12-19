"""Two confirmations: authorize bounded workers, then approve an exact local patch."""

import subprocess
from typing import Annotated, Literal

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException
from pydantic import Field
from sqlmodel import Session as DB

from app import room_coding as coding, run_engine
from app.agent_creation import _digest
from app.bot_usage import BudgetExceeded, require_capacity
from app.dependencies import get_db, get_worktree_service
from app.routes.bot_rooms import Input, find_room, scope
from app.session_push import _consume_review, _issue_review

router = APIRouter(prefix="/sessions/{session_id}/bot-rooms/{room_id}/coding")
ERRORS = (ValueError, OSError, subprocess.SubprocessError)


class Confirm(Input):
    confirm: bool = False
    ticket: str | None = Field(default=None, max_length=100)


class Launch(Confirm):
    version: int = Field(ge=1)
    postId: str
    mode: Literal["split", "compare"]
    members: list[str] = Field(min_length=2, max_length=4)
    assignments: list[Annotated[str, Field(min_length=1, max_length=1200, pattern=r"^[^\x00]+$")]] = Field(
        max_length=4
    )


def check(data, key, value):
    if data.confirm != bool(data.ticket):
        raise ValueError("Confirmation required")
    if not data.confirm:
        return _issue_review(key, _digest(value))
    if _consume_review(key, data.ticket) != _digest(value):
        raise ValueError("Stale confirmation")


@router.post("")
def start(
    session_id: str,
    room_id: str,
    data: Launch,
    background: BackgroundTasks,
    db: DB = Depends(get_db),
    service=Depends(get_worktree_service),
):
    session = scope(db, session_id, write=data.confirm)
    room = find_room(db, session, room_id, data.version)
    try:
        require_capacity(db, session_id, len(data.members))
        proposal = coding.prepare(db, session, room, data, service)
        if ticket := check(data, ("room-code", session_id, room_id), proposal):
            return dict(**proposal, ticket=ticket)
        result = coding.create(db, session, room, proposal)
    except BudgetExceeded as exc:
        raise HTTPException(409, str(exc)) from exc
    except ERRORS as exc:
        db.rollback()
        raise HTTPException(409, "请核对助手、任务分工和项目状态。仅支持干净、空闲的受管项目。") from exc
    run_engine.schedule_task_run_execution(background)
    return result


class Delivery(Confirm):
    runIds: list[str] = Field(min_length=1, max_length=4)


@router.get("/{batch_id}")
def detail(
    session_id: str, room_id: str, batch_id: str, db: DB = Depends(get_db), service=Depends(get_worktree_service)
):
    from app.room_delivery import inspect

    session = scope(db, session_id)
    room = find_room(db, session, room_id)
    try:
        return inspect(db, session, coding.lookup(db, room, batch_id), service)
    except ERRORS as exc:
        raise HTTPException(409, "无法核实本次协作记录。") from exc


@router.post("/{batch_id}/apply")
def apply(
    session_id: str,
    room_id: str,
    batch_id: str,
    data: Delivery,
    db: DB = Depends(get_db),
    service=Depends(get_worktree_service),
):
    from app.room_delivery import proposal
    from app.models import Artifact
    from app.user_code_edits import prepare_edit, apply_edit

    session = scope(db, session_id, write=data.confirm)
    room = find_room(db, session, room_id)
    try:
        batch = coding.lookup(db, room, batch_id)
        if db.get(Artifact, batch["editId"]):
            raise ValueError("Selection already recorded")
        review = proposal(db, session, batch, data.runIds, service)
        if ticket := check(data, ("room-delivery", session_id, room_id, batch_id), review):
            return dict(patch=review["patch"], ticket=ticket)
        proof = review["proof"]
        prepare_edit(db, session_id, proof["sources"][0], batch["editId"], patch=review["patch"], room_proof=proof)
        return apply_edit(db, session_id, batch["editId"])
    except ERRORS as exc:
        db.rollback()
        raise HTTPException(409, "候选、文件或选择已变化，或存在冲突。请刷新核对后再操作。") from exc
