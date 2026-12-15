"""Validate scope evidence and project safe checkpoint and event metadata."""

from datetime import datetime, timedelta, timezone
from typing import Any, Optional

from app.models import TaskRun
from app.target_registry import (
    EFFECTIVE_WRITE_SCOPE_SCHEMA_VERSION,
    TargetRegistryError,
    canonical_write_scope_pattern,
    is_canonical_repository_path,
)
from app.task_run_scope import (
    SCOPE_SNAPSHOT_SCHEMA_VERSION,
    SCOPE_VALIDATION_SCHEMA_VERSION,
    ScopeDecision,
    ScopeSnapshot,
    scope_snapshot_from_metadata,
)


_SAFE_SCOPE_EVENT_CATEGORIES = frozenset({".env", ".git", "node_modules", "secrets"})


def _public_scope_decision(
    task_run: TaskRun,
    evidence: object,
) -> Optional[dict[str, Any]]:
    if (
        not _is_valid_scope_decision_evidence(evidence)
        or evidence["taskRunId"] != task_run.id
        or not _is_safe_scope_event_identifier(evidence["targetId"])
    ):
        return None
    status = evidence["status"]
    return {
        "schemaVersion": SCOPE_VALIDATION_SCHEMA_VERSION,
        "taskRunId": task_run.id,
        "targetId": evidence["targetId"],
        "baselineSchemaVersion": SCOPE_SNAPSHOT_SCHEMA_VERSION,
        "status": status,
        "changedPathCount": evidence["changedPathCount"],
        "timestamp": evidence["timestamp"],
        "errorCode": evidence["errorCode"],
        "reason": _public_scope_reason(status),
    }


def _public_scope_guard(
    task_run: TaskRun,
    evidence: object,
) -> Optional[dict[str, Any]]:
    if (
        not _is_valid_scope_guard_marker(evidence)
        or evidence["taskRunId"] != task_run.id
        or not _is_safe_scope_event_identifier(evidence["targetId"])
    ):
        return None
    return {
        "schemaVersion": SCOPE_VALIDATION_SCHEMA_VERSION,
        "taskRunId": task_run.id,
        "targetId": evidence["targetId"],
        "baselineSchemaVersion": SCOPE_SNAPSHOT_SCHEMA_VERSION,
        "status": "passed",
        "changedPathCount": evidence["changedPathCount"],
        "timestamp": evidence["timestamp"],
    }


def _public_scope_reason(status: str) -> Optional[str]:
    if status == "rejected":
        return "The task run changed paths outside the assigned target."
    if status == "unverifiable":
        return "The task run scope evidence is unavailable or invalid."
    return None


def _public_scope_checkpoint(checkpoint: object) -> dict[str, Any]:
    if not isinstance(checkpoint, dict):
        return {}
    public: dict[str, Any] = {}

    target_id = checkpoint.get("targetId")
    if _is_safe_scope_event_identifier(target_id):
        public["targetId"] = target_id

    for field_name in ("allowedPaths", "deniedPaths"):
        patterns = _public_policy_patterns(checkpoint.get(field_name))
        if patterns is not None:
            public[field_name] = patterns

    for field_name in ("plannedFiles", "dirtyFiles"):
        paths = _public_repository_paths(checkpoint.get(field_name))
        if paths is not None:
            public[field_name] = paths

    base_commit = checkpoint.get("baseCommit")
    if _is_hex_digest(base_commit, lengths={40, 64}):
        public["baseCommit"] = base_commit

    git_status = _public_git_status(checkpoint.get("gitStatus"))
    if git_status is not None:
        public["gitStatus"] = git_status

    contract_id = checkpoint.get("contractId")
    contract_hash = checkpoint.get("contractHash")
    if (
        _is_safe_checkpoint_identifier(contract_id)
        and _is_hex_digest(contract_hash, lengths={64})
    ):
        public["contractId"] = contract_id
        public["contractHash"] = contract_hash

    created_at = checkpoint.get("createdAt")
    if _is_safe_checkpoint_timestamp(created_at):
        public["createdAt"] = created_at

    if "scopeBaseline" in checkpoint:
        public["scopeBaseline"] = _public_scope_baseline(
            checkpoint.get("scopeBaseline")
        )
    return public


def _public_policy_patterns(value: object) -> Optional[list[str]]:
    if not isinstance(value, list):
        return None
    try:
        return [canonical_write_scope_pattern(pattern) for pattern in value]
    except TargetRegistryError:
        return None


def _public_repository_paths(value: object) -> Optional[list[str]]:
    if not isinstance(value, list) or not all(
        is_canonical_repository_path(path) for path in value
    ):
        return None
    return list(value)


