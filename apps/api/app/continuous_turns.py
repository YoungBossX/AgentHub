"""Versioned follow-ups. One writer reservation covers admission and removal from the queue."""

import json
import logging
from pathlib import Path

from fastapi import HTTPException
from sqlalchemy import or_
from sqlmodel import Session as DB, select

from app.agent_creation import _digest
from app.bot_settings import bot_settings
from app.intent_decisions import mention_aliases, routing_text
from app.models import (
    Agent,
    AgentRuntimeConfig,
    BotTurnQueue,
    Message,
    Session,
    Task,
    TaskRun,
    new_id,
    utc_now,
)
from app.room_teams import safe
from app.target_registry import effective_write_scope_identity, get_target_for_workspace
from app.task_runs import ACTIVE_STATES, adapter_type_for_run, require_task_run_scope_passed
from app.user_code_edits import TERMINAL, _reserve

log = logging.getLogger(__name__)


def latest(db, sid):
    return db.exec(
        select(TaskRun)
        .join(Task, TaskRun.task_id == Task.id)
        .where(Task.session_id == sid)
        .order_by(TaskRun.created_at.desc(), TaskRun.id.desc())
    ).first()


def direct(db, session, run):
    task = db.get(Task, run.task_id) if run else None
    if not task or task.session_id != session.id:
        return None
    p = json.loads(task.plan_json)
    if (
        p.get("botMode") != "direct"
        or p.get("planner") != "direct_assignment_v1"
        or p.get("routing") not in ("direct_mention", "coding_assistant")
        or task.intent_type not in ("frontend_change", "backend_change")
        or any(
            p.get(k)
            for k in (
                "remoteWorker",
                "mobileDispatch",
                "groupAssignment",
                "readOnly",
                "requiresApproval",
                "executionMode",
            )
        )
    ):
        return None
    return p


def binding(db, session, plan):
    role = plan["assignedRole"]
    profile_id = plan.get("agentProfileId")
    target = get_target_for_workspace(db, session.workspace_id, plan["targetId"])
    if session.session_type == "project":
        from app.managed_projects import project_target

        if project_target(db, session).target_id != target.target_id:
            raise ValueError("Target changed")
    elif session.session_type != "demo" or target.target_id != "demo-" + role:
        raise ValueError("Unsupported target")
    if profile_id:
        from app.custom_agents import require_custom_agent

        profile = require_custom_agent(db, session.workspace_id, profile_id)
        if profile.mention_alias != plan["agentMentionAlias"]:
            raise ValueError("Bot changed")
        identity = [
            profile.model_dump(mode="json"),
            str(bot_settings(db, session.workspace_id).get(profile_id)),
        ]
    else:
        identity = [
            agent.model_dump(mode="json") for agent in db.exec(select(Agent).where(Agent.role == role))
        ]
    config = db.exec(
        select(AgentRuntimeConfig).where(AgentRuntimeConfig.workspace_id == session.workspace_id)
    ).first()
    root = Path(session.worktree_path).resolve(strict=True)
    stat = root.stat()
    return _digest(
        [
            session.id,
            str(root),
            stat.st_dev,
            stat.st_ino,
            session.bound_branch,
            role,
            session.active_frontend_target_id,
            session.active_backend_target_id,
            target.target_id,
            effective_write_scope_identity(target),
            identity,
            config.model_dump(mode="json") if config else None,
        ]
    )


def instruction(text):
    value = text.strip()
    if not value or mention_aliases(routing_text(value)):
        raise HTTPException(400, "请填写追问内容，不要更换收件人。")
    return safe(value)


def view(db, session, row):
    from app.live_input import status
    from app.turn_handoff import recipients

    state = json.loads(row.state_json) if row else {}
    run = latest(db, session.id)
    plan = direct(db, session, run)
    stale = bool(state and (not plan or state["anchor"] != run.id))
    ready = bool(plan) and not stale
    team_request = None
    if ready and not state and run.state == "completed" and session.session_type == "project":
        team_request = plan.get("originalRequest", "")[:1800]
    return dict(
        teamRequest=team_request,
        version=row.version if row else 0,
        runId=state.get("anchor") or (run.id if plan else None),
        recipients=recipients(db, session, plan) if ready and not state and run.state in TERMINAL else [],
        alias=state.get("alias") or (label(plan) if plan else None),
        items=state.get("items", []),
        active=ready and run.state not in TERMINAL,
        **(status(db, session, run) if ready and plan.get("liveInput") else dict(canInject=False)),
        paused=stale or bool(row and row.status == "paused"),
        reason="已有其他执行，请撤回旧队列后重新选择。" if stale else state.get("reason", ""),
        stale=stale,
        target=state.get("target") or (plan or {}).get("targetId"),
    )


def label(plan):
    return plan.get("agentMentionAlias") or (
        "编程助手" if plan.get("codingAssistant") else plan["assignedRole"]
    )


def store(db, row, state):
    if not state["items"]:
        state = {}
        row.status = "empty"
    row.state_json = json.dumps(state, ensure_ascii=False, separators=(",", ":"))
    row.version += 1
    db.add(row)
    db.commit()


