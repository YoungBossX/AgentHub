from pathlib import Path
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session as DbSession

from app import user_code_edits as edits
from app.dependencies import get_db, get_worktree_service
from app.main import app
from app.models import Artifact, Session, TaskRun
from test_sessions import client, temp_repo
from test_user_code_edits import PATH, branch_db, edit_db


@pytest.fixture
def files_api(edit_db):
    db, sid, source, root = edit_db

    def dependency():
        with DbSession(db.get_bind()) as connection:
            yield connection

    app.dependency_overrides[get_db] = dependency
    app.dependency_overrides[get_worktree_service] = edits.WorktreeService
    try:
        yield TestClient(app), f"/sessions/{sid}/files", root, source
    finally:
        app.dependency_overrides.clear()


def test_first_session_current_sources_and_foreign_binding(client, temp_repo):
    ws = client.get("/workspaces/demo").json()["id"]
    def create():
        session = client.post(f"/workspaces/{ws}/sessions", json={"title": "Files"}).json()
        return f"/sessions/{session['id']}/files", Path(session["worktreePath"])
    url, root = create()
    second, _ = create()
    (root / PATH).parent.mkdir()
    (root / PATH).write_bytes("本地内容".encode())
    response = client.post(url, json={})
    assert response.status_code == 200 and response.headers["cache-control"] == "no-store"
    assert response.json()["sources"] == {}
    assert [(f["path"], f["tracked"], f["editable"]) for f in response.json()["files"]] == [
        ("apps/demo/README.md", True, False), (PATH, False, True)]
    assert client.post(url, json={"path": PATH}).json()["content"] == "本地内容"
    assert client.post(second, json={"path": PATH}).status_code == 409
    assert client.post(url, json={}, headers={"X-AgentHub-Control": "wrong"}).status_code == 403
    with next(app.dependency_overrides[get_db]()) as db:
        session = db.get(Session, url.split("/")[2])
        session.worktree_path = str(temp_repo)
        db.add(session)
        db.commit()
    result = client.post(url, json={})
    assert result.status_code == 409 and str(temp_repo) not in result.text


def test_filtered_sources_and_direct_reads(files_api):
    client, url, root, _ = files_api
    directory = (root / PATH).parent
    (directory / ".gitignore").write_bytes(b"ignored.ts\nApp.tsx\n")
    for name in (".env", ".env.local", "private-key.pem", "access_token.txt", "ignored.ts", "api_key.txt"):
        (directory / name).write_bytes(b"fixture")
    (directory / "binary.ts").write_bytes(b"a\0b")
    (directory / "large.ts").write_bytes(b"a" * 524289)
    (directory / "settings.ts").write_bytes(b'const password = "fixture-placeholder"')
    (directory / "second.ts").hardlink_to(directory / "binary.ts")
    (directory / "good.ts").write_bytes(b"normal text")
    result = client.post(url, json={})
    assert [f["path"] for f in result.json()["files"]] == ["apps/demo-api/app/main.py", "apps/demo/src/good.ts"]
    for path in (PATH, "../outside", "apps/demo/src/.env", "apps/demo/src/settings.ts", "apps/demo/src/binary.ts",
                 "apps/demo/src/ignored.ts", "apps/demo/src/large.ts", "apps/demo/src/second.ts", "apps/api/app/main.py"):
        response = client.post(url, json={"path": path})
        assert response.status_code == 409 and str(root) not in response.text and "fixture" not in response.text


def proposal(client, url, source, action, **extra):
    version = client.post(url, json={"path": PATH}).json()
    return {"operationId": str(uuid4()), "sourceArtifactId": source, "action": action, "path": PATH,
            "head": version["head"], "sha256": version["sha256"], **extra}


