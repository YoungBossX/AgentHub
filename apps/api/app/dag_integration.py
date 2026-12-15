"""Local join coordinator: validate branch patches, stage, journal, then fast-forward."""

import hashlib
import json
import subprocess
from pathlib import Path
from uuid import UUID

from sqlmodel import Session as DbSession, select

from app.execution_worktrees import (
    ExecutionWorktreeError, _git, _repository_identity,
    requires_integration, validate_execution_worktree, parallel_group, parallel_writer,
)
from app.events import stage_task_run_event
from app.models import Artifact, Diff, Session, SessionQueueEntry, TargetLock, Task, TaskRun, utc_now
from app.process_environment import project_process_env
from app.target_registry import get_target_for_workspace

TERMINAL = {"completed", "failed", "interrupted", "cancelled"}


class IntegrationError(ValueError):
    pass


class IntegrationWaiting(IntegrationError):
    pass


def _json(value: str) -> dict:
    try:
        parsed = json.loads(value)
    except (ValueError, TypeError):
        return {}
    return parsed if isinstance(parsed, dict) else {}


def latest_run(db: DbSession, task_id: str):
    return db.exec(select(TaskRun).where(TaskRun.task_id == task_id).order_by(
        TaskRun.created_at.desc(), TaskRun.id.desc(),
    )).first()


def _dependencies(db: DbSession, join: Task) -> list[TaskRun]:
    from app.scheduler import dependency_ids_for_task
    from app.worker_dialogue import parallel_inputs

    # A group without a reviewer still needs a join. Its last writer owns the
    # integration receipt, not a synthetic worker or a dependency on itself.
    group = parallel_group(join)
    if group and join.id != group["joinId"]:
        return []
    ids = parallel_inputs(db, join, group["writers"]) if group else dependency_ids_for_task(join)
    runs = []
    for task_id in ids:
        task = db.get(Task, task_id)
        if task is None or task.session_id != join.session_id or task.status != "completed":
            return []
        if group and (parallel_group(task) != group or not parallel_writer(task)
                      or task.created_by_message_id != join.created_by_message_id):
            return []
        run = latest_run(db, task.id)
        if group and (not run or not requires_integration(run) or run.base_ref != group["base"]):
            return []
        if run is not None:
            if run.state != "completed":
                return []
            if requires_integration(run):
                # Other tasks must not merge a subset of a parallel group.
                if parallel_writer(task) and not group:
                    return []
                runs.append(run)
    return sorted(runs, key=lambda run: (db.get(Task, run.task_id).priority, run.task_id))


def _records(db: DbSession, join_id: str) -> list[Artifact]:
    return [artifact for artifact in db.exec(
        select(Artifact).where(Artifact.artifact_type.in_({"integration", "conflict"}))
        .order_by(Artifact.created_at.desc(), Artifact.id.desc())
    ).all() if _json(artifact.meta_json).get("joinTaskId") == join_id]


def _candidate_path(session: Session, artifact_id: str) -> Path:
    if str(UUID(artifact_id)) != artifact_id or str(UUID(session.id)) != session.id:
        raise IntegrationError("Invalid integration ownership IDs.")
    source = Path(session.worktree_path).absolute()
    path = source.parent / f".integrations-{session.id}" / artifact_id
    if source.resolve() != source or path.resolve() != path:
        raise IntegrationError("Integration paths cannot traverse links.")
    return path


def _input_git(root: Path, args: list[str], value: str) -> str:
    result = subprocess.run(
        ["git", "-c", "core.hooksPath=", "-C", str(root), *args],
        # Binary stdin avoids Windows text-mode LF -> CRLF conversion, which
        # corrupts patches when three-way application compares Git blob bytes.
        input=value.encode("utf-8"), capture_output=True,
        env=project_process_env(), timeout=30,
    )
    if result.returncode:
        raise IntegrationError("Branch patch could not be applied without conflict.")
    return result.stdout.decode("utf-8")


