"""Session-local discussion ledger. CLI turns cannot create coding tasks."""

import asyncio
from datetime import timedelta
import json
from pathlib import Path
import tempfile
import time

from fastapi import HTTPException
from sqlmodel import Session as DB, select
from starlette.concurrency import run_in_threadpool

from app.adapters import AgentRunRequest
from app.agent_creation import _digest
from app.bot_settings import BotSettings, bot_settings
from app.canonical_context import filter_protected_values
from app.claude_code_adapter import ClaudeCodeAdapter
from app.codex_adapter import CodexAdapter
from app.models import AgentProfileDraft, BotRoomPost, new_id, utc_now
from app.room_cli import Turn, prompt
from app.session_git import _sensitive
from app.session_repository import run_git

TIMEOUT = 180
ACTIVE = {"running", "waiting"}
ISSUES = {
    "TIMEOUT": "本轮超时。",
    "DISCUSSION_SCOPE_VIOLATION": "只读讨论中检测到工具调用。",
    "CLI_UNAVAILABLE": "未找到对应的 CLI，请检查本地配置。",
    "CLI_AUTH": "请检查对应 CLI 的登录状态。",
    "CLI_LIMIT": "对应 CLI 的额度或本次调用预算已用尽。",
    "CLI_FAILED": "CLI 没有正常结束，请检查本机服务。",
    "INVALID_TURN": "答复不可用，或已确认的话题与成员发生了变化。",
}
POLICIES = {
    ("local-codex-cli", "codex"): {"codex_coding"},
    ("local-claude-code-cli", "claude_code"): {"claude_file_edit", "claude_read_only"},
}


def safe(value):
    from app.session_files import CREDENTIAL

    text = json.dumps(value, ensure_ascii=False)
    if (
        len(text.encode()) > 24000
        or _sensitive(text)
        or CREDENTIAL.search(text)
        or filter_protected_values(value) != value
    ):
        raise HTTPException(400, "内容过长或含受保护信息，不能发送。")
    return value


def roster(db, session, room):
    return available_members(db, session, json.loads(room.members_json))


def available_members(db, session, order):
    settings = bot_settings(db, session.workspace_id)
    result = {}
    for profile in db.exec(
        select(AgentProfileDraft).where(
            AgentProfileDraft.workspace_id == session.workspace_id,
            AgentProfileDraft.id.in_(order),
            AgentProfileDraft.status == "available",
        )
    ):
        if (
            not profile.mention_alias
            or profile.mention_alias in {"all", "user", "parent"}
            or profile.tool_policy not in POLICIES.get((profile.provider_id, profile.adapter_type), ())
        ):
            continue
        prefs = settings.get(profile.id, BotSettings())
        result[profile.id] = dict(
            id=profile.id,
            name=profile.display_name,
            alias=profile.mention_alias,
            role=profile.role,
            adapter=profile.adapter_type,
            provider=profile.provider_id,
            duty=prefs.duty,
            launch=prefs.launch(),
        )
    return {key: result[key] for key in order if key in result}


def topic_and_members(db, session, room, post_id, ids):
    from app.room_actions import source_post

    post = source_post(db, room, post_id)
    if post.kind != "user":
        raise HTTPException(400, "请从本群自己的发言发起讨论。")
    topic = dict(message=post.body, quote=json.loads(post.metadata_json).get("quote", {}).get("text", ""))
    allowed = roster(db, session, room)
    if len(ids) != len(set(ids)) or not set(ids) <= allowed.keys():
        raise HTTPException(409, "请选择本群内不同且已启用的自定义 CLI 助手。")
    members = [allowed[i] for i in ids]
    return safe(topic), safe(members)


def current(db, room_id):
    row = db.exec(
        select(BotRoomPost)
        .where(BotRoomPost.room_id == room_id, BotRoomPost.kind == "team")
        .order_by(BotRoomPost.sequence.desc())
        .limit(1)
    ).first()
    if row is None:
        return None, None
    state = json.loads(row.metadata_json)["team"]
    if state["status"] == "running" and state["expires"] <= utc_now().isoformat():
        state.update(status="expired", nextId=None, reason="讨论进程已超时或中断，不会自动重放。")
        if state["calls"] and state["calls"][-1]["status"] == "running":
            state["calls"][-1]["status"] = "expired"
    return row, state


