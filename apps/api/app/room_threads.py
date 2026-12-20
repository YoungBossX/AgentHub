"""Addressed, per-approval room conversations. No implicit broadcast or coding authority."""

import json
import re

from fastapi import HTTPException

from app.intent_decisions import mention_aliases, routing_text
from app.room_actions import source_post


def _plain_lines(text):
    fence = ""
    for line in text.splitlines():
        if fence:
            end = line.strip()
            if len(end) >= len(fence) and not end.strip(fence[0]):
                fence = ""
            continue
        if block := re.match(r"^ {0,3}(`{3,}|~{3,})", line):
            fence = block[1]
        elif not line.lstrip().startswith(">") and not line.startswith(("    ", "\t")):
            yield line


def mentions(text, members):
    # Apply the standard code/string/email rules first. Markdown quotations
    # and escaped mentions are also data, not permission to call another Bot.
    plain = routing_text("\n".join(_plain_lines(text)))
    aliases = {member["alias"].casefold(): member["id"] for member in members}
    names = dict.fromkeys(alias.casefold() for alias in mention_aliases(plain.replace("\\@", " ")))
    if len(aliases) != len(members) or not names.keys() <= aliases.keys():
        raise ValueError("Unapproved recipient")
    return [aliases[a] for a in names]


def context(db, room, parent_id, branch):
    """Follow parent pointers, never adjacent rows, siblings or other rooms."""
    if not parent_id:
        if branch:
            raise ValueError("Branch needs a source")
        return "", None
    lines = []
    cursor = source_post(db, room, parent_id)
    thread = json.loads(cursor.metadata_json).get("threadId")
    if not thread and not branch:
        raise ValueError("Select an existing thread or create a branch")
    for _ in range(1 if branch else 6):
        info = json.loads(cursor.metadata_json)
        if info.get("threadId") != thread:
            raise ValueError("Mismatched topic")
        author = info.get("bot", {}).get("alias", "user")
        lines.append(f"{author}: {cursor.body[:900]}")
        if branch:
            break
        if not info.get("parentId"):
            if info.get("branchFrom"):
                lines.append(info.get("quote", {}).get("text", "")[:900])
            break
        previous = source_post(db, room, info["parentId"])
        if previous.sequence >= cursor.sequence:
            raise ValueError("Invalid history order")
        cursor = previous
    return "\n".join(reversed(lines))[-4000:], None if branch else thread


def resolve(state, actor, turn):
    """Queue each directed pair at most once. Another explicit user turn starts a new allowance."""
    members = state["members"]
    aliases = {member["alias"]: member["id"] for member in members}
    remaining = state["maxTurns"] - len(state["calls"])
    requested = []
    if turn.assignments or turn.noChange:
        raise ValueError("A direct reply cannot start a plan")
    if turn.kind == "ask" and turn.to == "user":
        if remaining:
            state.update(status="waiting", question=turn.text, nextId=actor)
        else:
            state.update(status="limited", reason="已达本次调用上限。", nextId=None)
        return []
    if turn.kind in ("ask", "delegate"):
        if turn.to not in aliases:
            raise ValueError("Unknown peer")
        requested = [aliases[turn.to]]
    elif turn.kind == "reply":
        parent = state.get("senderId")
        if not parent or (turn.to != "parent" and aliases.get(turn.to) != parent):
            raise ValueError("Invalid reply")
    elif turn.kind in ("send", "finish") and turn.to == "all":
        if turn.kind == "send":
            requested = mentions(turn.text, members)
    else:
        raise ValueError("Invalid direct reply")

    pending = state["pending"]
    edges = state["edges"]
    for target in requested:
        if target == actor:
            raise ValueError("Cannot wake self")
        if [actor, target] in edges:
            state["reason"] = "已合并重复点名，本轮不会循环调用同一组助手。"
            continue
        edges.append([actor, target])
        if not any(item[0] == target for item in pending):
            pending.append([target, actor])
    if not pending:
        state.update(status="completed", nextId=None)
    elif not remaining:
        state.update(status="limited", reason="已达本次调用上限，尚未派发的点名已停止。", nextId=None)
    else:
        state["nextId"], state["senderId"] = pending.pop(0)
    return []


def prepare(db, session, room, data):
    from app import room_teams as teams

    _, state = teams.current(db, room.id)
    if state and state["status"] in teams.ACTIVE:
        raise HTTPException(409, "本群已有未结束的讨论。")
    eligible = teams.roster(db, session, room)
    if len(set(data.members)) != len(data.members) or not set(data.members) <= eligible.keys():
        raise ValueError("Select different enabled members")
    members = teams.safe([eligible[key] for key in data.members])
    starters = mentions(data.text, members)
    if not starters or len(starters) > data.maxTurns:
        raise ValueError("Mention one or more participants within the allowance")
    quote, existing = context(db, room, data.parentId, data.branch)
    return dict(
        topic=teams.safe(dict(message=data.text.strip(), quote=quote)), starters=starters,
        members=members, maxTurns=data.maxTurns, version=room.version,
        parentId=data.parentId, branch=data.branch, threadId=existing,
    )
