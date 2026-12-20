"""Seal explicitly reviewed working bytes in the private managed project only.

No index, checkout or Session ref is changed. Only the isolated worker branches
point at the snapshot. Its parent, approved inventory and exact contents are
checked against the Session again before dispatch and delivery.
"""
from pathlib import Path

from app.agent_creation import _digest
from app.managed_projects import _snapshot, metadata
from app.session_files import _check_text, _ignored, MAX_BYTES
from app.session_git import _commands, _entries
from app.session_repository import OBJECT_ID
from app.user_edit_files import UserEditFiles
from app.user_patch import FileChange, render_text_patch


def identity(session, target, head, branch, working=None):
    stat = Path(session.worktree_path).stat()
    parts = [metadata(session, target), head, branch, stat.st_dev, stat.st_ino]
    return _digest(parts + ([working] if working else []))


def _read(root, target, head):
    git = _commands(root)
    if not OBJECT_ID.fullmatch(head) or git("rev-parse", "HEAD").decode().strip() != head:
        raise ValueError("Project base changed")
    status = git("status", "--porcelain=v1", "-z", "--ignored", "--untracked-files=all").decode().split("\0")[:-1]
    if (not status or len(status) > 16 or any(not entry.startswith(" M ") for entry in status)
            or git("diff", "--summary", head, "--")):
        raise ValueError("Only unstaged modifications of tracked files are supported")
    names = sorted(entry[3:] for entry in status)
    index = git("ls-files", "-v", "-z").decode().split("\0")[:-1]
    snapshot = _snapshot(root, target, head)
    if (any(not entry.startswith("H ") for entry in index)
            or sorted(entry[2:] for entry in index) != sorted(snapshot)
            or set(_entries(git("ls-tree", "-rz", head))) != set(snapshot)
            or _ignored(root, snapshot)):
        raise ValueError("Hidden, ignored or unapproved files")
    changes = []
    size = 0
    with UserEditFiles(root) as files:
        for name, (mode, before) in sorted(snapshot.items()):
            actual = files.read(name)
            if actual is None or not target.permits_path(name):
                raise ValueError("Missing or forbidden file")
            size += len(actual)
            if size > MAX_BYTES:
                raise ValueError("Snapshot exceeds project size")
            if actual != before:
                _check_text(actual)
                changes.append(FileChange(name, before, actual))
                snapshot[name] = (mode, actual)
    if names != [item.path for item in changes]:
        raise ValueError("Unreported changes")
    proof = dict(head=head, paths=names, digest=_digest([item.metadata() for item in changes]))
    return proof, snapshot, tuple(changes)


def preview(root, target, head):
    proof, snapshot, changes = _read(root, target, head)
    return proof, list(snapshot), render_text_patch(changes)


def _tree(git, source, changes):
    # Build from approved blobs alone. In particular, never stage or copy a user index.
    entries = _entries(git("ls-tree", "-rz", source))
    for change in changes:
        mode, _ = entries[change.path]
        oid = git("hash-object", "-w", "--stdin", "--no-filters", data=change.after).decode().strip()
        entries[change.path] = (mode, oid)
    tree = {}
    for path, blob in entries.items():
        *dirs, name = path.split("/")
        node = tree
        for part in dirs:
            node = node.setdefault(part, {})
        node[name] = blob

    def write(node):
        records = []
        for name, child in node.items():
            if isinstance(child, dict):
                descriptor = "040000 tree " + write(child)
            else:
                mode, oid = child
                descriptor = mode + " blob " + oid
            records.append(f"{descriptor}\t{name}\0".encode())
        return git("mktree", "-z", data=b"".join(records)).decode().strip()

    return write(tree)


def freeze(session, target, approved):
    root = Path(session.worktree_path)
    metadata(session, target)  # independently registered database-owned project only
    proof, snapshot, changes = _read(root, target, approved["head"])
    if proof != approved:
        raise ValueError("Working files changed during admission")
    git = _commands(root)
    tree = _tree(git, approved["head"], changes)
    if _snapshot(root, target, tree) != snapshot:
        raise ValueError("Working files differ from sealed tree")
    return git("-c", "user.name=AgentHub", "-c", "user.email=project@agenthub.local",
               "commit-tree", tree, "-p", approved["head"], "-m", "协作起点快照").decode().strip()


def verified_files(root, target, base, approved):
    proof, snapshot, _ = _read(root, target, approved["head"])
    git = _commands(root)
    if (proof != approved or not OBJECT_ID.fullmatch(base)
            or git("rev-list", "--parents", "-1", base).decode().split() != [base, approved["head"]]
            or git("ls-tree", "-rz", "--name-only", base).decode().split("\0")[:-1] != list(snapshot)
            or _snapshot(root, target, base) != snapshot):
        raise ValueError("The isolated baseline no longer matches the reviewed files")
    return list(snapshot)
