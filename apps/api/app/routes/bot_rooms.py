"""Session-owned discussions. Only task APIs may start work."""
import json

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field
from sqlmodel import Session as DbSession, select

from app.dependencies import get_db
from app.intent_decisions import mention_aliases, routing_text
from app.models import Agent, AgentProfileDraft, BotRoom, BotRoomPost, Session, Task, utc_now
from app import room_actions
from app.user_code_edits import _reserve

router = APIRouter(prefix="/sessions/{session_id}/bot-rooms")
NAMES = {"frontend": "前端开发", "backend": "后端开发", "qa": "测试验收", "orchestrator": "任务协调员"}


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class RoomInput(Input):
    name: str = Field(min_length=1, max_length=48)
    members: list[str] = Field(min_length=2, max_length=8)


class EditRoom(RoomInput):
    version: int = Field(ge=1)


def scope(db, session_id, *, write=False):
    if write:
        _reserve(db, session_id)
    session = db.get(Session, session_id)
    if not session or session.archived_at:
        raise HTTPException(404, "会话不存在或已归档。")
    return session


def directory(db, session):
    result = {}
    for agent in db.exec(select(Agent).where(Agent.enabled, Agent.role.in_(NAMES)).order_by(Agent.role)):
        result[agent.id] = dict(id=agent.id, name=NAMES[agent.role], alias=agent.role, role=agent.role)
    profiles = select(AgentProfileDraft).where(AgentProfileDraft.workspace_id == session.workspace_id,
        AgentProfileDraft.status == "available").order_by(AgentProfileDraft.mention_alias)
    for bot in db.exec(profiles):
        if bot.tool_policy and bot.mention_alias:
            result[bot.id] = dict(id=bot.id, name=bot.display_name, alias=bot.mention_alias, role=bot.role)
    return result


FORK_PREFIX = "fork-"


def find_room(db, session, room_id, version=None, *, internal=False):
    room = db.get(BotRoom, room_id)
    if not room or room.session_id != session.id or (room.id.startswith(FORK_PREFIX) and not internal):
        raise HTTPException(404, "当前会话中没有这个群聊。")
    if version is not None and room.version != version:
        raise HTTPException(409, "群聊已有更新，请刷新后重试。")
    return room


def summary(room):
    return dict(id=room.id, name=room.name, members=json.loads(room.members_json), version=room.version)


def post_view(post):
    return dict(id=post.id, sequence=post.sequence, kind=post.kind, text=post.body,
                createdAt=post.created_at, **json.loads(post.metadata_json))


def stage_post(db, session, room, kind, text, **metadata):
    room.version += 1
    room.updated_at = session.updated_at = utc_now()
    post = BotRoomPost(room_id=room.id, sequence=room.version, kind=kind, body=text,
                       metadata_json=json.dumps(metadata, ensure_ascii=False))
    db.add(post)
    db.flush()
    return post


def append(db, session, room, kind, text, **metadata):
    post = stage_post(db, session, room, kind, text, **metadata)
    return commit_post(db, session, room, post)


def commit_post(db, session, room, post):
    result = dict(room=summary(room), post=post_view(post), sessionUpdatedAt=session.updated_at)
    db.commit()
    return result


@router.get("")
def list_rooms(session_id: str, db: DbSession = Depends(get_db)):
    session = scope(db, session_id)
    rooms = db.exec(select(BotRoom).where(BotRoom.session_id == session_id,
        ~BotRoom.id.startswith(FORK_PREFIX)).order_by(
        BotRoom.updated_at.desc(), BotRoom.id))
    return dict(rooms=[summary(r) for r in rooms], bots=list(directory(db, session).values()))


@router.get("/{room_id}")
def history(session_id: str, room_id: str, before: int | None = Query(default=None, ge=1),
            db: DbSession = Depends(get_db)):
    from app.room_teams import current, roster
    from app.room_coding import writers
    from app.managed_projects import project_target
    session = scope(db, session_id)
    room = find_room(db, session, room_id)
    eligible = None
    if session.session_type == "project":
        try:
            eligible = list(writers(db, session, room, project_target(db, session)).values())
        except ValueError:
            eligible = []
    query = select(BotRoomPost).where(BotRoomPost.room_id == room.id)
    if before is not None:
        query = query.where(BotRoomPost.sequence < before)
    posts = db.exec(query.order_by(BotRoomPost.sequence.desc()).limit(51)).all()
    return dict(room=summary(room), posts=[post_view(p) for p in reversed(posts[:50])], more=len(posts) > 50,
                sessionUpdatedAt=session.updated_at, team=current(db, room.id)[1],
                speakers=list(roster(db, session, room).values()), writers=eligible)


