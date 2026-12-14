import hashlib
import json
from typing import Any, Optional

from sqlmodel import Session as DbSession
from sqlmodel import select

from app.models import Agent, AgentProfileDraft, Artifact, ArtifactVersion, Diff, Session, Task, TaskRun, utc_now
from app.provider_assignments import resolve_profile_provider_assignment
from app.scheduler import dependency_ids_for_task, target_id_for_task, write_lock_required_for_task

HANDOFF_ARTIFACT_TYPE = "handoff"


def create_dependency_handoffs(db: DbSession, from_task_run: TaskRun) -> list[Artifact]:
    from_task = db.get(Task, from_task_run.task_id)
    if from_task is None:
        return []

    downstream_tasks = db.exec(
        select(Task)
        .where(Task.session_id == from_task.session_id)
        .order_by(Task.priority, Task.created_at, Task.id)
    ).all()
    handoffs: list[Artifact] = []
    for to_task in downstream_tasks:
        if from_task.id not in dependency_ids_for_task(to_task):
            continue
        handoffs.append(
            create_handoff_artifact(
                db,
                from_task=from_task,
                from_task_run=from_task_run,
                to_task=to_task,
            )
        )
    return handoffs


def create_handoff_artifact(
    db: DbSession,
    *,
    from_task: Task,
    from_task_run: TaskRun,
    to_task: Task,
    summary: Optional[str] = None,
    open_questions: Optional[list[str]] = None,
    risk_notes: Optional[list[str]] = None,
) -> Artifact:
    now = utc_now()
    from_selection = _json_dict(from_task_run.metrics_json).get("agentSelection")
    from_profile = from_selection.get("customProfile") if isinstance(from_selection, dict) else None
    to_profile = _custom_destination(db, to_task)
    meta = {
        "fromTaskId": from_task.id,
        "fromTaskRunId": from_task_run.id,
        "fromAgentRole": _agent_role_for_task(db, from_task),
        "fromAgentProfileId": from_profile.get("id") if isinstance(from_profile, dict) else None,
        "fromProviderId": _provider_id_for_run(db, from_task_run),
        "fromAdapterType": _adapter_type_for_run(from_task_run),
        "toTaskId": to_task.id,
        "toAgentRole": _agent_role_for_task(db, to_task),
        "toAgentProfileId": to_profile.id if to_profile else None,
        "toProviderId": to_profile.provider_id if to_profile else _provider_id_for_task(db, to_task),
        "toAdapterType": to_profile.adapter_type if to_profile else _adapter_type_for_task(db, to_task),
        "summary": summary or _default_summary(from_task, to_task),
        "changedFiles": _changed_files_from_run_or_task(db, from_task_run, from_task),
        "implementedRoutes": _implemented_routes_from_task(from_task),
        "implementedComponents": _implemented_components_from_files(
            _changed_files_from_run_or_task(db, from_task_run, from_task)
        ),
        "artifactRefs": _artifact_refs_for_run(db, from_task_run.id),
        "openQuestions": open_questions or [],
        "warnings": _warnings_from_run(db, from_task_run.id),
        "suggestedFollowUpScope": _suggested_changes_from_run(db, from_task_run.id),
        "verificationStatus": "completed",
        "riskNotes": risk_notes or [],
        "createdAt": now.isoformat(),
    }
    artifact = Artifact(
        task_run_id=from_task_run.id,
        artifact_type=HANDOFF_ARTIFACT_TYPE,
        title=f"Handoff to {to_task.title}",
        status="ready",
        meta_json=json.dumps(meta, separators=(",", ":")),
        created_at=now,
        updated_at=now,
    )
    db.add(artifact)
    db.commit()
    db.refresh(artifact)
    return artifact


