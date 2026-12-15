"""Commit-time execution ownership checks and fenced terminal recovery."""

from collections.abc import Callable
from dataclasses import dataclass, field
import json
from typing import Any, Optional, TYPE_CHECKING

from sqlalchemy import func, inspect as sa_inspect, update
from sqlmodel import Session as DbSession
from sqlmodel import select

from app.execution_ownership import (
    _ExecutionLeaseToken,
    _RecoveredTaskRunState,
    _execution_lease_ownership_error,
    _queue_entry_matches_execution_lease,
)
from app.models import SessionQueueEntry, TargetLock, Task, TaskRun
from app.models import Session as AgentHubSession
from app.scheduler import target_id_for_task, write_lock_required_for_task
from app.session_queue import target_lock_key_for_target
from app.task_run_scope import TaskRunScopeError, get_task_run_target_lock_acquisition_context
from app.task_runs import ACTIVE_STATES, transition_task_run

if TYPE_CHECKING:
    from app.run_engine import _ExecutionLeaseController


class _RequestPersistenceOwnershipError(TaskRunScopeError):
    pass


def _request_persistence_ownership_error(
    exc: TaskRunScopeError,
) -> _RequestPersistenceOwnershipError:
    return _RequestPersistenceOwnershipError(exc.error_code, exc.message)


