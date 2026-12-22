"""Bounded current session sources. File operations only prepare existing user edits."""

import re
import subprocess

from sqlmodel import select

from app import user_code_edits as edits
from app.execution_worktrees import requires_integration
from app.managed_projects import PROJECT_MAX_BYTES, PROJECT_MAX_FILES
from app.models import Artifact, Session, Task, TaskRun
from app.scheduler import target_id_for_task
from app.session_git import TARGETS, _permit, _sensitive
from app.session_repository import managed_head, run_git
from app.source_archive import DEMO_FILES
from app.user_edit_files import UserEditFiles
from app.user_patch import FileChange, UserPatchConflict, digest, render_text_patch, text_bytes

MAX_FILES = 256
MAX_BYTES = 8 * 1024 * 1024
TEMPLATES = {target.root + "/" + name for target in TARGETS for name in DEMO_FILES[target.target_id]}
PRIVATE = re.compile(r"(?i)(?:api[_.-]?key|auth[_.-]?token|id_ed25519|\.keystore|\.jks|\.kdbx|\.p8|\.der$)")
CREDENTIAL = re.compile(r"""(?ix)(?:api[_-]?key|password|passwd|secret|access[_-]?token|authorization)
    ["']?\s*[:=]\s*["']?[^\s"'{}]{6,}""")
GENERATED = {"dist", "build", "coverage", "__pycache__", "venv", "vendor"}


def _target(path, project=None):
    if len(path) > 512 or len(path.split("/")) > 20 or PRIVATE.search(path) or any(
            part.casefold() in GENERATED for part in path.split("/")):
        raise ValueError("Unavailable path")
    if project is not None:
        _permit(path, (project,))
        return project
    if path not in TEMPLATES:
        _permit(path)
    return next(target for target in TARGETS if path.startswith(target.root + "/"))


def _check_text(data):
    value = text_bytes(data)
    if _sensitive(value) or CREDENTIAL.search(value):
        raise ValueError("Unavailable content")
    return value


def _ignored(root, paths):
    if not paths:
        return set()
    raw = run_git(root, "check-ignore", "--no-index", "-z", "--stdin",
                  data=b"".join(path.encode() + b"\0" for path in paths), ignore_check=True)
    return set(raw.decode().split("\0")) - {""}


def _candidates(root, project=None):
    result = {}
    for flag in ("--cached", "--others"):
        names = run_git(root, "ls-files", "-z", flag, "--exclude-standard", "--",
                        *(target.root + "/" for target in TARGETS if not project))
        if len(names) > 1024 * 1024:
            raise ValueError("File index too large")
        for raw in names.split(b"\0"):
            if not raw:
                continue
            try:
                path = raw.decode()
                _target(path, project)
            except ValueError:
                continue
            result[path] = flag == "--cached"
            if len(result) > (PROJECT_MAX_FILES if project else MAX_FILES):
                raise ValueError("File count exceeded")
    for path in _ignored(root, result):
        result.pop(path, None)
    return result


def _sources(db, session):
    if session.archived_at:
        return {}
    allowed = DEMO_FILES
    if session.session_type == "project":
        from app.managed_projects import PREFIX
        allowed = {PREFIX + session.id}
    rows = db.exec(select(Artifact, TaskRun, Task).join(TaskRun, TaskRun.id == Artifact.task_run_id)
                   .join(Task, Task.id == TaskRun.task_id).where(
                       Task.session_id == session.id, Artifact.artifact_type == "diff", Artifact.status == "ready",
                       TaskRun.state == "completed").order_by(Artifact.created_at.desc()).limit(100))
    result = {}
    for artifact, run, task in rows:
        target = target_id_for_task(task, db)
        if target not in allowed or target in result:
            continue
        if requires_integration(run):
            from app.dag_integration import integration_for_run
            if integration_for_run(db, run) is None:
                continue
        elif run.worktree_path != session.worktree_path:
            continue
        result[target] = artifact.id
        if len(result) == len(allowed):
            break
    return result


