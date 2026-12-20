"""Opt-in, server-owned write branches with separately verified integration."""

import json
import os
import subprocess
from pathlib import Path
from typing import Optional
from uuid import UUID

from sqlmodel import Session as DbSession

from app.models import Session, Task, TaskRun
from app.process_environment import project_process_env
from app.target_registry import DEMO_BACKEND_TARGET_ID, DEMO_FRONTEND_TARGET_ID

ISOLATED_WRITE_MODE = "isolated_write"
EXECUTION_WORKTREE_KEY = "executionWorktree"
BUILTIN_WRITE_TARGETS = {DEMO_BACKEND_TARGET_ID, DEMO_FRONTEND_TARGET_ID}


class ExecutionWorktreeError(ValueError):
    pass


class ExecutionPathTooLong(ExecutionWorktreeError):
    def __init__(self):
        super().__init__("Windows 工作树路径过长，请缩短项目或测试根目录后重试。")


def isolation_requested(task: Task) -> bool:
    return _object(task.plan_json).get("executionMode") == ISOLATED_WRITE_MODE


def execution_binding(run: TaskRun) -> Optional[dict]:
    value = _object(run.metrics_json).get(EXECUTION_WORKTREE_KEY)
    return value if isinstance(value, dict) else None


def requires_integration(run: TaskRun) -> bool:
    # Identify isolated origins, even after integration. Callers must validate
    # dag_integration.integration_for_run rather than trust a "merged" flag.
    return EXECUTION_WORKTREE_KEY in _object(run.metrics_json)


def _object(value: str) -> dict:
    try:
        parsed = json.loads(value)
    except (TypeError, ValueError):
        return {}
    return parsed if isinstance(parsed, dict) else {}


