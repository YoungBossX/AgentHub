"""Run python -m benchmarks.session_refresh using disposable in-memory SQLite."""
from uuid import UUID

from sqlalchemy import update
from sqlalchemy.pool import StaticPool
from sqlmodel import SQLModel, Session as DbSession, create_engine

from app.deployments import DeployService
from app.diffs import list_task_run_diffs
from app.events import format_session_cursor, latest_session_event_cursor, list_session_events
from app.models import Artifact, Deployment, Diff, Preview, Review, Session, Task, TaskRun, TaskRunEvent
from app.previews import PreviewService
from app.reviews import list_task_run_reviews
from benchmarks.session_reads import START, measure, setup


def add_details(db):
    for i in range(100):
        for kind in ("diff", "review", "preview", "deployment"):
            db.add(Artifact(id=f"{kind}{i:03}", task_run_id="r", artifact_type=kind, title=kind,
                            status="ready", created_at=START, updated_at=START))
    db.flush()
    for i in range(100):
        db.add_all([
            Diff(id=str(i), artifact_id=f"diff{i:03}", base_ref="a", head_ref="b", patch_text="demo"),
            Review(id=str(i), artifact_id=f"review{i:03}", reviewed_diff_artifact_id=f"diff{i:03}",
                   adapter_type="scripted_mock", status="passed", risk_level="low", summary="ok"),
            Preview(id=str(i), artifact_id=f"preview{i:03}", port=45000, url="http://127.0.0.1:45000",
                    command="vite", health_status="stopped"),
            Deployment(id=str(i), artifact_id=f"deployment{i:03}", provider="mock", environment="demo",
                       status="ready", created_at=START, updated_at=START),
        ])
    db.commit()


def main():
    engine = create_engine("sqlite://", poolclass=StaticPool)
    SQLModel.metadata.create_all(engine)
    with DbSession(engine) as db:
        setup(db)
        # The shared fixture includes 200 empty review parents for another benchmark.
        db.execute(update(Artifact).values(artifact_type="document"))
        db.add(Session(id="peer", workspace_id="w", title="peer", bound_branch="peer", worktree_path="peer"))
        db.flush()
        db.add(Task(id="peer", session_id="peer", title="peer", intent_type="test"))
        db.flush()
        db.add(TaskRun(id="peer", task_id="peer", agent_id="a", state="running", worktree_path="peer"))
        db.flush()
        add_details(db)
        after = format_session_cursor(db.get(TaskRunEvent, str(UUID(int=48900))))

    for reader in (list_task_run_diffs, list_task_run_reviews, PreviewService().list_task_run_previews,
                   DeployService().list_task_run_deployments):
        print(reader.__name__, measure(engine, lambda db: reader(db, "r")), flush=True)
    for size in (0, 1000, 10000):
        with DbSession(engine) as db:
            db.execute(update(TaskRunEvent).where(TaskRunEvent.sequence > 50000 - size).values(task_run_id="peer"))
            db.commit()
        print("latest", size, measure(engine, lambda db: latest_session_event_cursor(db, "s")), flush=True)
        if size == 1000:
            print("resume", measure(engine, lambda db: [event.id for event in list_session_events(
                db, "s", after=after, through=latest_session_event_cursor(db, "s"), limit=100)]), flush=True)
    engine.dispose()


if __name__ == "__main__":
    main()
