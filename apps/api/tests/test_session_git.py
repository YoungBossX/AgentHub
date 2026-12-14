from pathlib import Path
import subprocess

from test_sessions import client, run_git, temp_repo
from test_source_archive import create
from app.dependencies import get_db
from app.main import app
from app.models import Session, TargetLock

FILE = "apps/demo/src/App.tsx"


def setup(client, repo):
    (repo / FILE).parent.mkdir()
    (repo / FILE).write_bytes(b"original\n")
    run_git(repo, "add", FILE)
    run_git(repo, "commit", "-m", "initial component")
    archive, root = create(client)
    return archive.replace("source-archive", "git"), root


def git(root, *args):
    return subprocess.check_output(["git", "-C", str(root), *args]).decode().strip()


def state(client, url):
    response = client.get(url)
    assert response.status_code == 200, response.text
    assert response.headers["cache-control"] == "no-store"
    return response.json()


def act(client, url, action, value, revision=None, code=200, confirm=True):
    response = client.post(url, json={"action": action, "value": value, "confirm": confirm,
                                     "revision": revision or state(client, url)["revision"]})
    assert response.status_code == code, response.text
    return response.json()


def test_selected_version_commit_history_and_archive(client, temp_repo):
    url, root = setup(client, temp_repo)
    initial = state(client, url)
    assert initial["branch"] is None and not initial["files"]
    (root / FILE).write_bytes(b"first\n")
    assert "+first" in state(client, url)["files"][0]["workingDiff"]
    act(client, url, "stage", FILE)
    act(client, url, "commit", "detached", code=409)
    act(client, url, "create", "feature")
    (root / FILE).write_bytes(b"second\n")
    file = state(client, url)["files"][0]
    assert "+first" in file["stagedDiff"] and "+second" in file["workingDiff"]
    act(client, url, "commit", "save component", confirm=False, code=409)
    act(client, url, "commit", "save component")
    saved = state(client, url)
    assert saved["branch"] == "feature"
    assert saved["history"][0]["subject"] == "save component"
    assert saved["history"][0]["parents"] == [initial["head"]]
    assert saved["head"] == git(root, "rev-parse", "HEAD") != git(temp_repo, "rev-parse", "HEAD")
    assert git(root, "show", "HEAD:" + FILE) == "first"
    assert (root / FILE).read_bytes() == b"second\n"
    assert client.post(url.replace("/git", "/source-archive/demo-frontend")).status_code == 200
    assert git(temp_repo, "branch", "--show-current") == "main"


def test_session_branches_and_clean_switch(client, temp_repo):
    url, root = setup(client, temp_repo)
    act(client, url, "create", "base")
    act(client, url, "create", "feature")
    path = "apps/demo/src/新增.ts"
    (root / path).write_bytes(b"new\n")
    act(client, url, "switch", "base", code=409)
    act(client, url, "stage", path)
    act(client, url, "unstage", path)
    assert (root / path).read_bytes() == b"new\n" and not git(root, "diff", "--cached")
    act(client, url, "stage", path)
    act(client, url, "commit", "new file")
    act(client, url, "switch", "base")
    assert not (root / path).exists()
    act(client, url, "switch", "feature")
    assert (root / path).read_text() == "new\n"
    other, _ = create(client)
    act(client, other.replace("source-archive", "git"), "switch", "feature", code=409)
    assert git(root, "branch", "--show-current") == "codex/session-" + url.split("/")[2] + "/feature"


