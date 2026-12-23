"""Explicit discussion replies and manual, same-target task reassignment."""
import json
from urllib.parse import urlsplit

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict
from sqlmodel import select

from app.agent_creation import _digest, select_no_tool_planner
from app.agent_profiles import profile_for_draft
from app.canonical_context import filter_protected_values
from app.config import get_settings
from app.model_output import model_object
from app.models import AgentProfileDraft, BotRoomPost, Message, MessageAttachment, Task, TaskRun, utc_now
from app.planner_providers import resolve_planner_provider
from app.session_git import GitConflict, _sensitive
from app.session_push import _consume_review, _issue_review


class Answer(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    answer: str


def source_post(db, room, post_id):
    post = db.get(BotRoomPost, post_id)
    if not post or post.room_id != room.id or post.kind not in ("user", "answer", "turn", "intervention"):
        raise HTTPException(400, "只能引用本群的讨论消息。")
    return post


def prepare_reply(db, session, room, members, data):
    post = source_post(db, room, data.postId)
    meta = json.loads(post.metadata_json)
    bot = members.get(data.botId)
    if post.kind != "user" or not bot or bot["id"] not in meta["mentions"]:
        raise HTTPException(409, "只能请本条消息中提及的当前成员答复。")
    # One message and its explicitly quoted text. Never export history, files or personal memory.
    prompt = {"member": {k: bot[k] for k in ("alias", "name", "role")},
              "message": post.body, "quote": meta.get("quote", {}).get("text", "")}
    payload = {"agentToolPolicy": "planner_no_tools", "roomQuestion": prompt}
    from app.room_teams import safe
    safe(payload)
    args, _, _, identity = select_no_tool_planner(db, session.workspace_id)
    settings = get_settings()
    if not (args["provider_id"] or args["provider_preset_id"] or settings.llm_planner_enabled):
        raise HTTPException(409, "请先配置并启用规划模型。")
    try:
        provider = resolve_planner_provider(settings, **args)
        destination = " · ".join(filter(None, [provider.provider_id,
            urlsplit(getattr(provider, "_base_url", "") or "").hostname, getattr(provider, "_model", None)]))
    except (OSError, ValueError) as exc:
        raise HTTPException(409, "请检查规划模型配置。") from exc
    if (provider.planner_source != "real_llm" or not destination.isprintable() or _sensitive(destination)
            or filter_protected_values(destination) != destination):
        raise HTTPException(409, "请先配置可用的真实规划模型。")
    fingerprint = _digest([identity, destination, payload, room.version])
    return provider, destination, payload, fingerprint


def generate(db, session, room, members, data):
    binding = ("room-answer", session.id, room.id, data.postId, data.botId)
    provider, destination, payload, fingerprint = prepare_reply(db, session, room, members, data)
    if not data.confirm and not data.ticket:
        return dict(ticket=_issue_review(binding, fingerprint), provider=destination, preview=payload["roomQuestion"])
    try:
        if not data.confirm or not data.ticket or _consume_review(binding, data.ticket) != fingerprint:
            raise HTTPException(409, "请重新确认答复请求。")
    except GitConflict as exc:
        raise HTTPException(409, "确认已失效，请重新确认。") from exc
    # Keep the validated room and selection under the same writer reservation
    # until call_service commits the dispatch. No transaction spans model I/O.
    from app.bot_usage import BudgetExceeded, call_service
    try:
        result = call_service(db, binding[1], "room_reply", "@" + members[data.botId]["alias"],
                              provider, payload, bot_id=data.botId)
        if result.status != "succeeded" or result.planner_source != "real_llm":
            raise ValueError
        text = Answer.model_validate(model_object(result.raw_output)).answer.strip()
        if not text or len(text) > 2000 or _sensitive(text) or filter_protected_values(text) != text:
            raise ValueError
    except BudgetExceeded as exc:
        raise HTTPException(409, str(exc)) from exc
    except Exception as exc:
        raise HTTPException(502, "规划模型未返回可用答复，没有创建任务。") from exc
    return text, destination, fingerprint


def candidates(db, session, members, task):
    plan = json.loads(task.plan_json)
    role = plan.get("assignedRole")
    owner = plan.get("agentProfileId") or task.assigned_agent_id
    if (task.session_id != session.id or task.status != "pending" or owner not in members
            or not task.created_by_message_id or role not in ("frontend", "backend")
            or task.intent_type != role + "_change" or plan.get("planner") != "direct_assignment_v1"
            or plan.get("routing") not in ("direct_mention", "coding_assistant")
            or plan.get("autoStart") is not False or json.loads(task.depends_on_task_ids)
            or any(plan.get(k) for k in ("groupAssignment", "nativeSession", "readOnly", "requiresApproval",
                                         "remoteWorker", "mobileDispatch", "desktopDispatch", "pmoDecision"))
            or db.exec(select(TaskRun.id).where(TaskRun.task_id == task.id)).first()):
        return None
    source = db.get(Message, task.created_by_message_id)
    if not source or source.sender_type != "user" or source.session_id != session.id:
        return None
    context = json.loads(source.context_json)
    if (context.get("_botMode") != "direct" or context.get("skillSelection") or context.get("_reviewRepairBinding")
            or context.get("contextItems") or context.get("_directStartMessage") == source.id
            or db.exec(select(MessageAttachment.id).where(MessageAttachment.message_id == source.id)).first()):
        return None
    targets = []
    profiles = []
    for key in members:
        profile = db.get(AgentProfileDraft, key)
        if key == owner or not profile or not profile.safe_for_write:
            continue
        config = profile_for_draft(profile)
        if (role in config.supported_roles and plan.get("targetId") in config.supported_targets
                and profile.tool_policy in ("codex_coding", "claude_file_edit")):
            targets.append(key)
            profiles.append([key, profile.updated_at.isoformat(), profile.tool_policy, profile.provider_id])
    if targets:
        return dict(id=task.id, title=task.title, owner=owner, targets=targets, target=plan["targetId"],
                    revision=_digest([task.plan_json, task.updated_at.isoformat(), members, profiles]))
    return None


def transfer(db, session, members, data):
    task = db.get(Task, data.taskId)
    choice = candidates(db, session, members, task) if task and task.session_id == session.id else None
    if (not data.confirm or not choice or choice["revision"] != data.revision
            or data.botId not in choice["targets"]):
        raise HTTPException(409, "任务或成员状态已变化，或尚未确认转交。请刷新后重试。")
    target = members[data.botId]
    plan = json.loads(task.plan_json)
    plan.pop("codingAssistant", None)
    plan.update(routing="direct_mention", agentProfileId=target["id"],
                agentProfileDisplayName=target["name"], agentMentionAlias=target["alias"])
    task.plan_json = json.dumps(plan, ensure_ascii=False)
    task.updated_at = utc_now()
    return f"@{members[choice['owner']]['alias']} → @{target['alias']} · {task.title}（待手动启动）"
