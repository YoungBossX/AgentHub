"""Opt-in, billed native execution in a disposable Demo repository only."""
import asyncio
import json
import os

import pytest
from sqlmodel import select

from app.bot_settings import BotSettings
from app.group_execution import enqueue_ready_group_tasks
from app.group_summaries import capture_group_evidence
from app.models import TaskRun
from app.run_engine import BoundedRunDispatcher
from test_custom_agents import save
from test_group_auto_execution import group, group_runtime


@pytest.fixture
def runtime(tmp_path, tmp_path_factory):
    # Windows pytest parents have owner-only ACLs. Place only the disposable
    # checkout directly in the script-created run directory, not the database.
    from uuid import uuid4

    base = tmp_path_factory.getbasetemp()
    if base.name != "pytest" or not base.parent.name.startswith("agenthub-pytest-api."):
        pytest.fail("Use pnpm test:api with the isolated API test runner.")
    yield from group_runtime(tmp_path, base.parent / f"demo-{uuid4()}")


@pytest.mark.skipif(os.getenv("AGENTHUB_TEST_LIVE_BOT_PAIR") != "1", reason="Requires explicit local native CLI approval")
def test_live_same_duty_identity_and_serial_delivery(runtime):
    db, source = runtime
    instructions = ("Only edit apps/demo/src/App.tsx. Follow the precise assignment in your Bot memory. "
                    "Keep every other element unchanged, including edits already made by teammates. "
                    "Do not run tests, install packages, use the network or change git. Give a short report.")
    a = save(db, mention_alias="writer-a", display_name="Writer", role="auto", system_prompt=instructions,
             bot_settings=BotSettings(duty="UI writer", memory="Only set the h1 text to Orchard Workspace."))
    b = save(db, mention_alias="writer-b", display_name="Writer", role="auto", system_prompt=instructions,
             provider_id="local-claude-code-cli", tool_policy="claude_file_edit",
             bot_settings=BotSettings(duty="UI writer", memory="Only change the Continue button label to Open Orchard."))
    tasks = group(db, content="@writer-a @writer-b update the demo app heading and button using each Bot's assigned copy")
    assert len(tasks) == 2
    assert len(enqueue_ready_group_tasks(db)) == 1
    asyncio.run(BoundedRunDispatcher(max_concurrency=1).run_until_idle(db))
    db.expire_all()
    runs = db.exec(select(TaskRun).order_by(TaskRun.created_at)).all()
    outcome = [(json.loads(r.metrics_json).get("adapterType"), r.state, r.error_code) for r in runs]
    print("Native runs", outcome)
    assert outcome == [("codex", "completed", None), ("claude_code", "completed", None)]
    assert [r.task_id for r in runs] == [t.id for t in tasks]
    assert [json.loads(r.metrics_json)["agentSelection"]["customProfile"]["id"] for r in runs] == [a.id, b.id]
    result = (source / "App.tsx").read_text(encoding="utf-8")
    assert "Orchard Workspace" in result and "Open Orchard" in result
    evidence = capture_group_evidence(db, tasks[0].created_by_message_id)
    assert evidence and evidence["outcome"] == "completed"
    assert [t["agentProfileId"] for t in evidence["tasks"]] == [a.id, b.id]
    assert all(any(a["type"] == "diff" for a in t["artifacts"]) for t in evidence["tasks"])
    print("Verified both edits, distinct owner IDs, two Diff artifacts and completed group evidence.")
