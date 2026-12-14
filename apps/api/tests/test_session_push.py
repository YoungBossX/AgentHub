from contextlib import contextmanager
import subprocess

import pytest

from app import session_push, session_remote
from test_sessions import client, run_git, temp_repo
from test_session_git import FILE, act, git, setup, state

REPO = "example/test-session"
URL = "https://github.com/" + REPO + ".git"


@pytest.fixture
def local(client, temp_repo, tmp_path, monkeypatch):
    url, root = setup(client, temp_repo)
    bare = tmp_path / "upstream.git"
    run_git(tmp_path, "init", "--bare", "--initial-branch=main", str(bare))
    run_git(temp_repo, "push", str(bare), "HEAD:refs/heads/main")
    run_git(temp_repo, "remote", "add", "origin", URL)
    calls = []

    def isolated(repo):
        assert repo == REPO
        calls.append(repo)
        return "file", bare.as_uri()

    monkeypatch.setattr(session_remote, "_endpoint", isolated)
    act(client, url, "create", "feature")
    (root / FILE).write_bytes(b"review me\n")
    run_git(root, "add", FILE)
    run_git(root, "commit", "-m", "first")
    return url, root, bare, calls


def request(client, url, action="preview", ticket=None, code=200, **overrides):
    payload = {"remote": "origin", "repository": REPO, "action": action, "confirm": True,
               "revision": state(client, url)["revision"], "ticket": ticket, **overrides}
    response = client.post(url + "/remote", json=payload)
    assert response.status_code == code, response.text
    if code == 200:
        assert response.headers["cache-control"] == "no-store"
    return response.json()


def test_create_then_fast_forward_only_the_reviewed_ref(client, local, temp_repo):
    url, root, bare, calls = local
    main = git(bare, "rev-parse", "main")
    assert state(client, url)["remotes"] == {"origin": REPO} and not calls
    plan = request(client, url)
    assert plan["status"] == "create" and plan["remoteHead"] is None
    assert plan["base"] == main and plan["branch"] == git(root, "branch", "--show-current")
    assert "+review me" in plan["commits"][0]["files"][0]["diff"]
    assert git(bare, "branch", "--format=%(refname:short)") == "main"
    request(client, url, "push", plan["ticket"], 409, confirm=False)
    receipt = request(client, url, "push", plan["ticket"])
    assert receipt["status"] == "verified" and git(bare, "rev-parse", plan["branch"]) == plan["head"]
    request(client, url, "push", plan["ticket"], 409)
    synced = request(client, url)
    assert synced["status"] == "synced" and "ticket" not in synced
    (root / FILE).write_bytes(b"next\n")
    run_git(root, "commit", "-am", "second")
    advance = request(client, url)
    assert advance["status"] == "advance" and len(advance["commits"]) == 1
    assert advance["remoteHead"] == plan["head"]
    request(client, url, "push", advance["ticket"])
    assert git(bare, "show", plan["branch"] + ":" + FILE) == "next"
    assert git(temp_repo, "rev-parse", "main") == main == git(bare, "rev-parse", "main")
    assert git(bare, "for-each-ref", "--format=%(refname)").splitlines() == [
        "refs/heads/" + plan["branch"], "refs/heads/main"]


def test_target_binding_and_unsafe_remote_configuration(client, local, temp_repo):
    url, root, bare, calls = local
    run_git(temp_repo, "remote", "add", "backup", URL)
    run_git(temp_repo, "remote", "add", "embedded", "https://user@example.invalid/repo.git")
    run_git(temp_repo, "remote", "add", "unsafe", "https://github.com/owner/repo?query=private")
    run_git(temp_repo, "remote", "add", "disk", str(bare))
    run_git(temp_repo, "remote", "add", "split", URL)
    run_git(temp_repo, "remote", "set-url", "--push", "split", "https://github.com/example/other.git")
    snapshot = state(client, url)
    assert snapshot["remotes"] == {"origin": REPO, "backup": REPO}
    assert "query=private" not in str(snapshot) and str(bare) not in str(snapshot)
    request(client, url, code=409, repository="other/repo")
    request(client, url, code=422, branch="main")
    request(client, url, code=409, remote="split")
    request(client, url, code=409, confirm=False)
    request(client, url, "push", code=409)
    assert not calls
    plan = request(client, url)
    request(client, url, "push", plan["ticket"], 409, remote="backup")
    run_git(temp_repo, "remote", "set-url", "origin", "https://github.com/example/changed.git")
    request(client, url, "push", plan["ticket"], 409)
    assert len(calls) == 1


