import subprocess

import pytest

from test_sessions import client, run_git, temp_repo
from test_session_git import FILE, act, git, state
from test_session_push import REPO, local, request as publish


def merge(client, url, source=None, plan=None, code=200, **extra):
    body = {"source": source} if source else {"remote": "origin", "repository": REPO}
    body.update(action="apply" if plan else "preview", confirm=True, revision=state(client, url)["revision"])
    if plan:
        body["ticket"] = plan["ticket"]
    response = client.post(url + "/merge", json={**body, **extra})
    assert response.status_code == code, response.text[:500]
    return response.json()


def commit(root, content, subject="change", file=FILE):
    (root / file).write_bytes(content)
    run_git(root, "add", file)
    run_git(root, "commit", "-m", subject)
    return git(root, "rev-parse", "HEAD")


def upstream_commit(bare, branch, data):
    ref = "refs/heads/" + branch
    head = git(bare, "rev-parse", ref)
    run_git(bare, "read-tree", head)
    oid = subprocess.check_output(["git", "-C", str(bare), "hash-object", "-w", "--stdin"], input=data).decode().strip()
    run_git(bare, "update-index", "--add", "--cacheinfo", "100644", oid, FILE)
    tip = git(bare, "-c", "user.name=Upstream", "-c", "user.email=upstream@example.invalid",
              "commit-tree", git(bare, "write-tree"), "-p", head, "-m", "remote edit")
    run_git(bare, "update-ref", ref, tip, head)
    return tip


def remote_change(root, bare, data=b"incoming\n"):
    branch = git(root, "branch", "--show-current")
    run_git(root, "push", str(bare), "HEAD:refs/heads/" + branch)
    return upstream_commit(bare, branch, data)


def test_pull_fast_forward_keeps_preview_isolated(client, local, temp_repo):
    url, root, bare, calls = local
    tip = remote_change(root, bare)
    head = git(root, "rev-parse", "HEAD")
    refs = git(root, "show-ref")
    plan = merge(client, url)
    with pytest.raises(subprocess.CalledProcessError):
        run_git(root, "cat-file", "-e", tip)
    assert plan["status"] == "advance" and plan["tip"] == tip
    assert "+incoming" in plan["changes"][0]["diff"]
    assert git(root, "show-ref") == refs and git(root, "rev-parse", "HEAD") == head
    assert (root / FILE).read_bytes().strip() == b"review me"
    assert merge(client, url, plan=plan)["head"] == tip
    assert (root / FILE).read_bytes().strip() == b"incoming" and not git(root, "status", "--porcelain")
    assert git(temp_repo, "rev-parse", "main") == git(bare, "rev-parse", "main")
    assert merge(client, url)["status"] == "current"
    assert len(calls) == 3


def test_local_divergence_combines_disjoint_changes_and_is_pushable(client, local):
    url, root, bare, calls = local
    act(client, url, "create", "other")
    source = commit(root, b"other\n")
    act(client, url, "switch", "feature")
    head = commit(root, b"keep\n", file="apps/demo/src/keep.ts")
    plan = merge(client, url, "other")
    assert plan["status"] == "merge" and not plan["conflicts"]
    result = merge(client, url, "other", plan)
    assert git(root, "rev-list", "--parents", "-1", "HEAD").split() == [result["head"], head, source]
    assert (root / FILE).read_bytes().strip() == b"other"
    assert (root / "apps/demo/src/keep.ts").read_bytes().strip() == b"keep"
    assert not calls
    outgoing = publish(client, url)
    assert len(outgoing["commits"][-1]["parents"]) == 2
    publish(client, url, "push", outgoing["ticket"])
    assert git(bare, "rev-parse", plan["branch"]) == result["head"]


@pytest.mark.parametrize("choice", ["ours", "theirs", "manual"])
def test_remote_divergence_requires_explicit_resolution(client, local, choice):
    url, root, bare, _ = local
    source = remote_change(root, bare)
    ours = commit(root, b"local\n")
    plan = merge(client, url)
    assert plan["conflicts"] == [{"path": FILE, "base": "review me\n", "ours": "local\n", "theirs": "incoming\n"}]
    assert not git(root, "status", "--porcelain") and git(root, "rev-parse", "HEAD") == ours
    decision = {"choice": choice}
    if choice == "manual":
        decision["text"] = "resolved\n"
    result = merge(client, url, plan=plan, decisions={FILE: decision})
    assert git(root, "rev-list", "--parents", "-1", "HEAD").split() == [result["head"], ours, source]
    assert git(root, "show", "HEAD:" + FILE) == {"manual": "resolved", "ours": "local", "theirs": "incoming"}[choice]
    assert git(bare, "rev-parse", plan["branch"]) == source
    if choice == "manual":
        outgoing = publish(client, url)
        assert outgoing["status"] == "advance"
        publish(client, url, "push", outgoing["ticket"])
        assert git(bare, "rev-parse", plan["branch"]) == result["head"]


