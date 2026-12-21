import os
from pathlib import Path
import subprocess

import pytest

from app.managed_directory import create_private_directory
from test_sessions import client, temp_repo, run_git
from test_session_git import act, state


def register(client, tmp_path, *, name="Page"):
    source = tmp_path / "outside"
    source.mkdir()
    run_git(source, "init")
    run_git(source, "config", "user.email", "demo@agenthub.local")
    run_git(source, "config", "user.name", "AgentHub Test")
    (source / "src").mkdir()
    for filename in ["src/page.tsx", "src/password.txt", "src/hidden.ts", ".env", "README.md"]:
        (source / filename).write_bytes(b"initial\n")
    run_git(source, "add", ".")
    run_git(source, "commit", "-m", "fixture")
    (source / "src/page.tsx").write_bytes(b"uncommitted\n")
    workspace = client.get("/workspaces/demo").json()["id"]
    url = f"/workspaces/{workspace}/external-targets"
    response = client.post(url, json={"targetId": "external-page", "name": name, "rootPath": str(source),
        "projectType": "external-frontend", "allowedPaths": ["src"], "deniedPaths": ["src/hidden.ts"]})
    assert response.status_code == 201, response.text
    assert response.json()["name"] == name
    return source, url + "/external-page/session"


def test_private_creation_never_reuses_existing_directories(tmp_path):
    old = tmp_path / "已有会话"
    old.mkdir()
    note = old / "keep.txt"
    note.write_bytes(b"existing")
    with pytest.raises(FileExistsError):
        create_private_directory(old)
    assert note.read_bytes() == b"existing"
    with pytest.raises(FileNotFoundError):
        create_private_directory(tmp_path / "missing" / "session")
    assert not (tmp_path / "missing").exists()


