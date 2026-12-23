"""Select CI from committed paths and package the exact public homepage."""

from html.parser import HTMLParser
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys

import check_ai_rules

ROOT = Path(__file__).resolve().parents[1]
PUBLIC = frozenset({
    "index.html", "docs/images/showcase/brand-icon.png",
    *(f"assets/showcase/{name}.png" for name in ("desk", "assistants", "integrated", "pair", "stale", "receipt")),
    *(f"assets/showcase/{name}.svg" for name in ("arch", "seq", "branches")),
})
DELIVERY = {".github/workflows/ci.yml", ".github/workflows/pages.yml", "scripts/ci_delivery.py"}


def is_document(name):
    if name in {"README.md", "CONTRIBUTING.md"}:
        return True
    return (name.startswith("docs/") and not name.casefold().startswith(("docs/evidence/", "docs/superpowers/"))
            and not check_ai_rules.is_instruction(name)
            and re.fullmatch(r"docs/[\w./ -]+\.md", name) is not None)


def classify(paths, event, branch, manual_publish=False):
    if event == "workflow_dispatch":
        return "full", branch == "V1" and manual_publish
    publish = branch == "V1" and event == "push"
    if paths is None:
        # The previous commit may never have finished CI or published its page.
        return "full", publish
    names = set(paths)
    mode = "full"
    if names and names <= PUBLIC:
        mode = "site"
    elif names and all(map(is_document, names)):
        mode = "site" if "README.md" in names else "docs"
    return mode, publish and bool(names & (PUBLIC | DELIVERY))


def changes(base, head):
    """Include both names of a move. Do not rely on the event's truncated file list."""
    if not re.fullmatch("[0-9a-f]{40}", base) or base == "0" * 40:
        return None
    if subprocess.run(["git", "cat-file", "-e", base + "^{commit}"], cwd=ROOT, stderr=subprocess.DEVNULL).returncode:
        return None
    cmd = ["git", "diff", "--no-renames", "--no-ext-diff"]
    subprocess.run([*cmd, "--check", base, head, "--"], cwd=ROOT, check=True, stdout=subprocess.DEVNULL)
    data = subprocess.check_output([*cmd, "--name-only", "-z", base, head, "--"], cwd=ROOT)
    return [os.fsdecode(p) for p in data.split(b"\0") if p]


class Assets(HTMLParser):
    def __init__(self):
        super().__init__()
        self.paths = set()

    def handle_starttag(self, tag, attrs):
        for key, value in attrs:
            if key in {"src", "href", "poster", "srcset"} and value and not value.startswith(("#", "https://")):
                self.paths.add(value)


def package(root, target=None):
    for name in PUBLIC:
        file = root / name
        if not file.is_file() or any(p.is_symlink() for p in (file, *file.parents) if p.is_relative_to(root)):
            raise ValueError(f"Missing or linked public file: {name}")
    assets = Assets()
    assets.feed((root / "index.html").read_text(encoding="utf8"))
    assets.close()
    if assets.paths != PUBLIC - {"index.html"}:
        raise ValueError("Homepage references differ from approved public assets")
    if target is not None:
        target.mkdir()
        for name in PUBLIC:
            (target / name).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(root / name, target / name)


def plan(env):
    head = env["GITHUB_SHA"]
    if subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip() != head:
        raise ValueError("Checkout differs from the requested commit")
    event = env["GITHUB_EVENT_NAME"]
    base = env.get("BASE_SHA", "")
    paths = changes(base, head)
    check_ai_rules.check(ROOT, paths)
    if event == "push" and base != env.get("GREEN_SHA"):
        paths = None
    mode, publish = classify(paths, event, env["GITHUB_REF_NAME"], env.get("PUBLISH_PAGES") == "true")
    package(ROOT)
    with open(env["GITHUB_OUTPUT"], "a", encoding="utf8") as out:
        print(f"mode={mode}\npublish={str(publish).lower()}", file=out)
    count = "unknown" if paths is None else len(paths)
    message = f"CI: {mode} · changed files: {count} · Pages requested: {publish}"
    print(message)
    with open(env["GITHUB_STEP_SUMMARY"], "a", encoding="utf8") as out:
        print(message, file=out)


if __name__ == "__main__":
    if sys.argv[1:] == ["plan"]:
        plan(os.environ)
    elif sys.argv[1:] == ["pack"]:
        package(ROOT, Path(os.environ["RUNNER_TEMP"]) / "agenthub-pages")
    else:
        raise SystemExit("Use plan or pack")
