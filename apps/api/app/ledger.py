import json
from typing import Any, Optional

from sqlalchemy import func
from sqlalchemy.dialects.sqlite import insert
from sqlmodel import Session as DbSession
from sqlmodel import select

from app.models import (
    Agent,
    Artifact,
    Deployment,
    Diff,
    Message,
    Preview,
    Review,
    SessionExecutionLedger,
    Task,
    TaskRun,
    utc_now,
)


def get_or_create_session_ledger(
    db: DbSession,
    session_id: str,
) -> SessionExecutionLedger:
    query = select(SessionExecutionLedger).where(SessionExecutionLedger.session_id == session_id)
    ledger = db.exec(query).first()
    if ledger is not None:
        return ledger

    now = utc_now()
    # Parallel writers can observe the same missing ledger. Keep the winner's
    # identity and evidence without swallowing unrelated integrity failures.
    db.execute(
        insert(SessionExecutionLedger)
        .values(session_id=session_id, summary_md="No goal captured yet.", created_at=now, updated_at=now)
        .on_conflict_do_nothing(index_elements=["session_id"])
    )
    db.commit()
    return db.exec(query).one()


def refresh_session_ledger(
    db: DbSession,
    session_id: str,
) -> SessionExecutionLedger:
    ledger = get_or_create_session_ledger(db, session_id)
    # Keep selections inside SQLite: task/run history and large patches are not
    # needed to construct the latest-session summary.
    tasks = select(Task.id).where(Task.session_id == session_id)
    runs = select(TaskRun.id).where(TaskRun.task_id.in_(tasks))
    run_order = (TaskRun.created_at.desc(), TaskRun.id.desc())
    latest_task_id = db.exec(tasks.order_by(Task.priority.desc(), Task.created_at.desc(), Task.id.desc()).limit(1)).first()
    latest_run_id = db.exec(runs.order_by(*run_order).limit(1)).first()
    last_successful_run = db.exec(select(TaskRun).where(
        TaskRun.task_id.in_(tasks), TaskRun.state == "completed",
    ).order_by(*run_order).limit(1)).first()
    diff_id = db.exec(_latest_artifact(runs, "diff")).first()
    changed_files = db.exec(select(Diff.changed_files_json).where(Diff.artifact_id == diff_id).limit(1)).first() if diff_id else None
    review_summary = db.exec(select(Review.summary).where(Review.artifact_id == _latest_artifact(runs, "review").scalar_subquery()).limit(1)).first()
    latest_preview = db.exec(select(Preview).where(Preview.artifact_id == _latest_artifact(runs, "preview").scalar_subquery()).limit(1)).first()
    latest_deployment = db.exec(select(Deployment).where(Deployment.artifact_id == _latest_artifact(runs, "deployment").scalar_subquery()).limit(1)).first()

    now = utc_now()
    ledger.current_goal = _latest_user_goal(db, session_id)
    ledger.active_agents_json = json.dumps(
        _active_agent_roles(db, session_id),
        separators=(",", ":"),
    )
    ledger.latest_task_id = latest_task_id
    ledger.latest_task_run_id = latest_run_id
    ledger.latest_diff_artifact_id = diff_id
    ledger.latest_changed_files_json = json.dumps(
        _json_list(changed_files or "[]"),
        separators=(",", ":"),
    )
    ledger.latest_preview_id = (
        latest_preview.id if latest_preview is not None else None
    )
    ledger.latest_preview_url = (
        latest_preview.url if latest_preview is not None else None
    )
    ledger.latest_preview_health = (
        latest_preview.health_status if latest_preview is not None else None
    )
    ledger.latest_deployment_id = (
        latest_deployment.id if latest_deployment is not None else None
    )
    ledger.latest_deployment_provider = (
        latest_deployment.provider if latest_deployment is not None else None
    )
    ledger.latest_deployment_status = (
        latest_deployment.status if latest_deployment is not None else None
    )
    ledger.last_successful_adapter = (
        adapter_type_for_task_run(db, last_successful_run)
        if last_successful_run is not None
        else None
    )
    ledger.summary_md = _summary_md(ledger, review_summary)
    ledger.updated_at = now
    db.add(ledger)
    db.commit()
    db.refresh(ledger)
    return ledger