def require_inactive(db, sid):
    from app.models import BotRoom, BotServiceCall

    if db.exec(
        select(BotServiceCall.id).where(
            BotServiceCall.session_id == sid,
            BotServiceCall.state == "running",
            BotServiceCall.created_at > utc_now() - timedelta(hours=1),
        )
    ).first():
        raise HTTPException(409, "会话内仍有模型调用，请等待结束。")
    for rid in db.exec(select(BotRoom.id).where(BotRoom.session_id == sid)):
        state = current(db, rid)[1]
        if state and state["status"] in ACTIVE:
            raise HTTPException(409, "会话内仍有自主讨论，请先停止或等待结束。")


def lease():
    return (utc_now() + timedelta(seconds=TIMEOUT + 30)).isoformat()


def persist(row, state):
    row.metadata_json = json.dumps({"team": state}, ensure_ascii=False)


def stop(db, session, room, team_id):
    from app.routes.bot_rooms import append

    row, state = current(db, room.id)
    if not state or state["id"] != team_id or state["status"] not in ACTIVE:
        raise HTTPException(409, "这次讨论已结束。")
    state.update(status="stopped", reason="已手动停止。", nextId=None)
    if state["calls"] and state["calls"][-1]["status"] == "running":
        state["calls"][-1]["status"] = "stopped"
    persist(row, state)
    return append(db, session, room, "status", state["reason"], teamId=team_id)


def team_post(db, session, room, row, state, kind, text, **metadata):
    from app.routes.bot_rooms import commit_post, stage_post

    if thread := state.get("thread"):
        metadata.update(threadId=thread["threadId"], parentId=state["tipId"])
    post = stage_post(db, session, room, kind, text, teamId=state["id"], **metadata)
    if thread:
        state["tipId"] = post.id
    persist(row, state)
    return commit_post(db, session, room, post)


def _approval(sid, rid, post_id, limit, topic, members, thread=None):
    scope = [sid, rid, post_id, limit, topic, members]
    return _digest(scope + ([thread] if thread else []))


def initial(db, session, room, data, topic, members, *, thread=None):
    from app.routes.bot_rooms import append

    team_id = new_id()
    team = dict(
        id=team_id,
        postId=data.postId,
        members=members,
        maxTurns=data.maxTurns,
        sources=[r.model_dump() for r in data.sources],
        approval=_approval(session.id, room.id, data.postId, data.maxTurns, topic, members, thread),
        nextId=members[0]["id"],
        status="running",
        reason="",
        stack=[],
        calls=[],
        expires=lease(),
        interventions=0,
        question=None,
    )
    if thread:
        first, *remaining = thread["mentions"]
        team.update(thread=thread, tipId=data.postId, nextId=first, edges=[],
                    pending=[[key, None] for key in remaining], senderId=None)
    return append(db, session, room, "team", "开始点名接力" if thread else "开始独立讨论", team=team)


def resolve_turn(state, actor, turn):
    """A request gets a directed peer turn and a return turn, never arbitrary recursion."""
    if state.get("thread"):
        from app.room_threads import resolve
        return resolve(state, actor, turn)
    members = {p["alias"]: p["id"] for p in state["members"]}
    remaining = state["maxTurns"] - len(state["calls"])
    spoken = {c["botId"] for c in state["calls"]}
    unseen = [key for key in members.values() if key not in spoken]
    stack = state["stack"]
    peer = members.get(turn.to)
    if turn.kind in ("send", "finish") and turn.to != "all":
        raise ValueError("Invalid public recipient")
    suggestions = []
    if turn.noChange and (turn.kind != "finish" or unseen or stack or turn.assignments):
        raise ValueError("Invalid no-change conclusion")
    if turn.assignments:
        aliases = {item.to for item in turn.assignments}
        if (
            turn.kind != "finish"
            or unseen
            or stack
            or len(aliases) != len(turn.assignments)
            or not aliases <= members.keys()
        ):
            raise ValueError("Invalid suggested assignments")
        suggestions = [dict(botId=members[item.to], alias=item.to, text=item.text) for item in turn.assignments]
    if turn.kind == "ask" and turn.to == "user":
        state.update(status="waiting", question=turn.text, nextId=actor)
    elif turn.kind in ("ask", "delegate"):
        if not peer or peer == actor or peer in stack or len(stack) >= 2:
            raise ValueError("Invalid delegation")
        stack.append(actor)
        state["nextId"] = peer
    elif turn.kind == "reply" or stack:
        if not stack or (turn.kind == "reply" and turn.to not in ("parent",) and peer != stack[-1]):
            raise ValueError("Invalid parent")
        state["nextId"] = stack.pop()
    elif not unseen and (turn.kind == "finish" or (
        turn.kind == "send" and len(members) == 1 and state["maxTurns"] == 1
    )):
        # A fork requests exactly one answer. Preserve the provider's action
        # without trying to schedule another turn after a valid public reply.
        state.update(status="completed", nextId=None)
    else:
        order = list(members.values())
        state["nextId"] = unseen[0] if unseen else order[(order.index(actor) + 1) % len(order)]
    if not remaining and state["status"] != "completed":
        state.update(status="limited", reason="已用完本次讨论的调用次数。", nextId=None)
    return suggestions


