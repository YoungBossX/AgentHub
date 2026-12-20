"""Local fork checkpoints. Restoration is an explicit, versioned user edit."""

import json

from sqlmodel import select

from app import session_files as sources, user_code_edits as edits
from app.agent_creation import _digest
from app.managed_projects import project_target
from app.models import Artifact, ArtifactVersion, BotRoomPost, Diff, Message, Task, TaskRun, new_id
from app.routes.bot_rooms import stage_post
from app.routes.room_coding import check
from app.scheduler import target_id_for_task
from app.session_repository import run_git
from app.task_runs import require_task_run_scope_passed
from app.user_edit_fences import pending_user_edit
from app.user_edit_files import UserEditFiles
from app.user_patch import FileChange, digest, prepare_text_patch, render_text_patch

MAX_SAVED = 16


def origin(db, room):
    row = db.exec(select(BotRoomPost).where(
        BotRoomPost.room_id == room.id, BotRoomPost.kind == "origin"
    )).first()
    if not row:
        raise ValueError("Missing origin")
    return row


def _payload(post):
    value = json.loads(post.metadata_json)
    if post.kind != "snapshot" or post.body != _digest([post.room_id, value]):
        raise ValueError("Checkpoint changed")
    return value


def _summary(post):
    data = _payload(post)
    return dict(id=post.id, paths=list(data["files"]), historical=data["historical"], createdAt=post.created_at)


def list_saved(db, room):
    rows = db.exec(select(BotRoomPost).where(
        BotRoomPost.room_id == room.id, BotRoomPost.kind == "snapshot"
    ).order_by(BotRoomPost.sequence.desc()).limit(MAX_SAVED))
    summaries = []
    for row in rows:
        try:
            summaries.append(_summary(row))
        except (ValueError, KeyError, TypeError):
            # Do not display unverified paths or hide the rest of the thread.
            # The slot still counts towards the per-fork storage limit.
            summaries.append(dict(id=row.id, unavailable=True))
    return summaries


def _scope(db, session, service):
    edits._idle(db, session.id)
    if pending_user_edit(db, session.id):
        raise ValueError("Pending file recovery")
    root, head, branch = sources._owned(db, session, service)
    target = project_target(db, session) if session.session_type == "project" else None
    stat = root.stat()
    stamp = _digest([session.id, str(root), stat.st_dev, stat.st_ino, branch, head])
    return root, head, target, stamp


def _historical(db, session, room, root, head, permitted):
    """Only an unambiguous canonical diff with matching recorded version can supply historical data."""
    message = db.get(Message, json.loads(origin(db, room).metadata_json)["messageId"])
    if not message or message.session_id != session.id:
        raise ValueError("Invalid anchor")
    anchor = message.id if message.sender_type == "user" else message.parent_message_id
    rows = db.exec(select(Task, TaskRun, Artifact, Diff, ArtifactVersion)
        .join(TaskRun, TaskRun.task_id == Task.id).join(Artifact, Artifact.task_run_id == TaskRun.id)
        .join(Diff, Diff.artifact_id == Artifact.id).join(ArtifactVersion, ArtifactVersion.artifact_id == Artifact.id)
        .where(Task.session_id == session.id, Task.created_by_message_id == anchor,
               TaskRun.state == "completed", TaskRun.worktree_path == session.worktree_path,
               Artifact.artifact_type == "diff", Artifact.status == "ready",
               ArtifactVersion.version == Artifact.version).limit(2)).all()
    if not anchor or len(rows) != 1:
        raise ValueError("Missing or ambiguous historical version")
    task, run, artifact, diff, version = rows[0]
    require_task_run_scope_passed(db, run.id)
    paths = json.loads(diff.changed_files_json)
    if (not (version.git_base_ref == diff.base_ref == run.base_ref == head)
            or version.source_task_run_id != run.id or version.git_head_ref != diff.head_ref
            or paths != json.loads(version.changed_files_json)
            or paths != json.loads(artifact.meta_json)["changedFiles"]):
        raise ValueError("Inconsistent history")
    changes = prepare_text_patch(diff.patch_text, read_file=lambda p: run_git(root, "show", head + ":" + p),
                                 permits=permitted)
    if (sorted(c.path for c in changes) != sorted(paths)
            or any(c.before is None or c.after is None for c in changes)):
        raise ValueError("Only existing tracked files may be recovered")
    return {c.path: sources._check_text(c.after) for c in changes}, target_id_for_task(task, db)


def _current(db, session, root, project, paths, candidates):
    if not 1 <= len(paths) <= 8 or len(set(paths)) != len(paths):
        raise ValueError("Select one to eight different files")
    result = {}
    targets = set()
    with UserEditFiles(root) as files:
        for path in paths:
            if not candidates.get(path):
                raise ValueError("Only tracked files")
            target = sources._target(path, project)
            if not target.permits_path(path):
                raise ValueError("Unapproved file")
            targets.add(target.target_id)
            raw = files.read(path)
            if raw is None:
                raise ValueError("Missing file")
            result[path] = sources._check_text(raw)
    if len(targets) != 1:
        raise ValueError("Mixed targets")
    target_id = targets.pop()
    return result, target_id, sources._sources(db, session)[target_id]


def capture(db, session, service, room, data):
    if bool(data.paths) == data.historical or len(list_saved(db, room)) >= MAX_SAVED:
        raise ValueError("Invalid selection or snapshot limit")
    root, head, project, stamp = _scope(db, session, service)
    candidates = sources._candidates(root, project)
    if data.historical:
        saved, target = _historical(db, session, room, root, head,
            lambda p: candidates.get(p) and sources._target(p, project).permits_path(p))
        _, current, _ = _current(db, session, root, project, list(saved), candidates)
        if current != target:
            raise ValueError("Target changed")
    else:
        saved, target, _ = _current(db, session, root, project, data.paths, candidates)
    if sum(len(text.encode()) for text in saved.values()) > 512 * 1024:
        raise ValueError("Snapshot too large")
    info = dict(files=saved, target=target, stamp=stamp, historical=data.historical)
    post = stage_post(db, session, room, "snapshot", _digest([room.id, info]), **info)
    result = _summary(post)
    db.commit()
    return result


def restore(db, session, service, room, snapshot_id, data):
    row = db.get(BotRoomPost, snapshot_id)
    if not row or row.room_id != room.id:
        raise ValueError("Unknown snapshot")
    saved = _payload(row)
    root, head, project, stamp = _scope(db, session, service)
    current, target, source_id = _current(
        db, session, root, project, list(saved["files"]), sources._candidates(root, project)
    )
    if stamp != saved["stamp"] or target != saved["target"]:
        raise ValueError("Session or target changed")
    changes = tuple(FileChange(path, before.encode(), saved["files"][path].encode())
                    for path, before in current.items() if before != saved["files"][path])
    if not changes:
        raise ValueError("No changes")
    patch = render_text_patch(changes)
    key = ("fork-restore", session.id, room.id, row.id)
    # Bind all bytes including unchanged lines outside the preview's hunks.
    if ticket := check(data, key, [current, row.body, source_id, stamp]):
        return dict(ticket=ticket, patch=patch)
    operation = edits.prepare_edit(
        db, session.id, source_id, new_id(), patch=patch, expected_changes=changes,
        file_guard=dict(head=head, source=changes[0].path, sha256=digest(changes[0].before),
                        artifact=source_id, action="restore", snapshotId=snapshot_id)
    )
    return edits.apply_edit(db, session.id, operation["id"])
