"""A team inherits exactly the reviewed local edits without staging or replacing them."""
from sqlmodel import select

from app.models import TaskRun
from test_conversation_forks import direct_project, fork
from test_group_auto_execution import runtime
from test_room_assistance import dispatch, protocol
from test_room_coding import (
    SubprocessCodexRunner, accept, compare, git, preview, project_room, run, simulate, submit
)


def test_direct_delivery_and_later_user_edit_become_the_team_base(runtime, tmp_path, monkeypatch):
    db, client, url, data, root, source, anchor = direct_project(runtime, tmp_path, monkeypatch)
    assert "fix search" in client.get(url.split("/bot-rooms")[0] + "/turns").json()["teamRequest"]
    branch = fork(client, url.split("/bot-rooms")[0], anchor, data["members"][0])
    query = root / "src/query.ts"
    before = query.read_bytes()
    saved = client.post(branch + "/snapshots", json={"paths": ["src/query.ts"]}).json()
    query.write_bytes(b"// new manual\n")
    restore = branch + "/snapshots/" + saved["id"] + "/restore"
    approved = client.post(restore, json={}).json()
    assert client.post(restore, json=dict(ticket=approved["ticket"], confirm=True)).json()["state"] == "applied"
    assert b".trim()" in before == query.read_bytes()
    main = git(root, "rev-parse", "HEAD")
    index = (root / ".git/index").read_bytes()
    assert client.post(url + "/coding", json=data).status_code == 409
    request = {**data, "includeWorking": True}
    review = client.post(url + "/coding", json=request)
    assert review.is_success, review.text
    assert review.json()["working"]["paths"] == ["src/query.ts"] and ".trim()" in review.json()["workingPatch"]
    assert not db.exec(select(TaskRun).where(TaskRun.state == "queued")).all()
    calls = simulate(monkeypatch)
    start = SubprocessCodexRunner.start

    def lower(self, command, cwd, *, input_text, **options):
        assert (cwd / "src/query.ts").read_bytes() == before
        process = start(self, command, cwd, input_text=input_text, **options)
        (cwd / "src/query.ts").write_bytes(before.replace(b".trim()", b".trim().toLowerCase()"))
        return process

    monkeypatch.setattr(SubprocessCodexRunner, "start", lower)
    endpoint = submit(client, url, request)
    assert len(dispatch(db)) == 2
    assert len(calls) == 2 and all(cwd != root for _, cwd, _ in calls)
    assert len({git(cwd, "rev-parse", "HEAD") for _, cwd, _ in calls}) == 1
    assert all(git(cwd, "show", "HEAD:src/query.ts").strip() == before.decode().strip() for _, cwd, _ in calls)
    view = client.get(endpoint).json()
    assert view["state"] == "ready", view
    assert query.read_bytes() == before and (root / ".git/index").read_bytes() == index
    first, second = view["candidates"]
    assert "-" + before.decode().strip() in first["patch"] and "toLowerCase" in first["patch"]
    assert "src/query.ts" not in second["patch"]
    ids = [first["runId"], second["runId"]]
    accept(client, endpoint, ids)
    assert b"trim().toLowerCase()" in query.read_bytes()
    assert b"a === b" in (root / "src/results.ts").read_bytes()
    assert git(root, "rev-parse", "HEAD") == main and not git(root, "diff", "--cached")
    assert not git(source, "status", "--porcelain") and client.get(endpoint).json()["state"] == "applied"


