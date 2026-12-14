"""Read-only inputs for a single Session task list, never shared between requests."""
from collections import defaultdict

from sqlmodel import Session as DbSession, select

from app.models import (
    Agent, Artifact, PreviewDeployJob, SessionQueueEntry, TargetLock, Task, TaskRun, TaskRunEvent,
)


class TaskListProjection:
    def __init__(self, db: DbSession, session_id: str):
        from app.dag_integration import _json
        from app.preview_deploy_jobs import _job_payload
        from app.session_queue import _queue_diagnostics
        from app.target_locks import _lock_payload

        # Use subqueries rather than binding one SQLite variable per historical run.
        tasks = select(Task.id).where(Task.session_id == session_id)
        runs = select(TaskRun.id).where(TaskRun.task_id.in_(tasks))
        assigned = select(Task.assigned_agent_id).where(Task.session_id == session_id)
        executing = select(TaskRun.agent_id).where(TaskRun.task_id.in_(tasks))
        # Keep strong references so adapter_type_for_run's db.get also hits the identity map.
        self.agents = {a.id: a for a in db.exec(select(Agent).where(Agent.id.in_(assigned.union(executing))))}
        self.runs: dict[str, list[TaskRun]] = defaultdict(list)
        for run in db.exec(select(TaskRun).where(TaskRun.task_id.in_(tasks))
                           .order_by(TaskRun.created_at, TaskRun.id)):
            self.runs[run.task_id].append(run)

        self.queues = {
            row.task_run_id: _queue_diagnostics(row)
            for row in db.exec(select(SessionQueueEntry).where(SessionQueueEntry.task_run_id.in_(runs)))
        }
        self.locks = {}
        for lock in db.exec(select(TargetLock).where(TargetLock.task_run_id.in_(runs))):
            # Like lock_diagnostics_for_task_run, retain the first matching lock.
            self.locks.setdefault(lock.task_run_id, _lock_payload(lock))
        self.jobs: dict[str, list[dict]] = defaultdict(list)
        for job in db.exec(select(PreviewDeployJob).where(PreviewDeployJob.source_task_run_id.in_(runs))
                           .order_by(PreviewDeployJob.created_at, PreviewDeployJob.id)):
            self.jobs[job.source_task_run_id].append(_job_payload(job))

        latest = (select(TaskRunEvent.payload_json)
                  .where(TaskRunEvent.task_run_id == TaskRun.id, TaskRunEvent.event_type == "approval.requested")
                  .order_by(TaskRunEvent.sequence.desc()).limit(1).scalar_subquery())
        self.approvals = {key: payload for key, payload in db.exec(
            select(TaskRun.id, latest).where(TaskRun.task_id.in_(tasks), TaskRun.state == "waiting_approval")
        )}

        # Only prefetch candidate records. Never infer verification from stored status.
        self.records: dict[str, list[Artifact]] = defaultdict(list)
        for record in db.exec(select(Artifact).where(
            Artifact.task_run_id.in_(runs), Artifact.artifact_type.in_(("integration", "conflict")),
        ).order_by(Artifact.created_at.desc(), Artifact.id.desc())):
            join_id = _json(record.meta_json).get("joinTaskId")
            if isinstance(join_id, str):
                self.records[join_id].append(record)
