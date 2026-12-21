"""Only desktop operator actions can enqueue or resume new direct turns."""

from typing import Literal

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException
from pydantic import Field
from sqlmodel import Session as DB

from app.continuous_turns import update_queue, view
from app.dependencies import get_db
from app.models import BotTurnQueue
from app.routes.bot_rooms import Input, scope

router = APIRouter(prefix="/sessions/{session_id}/turns")


class Change(Input):
    action: Literal["add", "priority", "edit", "remove", "up", "down", "pause", "resume", "steer"]
    version: int = Field(ge=0)
    runId: str = Field(min_length=1, max_length=64)
    id: str | None = Field(default=None, max_length=64)
    text: str = Field(default="", max_length=2000, pattern=r"^[^\x00]*$")


@router.get("")
def queue(session_id: str, db: DB = Depends(get_db)):
    return view(db, scope(db, session_id), db.get(BotTurnQueue, session_id))


@router.post("")
def edit(session_id: str, data: Change, db: DB = Depends(get_db)):
    return update_queue(db, scope(db, session_id, write=True), data)


class Handoff(Input):
    runId: str = Field(min_length=1, max_length=64)
    recipientId: str = Field(min_length=1, max_length=64)
    text: str = Field(min_length=1, max_length=2000, pattern=r"^[^\x00]+$")
    confirm: bool = False
    ticket: str | None = Field(default=None, max_length=100)


@router.post("/handoff")
def handoff(session_id: str, data: Handoff, background: BackgroundTasks, db: DB = Depends(get_db)):
    from sqlalchemy.exc import InvalidRequestError
    from app import run_engine
    from app.continuous_turns import direct_request, instruction, latest, stage_direct
    from app.models import Session
    from app.routes.room_coding import check
    from app.task_run_scope import TaskRunScopeError
    from app.turn_handoff import prepare
    from app.user_code_edits import _idle
    from app.user_patch import UserPatchConflict

    session = scope(db, session_id, write=data.confirm)
    source = latest(db, session_id)
    row = db.get(BotTurnQueue, session_id)
    if not source or source.id != data.runId or (row and row.status != "empty"):
        raise HTTPException(409, "请先处理追问队列并刷新最近一轮。")
    try:
        _idle(db, session_id)
        text = instruction(data.text)
        target, report, proof = prepare(db, session, source, data.recipientId, text)
        if not data.confirm:
            _, decision = direct_request(target, text)
            if not decision.allows_rule_mutation:
                hint = "仅需审查时，请选择只读评审助手。" if decision.request_type == "review" else "请写明要改的内容，多项任务请分开提交。"
                raise HTTPException(400, "编码交接需要一项明确的代码修改。" + hint)
        ticket = check(data, ("direct-handoff", session_id, source.id, data.recipientId), proof)
        if ticket:
            return dict(ticket=ticket, report=report)
        with DB(bind=db.connection(), join_transaction_mode="create_savepoint") as child:
            run = stage_direct(
                child, child.get(Session, session_id), target, text, native="new", evidence=proof
            )
            run_id = run.id
        db.commit()
    except (
        ValueError,
        KeyError,
        OSError,
        TypeError,
        InvalidRequestError,
        UserPatchConflict,
        TaskRunScopeError,
    ) as exc:
        db.rollback()
        raise HTTPException(409, "交接已失效或无法派发，请核对最新差异、执行范围与用量。") from exc
    run_engine.schedule_task_run_execution(background)
    return dict(runId=run_id)