@pytest.mark.parametrize("action", ["edit", "create", "move", "copy", "delete"])
def test_only_explicit_apply_writes_and_records_user_origin(files_api, action):
    client, url, root, source = files_api
    assert client.post(url, json={}).json()["sources"] == {"demo-frontend": source}
    dest = "apps/demo/src/new.ts"
    body = proposal(client, url, source, action)
    if action in ("move", "copy"):
        body["destination"] = dest
    if action in ("create", "edit"):
        body["content"] = "new\r\n"
    if action == "create":
        body.update(path=dest, sha256=None)
    result = client.post(url + "/prepare", json=body)
    assert result.status_code == 200 and result.json()["actor"] == "user", result.text[:200]
    assert client.post(url + "/prepare", json=body).json()["id"] == body["operationId"]
    assert (root / PATH).read_bytes() == b"baseline\n" and not (root / dest).exists()
    apply = url.removesuffix("files") + "code-edits/" + body["operationId"] + "/apply"
    assert client.post(apply, json={}).json()["state"] == "applied"
    if action in ("move", "delete"):
        assert not (root / PATH).exists()
    else:
        assert (root / PATH).read_bytes() == (b"new\r\n" if action == "edit" else b"baseline\n")
    if action in ("move", "copy", "create"):
        assert (root / dest).read_bytes() == (b"new\r\n" if action == "create" else b"baseline\n")


def test_reject_stale_conflicting_or_unowned_operations(files_api, edit_db):
    client, url, root, source = files_api
    db, sid, _, _ = edit_db
    dest = "apps/demo/src/new.ts"
    request = proposal(client, url, source, "move", destination=dest)
    (root / "apps/demo/src/existing.ts").write_bytes(b"preserve")
    for path in ("apps/demo/src/existing.ts", "apps/demo/src/.env", "apps/demo/src/App.tsx", "../test",
                 "apps/demo-api/app/new.py", "apps/demo/src/missing/new.ts", "apps/demo/src/secret.txt"):
        assert client.post(url + "/prepare", json={**request, "destination": path}).status_code == 409
    for key, value in (("sourceArtifactId", str(uuid4())), ("sha256", "0" * 64), ("head", "1" * 40)):
        assert client.post(url + "/prepare", json={**request, key: value}).status_code == 409
    assert client.post(url + "/prepare", json={**request, "action": "delete"}).status_code == 422
    assert client.post(url + "/prepare", json=request).status_code == 200
    (root / PATH).write_bytes(b"unrelated change")
    result = client.post(f"/sessions/{sid}/code-edits/{request['operationId']}/apply", json={})
    assert result.json()["state"] == "conflict" and not (root / dest).exists()
    run = db.get(TaskRun, db.get(Artifact, source).task_run_id)
    run.state = "streaming"
    db.add(run)
    db.commit()
    assert client.post(url + "/prepare", json=proposal(client, url, source, "delete")).status_code == 409
    assert (root / PATH).read_bytes() == b"unrelated change"


@pytest.mark.parametrize("change", ["ignore", "copy_input", "archive", "destination"])
def test_proposals_stay_bound_when_applied_through_edit_history(files_api, edit_db, change):
    client, url, root, source = files_api
    db, sid, _, _ = edit_db
    dest = "apps/demo/src/extra.ts"
    request = proposal(client, url, source, "copy", destination=dest)
    assert client.post(url + "/prepare", json=request).status_code == 200
    if change == "ignore":
        (root / "apps/demo/src/.gitignore").write_bytes(b"extra.ts\n")
    elif change == "copy_input":
        (root / PATH).write_bytes(b"changed")
    elif change == "archive":
        from app.models import utc_now
        session = db.get(Session, sid)
        session.archived_at = utc_now()
        db.add(session)
        db.commit()
    else:
        (root / dest).write_bytes(b"keep")
    response = client.post(f"/sessions/{sid}/code-edits/{request['operationId']}/apply", json={})
    assert response.json()["state"] == "conflict"
    if change == "destination":
        assert (root / dest).read_bytes() == b"keep"
    else:
        assert not (root / dest).exists()
