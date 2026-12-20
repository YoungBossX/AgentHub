"""Explicit, one-shot user consent for independent Bot conversations."""

from typing import Literal

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException
from pydantic import Field
from sqlmodel import Session as DB

from app import room_teams as teams
from app.agent_creation import _digest
from app.dependencies import get_db
from app.routes.bot_rooms import Input, append, find_room, scope
from app.session_git import GitConflict
from app.session_push import _consume_review, _issue_review

router = APIRouter(prefix="/sessions/{session_id}/bot-rooms/{room_id}/teams")


class Search(Input):
    kind: Literal["source", "diff"] = "source"
    query: str = Field(default="", max_length=120)


class Reference(Input):
    kind: Literal["source", "diff"] = "source"
    path: str = Field(min_length=1, max_length=512)
    start: int = Field(ge=1)
    end: int = Field(ge=1)
    version: str = Field(pattern="^[0-9a-f]{64}$")


@router.post("/evidence")
def evidence(session_id: str, room_id: str, data: Search, db: DB = Depends(get_db)):
    from app.room_evidence import search
    session = scope(db, session_id)
    find_room(db, session, room_id)
    return dict(hits=search(db, session, data.query, data.kind))


class Start(Input):
    sources: list[Reference] = Field(default_factory=list, max_length=4)
    version: int = Field(ge=1)
    postId: str
    members: list[str] = Field(min_length=2, max_length=6)
    maxTurns: int = Field(ge=2, le=12)
    ticket: str | None = None
    confirm: bool = False


class Control(Input):
    action: Literal["answer", "guide", "stop"]
    version: int = Field(ge=1)
    text: str = Field(default="", max_length=1000, pattern=r"^[^\x00]*$")


@router.post("")
def start(session_id: str, room_id: str, data: Start, background: BackgroundTasks, db: DB = Depends(get_db)):
    if data.confirm != bool(data.ticket) or data.maxTurns < len(data.members):
        raise HTTPException(400, "请核对调用上限并确认本次讨论。")
    session = scope(db, session_id, write=data.confirm)
    room = find_room(db, session, room_id, data.version)
    _, state = teams.current(db, room_id)
    if state and state["status"] in teams.ACTIVE:
        raise HTTPException(409, "本群已有未结束的讨论。")
    topic, members = teams.topic_and_members(db, session, room, data.postId, data.members)
    from app.room_evidence import ground
    topic = ground(db, session, topic, members, [r.model_dump() for r in data.sources])
    binding = ("room-team", session_id, room_id, data.postId)
    fingerprint = _digest([data.version, data.maxTurns, topic, members])
    if not data.confirm:
        return dict(
            ticket=_issue_review(binding, fingerprint), topic=topic, members=members, maxTurns=data.maxTurns
        )
    try:
        if _consume_review(binding, data.ticket) != fingerprint:
            raise HTTPException(409, "成员或调用限制已变化，请重新确认。")
    except GitConflict as exc:
        raise HTTPException(409, "确认已失效，请重新预览。") from exc
    from app.bot_usage import BudgetExceeded, require_capacity

    try:
        require_capacity(db, session_id, len(members))
    except BudgetExceeded as exc:
        raise HTTPException(409, str(exc)) from exc
    result = teams.initial(db, session, room, data, topic, members)
    background.add_task(teams.drive, db.get_bind(), session_id, room_id, result["post"]["team"]["id"])
    return result


@router.post("/{team_id}")
def intervene(
    session_id: str,
    room_id: str,
    team_id: str,
    data: Control,
    background: BackgroundTasks,
    db: DB = Depends(get_db),
):
    session = scope(db, session_id, write=True)
    room = find_room(db, session, room_id, None if data.action == "stop" else data.version)
    row, state = teams.current(db, room_id)
    if not state or state["id"] != team_id or state["status"] not in teams.ACTIVE:
        raise HTTPException(409, "这次讨论已结束。")
    if data.action == "stop":
        state.update(status="stopped", reason="已手动停止。", nextId=None)
        if state["calls"] and state["calls"][-1]["status"] == "running":
            state["calls"][-1]["status"] = "stopped"
        teams.persist(row, state)
        return append(db, session, room, "status", state["reason"], teamId=team_id)
    text = teams.safe(data.text.strip())
    if (
        not text
        or (data.action == "answer") != (state["status"] == "waiting")
        or not teams.valid(db, session, room, state)
    ):
        raise HTTPException(409, "请检查讨论状态、成员和补充内容。")
    if data.action == "guide" and state["interventions"] >= 6:
        raise HTTPException(409, "本次讨论的补充指令已达上限。")
    if data.action == "guide":
        if len(state["calls"]) == state["maxTurns"]:
            raise HTTPException(409, "没有剩余轮次接收补充指令。")
        state["interventions"] += 1
    else:
        state.update(status="running", expires=teams.lease(), question=None)
        background.add_task(teams.drive, db.get_bind(), session_id, room_id, team_id)
    teams.persist(row, state)
    return append(db, session, room, "intervention", text, action=data.action, to="all", teamId=team_id)