def update_queue(db, session, data):
    row = db.get(BotTurnQueue, session.id) or BotTurnQueue(id=session.id)
    current = view(db, session, row)
    if data.version != row.version or data.runId != current["runId"]:
        raise HTTPException(409, "执行或队列已变化，请刷新。")
    state = json.loads(row.state_json)
    run = db.get(TaskRun, data.runId)
    plan = direct(db, session, run)
    if data.action not in ("remove", "pause") and (current["stale"] or not plan):
        raise HTTPException(409, "请重新选择最近的单 Bot 编码任务。")
    if data.action == "steer":
        from app.live_input import send

        if not current["canInject"] or data.id:
            raise HTTPException(409, "当前进程不接受补充，请刷新或显式加入队列。")
        send(db, session, row, run, instruction(data.text))
        return view(db, session, row)
    if data.action in ("add", "priority", "resume"):
        try:
            owner = binding(db, session, plan)
        except (OSError, ValueError, KeyError) as exc:
            raise HTTPException(409, "请核对助手与项目。") from exc
        if state and state["owner"] != owner:
            raise HTTPException(409, "配置变化，请撤回后重新确认。")
    if data.action in ("add", "priority"):
        if not state:
            state = dict(anchor=run.id, owner=owner, alias=label(plan), target=plan["targetId"], items=[])
            row.status = "waiting"
        if len(state["items"]) >= 12:
            raise HTTPException(409, "最多保留 12 条追问。")
        item = dict(id=new_id(), text=instruction(data.text))
        state["items"].insert(0 if data.action == "priority" else len(state["items"]), item)
        if data.action == "priority" or run.state in TERMINAL - {"completed"}:
            row.status = "paused"
            state["reason"] = "请核对当前工作树，确认后继续。"
    elif not state:
        raise HTTPException(409, "队列为空。")
    elif data.action == "pause":
        row.status = "paused"
        state["reason"] = "已暂停后续追问。"
    elif data.action == "resume":
        if row.status != "paused" or run.state not in TERMINAL:
            raise HTTPException(409, "请等待当前轮结束。")
        row.status = "waiting"
        state.update(approvedRecovery=run.id, reason="")
    else:
        items = state["items"]
        i = next((i for i, item in enumerate(items) if item["id"] == data.id), -1)
        if i < 0:
            raise HTTPException(409, "追问已更新。")
        if data.action == "remove":
            items.pop(i)
        elif data.action == "edit":
            items[i]["text"] = instruction(data.text)
        else:
            j = i + (1 if data.action == "down" else -1)
            if not 0 <= j < len(items):
                raise HTTPException(409, "无法继续移动。")
            items[i], items[j] = items[j], items[i]
    store(db, row, state)
    return view(db, session, row)


def project_source(db, session, run):
    from app.native_reviews import capture_native_review_binding
    from app.turn_handoff import current_patch
    from app.user_edit_fences import user_revision_after_run

    if (
        session.session_type != "project"
        or session.archived_at
        or not direct(db, session, run)
        or run.state != "completed"
        or run.worktree_path != session.worktree_path
        or user_revision_after_run(db, run)
    ):
        raise ValueError("Previous writer not current")
    snapshot = capture_native_review_binding(db, run)
    patch, _, _ = current_patch(db, run, snapshot["files"])
    return dict(runId=run.id, fingerprint=snapshot["inputFingerprint"], patch=patch)


def verify_source(db, session, plan):
    source = plan["followupSource"]
    previous = db.get(TaskRun, source["runId"])
    if project_source(db, session, previous) != source:
        raise ValueError("Project changed after admission")


def direct_request(plan, text):
    """Use the same recipient and intent rules for handoff preview and dispatch."""
    from app.planning_intents import recognize_intent

    content = text if plan.get("codingAssistant") else "@" + label(plan) + " " + text
    return content, recognize_intent(content, roles=(plan["assignedRole"],))


