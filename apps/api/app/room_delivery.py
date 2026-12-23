"""An isolated completed run is a proposal. Only explicit user edits may deliver it."""

import json
from pathlib import Path
import subprocess

from app import user_code_edits as edits
from app.agent_creation import _digest
from app.dag_integration import _patches, latest_run
from app.managed_projects import project_target
from app.models import Artifact, BotRoom, Diff, Task, TaskRun
from app.room_coding import lookup, project_version, validated_input
from app.session_files import _check_text, _target
from app.session_git import _commands
from app.user_edit_files import UserEditFiles
from app.user_patch import FileChange, UserPatchConflict, render_text_patch, prepare_text_patch


UNAVAILABLE = (ValueError, OSError, subprocess.SubprocessError)


def current_run(db, session, item):
    run = db.get(TaskRun, item["runId"])
    task = db.get(Task, item["taskId"])
    latest = latest_run(db, item["taskId"])
    if (
        not task
        or not run
        or not latest
        or run.task_id != item["taskId"]
        or task.session_id != session.id
        or latest.id != run.id
    ):
        raise ValueError("Stale candidate")
    return task, run


def candidate(db, session, item, target):
    task, run = current_run(db, session, item)
    if run.state != "completed" or task.status != "completed":
        raise ValueError("Candidate not complete")
    inputs = validated_input(db, task, session, run)
    ((_, diff, binding),) = _patches(db, [run])
    branch = Path(binding["worktreePath"])
    git = _commands(branch)
    raw = git("status", "--porcelain=v1", "-z", "--untracked-files=all", "--ignored").decode().split("\0")[:-1]
    if not raw or any(not entry.startswith(" M ") for entry in raw):
        raise ValueError("Only modifications to existing sources are supported")
    paths = [entry[3:] for entry in raw]
    if set(paths) != set(json.loads(diff.changed_files_json)) or not set(paths) <= set(inputs["files"]):
        raise ValueError("Candidate path changed")
    # Rebuild from current regular files, not a browser patch or stdout.
    changes = []
    with UserEditFiles(Path(session.worktree_path)) as before, UserEditFiles(branch) as after:
        for path in paths:
            _target(path, target)
            old, new = before.read(path), after.read(path)
            if old is None or new is None:
                raise ValueError("Missing file")
            _check_text(old)
            _check_text(new)
            changes.append(FileChange(path, old, new))
    # Compare the original hunk bytes, including CRLF and trailing whitespace.
    recorded = git("diff", "-p", run.base_ref, "--")
    if recorded != diff.patch_text.encode("utf-8") or git("diff", "--summary", run.base_ref, "--"):
        raise ValueError("Branch changed after execution")
    return diff, tuple(changes)


def counters(diff):
    stats = json.loads(diff.stats_json)
    return dict(added=stats["additions"], removed=stats["deletions"])


def historical(db, session, batch, edit, result):
    # A delivered patch changes the canonical baseline. Display the frozen,
    # hash-checked comparisons without treating those bytes as live inputs.
    edits._operation(db, session.id, edit.id)
    proof = edits._snapshot(db, edit)["roomProof"]
    if batch["id"] != proof["batchId"]:
        raise ValueError("Mismatched receipt")
    for item, record in zip(batch["items"], proof["comparisons"], strict=True):
        entry = dict(**item, state=record["state"], outcome=record.get("outcome"), patch="", files=[])
        if record.get("diffId"):
            diff = db.get(Diff, record["diffId"])
            artifact = db.get(Artifact, diff.artifact_id) if diff else None
            if (
                not artifact
                or artifact.task_run_id != item["runId"]
                or _digest(diff.patch_text) != record["digest"]
            ):
                raise ValueError("Invalid comparison evidence")
            entry.update(patch=diff.patch_text, files=record["files"], **counters(diff))
        result["candidates"].append(entry)
    return dict(**result, state=edit.status, receipt=edits.operation_payload(edit), selected=proof["runIds"])


