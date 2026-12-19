"""Initial dispatch of explicitly confirmed direct assignments."""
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
    if not session or session.archived_at or task.intent_type not in TARGETS:
        return False
    if "desktopDispatch" in plan:
        if "remoteWorker" in plan or "mobileDispatch" in plan:
            return False
        from app.models import Message
        msg = db.get(Message, task.created_by_message_id)
        if not msg or msg.session_id != session.id or msg.sender_type != "user" or msg.message_kind != "chat":
            return False
        context = json.loads(msg.context_json)
        if (context.get("_botMode") != "direct" or context.get("_directStartMessage") != msg.id
                or context.get("_reviewRepairBinding")):
            return False
    elif "remoteWorker" in plan:
        config = options()
        if not isinstance(plan["remoteWorker"], str):
            return False
        binding = config.workers.get(plan["remoteWorker"])
        if (not binding or not binding.allowTasks or binding.session != session.id
                or binding.profile != plan.get("agentProfileId")):
            return False
        from app.custom_agents import require_custom_agent
        try:
            require_custom_agent(db, session.workspace_id, binding.profile)
        except ValueError:
            return False
    elif session.id not in options().mobile:
        return False
    expected = TARGETS[task.intent_type]
    if session.session_type == "project":
        from app.managed_projects import project_target
        try:
            target = project_target(db, session)
        except ValueError:
            return False
        if task.intent_type != target.type + "_change":
            return False
        expected = target.target_id
    elif session.session_type != "demo":
        return False
    return bool(
        agent and agent.enabled and task.created_by_message_id
        and agent.role == plan.get("assignedRole")
        and plan.get("targetId") == expected
        and plan.get("planner") == "direct_assignment_v1"
        and (plan.get("routing") == "direct_mention" or
             ("desktopDispatch" in plan and plan.get("routing") == "coding_assistant"
              and plan.get("codingAssistant") == agent.role))
        and not plan.get("readOnly") and not plan.get("groupAssignment")
        and not plan.get("pmoDecision") and not plan.get("requiresApproval")
        and _should_auto_start_task(db, task, plan)
    )


def authorized(db, task):
    plan = json.loads(task.plan_json)
    return (task.status in WAITING and plan.get("desktopDispatch", plan.get("mobileDispatch")) == task.created_by_message_id
            and plan.get("autoStart") is True and eligible(db, task, plan))


def request_start(db, task, *, worker=None, desktop=False):
    """Called after the submitting route has confirmed the new message."""
    plan = json.loads(task.plan_json)
    if plan.get("autoStart") is not False or task.status not in WAITING:
        return None
    plan["autoStart"] = True
    plan["desktopDispatch" if desktop else "mobileDispatch"] = task.created_by_message_id
    if worker:
        plan["remoteWorker"] = worker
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
    config = options()
    sessions = set(config.mobile) | {w.session for w in config.workers.values() if w.allowTasks}
    scope = (Task.session_id.in_(sessions) & Task.plan_json.contains('"mobileDispatch"'))
    query = (select(Task).where(scope | Task.plan_json.contains('"desktopDispatch"'), Task.status.in_(WAITING),
                                ~select(TaskRun.id).where(TaskRun.task_id == Task.id).exists())
             .order_by(Task.created_at, Task.id))
    queued = False
    for task in db.exec(query).all():
        if enqueue(db, task) == "queued":
            queued = True
    return queued