def _assert_idle(db: DbSession, session_id: str) -> None:
    from app.user_edit_fences import pending_user_edit

    if pending_user_edit(db, session_id):
        raise IntegrationWaiting("Session has an unresolved user edit; integration is waiting.")
    active = db.exec(select(TaskRun).join(Task, TaskRun.task_id == Task.id).where(
        Task.session_id == session_id, TaskRun.state.notin_(TERMINAL),
    )).first()
    queue = db.exec(select(SessionQueueEntry).where(
        SessionQueueEntry.session_id == session_id, SessionQueueEntry.state == "running",
    )).first()
    lock = db.exec(select(TargetLock).where(TargetLock.session_id == session_id, TargetLock.state == "held")).first()
    if active is not None or queue is not None or lock is not None:
        raise IntegrationWaiting("Session has an active execution; integration is waiting.")


def _patches(db: DbSession, runs: list[TaskRun]) -> list[tuple[TaskRun, Diff, dict]]:
    from app.task_runs import require_task_run_scope_passed

    result = []
    for run in runs:
        binding = validate_execution_worktree(db, run)
        require_task_run_scope_passed(db, run.id)
        artifact = db.exec(select(Artifact).where(
            Artifact.task_run_id == run.id, Artifact.artifact_type == "diff", Artifact.status == "ready",
        ).order_by(Artifact.created_at.desc(), Artifact.id.desc())).first()
        diff = db.exec(select(Diff).where(Diff.artifact_id == artifact.id)).first() if artifact else None
        if diff is None or diff.base_ref != run.base_ref:
            raise IntegrationError("Completed branch has no verified baseline Diff.")
        metadata = _json(artifact.meta_json)
        if metadata.get("executionWorktree") != binding:
            raise IntegrationError("Branch Diff ownership does not match its execution.")
        result.append((run, diff, binding))
    return result


def _source_inputs(patches) -> list[dict]:
    return [{"taskRunId": run.id, "taskId": run.task_id, "diffId": diff.id,
             "baseCommit": diff.base_ref, "targetId": binding["targetId"],
             "patchSha256": hashlib.sha256(diff.patch_text.encode("utf-8")).hexdigest()}
            for run, diff, binding in patches]


def _validate_candidate(session: Session, artifact: Artifact) -> dict:
    metadata = _json(artifact.meta_json)
    path = _candidate_path(session, artifact.id)
    source = Path(session.worktree_path).absolute()
    head, common = _repository_identity(path)
    _, source_common = _repository_identity(source)
    if (metadata.get("schemaVersion") != "agenthub.dag_integration.v1"
            or metadata.get("sessionId") != session.id or metadata.get("worktreePath") != str(path)
            or metadata.get("canonicalWorktreePath") != str(source)
            or head != metadata.get("mergeCommit") or common != source_common
            or _git(path, "status", "--porcelain", "--untracked-files=all")):
        raise IntegrationError("Integration candidate ownership or contents changed.")
    if _git(path, "rev-parse", "HEAD^") != metadata.get("sourceHead"):
        raise IntegrationError("Integration commit parent changed.")
    if not any(line.startswith("worktree ") and Path(line[9:]).resolve() == path
               for line in _git(source, "worktree", "list", "--porcelain").splitlines()):
        raise IntegrationError("Integration candidate is not a registered worktree.")
    return metadata


def integration_for_run(db: DbSession, run: TaskRun, *, delivery: bool = False):
    """Read-only proof. A mutable merged flag is never sufficient."""
    task = db.get(Task, run.task_id)
    session = db.get(Session, task.session_id) if task else None
    if session is None or run.state != "completed":
        return None
    for artifact in db.exec(select(Artifact).where(
        Artifact.artifact_type == "integration", Artifact.status == "ready",
    ).order_by(Artifact.created_at.desc(), Artifact.id.desc())).all():
        metadata = _json(artifact.meta_json)
        if run.id not in metadata.get("sourceRunIds", []):
            continue
        try:
            metadata = _validate_candidate(session, artifact)
            join = db.get(Task, metadata["joinTaskId"])
            if join is None or [item.id for item in _dependencies(db, join)] != metadata["sourceRunIds"]:
                continue
            if parallel_group(join) and not _verified_group_inputs(db, join, metadata):
                continue
            for item in metadata.get("inputs", []):
                diff = db.get(Diff, item["diffId"])
                if diff is None or hashlib.sha256(diff.patch_text.encode("utf-8")).hexdigest() != item["patchSha256"]:
                    raise IntegrationError("Integrated input evidence changed.")
            source = Path(session.worktree_path)
            _git(source, "merge-base", "--is-ancestor", metadata["mergeCommit"], "HEAD")
            if delivery:
                _assert_idle(db, session.id)
            if delivery and (_git(source, "rev-parse", "HEAD") != metadata["mergeCommit"]
                             or _git(source, "status", "--porcelain", "--untracked-files=all")):
                continue
            return artifact
        except (ExecutionWorktreeError, IntegrationError, KeyError, ValueError):
            continue
    return None


