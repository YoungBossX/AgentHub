from datetime import timedelta
from sqlmodel import select
from app.models import Agent, Session, Task, TaskRun, Workspace, utc_now
from app.dependencies import get_db
from app.main import app
from test_sessions import client, temp_repo


def test_activity_only_projects_current_attempt_in_live_workspace(client, temp_repo):
    ws = client.get("/workspaces/demo").json()["id"]
    with next(app.dependency_overrides[get_db]()) as db:
        agent = db.exec(select(Agent)).first()
        other = Workspace(name="Other", repo_url="other", root_path="other", default_branch="main")
        db.add(other)
        db.commit()
        for name in ["ask", "failed", "plan", "retry", "archived", "foreign", "done"]:
            session = Session(title=name, workspace_id=other.id if name == "foreign" else ws,
                              worktree_path="PRIVATE_" + name, bound_branch="main",
                              archived_at=utc_now() if name == "archived" else None)
            db.add(session)
            db.flush()
            task = Task(session_id=session.id, title=name, intent_type="frontend_change",
                        plan_json='{"pmoDecision":{"state":"pending_review"}}')
            db.add(task)
            db.flush()
            if name != "plan":
                state = {"ask": "interrupted", "done": "completed"}.get(name, "failed")
                db.add(TaskRun(task_id=task.id, agent_id=agent.id, state=state, worktree_path="PRIVATE",
                               error_message="PRIVATE", error_code="WORKER_WAITING" if name == "ask" else None))
                if name == "retry":
                    db.add(TaskRun(task_id=task.id, agent_id=agent.id, state="streaming", worktree_path="PRIVATE",
                                   created_at=utc_now() + timedelta(seconds=1)))
            db.commit()
    response = client.get(f"/workspaces/{ws}/activity")
    assert response.status_code == 200 and "PRIVATE" not in response.text
    assert {x["title"]:x["state"] for x in response.json()["items"]} == {
        "ask":"collaboration", "failed":"failed", "plan":"pending_review", "done":"completed"}
    assert client.get("/workspaces/missing/activity").status_code == 404