def handoff_context_for_task(db: DbSession, task: Task) -> list[dict[str, Any]]:
    dependency_ids = set(dependency_ids_for_task(task))
    if not dependency_ids:
        return []
    task_runs = db.exec(
        select(TaskRun)
        .join(Task, Task.id == TaskRun.task_id)
        .where(TaskRun.task_id.in_(dependency_ids))
        .where(Task.session_id == task.session_id)
        .order_by(TaskRun.created_at.desc(), TaskRun.id.desc())
    ).all()
    latest_by_task: dict[str, TaskRun] = {}
    for run in task_runs:
        latest_by_task.setdefault(run.task_id, run)
    run_ids = {run.id: run.task_id for run in latest_by_task.values() if run.state == "completed"}
    if not run_ids:
        return []
    artifacts = db.exec(
        select(Artifact)
        .where(Artifact.task_run_id.in_(list(run_ids)))
        .where(Artifact.artifact_type == HANDOFF_ARTIFACT_TYPE)
        .where(Artifact.status == "ready")
        .order_by(Artifact.created_at.desc(), Artifact.id.desc())
    ).all()
    contexts: list[dict[str, Any]] = []
    seen: set[str] = set()
    for artifact in artifacts:
        meta = _json_dict(artifact.meta_json)
        if (artifact.task_run_id in seen or meta.get("toTaskId") != task.id
                or meta.get("fromTaskRunId") != artifact.task_run_id
                or meta.get("fromTaskId") != run_ids[artifact.task_run_id]):
            continue
        seen.add(artifact.task_run_id)
        contexts.append({**meta, "artifactId": artifact.id, "status": artifact.status})
    return contexts[::-1]


def _custom_destination(db: DbSession, task: Task) -> AgentProfileDraft | None:
    profile_id = _json_dict(task.plan_json).get("agentProfileId")
    if not isinstance(profile_id, str):
        return None
    session = db.get(Session, task.session_id)
    profile = db.get(AgentProfileDraft, profile_id)
    return profile if session and profile and profile.workspace_id == session.workspace_id else None


def review_write_dependency(db: DbSession, task: Task, target_id: str | None) -> Task | None:
    """An explicit group reviewer takes the write dependency for its own target."""
    if not target_id or _json_dict(task.plan_json).get("target") != "explicit_group_review":
        return None
    # Keep the last writer as the primary artifact link, including for parallel reviews.
    for dependency_id in reversed(dependency_ids_for_task(task)):
        dependency = db.get(Task, dependency_id)
        if (dependency is not None and dependency.session_id == task.session_id
                and write_lock_required_for_task(dependency)
                and target_id_for_task(dependency, db) == target_id):
            return dependency
    return None


def review_handoff_diff(db: DbSession, task: Task, dependency: Task) -> tuple[dict[str, Any], Diff] | None:
    upstream = review_handoff_inputs(db, task, dependency)
    return (upstream[0], upstream[1][-1]) if upstream else None


def review_handoff_inputs(db: DbSession, task: Task, dependency: Task) -> tuple[dict, list[Diff]] | None:
    from app.dag_integration import integration_for_run, latest_run
    from app.execution_worktrees import parallel_group

    notes = handoff_context_for_task(db, task)
    group = parallel_group(task)
    if not group:
        single = _review_source(db, notes, dependency.id)
        return (single[0], [single[1]]) if single else None

    run = latest_run(db, dependency.id)
    integration = integration_for_run(db, run) if run else None
    if not integration:
        return None
    meta = _json_dict(integration.meta_json)
    target = target_id_for_task(task, db)
    refs, diffs = [], []
    for item in meta["inputs"]:
        if item["targetId"] != target:
            continue
        source = _review_source(db, notes, item["taskId"])
        if not source or any(source[0][key] != item[key] for key in ("taskRunId", "diffId", "patchSha256")):
            return None
        refs.append(source[0])
        diffs.append(source[1])
    if not refs or refs[-1]["taskId"] != dependency.id or meta["joinTaskId"] != group["joinId"]:
        return None
    return ({**refs[-1], "parallelSources": refs, "integrationArtifactId": integration.id,
             "mergeCommit": meta["mergeCommit"]}, diffs)