def test_changed_remote_dirty_and_replayed_preview_do_not_move_session(client, local):
    url, root, bare, calls = local
    remote_change(root, bare)
    head = git(root, "rev-parse", "HEAD")
    plan = merge(client, url)
    upstream_commit(bare, plan["branch"], b"newer\n")
    merge(client, url, plan=plan, code=409)
    merge(client, url, plan=plan, code=409)
    assert len(calls) == 2 and git(root, "rev-parse", "HEAD") == head
    (root / FILE).write_bytes(b"user work\n")
    merge(client, url, code=409)
    assert len(calls) == 2 and (root / FILE).read_bytes() == b"user work\n"


def test_conflicts_missing_or_unsafe_manual_answers_leave_no_merge_state(client, local):
    url, root, bare, _ = local
    act(client, url, "create", "other")
    commit(root, b"incoming\n")
    act(client, url, "switch", "feature")
    head = commit(root, b"local\n")
    for decisions in ({}, {"outside.txt": {"choice": "ours"}},
                      {FILE: {"choice": "manual", "text": "<<<<<<< ours\n"}},
                      {FILE: {"choice": "manual", "text": "password = 'test-only'"}}):
        plan = merge(client, url, "other")
        merge(client, url, "other", plan, 409, decisions=decisions)
        assert git(root, "rev-parse", "HEAD") == head
        assert not git(root, "status", "--porcelain")


def test_source_boundaries_and_reverted_protected_path(client, local):
    url, root, bare, calls = local
    assert client.post(url + "/merge", json={}, headers={"X-AgentHub-Control": "invalid"}).status_code == 403
    merge(client, url, "main", code=409)
    merge(client, url, code=409, repository="different/repo")
    merge(client, url, code=409, confirm=False)
    assert not calls
    act(client, url, "create", "other")
    commit(root, b"out of scope\n", file="outside.txt")
    run_git(root, "revert", "--no-edit", "HEAD")
    act(client, url, "switch", "feature")
    merge(client, url, "other", code=409)
    assert not calls


def test_same_file_nonoverlapping_merge(client, local):
    url, root, bare, _ = local
    initial = b"a\nb\nc\nd\ne\n"
    commit(root, initial)
    remote_change(root, bare, initial.replace(b"a", b"remote"))
    commit(root, initial.replace(b"e", b"local"))
    plan = merge(client, url)
    assert not plan["conflicts"]
    merge(client, url, plan=plan)
    assert git(root, "show", "HEAD:" + FILE) == "remote\nb\nc\nd\nlocal"


def test_delete_modify_conflict_and_explicit_removal(client, local):
    url, root, bare, _ = local
    act(client, url, "create", "other")
    run_git(root, "rm", FILE)
    run_git(root, "commit", "-m", "remove fixture")
    act(client, url, "switch", "feature")
    commit(root, b"local\n")
    plan = merge(client, url, "other")
    assert plan["conflicts"][0]["theirs"] is None
    merge(client, url, "other", plan, decisions={FILE: {"choice": "theirs"}})
    assert not (root / FILE).exists() and not git(root, "status", "--porcelain")


def test_ignored_existing_file_is_not_overwritten(client, local, tmp_path):
    url, root, bare, _ = local
    act(client, url, "create", "source")
    path = "apps/demo/src/new.ts"
    commit(root, b"branch content\n", file=path)
    act(client, url, "switch", "feature")
    base = git(root, "rev-parse", "HEAD")
    exclusions = tmp_path / "ignore"
    exclusions.write_text(path + "\n")
    run_git(root, "config", "core.excludesFile", str(exclusions))
    (root / path).write_bytes(b"private local file")
    plan = merge(client, url, "source")
    merge(client, url, "source", plan, 409)
    assert (root / path).read_bytes() == b"private local file"
    assert git(root, "rev-parse", "HEAD") == base


def test_merge_cannot_hide_unsafe_second_parent_from_push(client, local):
    url, root, bare, _ = local
    head = git(root, "rev-parse", "HEAD")
    current = git(root, "branch", "--show-current")
    run_git(root, "switch", "--detach", head)
    other = commit(root, b"unrelated\n", file="outside.txt")
    run_git(root, "switch", current)
    run_git(root, "merge", "--no-ff", "-s", "ours", "-m", "keep local tree", other)
    assert not git(root, "diff", head, "HEAD")
    publish(client, url, code=409)
    assert git(bare, "branch", "--format=%(refname:short)") == "main"


def test_missing_remote_and_busy_session_block_merge(client, local):
    from app.dependencies import get_db
    from app.main import app
    from app.models import TargetLock

    url, root, bare, calls = local
    merge(client, url, code=409)
    remote_change(root, bare)
    plan = merge(client, url)
    head = git(root, "rev-parse", "HEAD")
    with next(app.dependency_overrides[get_db]()) as db:
        db.add(TargetLock(session_id=url.split("/")[2], lock_key="test", target_id="demo-frontend", state="held"))
        db.commit()
    merge(client, url, plan=plan, code=409)
    assert len(calls) == 2 and git(root, "rev-parse", "HEAD") == head