def save(db, session, data, room=None):
    name = data.name.strip()
    bots = directory(db, session)
    if not name or not name.isprintable() or len(set(data.members)) != len(data.members) or not set(data.members) <= bots.keys():
        raise HTTPException(400, "请填写群名并选择 2 至 8 位不同的可用助手。")
    match = db.exec(select(BotRoom.id).where(BotRoom.session_id == session.id, BotRoom.name == name)).first()
    if match and (not room or room.id != match):
        raise HTTPException(409, "本会话已有同名群聊。")
    if room is None:
        room = BotRoom(session_id=session.id, name=name, members_json=json.dumps(data.members))
        db.add(room)
        db.flush()
        action = "创建群聊"
    else:
        room.name, room.members_json = name, json.dumps(data.members)
        action = "更新群聊"
    names = "、".join("@" + bots[key]["alias"] for key in data.members)
    return append(db, session, room, "settings", f"{action}「{name}」 · {names}")


@router.post("")
def create(session_id: str, data: RoomInput, db: DbSession = Depends(get_db)):
    return save(db, scope(db, session_id, write=True), data)


@router.put("/{room_id}")
def edit(session_id: str, room_id: str, data: EditRoom, db: DbSession = Depends(get_db)):
    from app.room_teams import ACTIVE, current
    session = scope(db, session_id, write=True)
    room = find_room(db, session, room_id, data.version)
    state = current(db, room_id)[1]
    if state and state["status"] in ACTIVE:
        raise HTTPException(409, "请先停止本群的自主讨论。")
    return save(db, session, data, room)


class Discussion(Input):
    version: int = Field(ge=1)
    text: str = Field(min_length=1, max_length=2000, pattern=r"^[^\x00]+$")
    quoteId: str | None = None


class Reply(Input):
    version: int = Field(ge=1)
    postId: str
    botId: str
    confirm: bool = False
    ticket: str | None = None


class Transfer(Input):
    version: int = Field(ge=1)
    taskId: str
    botId: str
    revision: str
    confirm: bool


def participants(db, session, room):
    bots = directory(db, session)
    return {key: bots[key] for key in json.loads(room.members_json) if key in bots}


@router.post("/{room_id}/posts")
def discuss(session_id: str, room_id: str, data: Discussion, db: DbSession = Depends(get_db)):
    session = scope(db, session_id, write=True)
    room = find_room(db, session, room_id, data.version)
    members = participants(db, session, room)
    aliases = {bot["alias"]: key for key, bot in members.items()}
    addressed = dict.fromkeys(a.lower() for a in mention_aliases(routing_text(data.text)))
    if not data.text.strip() or not addressed.keys() <= aliases.keys():
        raise HTTPException(400, "请填写讨论内容，只能提及当前群内可用的助手。")
    metadata = dict(mentions=[aliases[a] for a in addressed])
    if data.quoteId is not None:
        source = room_actions.source_post(db, room, data.quoteId)
        metadata["quote"] = dict(id=source.id, text=source.body)
    return append(db, session, room, "user", data.text.strip(), **metadata)


@router.post("/{room_id}/reply")
def reply(session_id: str, room_id: str, data: Reply, db: DbSession = Depends(get_db)):
    session = scope(db, session_id, write=data.confirm)
    room = find_room(db, session, room_id, data.version)
    members = participants(db, session, room)
    result = room_actions.generate(db, session, room, members, data)
    if isinstance(result, dict):
        return result
    text, provider, fingerprint = result
    session = scope(db, session_id, write=True)
    room = find_room(db, session, room_id, data.version)
    members = participants(db, session, room)
    if room_actions.prepare_reply(db, session, room, members, data)[3] != fingerprint:
        raise HTTPException(409, "答复期间群聊或模型配置已变更，未写入答复。")
    return append(db, session, room, "answer", text, bot=members[data.botId], provider=provider,
                  quote=dict(id=data.postId, text=room_actions.source_post(db, room, data.postId).body))


@router.get("/{room_id}/transfers")
def choices(session_id: str, room_id: str, db: DbSession = Depends(get_db)):
    session = scope(db, session_id)
    room = find_room(db, session, room_id)
    members = participants(db, session, room)
    tasks = db.exec(select(Task).where(Task.session_id == session.id, Task.status == "pending")
                    .order_by(Task.updated_at.desc()).limit(100))
    return [option for task in tasks if (option := room_actions.candidates(db, session, members, task))]


@router.post("/{room_id}/transfers")
def transfer(session_id: str, room_id: str, data: Transfer, db: DbSession = Depends(get_db)):
    session = scope(db, session_id, write=True)
    room = find_room(db, session, room_id, data.version)
    text = room_actions.transfer(db, session, participants(db, session, room), data)
    return append(db, session, room, "transfer", text, taskId=data.taskId, botId=data.botId)