@dataclass
class _FinalizerCommitFence:
    token: _ExecutionLeaseToken
    authorized_terminal_state: Optional[str] = None
    pending_terminal_state: Optional[str] = None
    on_terminal_commit: Optional[Callable[[], bool]] = field(
        default=None,
        repr=False,
    )

    def after_commit(self, db: DbSession) -> None:
        if self.pending_terminal_state is None:
            return
        self.authorized_terminal_state = self.pending_terminal_state
        self.pending_terminal_state = None
        if self.on_terminal_commit is not None and not self.on_terminal_commit():
            raise _execution_lease_ownership_error()

    def after_rollback(self, db: DbSession) -> None:
        self.pending_terminal_state = None

    def before_commit(self, db: DbSession) -> None:
        try:
            # Validation reads must not flush the pending terminal transition
            # before its identity and collecting_diff history have been checked.
            with db.no_autoflush:
                self._before_commit(db)
        except TaskRunScopeError:
            raise
        except Exception as exc:
            raise _execution_lease_ownership_error() from exc

    def _before_commit(self, db: DbSession) -> None:
        connection = db.connection()
        task_run_row = self._task_run_row(connection)
        if task_run_row is None or not self._matches_task_run_identity(task_run_row):
            raise _execution_lease_ownership_error()

        if self.authorized_terminal_state is not None:
            if task_run_row["state"] != self.authorized_terminal_state:
                raise _execution_lease_ownership_error()
            pre_terminal = False
        else:
            pre_terminal = task_run_row["state"] == "collecting_diff"
            if not pre_terminal:
                raise _execution_lease_ownership_error()
        if not pre_terminal and (
            self._session_task_run_state(db) != self.authorized_terminal_state
        ):
            raise _execution_lease_ownership_error()

        task_run_update = (
            update(TaskRun)
            .where(TaskRun.id == self.token.task_run_id)
            .where(TaskRun.task_id == self.token.task_id)
            .where(TaskRun.runner_id == self.token.runner_id)
            .where(TaskRun.adapter_run_id == self.token.adapter_run_id)
            .where(TaskRun.state == task_run_row["state"])
            .where(TaskRun.metrics_json == task_run_row["metrics_json"])
        )
        if pre_terminal:
            task_run_update = task_run_update.where(
                func.julianday(TaskRun.lease_expires_at) > func.julianday("now")
            )
        task_run_cas = connection.execute(
            task_run_update.values(updated_at=TaskRun.updated_at)
        )
        if task_run_cas.rowcount != 1:
            raise _execution_lease_ownership_error()

        fenced_task_run_row = self._task_run_row(connection)
        if (
            fenced_task_run_row is None
            or not self._matches_task_run_identity(fenced_task_run_row)
            or fenced_task_run_row["state"] != task_run_row["state"]
            or fenced_task_run_row["metrics_json"] != task_run_row["metrics_json"]
            or (pre_terminal and not fenced_task_run_row["lease_is_current"])
        ):
            raise _execution_lease_ownership_error()

        task_row = connection.execute(
            select(
                Task.id,
                Task.session_id,
                Task.intent_type,
                Task.plan_json,
            ).where(Task.id == self.token.task_id)
        ).mappings().one_or_none()
        session_row = connection.execute(
            select(AgentHubSession.id, AgentHubSession.workspace_id).where(
                AgentHubSession.id == self.token.session_id
            )
        ).mappings().one_or_none()
        queue_row = connection.execute(
            select(
                SessionQueueEntry.id,
                SessionQueueEntry.task_run_id,
                SessionQueueEntry.task_id,
                SessionQueueEntry.session_id,
                SessionQueueEntry.access_mode,
                SessionQueueEntry.target_id,
                SessionQueueEntry.target_lock_key,
                SessionQueueEntry.state,
                SessionQueueEntry.started_at,
            ).where(SessionQueueEntry.id == self.token.queue_entry_id)
        ).mappings().one_or_none()
        if (
            task_row is None
            or task_row["id"] != self.token.task_id
            or task_row["session_id"] != self.token.session_id
            or not self._matches_task_execution_decision(db, task_row)
            or session_row is None
            or session_row["id"] != self.token.session_id
            or session_row["workspace_id"] != self.token.workspace_id
            or not self._matches_queue(queue_row, pre_terminal=pre_terminal)
        ):
            raise _execution_lease_ownership_error()

        if self.token.access_mode == "write":
            self._require_write_lock(connection, pre_terminal=pre_terminal)
        elif self.token.access_mode != "readonly":
            raise _execution_lease_ownership_error()

        if pre_terminal:
            self.pending_terminal_state = self._pending_terminal_transition(db)

    def _task_run_row(self, connection: Any) -> Any:
        return connection.execute(
            select(
                TaskRun.id,
                TaskRun.task_id,
                TaskRun.runner_id,
                TaskRun.adapter_run_id,
                TaskRun.state,
                TaskRun.lease_expires_at,
                TaskRun.metrics_json,
                (
                    func.julianday(TaskRun.lease_expires_at)
                    > func.julianday("now")
                ).label("lease_is_current"),
            ).where(TaskRun.id == self.token.task_run_id)
        ).mappings().one_or_none()

    def _matches_task_run_identity(self, row: Any) -> bool:
        if (
            row["id"] != self.token.task_run_id
            or row["task_id"] != self.token.task_id
            or row["runner_id"] != self.token.runner_id
            or row["adapter_run_id"] != self.token.adapter_run_id
        ):
            return False
        try:
            metrics = json.loads(row["metrics_json"])
        except (TypeError, json.JSONDecodeError):
            return False
        binding = metrics.get("taskRunExecutionAccessBinding")
        return bool(
            isinstance(binding, dict)
            and binding.get("taskRunId") == self.token.task_run_id
            and binding.get("taskId") == self.token.task_id
            and binding.get("sessionId") == self.token.session_id
            and binding.get("queueEntryId") == self.token.queue_entry_id
            and binding.get("runnerId") == self.token.runner_id
            and binding.get("accessMode") == self.token.access_mode
            and binding.get("executionAttemptId")
            == self.token.execution_attempt_id
        )

    def _matches_task_execution_decision(
        self,
        db: DbSession,
        row: Any,
    ) -> bool:
        durable_task = Task(
            id=row["id"],
            session_id=row["session_id"],
            title="",
            intent_type=row["intent_type"],
            plan_json=row["plan_json"],
        )
        return bool(
            target_id_for_task(durable_task, db) == self.token.target_id
            and write_lock_required_for_task(durable_task)
            == self.token.task_write_lock_required
        )

    def _matches_queue(self, row: Any, *, pre_terminal: bool) -> bool:
        if (
            row is None
            or row["id"] != self.token.queue_entry_id
            or row["task_run_id"] != self.token.task_run_id
            or row["task_id"] != self.token.task_id
            or row["session_id"] != self.token.session_id
            or row["access_mode"] != self.token.access_mode
            or row["target_id"] != self.token.target_id
            or row["started_at"] is None
        ):
            return False
        if pre_terminal:
            if row["state"] != "running":
                return False
        elif (
            self.authorized_terminal_state is None
            or row["state"]
            not in {"running", self.authorized_terminal_state}
        ):
            return False
        if self.token.access_mode == "write":
            return row["target_lock_key"] == target_lock_key_for_target(
                self.token.target_id
            )
        return self.token.access_mode == "readonly" and row["target_lock_key"] is None

    def _require_write_lock(
        self,
        connection: Any,
        *,
        pre_terminal: bool,
    ) -> None:
        exact_lock = connection.execute(
            select(
                TargetLock.id,
                TargetLock.lock_key,
                TargetLock.target_id,
                TargetLock.session_id,
                TargetLock.task_run_id,
                TargetLock.worker_id,
                TargetLock.mode,
                TargetLock.state,
                TargetLock.lease_expires_at,
                (
                    func.julianday(TargetLock.lease_expires_at)
                    > func.julianday("now")
                ).label("lease_is_current"),
            ).where(TargetLock.id == self.token.expected_lock_id)
        ).mappings().one_or_none()
        if exact_lock is None or (
            exact_lock["id"] != self.token.expected_lock_id
            or exact_lock["target_id"] != self.token.target_id
            or exact_lock["session_id"] != self.token.session_id
            or exact_lock["task_run_id"] != self.token.task_run_id
            or exact_lock["mode"] != "write"
        ):
            raise _execution_lease_ownership_error()

        held_lock_id = connection.execute(
            select(TargetLock.id)
            .where(TargetLock.target_id == self.token.target_id)
            .where(TargetLock.lock_key == exact_lock["lock_key"])
            .where(TargetLock.state == "held")
        ).scalar_one_or_none()
        if exact_lock["state"] == "held":
            if (
                exact_lock["worker_id"] != self.token.runner_id
                or exact_lock["lease_expires_at"] is None
                or not exact_lock["lease_is_current"]
                or held_lock_id != self.token.expected_lock_id
            ):
                raise _execution_lease_ownership_error()
            return
        if (
            pre_terminal
            or exact_lock["state"] not in {"released", "stale_released"}
            or exact_lock["worker_id"] is not None
            or exact_lock["lease_expires_at"] is not None
            or held_lock_id is not None
        ):
            raise _execution_lease_ownership_error()

    def _session_task_run_state(self, db: DbSession) -> Optional[str]:
        for candidate in db.identity_map.values():
            if (
                isinstance(candidate, TaskRun)
                and candidate.id == self.token.task_run_id
            ):
                return candidate.state
        return None

    def _pending_terminal_transition(self, db: DbSession) -> Optional[str]:
        for candidate in db.identity_map.values():
            if not isinstance(candidate, TaskRun) or candidate.id != self.token.task_run_id:
                continue
            if candidate.state == "collecting_diff":
                return None
            from app.worker_dialogue import WAIT

            if candidate.state not in {"completed", "failed"} and not (
                candidate.state == "interrupted" and candidate.error_code == WAIT
            ):
                raise _execution_lease_ownership_error()
            candidate_state = sa_inspect(candidate)
            state_history = candidate_state.attrs.state.history
            if (
                not candidate_state.persistent
                or candidate not in db.dirty
                or tuple(state_history.added) != (candidate.state,)
                or tuple(state_history.deleted) != ("collecting_diff",)
                or not self._matches_task_run_identity(
                    {
                        "id": candidate.id,
                        "task_id": candidate.task_id,
                        "runner_id": candidate.runner_id,
                        "adapter_run_id": candidate.adapter_run_id,
                        "metrics_json": candidate.metrics_json,
                    }
                )
            ):
                raise _execution_lease_ownership_error()
            return candidate.state
        raise _execution_lease_ownership_error()