def valid(db, session, room, state):
    from app.room_evidence import ground
    try:
        topic, members = topic_and_members(db, session, room, state["postId"], [p["id"] for p in state["members"]])
        topic = ground(db, session, topic, members, state.get("sources"))
    except HTTPException:
        return None
    thread = state.get("thread")
    if thread:
        post = db.get(BotRoomPost, state["postId"])
        metadata = json.loads(post.metadata_json)
        if any(metadata.get(key) != value for key, value in thread.items()):
            return None
    approval = _approval(session.id, room.id, state["postId"], state["maxTurns"], topic, members, thread)
    return topic if members == state["members"] and approval == state.get("approval") else None


def claim(engine, sid, rid, team_id):
    from app.routes.bot_rooms import scope, find_room, append

    with DB(engine) as db:
        session = scope(db, sid, write=True)
        room = find_room(db, session, rid, internal=True)
        row, state = current(db, rid)
        if not state or state["id"] != team_id or state["status"] != "running":
            return
        calls = state["calls"]
        if len(calls) >= state["maxTurns"] or (calls and calls[-1]["status"] == "running"):
            return
        from app.bot_usage import BudgetExceeded, require_capacity

        try:
            require_capacity(db, sid)
        except BudgetExceeded as exc:
            state.update(status="limited", reason=str(exc), nextId=None)
            persist(row, state)
            append(db, session, room, "status", state["reason"], teamId=team_id)
            return
        topic = valid(db, session, room, state)
        if not topic:
            state.update(status="failed", reason="成员或配置已变化，请重新发起讨论。")
            persist(row, state)
            append(db, session, room, "status", state["reason"], teamId=team_id)
            return
        members = {m["id"]: m for m in state["members"]}
        actor = members[state["nextId"]]
        prior = []
        records = db.exec(
            select(BotRoomPost)
            .where(
                BotRoomPost.room_id == rid,
                BotRoomPost.sequence > row.sequence,
                BotRoomPost.kind.in_(("turn", "intervention")),
            )
            .order_by(BotRoomPost.sequence)
        )
        for record in records:
            meta = json.loads(record.metadata_json)
            if meta.get("teamId") == team_id:
                prior.append(
                    dict(
                        sender=meta.get("bot", {}).get("alias", "user"),
                        action=meta["action"],
                        to=meta["to"],
                        text=record.body,
                    )
                )
        parent = members[state["stack"][-1]]["alias"] if state["stack"] else None
        if state.get("senderId"):
            parent = members[state["senderId"]]["alias"]
        instructions = prompt(
            {k: actor[k] for k in ("name", "alias", "duty", "role")},
            topic,
            state["members"],
            prior,
            state["maxTurns"] - len(calls),
            parent,
            addressed=bool(state.get("thread")),
        )
        call_id = new_id()
        calls.append(dict(id=call_id, botId=actor["id"], status="running", startedAt=utc_now().isoformat()))
        state["expires"] = lease()
        persist(row, state)
        room.version += 1
        room.updated_at = session.updated_at = utc_now()
        result = (session.workspace_id, actor, call_id, instructions)
        db.commit()
        return result


def owned(engine, sid, rid, team_id, call_id):
    from app.models import BotRoom, Session

    with DB(engine) as db:
        room, session = db.get(BotRoom, rid), db.get(Session, sid)
        _, state = current(db, rid)
        return bool(
            room
            and session
            and not session.archived_at
            and room.session_id == sid
            and state
            and state["id"] == team_id
            and state["status"] == "running"
            and state["calls"][-1]["id"] == call_id
            and valid(db, session, room, state)
        )


