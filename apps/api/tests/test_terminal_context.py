from datetime import datetime, timezone

import pytest

from app.dependencies import get_db
from app.main import app
from app.models import Session, TargetLock
from test_sessions import client, temp_repo
from test_session_git import git
from test_source_archive import create


def test_only_reports_registered_session_worktree(client):
    archive, root = create(client)
    url = archive.replace("source-archive", "terminal-context")
    response = client.get(url, params={"cwd": "other", "command": "ignored"})
    assert response.status_code == 200 and response.headers["cache-control"] == "no-store"
    assert response.json() == {"sessionId": root.name, "workspaceId": root.parent.name,
                               "cwd": str(root), "head": git(root, "rev-parse", "HEAD")}
    assert client.post(url, json={"input": "ignored"}).status_code == 405
    assert client.get("/sessions/unknown/terminal-context").status_code == 404


@pytest.mark.parametrize("invalid", ["archived", "busy", "elsewhere", "external"])
def test_unavailable_session_has_no_terminal_context(client, temp_repo, invalid):
    archive, root = create(client)
    with next(app.dependency_overrides[get_db]()) as db:
        session = db.get(Session, root.name)
        if invalid == "archived":
            session.archived_at = datetime.now(timezone.utc)
        elif invalid == "busy":
            db.add(TargetLock(session_id=root.name, lock_key="test", target_id="demo-frontend", state="held"))
        elif invalid == "elsewhere":
            session.worktree_path = str(temp_repo)
        else:
            session.session_type = "external"
        db.add(session)
        db.commit()
    response = client.get(archive.replace("source-archive", "terminal-context"))
    assert response.status_code == 409 and str(temp_repo) not in response.text
