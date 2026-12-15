"""Git command environment and ownership checks shared by local Session tools."""

from pathlib import Path
import re
import subprocess
from uuid import UUID

from app.container_exports import assert_canonical_directory
from app.models import Session
from app.process_environment import project_process_env
from app.worktrees import WorktreeService

OBJECT_ID = re.compile(r"(?:[0-9a-f]{40}|[0-9a-f]{64})")


def run_git(root: Path, *args: str, ignore_check: bool = False, data: bytes | None = None) -> bytes:
    result = subprocess.run(
        ["git", "--no-replace-objects", "-c", "core.hooksPath=", "-c", "core.fsmonitor=false",
         "-C", str(root), *args],
        env={**project_process_env(), "GIT_NO_LAZY_FETCH": "1", "GIT_TERMINAL_PROMPT": "0", "GIT_OPTIONAL_LOCKS": "0"},
        capture_output=True, input=data, stdin=subprocess.DEVNULL if data is None else None, timeout=5,
    )
    if result.returncode != 0 and not (ignore_check and result.returncode == 1):
        raise ValueError("Session Git command failed.")
    return result.stdout


def _common_dir(root: Path) -> Path:
    raw = run_git(root, "rev-parse", "--path-format=absolute", "--git-common-dir")
    return assert_canonical_directory(Path(raw.decode().strip()))


BRANCH_NAME = re.compile(r"[a-z][a-z0-9_-]{0,39}")


def branch_prefix(session: Session) -> str:
    return f"codex/session-{session.id}/"


def managed_head(session: Session, service: WorktreeService) -> tuple[Path, str, str | None]:
    if any(str(UUID(value)) != value for value in (session.id, session.workspace_id)):
        raise ValueError("Invalid session binding.")
    root = service.session_path(session.workspace_id, session.id)
    if Path(session.worktree_path) != root:
        raise ValueError("Session path changed.")
    assert_canonical_directory(root)
    if session.session_type == "project":
        from sqlalchemy.orm import object_session
        from app.managed_projects import project_target

        project_target(object_session(session), session)
        head = run_git(root, "rev-parse", "--verify", "HEAD^{commit}").decode().strip()
        prefix = "refs/heads/" + branch_prefix(session)
        ref = run_git(root, "symbolic-ref", "HEAD").decode().strip()
        if (not OBJECT_ID.fullmatch(head) or not ref.startswith(prefix)
                or not BRANCH_NAME.fullmatch(ref[len(prefix):]) or _common_dir(root) != root / ".git"):
            raise ValueError("Unrecognized project branch")
        return root, head, ref[len(prefix):]
    # Obtain the HEAD from the server's registration, not a client-selected ref.
    listing = run_git(service.repo_root, "worktree", "list", "--porcelain", "-z")
    for record in listing.split(b"\0\0"):
        fields = record.split(b"\0")
        if (len(fields) < 3 or not fields[0].startswith(b"worktree ") or
                Path(fields[0][9:].decode()) != root):
            continue
        head = fields[1].removeprefix(b"HEAD ").decode("ascii")
        if (not OBJECT_ID.fullmatch(head)
                or run_git(root, "rev-parse", "HEAD").strip().decode() != head
                or Path(run_git(root, "rev-parse", "--show-toplevel").decode().strip()) != root
                or _common_dir(root) != _common_dir(service.repo_root)):
            break
        prefix = "refs/heads/" + branch_prefix(session)
        ref = run_git(root, "rev-parse", "--symbolic-full-name", "HEAD").decode().strip()
        if ref == "HEAD" and b"detached" in fields:
            return root, head, None
        if (ref.startswith(prefix) and BRANCH_NAME.fullmatch(ref[len(prefix):])
                and ("branch " + ref).encode() in fields):
            return root, head, ref[len(prefix):]
        break
    raise ValueError("Session worktree unavailable.")