def settle(engine, sid, rid, team_id, actor, call_id, result, elapsed):
    from app.routes.bot_rooms import append, scope, find_room

    with DB(engine) as db:
        session = scope(db, sid, write=True)
        room = find_room(db, session, rid, internal=True)
        row, state = current(db, rid)
        if (
            not state
            or state["id"] != team_id
            or state["status"] != "running"
            or state["calls"][-1]["id"] != call_id
        ):
            return False
        call = state["calls"][-1]
        call.update(elapsedMs=elapsed, usage=result.get("providerUsage"), status="failed")
        try:
            if not valid(db, session, room, state):
                raise ValueError
            turn = Turn.model_validate(result.get("discussion"))
            if result.get("plainAnswer") and (state.get("thread") or len(state["members"]) == 1):
                # Only an explicit structured action may address a peer. Keep
                # incidental @ mentions as visible text, including in forks.
                turn = turn.model_copy(update={"kind": "finish"})
            safe(turn.model_dump())
            suggestions = resolve_turn(state, actor["id"], turn)
        except (HTTPException, ValueError):
            code = result.get("code")
            call["code"] = code if code in ISSUES else "INVALID_TURN"
            reason = ISSUES[call["code"]] + "讨论已停止。"
            state.update(status="failed", reason=reason, nextId=None)
            persist(row, state)
            append(db, session, room, "status", reason, teamId=team_id)
            return False
        call.update(status="completed")
        team_post(
            db,
            session,
            room,
            row,
            state,
            "turn",
            turn.text,
            bot=actor,
            action=turn.kind,
            to=turn.to,
            callId=call_id,
            provider=actor["adapter"],
            suggestions=suggestions,
            noChange=turn.noChange,
        )
        return state["status"] == "running"


def issue(code):
    # Never expose raw provider errors, paths, command lines or stderr to peers.
    if code == "DISCUSSION_SCOPE_VIOLATION":
        return code
    if isinstance(code, str):
        if code.endswith("_TIMEOUT"):
            return "TIMEOUT"
        if code.endswith("_NOT_FOUND"):
            return "CLI_UNAVAILABLE"
        if code.endswith("_AUTH_REQUIRED"):
            return "CLI_AUTH"
        if code.endswith(("_BUDGET_EXCEEDED", "_USAGE_LIMIT")):
            return "CLI_LIMIT"
    return "CLI_FAILED"


async def invoke(sid, job, still_owned):
    workspace_id, member, call_id, instruction = job
    adapter = CodexAdapter() if member["adapter"] == "codex" else ClaudeCodeAdapter()
    # An empty throwaway Git root, never a checkout or a link to the source repository.
    with tempfile.TemporaryDirectory(prefix="agenthub-turn-" + call_id + "-") as tmp:
        root = Path(tmp).resolve()
        await run_in_threadpool(run_git, root, "init", "--template=", "--initial-branch=discussion")
        if (await run_in_threadpool(run_git, root, "rev-parse", "--show-toplevel")).decode().strip().replace(
            "\\", "/"
        ) != root.as_posix():
            raise ValueError("Invalid discussion worktree")
        request = AgentRunRequest(
            taskRunId=call_id,
            sessionId=sid,
            workspaceId=workspace_id,
            worktreePath=str(root),
            agentId=member["id"],
            adapterType=member["adapter"],
            instruction=instruction,
            permissionProfile={"toolPolicy": "discussion_only", "launch": member["launch"]},
            room_discussion=True,
            private_input=True,
        )
        if not await run_in_threadpool(still_owned):
            return {}
        handle = await adapter.createRun(request)
        run_id = handle.adapter_run_id

        async def read():
            async for event in adapter.streamEvents(run_id):
                if event.type == "completed":
                    return event.payload
                if event.type == "error":
                    return {
                        "code": issue(event.payload.get("code")),
                        "providerUsage": event.payload.get("providerUsage"),
                    }
            return {}

        reader = asyncio.create_task(read())
        try:
            async with asyncio.timeout(TIMEOUT):
                while not reader.done():
                    if not await run_in_threadpool(still_owned):
                        return {}
                    await asyncio.wait([reader], timeout=0.75)
                return reader.result()
        except TimeoutError:
            return {"code": "TIMEOUT"}
        finally:
            if not reader.done():
                await adapter.interrupt(run_id)
                try:
                    await asyncio.wait_for(reader, timeout=5)
                except (TimeoutError, ValueError):
                    reader.cancel()
            await adapter.cleanup(run_id)


async def drive(engine, sid, rid, team_id):
    """An explicitly approved driver. No database transaction spans a CLI invocation."""
    args = (engine, sid, rid, team_id)
    try:
        while job := await run_in_threadpool(claim, *args):
            _, actor, call_id, _ = job
            started = time.monotonic()
            try:
                result = await invoke(sid, job, lambda: owned(*args, call_id))
            except Exception:
                result = {}
            elapsed = round((time.monotonic() - started) * 1000)
            if not await run_in_threadpool(settle, *args, actor, call_id, result, elapsed):
                break
    except HTTPException:
        # Archived/deleted session. Never replay a claimed call on restart.
        return