def _verified_group_inputs(db: DbSession, join: Task, meta: dict) -> bool:
    from app.automatic_validation import profile_for_target, required_command_kinds
    from app.scheduler import target_id_for_task
    from app.worker_dialogue import parallel_inputs

    group = parallel_group(join)
    inputs = meta.get("inputs") or []
    if (not inputs or meta.get("sourceHead") != group["base"]
            or [i["taskId"] for i in inputs] != parallel_inputs(db, join, group["writers"])
            or [i["taskRunId"] for i in inputs] != meta["sourceRunIds"]):
        return False
    for item in inputs:
        diff = db.get(Diff, item["diffId"])
        artifact = db.get(Artifact, diff.artifact_id) if diff else None
        if (not artifact or artifact.status != "ready" or artifact.task_run_id != item["taskRunId"]
                or diff.base_ref != group["base"] or item["baseCommit"] != group["base"]
                or target_id_for_task(db.get(Task, item["taskId"]), db) != item["targetId"]):
            return False
    receipts = meta.get("combinedValidation") or []
    if [receipt["targetId"] for receipt in receipts] != sorted({i["targetId"] for i in inputs}):
        return False
    for receipt in receipts:
        profile = profile_for_target(receipt["targetId"])
        if (not profile or receipt["profile"] != profile or receipt["status"] != "passed"
                or receipt["checks"] != list(required_command_kinds(profile))
                or not receipt.get("sourceFingerprint") or not receipt.get("policyFingerprint")):
            return False
    return True


def delivery_worktree_path(db: DbSession, run: TaskRun) -> str:
    if not requires_integration(run):
        return run.worktree_path
    artifact = integration_for_run(db, run, delivery=True)
    if artifact is None:
        raise IntegrationError("Delivery requires a verified, clean integrated Session result.")
    session = db.get(Session, db.get(Task, run.task_id).session_id)
    return session.worktree_path


def delivery_evidence(db: DbSession, run: TaskRun) -> dict:
    if not requires_integration(run):
        return {}
    artifact = integration_for_run(db, run, delivery=True)
    if artifact is None:
        raise IntegrationError("Delivery integration evidence cannot be verified.")
    metadata = _json(artifact.meta_json)
    return {"artifactId": artifact.id, "mergeCommit": metadata["mergeCommit"],
            "sourceRunIds": metadata["sourceRunIds"]}


def _promote_candidate(session: Session, artifact: Artifact) -> None:
    metadata = _validate_candidate(session, artifact)
    source = Path(session.worktree_path)
    if _git(source, "status", "--porcelain", "--untracked-files=all"):
        raise IntegrationError("Canonical Session worktree is dirty; no changes were overwritten.")
    current = _git(source, "rev-parse", "HEAD")
    if current == metadata["mergeCommit"]:
        return  # Recover a crash after Git promotion but before SQLite completion.
    if current != metadata["sourceHead"]:
        raise IntegrationError("Canonical Session HEAD changed before integration promotion.")
    _git(source, "merge", "--ff-only", "--no-edit", metadata["mergeCommit"])
    if _git(source, "rev-parse", "HEAD") != metadata["mergeCommit"]:
        raise IntegrationError("Could not verify integration promotion.")


