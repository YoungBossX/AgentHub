"""Isolated project sessions. Import committed, approved text only, never source Git control data."""

from itertools import islice
import json
from pathlib import Path
import stat
import subprocess
from uuid import UUID

from app.container_exports import assert_canonical_directory
from app.external_workspaces import _validate_root_path, get_external_project_target
from app.managed_directory import create_private_directory
from app.models import ExternalProjectTarget, Session, new_id, utc_now
from app.session_repository import OBJECT_ID, run_git
from app.target_registry import external_target_to_project
from app.user_patch import MAX_FILE_BYTES, MAX_PATCH_BYTES, MAX_TOTAL_BYTES

PREFIX = "external-session-"
MARKER = "agenthub-project.json"
PROJECT_MAX_FILES = 2048
PROJECT_MAX_BYTES = 16 * 1024 * 1024
INDEX_BATCH = 64


def _binding(session, target):
    return {"session": session.id, "workspace": session.workspace_id, "target": target.target_id,
            "type": target.project_type, "allowed": list(target.allowed_paths), "denied": list(target.denied_paths)}


def _control(root):
    directory = assert_canonical_directory(root / ".git")
    assert_canonical_directory(directory / "objects")
    if (any((directory / name).exists() for name in ("commondir", "objects/info/alternates"))
            or Path(run_git(root, "rev-parse", "--show-toplevel").decode().strip()) != root):
        raise ValueError("Independent Git directory required")
    return directory


def metadata(session, target):
    root = assert_canonical_directory(Path(session.worktree_path))
    marker = _control(root) / MARKER
    info = marker.lstat()
    if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size > 65536
            or getattr(info, "st_file_attributes", 0) & 0x400):
        raise ValueError("Invalid project registration")
    value = json.loads(marker.read_text(encoding="utf-8"))
    if (not isinstance(value, dict) or value.get("binding") != _binding(session, target)
            or not all(isinstance(value.get(k), str) and OBJECT_ID.fullmatch(value[k]) for k in ("base", "source"))):
        raise ValueError("Project registration changed")
    return value


def project_target(db, session):
    if db is None or session.session_type != "project":
        raise ValueError("Managed project required")
    try:
        root = Path(session.worktree_path)
        if (any(str(UUID(x)) != x for x in (session.workspace_id, session.id))
                or root.parts[-3:] != (".worktrees", session.workspace_id, session.id)):
            raise ValueError("Invalid project path")
        row = get_external_project_target(db, session.workspace_id, PREFIX + session.id)
        if not row or Path(row.root_path) != root:
            raise ValueError("Project target unavailable")
        target = external_target_to_project(row)
        ids = (session.active_frontend_target_id, session.active_backend_target_id)
        if ids != (target.target_id if target.type == "frontend" else None,
                   target.target_id if target.type == "backend" else None):
            raise ValueError("Project target changed")
        metadata(session, target)
        return target
    except (OSError, subprocess.SubprocessError) as exc:
        raise ValueError("Project unavailable") from exc


def _chunks(items):
    iterator = iter(items)
    while chunk := list(islice(iterator, 128)):
        yield chunk


def _candidates(source, target, head):
    from app.session_files import _target

    # With -l Git opens every object, including denied paths, just to list
    # lengths. Filter the tree first and budget only the authorized blobs.
    raw = run_git(source, "ls-tree", "-rz", "--full-tree", head)
    if not raw.endswith(b"\0"):
        raise ValueError("Missing or incomplete tree")
    for entry in raw.split(b"\0")[:-1]:
        meta, name = entry.split(b"\t", 1)
        mode, kind, oid = meta.decode().split()
        if kind != "blob" or mode not in ("100644", "100755"):
            continue
        if not OBJECT_ID.fullmatch(oid):
            raise ValueError("Invalid object name")
        try:
            path = name.decode()
            _target(path, target)
        except ValueError:
            continue
        yield path, mode, oid


def _blobs(source, sizes):
    from app.session_files import _check_text

    for ids in _chunks(sizes):
        data = run_git(source, "cat-file", "--batch", data=("\n".join(ids) + "\n").encode())
        offset = 0
        for oid in ids:
            header = f"{oid} blob {sizes[oid]}\n".encode()
            if not data.startswith(header, offset):
                raise ValueError("Invalid Git object")
            offset += len(header)
            content = data[offset:offset + sizes[oid]]
            offset += sizes[oid] + 1
            if len(content) != sizes[oid] or data[offset - 1:offset] != b"\n":
                raise ValueError("Incomplete Git object")
            try:
                _check_text(content)
            except ValueError:
                continue
            yield oid, content
        if offset != len(data):
            raise ValueError("Unexpected Git output")


def _snapshot(source, target, head):
    entries, sizes, names = {}, {}, set()
    size = 0
    for chunk in _chunks(_candidates(source, target, head)):
        ids = list(dict.fromkeys(oid for _, _, oid in chunk if oid not in sizes))
        if ids:
            lines = run_git(source, "cat-file", "--batch-check", data=("\n".join(ids) + "\n").encode())
            for oid, line in zip(ids, lines.decode().splitlines(), strict=True):
                actual, kind, length = line.split()
                if actual != oid or kind != "blob" or not length.isdecimal():
                    raise ValueError("Unexpected Git object")
                sizes[oid] = int(length)
        for path, mode, oid in chunk:
            if sizes[oid] > MAX_FILE_BYTES:
                continue
            # Count every path even if multiple files have identical bytes.
            size += sizes[oid]
            if len(entries) >= PROJECT_MAX_FILES or size > PROJECT_MAX_BYTES or path.casefold() in names:
                raise ValueError("Project scope too large or ambiguous")
            names.add(path.casefold())
            entries[path] = (mode, oid)
    blobs = dict(_blobs(source, {oid: sizes[oid] for _, oid in entries.values()}))
    files = {p: (mode, blobs[oid]) for p, (mode, oid) in entries.items() if oid in blobs}
    if not files:
        raise ValueError("No approved text files")
    return files


