"""Local download of selected committed demo files, never an archive of the disk."""

from io import BytesIO
import json
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

from app.models import Session
from app.session_repository import OBJECT_ID, managed_head, run_git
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


def _head(session: Session, service: WorktreeService) -> tuple[Path, str]:
    root, head, _ = managed_head(session, service)
    return root, head


def source_archive(session: Session, service: WorktreeService, target_id: str) -> tuple[str, bytes]:
    root, head = _head(session, service)
    prefix = get_target(target_id).root + "/"
    paths = {prefix + name: name for name in DEMO_FILES[target_id]}
    ignored = set(run_git(root, "check-ignore", "--no-index", "--", *paths,
                            ignore_check=True).decode().splitlines())
    tree = run_git(service.repo_root, "ls-tree", "-lz", head, "--", *paths)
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
        blob = run_git(service.repo_root, "cat-file", "blob", oid)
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