def _record_conflict(db, join, session, runs, reason, source_head, *, candidate=None, inputs=None):
    files = []
    if candidate is not None:
        path = _candidate_path(session, candidate.id)
        if path.exists():
            files = _git(path, "diff", "--name-only", "--diff-filter=U").splitlines()
        if candidate.status == "building":
            candidate.status = "failed"
            candidate.meta_json = json.dumps({"joinTaskId": join.id, "sessionId": session.id,
                "sourceRunIds": [run.id for run in runs], "sourceHead": source_head,
                "worktreePath": str(path), "reason": reason})
            db.add(candidate)
    artifact = Artifact(
        task_run_id=runs[-1].id, artifact_type="conflict", title="DAG integration blocked", status="blocked",
        meta_json=json.dumps({"joinTaskId": join.id, "sessionId": session.id,
            "sourceRunIds": [run.id for run in runs], "sourceHead": source_head,
            "reason": reason, "conflictingFiles": files, "inputs": inputs or [],
            "candidateArtifactId": candidate.id if candidate else None,
            "worktreePath": str(_candidate_path(session, candidate.id)) if candidate else None,
            "recovery": "Retry only failed branches; retry integration after resolving canonical conflicts."}),
    )
    db.add(artifact)
    plan = _json(join.plan_json)
    plan["integration"] = {"status": "blocked", "artifactId": artifact.id, "reason": reason}
    join.plan_json = json.dumps(plan)
    if not parallel_group(join):
        join.status = "blocked"
    db.add(join)
    stage_task_run_event(db, task_run_id=runs[-1].id, event_type="artifact.conflict.ready",
                         payload_json=json.dumps({"artifactId": artifact.id, "joinTaskId": join.id, "reason": reason}))
    db.commit()
    db.refresh(artifact)
    return artifact


def require_rework(db, task: Task, previous: str, conflict_id: str, *, retry=False) -> None:
    """Check the current conflict under the same writer reservation as run creation."""
    group = parallel_group(task)
    if not parallel_writer(task):
        raise IntegrationError("请选择并行组中的编码分支。")
    join = db.get(Task, group["joinId"], populate_existing=True)
    record = db.get(Artifact, conflict_id, populate_existing=True)
    if (not join or not record or record.artifact_type != "conflict"
            or _json(join.plan_json).get("integration", {}).get("artifactId") != conflict_id):
        raise IntegrationError("此冲突已失效，请刷新后重试。")
    if retry:
        # A failed rework is no longer a completed input. Only its own latest
        # attempt can inherit the original clarification, never a new branch.
        latest = latest_run(db, task.id)
        if (not latest or latest.id != previous or latest.state not in ("failed", "interrupted")
                or _json(latest.metrics_json).get("_parallelRework", {}).get("conflictId") != conflict_id):
            raise IntegrationError("返工轮次已失效。")
        return
    ids = [run.id for run in _dependencies(db, join)]
    if previous not in ids or _json(record.meta_json).get("sourceRunIds") != ids:
        raise IntegrationError("该组已重新派发或有新结果。")


def validate_combined(path: Path, targets: set[str]) -> list[dict]:
    import threading
    from app.automatic_validation import (BACKEND_PROFILE, profile_for_target, validate_copy,
                                          resolve_backend_settings, required_command_kinds)
    from app.backend_validation import validate_backend_copy

    if resolve_backend_settings()["backend"] != "native":
        raise IntegrationError("Parallel integration requires native validation; no backend fallback.")
    receipts = []
    for target in sorted(targets):
        profile = profile_for_target(target)
        validator = validate_backend_copy if profile == BACKEND_PROFILE else validate_copy
        result = validator(path, threading.Event())
        commands = result["commands"]
        if (result["status"] != "passed" or not profile
                or tuple(c["kind"] for c in commands) != required_command_kinds(profile)
                or any(c["status"] != "passed" for c in commands)):
            raise IntegrationError(f"Combined validation failed for {target}.")
        receipts.append({"targetId": target, "profile": profile, "status": "passed",
                         "sourceFingerprint": result["sourceFingerprint"],
                         "policyFingerprint": result["policyFingerprint"],
                         "checks": [c["kind"] for c in commands]})
    return receipts