def test_new_managed_workspace_is_private_for_current_user(client, tmp_path, temp_repo):
    _, url = register(client, tmp_path)
    response = client.post(url, json={"confirm": True})
    assert response.status_code == 201
    root = Path(response.json()["worktreePath"])
    if os.name != "nt":
        assert root.stat().st_mode & 0o077 == 0
        return
    # Check the real inherited file rule as well as the directory. OWNER RIGHTS
    # alone does not identify the user to a restricted Windows process.
    probe = """
$ErrorActionPreference = 'Stop'
$me = [System.Security.Principal.WindowsIdentity]::GetCurrent().User.Value
$root = $env:TEST_MANAGED_DIR
$dir = [IO.Directory]::GetAccessControl($root)
if (!$dir.AreAccessRulesProtected) { throw 'Shared directory' }
foreach ($acl in @($dir, [IO.File]::GetAccessControl("$root/src/page.tsx"))) {
    $rules = $acl.GetAccessRules($true, $true, [System.Security.Principal.SecurityIdentifier])
    $ids = @($rules.IdentityReference.Value)
    if ($ids.Count -ne 3 -or $me -notin $ids -or 'S-1-5-18' -notin $ids -or 'S-1-5-32-544' -notin $ids) {
        throw 'Unexpected account'
    }
    foreach ($rule in $rules) {
        if ($rule.AccessControlType -ne 'Allow' -or $rule.FileSystemRights -ne 'FullControl') {
            throw 'Unexpected access rights'
        }
    }
}
"""
    shell = Path(os.environ["SystemRoot"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"
    subprocess.run(
        [str(shell), "-NoProfile", "-NonInteractive", "-Command", probe],
        env={"SystemRoot": os.environ["SystemRoot"], "TEST_MANAGED_DIR": str(root)},
        check=True, timeout=20,
    )


def test_project_session_uses_only_approved_committed_content(client, tmp_path, temp_repo):
    source, url = register(client, tmp_path)
    assert client.post(url, json={"confirm": False}).status_code == 409
    response = client.post(url, json={"confirm": True})
    assert response.status_code == 201, response.text
    session = response.json()
    sid = session["id"]
    root = Path(session["worktreePath"])
    assert root == temp_repo / ".worktrees" / session["workspaceId"] / sid
    assert session["sessionType"] == "project" and session["activeFrontendTargetId"] == "external-session-" + sid
    assert (root / "src/page.tsx").read_bytes() == b"initial\n"
    assert not any((root / name).exists() for name in ["src/password.txt", "src/hidden.ts", ".env", "README.md"])
    path = "/sessions/" + sid
    assert client.get(path + "/terminal-context").json()["cwd"] == str(root)
    listing = client.post(path + "/files", json={}).json()
    assert [file["path"] for file in listing["files"]] == ["src/page.tsx"]
    assert client.patch(path + "/target-selection", json={"frontendTargetId":"external-page"}).status_code == 409
    html = root / "src/index.html"
    html.write_text('<h1 onclick="wrong()">Hello</h1><script>bad()</script>'
                    '<img src="https://example.com"><meta http-equiv="refresh" content="0;url=https://example.com">')
    preview = client.post(path + "/files", json={"path": "src/index.html"}).json()["staticPreview"]
    assert "<h1>Hello</h1>" in preview and "default-src 'none'" in preview
    assert not any(token in preview for token in ("wrong", "bad()", "example.com", "script", "refresh"))
    (root / "src/page.tsx").write_bytes(b"saved\n")
    (root / "src/hidden.ts").write_bytes(b"private\n")
    current = state(client, path + "/git")
    assert current["hidden"] == 1 and "src/page.tsx" in [f["path"] for f in current["files"]]
    act(client, path + "/git", "stage", "src/hidden.ts", code=409)
    act(client, path + "/git", "stage", "src/page.tsx")
    act(client, path + "/git", "commit", "project edit")
    saved = state(client, path + "/git")
    assert saved["head"] != current["head"]
    assert (source / "src/page.tsx").read_bytes() == b"uncommitted\n"
    patch = client.post(path + "/project-patch", json={"head": saved["head"]})
    assert patch.status_code == 200 and b"+saved" in patch.content and b"hidden.ts" not in patch.content
    subprocess.run(["git", "-C", str(root), "apply", "--reverse", "--check", "-"], input=patch.content, check=True)
    copy = tmp_path / "check"
    run_git(tmp_path, "clone", "--no-local", str(source), str(copy))
    subprocess.run(["git", "-C", str(copy), "apply", "--check", "-"], input=patch.content, check=True)
    subprocess.run(["git", "-C", str(copy), "apply", "-"], input=patch.content, check=True)
    assert (copy / "src/page.tsx").read_text() == "saved\n"
    assert (copy / "src/hidden.ts").read_text() == "initial\n"
    assert state(client, path + "/git")["remotes"] == {}
    assert client.post(path + "/project-patch", json={"head": current["head"]}).status_code == 409
    run_git(root, "add", "src/hidden.ts")
    run_git(root, "-c", "user.email=test@agenthub.local", "-c", "user.name=Test", "commit", "-m", "forbidden")
    blocked = state(client, path + "/git")
    assert client.post(path + "/project-patch", json={"head": blocked["head"]}).status_code == 409
    marker = root / ".git/agenthub-project.json"
    marker.write_text("{}")
    assert client.get(path + "/terminal-context").status_code == 409
    assert client.get(path + "/git").status_code == 409


def test_project_scoped_bot_and_mobile(client, tmp_path, monkeypatch):
    from app.main import app, get_db
    from test_operator_tools import configure
    from test_custom_agents import save
    from app.models import Message
    from app.planning import plan_for_message
    from app.task_runs import create_task_run, metrics_for_run
    from test_native_bot_sessions import execute
    from test_codex_adapter import FakeCodexProcess
    from app.codex_adapter import SubprocessCodexRunner
    from app.provider_gateway import ProviderHealthResult
    import json
    from uuid import uuid4

    # Older Windows clients used the entire source path as the display name.
    source, url = register(client, tmp_path, name=r"前端外部项目 D:\PrivateParent\source\widget")
    session = client.post(url, json={"confirm": True}).json()
    sid, target = session["id"], session["activeFrontendTargetId"]
    assert not client.get("/mobile").json()
    configure(tmp_path, monkeypatch, mobile=[sid])
    assert client.get("/mobile").json() == [{"id": sid, "title": session["title"]}]
    targets = f'/workspaces/{session["workspaceId"]}/targets'
    assert target not in client.get(targets).text
    assert target in client.get(targets + "?includeProjects=true").text
    identity = str(uuid4())
    calls = []
    prompts = []

    def start(self, command, cwd, **kwargs):
        assert cwd == Path(session["worktreePath"])
        calls.append(command)
        prompts.append(kwargs["input_text"])
        with (cwd / "src/page.tsx").open("a") as stream:
            stream.write("update\n")
        events = [{"type": "thread.started", "thread_id": identity}, {"type": "turn.completed"}]
        return FakeCodexProcess(stdout="".join(json.dumps(e)+"\n" for e in events))

    def health(self, provider):
        return ProviderHealthResult(provider_id=provider.provider_id, adapter_type=provider.adapter_type,
                                    status="healthy", available=True, reason="fixture")

    monkeypatch.setattr("app.provider_gateway.ProviderHealthProbe._check_cli_provider", health)
    monkeypatch.setattr(SubprocessCodexRunner, "start", start)
    with next(app.dependency_overrides[get_db]()) as db:
        save(db, mention_alias="alpha", supported_targets=[target])
        for mode in ("new", "resume"):
            message = Message(session_id=sid, sender_type="user", content_md="@alpha 修改前端页面标题",
                              context_json=json.dumps({"_botMode": "direct", "nativeSession": mode}))
            db.add(message)
            db.commit()
            task, = plan_for_message(db, message, message.content_md)
            run = execute(db, create_task_run(db, task.id))
            assert run.state == "completed", (run.error_code, run.error_message)
            assert metrics_for_run(run)["nativeSession"]["confirmed"]
        assert len(calls) == 2 and identity in calls[1]
        for prompt in prompts:
            assert "PrivateParent" not in prompt
            assert "relatedBackendBaseUrl" not in prompt and "relatedBackendTargetId" not in prompt
            assert "Target root: ." in prompt and "Allowed paths: src" in prompt
            assert str(source) not in prompt and session["worktreePath"] not in prompt
    from app.dependencies import get_worktree_service
    monkeypatch.setattr("app.user_code_edits.WorktreeService", app.dependency_overrides[get_worktree_service])
    url = f"/sessions/{sid}/files"
    listing = client.post(url, json={}).json()
    artifact = listing["sources"][target]
    assert listing["files"][0]["editable"]
    edit_file = Path(session["worktreePath"]) / "src/page.tsx"
    version = client.post(url, json={"path": "src/page.tsx"}).json()
    proposal = {"operationId": str(uuid4()), "sourceArtifactId": artifact, "action": "edit",
        "path": version["path"], "head": version["head"], "sha256": version["sha256"], "content": "edited\n"}
    assert client.post(url + "/prepare", json={**proposal, "path": "src/hidden.ts"}).status_code == 409
    result = client.post(url + "/prepare", json=proposal)
    assert result.status_code == 200 and result.json()["actor"] == "user", result.text
    assert edit_file.read_text() == version["content"].replace("\r\n", "\n")
    apply = f'/sessions/{sid}/code-edits/{proposal["operationId"]}/apply'
    original = edit_file.read_bytes()
    edit_file.write_text("stale")
    assert client.post(apply, json={}).json()["state"] == "conflict"
    assert edit_file.read_text() == "stale"
    edit_file.write_bytes(original)
    proposal["operationId"] = str(uuid4())
    assert client.post(url + "/prepare", json=proposal).status_code == 200
    apply = f'/sessions/{sid}/code-edits/{proposal["operationId"]}/apply'
    assert client.post(apply, json={}).json()["state"] == "applied"
    assert edit_file.read_bytes() == b"edited\n"
    assert (source / "src/page.tsx").read_bytes() == b"uncommitted\n"


def test_phone_project_assignment_stays_in_isolated_repo(client, tmp_path, monkeypatch):
    from app.main import app, get_db
    from app import mobile
    from app.models import TaskRun
    from sqlmodel import select
    from test_operator_tools import configure

    source, url = register(client, tmp_path)
    session = client.post(url, json={"confirm": True}).json()
    sid = session["id"]
    configure(tmp_path, monkeypatch, mobile=[sid])
    codes = []
    monkeypatch.setattr(mobile, "matrix", lambda address: codes.append(address.split("#")[1]))
    monkeypatch.setattr(mobile.messages, "schedule_task_run_execution", lambda *args: None)
    assert client.post(f"/mobile/desktop/{sid}/pair").status_code == 200
    token = client.post("/mobile/action", json={"action": "pair", "token": codes[0]}).json()["token"]
    body = {"token": token, "action": "send", "text": "@frontend 修改前端页面的按钮标题"}
    assert client.post("/mobile/action", json=body).status_code == 403
    reply = client.post("/mobile/action", json={**body, "confirmed": True})
    assert reply.json().get("dispatch") == "queued", reply.text
    with next(app.dependency_overrides[get_db]()) as db:
        assert db.exec(select(TaskRun)).one().worktree_path == session["worktreePath"]
    assert client.post(f"/mobile/desktop/{sid}/revoke").status_code == 200
    assert client.post("/mobile/action", json=body).status_code == 403
    assert (source / "src/page.tsx").read_bytes() == b"uncommitted\n"


def test_project_owner_cannot_be_rebound_or_inherited(client, tmp_path):
    from app.main import app, get_db
    from app.external_workspaces import get_external_project_target

    source, url = register(client, tmp_path)
    session, other = [client.post(url, json={"confirm": True}).json() for _ in range(2)]
    wid = session["workspaceId"]
    target = session["activeFrontendTargetId"]
    assert session["worktreePath"] != other["worktreePath"]
    assert client.post(f"/workspaces/{wid}/external-targets/{target}/session", json={"confirm": True}).status_code == 409
    demo = client.post(f"/workspaces/{wid}/sessions", json={"title": "demo"}).json()
    assert client.patch(f'/sessions/{demo["id"]}/target-selection',
                        json={"frontendTargetId": target}).status_code == 409
    request = {"workspaceId": wid, "expectedTitle": session["title"],
               "expectedUpdatedAt": session["updatedAt"], "confirm": True}
    assert client.request("DELETE", f'/sessions/{session["id"]}', json=request).status_code == 204
    with next(app.dependency_overrides[get_db]()) as db:
        assert get_external_project_target(db, wid, target) is None
        assert get_external_project_target(db, wid, other["activeFrontendTargetId"])
        assert Path(get_external_project_target(db, wid, "external-page").root_path) == source
    assert Path(session["worktreePath"]).exists()
