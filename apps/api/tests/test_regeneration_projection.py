"""The single-message path must agree with a shared session view without reading the full history."""
import json

import pytest
from sqlalchemy import event, insert
from sqlmodel import Session as DbSession, SQLModel, select

from app.db_engine import create_runtime_engine
from app.message_regeneration import SCHEMA, public_regeneration, regeneration_view
from app.models import Message, Session, Task, Workspace


def seed_history(engine, size):
    with DbSession(engine) as db:
        db.add(Workspace(id="w", name="Fixture", root_path=".", repo_url="local://fixture", default_branch="main"))
        db.flush()
        for key in ("main", "other"):
            db.add(Session(id=key, workspace_id="w", title=key, bound_branch="main", worktree_path=f"fixture/{key}"))
        db.flush()
        if size > 2:
            db.execute(insert(Message.__table__), [
                dict(id=f"history-{n}", session_id="main", sender_type="user", content_md="history " * 64)
                for n in range(size - 2)
            ])
        claim = json.dumps(dict(schemaVersion=SCHEMA, kind="request", operationId="request", state="submitted"))
        db.add(Message(id="request", session_id="main", sender_type="user", content_md="source " * 2048,
                       regeneration_json=claim))
        db.add(Message(id="foreign", session_id="other", sender_type="user", content_md="foreign",
                       regeneration_json=claim.replace("submitted", "preparing")))
        db.flush()
        db.add(Message(id="reply", session_id="main", sender_type="agent", content_md="answer",
                       parent_message_id="request"))
        db.commit()


@pytest.fixture
def engine():
    engine = create_runtime_engine("sqlite://")
    try:
        SQLModel.metadata.create_all(engine)
        seed_history(engine, 60)
        yield engine
    finally:
        engine.dispose()


@pytest.mark.parametrize("key", ["request", "reply"])
def test_single_response_does_not_hydrate_history_or_parent_body(engine, key):
    with DbSession(engine) as db:
        row = db.get(Message, key)
        loaded, queries = [], []
        event.listen(db, "loaded_as_persistent", lambda _, obj: loaded.append(obj.id))
        event.listen(db.connection(), "before_cursor_execute", lambda c, cur, stmt, *args: queries.append(stmt))
        lineage, action = public_regeneration(db, row)
        assert lineage == {"kind": "request", "operationId": "request", "state": "submitted"}
        if key == "request":
            assert action is None and not queries
        else:
            assert action == {"kind": "request", "available": True, "reason": None}
            assert set(loaded) <= {"request"}
            assert all("content_md" not in stmt and "context_json" not in stmt for stmt in queries)


@pytest.mark.parametrize("case", ["diagnostic", "non_user_parent", "foreign", "own", "unfinished", "preparing", "invalid"])
def test_single_response_matches_shared_view(engine, case):
    with DbSession(engine) as db:
        row = db.get(Message, "reply")
        if case == "diagnostic":
            row.message_kind = "group_execution_error"
        if case == "non_user_parent":
            db.get(Message, "request").sender_type = "agent"
        if case == "foreign":
            row.parent_message_id = "foreign"
        if case == "own":
            row.regeneration_json = json.dumps({"schemaVersion": SCHEMA, "operationId": "own"})
        if case == "unfinished":
            db.add(Task(session_id="main", title="wait", intent_type="frontend_change",
                        created_by_message_id="request", status="waiting_approval"))
        if case in {"invalid", "preparing"}:
            db.get(Message, "history-0").regeneration_json = "{" if case == "invalid" else '{"state":"preparing"}'
        db.commit()
    with DbSession(engine) as db:
        row = db.get(Message, "reply")
        result = public_regeneration(db, row)
        rows = list(db.exec(select(Message).where(Message.session_id == "main")).all())
        assert result == public_regeneration(db, row, regeneration_view(db, "main", rows))
        lineage, action = result
        if case == "foreign":
            assert result == (None, None)
        elif case in {"diagnostic", "non_user_parent"}:
            assert lineage["operationId"] == "request" and action is None
        else:
            assert lineage["operationId"] == ("own" if case == "own" else "request")
            assert action["available"] == (case not in {"unfinished", "preparing"})