def _review_source(db: DbSession, notes: list[dict], task_id: str) -> tuple[dict, Diff] | None:
    handoff = next((note for note in notes
                    if note["fromTaskId"] == task_id), None)
    if handoff is None:
        return None
    run_id = handoff["fromTaskRunId"]
    refs = handoff.get("artifactRefs")
    if not isinstance(refs, list):
        return None
    artifact_ids = [ref["artifactId"] for ref in refs if isinstance(ref, dict)
                    and ref.get("artifactType") == "diff" and isinstance(ref.get("artifactId"), str)]
    row = db.exec(
        select(Artifact, Diff, ArtifactVersion)
        .join(Diff, Diff.artifact_id == Artifact.id)
        .join(ArtifactVersion, ArtifactVersion.artifact_id == Artifact.id)
        .where(Artifact.id.in_(artifact_ids), Artifact.task_run_id == run_id,
               Artifact.artifact_type == "diff", Artifact.status == "ready",
               ArtifactVersion.version == Artifact.version, ArtifactVersion.source_task_run_id == run_id,
               ArtifactVersion.git_base_ref == Diff.base_ref, ArtifactVersion.git_head_ref == Diff.head_ref)
        .order_by(Artifact.created_at.desc(), Artifact.id.desc())
    ).first()
    if row is None:
        return None
    artifact, diff, version = row
    files = _json_list(diff.changed_files_json)
    if not files or files != _json_list(version.changed_files_json) or not diff.patch_text.strip():
        return None
    return ({"handoffArtifactId": handoff["artifactId"], "taskId": task_id, "taskRunId": run_id,
             "artifactId": artifact.id, "versionId": version.id, "version": version.version,
             "diffId": diff.id, "patchSha256": hashlib.sha256(diff.patch_text.encode("utf-8")).hexdigest(),
             "changedFiles": files}, diff)


def _agent_role_for_task(db: DbSession, task: Task) -> Optional[str]:
    if task.assigned_agent_id is None:
        return None
    agent = db.get(Agent, task.assigned_agent_id)
    return agent.role if agent is not None else None


def _provider_id_for_run(db: DbSession, task_run: TaskRun) -> Optional[str]:
    assignment = _provider_assignment_from_run(task_run)
    provider_id = assignment.get("providerId")
    if isinstance(provider_id, str) and provider_id:
        return provider_id
    agent = db.get(Agent, task_run.agent_id)
    return agent.provider if agent is not None else None


def _adapter_type_for_run(task_run: TaskRun) -> Optional[str]:
    metrics = _json_dict(task_run.metrics_json)
    adapter_type = metrics.get("adapterType")
    return adapter_type if isinstance(adapter_type, str) and adapter_type else None


def _provider_assignment_from_run(task_run: TaskRun) -> dict[str, Any]:
    metrics = _json_dict(task_run.metrics_json)
    assignment = metrics.get("providerAssignment")
    return assignment if isinstance(assignment, dict) else {}


def _provider_id_for_task(db: DbSession, task: Task) -> Optional[str]:
    assignment = _profile_assignment_for_task(db, task)
    return assignment.provider_id if assignment is not None else None


def _adapter_type_for_task(db: DbSession, task: Task) -> Optional[str]:
    assignment = _profile_assignment_for_task(db, task)
    return assignment.adapter_type if assignment is not None else None


def _profile_assignment_for_task(db: DbSession, task: Task):
    if task.assigned_agent_id is None:
        return None
    agent = db.get(Agent, task.assigned_agent_id)
    if agent is None:
        return None
    return resolve_profile_provider_assignment(agent.role, agent)


def _changed_files_from_run_or_task(
    db: DbSession,
    task_run: TaskRun,
    task: Task,
) -> list[str]:
    changed_files = _changed_files_from_diff_artifact(db, task_run.id)
    if changed_files:
        return changed_files
    return _changed_files_from_task_plan(task)