def _task_run_row_matches_execution_identity(
    task_run_row: Any,
    token: _ExecutionLeaseToken,
) -> bool:
    if (
        task_run_row is None
        or task_run_row["id"] != token.task_run_id
        or task_run_row["task_id"] != token.task_id
        or task_run_row["runner_id"] != token.runner_id
        or task_run_row["adapter_run_id"] != token.adapter_run_id
        or task_run_row["state"] != "collecting_diff"
    ):
        return False
    try:
        metrics = json.loads(task_run_row["metrics_json"])
    except (TypeError, json.JSONDecodeError):
        return False
    binding = metrics.get("taskRunExecutionAccessBinding")
    return bool(
        isinstance(binding, dict)
        and binding.get("taskRunId") == token.task_run_id
        and binding.get("taskId") == token.task_id
        and binding.get("sessionId") == token.session_id
        and binding.get("queueEntryId") == token.queue_entry_id
        and binding.get("runnerId") == token.runner_id
        and binding.get("accessMode") == token.access_mode
        and binding.get("executionAttemptId") == token.execution_attempt_id
    )


def _recover_finalizer_scope_error(
    db: DbSession,
    task_run_id: str,
    error: TaskRunScopeError,
    lease_controller: "_ExecutionLeaseController",
) -> tuple[bool, Optional[_RecoveredTaskRunState]]:
    bind = db.get_bind()
    try:
        db.rollback()
    except Exception:
        pass

    token = lease_controller._token
    if token is None or token.task_run_id != task_run_id:
        return False, None
    try:
        with DbSession(bind) as recovery_db:
            connection = recovery_db.connection()
            connection.exec_driver_sql("BEGIN IMMEDIATE")
            recovery_db.expire_all()
            task_run_row = connection.execute(
                select(
                    TaskRun.id,
                    TaskRun.task_id,
                    TaskRun.runner_id,
                    TaskRun.adapter_run_id,
                    TaskRun.state,
                    TaskRun.lease_expires_at,
                    TaskRun.metrics_json,
                    TaskRun.error_code,
                    TaskRun.error_message,
                    TaskRun.updated_at,
                    TaskRun.ended_at,
                    (
                        func.julianday(TaskRun.lease_expires_at)
                        > func.julianday("now")
                    ).label("lease_is_current"),
                ).where(TaskRun.id == task_run_id)
            ).mappings().one_or_none()
            if task_run_row is None:
                recovery_db.rollback()
                return True, None
            if task_run_row["state"] not in ACTIVE_STATES:
                recovered_state = _RecoveredTaskRunState(
                    state=task_run_row["state"],
                    error_code=task_run_row["error_code"],
                    error_message=task_run_row["error_message"],
                    updated_at=task_run_row["updated_at"],
                    ended_at=task_run_row["ended_at"],
                )
                recovery_db.rollback()
                return True, recovered_state
            task = recovery_db.get(Task, token.task_id)
            session = recovery_db.get(AgentHubSession, token.session_id)
            queue_entry = recovery_db.get(SessionQueueEntry, token.queue_entry_id)
            exact_owner = bool(
                _task_run_row_matches_execution_identity(task_run_row, token)
                and task_run_row["lease_expires_at"] is not None
                and task_run_row["lease_is_current"]
                and task is not None
                and task.id == token.task_id
                and task.session_id == token.session_id
                and target_id_for_task(task, recovery_db) == token.target_id
                and write_lock_required_for_task(task)
                == token.task_write_lock_required
                and session is not None
                and session.id == token.session_id
                and session.workspace_id == token.workspace_id
                and _queue_entry_matches_execution_lease(queue_entry, token)
            )
            if token.access_mode == "write":
                acquisition = get_task_run_target_lock_acquisition_context(
                    task_run_id
                )
                durable_lock_row = connection.execute(
                    select(
                        TargetLock.id,
                        TargetLock.target_id,
                        TargetLock.session_id,
                        TargetLock.task_run_id,
                        TargetLock.worker_id,
                        TargetLock.mode,
                        TargetLock.state,
                        TargetLock.lease_expires_at,
                        (
                            func.julianday(TargetLock.lease_expires_at)
                            > func.julianday("now")
                        ).label("lease_is_current"),
                    ).where(TargetLock.id == token.expected_lock_id)
                ).mappings().one_or_none()
                exact_owner = bool(
                    exact_owner
                    and acquisition is not None
                    and acquisition.task_run_id == token.task_run_id
                    and acquisition.target_id == token.target_id
                    and acquisition.session_id == token.session_id
                    and acquisition.worker_id == token.runner_id
                    and acquisition.lock_id == token.expected_lock_id
                    and durable_lock_row is not None
                    and durable_lock_row["id"] == token.expected_lock_id
                    and durable_lock_row["target_id"] == token.target_id
                    and durable_lock_row["session_id"] == token.session_id
                    and durable_lock_row["task_run_id"] == token.task_run_id
                    and durable_lock_row["worker_id"] == token.runner_id
                    and durable_lock_row["mode"] == "write"
                    and durable_lock_row["state"] == "held"
                    and durable_lock_row["lease_expires_at"] is not None
                    and durable_lock_row["lease_is_current"]
                )
            if not exact_owner:
                recovery_db.rollback()
                return True, None
            recovered = transition_task_run(
                recovery_db,
                task_run_id,
                "failed",
                error_code=error.error_code,
                error_message=error.message,
            )
            return True, _RecoveredTaskRunState(
                state=recovered.state,
                error_code=recovered.error_code,
                error_message=recovered.error_message,
                updated_at=recovered.updated_at,
                ended_at=recovered.ended_at,
            )
    except Exception:
        return False, None