def _public_git_status(value: object) -> Optional[dict[str, Any]]:
    if not isinstance(value, dict) or type(value.get("available")) is not bool:
        return None
    dirty_files = _public_repository_paths(value.get("dirtyFiles"))
    if dirty_files is None:
        return None
    result: dict[str, Any] = {
        "available": value["available"],
        "dirtyFiles": dirty_files,
    }
    if not value["available"]:
        result["reason"] = "git_status_unavailable"
    return result


def _public_scope_baseline(value: object) -> dict[str, object]:
    snapshot = scope_snapshot_from_metadata(value)
    metadata = snapshot.to_metadata()
    if not snapshot.available:
        metadata["reason"] = "scope_snapshot_unavailable"
    return metadata


def _is_hex_digest(value: object, *, lengths: set[int]) -> bool:
    return (
        isinstance(value, str)
        and len(value) in lengths
        and all(character in "0123456789abcdef" for character in value)
    )


def _is_safe_checkpoint_identifier(value: object) -> bool:
    if not _is_safe_scope_event_identifier(value):
        return False
    normalized = value.lower()
    return not normalized.startswith(("sk-", "ghp_", "xox")) and not any(
        marker in normalized
        for marker in ("secret", "token", "password", "api-key", "apikey")
    )


def _is_safe_checkpoint_timestamp(value: object) -> bool:
    if not isinstance(value, str):
        return False
    try:
        datetime.fromisoformat(value)
    except ValueError:
        return False
    return True


def _is_safe_scope_event_identifier(value: object) -> bool:
    if not isinstance(value, str) or not value or len(value) > 128:
        return False
    return all(character.isalnum() or character in "-_.:" for character in value)


def _is_safe_scope_event_audit(
    categories: object,
    entry_count: object,
) -> bool:
    return (
        isinstance(categories, list)
        and all(isinstance(category, str) for category in categories)
        and tuple(categories) == tuple(sorted(set(categories)))
        and set(categories).issubset(_SAFE_SCOPE_EVENT_CATEGORIES)
        and type(entry_count) is int
        and entry_count >= 0
    )


def _safe_scope_marker_reason(decision: ScopeDecision) -> Optional[str]:
    if decision.status == "rejected":
        return "The task run changed paths outside the assigned target."
    if decision.status == "unverifiable":
        return "The task run scope evidence is unavailable or invalid."
    return None


def _is_valid_scope_guard_marker(marker: object) -> bool:
    if not isinstance(marker, dict) or set(marker) != {
        "schemaVersion",
        "taskRunId",
        "targetId",
        "workspaceId",
        "scopePolicySchemaVersion",
        "scopePolicyIdentity",
        "baselineSchemaVersion",
        "baselineIdentity",
        "baselineCapturedAt",
        "executionAttemptId",
        "status",
        "changedPathCount",
        "timestamp",
    }:
        return False
    if (
        marker.get("schemaVersion") != SCOPE_VALIDATION_SCHEMA_VERSION
        or not isinstance(marker.get("taskRunId"), str)
        or not marker["taskRunId"]
        or marker.get("baselineSchemaVersion") != SCOPE_SNAPSHOT_SCHEMA_VERSION
        or not isinstance(marker.get("targetId"), str)
        or not marker["targetId"]
        or not isinstance(marker.get("workspaceId"), str)
        or not marker["workspaceId"]
        or marker.get("scopePolicySchemaVersion")
        != EFFECTIVE_WRITE_SCOPE_SCHEMA_VERSION
        or not _is_scope_policy_identity(marker.get("scopePolicyIdentity"))
        or not isinstance(marker.get("baselineIdentity"), str)
        or not marker["baselineIdentity"]
        or not isinstance(marker.get("executionAttemptId"), str)
        or not marker["executionAttemptId"]
        or marker.get("status") != "passed"
        or type(marker.get("changedPathCount")) is not int
        or marker["changedPathCount"] < 0
        or not _is_utc_scope_timestamp(marker.get("baselineCapturedAt"))
        or not _is_utc_scope_timestamp(marker.get("timestamp"))
    ):
        return False
    return _scope_timestamp_not_before(
        marker["timestamp"], marker["baselineCapturedAt"]
    )