def _changed_files_from_diff_artifact(db: DbSession, task_run_id: str) -> list[str]:
    artifact = db.exec(
        select(Artifact)
        .where(Artifact.task_run_id == task_run_id)
        .where(Artifact.artifact_type == "diff")
        .order_by(Artifact.created_at.desc(), Artifact.id.desc())
    ).first()
    if artifact is None:
        return []
    diff = db.exec(select(Diff).where(Diff.artifact_id == artifact.id)).first()
    if diff is not None:
        return _json_list(diff.changed_files_json)
    meta = _json_dict(artifact.meta_json)
    changed_files = meta.get("changedFiles")
    return [path for path in changed_files if isinstance(path, str)] if isinstance(changed_files, list) else []


def _changed_files_from_task_plan(task: Task) -> list[str]:
    plan = _json_dict(task.plan_json)
    files = plan.get("files", [])
    if not isinstance(files, list):
        return []
    return [path for path in files if isinstance(path, str)]


def _implemented_routes_from_task(task: Task) -> list[str]:
    plan = _json_dict(task.plan_json)
    contract = plan.get("appContract")
    routes = contract.get("apiRoutes") if isinstance(contract, dict) else plan.get("apiRoutes")
    if not isinstance(routes, list):
        return []
    implemented: list[str] = []
    for route in routes:
        if isinstance(route, str):
            implemented.append(route)
        elif isinstance(route, dict):
            method = route.get("method")
            path = route.get("path")
            if isinstance(method, str) and isinstance(path, str):
                implemented.append(f"{method.upper()} {path}")
            elif isinstance(path, str):
                implemented.append(path)
    return implemented


def _implemented_components_from_files(changed_files: list[str]) -> list[str]:
    return [
        path
        for path in changed_files
        if path.endswith((".tsx", ".jsx", ".ts", ".js"))
        and ("/src/" in path or path.startswith("src/") or path.startswith("apps/demo/src"))
    ]


def _warnings_from_run(db: DbSession, task_run_id: str) -> list[str]:
    warnings: list[str] = []
    for artifact in _artifacts_for_run(db, task_run_id, artifact_type="review"):
        meta = _json_dict(artifact.meta_json)
        findings = meta.get("findings")
        if not isinstance(findings, list):
            continue
        for finding in findings:
            if not isinstance(finding, dict):
                continue
            severity = str(finding.get("severity") or "").lower()
            message = finding.get("message")
            if severity in {"warning", "failed", "high", "medium"} and isinstance(message, str):
                warnings.append(message)
    return warnings


def _suggested_changes_from_run(db: DbSession, task_run_id: str) -> list[str]:
    suggestions: list[str] = []
    for artifact in _artifacts_for_run(db, task_run_id, artifact_type="review"):
        meta = _json_dict(artifact.meta_json)
        values = meta.get("suggestedChanges")
        if isinstance(values, list):
            suggestions.extend([value for value in values if isinstance(value, str)])
    return suggestions


def _artifact_refs_for_run(db: DbSession, task_run_id: str) -> list[dict[str, str]]:
    artifacts = _artifacts_for_run(db, task_run_id)
    return [
        {
            "artifactId": artifact.id,
            "artifactType": artifact.artifact_type,
            "status": artifact.status,
        }
        for artifact in artifacts
    ]


def _artifacts_for_run(
    db: DbSession,
    task_run_id: str,
    *,
    artifact_type: Optional[str] = None,
) -> list[Artifact]:
    query = (
        select(Artifact)
        .where(Artifact.task_run_id == task_run_id)
        .where(Artifact.artifact_type != HANDOFF_ARTIFACT_TYPE)
        .order_by(Artifact.created_at, Artifact.id)
    )
    if artifact_type is not None:
        query = query.where(Artifact.artifact_type == artifact_type)
    return db.exec(query).all()


def _default_summary(from_task: Task, to_task: Task) -> str:
    return f"{from_task.title} completed and handed context to {to_task.title}."


def _json_dict(value: str) -> dict[str, Any]:
    try:
        parsed = json.loads(value)
    except json.JSONDecodeError:
        return {}
    return parsed if isinstance(parsed, dict) else {}


def _json_list(value: str) -> list[str]:
    try:
        parsed = json.loads(value)
    except json.JSONDecodeError:
        return []
    if not isinstance(parsed, list):
        return []
    return [item for item in parsed if isinstance(item, str)]