def _owned(db, session, service):
    if session.session_type not in ("demo", "project") or db.exec(select(Session.id).where(
            Session.id != session.id, Session.worktree_path == session.worktree_path)).first():
        raise ValueError("Unsupported Session")
    return managed_head(session, service)


def browse(db, session, service, path=None):
    from app.managed_projects import project_target

    root, head, branch = _owned(db, session, service)
    project = project_target(db, session) if session.session_type == "project" else None
    paths = _candidates(root, project)
    if path is not None:
        if path not in paths:
            raise ValueError("Unavailable file")
        with UserEditFiles(root) as files:
            data = files.read(path)
        if data is None:
            raise ValueError("Missing file")
        source = {"path": path, "head": head, "content": _check_text(data), "sha256": digest(data)}
        if project and path.lower().endswith((".html", ".htm")):
            from app.static_project_preview import static_preview
            source["staticPreview"] = static_preview(source["content"])
        return source
    entries = []
    total = 0
    for name, tracked in sorted(paths.items()):
        try:
            with UserEditFiles(root) as files:
                data = files.read(name)
            if data is None:
                continue
            _check_text(data)
        except (OSError, ValueError):
            continue
        total += len(data)
        if total > (PROJECT_MAX_BYTES if project else MAX_BYTES):
            raise ValueError("Source size exceeded")
        target = _target(name, project)
        entries.append({"path": name, "bytes": len(data), "tracked": tracked,
                        "targetId": target.target_id, "editable": target.permits_path(name)})
    return {"head": head, "branch": branch, "files": entries, "sources": _sources(db, session)}


def prepare(db, session, service, request):
    from app.managed_projects import project_target

    edits._reserve(db, session.id)
    edits._idle(db, session.id)
    root, head, _ = _owned(db, session, service)
    path, dest, action = request.path, request.destination, request.action
    project = project_target(db, session) if session.session_type == "project" else None
    target = _target(path, project)
    if (head != request.head or not target.permits_path(path)
            or _sources(db, session).get(target.target_id) != request.sourceArtifactId):
        raise UserPatchConflict("Source binding changed")
    names = [path]
    if dest is not None:
        if (_target(dest, project) != target or not target.permits_path(dest) or path.casefold() == dest.casefold()):
            raise ValueError("Invalid destination")
        names.append(dest)
    if _ignored(root, names):
        raise ValueError("Ignored path")
    with UserEditFiles(root) as files:
        before = files.read(path)
        if digest(before) != request.sha256 or (before is None) != (action == "create"):
            raise UserPatchConflict("Source changed")
        if before is not None:
            _check_text(before)
        if dest is not None and files.read(dest) is not None:
            raise UserPatchConflict("Destination exists")
    if action in ("edit", "create"):
        after = request.content.encode("utf-8")
        _check_text(after)
        changes = [FileChange(path, before, after)]
    else:
        changes = [FileChange(dest, None, before)] if dest else []
        if action in ("move", "delete"):
            changes.append(FileChange(path, before, None))
    return edits.prepare_edit(db, session.id, request.sourceArtifactId, request.operationId,
                              patch=render_text_patch(tuple(changes)), expected_changes=tuple(changes),
                              file_guard={"head": head, "source": path, "sha256": request.sha256,
                                          "action": action, "artifact": request.sourceArtifactId})


def recheck_proposal(db, session, service, files, changes, guard):
    """Recheck even if the proposal is applied later through the edit history."""
    from app.managed_projects import project_target

    try:
        root, head, _ = _owned(db, session, service)
        path = guard["source"]
        project = project_target(db, session) if session.session_type == "project" else None
        target = _target(path, project)
        if (head != guard["head"] or root != files.root
                or _sources(db, session).get(target.target_id) != guard["artifact"]
                or _ignored(root, {path, *(item.path for item in changes)})):
            raise ValueError("File scope changed")
        # A copy's input is not itself a changed file, so the regular write
        # preconditions below the proposal layer cannot check its version.
        if guard["action"] == "copy" and digest(files.read(path)) != guard["sha256"]:
            raise ValueError("Copy source changed")
    except (ValueError, OSError, subprocess.SubprocessError) as exc:
        raise UserPatchConflict("File proposal is no longer current.") from exc