def integrate_join(bind, join_id: str, *, retry: bool = False):
    """Serialize coordinator/adapter launches with SQLite's existing writer lock.

    The prepared record is durable *before* canonical Git mutation. No adapter
    is launched here, and failure never rolls back or overwrites branch output.
    """
    from app.task_run_scope import TaskRunScopeError

    with DbSession(bind) as db:
        db.connection().exec_driver_sql("BEGIN IMMEDIATE")
        join = db.get(Task, join_id)
        if join is None:
            raise IntegrationError("Join task not found.")
        runs = _dependencies(db, join)
        if not runs:
            return None
        session = db.get(Session, join.session_id)
        source = Path(session.worktree_path)
        records = _records(db, join.id)
        ids = [run.id for run in runs]
        source_head = _git(source, "rev-parse", "HEAD")
        for record in records:
            meta = _json(record.meta_json)
            if meta.get("sourceRunIds") != ids:
                continue
            if record.artifact_type == "integration" and record.status == "ready":
                return record if integration_for_run(db, runs[0]) is not None else None
            if (record.artifact_type == "integration" and record.status == "prepared"
                    and source_head in {meta.get("sourceHead"), meta.get("mergeCommit")}):
                candidate = record
                break
        else:
            candidate = None
        # Do not churn a blocked join without changed inputs or explicit retry.
        if not retry and records:
            last = _json(records[0].meta_json)
            already_promoted = candidate is not None and _json(candidate.meta_json).get("mergeCommit") == source_head
            if (not already_promoted and records[0].artifact_type == "conflict"
                    and last.get("sourceRunIds") == ids and last.get("sourceHead") == source_head):
                return None
        inputs = []
        try:
            _assert_idle(db, session.id)
            group = parallel_group(join)
            if group and source_head != group["base"] and not (
                candidate and source_head == _json(candidate.meta_json)["mergeCommit"]
            ):
                raise IntegrationError("Parallel group baseline changed; refusing promotion.")
            patches = _patches(db, runs)
            inputs = _source_inputs(patches)
            if candidate is None:
                if _git(source, "status", "--porcelain", "--untracked-files=all"):
                    raise IntegrationError("Canonical Session worktree is dirty; integration requires a clean baseline.")
                candidate = Artifact(task_run_id=runs[-1].id, artifact_type="integration",
                                     title="DAG integration", status="building")
                path = _candidate_path(session, candidate.id)
                path.parent.mkdir(parents=True, exist_ok=True)
                _git(source, "worktree", "add", "--detach", str(path), source_head)
                for run, diff, binding in patches:
                    if not diff.patch_text.strip():
                        continue
                    target = get_target_for_workspace(db, session.workspace_id, binding["targetId"])
                    records_text = _input_git(path, ["apply", "--numstat", "-z"], diff.patch_text)
                    paths = [line.split("\t", 2)[-1] for line in records_text.split("\0") if line]
                    if not paths or any(not target.permits_path(name) for name in paths):
                        raise IntegrationError("Branch patch contains a path outside its target policy.")
                    if any(mode in diff.patch_text for mode in ("mode 120000", "mode 160000")):
                        raise IntegrationError("Integration cannot introduce symlinks or submodules.")
                    before_tree = _git(path, "write-tree")
                    _input_git(path, ["apply", "--3way", "--index", "--whitespace=nowarn"], diff.patch_text)
                    actual_paths = [name for name in _git(path, "diff", "--cached", "--no-renames",
                                                         "--name-only", "-z", before_tree).split("\0") if name]
                    if any(not target.permits_path(name) for name in actual_paths):
                        raise IntegrationError("Applied branch patch escaped its target policy.")
                    entries = _git(path, "ls-files", "--stage", "--", *actual_paths).splitlines() if actual_paths else []
                    for entry in entries:
                        if entry.split(" ", 1)[0] not in {"100644", "100755"}:
                            raise IntegrationError("Integration outputs must be regular files.")
                _git(path, "-c", "user.name=AgentHub Integration", "-c", "user.email=agenthub@local.invalid",
                     "-c", "commit.gpgsign=false", "commit", "--allow-empty", "-m",
                     f"Integrate DAG join {join.id}\n\nSource runs: {','.join(ids)}")
                metadata = {"schemaVersion": "agenthub.dag_integration.v1", "joinTaskId": join.id,
                    "sessionId": session.id, "sourceRunIds": ids, "inputs": inputs,
                    "canonicalWorktreePath": str(source.absolute()),
                    "sourceHead": source_head, "mergeCommit": _git(path, "rev-parse", "HEAD"),
                    "worktreePath": str(path), "changedFiles": _git(path, "diff", "--name-only", source_head, "HEAD").splitlines()}
                candidate.status = "prepared"
                candidate.meta_json = json.dumps(metadata)
                db.add(candidate)
                db.commit()
                db.connection().exec_driver_sql("BEGIN IMMEDIATE")
                db.refresh(join)
                db.refresh(session)
                db.refresh(candidate)
                if candidate.status == "ready":
                    return candidate
                if [run.id for run in _dependencies(db, join)] != ids:
                    raise IntegrationError("Join inputs changed before promotion.")
                _assert_idle(db, session.id)
                if _source_inputs(_patches(db, _dependencies(db, join))) != inputs:
                    raise IntegrationError("Join evidence changed before promotion.")
            elif _json(candidate.meta_json).get("inputs") != inputs:
                raise IntegrationError("Prepared integration input evidence changed.")
            if group:
                meta = _validate_candidate(session, candidate)
                targets = {item["targetId"] for item in inputs}
                # Never hold SQLite's writer reservation during build/tests.
                path = Path(meta["worktreePath"])
                db.commit()
                try:
                    receipts = validate_combined(path, targets)
                except (OSError, ValueError, KeyError, subprocess.TimeoutExpired):
                    receipts = []
                db.connection().exec_driver_sql("BEGIN IMMEDIATE")
                db.refresh(candidate)
                db.refresh(join)
                db.refresh(session)
                if candidate.status == "ready":
                    return candidate
                if (candidate.status != "prepared" or _validate_candidate(session, candidate) != meta
                        or _source_inputs(_patches(db, _dependencies(db, join))) != inputs):
                    raise IntegrationError("Integration inputs changed during combined validation.")
                _assert_idle(db, session.id)
                if not receipts:
                    raise IntegrationError("Combined validation failed or unavailable. Check the Demo source and validation environment.")
                meta["combinedValidation"] = receipts
                candidate.meta_json = json.dumps(meta)
            _promote_candidate(session, candidate)
            candidate.status = "ready"
            candidate.updated_at = utc_now()
            plan = _json(join.plan_json)
            plan["integration"] = {"status": "ready", "artifactId": candidate.id,
                                   "mergeCommit": _json(candidate.meta_json)["mergeCommit"]}
            join.plan_json = json.dumps(plan)
            if join.status != "completed":
                join.status = "waiting_dependency"
            db.add(join)
            db.add(candidate)
            stage_task_run_event(db, task_run_id=runs[-1].id, event_type="artifact.integration.ready",
                                 payload_json=json.dumps({"artifactId": candidate.id, "joinTaskId": join.id,
                                                         "mergeCommit": _json(candidate.meta_json)["mergeCommit"]}))
            db.commit()
            db.refresh(candidate)
            return candidate
        except IntegrationWaiting:
            return None
        except (IntegrationError, ExecutionWorktreeError, TaskRunScopeError, OSError, subprocess.TimeoutExpired) as exc:
            return _record_conflict(db, join, session, runs, str(exc), source_head,
                                    candidate=candidate, inputs=inputs)