def test_stale_protected_hidden_and_uncontrolled_requests(client, temp_repo):
    url, root = setup(client, temp_repo)
    act(client, url, "create", "test")
    (root / FILE).write_bytes(b"first\n")
    revision = state(client, url)["revision"]
    (root / FILE).write_bytes(b"different\n")
    act(client, url, "stage", FILE, revision, 409)
    assert not git(root, "diff", "--cached")
    act(client, url, "stage", FILE)
    for path in ("apps/demo/src/.env.local", "apps/demo/src/key.pem", "outside.txt"):
        (root / path).write_bytes(b"private fixture")
        run_git(root, "add", "-f", path)
    response = client.get(url)
    assert response.json()["hidden"] == 3 and response.json()["blockedIndex"]
    assert "private fixture" not in response.text and ".env" not in response.text
    act(client, url, "commit", "blocked", code=409)
    act(client, url, "stage", "../outside.txt", code=409)
    act(client, url, "create", "bad/branch", code=409)
    assert client.post(url, json={}, headers={"X-AgentHub-Control": "invalid"}).status_code == 403
    assert client.get("/sessions/missing/git").status_code == 404
    with next(app.dependency_overrides[get_db]()) as db:
        session = db.get(Session, url.split("/")[2])
        session.worktree_path = str(temp_repo)
        db.add(session)
        db.commit()
    assert client.get(url).status_code == 409


def test_busy_and_wrong_branch_refused(client, temp_repo):
    url, root = setup(client, temp_repo)
    (root / FILE).write_bytes(b"changed\n")
    with next(app.dependency_overrides[get_db]()) as db:
        db.add(TargetLock(session_id=url.split("/")[2], lock_key="test", target_id="demo-frontend", state="held"))
        db.commit()
    detail = act(client, url, "stage", FILE, code=409)["detail"]
    assert "正在执行" in detail and not git(root, "diff", "--cached")
    run_git(root, "switch", "-c", "unmanaged")
    assert client.get(url).status_code == 409


def test_sensitive_binary_and_git_operation(client, temp_repo):
    url, root = setup(client, temp_repo)
    (root / FILE).write_bytes(b"password = 'example-only'\n")
    (root / "apps/demo/src/binary.ts").write_bytes(b"x\0y")
    view = state(client, url)
    assert not view["files"] and view["hidden"] == 2 and "example-only" not in str(view)
    (Path(git(root, "rev-parse", "--absolute-git-dir")) / "MERGE_HEAD").write_text(view["head"])
    assert client.get(url).status_code == 409


def test_switch_rejects_foreign_content_and_stale_branch_tip(client, temp_repo):
    url, root = setup(client, temp_repo)
    act(client, url, "create", "first")
    act(client, url, "create", "second")
    (root / "outside.txt").write_bytes(b"outside\n")
    run_git(root, "add", "outside.txt")
    run_git(root, "commit", "-m", "outside fixture")
    head = git(root, "rev-parse", "HEAD")
    act(client, url, "switch", "first", code=409)
    assert git(root, "rev-parse", "HEAD") == head and (root / "outside.txt").is_file()
    stale = state(client, url)["revision"]
    run_git(root, "branch", "codex/session-" + url.split("/")[2] + "/third")
    act(client, url, "switch", "third", stale, 409)


def test_stage_and_unstage_deletion_with_backend_change(client, temp_repo):
    url, root = setup(client, temp_repo)
    (root / "apps/demo-api").mkdir()
    (root / FILE).rename(root / "apps/demo-api/main.py")
    act(client, url, "create", "backend")
    act(client, url, "stage", FILE)
    act(client, url, "unstage", FILE)
    assert not (root / FILE).exists()
    act(client, url, "stage", FILE)
    act(client, url, "stage", "apps/demo-api/main.py")
    act(client, url, "commit", "move sample")
    assert not state(client, url)["files"]
    assert git(root, "show", "HEAD:apps/demo-api/main.py") == "original"


def test_recreated_path_and_changed_index_require_review(client, temp_repo):
    url, root = setup(client, temp_repo)
    act(client, url, "create", "demo")
    run_git(root, "rm", "--cached", FILE)
    (root / FILE).write_bytes(b"new version\n")
    before = state(client, url)
    assert before["hidden"] == 0 and len(before["files"]) == 1
    assert before["files"][0]["index"] == "D" and before["files"][0]["worktree"] == "?"
    act(client, url, "stage", FILE, before["revision"])
    act(client, url, "commit", "stale", before["revision"], 409)
    assert git(root, "show", "HEAD:" + FILE) == "original"
    assert git(root, "show", ":" + FILE) == "new version"
