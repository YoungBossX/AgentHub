"""Operator-approved dispatch to addressed CLI Bots, separate from local post creation."""

from types import SimpleNamespace

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException
from pydantic import Field
from sqlmodel import Session as DB

from app import room_teams, room_threads
from app.bot_usage import BudgetExceeded, require_capacity
from app.dependencies import get_db
from app.models import new_id
from app.routes.bot_rooms import find_room, scope, stage_post
from app.routes.room_coding import Confirm, check

router = APIRouter(prefix="/sessions/{session_id}/bot-rooms/{room_id}/threads")


class Direct(Confirm):
    text: str = Field(min_length=1, max_length=2000, pattern=r"^[^\x00]+$")
    version: int = Field(ge=1)
    members: list[str] = Field(min_length=1, max_length=6)
    maxTurns: int = Field(ge=1, le=12)
    parentId: str | None = Field(default=None, min_length=1, max_length=100)
    branch: bool = False


@router.post("")
def direct(session_id: str, room_id: str, data: Direct, background: BackgroundTasks, db: DB = Depends(get_db)):
    session = scope(db, session_id, write=data.confirm)
    room = find_room(db, session, room_id, data.version)
    try:
        agreed = room_threads.prepare(db, session, room, data)
        require_capacity(db, session_id, len(agreed["starters"]))
        if ticket := check(data, ("room-thread", session_id, room_id), agreed):
            return dict(**agreed, ticket=ticket)
    except BudgetExceeded as exc:
        raise HTTPException(409, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(409, "请核对话题、实际 @ 的助手、允许参与的成员和次数，重新预览。") from exc

    thread = dict(threadId=agreed["threadId"] or new_id(), parentId=None if data.branch else data.parentId,
                  branchFrom=data.parentId if data.branch else None, mentions=agreed["starters"])
    topic = agreed["topic"]
    quote = {"quote": dict(id=data.parentId, text=topic["quote"])} if data.parentId else {}
    post = stage_post(db, session, room, "user", topic["message"], **thread, **quote)
    request = SimpleNamespace(postId=post.id, maxTurns=data.maxTurns, sources=[])
    result = room_teams.initial(db, session, room, request, topic, agreed["members"], thread=thread)
    team_id = result["post"]["team"]["id"]
    background.add_task(room_teams.drive, db.get_bind(), session_id, room_id, team_id)
    return dict(threadId=thread["threadId"], teamId=team_id, postId=request.postId)
