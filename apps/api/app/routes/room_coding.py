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
from app.execution_worktrees import ExecutionPathTooLong
from app.routes.bot_rooms import Input, find_room, scope
from app.session_push import _consume_review, _issue_review

router = APIRouter(prefix="/sessions/{session_id}/bot-rooms/{room_id}/coding")
ERRORS = (ValueError, OSError, subprocess.SubprocessError)


def _queue_error(error, fallback):
    # Only the fixed path-length diagnostic is safe to expose from task creation.
    if isinstance(error.__cause__, ExecutionPathTooLong):
        return HTTPException(409, str(error.__cause__))
    return HTTPException(409, fallback)


class Confirm(Input):
    confirm: bool = False
    ticket: str | None = Field(default=None, max_length=100)


class Launch(Confirm):
    version: int = Field(ge=1)
    postId: str
    mode: Literal["split", "compare"]
    assistance: bool = False
    includeWorking: bool = False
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
        proposal = coding.prepare(db, session, room, data, service)
        require_capacity(db, session_id, proposal["maxCalls"])
        if ticket := check(data, ("room-code", session_id, room_id), proposal):
            return dict(**proposal, ticket=ticket)
        result = coding.create(db, session, room, proposal)
    except BudgetExceeded as exc:
        raise HTTPException(409, str(exc)) from exc
    except ERRORS as exc:
        db.rollback()
        raise _queue_error(exc, "请核对助手、分工和空闲的受管项目。已有修改时请勾选带入改动，只支持已有受管文本的未暂存修改。") from exc
    run_engine.schedule_task_run_execution(background)
    return result


class Delivery(Confirm):
    runIds: list[str] = Field(min_length=1, max_length=4)


class Help(Confirm):
    runId: str
    action: Literal["reply", "stop"]
    text: str = Field(default="", max_length=1200, pattern=r"^[^\x00]*$")


@router.post("/{batch_id}/help")
def help_writer(session_id: str, room_id: str, batch_id: str, data: Help, background: BackgroundTasks,
                db: DB = Depends(get_db)):
    from app import room_assistance as assist

    session = scope(db, session_id, write=data.confirm)
    room = find_room(db, session, room_id)
    try:
        row = coding.batch_row(db, room, batch_id)
        batch = coding.lookup(db, room, batch_id)
        item = next((i for i in batch["items"] if i["runId"] == data.runId), None)
        if not item or not assist.waiting(item):
            raise ValueError("No pending request")
        reply = data.action == "reply"
        if reply:
            if item["help"]["state"] != "user" or not data.text.strip():
                raise ValueError("Not a user request")
            require_capacity(db, session_id)
            assist.validate(db, session, room, item)
            coding.safe(data.text)
        value = dict(item=item, action=data.action, text=data.text)
        if ticket := check(data, ("room-answer", session_id, room_id, batch_id), value):
            return dict(**value, ticket=ticket)
        if reply:
            assist.resume(db, batch, item, data.text.strip())
        else:
            item["help"]["state"] = "stopped"
        coding.save_batch(row, batch)
        db.commit()
        if reply:
            run_engine.schedule_task_run_execution(background)
        return dict(state=item["help"]["state"])
    except ERRORS as exc:
        db.rollback()
        raise _queue_error(exc, "协作问题已变化或额度不足，请核对分支进度。") from exc


class Repair(Confirm):
    runId: str
    memberId: str
    assignment: str = Field(min_length=1, max_length=1200, pattern=r"^[^\x00]+$")


@router.post("/{batch_id}/repair")
def repair_writer(session_id: str, room_id: str, batch_id: str, data: Repair, background: BackgroundTasks,
                  db: DB = Depends(get_db), service=Depends(get_worktree_service)):
    from app import room_repair

    session = scope(db, session_id, write=data.confirm)
    room = find_room(db, session, room_id)
    try:
        batch = coding.lookup(db, room, batch_id)
        review, item, plan = room_repair.prepare(db, session, room, batch, data, service)
        if ticket := check(data, ("room-repair", session_id, room_id, batch_id), review):
            return dict(**review, ticket=ticket)
        result = room_repair.start(db, room, batch, review, item, plan)
    except BudgetExceeded as exc:
        raise HTTPException(409, str(exc)) from exc
    except ERRORS as exc:
        db.rollback()
        raise _queue_error(exc, "无法重做此分支，请检查分工、成员、剩余次数和已有补丁。") from exc
    run_engine.schedule_task_run_execution(background)
    return result


class ProjectTests(Confirm):
    runIds: list[str] = Field(min_length=2, max_length=4)


@router.post("/{batch_id}/project-tests")
def project_tests(session_id: str, room_id: str, batch_id: str, data: ProjectTests, db: DB = Depends(get_db),
                  service=Depends(get_worktree_service)):
    from app import room_evaluation, room_project_tests, room_test_sandbox
    from app.validation_policy import ValidationUnavailable

    if not room_test_sandbox.get_settings().project_tests_enabled:
        raise HTTPException(409, "本机尚未开启隔离项目测试。")
    if data.confirm != bool(data.ticket):
        raise HTTPException(409, "请先核对隔离测试范围，再确认运行。")
    session = scope(db, session_id)
    room = find_room(db, session, room_id)
    if not room_evaluation.GATE.acquire(blocking=False):
        raise HTTPException(409, "已有验收正在进行，请稍后重试。")
    try:
        key = ("room-project-tests", session_id, room_id, batch_id)
        return room_evaluation.evaluate(
            db, session, room, batch_id, service, data.runIds, "isolated",
            authorize=lambda review: check(data, key, review),
        )
    except room_project_tests.SelectionError as exc:
        raise HTTPException(409, str(exc)) from exc
    except room_test_sandbox.CleanupRequired as exc:
        raise HTTPException(409, "未能核实本次隔离容器已清理，已停止后续测试。") from exc
    except ValidationUnavailable as exc:
        raise HTTPException(409, "本机 Docker、固定镜像或隔离策略无法核实。未改用本机执行。") from exc
    except ERRORS as exc:
        db.rollback()
        raise HTTPException(409, "项目、候选或确认信息已变化，请重新核对隔离测试。") from exc
    finally:
        room_evaluation.GATE.release()


class Evaluation(Input):
    runIds: list[str] = Field(min_length=2, max_length=4)
    profile: Literal["source", "query", "results", "search", "project"]


@router.post("/{batch_id}/evaluate")
def evaluate(session_id: str, room_id: str, batch_id: str, data: Evaluation, db: DB = Depends(get_db),
             service=Depends(get_worktree_service)):
    from app.room_evaluation import GATE, evaluate as run_checks

    session = scope(db, session_id)
    room = find_room(db, session, room_id)
    if not GATE.acquire(blocking=False):
        raise HTTPException(409, "已有验收正在进行，请稍后重试。")
    try:
        return run_checks(db, session, room, batch_id, service, data.runIds, data.profile)
    except ERRORS as exc:
        db.rollback()
        raise HTTPException(409, "项目、候选或分支状态已变化，请重新核对后验收。") from exc
    finally:
        GATE.release()


@router.get("/{batch_id}")
def detail(
    session_id: str, room_id: str, batch_id: str, db: DB = Depends(get_db), service=Depends(get_worktree_service)
):
    from app.room_evaluation import detail as delivery_detail

    session = scope(db, session_id)
    room = find_room(db, session, room_id)
    try:
        return delivery_detail(db, session, coding.lookup(db, room, batch_id), service)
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
