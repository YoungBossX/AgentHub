from io import BytesIO
import json
from pathlib import Path
import subprocess
from zipfile import ZipFile

from test_sessions import client, run_git, temp_repo
from app.dependencies import get_db
from app.main import app
from app.models import Session


def create(client):
    ws = client.get("/workspaces/demo").json()["id"]
    response = client.post(f"/workspaces/{ws}/sessions", json={"title": "Export"})
    assert response.status_code == 201
    session = response.json()
    return f"/sessions/{session['id']}/source-archive", Path(session["worktreePath"])


def test_export_only_fixed_regular_committed_files_and_never_cross_sessions(client, temp_repo):
    demo = temp_repo / "apps/demo"
    (demo / "src").mkdir()
    (demo / "src/App.tsx").write_bytes(b"committed")
    (demo / "src/main.tsx").write_bytes(b"ignored")
    (demo / ".gitignore").write_text("src/main.tsx\n")
    for name in (".env", ".env.local", "credentials.json", "key.pem", "src/access-token.ts"):
        (demo / name).write_bytes(b"excluded fixture")
    backend = temp_repo / "apps/demo-api/app"
    backend.mkdir(parents=True)
    (backend / "main.py").write_bytes(b"backend")
    run_git(temp_repo, "add", "-f", "apps")
    run_git(temp_repo, "commit", "-m", "seed export fixture")
    first, root = create(client)
    second, _ = create(client)
    (root / "apps/demo/src/App.tsx").write_bytes(b"first session")
    run_git(root, "add", "apps/demo/src/App.tsx")
    run_git(root, "commit", "-m", "first session only")
    (root / "apps/demo/src/App.tsx").write_bytes(b"uncommitted")
    (root / "apps/demo/src/styles.css").write_bytes(b"untracked")
    for url, expected in ((first, b"first session"), (second, b"committed")):
        route = url + "/demo-frontend"
        response = client.post(route)
        assert response.status_code == 200, response.text[:150] if not response.is_success else ""
        assert response.headers["content-type"] == "application/zip"
        assert response.headers["cache-control"] == "no-store"
        assert "attachment;" in response.headers["content-disposition"]
        assert response.content == client.post(route).content
        with ZipFile(BytesIO(response.content)) as archive:
            assert sorted(archive.namelist()) == ["AGENTHUB-SNAPSHOT.json", "README.md", "src/App.tsx"]
            assert archive.read("src/App.tsx") == expected
            manifest = json.loads(archive.read("AGENTHUB-SNAPSHOT.json"))
            assert manifest["commit"] in response.headers["content-disposition"]
            assert manifest["target"] == "demo-frontend"
            assert str(root) not in str(manifest)
    with ZipFile(BytesIO(client.post(first + "/demo-backend").content)) as archive:
        assert sorted(archive.namelist()) == ["AGENTHUB-SNAPSHOT.json", "app/main.py"]
        assert archive.read("app/main.py") == b"backend"
    assert (root / "apps/demo/src/App.tsx").read_bytes() == b"uncommitted"


def test_export_refuses_foreign_worktree_unknown_target_and_uncontrolled_requests(client, temp_repo):
    base, root = create(client)
    assert client.post(base + "/agenthub-platform").status_code == 404
    assert client.post(base + "/external-private").status_code == 404
    assert client.post("/sessions/missing/source-archive/demo-frontend").status_code == 404
    assert client.post(base + "/demo-frontend", headers={"X-AgentHub-Control": "wrong"}).status_code == 403
    session_id = base.split("/")[2]
    with next(app.dependency_overrides[get_db]()) as db:
        session = db.get(Session, session_id)
        session.worktree_path = str(temp_repo)
        db.add(session)
        db.commit()
    result = client.post(base + "/demo-frontend")
    assert result.status_code == 409
    assert str(root) not in result.text and str(temp_repo) not in result.text


def test_export_refuses_oversized_or_missing_source(client, temp_repo):
    base, root = create(client)
    assert client.post(base + "/demo-backend").status_code == 409
    (root / "apps/demo/README.md").write_bytes(b"x" * (1024 * 1024 + 1))
    run_git(root, "add", "apps/demo/README.md")
    run_git(root, "commit", "-m", "oversized")
    assert client.post(base + "/demo-frontend").status_code == 409


def test_git_symlink_entry_is_never_extracted_even_at_a_template_path(client, temp_repo):
    demo = temp_repo / "apps/demo"
    (demo / "src").mkdir()
    (demo / "src/App.tsx").write_bytes(b"normal")
    run_git(temp_repo, "add", "apps/demo/src/App.tsx")
    blob_id = subprocess.run(
        ["git", "-C", str(temp_repo), "hash-object", "-w", "--stdin"],
        input=b"../../../private", capture_output=True, check=True,
    ).stdout.decode().strip()
    run_git(temp_repo, "update-index", "--add", "--cacheinfo", f"120000,{blob_id},apps/demo/src/main.tsx")
    run_git(temp_repo, "commit", "-m", "link fixture")
    base, _ = create(client)
    response = client.post(base + "/demo-frontend")
    assert response.status_code == 200
    with ZipFile(BytesIO(response.content)) as archive:
        assert sorted(archive.namelist()) == ["AGENTHUB-SNAPSHOT.json", "README.md", "src/App.tsx"]
