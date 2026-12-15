"""Process-local control keys and target lock generations for active executions."""

from __future__ import annotations

from dataclasses import dataclass, field
import re
import secrets
from threading import RLock


_SHA256_RE = re.compile(r"[0-9a-f]{64}\Z")
_SCOPE_RUNTIME_CONTEXT_LOCK = RLock()
_SCOPE_RUNTIME_CONTEXTS: dict[
    tuple[str, str, str], "ScopeRuntimeContext"
] = {}
_TARGET_LOCK_ACQUISITION_CONTEXTS: dict[
    str, "TargetLockAcquisitionContext"
] = {}


@dataclass(frozen=True)
class ScopeRuntimeContext:
    task_run_id: str
    workspace_id: str
    target_id: str
    policy_identity: str
    baseline_identity: str
    baseline_captured_at: str
    execution_attempt_id: str = field(repr=False)
    control_key: str = field(repr=False)
    trusted_git_dir: str = field(repr=False)
    lock_id: str | None = field(default=None, repr=False)


@dataclass(frozen=True)
class TargetLockAcquisitionContext:
    task_run_id: str
    target_id: str
    session_id: str
    worker_id: str
    lock_id: str = field(repr=False)


class TaskRunScopeError(ValueError):
    def __init__(self, error_code: str, message: str) -> None:
        super().__init__(message)
        self.error_code = error_code
        self.message = message


def new_scope_control_key() -> str:
    return secrets.token_urlsafe(32)


def store_task_run_scope_runtime_context(
    task_run_id: str,
    *,
    trusted_git_dir: str,
    workspace_id: str,
    target_id: str,
    policy_identity: str,
    baseline_identity: str,
    baseline_captured_at: str,
    execution_attempt_id: str,
    lock_id: str | None = None,
    control_key: str | None = None,
) -> ScopeRuntimeContext:
    binding_values = (
        task_run_id,
        trusted_git_dir,
        workspace_id,
        target_id,
        baseline_identity,
        baseline_captured_at,
        execution_attempt_id,
    )
    if (
        any(
            not isinstance(value, str) or not value.strip()
            for value in binding_values
        )
        or not _is_sha256(policy_identity)
        or (
            lock_id is not None
            and (
                not isinstance(lock_id, str)
                or not lock_id.strip()
            )
        )
    ):
        raise TaskRunScopeError(
            "TASK_RUN_SCOPE_UNVERIFIABLE",
            "The task run scope runtime context is unavailable.",
        )
    context = ScopeRuntimeContext(
        task_run_id=task_run_id,
        workspace_id=workspace_id,
        target_id=target_id,
        policy_identity=policy_identity,
        baseline_identity=baseline_identity,
        baseline_captured_at=baseline_captured_at,
        execution_attempt_id=execution_attempt_id,
        lock_id=lock_id,
        control_key=control_key or new_scope_control_key(),
        trusted_git_dir=trusted_git_dir,
    )
    key = (
        context.task_run_id,
        context.baseline_identity,
        context.execution_attempt_id,
    )
    with _SCOPE_RUNTIME_CONTEXT_LOCK:
        for existing_key in tuple(_SCOPE_RUNTIME_CONTEXTS):
            if existing_key[0] == task_run_id:
                _SCOPE_RUNTIME_CONTEXTS.pop(existing_key, None)
        _SCOPE_RUNTIME_CONTEXTS[key] = context
    return context


def get_task_run_scope_runtime_context(
    task_run_id: str,
    *,
    baseline_identity: str | None = None,
    execution_attempt_id: str | None = None,
) -> ScopeRuntimeContext | None:
    with _SCOPE_RUNTIME_CONTEXT_LOCK:
        if baseline_identity is not None and execution_attempt_id is not None:
            return _SCOPE_RUNTIME_CONTEXTS.get(
                (task_run_id, baseline_identity, execution_attempt_id)
            )
        if baseline_identity is not None or execution_attempt_id is not None:
            return None
        matches = [
            context
            for key, context in _SCOPE_RUNTIME_CONTEXTS.items()
            if key[0] == task_run_id
        ]
        return matches[0] if len(matches) == 1 else None


def clear_task_run_scope_runtime_context(task_run_id: str) -> None:
    with _SCOPE_RUNTIME_CONTEXT_LOCK:
        for key in tuple(_SCOPE_RUNTIME_CONTEXTS):
            if key[0] == task_run_id:
                _SCOPE_RUNTIME_CONTEXTS.pop(key, None)


def store_task_run_target_lock_acquisition_context(
    task_run_id: str,
    *,
    target_id: str,
    session_id: str,
    worker_id: str,
    lock_id: str,
) -> TargetLockAcquisitionContext:
    values = (task_run_id, target_id, session_id, worker_id, lock_id)
    if any(not isinstance(value, str) or not value.strip() for value in values):
        raise TaskRunScopeError(
            "TASK_RUN_SCOPE_UNVERIFIABLE",
            "The task run target lock context is unavailable.",
        )
    context = TargetLockAcquisitionContext(
        task_run_id=task_run_id,
        target_id=target_id,
        session_id=session_id,
        worker_id=worker_id,
        lock_id=lock_id,
    )
    with _SCOPE_RUNTIME_CONTEXT_LOCK:
        existing = _TARGET_LOCK_ACQUISITION_CONTEXTS.get(task_run_id)
        if existing is not None and existing != context:
            raise TaskRunScopeError(
                "TASK_RUN_SCOPE_UNVERIFIABLE",
                "The task run target lock context is unavailable.",
            )
        _TARGET_LOCK_ACQUISITION_CONTEXTS[task_run_id] = context
    return context


def get_task_run_target_lock_acquisition_context(
    task_run_id: str,
) -> TargetLockAcquisitionContext | None:
    with _SCOPE_RUNTIME_CONTEXT_LOCK:
        return _TARGET_LOCK_ACQUISITION_CONTEXTS.get(task_run_id)


def clear_task_run_target_lock_acquisition_context(task_run_id: str) -> None:
    with _SCOPE_RUNTIME_CONTEXT_LOCK:
        _TARGET_LOCK_ACQUISITION_CONTEXTS.pop(task_run_id, None)


def require_task_run_scope_runtime_context(
    task_run_id: str,
    *,
    workspace_id: str | None = None,
    target_id: str | None = None,
    policy_identity: str | None = None,
    baseline_identity: str | None = None,
    baseline_captured_at: str | None = None,
    execution_attempt_id: str | None = None,
    lock_id: str | None = None,
) -> ScopeRuntimeContext:
    context = get_task_run_scope_runtime_context(
        task_run_id,
        baseline_identity=baseline_identity,
        execution_attempt_id=execution_attempt_id,
    )
    if (
        context is None
        or (
            workspace_id is not None
            and context.workspace_id != workspace_id
        )
        or (
            target_id is not None
            and context.target_id != target_id
        )
        or (
            policy_identity is not None
            and context.policy_identity != policy_identity
        )
        or (
            baseline_captured_at is not None
            and context.baseline_captured_at != baseline_captured_at
        )
        or (lock_id is not None and context.lock_id != lock_id)
    ):
        raise TaskRunScopeError(
            "TASK_RUN_SCOPE_UNVERIFIABLE",
            "The task run scope runtime context is unavailable.",
        )
    return context


def _is_sha256(value: object) -> bool:
    return isinstance(value, str) and _SHA256_RE.fullmatch(value) is not None
