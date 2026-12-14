"""Billed, opt-in only. The first-turn marker never enters AgentHub history."""
import json
import os
from uuid import uuid4

import pytest
from sqlmodel import Session as DbSession

from app.claude_code_adapter import SubprocessClaudeCodeRunner
from app.codex_adapter import SubprocessCodexRunner
from app.task_runs import metrics_for_run
from test_bot_identities_live import runtime
from test_custom_agents import save
from test_native_bot_sessions import direct, execute


@pytest.mark.skipif(os.getenv("AGENTHUB_TEST_LIVE_NATIVE_SESSION") != "1", reason="Requires native CLI approval")
@pytest.mark.parametrize("claude", [False, True], ids=["codex", "claude"])
def test_live_continuity(runtime, monkeypatch, claude):
    db, source = runtime
    provider = "claude_code" if claude else "codex"
    save(db, mention_alias="alpha", system_prompt=(
        "Work only on apps/demo/src/App.tsx. Follow the current heading assignment precisely. "
        "Do not run builds, install packages, use network or change Git. Keep reports short."),
        **({"provider_id": "local-claude-code-cli", "tool_policy": "claude_file_edit"} if claude else {}))
    marker = "orchard-" + uuid4().hex[:12]
    runner = SubprocessClaudeCodeRunner if claude else SubprocessCodexRunner
    original = runner.start
    launches = []

    def bounded(self, command, cwd, **kwargs):
        text = kwargs["input_text"]
        if (len(launches) >= 2 or cwd.resolve() != source.parents[2].resolve()
                or marker in text or marker in (source / "App.tsx").read_text(encoding="utf-8")):
            raise RuntimeError("Unexpected scope, history or launch count.")
        if not launches:
            extra = ("\nFirst turn: set the h1 to Morning. Remember the test marker " + marker +
                     " for the next turn ONLY in your conversation. Do not write or echo the marker anywhere this turn.")
        else:
            extra = ("\nSecond turn: set the h1 to Evening. Also append a valid TypeScript line comment "
                     "at the end of App.tsx containing the exact test marker from our first turn. "
                     "Use only conversation recall. If unknown, do not invent it.")
        if claude:
            body = json.loads(text)
            body["message"]["content"][0]["text"] += extra
            kwargs["input_text"] = json.dumps(body) + "\n"
        else:
            kwargs["input_text"] += extra
        launches.append(True)
        return original(self, command, cwd, **kwargs)

    monkeypatch.setattr(runner, "start", bounded)
    first = execute(db, direct(db, "alpha", "new", "Morning"))
    print(provider, "first", first.state, first.error_code, "launches", len(launches))
    assert first.state == "completed" and metrics_for_run(first)["nativeSession"]["confirmed"]
    assert "Morning" in (source / "App.tsx").read_text(encoding="utf-8")
    first_id = first.id
    engine = db.get_bind()
    db.close()
    engine.dispose()
    with DbSession(engine) as reopened:
        second = execute(reopened, direct(reopened, "alpha", "resume", "Evening"))
        print(provider, "second", second.state, second.error_code, "launches", len(launches))
        assert second.state == "completed" and len(launches) == 2
        assert metrics_for_run(second)["nativeSession"]["sourceRunId"] == first_id
        result = (source / "App.tsx").read_text(encoding="utf-8")
        print(provider, "marker recalled", marker in result)
        assert "Evening" in result and marker in result
