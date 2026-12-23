"""Private, newly created CLI fixtures. No changes to existing worktrees or ACLs."""

from pathlib import Path
from uuid import uuid4

from app.managed_directory import create_private_directory


def cli_sample_root(parent: Path) -> Path:
    # A Windows temp tree may grant OWNER RIGHTS without naming the user.
    # Give the checkout and its sibling execution directories the same private parent.
    root = parent / ("w" + uuid4().hex[:12])
    create_private_directory(root)
    return root


def use_file_only_probe(monkeypatch) -> None:
    # Each real process counts. Do not spend an approved launch on --version.
    monkeypatch.setattr(
        "app.provider_gateway._run_version_probe",
        lambda executable, adapter: (Path(executable).is_file(), {"probe": "file-only"}),
    )
