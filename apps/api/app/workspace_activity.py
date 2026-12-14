"""A single bounded projection across non-archived Sessions, no log/metric bodies."""
from sqlalchemy import case, func
from sqlmodel import select

from app.models import Session, Task, TaskRun


def workspace_activity(db, workspace_id):
    latest = (select(TaskRun.id).where(TaskRun.task_id == Task.id)
              .order_by(TaskRun.created_at.desc(), TaskRun.id.desc()).limit(1).correlate(Task).scalar_subquery())
    decision = case((func.json_valid(Task.plan_json) == 1, func.json_extract(Task.plan_json, "$.pmoDecision.state")))
    status = case(
        ((TaskRun.state == "interrupted") & (TaskRun.error_code == "WORKER_WAITING"), "collaboration"),
        (TaskRun.id.is_not(None), TaskRun.state),
        (decision.in_(["pending_review", "clarification_needed", "rejected"]), decision),
        else_=Task.status,
    )
    updated = func.coalesce(TaskRun.updated_at, Task.updated_at)
    query = (select(Session.id, Session.title, Task.id, Task.title, TaskRun.id, status, updated)
             .select_from(Session).join(Task, Task.session_id == Session.id).outerjoin(TaskRun, TaskRun.id == latest)
             .where(Session.workspace_id == workspace_id, Session.archived_at.is_(None))
             .order_by(updated.desc(), Task.id.desc()))
    pending = ["waiting_approval", "pending_review", "clarification_needed", "collaboration",
               "blocked", "failed", "retryable", "fallback_available", "interrupted"]
    result = []
    for group, states in (("pending", pending), ("recent", ["completed", "cancelled", "rejected"])):
        rows = db.exec(query.where(status.in_(states)).limit(100)).all()
        for sid, title, tid, task, run, state, stamp in rows[:100]:
            result.append({"id": f"{tid}:{run or 'plan'}:{state}:{stamp.isoformat()}",
                           "sessionId": sid, "session": title[:120], "taskId": tid, "title": task[:200],
                           "group": group, "state": state, "updatedAt": stamp})
    return {"workspaceId": workspace_id, "items": result}