def integrate_ready_joins(db: DbSession, *, session_id: str | None = None) -> list[str]:
    """Also used by dispatcher restart recovery, independently of adapter callbacks."""
    from app.scheduler import dependency_ids_for_task

    tasks = db.exec(select(Task)).all()
    join_ids = []
    for task in tasks:
        if session_id is not None and task.session_id != session_id:
            continue
        group = parallel_group(task)
        if group:
            if (group["joinId"] == task.id and task.status == "completed"
                    and _json(task.plan_json).get("integration", {}).get("status") != "ready"):
                join_ids.append(task.id)
        elif dependency_ids_for_task(task) and task.status != "completed":
            join_ids.append(task.id)
    ready = []
    db.commit()
    for join_id in join_ids:
        artifact = integrate_join(db.get_bind(), join_id)
        if artifact is not None and artifact.artifact_type == "integration" and artifact.status == "ready":
            ready.extend(_json(artifact.meta_json)["sourceRunIds"])
    db.expire_all()
    return list(dict.fromkeys(ready))


def integration_diagnostics(db: DbSession, join: Task, *, records: list[Artifact] | None = None) -> list[dict]:
    """Read-only UI projection; historical ready records are not current authority."""
    from app.scheduler import dependency_ids_for_task

    if not dependency_ids_for_task(join) and parallel_group(join).get("joinId") != join.id:
        return []
    if records is None:
        records = _records(db, join.id)
    if not records:
        return []
    selected = _dependencies(db, join)
    verified = integration_for_run(db, selected[0]) if selected else None
    return [
        {
            "artifactId": record.id, "artifactType": record.artifact_type,
            "status": record.status, "createdAt": record.created_at.isoformat(),
            "verified": verified is not None and verified.id == record.id,
            **{key: value for key, value in _json(record.meta_json).items() if key in {
                "sourceRunIds", "mergeCommit", "sourceHead", "changedFiles",
                "conflictingFiles", "reason", "recovery", "inputs", "combinedValidation",
            }},
        }
        for record in records
    ]