def stage_direct(db, session, plan, text, *, native=None, evidence=None):
    """An explicit new turn, never invoke a planner or bypass direct execution checks."""
    from app.mobile_dispatch import request_start
    from app.planning import preflight_bot_message
    from app.planning_tasks import _create_direct_assignment_tasks
    from app.repositories import create_session_message, list_session_tasks
    from app.skills import message_selection
    from app.user_edit_fences import pending_user_edit

    if pending_user_edit(db, session.id):
        raise ValueError("Edit pending")
    role = plan["assignedRole"]
    content, decision = direct_request(plan, text)
    setup = {"nativeSession": native} if native else {}
    if plan.get("codingAssistant"):
        setup["codingAssistant"] = role
    msg = Message(
        session_id=session.id, sender_type="user", content_md=content, context_json=json.dumps(setup)
    )
    bindings, assistant = preflight_bot_message(db, msg, session.workspace_id, "direct")
    if not decision.allows_rule_mutation or (assistant and assistant["targetId"] != plan["targetId"]):
        raise ValueError("This request needs interactive planning")
    context = dict(
        _botMode="direct",
        _directStartMessage=msg.id,
        _intentDecision=decision.to_payload(),
        skillSelection=message_selection(db, session.workspace_id, session.id, msg.id, []),
    )
    if assistant:
        context["_codingAssistant"] = assistant
    if bindings:
        if bindings.get(label(plan), {}).get("profileId") != plan.get("agentProfileId"):
            raise ValueError("Bot changed")
        context["botBindings"] = bindings
    if native:
        context["nativeSession"] = native
    msg.context_json = json.dumps(context)
    create_session_message(db, session, msg)
    tasks = list_session_tasks(db, session.id)
    if any(t.status not in TERMINAL for t in tasks):
        raise ValueError("Existing work")
    # An external plan lists directories. Link the last completed writer so the
    # scheduler accepts its actual changed files, never every dirty path under src/.
    previous = latest(db, session.id)
    parents = []
    if previous and previous.state == "completed" and session.session_type == "project":
        require_task_run_scope_passed(db, previous.id)
        parents = [db.get(Task, previous.task_id)]
    (task,) = _create_direct_assignment_tasks(
        db, msg, role, existing_tasks=parents, persist=False, demo_selected=bool(assistant)
    )
    task.priority = 1 + max((t.priority for t in tasks), default=0)
    fresh = json.loads(task.plan_json)
    if fresh.get("targetId") != plan["targetId"]:
        raise ValueError("Target changed")
    fresh.update(botMode="direct", intentDecision=decision.to_payload(), continuousTurn=msg.id)
    if assistant:
        fresh.update(codingAssistant=role, routing="coding_assistant")
    if bindings:
        for key in ("agentProfileId", "agentMentionAlias", "agentProfileDisplayName"):
            fresh[key] = plan[key]
    if native:
        fresh["nativeSession"] = native
        if plan.get("liveInput") and not evidence:
            fresh["liveInput"] = True
    if evidence:
        fresh["turnHandoff"] = evidence
    elif parents:
        fresh["followupSource"] = project_source(db, session, previous)
    task.plan_json = json.dumps(fresh)
    db.add(task)
    db.flush()
    if request_start(db, task, desktop=True) != "queued":
        raise ValueError("Check scope or budget")
    return db.exec(select(TaskRun).where(TaskRun.task_id == task.id)).one()


def advance(db, sid):
    # Legacy task creation commits internally. Savepoints keep those commits inside
    # the queue's writer transaction so crash/restart cannot duplicate a request.
    _reserve(db, sid)
    row = db.get(BotTurnQueue, sid)
    if not row or row.status != "waiting":
        db.rollback()
        return False
    state = json.loads(row.state_json)
    run = latest(db, sid)
    session = db.get(Session, sid)
    reason = "执行或配置已变化，或当前请求无法安全派发。请核对任务、预算与范围。"
    try:
        plan = direct(db, session, run)
        if not plan or session.archived_at or state["anchor"] != run.id:
            raise ValueError("Stale")
        if run.state not in TERMINAL:
            # Wake normal lease recovery for an abandoned writer. Never start
            # its follow-up until recovery has settled the original attempt.
            ready = run.state == "queued" or (
                run.lease_expires_at is not None and run.lease_expires_at < utc_now()
            )
            db.rollback()
            return ready
        if run.state == "completed":
            require_task_run_scope_passed(db, run.id)
        elif run.id != state.get("approvedRecovery"):
            reason = "上一轮未成功，已暂停。核对工作树后可用新对话继续。"
            raise ValueError("Incomplete")
        if state["owner"] != binding(db, session, plan):
            raise ValueError("Owner changed")
        native = None
        if plan.get("nativeSession"):
            native = "resume" if run.state == "completed" else "new"
        with db.begin_nested(), DB(bind=db.connection(), join_transaction_mode="create_savepoint") as child:
            follow = stage_direct(
                child, child.get(Session, sid), plan, state["items"][0]["text"], native=native
            )
            if adapter_type_for_run(child, follow) != adapter_type_for_run(db, run):
                raise ValueError("Provider changed")
            state["anchor"] = follow.id
    except Exception as exc:
        log.info("Paused direct follow-up (%s)", type(exc).__name__)
        row.status = "paused"
        state["reason"] = reason
        store(db, row, state)
        return False
    state["items"].pop(0)
    store(db, row, state)
    return True


def advance_waiting(db):
    waiting = db.exec(select(BotTurnQueue.id).where(BotTurnQueue.status == "waiting")).all()
    # Once the last item is admitted, the queue is empty. Its persisted
    # TaskRun still needs a wake for dispatch or recovery after a crash.
    any_ready = (
        db.exec(
            select(TaskRun.id)
            .join(Task, Task.id == TaskRun.task_id)
            .where(
                TaskRun.state.in_(ACTIVE_STATES),
                or_(TaskRun.state == "queued", TaskRun.lease_expires_at < utc_now()),
                Task.plan_json.contains('"continuousTurn"'),
            )
        ).first()
        is not None
    )
    for sid in waiting:
        if advance(db, sid):
            any_ready = True
    return any_ready