def _git(root: Path, *args: str) -> str:
    try:
        result = subprocess.run(
            ["git", "-c", "core.hooksPath=", "-C", str(root), *args],
            env=project_process_env(), capture_output=True, encoding="utf-8", timeout=30,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise ExecutionWorktreeError("Execution worktree Git operation unavailable.") from exc
    if result.returncode:
        raise ExecutionWorktreeError("Execution worktree Git validation/operation failed.")
    return result.stdout.strip()


def _paths(session: Session, run_id: str) -> tuple[Path, Path, str]:
    # IDs, not user-supplied branch/path metadata, define ownership.
    try:
        if str(UUID(session.id)) != session.id or str(UUID(run_id)) != run_id:
            raise ValueError
    except ValueError as exc:
        raise ExecutionWorktreeError("Execution worktree ownership requires canonical UUIDs.") from exc
    source = Path(session.worktree_path).absolute()
    root = source.parent / f".executions-{session.id}"
    destination = root / run_id
    branch = f"codex/agenthub-execution/{session.id}/{run_id}"
    if session.session_type == "project":
        # Git for Windows also embeds the leaf name in .git/worktrees.
        # Preserve the full UUID without exhausting its GIT_DIR limit.
        key = UUID(run_id).hex
        root = source.parent / ".runs" / key[:24]
        destination = root / key[24:]
        branch = f"codex/r/{key}"
    for path in (source, root, destination):
        if path.resolve() != path:
            raise ExecutionWorktreeError("Execution worktree paths must not traverse links.")
    return source, destination, branch


def _repository_identity(source: Path) -> tuple[str, Path]:
    if Path(_git(source, "rev-parse", "--show-toplevel")).resolve() != source:
        raise ExecutionWorktreeError("Session path is not a Git worktree root.")
    base = _git(source, "rev-parse", "HEAD")
    common = Path(_git(source, "rev-parse", "--path-format=absolute", "--git-common-dir")).resolve()
    return base, common


def parallel_baseline(session: Session) -> str:
    from app.planning_intents import MentionParseError

    try:
        source = Path(session.worktree_path)
        base, _ = _repository_identity(source)
        if _git(source, "status", "--porcelain", "--untracked-files=all"):
            raise ExecutionWorktreeError("Dirty worktree")
        return base
    except ExecutionWorktreeError as exc:
        raise MentionParseError("并行开发需要干净的 Git 会话工作树，请先处理改动或使用新会话。") from exc


def parallel_group(task: Task) -> dict:
    plan = _object(task.plan_json)
    if plan.get("planner") == "room_candidates_v1":
        batch = plan.get("roomBatch")
        if (isinstance(batch, dict) and batch.get("id") == task.created_by_message_id
                and batch.get("joinId") is None and task.id in batch.get("writers", [])):
            return batch
        return {}
    group = plan.get("groupAssignment")
    if (not isinstance(group, dict) or group.get("id") != task.created_by_message_id
            or plan.get("planner") != "explicit_group_v1"):
        return {}
    return group.get("parallel") or {}


def parallel_writer(task: Task) -> bool:
    if not isolation_requested(task):
        return False
    writers = parallel_group(task).get("writers", [])
    if task.id in writers:
        return True
    plan = _object(task.plan_json)
    return (bool(writers) and plan.get("groupAssignment", {}).get("dialogue") is True
            and plan.get("parallelGroup") == task.created_by_message_id
            and plan.get("parallelRootId") in writers
            and plan.get("workerPurpose") in ("ask", "delegate")
            and bool(plan.get("delegatedBy")) and plan["delegatedBy"] == plan.get("sourceTaskId"))


def parallel_siblings(first: Task, second: Task) -> bool:
    return (first.id != second.id and first.session_id == second.session_id
            and first.created_by_message_id == second.created_by_message_id
            and parallel_writer(first) and parallel_writer(second)
            and parallel_group(first) == parallel_group(second))


def _supported_target(db, task, session, target_id):
    if _object(task.plan_json).get("planner") != "room_candidates_v1":
        return target_id in BUILTIN_WRITE_TARGETS and session.session_type != "project"
    from app.managed_projects import project_target
    from app.room_baseline import identity
    from app.session_repository import branch_prefix, run_git
    try:
        target = project_target(db, session)
        group = parallel_group(task)
        root = Path(session.worktree_path)
        branch = run_git(root, "symbolic-ref", "HEAD").decode().strip()
        prefix = "refs/heads/" + branch_prefix(session)
        working = group.get("working")
        head = working["head"] if working else group["base"]
        return (target.target_id == target_id and parallel_writer(task) and branch.startswith(prefix)
                and group["project"] == identity(session, target, head, branch[len(prefix):], working))
    except (ValueError, TypeError, KeyError, OSError, subprocess.SubprocessError):
        return False


def allocate_execution_worktree(
    db: DbSession, *, task: Task, session: Session, run_id: str,
    target_id: Optional[str], access_mode: str, previous_run_id: Optional[str] = None,
) -> tuple[Optional[dict], Optional[str]]:
    """Return a verified binding or a conservative preflight fallback reason.

    Once allocation starts (or when retrying an isolated run), failures are
    fatal: never silently move an attempt back onto the canonical worktree.
    """
    previous = db.get(TaskRun, previous_run_id) if previous_run_id else None
    retry_isolated = previous is not None and requires_integration(previous)
    if (task.intent_type in {"frontend_change", "backend_change"} and parallel_group(task)
            and not parallel_writer(task)):
        raise ExecutionWorktreeError("并行组的隔离写入绑定无效，无法使用共享工作树。")
    if not isolation_requested(task) and not retry_isolated:
        return None, None
    try:
        if (access_mode != "write" or not _supported_target(db, task, session, target_id)
                or task.intent_type not in {"frontend_change", "backend_change"}):
            raise ExecutionWorktreeError("Isolation requires built-in demo writes or a verified project batch.")
        source, destination, branch = _paths(session, run_id)
        base, common = _repository_identity(source)
        group = parallel_group(task)
        if session.session_type == "project" and group.get("working"):
            from app.managed_projects import project_target
            from app.room_baseline import verified_files
            try:
                verified_files(source, project_target(db, session), group["base"], group["working"])
                base = group["base"]
            except (ValueError, TypeError, KeyError, OSError, subprocess.SubprocessError) as exc:
                raise ExecutionWorktreeError("Working snapshot is no longer current.") from exc
        elif _git(source, "status", "--porcelain", "--untracked-files=all"):
            raise ExecutionWorktreeError("Session worktree is dirty; retaining serial execution.")
        if parallel_writer(task) and base != parallel_group(task)["base"]:
            raise ExecutionWorktreeError("Parallel group baseline changed.")
        if retry_isolated:
            prior = validate_execution_worktree(db, previous)
            if previous.task_id != task.id or prior["baseCommit"] != base:
                raise ExecutionWorktreeError("Isolated retry baseline or task ownership changed.")
        if destination.exists():
            raise ExecutionWorktreeError("Execution worktree destination already exists.")
    except ExecutionWorktreeError as exc:
        if retry_isolated or parallel_writer(task) or _object(task.plan_json).get("planner") == "room_candidates_v1":
            raise
        return None, str(exc)

    # Ordinary Windows checkouts and the Git index lock must be addressable
    # before creating a branch. Never fall back to writing into the session.
    if os.name == "nt" and any(
        len(str(path).encode("utf-16-le")) // 2 >= 260
        for path in (destination / ".git", common / "worktrees" / destination.name / "index.lock")
    ):
        raise ExecutionPathTooLong()
    destination.parent.mkdir(parents=True, exist_ok=True)
    # Git passes <destination>/.git to its checkout child as GIT_DIR. A
    # multibyte path can exceed that byte limit even below Windows MAX_PATH.
    # Only shorten the command argument under the verified -C root. Keep the
    # absolute registration and all path/lock ownership checks unchanged.
    from app.task_run_scope import _git_dir_argument
    _git(source, "worktree", "add", "-b", branch, _git_dir_argument(source, destination), base)
    binding = {
        "schemaVersion": "agenthub.execution_worktree.v1",
        "mode": ISOLATED_WRITE_MODE,
        "taskRunId": run_id, "taskId": task.id,
        "sessionId": session.id, "workspaceId": session.workspace_id,
        "targetId": target_id, "sessionWorktreePath": str(source),
        "worktreePath": str(destination), "branch": branch, "baseCommit": base,
        "previousRunId": previous_run_id, "integrationStatus": "unmerged",
        "outputFormat": "diff_patch",
    }
    return binding, None


def validate_execution_worktree(db: DbSession, run: TaskRun) -> dict:
    binding = execution_binding(run)
    task = db.get(Task, run.task_id)
    session = db.get(Session, task.session_id) if task else None
    if binding is None or task is None or session is None:
        raise ExecutionWorktreeError("Execution worktree ownership record is missing.")
    source, destination, branch = _paths(session, run.id)
    from app.scheduler import target_id_for_task

    target_id = target_id_for_task(task, db)
    expected = {
        "schemaVersion": "agenthub.execution_worktree.v1", "mode": ISOLATED_WRITE_MODE,
        "taskRunId": run.id, "taskId": task.id, "sessionId": session.id,
        "workspaceId": session.workspace_id, "targetId": target_id,
        "sessionWorktreePath": str(source), "worktreePath": str(destination),
        "branch": branch, "baseCommit": run.base_ref,
    }
    if (not _supported_target(db, task, session, target_id)
            or run.worktree_path != str(destination)
            or any(binding.get(key) != value for key, value in expected.items())):
        raise ExecutionWorktreeError("Execution worktree binding does not match its owner.")
    _, source_common = _repository_identity(source)
    head, common = _repository_identity(destination)
    if (common != source_common or head != run.base_ref
            or _git(destination, "symbolic-ref", "--short", "HEAD") != branch):
        raise ExecutionWorktreeError("Execution branch baseline or repository ownership changed.")
    # A copied directory/.git pointer must not masquerade as a registered worktree.
    registered = _git(source, "worktree", "list", "--porcelain").splitlines()
    if not any(line.startswith("worktree ") and Path(line[9:]).resolve() == destination
               for line in registered):
        raise ExecutionWorktreeError("Execution worktree is not registered to this repository.")
    return binding


def can_overlap_writes(db: DbSession, left: TaskRun, right: TaskRun) -> bool:
    try:
        first = validate_execution_worktree(db, left)
        second = validate_execution_worktree(db, right)
    except ExecutionWorktreeError:
        return False
    a, b = db.get(Task, left.task_id), db.get(Task, right.task_id)
    siblings = parallel_siblings(a, b)
    if parallel_writer(a) or parallel_writer(b):
        if not siblings or first["baseCommit"] != parallel_group(a)["base"]:
            return False
        # Native providers have one slot each. Same-provider writers keep FIFO.
        if _object(left.metrics_json).get("adapterType") == _object(right.metrics_json).get("adapterType"):
            return False
    return (
        first["sessionId"] == second["sessionId"]
        and first["baseCommit"] == second["baseCommit"]
        and (first["targetId"] != second["targetId"] or siblings)
        and first["worktreePath"] != second["worktreePath"]
    )
