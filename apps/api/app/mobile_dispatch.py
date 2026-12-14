"""Server-side authorization for the initial attempt of a confirmed mobile assignment."""
import json

from sqlmodel import select

from app.models import Agent, Session, Task, TaskRun
from app.operations import options
from app.scheduler import apply_scheduler_decision, evaluate_scheduler_readiness
from app.target_registry import DEMO_BACKEND_TARGET_ID, DEMO_FRONTEND_TARGET_ID

TARGETS = {"frontend_change": DEMO_FRONTEND_TARGET_ID, "backend_change": DEMO_BACKEND_TARGET_ID}
WAITING = ("pending", "waiting_dependency", "waiting_target_lock")


def eligible(db, task, plan):
    from app.routes.messages import _should_auto_start_task

    session = db.get(Session, task.session_id)
    agent = db.get(Agent, task.assigned_agent_id) if task.assigned_agent_id else None
    return bool(
        session and session.session_type == "demo" and not session.archived_at
        and session.id in options().mobile and agent and agent.enabled
        and task.created_by_message_id and task.intent_type in TARGETS
        and agent.role == plan.get("assignedRole")
        and plan.get("targetId") == TARGETS[task.intent_type]
        and plan.get("planner") == "direct_assignment_v1" and plan.get("routing") == "direct_mention"
        and not plan.get("readOnly") and not plan.get("groupAssignment")
        and not plan.get("pmoDecision") and not plan.get("requiresApproval")
        and _should_auto_start_task(db, task, plan)
    )


def authorized(db, task):
    plan = json.loads(task.plan_json)
    return (task.status in WAITING and plan.get("mobileDispatch") == task.created_by_message_id
            and plan.get("autoStart") is True and eligible(db, task, plan))


def request_start(db, task):
    """Called only after mobile.perform has authenticated and confirmed the new message."""
    plan = json.loads(task.plan_json)
    if plan.get("autoStart") is not False or task.status not in WAITING:
        return None
    plan.update(autoStart=True, mobileDispatch=task.created_by_message_id)
    if not eligible(db, task, plan):
        return None
    task.plan_json = json.dumps(plan, separators=(",", ":"))
    db.add(task)
    db.commit()
    return enqueue(db, task)


def enqueue(db, task):
    from app.task_runs import create_task_run, TaskRunLifecycleError

    if db.exec(select(TaskRun.id).where(TaskRun.task_id == task.id)).first():
        return "queued"
    if not authorized(db, task):
        return None
    decision = evaluate_scheduler_readiness(db, task)
    if not decision.runnable:
        if task.status != decision.state:
            apply_scheduler_decision(db, task, decision)
        return decision.state
    try:
        create_task_run(db, task.id, automatic_mobile=True)
        return "queued"
    except TaskRunLifecycleError:
        db.rollback()
        db.refresh(task)
        if db.exec(select(TaskRun.id).where(TaskRun.task_id == task.id)).first():
            return "queued"
        if task.status in ("waiting_dependency", "waiting_target_lock"):
            return task.status
        # Do not retry a rejected launch every time the dispatcher wakes.
        plan = json.loads(task.plan_json)
        plan["autoStart"] = False
        task.plan_json = json.dumps(plan, separators=(",", ":"))
        task.status = "blocked"
        db.add(task)
        db.commit()
        return "blocked"


def enqueue_waiting(db):
    sessions = options().mobile
    if not sessions:
        return False
    query = (select(Task).where(Task.session_id.in_(sessions), Task.status.in_(WAITING),
                                Task.plan_json.contains('"mobileDispatch"'),
                                ~select(TaskRun.id).where(TaskRun.task_id == Task.id).exists())
             .order_by(Task.created_at, Task.id))
    queued = False
    for task in db.exec(query).all():
        if enqueue(db, task) == "queued":
            queued = True
    return queued
