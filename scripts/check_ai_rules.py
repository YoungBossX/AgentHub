"""Offline checks for tracked assistant instructions and repository changes."""

import argparse
from collections import Counter
import json
import os
from pathlib import Path, PurePosixPath
import posixpath
import re
import subprocess

ROOT = Path(__file__).resolve().parents[1]
BRIDGE = "apps/web/CLAUDE.md"
REQUIRED = {"AGENTS.md", "apps/web/AGENTS.md", BRIDGE}
DEVELOPER_GUIDES = {"AGENTS.md", "CONTRIBUTING.md"}
DOCUMENTS = {".md", ".mdx", ".mdc", ".rst", ".txt"}
ENV_TEMPLATES = {".env.example", ".env.local.example"}
PRIVATE_DIRS = {"secrets", "node_modules", ".venv", ".pytest_cache", "__pycache__", ".next", ".worktrees"}
PRIVATE_SUFFIXES = (".pyc", ".pyo", ".tsbuildinfo", ".key", ".p12", ".pfx", ".pem")
DATABASE = re.compile(r"\.(?:db|sqlite3?)(?:-wal|-shm|-journal)?$")
KEY = re.compile(r"(?:^|_)(?:TOKEN|(?:API|PRIVATE|SECRET|ACCESS)_KEY|SECRET|PASSWORD|CREDENTIALS?|AUTHORIZATION)$", re.I)
SOURCE = {".py", ".pyi", ".sh", ".ps1", ".cmd", ".bat", ".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs",
          ".mts", ".cts", ".sql", ".css", ".go", ".rs", ".java", ".cpp", ".c", ".h"}
SCRIPT = re.compile(r"\bpnpm\s+(?:run\s+)?([a-zA-Z0-9][\w:-]*)")
LINK = re.compile(r"\]\(([^()\s]+)\)")


def is_instruction(name: str) -> bool:
    path = PurePosixPath(name.casefold())
    return (path.name in {"agents.md", "agents.override.md", "claude.md", "claude.local.md", "gemini.md", "skill.md",
                          "copilot-instructions.md", ".cursorrules", ".clinerules", ".windsurfrules"}
            or path.name.endswith((".instructions.md", ".prompt.md", ".agent.md", ".mdc"))
            or path.suffix == ".md" and (
                path.parts[:2] in {(".github", "agents"), (".github", "prompts"), (".github", "instructions")}
                or any(folder in path.parts for folder in (
                    ".agents", ".claude", ".codex", ".windsurf", ".cursor", ".clinerules", ".roo",
                ))
            ))


def is_task_plan(name: str) -> bool:
    """Count scoped instructions separately. Historical commands are not current scripts."""
    path = PurePosixPath(name.casefold())
    return (
        path.parts[:3] == ("docs", "superpowers", "plans") and path.suffix == ".md"
        or path.parts[:2] == ("openspec", "changes") and path.name in {"plan.md", "implementation-plan.md"}
    )


def is_private(name: str) -> bool:
    parts = name.casefold().split("/")
    return (not PRIVATE_DIRS.isdisjoint(parts)
            or any(p.startswith(".env") for p in parts[:-1])
            or parts[-1].startswith(".env") and parts[-1] not in ENV_TEMPLATES
            or parts[-1].endswith(PRIVATE_SUFFIXES) or DATABASE.search(parts[-1]) is not None)


def engineering(name: str) -> bool:
    suffix = PurePosixPath(name).suffix.casefold()
    if suffix in DOCUMENTS:
        return False
    return (suffix in SOURCE or name.startswith(("apps/", "scripts/", ".github/", "containers/", "examples/", "patches/"))
            or name in {"package.json", "pnpm-lock.yaml", "pnpm-workspace.yaml", "tsconfig.base.json",
                        ".gitignore", ".env.example"})


def violations(files, read, changed):
    """Inspect filenames first. Never read private files or echo file contents."""
    errors = []
    if not REQUIRED <= files:
        errors.append("missing assistant entry point")
    if changed and any(map(engineering, changed)) and (
        "docs/change-log.md" not in files or "docs/change-log.md" not in changed
    ):
        errors.append("engineering changes require docs/change-log.md")
    scripts = json.loads(read("package.json"))["scripts"]
    for name in sorted(files):
        if is_private(name):
            errors.append("private or generated file tracked")
            continue
        if PurePosixPath(name.casefold()).name in ENV_TEMPLATES:
            for line in read(name).splitlines():
                key, _, value = line.lstrip(" \t#").removeprefix("export ").partition("=")
                if KEY.search(key.strip()) and value.strip() not in {"", "''", '""'}:
                    errors.append("credential in environment example must be empty")
        if not is_instruction(name) and name not in DEVELOPER_GUIDES:
            continue
        text = read(name).strip()
        if not text:
            errors.append("empty assistant instruction")
        if name == BRIDGE and text != "@AGENTS.md":
            errors.append("web bridge must point to its sibling AGENTS.md")
        if name in DEVELOPER_GUIDES and set(SCRIPT.findall(text)) - scripts.keys():
            errors.append("developer guide references an unknown project script")
        for link in LINK.findall(text):
            if link.startswith(("#", "https://")):
                continue
            target = posixpath.normpath(posixpath.join(posixpath.dirname(name), link.split("#")[0]))
            if target not in files and not any(path.startswith(target + "/") for path in files):
                errors.append("assistant guide has a missing or outside link")
    return errors


def check(root: Path, changed=None, *, staged=False):
    def git(*args):
        return subprocess.check_output(["git", *args], cwd=root)

    index = {}
    for row in git("ls-files", "--stage", "-z").split(b"\0"):
        if row:
            meta, path = row.split(b"\t", 1)
            mode, oid, stage = meta.split()
            if stage != b"0":
                raise ValueError("Resolve unmerged files before checking instructions")
            index[os.fsdecode(path)] = (mode, oid.decode("ascii"))

    def read(name):
        mode, oid = index[name]
        if mode not in {b"100644", b"100755"}:
            raise ValueError("Expected regular file for assistant rules")
        if staged:
            data = git("cat-file", "blob", oid)
        else:
            path = root / name
            if path.resolve() != path or not path.is_file():
                raise ValueError("Missing or linked assistant rule input")
            data = path.read_bytes()
        return data.decode("utf-8-sig")

    if staged:
        names = git("diff", "--cached", "--no-renames", "--name-only", "-z", "--")
        changed = [os.fsdecode(p) for p in names.split(b"\0") if p]
    errors = violations(set(index), read, changed)
    if errors:
        raise ValueError(" | ".join(f"{error} ({count})" for error, count in Counter(errors).items()))
    counts = Counter()
    for name in index:
        if is_instruction(name):
            counts["instructions"] += 1
        elif is_task_plan(name):
            counts["task_plans"] += 1
        elif PurePosixPath(name).suffix.casefold() in DOCUMENTS:
            counts[name.split("/")[0] if name.startswith(("docs/", "openspec/")) else "other"] += 1
    print("AI rule inventory", dict(sorted(counts.items())))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--staged", action="store_true", help="Read index blobs and enforce the staged change log")
    check(ROOT, staged=parser.parse_args().staged)
