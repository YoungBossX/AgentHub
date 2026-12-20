"""Session-private side conversations. A fork has no access to the main writer."""

import json
import subprocess
from types import SimpleNamespace

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException
from pydantic import Field
from sqlmodel import Session as DB, select

from app import fork_snapshots, room_teams as teams, session_files
from app.bot_usage import BudgetExceeded, require_capacity
from app.dependencies import get_db, get_worktree_service
from app.models import BotRoom, BotRoomPost, Message, new_id
from app.routes.bot_rooms import FORK_PREFIX, Input, directory, find_room, scope, stage_post, summary
from app.routes.room_coding import Confirm, check

router = APIRouter(prefix="/sessions/{session_id}/forks")
FILE_ERRORS = (ValueError, TypeError, KeyError, OSError, subprocess.SubprocessError)
SENDERS = ("user", "agent", "orchestrator")


class Create(Input):
    messageId: str = Field(min_length=1, max_length=100)
    botId: str = Field(min_length=1, max_length=100)


class Ask(Confirm):
    version: int = Field(ge=1)
    text: str = Field(min_length=1, max_length=1400, pattern=r"^[^\x00]+$")


class Capture(Input):
    paths: list[str] = Field(default_factory=list, max_length=8)
    historical: bool = False


def _fork(db, session, fork_id, version=None):
    if not fork_id.startswith(FORK_PREFIX):
        raise HTTPException(404, "分叉不存在。")
    return find_room(db, session, fork_id, version, internal=True)


def _history(db, session, anchor):
    # Match the main timeline's stable ordering even on equal timestamps.
    rows = db.exec(select(Message).where(
        Message.session_id == session.id, Message.sender_type.in_(SENDERS),
        Message.stream_state == "complete",
        (Message.created_at < anchor.created_at)
        | ((Message.created_at == anchor.created_at) & (Message.id < anchor.id))
    ).order_by(Message.created_at.desc(), Message.id.desc()).limit(3)).all()
    return "\n".join(f"{row.sender_type}: {row.content_md[:600]}" for row in reversed(rows))


def _quote(db, room):
    origin = fork_snapshots.origin(db, room)
    posts = db.exec(select(BotRoomPost).where(
        BotRoomPost.room_id == room.id, BotRoomPost.kind.in_(("user", "turn"))
    ).order_by(BotRoomPost.sequence.desc()).limit(6)).all()
    followups = "\n".join(f"{p.kind}: {p.body[:800]}" for p in reversed(posts))
    return "\n".join(filter(None, (
        json.loads(origin.metadata_json)["history"], f"origin: {origin.body}", followups[-2500:]
    )))


@router.get("")
def list_forks(session_id: str, db: DB = Depends(get_db)):
    session = scope(db, session_id)
    rooms = db.exec(select(BotRoom).where(
        BotRoom.session_id == session_id, BotRoom.id.startswith(FORK_PREFIX)
    ).order_by(BotRoom.updated_at.desc(), BotRoom.id))
    bots = teams.available_members(db, session, list(directory(db, session)))
    return dict(forks=[summary(r) for r in rooms], bots=list(bots.values()))


@router.post("")
def create(session_id: str, data: Create, db: DB = Depends(get_db)):
    session = scope(db, session_id, write=True)
    anchor = db.get(Message, data.messageId)
    if not anchor or anchor.session_id != session_id:
        raise HTTPException(404, "当前会话中没有这条消息。")
    if anchor.sender_type not in SENDERS or anchor.stream_state != "complete" or not anchor.content_md.strip():
        raise HTTPException(409, "请从已完成的对话消息中分叉。")
    if not teams.available_members(db, session, [data.botId]):
        raise HTTPException(409, "请选择已启用的独立 CLI 助手。")
    text = anchor.content_md.strip()[:2000]
    room = BotRoom(id=FORK_PREFIX + new_id(), session_id=session.id,
                   name=" ".join(text.split())[:44], members_json=json.dumps([data.botId]))
    db.add(room)
    db.flush()
    stage_post(db, session, room, "origin", text, messageId=anchor.id, history=_history(db, session, anchor))
    result = summary(room)
    db.commit()
    return result


