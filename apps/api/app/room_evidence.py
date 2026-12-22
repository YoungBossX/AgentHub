"""Read small operator-selected ranges, never grant a model filesystem access."""

import difflib
from pathlib import Path
import subprocess

from fastapi import HTTPException
from sqlmodel import select

from app.agent_creation import _digest
from app.agent_profile_drafts import supported_targets_for_draft
from app.managed_projects import PROJECT_MAX_BYTES, _snapshot, metadata, project_target
from app.models import AgentProfileDraft, Session
from app.session_files import _check_text
from app.user_edit_files import UserEditFiles


def sources(db, session, kind, names=None):
    target = project_target(db, session)
    if db.exec(
        select(Session.id).where(Session.id != session.id, Session.worktree_path == session.worktree_path)
    ).first():
        raise ValueError("Overlapping sessions")
    root = Path(session.worktree_path)
    info = metadata(session, target)
    approved = _snapshot(root, target, info["base"])
    if names and not names <= approved.keys():
        raise ValueError("Unapproved source")
    total = 0
    for path in sorted(names or approved.keys()):
        original = approved[path][1]
        try:
            with UserEditFiles(root) as files:
                raw = files.read(path)
            if raw is None:
                continue
            actual = _check_text(raw)
        except (OSError, ValueError):
            continue
        total += len(raw)
        if total > PROJECT_MAX_BYTES:
            raise ValueError("Search budget exceeded")
        # A small diff only. Do not run Git helpers, textconv or repository hooks.
        if kind == "diff":
            if len(raw) + len(original) > 131072 or raw == original:
                continue
            left, right = original.decode().splitlines(), actual.splitlines()
            if len(left) + len(right) > 4000:
                continue
            lines = list(difflib.unified_diff(left, right, path, path, n=2, lineterm=""))
        else:
            lines = actual.splitlines()
        if lines:
            yield path, lines, _digest([info, path, kind, actual])


def search(db, session, query, kind):
    needle = query.casefold().strip()
    hits = []
    try:
        for path, lines, version in sources(db, session, kind):
            by_path = not needle or needle in path.casefold()
            for line, value in enumerate(lines, 1):
                if by_path or needle in value.casefold():
                    hits.append(
                        dict(
                            path=path,
                            kind=kind,
                            version=version,
                            line=line,
                            lines=len(lines),
                            sample=value[:160],
                        )
                    )
                    if len(hits) == 60:
                        return hits
                    if by_path:
                        break
    except (OSError, ValueError, KeyError, subprocess.SubprocessError) as exc:
        raise HTTPException(409, "无法核对受管项目的文本范围。") from exc
    return hits


def ground(db, session, topic, members, refs):
    if not refs:
        return topic
    from app.room_teams import safe

    try:
        target = project_target(db, session)
        for member in members:
            profile = db.get(AgentProfileDraft, member["id"])
            if not profile or target.target_id not in supported_targets_for_draft(profile):
                raise ValueError("Unapproved recipient")
        indexed = {}
        for kind in ("source", "diff"):
            names = {r["path"] for r in refs if r["kind"] == kind}
            if names:
                for path, lines, version in sources(db, session, kind, names):
                    indexed[kind, path] = (lines, version)
        evidence = []
        for ref in refs:
            lines, version = indexed[ref["kind"], ref["path"]]
            first, last = ref["start"], ref["end"]
            if not 1 <= first <= last <= len(lines) or last - first >= 60 or version != ref["version"]:
                raise ValueError("Range is no longer valid")
            value = "\n".join(f"{n} | {lines[n-1]}" for n in range(first, last + 1))
            if len(value) > 3000:
                raise ValueError("Selection too large")
            evidence.append({k: ref[k] for k in ("path", "start", "end", "kind")} | dict(text=value))
        if sum(len(e["text"]) for e in evidence) > 6000:
            raise ValueError("References too large")
        return safe({**topic, "evidence": evidence})
    except (ValueError, KeyError, TypeError, OSError, subprocess.SubprocessError) as exc:
        raise HTTPException(409, "请重新核对文件版本、引用行数和所有助手的项目授权。") from exc
