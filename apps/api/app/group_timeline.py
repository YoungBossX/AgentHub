"""Bounded, read-only inspection of explicit coordinator groups, never a mailbox."""
import json
from datetime import datetime
from typing import Literal

from fastapi import HTTPException
from pydantic import BaseModel
from sqlalchemy import case, func, tuple_
from sqlmodel import Session as DbSession, select

from app.group_planning import GROUP_PLANNER
from app.group_summary_contracts import SUMMARY_SCHEMA
from app.models import Message, Task, TaskRun, TaskRunEvent
from app.task_runs import TASK_RUN_STATES

_EVENT_TYPES = (
    "run.claimed", "run.dispatch_received", "run.claim_released", "task.state", "task.stale", "approval.requested",
    "group.summary.started", "group.summary.completed", "group.summary.superseded",
    "group.summary.failed", "artifact.diff.ready", "artifact.review.ready", "artifact.review.failed",
)


class TimelineTask(BaseModel):
    agentProfileId: str | None = None
    mentionAlias: str | None = None
    taskId: str
    role: str
    status: str
    latestRunId: str | None
    latestRunState: str | None
    attention: Literal["approval", "blocked", "retry"] | None


class TimelineEvent(BaseModel):
    eventId: str
    taskId: str
    runId: str
    sequence: int
    eventType: str
    createdAt: datetime
    state: str | None


class GroupTimeline(BaseModel):
    sessionId: str
    groupId: str
    coordinatorMessageId: str
    execution: Literal["automatic", "manual"]
    tasks: list[TimelineTask]
    events: list[TimelineEvent]
    nextBefore: str | None


def _object(raw: str | None) -> dict:
    try:
        value = json.loads(raw) if raw else None
    except (ValueError, RecursionError):
        return {}
    return value if isinstance(value, dict) else {}


def _missing() -> HTTPException:
    return HTTPException(status_code=404, detail="Group or attempt not found in this Session.")


def _group_tasks(db: DbSession, session_id: str, group_id: str):
    origin = db.exec(select(Message.id).where(
        Message.id == group_id, Message.session_id == session_id, Message.sender_type == "user",
    )).first()
    if origin is None:
        raise _missing()

    latest = select(TaskRun.id).where(TaskRun.task_id == Task.id).order_by(
        TaskRun.created_at.desc(), TaskRun.id.desc(),
    ).correlate(Task).limit(1).scalar_subquery()
    rows = db.exec(
        select(Task.id, Task.status, Task.plan_json, TaskRun.id, TaskRun.state, TaskRun.error_code)
        .select_from(Task).outerjoin(TaskRun, TaskRun.id == latest)
        .where(Task.session_id == session_id, Task.created_by_message_id == group_id)
        .order_by(Task.priority, Task.created_at, Task.id).limit(7)
    ).all()
    if not rows or len(rows) > 6:
        raise _missing()

    tasks = []
    coordinator_id = execution = None
    for task_id, status, raw, run_id, run_state, error_code in rows:
        plan = _object(raw)
        group = plan.get("groupAssignment")
        role = plan.get("assignedRole")
        if (plan.get("planner") != GROUP_PLANNER or not isinstance(group, dict)
                or group.get("id") != group_id or role not in ("frontend", "backend", "qa", "review")):
            raise _missing()
        if not tasks:
            coordinator_id, execution = group.get("coordinatorMessageId"), group.get("execution")
        if (not isinstance(coordinator_id, str) or execution not in ("manual", "automatic")
                or group.get("coordinatorMessageId") != coordinator_id or group.get("execution") != execution):
            raise _missing()
        attention = None
        if run_state == "waiting_approval":
            attention = "approval"
        elif run_state == "interrupted" and group.get("dialogue") and error_code == "WORKER_WAITING":
            attention = None
        elif run_state in ("failed", "interrupted"):
            attention = "retry"
        elif status == "blocked":
            attention = "blocked"
        tasks.append(TimelineTask(taskId=task_id, role=role, status=status,
                                  agentProfileId=plan.get("agentProfileId"), mentionAlias=plan.get("agentMentionAlias"),
                                  latestRunId=run_id, latestRunState=run_state, attention=attention))

    context = db.exec(select(Message.context_json).where(
        Message.id == coordinator_id, Message.session_id == session_id,
        Message.sender_type == "orchestrator", Message.message_kind == "plan",
        Message.parent_message_id == group_id,
    )).first()
    state = _object(context).get("_groupSummary")
    if (not isinstance(state, dict) or state.get("schemaVersion") != SUMMARY_SCHEMA
            or state.get("execution") != execution or state.get("taskIds") != [t.taskId for t in tasks]):
        raise _missing()
    return coordinator_id, execution, tasks


def group_timeline(db: DbSession, session_id: str, group_id: str, *,
                   run_id: str | None, before: str | None, limit: int) -> GroupTimeline:
    # A SQLite legacy SELECT alone does not begin a consistent read snapshot.
    connection = db.connection()
    if connection.dialect.name == "sqlite" and not connection.connection.driver_connection.in_transaction:
        connection.exec_driver_sql("BEGIN")
    coordinator_id, execution, tasks = _group_tasks(db, session_id, group_id)
    scope = [TaskRun.task_id.in_([task.taskId for task in tasks])]
    if run_id is not None:
        scope.append(TaskRun.id == run_id)
        if db.exec(select(TaskRun.id).where(*scope)).first() is None:
            raise _missing()
    event = TaskRunEvent
    scope.append(event.event_type.in_(_EVENT_TYPES))
    order = (event.created_at, event.id)
    if before is not None:
        cursor = db.exec(
            select(*order).join(TaskRun).where(*scope, event.id == before)
        ).first()
        if cursor is None:
            raise HTTPException(status_code=400, detail="Invalid timeline cursor for this scope.")
        scope.append(tuple_(*order) < tuple(cursor))

    # No command or provider output; take a bounded state prefix, never return the payload.
    state_payload = case((event.event_type == "task.state", func.substr(event.payload_json, 1, 4096)))
    rows = db.exec(
        select(event.id, TaskRun.task_id, event.task_run_id, event.sequence,
               event.event_type, event.created_at, state_payload)
        .select_from(event).join(TaskRun).where(*scope)
        .order_by(event.created_at.desc(), event.id.desc()).limit(limit + 1)
    ).all()
    events = []
    for eid, tid, rid, sequence, kind, created, raw in rows[:limit]:
        state = _object(raw).get("state")
        events.append(TimelineEvent(
            eventId=eid, taskId=tid, runId=rid, sequence=sequence, eventType=kind,
            createdAt=created, state=state if isinstance(state, str) and state in TASK_RUN_STATES else None,
        ))
    return GroupTimeline(
        sessionId=session_id, groupId=group_id, coordinatorMessageId=coordinator_id,
        execution=execution, tasks=tasks, events=events,
        nextBefore=events[-1].eventId if len(rows) > limit else None,
    )