def _scope_marker_matches_checkpoint(
    marker: dict[str, Any],
    task_run: TaskRun,
    checkpoint: object,
) -> bool:
    if marker["taskRunId"] != task_run.id or not isinstance(checkpoint, dict):
        return False
    baseline = checkpoint.get("scopeBaseline")
    return (
        marker["targetId"] == checkpoint.get("targetId")
        and marker["workspaceId"] == checkpoint.get("scopeWorkspaceId")
        and marker["scopePolicySchemaVersion"]
        == checkpoint.get("scopePolicySchemaVersion")
        and marker["scopePolicyIdentity"]
        == checkpoint.get("scopePolicyIdentity")
        and marker["taskRunId"] == checkpoint.get("scopeBaselineTaskRunId")
        and marker["baselineIdentity"] == checkpoint.get("scopeBaselineIdentity")
        and marker["baselineCapturedAt"]
        == checkpoint.get("scopeBaselineCapturedAt")
        and marker["executionAttemptId"]
        == checkpoint.get("scopeExecutionAttemptId")
        and isinstance(baseline, dict)
        and marker["baselineSchemaVersion"] == baseline.get("schema_version")
        and scope_snapshot_from_metadata(baseline).available
    )


def _scope_marker_matches_decision(
    marker: dict[str, Any],
    decision: object,
) -> bool:
    if not _is_valid_scope_decision_evidence(decision):
        return False
    return all(
        marker[key] == decision[key]
        for key in marker
    ) and decision["errorCode"] is None and decision["reason"] is None


def _is_valid_scope_decision_evidence(decision: object) -> bool:
    if not isinstance(decision, dict) or set(decision) != {
        "schemaVersion",
        "taskRunId",
        "targetId",
        "workspaceId",
        "scopePolicySchemaVersion",
        "scopePolicyIdentity",
        "baselineSchemaVersion",
        "baselineIdentity",
        "baselineCapturedAt",
        "executionAttemptId",
        "status",
        "changedPathCount",
        "timestamp",
        "errorCode",
        "reason",
    }:
        return False
    if (
        decision.get("schemaVersion") != SCOPE_VALIDATION_SCHEMA_VERSION
        or not isinstance(decision.get("taskRunId"), str)
        or not decision["taskRunId"]
        or not isinstance(decision.get("targetId"), str)
        or not decision["targetId"]
        or not isinstance(decision.get("workspaceId"), str)
        or not decision["workspaceId"]
        or decision.get("scopePolicySchemaVersion")
        != EFFECTIVE_WRITE_SCOPE_SCHEMA_VERSION
        or not _is_scope_policy_identity(decision.get("scopePolicyIdentity"))
        or decision.get("baselineSchemaVersion")
        != SCOPE_SNAPSHOT_SCHEMA_VERSION
        or not isinstance(decision.get("baselineIdentity"), str)
        or not decision["baselineIdentity"]
        or not isinstance(decision.get("executionAttemptId"), str)
        or not decision["executionAttemptId"]
        or decision.get("status") not in {"passed", "rejected", "unverifiable"}
        or type(decision.get("changedPathCount")) is not int
        or decision["changedPathCount"] < 0
        or not _is_utc_scope_timestamp(decision.get("baselineCapturedAt"))
        or not _is_utc_scope_timestamp(decision.get("timestamp"))
        or not _scope_timestamp_not_before(
            decision["timestamp"], decision["baselineCapturedAt"]
        )
    ):
        return False
    if decision["status"] == "passed":
        return decision["errorCode"] is None and decision["reason"] is None
    expected_error = (
        "TASK_RUN_SCOPE_VIOLATION"
        if decision["status"] == "rejected"
        else "TASK_RUN_SCOPE_UNVERIFIABLE"
    )
    return (
        decision["errorCode"] == expected_error
        and isinstance(decision["reason"], str)
        and bool(decision["reason"])
    )


def _scope_timestamp_not_before(value: str, baseline_value: str) -> bool:
    try:
        return datetime.fromisoformat(value) >= datetime.fromisoformat(baseline_value)
    except (TypeError, ValueError):
        return False


def _utc_scope_timestamp() -> str:
    return datetime.now(timezone.utc).isoformat()


def _unavailable_scope_baseline(reason: str) -> ScopeSnapshot:
    return ScopeSnapshot(
        schema_version=SCOPE_SNAPSHOT_SCHEMA_VERSION,
        available=False,
        reason=reason,
        entries=(),
        protected_control_digest=None,
    )


def _is_utc_scope_timestamp(value: object) -> bool:
    if not isinstance(value, str):
        return False
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        return False
    return parsed.tzinfo is not None and parsed.utcoffset() == timedelta(0)


def _is_scope_policy_identity(value: object) -> bool:
    return (
        isinstance(value, str)
        and len(value) == 64
        and all(character in "0123456789abcdef" for character in value)
    )