@router.get("/{fork_id}")
def detail(session_id: str, fork_id: str, db: DB = Depends(get_db)):
    session = scope(db, session_id)
    room = _fork(db, session, fork_id)
    _, team = teams.current(db, fork_id)
    rows = db.exec(select(BotRoomPost).where(
        BotRoomPost.room_id == room.id, BotRoomPost.kind.in_(("origin", "user", "turn", "status"))
    ).order_by(BotRoomPost.sequence.desc()).limit(100)).all()
    # Never include raw room metadata (quotes, launches or saved text) in the thread.
    return dict(**summary(room), posts=[dict(id=p.id, kind=p.kind, text=p.body) for p in reversed(rows)],
                activeId=team["id"] if team and team["status"] in teams.ACTIVE else None,
                status=team["status"] if team else None, reason=team["reason"] if team else "",
                snapshots=fork_snapshots.list_saved(db, room))


@router.post("/{fork_id}/ask")
def ask(session_id: str, fork_id: str, data: Ask, background: BackgroundTasks, db: DB = Depends(get_db)):
    session = scope(db, session_id, write=data.confirm)
    room = _fork(db, session, fork_id, data.version)
    _, previous = teams.current(db, room.id)
    if previous and previous["status"] in teams.ACTIVE:
        raise HTTPException(409, "请等待本分叉的回答，或先停止。")
    members = teams.safe(list(teams.roster(db, session, room).values()))
    if len(members) != 1 or not data.text.strip():
        raise HTTPException(409, "请核对分叉助手和问题。")
    topic = teams.safe(dict(message=data.text.strip(), quote=_quote(db, room)))
    try:
        require_capacity(db, session.id)
        if ticket := check(data, ("fork", session.id, room.id), [room.version, topic, members]):
            return dict(ticket=ticket, topic=topic, bot=members[0])
    except BudgetExceeded as exc:
        raise HTTPException(409, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(409, "问题或助手已变化，请重新预览。") from exc
    post = stage_post(db, session, room, "user", topic["message"], quote={"text": topic["quote"]})
    request = SimpleNamespace(postId=post.id, sources=[], maxTurns=1)
    result = teams.initial(db, session, room, request, topic, members)
    team_id = result["post"]["team"]["id"]
    background.add_task(teams.drive, db.get_bind(), session_id, room.id, team_id)
    return dict(activeId=team_id)


@router.post("/{fork_id}/stop/{team_id}")
def stop(session_id: str, fork_id: str, team_id: str, db: DB = Depends(get_db)):
    session = scope(db, session_id, write=True)
    teams.stop(db, session, _fork(db, session, fork_id), team_id)
    return dict(stopped=True)


@router.get("/{fork_id}/files")
def files(session_id: str, fork_id: str, db: DB = Depends(get_db), service=Depends(get_worktree_service)):
    session = scope(db, session_id)
    _fork(db, session, fork_id)
    try:
        listing = session_files.browse(db, session, service)
        return [f for f in listing["files"] if f["tracked"] and f["editable"]
                and f["targetId"] in listing["sources"]]
    except FILE_ERRORS as exc:
        raise HTTPException(409, "暂时无法核对当前文件。") from exc


@router.post("/{fork_id}/snapshots")
def capture(session_id: str, fork_id: str, data: Capture, db: DB = Depends(get_db),
            service=Depends(get_worktree_service)):
    session = scope(db, session_id, write=True)
    room = _fork(db, session, fork_id)
    try:
        return fork_snapshots.capture(db, session, service, room, data)
    except FILE_ERRORS as exc:
        db.rollback()
        raise HTTPException(409, "无法创建快照。请在空闲时选同一目标的受管文本，历史快照需要这条消息对应的唯一可核对修改。") from exc


@router.post("/{fork_id}/snapshots/{snapshot_id}/restore")
def restore(session_id: str, fork_id: str, snapshot_id: str, data: Confirm, db: DB = Depends(get_db),
            service=Depends(get_worktree_service)):
    session = scope(db, session_id, write=data.confirm)
    room = _fork(db, session, fork_id)
    try:
        return fork_snapshots.restore(db, session, service, room, snapshot_id, data)
    except FILE_ERRORS as exc:
        db.rollback()
        raise HTTPException(409, "快照、文件或授权已变化，或已没有差异。请在会话空闲时重新预览。") from exc