def _index_files(git, files):
    # Creating 1,000+ new loose objects can exceed the per-command wall clock
    # on Windows. Keep each command bounded without relaxing the Git timeout.
    names = list(files)
    for start in range(0, len(names), INDEX_BATCH):
        chunk = names[start:start + INDEX_BATCH]
        git("update-index", "--add", "-z", "--stdin", data=b"".join(p.encode() + b"\0" for p in chunk))
        executable = [p for p in chunk if files[p][0] == "100755"]
        if executable:
            git("update-index", "--chmod=+x", "-z", "--stdin",
                data=b"".join(p.encode() + b"\0" for p in executable))


def create_project(db, service, workspace, target_id):
    from app.session_git import _commands

    source = get_external_project_target(db, workspace.id, target_id)
    if not source or target_id.startswith(PREFIX) or str(UUID(workspace.id)) != workspace.id:
        raise ValueError("Invalid source")
    target = external_target_to_project(source)
    if target.type not in ("frontend", "backend"):
        raise ValueError("Unsupported target")
    origin = assert_canonical_directory(Path(source.root_path))
    if (_validate_root_path(source.root_path) != origin or (_control(origin) / MARKER).exists()
            or origin.is_relative_to(service.worktrees_root)):
        raise ValueError("Invalid project source")
    head = run_git(origin, "rev-parse", "--verify", "HEAD^{commit}").decode().strip()
    if not OBJECT_ID.fullmatch(head):
        raise ValueError("Invalid starting point")
    files = _snapshot(origin, target, head)
    sid = new_id()
    root = service.session_path(workspace.id, sid)
    if root.is_relative_to(origin) or root.parts[-3:] != (".worktrees", workspace.id, sid):
        raise ValueError("Invalid destination")
    for directory in (root.parent.parent, root.parent):
        assert_canonical_directory(directory, must_exist=False).mkdir(exist_ok=True)
    create_private_directory(root)
    assert_canonical_directory(root)
    row = ExternalProjectTarget(workspace_id=workspace.id, target_id=PREFIX + sid, name=source.name,
        root_path=str(root), project_type=source.project_type, allowed_paths_json=source.allowed_paths_json,
        denied_paths_json=source.denied_paths_json, detected_framework=source.detected_framework)
    session = Session(id=sid, workspace_id=workspace.id, title=source.name, session_type="project",
        bound_branch=f"codex/session-{sid}/main", worktree_path=str(root), last_message_at=utc_now(),
        active_frontend_target_id=row.target_id if target.type == "frontend" else None,
        active_backend_target_id=row.target_id if target.type == "backend" else None)
    run_git(root, "init", "--template=", "--initial-branch=" + session.bound_branch)
    git = _commands(root)
    git("config", "--local", "core.longpaths", "true")
    git("config", "--local", "core.autocrlf", "false")
    for path, (_, content) in files.items():
        destination = root / path
        destination.parent.mkdir(parents=True, exist_ok=True)
        assert_canonical_directory(destination.parent)
        with destination.open("xb") as stream:
            stream.write(content)
    _index_files(git, files)
    tree = git("write-tree").decode().strip()
    base = git("-c", "user.name=AgentHub", "-c", "user.email=project@agenthub.local",
               "commit-tree", tree, "-m", "项目初始快照").decode().strip()
    git("update-ref", "refs/heads/" + session.bound_branch, base)
    with (root / ".git" / MARKER).open("x", encoding="utf-8") as marker:
        json.dump({"binding": _binding(session, external_target_to_project(row)), "source": head, "base": base}, marker)
    db.add_all([row, session])
    db.flush()
    project_target(db, session)
    return session


def export_patch(db, session, service, expected):
    from app.session_files import _check_text, _target
    from app.session_git import MAX_CHANGES, _blob, _commands, _entries
    from app.session_repository import managed_head

    target = project_target(db, session)
    root, head, _ = managed_head(session, service)
    base = metadata(session, target)["base"]
    if head != expected or base == head:
        raise ValueError("No matching commits")
    git = _commands(root)
    git("merge-base", "--is-ancestor", base, head)
    paths = git("diff-tree", "-r", "-z", "--name-only", "--no-renames", "--no-commit-id",
                base, head, "--").decode().split("\0")[:-1]
    if not 0 < len(paths) <= MAX_CHANGES:
        raise ValueError("Invalid patch size")
    for path in paths:
        _target(path, target)
    size = 0
    for ref in (base, head):
        for entry in _entries(git("ls-tree", "-z", ref, "--", *paths)).values():
            blob = _blob(git, entry)
            _check_text(blob)
            size += len(blob)
            if size > MAX_TOTAL_BYTES:
                raise ValueError("Patch too large")
    patch = git("diff", "--no-ext-diff", "--no-textconv", "--no-renames", "--no-color",
                "--src-prefix=a/", "--dst-prefix=b/", base, head, "--")
    if not patch or len(patch) > MAX_PATCH_BYTES:
        raise ValueError("Invalid patch")
    return patch