def refresh_session_ledger_for_task_run(
    db: DbSession,
    task_run_id: str,
) -> Optional[SessionExecutionLedger]:
    task_run = db.get(TaskRun, task_run_id)
    if task_run is None:
        return None
    task = db.get(Task, task_run.task_id)
    if task is None:
        return None
    return refresh_session_ledger(db, task.session_id)


def active_agents_for_ledger(ledger: SessionExecutionLedger) -> list[str]:
    return _json_list(ledger.active_agents_json)


def changed_files_for_ledger(ledger: SessionExecutionLedger) -> list[str]:
    return _json_list(ledger.latest_changed_files_json)


def adapter_type_for_task_run(db: DbSession, task_run: TaskRun) -> str:
    metrics = _json_dict(task_run.metrics_json)
    adapter_type = metrics.get("adapterType")
    if isinstance(adapter_type, str) and adapter_type:
        return adapter_type

    agent = db.get(Agent, task_run.agent_id)
    return agent.adapter_type if agent is not None else "unknown"


def _latest_user_goal(db: DbSession, session_id: str) -> Optional[str]:
    return db.exec(
        select(Message.content_md)
        .where(Message.session_id == session_id, Message.sender_type == "user")
        .order_by(Message.created_at.desc(), Message.id.desc()).limit(1)
    ).first()


def _active_agent_roles(db: DbSession, session_id: str) -> list[str]:
    # Historical role order is the first matching task's order, including
    # completed tasks. Rank within a role before returning the ordered names.
    first_role_tasks = select(
        Agent.role, Task.priority, Task.created_at, Task.id,
        func.row_number().over(
            partition_by=Agent.role, order_by=(Task.priority, Task.created_at, Task.id),
        ).label("role_rank"),
    ).select_from(Task).join(Agent, Task.assigned_agent_id == Agent.id).where(
        Task.session_id == session_id,
    ).subquery()
    col = first_role_tasks.c
    return list(db.exec(select(col.role).where(col.role_rank == 1).order_by(col.priority, col.created_at, col.id)).all())


def _latest_artifact(run_ids, artifact_type: str):
    return select(Artifact.id).where(
        Artifact.task_run_id.in_(run_ids), Artifact.artifact_type == artifact_type,
    ).order_by(Artifact.created_at.desc(), Artifact.id.desc()).limit(1)


def _summary_md(
    ledger: SessionExecutionLedger,
    latest_review_summary: Optional[str] = None,
) -> str:
    lines = []
    if ledger.current_goal:
        lines.append(f"Current goal: {ledger.current_goal}")
    active_agents = active_agents_for_ledger(ledger)
    if active_agents:
        lines.append(f"Active agents: {', '.join('@' + role for role in active_agents)}")
    if ledger.latest_changed_files_json != "[]":
        changed_files = changed_files_for_ledger(ledger)
        if changed_files:
            lines.append(f"Changed files: {', '.join(changed_files)}")
    if ledger.latest_preview_url:
        lines.append(
            f"Preview: {ledger.latest_preview_url} ({ledger.latest_preview_health})"
        )
    if ledger.latest_deployment_id:
        lines.append(
            "Deployment: "
            f"{ledger.latest_deployment_provider} ({ledger.latest_deployment_status})"
        )
    if latest_review_summary:
        lines.append(f"Review: {latest_review_summary}")
    if ledger.last_successful_adapter:
        lines.append(f"Last successful adapter: {ledger.last_successful_adapter}")
    return "\n".join(lines) if lines else "No goal captured yet."


def _json_list(value: str) -> list[str]:
    try:
        parsed = json.loads(value)
    except json.JSONDecodeError:
        return []
    if not isinstance(parsed, list):
        return []
    return [item for item in parsed if isinstance(item, str)]


def _json_dict(value: str) -> dict[str, Any]:
    try:
        parsed = json.loads(value)
    except json.JSONDecodeError:
        return {}
    return parsed if isinstance(parsed, dict) else {}