def test_secret_added_then_reverted_is_still_rejected(client, local):
    url, root, bare, _ = local
    path = root / FILE
    original = path.read_bytes()
    path.write_bytes(b"password = 'fixture-only'\n")
    run_git(root, "commit", "-am", "unsafe")
    path.write_bytes(original)
    run_git(root, "commit", "-am", "undo")
    result = request(client, url, code=409)
    assert "fixture-only" not in str(result)
    assert git(bare, "branch", "--format=%(refname:short)") == "main"


def test_changed_history_dirty_tree_and_ticket_expiry(client, local, monkeypatch):
    url, root, bare, calls = local
    original = request(client, url)
    monkeypatch.setattr(session_push, "time", type("Clock", (), {"monotonic": lambda: float("inf")}))
    request(client, url, "push", original["ticket"], 409)
    assert len(calls) == 1
    (root / FILE).write_bytes(b"pending\n")
    request(client, url, code=409)
    run_git(root, "commit", "-am", "later")
    request(client, url, code=409, revision="a"*64)
    (root / "outside.txt").write_bytes(b"unrelated")
    run_git(root, "add", "outside.txt")
    run_git(root, "commit", "-m", "unrelated")
    request(client, url, code=409)
    assert git(bare, "branch", "--format=%(refname:short)") == "main"


def test_remote_moves_between_preview_and_write(client, local, monkeypatch):
    url, root, bare, _ = local
    plan = request(client, url)
    ref = "refs/heads/" + plan["branch"]
    # Even a fast-forwardable competing creation invalidates the reviewed lease.
    real = session_push.transport

    @contextmanager
    def racing(*args):
        with real(*args) as exchange:
            def move(target, **kwargs):
                if kwargs:
                    run_git(bare, "update-ref", ref, plan["base"])
                return exchange(target, **kwargs)
            yield move

    monkeypatch.setattr(session_push, "transport", racing)
    request(client, url, "push", plan["ticket"], 409)
    assert git(bare, "rev-parse", ref) == plan["base"]


def test_divergence_stale_review_and_no_raw_errors(client, local, monkeypatch):
    url, root, bare, _ = local
    plan = request(client, url)
    ref = "refs/heads/" + plan["branch"]
    run_git(bare, "update-ref", ref, plan["base"])
    request(client, url, "push", plan["ticket"], 409)
    run_git(root, "switch", "--detach", plan["base"])
    (root / FILE).write_bytes(b"independent\n")
    run_git(root, "commit", "-am", "different")
    run_git(root, "push", str(bare), "HEAD:" + ref)
    run_git(root, "switch", plan["branch"])
    request(client, url, code=409)
    assert git(bare, "show", ref + ":" + FILE) == "independent"

    def timeout(*args):
        raise subprocess.TimeoutExpired("private-fixture", 1)

    monkeypatch.setattr(session_push, "transport", timeout)
    result = request(client, url, code=409)
    assert "private-fixture" not in str(result)


def test_publish_checks_local_tip_and_never_retries_unknown_result(client, local, monkeypatch):
    url, root, bare, calls = local
    plan = request(client, url)
    (root / FILE).write_bytes(b"next version\n")
    run_git(root, "commit", "-am", "updated")
    request(client, url, "push", plan["ticket"], 409)
    assert len(calls) == 1
    plan = request(client, url)
    real = session_push.transport
    writes = []

    @contextmanager
    def lose_receipt(*args):
        with real(*args) as exchange:
            def interrupted(ref, **kwargs):
                if writes:
                    raise subprocess.TimeoutExpired("fixture only", 1)
                if kwargs:
                    writes.append(ref)
                return exchange(ref, **kwargs)
            yield interrupted

    monkeypatch.setattr(session_push, "transport", lose_receipt)
    result = request(client, url, "push", plan["ticket"], 409)
    assert "未获验证" in result["detail"] and len(writes) == 1
    assert git(bare, "rev-parse", plan["branch"]) == plan["head"]
    request(client, url, "push", plan["ticket"], 409)
    assert len(writes) == 1


def test_uncontrolled_remote_route_and_rewrites_are_blocked(client, local, temp_repo):
    url, root, bare, calls = local
    response = client.post(url + "/remote", json={}, headers={"X-AgentHub-Control": "invalid"})
    assert response.status_code == 403
    run_git(temp_repo, "config", "url.https://example.invalid/.pushInsteadOf", "https://github.com/")
    assert state(client, url)["remotes"] == {}
    request(client, url, code=409)
    assert not calls
