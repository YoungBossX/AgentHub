from fixture_database import flush_fixture_rows
import json
import shutil
import subprocess
from collections.abc import Iterator
from pathlib import Path

import pytest
import app.diffs as diffs_module
import app.main as main_module
from fastapi.testclient import TestClient
from sqlalchemy.pool import StaticPool
from sqlmodel import Session as DbSession
from sqlmodel import SQLModel, select
from app.db_engine import create_runtime_engine as create_engine

from app.artifact_versions import record_artifact_version
from app.diffs import (
    _head_ref,
    _parse_numstat_value,
    capture_base_ref_for_worktree,
    collect_task_run_diff,
    git_diff_pathspec,
)
from app.external_workspaces import (
    ExternalWorkspaceRegistration,
    register_external_project_target,
)
from app.main import app, get_db
from app.models import (
    Agent,
    Artifact,
    ArtifactVersion,
    Diff,
    Review,
    Session,
    Task,
    TaskRun,
    TaskRunEvent,
    Workspace,
)
from app.reviews import create_scripted_review_for_task_run
from app.task_runs import create_task_run


REPO_ROOT = Path(__file__).resolve().parents[3]


@pytest.fixture
def demo_worktree(tmp_path: Path) -> Path:
    worktree = tmp_path / "session-worktree"
    demo_root = worktree / "apps" / "demo"
    shutil.copytree(REPO_ROOT / "apps" / "demo", demo_root, ignore=shutil.ignore_patterns("node_modules"))
    subprocess.run(["git", "init"], cwd=worktree, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.email", "test@example.com"], cwd=worktree, check=True)
    subprocess.run(["git", "config", "user.name", "AgentHub Test"], cwd=worktree, check=True)
    subprocess.run(["git", "add", "apps/demo"], cwd=worktree, check=True)
    subprocess.run(["git", "commit", "-m", "baseline"], cwd=worktree, check=True, capture_output=True)
    return worktree


@pytest.fixture
def db() -> Iterator[DbSession]:
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    SQLModel.metadata.create_all(engine)

    with DbSession(engine) as session:
        yield session


@pytest.fixture
def client(db: DbSession) -> Iterator[TestClient]:
    def override_db() -> Iterator[DbSession]:
        yield db

    app.dependency_overrides[get_db] = override_db
    try:
        yield TestClient(app)
    finally:
        app.dependency_overrides.clear()


def create_run_fixture(db: DbSession, worktree_path: Path) -> str:
    workspace = Workspace(
        name="AgentHub Demo",
        repo_url="local://apps/demo",
        root_path="apps/demo",
        default_branch="main",
    )
    session = Session(
        workspace_id=workspace.id,
        title="Diff session",
        bound_branch="main",
        worktree_path=str(worktree_path),
    )
    agent = Agent(
        name="Frontend Agent",
        role="frontend",
        adapter_type="scripted_mock",
        provider="local",
    )
    task = Task(
        session_id=session.id,
        title="Build login page",
        intent_type="frontend_change",
        assigned_agent_id=agent.id,
    )
    db.add(workspace)
    db.flush([workspace])
    db.add(session)
    db.add(agent)
    db.add(task)
    flush_fixture_rows(db); db.commit()

    task_run = create_task_run(db, task.id, adapter_type="scripted_mock")
    assert task_run.base_ref is not None
    return task_run.id


def mutate_worktree(worktree_path: Path) -> None:
    app_source = worktree_path / "apps/demo/src/App.tsx"
    app_source.write_text(
        app_source.read_text().replace(
            "Launchpad for a visible coding-agent change",
            "AgentHub Login Demo",
        ),
    )
    node_modules_file = worktree_path / "apps/demo/node_modules/transient-cache.txt"
    node_modules_file.parent.mkdir(parents=True, exist_ok=True)
    node_modules_file.write_text("this must not appear in stored diffs\n")


def expected_git_patch(worktree_path: Path, base_ref: str) -> str:
    return subprocess.run(
        ["git", "diff", "-p", base_ref, "--", *git_diff_pathspec()],
        cwd=worktree_path,
        check=True,
        capture_output=True,
    ).stdout.decode("utf-8")


def test_git_text_commands_decode_utf8_on_windows(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    def fake_run(*args, **kwargs):
        assert not kwargs.get("text") and not kwargs.get("encoding")
        output = "中文路径\r\n".encode("utf-8") + b"\xff\n"
        return subprocess.CompletedProcess(args[0], 0, stdout=output, stderr=b"")

    monkeypatch.setattr(diffs_module.subprocess, "run", fake_run)

    assert diffs_module._run_git(tmp_path, ["status"]) == "中文路径\r\n\ufffd\n"
    assert diffs_module._run_git_diff_no_index(tmp_path, ["a", "b"]) == "中文路径\r\n\ufffd\n"

    utf8_file = tmp_path / "中文.txt"
    utf8_file.write_text("第一行\n第二行\n", encoding="utf-8")
    assert diffs_module._line_count(utf8_file) == 2


@pytest.mark.parametrize("baseline", ["git", "snapshot"])
@pytest.mark.parametrize("eol", [b"\r\n", b"\n"], ids=["crlf", "lf"])
def test_stored_patch_recreates_exact_git_blobs(db, demo_worktree, eol, baseline):
    def git(*args, patch=None):
        return subprocess.run(
            ["git", "-c", "core.hooksPath=", *args], cwd=demo_worktree,
            input=patch, check=True, capture_output=True,
        ).stdout

    # Keep the fixture's original line endings regardless of Git for Windows defaults.
    (demo_worktree / ".gitattributes").write_bytes(b"patch-*.ts -text\n")
    tracked = "apps/demo/src/patch-base.ts"
    eof = "apps/demo/src/patch-eof.ts"
    (demo_worktree / tracked).write_bytes(b"// context" + eol + b"const n = 1" + eol)
    (demo_worktree / eof).write_bytes(b"// unchanged")
    git("add", ".gitattributes", tracked, eof)
    git("commit", "-m", "Pin byte-preserving fixture")
    run_id = create_run_fixture(db, demo_worktree)
    if baseline == "snapshot":
        run = db.get(TaskRun, run_id)
        db.get(Task, run.task_id).plan_json = json.dumps({"targetId": "demo-frontend"})
        metrics = json.loads(run.metrics_json)
        snapshot = diffs_module.capture_file_snapshot_for_worktree(
            str(demo_worktree), allowed_paths=["apps/demo/src"],
        )
        metrics["preRunCheckpoint"] = {
            "userEditBaseline": {"operationId": "fixture", "snapshotId": snapshot["snapshotId"]},
            "fileSnapshot": snapshot,
        }
        run.metrics_json = json.dumps(metrics)
        db.commit()
    changes = {
        tracked: b"// context" + eol + b"const n = 2  " + eol,
        eof: b"// unchanged" + eol,
        "apps/demo/src/patch-a.ts": b"// new\t " + eol,
        "apps/demo/src/patch-b.ts": b"// no newline  ",
    }
    for name, content in changes.items():
        (demo_worktree / name).write_bytes(content)

    artifact = collect_task_run_diff(db, run_id)
    db.expire_all()
    patch = db.get(Diff, artifact.id).patch_text.encode("utf-8")
    assert set(artifact.changed_files) == set(changes)
    assert (artifact.stats["additions"], artifact.stats["deletions"]) == (4, 2)
    flags = ["--3way"] if baseline == "git" else []
    git("apply", "--cached", *flags, "--whitespace=nowarn", patch=patch)
    for name, content in changes.items():
        assert git("show", ":" + name) == content


def test_default_diff_and_snapshot_exclude_protected_components(db, demo_worktree):
    run_id = create_run_fixture(db, demo_worktree)
    paths = [".env.local", "src/.env.example", "secrets/demo.txt",
             "src/secrets/demo.txt", "src/node_modules/example.ts"]
    for path in paths:
        child = demo_worktree / path
        child.parent.mkdir(exist_ok=True, parents=True)
        child.write_bytes(b"protected test fixture\n")
    (demo_worktree / "src/example.ts").write_bytes(b"// included\n")

    snapshot = diffs_module.capture_file_snapshot_for_worktree(str(demo_worktree))
    assert not any(path.startswith(".git/") for path in snapshot["files"])
    assert not set(paths).intersection(snapshot["files"])
    assert "src/example.ts" in snapshot["files"]
    assert collect_task_run_diff(db, run_id).changed_files == ["src/example.ts"]


def test_collect_task_run_diff_stores_git_patch_and_excludes_node_modules(
    db: DbSession,
    demo_worktree: Path,
) -> None:
    task_run_id = create_run_fixture(db, demo_worktree)
    task_run = db.get(TaskRun, task_run_id)
    assert task_run is not None
    base_ref = task_run.base_ref
    assert base_ref is not None
    mutate_worktree(demo_worktree)

    diff_artifact = collect_task_run_diff(db, task_run_id)

    stored_run = db.get(TaskRun, task_run_id)
    artifact = db.get(Artifact, diff_artifact.artifact_id)
    stored_diff = db.get(Diff, diff_artifact.id)
    event = db.exec(
        select(TaskRunEvent).where(
            TaskRunEvent.task_run_id == task_run_id,
            TaskRunEvent.event_type == "artifact.diff.ready",
        )
    ).one()

    assert artifact is not None
    assert stored_diff is not None
    assert stored_run is not None
    assert artifact.artifact_type == "diff"
    assert artifact.status == "ready"
    assert stored_diff.base_ref == base_ref
    assert stored_diff.head_ref == stored_run.head_ref
    assert stored_diff.patch_text == expected_git_patch(demo_worktree, base_ref)
    assert "AgentHub Login Demo" in stored_diff.patch_text
    assert "node_modules" not in stored_diff.patch_text
    assert json.loads(stored_diff.changed_files_json) == ["apps/demo/src/App.tsx"]
    assert json.loads(stored_diff.stats_json)["filesChanged"] == 1
    assert json.loads(event.payload_json)["artifactId"] == artifact.id

    version = db.exec(
        select(ArtifactVersion).where(ArtifactVersion.artifact_id == artifact.id)
    ).one()
    assert version.version == 1
    assert version.source_task_run_id == task_run_id
    assert version.git_base_ref == base_ref
    assert version.git_head_ref == stored_run.head_ref
    assert json.loads(version.changed_files_json) == ["apps/demo/src/App.tsx"]
    assert "Diff captured 1 changed file" in version.summary


def test_collect_task_run_diff_includes_untracked_files(
    db: DbSession,
    demo_worktree: Path,
) -> None:
    task_run_id = create_run_fixture(db, demo_worktree)
    new_component = demo_worktree / "apps/demo/src/BreakoutGame.tsx"
    new_component.write_text(
        "export default function BreakoutGame() {\n"
        "  return <canvas aria-label=\"Breakout game\" />\n"
        "}\n"
    )

    diff_artifact = collect_task_run_diff(db, task_run_id)

    assert "apps/demo/src/BreakoutGame.tsx" in diff_artifact.changed_files
    assert "new file mode" in diff_artifact.patch_text
    assert "BreakoutGame" in diff_artifact.patch_text
    assert diff_artifact.stats["filesChanged"] == 1
    assert diff_artifact.stats["files"][0]["path"] == "apps/demo/src/BreakoutGame.tsx"
    assert diff_artifact.stats["files"][0]["additions"] == 3


def test_external_task_run_diff_uses_allowed_paths_and_excludes_denied(
    db: DbSession,
    tmp_path: Path,
) -> None:
    external_root = tmp_path / "external-app"
    (external_root / "src").mkdir(parents=True)
    (external_root / "src" / "App.tsx").write_text("export default 'before'\n")
    subprocess.run(["git", "init"], cwd=external_root, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.email", "test@example.com"], cwd=external_root, check=True)
    subprocess.run(["git", "config", "user.name", "AgentHub Test"], cwd=external_root, check=True)
    subprocess.run(["git", "add", "."], cwd=external_root, check=True)
    subprocess.run(["git", "commit", "-m", "baseline"], cwd=external_root, check=True, capture_output=True)

    workspace = Workspace(
        name="AgentHub Demo",
        repo_url="local://apps/demo",
        root_path="apps/demo",
        default_branch="main",
    )
    session = Session(
        workspace_id=workspace.id,
        title="External diff session",
        bound_branch="main",
        worktree_path=".worktrees/external-diff-session",
    )
    agent = Agent(name="Frontend Agent", role="frontend", adapter_type="codex", provider="local")
    db.add(workspace)
    db.flush([workspace])
    db.add(session)
    db.add(agent)
    db.commit()
    db.refresh(workspace)
    register_external_project_target(
        db,
        workspace,
        ExternalWorkspaceRegistration(
            target_id="external-diff-app",
            name="External Diff App",
            root_path=str(external_root),
            project_type="vite-react",
            allowed_paths=["src"],
        ),
    )
    task = Task(
        session_id=session.id,
        title="External frontend change",
        intent_type="frontend_change",
        assigned_agent_id=agent.id,
        plan_json=json.dumps(
            {
                "targetId": "external-diff-app",
                "safeTarget": "src",
                "files": ["src/App.tsx"],
            },
            separators=(",", ":"),
        ),
    )
    db.add(task)
    db.commit()
    db.refresh(task)
    task_run = create_task_run(db, task.id)
    (external_root / "src" / "App.tsx").write_text("export default 'after'\n")
    (external_root / ".env").write_text("SECRET=hidden\n")

    diff_artifact = collect_task_run_diff(db, task_run.id)
    stored_artifact = db.get(Artifact, diff_artifact.artifact_id)
    assert stored_artifact is not None
    metadata = json.loads(stored_artifact.meta_json)
    ready_event = db.exec(
        select(TaskRunEvent)
        .where(TaskRunEvent.task_run_id == task_run.id)
        .where(TaskRunEvent.event_type == "artifact.diff.ready")
    ).one()
    event_payload = json.loads(ready_event.payload_json)

    assert task_run.worktree_path == str(external_root.resolve())
    assert diff_artifact.changed_files == ["src/App.tsx"]
    assert ".env" not in diff_artifact.patch_text
    assert "export default 'after'" in diff_artifact.patch_text
    assert metadata["providerEvidence"]["taskRunId"] == task_run.id
    assert metadata["providerEvidence"]["adapterType"] == "codex"
    assert metadata["providerEvidence"]["changedFiles"] == ["src/App.tsx"]
    assert event_payload["providerEvidence"]["adapterType"] == "codex"


def test_non_git_external_task_run_diff_uses_pre_run_file_snapshot(
    db: DbSession,
    tmp_path: Path,
) -> None:
    external_root = tmp_path / "non-git-app"
    (external_root / "src").mkdir(parents=True)
    (external_root / "src" / "App.tsx").write_text(
        "export default function App() {\n"
        "  return <h1>Before</h1>\n"
        "}\n"
    )
    (external_root / "src" / "Old.ts").write_text("export const oldValue = true\n")

    workspace = Workspace(
        name="AgentHub Demo",
        repo_url="local://apps/demo",
        root_path="apps/demo",
        default_branch="main",
    )
    session = Session(
        workspace_id=workspace.id,
        title="External non-git diff session",
        bound_branch="main",
        worktree_path=".worktrees/external-non-git-diff-session",
    )
    agent = Agent(name="Frontend Agent", role="frontend", adapter_type="codex", provider="local")
    db.add(workspace)
    db.flush([workspace])
    db.add(session)
    db.add(agent)
    db.commit()
    db.refresh(workspace)
    register_external_project_target(
        db,
        workspace,
        ExternalWorkspaceRegistration(
            target_id="external-non-git-diff-app",
            name="External Non Git Diff App",
            root_path=str(external_root),
            project_type="vite-react",
            allowed_paths=["src"],
            denied_paths=[".env", "node_modules", ".git"],
        ),
    )
    task = Task(
        session_id=session.id,
        title="External non-git frontend change",
        intent_type="frontend_change",
        assigned_agent_id=agent.id,
        plan_json=json.dumps(
            {
                "targetId": "external-non-git-diff-app",
                "safeTarget": "src",
                "files": ["src/App.tsx", "src/New.ts"],
            },
            separators=(",", ":"),
        ),
    )
    db.add(task)
    db.commit()
    db.refresh(task)

    task_run = create_task_run(db, task.id)
    checkpoint = json.loads(task_run.metrics_json)["preRunCheckpoint"]
    assert task_run.base_ref is None
    assert checkpoint["fileSnapshot"]["available"] is True
    assert checkpoint["fileSnapshot"]["snapshotId"].startswith("filesystem-snapshot:")

    (external_root / "src" / "App.tsx").write_text(
        "export default function App() {\n"
        "  return <h1>After</h1>\n"
        "}\n"
    )
    (external_root / "src" / "New.ts").write_text("export const newValue = true\n")
    (external_root / "src" / "Old.ts").unlink()
    (external_root / ".env").write_text("SECRET=hidden\n")
    (external_root / "node_modules").mkdir()
    (external_root / "node_modules" / "cache.txt").write_text("hidden cache\n")

    diff_artifact = collect_task_run_diff(db, task_run.id)

    stored_run = db.get(TaskRun, task_run.id)
    assert stored_run is not None
    assert stored_run.base_ref == checkpoint["fileSnapshot"]["snapshotId"]
    assert stored_run.head_ref is not None
    assert stored_run.head_ref.startswith("filesystem-snapshot:")
    assert diff_artifact.changed_files == [
        "src/App.tsx",
        "src/New.ts",
        "src/Old.ts",
    ]
    assert "diff --git a/src/App.tsx b/src/App.tsx" in diff_artifact.patch_text
    assert "+  return <h1>After</h1>" in diff_artifact.patch_text
    assert "new file mode 100644" in diff_artifact.patch_text
    assert "deleted file mode 100644" in diff_artifact.patch_text
    assert "SECRET=hidden" not in diff_artifact.patch_text
    assert "node_modules" not in diff_artifact.patch_text
    assert diff_artifact.stats["filesChanged"] == 3

    manual_review_response = create_scripted_review_for_task_run(db, task_run.id)
    assert manual_review_response.reviewed_diff_artifact_id == diff_artifact.artifact_id
    assert manual_review_response.files_reviewed == [
        "src/App.tsx",
        "src/New.ts",
        "src/Old.ts",
    ]


def test_legacy_non_git_external_task_run_without_snapshot_falls_back_to_empty_base(
    db: DbSession,
    tmp_path: Path,
) -> None:
    external_root = tmp_path / "legacy-non-git-app"
    (external_root / "src").mkdir(parents=True)
    (external_root / "src" / "App.tsx").write_text(
        "export default function App() {\n"
        "  return <h1>Already generated</h1>\n"
        "}\n"
    )
    (external_root / ".env").write_text("SECRET=hidden\n")

    workspace = Workspace(
        name="AgentHub Demo",
        repo_url="local://apps/demo",
        root_path="apps/demo",
        default_branch="main",
    )
    session = Session(
        workspace_id=workspace.id,
        title="Legacy external non-git diff session",
        bound_branch="main",
        worktree_path=".worktrees/legacy-external-non-git-diff-session",
    )
    agent = Agent(name="Frontend Agent", role="frontend", adapter_type="codex", provider="local")
    db.add(workspace)
    db.flush([workspace])
    db.add(session)
    db.add(agent)
    db.commit()
    db.refresh(workspace)
    register_external_project_target(
        db,
        workspace,
        ExternalWorkspaceRegistration(
            target_id="external-legacy-non-git-diff-app",
            name="External Legacy Non Git Diff App",
            root_path=str(external_root),
            project_type="vite-react",
            allowed_paths=["src"],
            denied_paths=[".env", "node_modules", ".git"],
        ),
    )
    task = Task(
        session_id=session.id,
        title="Legacy external frontend change",
        intent_type="frontend_change",
        assigned_agent_id=agent.id,
        plan_json=json.dumps(
            {
                "targetId": "external-legacy-non-git-diff-app",
                "safeTarget": "src",
                "files": ["src/App.tsx"],
            },
            separators=(",", ":"),
        ),
    )
    db.add(task)
    db.commit()
    db.refresh(task)
    task_run = create_task_run(db, task.id)
    metrics = json.loads(task_run.metrics_json)
    metrics["preRunCheckpoint"].pop("fileSnapshot", None)
    task_run.metrics_json = json.dumps(metrics, separators=(",", ":"))
    db.add(task_run)
    db.commit()
    db.refresh(task_run)

    diff_artifact = collect_task_run_diff(db, task_run.id)
    review = create_scripted_review_for_task_run(db, task_run.id)

    assert diff_artifact.base_ref == "filesystem-snapshot:empty"
    assert diff_artifact.changed_files == ["src/App.tsx"]
    assert "new file mode 100644" in diff_artifact.patch_text
    assert "Already generated" in diff_artifact.patch_text
    assert "SECRET=hidden" not in diff_artifact.patch_text
    assert review.reviewed_diff_artifact_id == diff_artifact.artifact_id


def test_diff_api_returns_stored_diff_artifacts(
    client: TestClient,
    db: DbSession,
    demo_worktree: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        main_module,
        "require_task_run_artifact_scope_passed",
        lambda db, task_run_id: None,
    )
    task_run_id = create_run_fixture(db, demo_worktree)
    mutate_worktree(demo_worktree)

    create_response = client.post(f"/task-runs/{task_run_id}/diff")
    list_response = client.get(f"/task-runs/{task_run_id}/diffs")
    reviews_response = client.get(f"/task-runs/{task_run_id}/reviews")
    manual_review_response = client.post(f"/task-runs/{task_run_id}/review")

    assert create_response.status_code == 201
    assert list_response.status_code == 200
    assert reviews_response.status_code == 200
    assert manual_review_response.status_code == 201
    created = create_response.json()
    listed = list_response.json()
    reviews = reviews_response.json()
    assert created["artifactType"] == "diff"
    assert created["changedFiles"] == ["apps/demo/src/App.tsx"]
    assert created["patchText"] == listed[0]["patchText"]
    assert "node_modules" not in created["patchText"]
    assert len(reviews) == 1
    assert reviews[0]["artifactType"] == "review"
    assert reviews[0]["reviewedDiffArtifactId"] == created["artifactId"]
    assert reviews[0]["status"] == "passed"
    assert reviews[0]["riskLevel"] == "low"
    assert reviews[0]["adapterType"] == "scripted_mock"
    assert reviews[0]["filesReviewed"] == ["apps/demo/src/App.tsx"]
    assert manual_review_response.json()["id"] == reviews[0]["id"]

    task_run = db.get(TaskRun, task_run_id)
    assert task_run is not None
    task = db.get(Task, task_run.task_id)
    assert task is not None
    ledger_response = client.get(f"/sessions/{task.session_id}/ledger")
    assert ledger_response.status_code == 200
    ledger = ledger_response.json()
    assert ledger["latestTaskRunId"] == task_run_id
    assert ledger["latestDiffArtifactId"] == created["artifactId"]
    assert ledger["latestChangedFiles"] == ["apps/demo/src/App.tsx"]
    assert "Review: Scripted Review Agent passed" in ledger["summaryMd"]

    stored_review = db.get(Review, reviews[0]["id"])
    assert stored_review is not None
    assert stored_review.reviewed_diff_artifact_id == created["artifactId"]
    review_artifact = db.get(Artifact, reviews[0]["artifactId"])
    assert review_artifact is not None
    review_metadata = json.loads(review_artifact.meta_json)
    assert review_metadata["providerEvidence"]["adapterType"] == "scripted_mock"
    assert review_metadata["originProviderEvidence"]["adapterType"] == "scripted_mock"

    versions_response = client.get(f"/artifacts/{created['artifactId']}/versions")
    assert versions_response.status_code == 200
    versions = versions_response.json()
    assert versions[0]["artifactId"] == created["artifactId"]
    assert versions[0]["version"] == 1
    assert versions[0]["changedFiles"] == ["apps/demo/src/App.tsx"]


def test_artifact_versions_support_followup_v2_parent_chain(
    client: TestClient,
    db: DbSession,
    demo_worktree: Path,
) -> None:
    task_run_id = create_run_fixture(db, demo_worktree)
    mutate_worktree(demo_worktree)
    first_diff = collect_task_run_diff(db, task_run_id)
    task_run = db.get(TaskRun, task_run_id)
    assert task_run is not None

    followup_artifact = Artifact(
        task_run_id=task_run_id,
        artifact_type="diff",
        title="Follow-up diff",
        status="ready",
        version=2,
    )
    db.add(followup_artifact)
    db.commit()
    db.refresh(followup_artifact)

    followup_version = record_artifact_version(
        db,
        followup_artifact,
        parent_artifact_id=first_diff.artifact_id,
        source_task_run_id=task_run_id,
        git_base_ref=task_run.base_ref,
        git_head_ref="followup-head",
        changed_files=["apps/demo/src/App.tsx"],
        summary="Follow-up artifact version for v2 evidence.",
    )

    response = client.get(f"/artifacts/{followup_artifact.id}/versions")

    assert response.status_code == 200
    assert followup_version.version == 2
    payload = response.json()
    assert payload == [
        {
            "id": followup_version.id,
            "artifactId": followup_artifact.id,
            "version": 2,
            "sourceTaskRunId": task_run_id,
            "parentArtifactId": first_diff.artifact_id,
            "gitBaseRef": task_run.base_ref,
            "gitHeadRef": "followup-head",
            "changedFiles": ["apps/demo/src/App.tsx"],
            "summary": "Follow-up artifact version for v2 evidence.",
            "createdAt": payload[0]["createdAt"],
        }
    ]


def test_parse_numstat_value_handles_binary_and_normal() -> None:
    assert _parse_numstat_value("0") == 0
    assert _parse_numstat_value("42") == 42
    assert _parse_numstat_value("-") == 0
    with pytest.raises(ValueError):
        _parse_numstat_value("")
    with pytest.raises(ValueError):
        _parse_numstat_value("not-a-number")


def test_head_ref_appends_worktree_suffix_when_changes_present(
    demo_worktree: Path,
) -> None:
    head = _head_ref(demo_worktree, has_worktree_changes=False)
    assert "+worktree" not in head
    assert len(head) == 40

    head_with_changes = _head_ref(demo_worktree, has_worktree_changes=True)
    assert head_with_changes.endswith("+worktree")
    assert head_with_changes.startswith(head)


def test_capture_base_ref_for_worktree_succeeds_in_git_repo(
    demo_worktree: Path,
) -> None:
    ref = capture_base_ref_for_worktree(str(demo_worktree))
    assert ref is not None
    assert len(ref) == 40


def test_capture_base_ref_for_worktree_returns_none_for_non_git_dir(
    tmp_path: Path,
) -> None:
    ref = capture_base_ref_for_worktree(str(tmp_path))
    assert ref is None
