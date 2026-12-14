"""One explicitly authorized, bounded billing run on disposable Demo files."""
import asyncio
import json
import os

import pytest
from sqlmodel import select

from app.claude_code_adapter import SubprocessClaudeCodeRunner
from app.codex_adapter import SubprocessCodexRunner
from app.group_execution import enqueue_ready_group_tasks
from app.group_summaries import capture_group_evidence
from app.models import Message, Session, TaskRun
from app.planning import plan_for_message
from app.run_engine import BoundedRunDispatcher
from app.worker_dialogue import WAIT, dialogue_view
from test_bot_identities_live import runtime
from test_custom_agents import save


@pytest.mark.skipif(os.getenv("AGENTHUB_TEST_LIVE_DIALOGUE") != "1", reason="Requires explicit native CLI approval")
def test_live_consultation_and_two_writes(runtime, monkeypatch):
    db, source = runtime
    launches = []

    def limit(cls, name):
        start = cls.start

        def checked(self, command, cwd, **kwargs):
            if launches.count(name) >= 2 or cwd.resolve() != source.parents[2].resolve():
                raise RuntimeError("Live acceptance budget or worktree mismatch")
            launches.append(name)
            return start(self, command, cwd, **kwargs)

        monkeypatch.setattr(cls, "start", checked)

    limit(SubprocessCodexRunner, "codex")
    limit(SubprocessClaudeCodeRunner, "claude_code")
    monkeypatch.setattr("app.group_planning.apply_native_group_plan", lambda *args: None)
    common = ("This is a two-worker group protocol acceptance. Only edit apps/demo/src/App.tsx "
              "when your turn explicitly calls for an edit. Do not run tests, install anything, "
              "use network or change git. Preserve all other content. ")
    a = save(db, mention_alias="alpha", display_name="Alpha", system_prompt=common + (
        "You own ONLY the h1. Check the Group turn JSON at the end. If your inbox has NO reply, "
        "do not use any tools or edit anything. Your entire final answer MUST be exactly this single line:\n"
        'AGENTHUB_ACTION {"kind":"ask","to":"bravo","text":"What heading should I use?"}\n'
        "If inbox has a reply, use the exact heading from that reply to replace only the h1 text. "
        "Then report the edit normally without an action."))
    b = save(db, mention_alias="bravo", display_name="Bravo", provider_id="local-claude-code-cli",
             tool_policy="claude_file_edit", system_prompt=common + (
        "Check Group turn JSON at the end. If purpose is ask, do not use any tools or change anything. "
        "Your entire final answer MUST be exactly this single line:\n"
        'AGENTHUB_ACTION {"kind":"reply","to":"parent","text":"Amber Orchard"}\n'
        "If purpose is null, ONLY change the Continue button label to Open Orchard. "
        "Do not touch the heading. Report the edit normally without an action."))
    msg = Message(session_id=db.exec(select(Session)).one().id, sender_type="user",
                  content_md="@alpha @bravo update the demo app heading and button. "
                             "Alpha must consult Bravo before editing. Follow your Group turn instructions.",
                  context_json='{"interactiveGroup":true,"_botMode":"coordinated"}')
    db.add(msg)
    db.commit()
    first, second = plan_for_message(db, msg, msg.content_md)
    assert len(enqueue_ready_group_tasks(db)) == 1
    dispatcher = BoundedRunDispatcher(max_concurrency=1)
    for index, (adapter, owner, status) in enumerate([
        ("codex", a.id, "interrupted"), ("claude_code", b.id, "completed"),
        ("codex", a.id, "completed"), ("claude_code", b.id, "completed"),
    ]):
        ids = asyncio.run(dispatcher.run_once(db))
        assert len(ids) == 1
        db.expire_all()
        run = db.get(TaskRun, ids[0])
        metrics = json.loads(run.metrics_json)
        print("Turn", index + 1, metrics["adapterType"], run.state, run.error_code, flush=True)
        assert launches[index:] == [adapter]
        assert metrics["agentSelection"]["customProfile"]["id"] == owner
        assert run.state == status
        assert run.error_code == (WAIT if index == 0 else None)
    view = dialogue_view(db, msg.session_id, msg.id)
    assert not view["waiting"] and len(view["tasks"]) == 3
    ask, reply = view["messages"]
    assert ask["from"] == first.id and ask["to"] == reply["from"] and reply["to"] == first.id
    assert ask["deliveredRunId"] == reply["runId"] and reply["deliveredRunId"]
    assert reply["text"] == "Amber Orchard" and run.task_id == second.id
    result = (source / "App.tsx").read_text(encoding="utf-8")
    assert "Amber Orchard" in result and "Open Orchard" in result
    evidence = capture_group_evidence(db, msg.id)
    assert evidence and evidence["outcome"] == "completed"
    assert [any(a["type"] == "diff" for a in t["artifacts"]) for t in evidence["tasks"]] == [True, True, False]
