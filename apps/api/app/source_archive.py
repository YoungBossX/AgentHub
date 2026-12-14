"""Local download of selected committed demo files, never an archive of the disk."""

from io import BytesIO
import json
from pathlib import Path
import re
import subprocess
from uuid import UUID
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

from app.container_exports import assert_canonical_directory
from app.models import Session
from app.process_environment import project_process_env
from app.target_registry import DEMO_BACKEND_TARGET_ID, DEMO_FRONTEND_TARGET_ID, get_target
from app.worktrees import WorktreeService

# A positive list is intentional: no arbitrary, new or credential-shaped paths.
DEMO_FILES = {
    DEMO_FRONTEND_TARGET_ID: (
        "README.md", "index.html", "package.json", "src/App.tsx", "src/main.tsx",
        "src/styles.css", "tsconfig.app.json", "tsconfig.json", "vite.config.ts",
    ),
    DEMO_BACKEND_TARGET_ID: ("README.md", "app/__init__.py", "app/main.py", "tests/test_contacts.py"),
}
MAX_FILE = 1024 * 1024
MAX_TOTAL = 4 * MAX_FILE
OBJECT_ID = re.compile(r"(?:[0-9a-f]{40}|[0-9a-f]{64})")


def _read_git(root: Path, *args: str, ignore_check: bool = False) -> bytes:
    result = subprocess.run(
        ["git", "--no-replace-objects", "-c", "core.hooksPath=", "-c", "core.fsmonitor=false",
         "-C", str(root), *args],
        env={**project_process_env(), "GIT_NO_LAZY_FETCH": "1", "GIT_TERMINAL_PROMPT": "0"},
        capture_output=True, stdin=subprocess.DEVNULL, timeout=5,
    )
    if result.returncode != 0 and not (ignore_check and result.returncode == 1):
        raise ValueError("Source archive Git check failed.")
    return result.stdout


def _common_dir(root: Path) -> Path:
    raw = _read_git(root, "rev-parse", "--path-format=absolute", "--git-common-dir")
    return assert_canonical_directory(Path(raw.decode().strip()))


def _head(session: Session, service: WorktreeService) -> tuple[Path, str]:
    if any(str(UUID(value)) != value for value in (session.id, session.workspace_id)):
        raise ValueError("Invalid session binding.")
    root = service.session_path(session.workspace_id, session.id)
    if Path(session.worktree_path) != root:
        raise ValueError("Session path changed.")
    assert_canonical_directory(root)
    # Obtain the HEAD from the server's registration, not a client-selected ref.
    listing = _read_git(service.repo_root, "worktree", "list", "--porcelain", "-z")
    for record in listing.split(b"\0\0"):
        fields = record.split(b"\0")
        if (len(fields) < 3 or not fields[0].startswith(b"worktree ") or
                Path(fields[0][9:].decode()) != root or b"detached" not in fields):
            continue
        head = fields[1].removeprefix(b"HEAD ").decode("ascii")
        if (not OBJECT_ID.fullmatch(head)
                or _read_git(root, "rev-parse", "HEAD").strip().decode() != head
                or Path(_read_git(root, "rev-parse", "--show-toplevel").decode().strip()) != root
                or _common_dir(root) != _common_dir(service.repo_root)):
            break
        return root, head
    raise ValueError("Session worktree unavailable.")


def source_archive(session: Session, service: WorktreeService, target_id: str) -> tuple[str, bytes]:
    root, head = _head(session, service)
    prefix = get_target(target_id).root + "/"
    paths = {prefix + name: name for name in DEMO_FILES[target_id]}
    ignored = set(_read_git(root, "check-ignore", "--no-index", "--", *paths,
                            ignore_check=True).decode().splitlines())
    tree = _read_git(service.repo_root, "ls-tree", "-lz", head, "--", *paths)
    sources = {}
    total = 0
    for line in tree.split(b"\0"):
        if not line:
            continue
        info, raw_path = line.split(b"\t", 1)
        path = raw_path.decode()
        mode, kind, oid, size = info.decode("ascii").split()
        if path not in paths or path in ignored or mode not in ("100644", "100755") or kind != "blob":
            continue
        total += int(size)
        if int(size) > MAX_FILE or total > MAX_TOTAL or not OBJECT_ID.fullmatch(oid):
            raise ValueError("Source archive limit exceeded.")
        blob = _read_git(service.repo_root, "cat-file", "blob", oid)
        if len(blob) != int(size) or b"\0" in blob:
            raise ValueError("Invalid source file.")
        blob.decode("utf-8")
        sources[paths[path]] = blob
    if not sources or _head(session, service) != (root, head):
        raise ValueError("Source unavailable or changed.")
    manifest = {"commit": head, "target": target_id, "files": sorted(sources),
                "scope": "committed-demo-template-only"}
    sources["AGENTHUB-SNAPSHOT.json"] = json.dumps(manifest, indent=2).encode()
    output = BytesIO()
    with ZipFile(output, "w") as archive:
        for name, data in sorted(sources.items()):
            entry = ZipInfo(name)
            entry.create_system = 3
            entry.external_attr = 0o100644 << 16
            archive.writestr(entry, data, compress_type=ZIP_DEFLATED)
    return head, output.getvalue()