def test_private_candidates_preserve_unrelated_edits_and_evaluate_on_current_bytes(runtime, tmp_path, monkeypatch):
    db, client, url, data, root, source = project_room(runtime, tmp_path, monkeypatch)
    other = root / "src/results.ts"
    prior = other.read_bytes().replace(b"true", b"a === b")
    other.write_bytes(prior)
    calls = simulate(monkeypatch, mode="overlap")
    endpoint = submit(client, url, {**compare(data), "includeWorking": True})
    assert all(r.state == "completed" for r in run(db))
    assert len(calls) == 2 and calls[0][2] == calls[1][2]
    assert all((cwd / "src/results.ts").read_bytes() == prior for _, cwd, _ in calls)
    view = client.get(endpoint).json()
    assert view["state"] == "ready" and all(c["files"] == ["src/query.ts"] for c in view["candidates"])
    ids = [c["runId"] for c in view["candidates"]]
    report = client.post(endpoint + "/evaluate", json={"profile": "query", "runIds": ids})
    assert report.is_success, report.text
    accept(client, endpoint, ids[:1])
    assert other.read_bytes() == prior and b".trim()" in (root / "src/query.ts").read_bytes()
    assert not git(source, "status", "--porcelain")


def test_baseline_drift_rejected_before_allocation_dispatch_and_delivery(runtime, tmp_path, monkeypatch):
    db, client, url, data, root, source = project_room(runtime, tmp_path, monkeypatch)
    calls = simulate(monkeypatch)
    path = root / "src/query.ts"
    path.write_bytes(b"// approved\n")
    request = {**data, "includeWorking": True}
    consent = preview(client, url, request)
    path.write_bytes(b"// after preview\n")
    assert client.post(url + "/coding", json=consent).status_code == 409
    assert not db.exec(select(TaskRun)).all()
    endpoint = submit(client, url, request)
    path.write_bytes(b"// after queue\n")
    run(db)
    assert not calls and client.get(endpoint).json()["state"] == "stale"
    request.update(version=client.get(url).json()["room"]["version"])
    endpoint = submit(client, url, request)
    dispatch(db)
    view = client.get(endpoint).json()
    assert view["state"] == "ready" and len(calls) == 2
    ids = [item["runId"] for item in view["candidates"]]
    approved = client.post(endpoint + "/apply", json={"runIds": ids}).json()
    path.write_bytes(b"// after delivery preview\n")
    response = client.post(endpoint + "/apply", json=dict(runIds=ids, confirm=True, ticket=approved["ticket"]))
    assert response.status_code == 409 and path.read_bytes() == b"// after delivery preview\n"
    assert not git(source, "status", "--porcelain")


def test_unsafe_sources_never_reach_candidate_worktrees(runtime, tmp_path, monkeypatch):
    db, client, url, data, root, _ = project_room(runtime, tmp_path, monkeypatch)
    path = root / "src/query.ts"
    original = path.read_bytes()
    request = {**data, "includeWorking": True}

    def rejected():
        assert client.post(url + "/coding", json=request).status_code == 409
        assert not db.exec(select(TaskRun)).all()

    for invalid in [b"key\0value", b"password = DEMO_NOT_A_REAL_SECRET", b"\xff"]:
        path.write_bytes(invalid)
        rejected()
    path.write_bytes(original + b"// edited\n")
    git(root, "update-index", "--assume-unchanged", "src/query.ts")
    rejected()
    git(root, "update-index", "--no-assume-unchanged", "src/query.ts")
    (root / "src/extra.ts").write_bytes(b"// untracked")
    rejected()
    git(root, "add", "src/extra.ts")
    rejected()


def test_consultation_resumes_from_the_same_reviewed_working_version(runtime, tmp_path, monkeypatch):
    db, client, url, data, root, _ = project_room(runtime, tmp_path, monkeypatch)
    prior = b"export const query = (s: string) => s.trimStart()\n"
    (root / "src/query.ts").write_bytes(prior)
    sent = protocol(monkeypatch)
    endpoint = submit(client, url, {**data, "includeWorking": True, "assistance": True})
    assert len(dispatch(db)) == 3
    assert sorted(kind for kind, _ in sent) == ["continuation", "discussion", "question", "writer"]
    assert "trimStart" not in dict(sent)["discussion"]
    view = client.get(endpoint).json()
    assert view["state"] == "ready", view
    first = view["candidates"][0]
    assert first["help"]["state"] == "answered" and first["history"][0]["reason"] == "consultation"
    assert "-" + prior.decode().strip() in first["patch"]
    assert (root / "src/query.ts").read_bytes() == prior