def inspect(db, session, batch, service, *, reviewing=False):
    edit = db.get(Artifact, batch["editId"])
    result = dict(id=batch["id"], mode=batch["mode"], base=batch["base"], candidates=[])
    if edit and not reviewing:
        return historical(db, session, batch, edit, result)
    for item in batch["items"]:
        _, run = current_run(db, session, item)
        no_patch = run.state == "failed" and run.error_code in {"TASK_RUN_NO_CHANGES", "TASK_RUN_EMPTY_DIFF"}
        result["candidates"].append(
            dict(**item, state=run.state, patch="", files=[], outcome="no_patch" if no_patch else None)
        )
    from app.room_assistance import waiting
    pending = [waiting(c) for c in result["candidates"]]
    if "active" in pending or any(c["state"] not in edits.TERMINAL for c in result["candidates"]):
        return dict(**result, state="running")
    if "user" in pending:
        return dict(**result, state="waiting")
    try:
        target, base, _, fingerprint, _, _ = project_version(db, session, service, batch=batch)
        if base != batch["base"] or fingerprint != batch["project"]:
            raise ValueError("Stale project")
    except UNAVAILABLE:
        return dict(**result, state="stale")
    seen = set()
    overlap = set()
    for item in result["candidates"]:
        if item["state"] != "completed":
            continue
        try:
            diff, changes = candidate(db, session, item, target)
            paths = [change.path for change in changes]
            item.update(
                sourceId=diff.artifact_id,
                patch=render_text_patch(changes),
                files=paths,
                diffId=diff.id,
                digest=_digest(diff.patch_text),
                **counters(diff),
            )
            overlap.update(set(paths) & seen)
            seen.update(paths)
        except UNAVAILABLE:
            item.update(state="invalid")
    if batch["mode"] == "compare":
        return dict(**result, state="ready" if any(c["patch"] for c in result["candidates"]) else "blocked")
    if not all(c["patch"] for c in result["candidates"]):
        return dict(**result, state="blocked")
    return dict(**result, state="conflict" if overlap else "ready", conflicts=sorted(overlap))


def proposal(db, session, batch, ids, service):
    edits._idle(db, session.id)
    view = inspect(db, session, batch, service, reviewing=True)
    candidates = view["candidates"]
    comparing = batch["mode"] == "compare"
    chosen = [c for c in candidates if c["runId"] in ids and c["patch"]]
    if (
        view["state"] != "ready"
        or len(ids) != (1 if comparing else len(candidates))
        or ids != [c["runId"] for c in chosen]
    ):
        raise ValueError("Unapproved selection")
    patch = "".join(c["patch"] for c in chosen)
    target = project_target(db, session)
    with UserEditFiles(Path(session.worktree_path)) as files:
        changes = prepare_text_patch(patch, read_file=files.read, permits=target.permits_path)
    comparisons = [{k: c.get(k) for k in ("state", "files", "diffId", "digest", "outcome")} for c in candidates]
    proof = dict(
        batchId=batch["id"],
        roomId=batch["roomId"],
        runIds=ids,
        sources=[c["sourceId"] for c in chosen],
        comparisons=comparisons,
        fingerprint=_digest([batch, patch]),
    )
    return dict(patch=render_text_patch(changes), proof=proof, editId=batch["editId"])


def verify(db, session, source_id, proof, patch):
    try:
        room = db.get(BotRoom, proof["roomId"])
        if not room or room.session_id != session.id or session.archived_at:
            raise ValueError
        batch = lookup(db, room, proof["batchId"])
        # The user-edit record may already be prepared. Recompute from
        # the original candidates even then; never promote a stale proposal.
        current = proposal(db, session, batch, proof["runIds"], edits.WorktreeService())
        if current["proof"] != proof or proof["sources"][0] != source_id or current["patch"] != patch:
            raise ValueError
    except UNAVAILABLE as exc:
        raise UserPatchConflict("Candidate delivery evidence changed.") from exc
