from fixture_database import flush_fixture_rows
import asyncio
import json
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Optional

import pytest
from sqlalchemy.pool import StaticPool
from sqlmodel import Session as DbSession
from sqlmodel import SQLModel
from app.db_engine import create_runtime_engine as create_engine

from app.adapters import AgentRunRequest, run_adapter_event_stream as _run_adapter_event_stream
import app.claude_code_adapter as claude_code_adapter_module
from app.claude_code_adapter import ClaudeCodeAdapter, SubprocessClaudeCodeRunner
from app.main import adapter_for_type
from app.models import Agent, Session, Task, TaskRun, Workspace


def _allow_test_execution_ownership(_: DbSession) -> bool:
    return True


async def run_adapter_event_stream(db, adapter, request, **kwargs):
    kwargs.setdefault("ownership_guard", _allow_test_execution_ownership)
    return await _run_adapter_event_stream(db, adapter, request, **kwargs)


class FakeClaudeCodeProcess:
    def __init__(
        self,
        stdout: str = "",
        stderr: str = "",
        returncode: int = 0,
        line_delay_sec: float = 0,
    ) -> None:
        self.stdout = stdout
        self.stderr = stderr
        self.returncode = returncode
        self.line_delay_sec = line_delay_sec
        self.terminated = False
        self.waited = False

    async def stdout_lines(self) -> AsyncIterator[str]:
        for line in self.stdout.splitlines(keepends=True):
            if self.line_delay_sec:
                await asyncio.sleep(self.line_delay_sec)
            yield line

    async def wait(self) -> int:
        self.waited = True
        return self.returncode

    async def stderr_text(self) -> str:
        return self.stderr

    def terminate(self) -> None:
        self.terminated = True
        self.returncode = 1


class FakeClaudeCodeRunner:
    def __init__(
        self,
        process: Optional[FakeClaudeCodeProcess] = None,
        error: Optional[Exception] = None,
    ) -> None:
        self.process = process or FakeClaudeCodeProcess()
        self.error = error
        self.command: Optional[list[str]] = None
        self.cwd: Optional[Path] = None

    def start(self, command: list[str], cwd: Path) -> FakeClaudeCodeProcess:
        self.command = command
        self.cwd = cwd
        if self.error is not None:
            raise self.error
        return self.process


def test_subprocess_claude_runner_receives_only_claude_provider_environment(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    captured: dict[str, object] = {}
    monkeypatch.setenv("OPENAI_API_KEY", "openai-secret-value")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "claude-secret-value")
    monkeypatch.setenv("AGENTHUB_DATABASE_URL", "sqlite:///private.sqlite3")

    def fake_popen(command, **kwargs):
        captured["command"] = command
        captured.update(kwargs)
        return object()

    monkeypatch.setattr(claude_code_adapter_module.subprocess, "Popen", fake_popen)

    SubprocessClaudeCodeRunner().start(["claude", "--print"], tmp_path)

    env = captured["env"]
    assert isinstance(env, dict)
    assert env["ANTHROPIC_API_KEY"] == "claude-secret-value"
    assert "OPENAI_API_KEY" not in env
    assert "AGENTHUB_DATABASE_URL" not in env


@pytest.fixture
def db() -> DbSession:
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    SQLModel.metadata.create_all(engine)

    with DbSession(engine) as session:
        yield session


def create_task_run(db: DbSession, worktree_path: str) -> tuple[Session, TaskRun]:
    workspace = Workspace(
        name="AgentHub Demo",
        repo_url="local://apps/demo",
        root_path="apps/demo",
        default_branch="main",
    )
    session = Session(
        workspace_id=workspace.id,
        title="Claude Code adapter session",
        bound_branch="main",
        worktree_path=worktree_path,
    )
    agent = Agent(
        name="Frontend Agent",
        role="frontend",
        adapter_type="claude_code",
        provider="local",
    )
    task = Task(
        session_id=session.id,
        title="Build login page",
        intent_type="frontend_change",
        status="running",
        assigned_agent_id=agent.id,
    )
    task_run = TaskRun(
        task_id=task.id,
        agent_id=agent.id,
        state="running",
        worktree_path=session.worktree_path,
    )

    db.add(workspace)
    db.flush([workspace])
    db.add(session)
    db.add(agent)
    db.add(task)
    db.add(task_run)
    flush_fixture_rows(db); db.commit()
    db.refresh(session)
    db.refresh(task_run)
    return session, task_run


def request_for(task_run: TaskRun, session: Session) -> AgentRunRequest:
    return AgentRunRequest(
        taskRunId=task_run.id,
        sessionId=session.id,
        workspaceId=session.workspace_id,
        worktreePath=task_run.worktree_path,
        agentId=task_run.agent_id,
        adapterType="claude_code",
        instruction="Change only the primary button text to Sign in.",
    )


@pytest.mark.anyio
@pytest.mark.parametrize('returncode', [0, 1])
async def test_usage_and_semantic_timing_persist_after_process_exit(db, tmp_path, returncode):
    session, run = create_task_run(db, str(tmp_path))
    raw = [{'type': 'system'}, {'type': 'tool_diagnostic', 'text': 'not semantic'},
           {'type': 'stream_event', 'event': {'type': 'content_block_delta', 'delta': {'type': 'text_delta', 'text': '真实文本'}}},
           {'type': 'result', 'usage': {'input_tokens': 5, 'output_tokens': 3,
            'cache_read_input_tokens': 0, 'cache_creation_input_tokens': 0}}]
    adapter = ClaudeCodeAdapter(process_runner=FakeClaudeCodeRunner(FakeClaudeCodeProcess(
        stdout='\n'.join(json.dumps(item) for item in raw), returncode=returncode, line_delay_sec=0.01)), claude_binary='claude')
    await run_adapter_event_stream(db, adapter, request_for(run, session))
    db.refresh(run)
    metrics = json.loads(run.metrics_json)
    assert metrics.get('providerUsage', {}).get('tokenTotal') == 8
    timing = metrics.get('executionTiming')
    assert timing and timing['adapterLaunchMs'] >= 0
    assert timing['firstSemanticTextMs'] >= 20
    assert timing['adapterWallMs'] >= timing['firstSemanticTextMs']
    assert bool(timing['adapterTerminalAt'])
    assert run.state == ('collecting_diff' if returncode == 0 else 'failed')


@pytest.mark.anyio
async def test_tool_diagnostic_is_not_first_semantic_text(db, tmp_path):
    session, run = create_task_run(db, str(tmp_path))
    adapter = ClaudeCodeAdapter(process_runner=FakeClaudeCodeRunner(FakeClaudeCodeProcess(
        stdout='{"type":"tool_diagnostic","text":"debug"}\n{"type":"result"}\n')), claude_binary='claude')
    await run_adapter_event_stream(db, adapter, request_for(run, session))
    db.refresh(run)
    timing = json.loads(run.metrics_json).get('executionTiming')
    assert timing and timing['firstSemanticTextMs'] is None


@pytest.mark.anyio
async def test_error_then_result_retains_usage_without_weakening_terminal_fence(db, tmp_path):
    session, run = create_task_run(db, str(tmp_path))
    process = FakeClaudeCodeProcess(stdout='\n'.join(json.dumps(item) for item in [
        {'type': 'error', 'message': 'specific provider failure'},
        {'type': 'result', 'usage': {'input_tokens': 5, 'output_tokens': 3,
                                   'cache_read_input_tokens': 0, 'cache_creation_input_tokens': 0}}]), returncode=1)
    adapter = ClaudeCodeAdapter(process_runner=FakeClaudeCodeRunner(process), claude_binary='claude')
    stored = await run_adapter_event_stream(db, adapter, request_for(run, session))
    db.refresh(run)
    assert run.state == 'failed' and 'specific provider failure' in run.error_message
    assert json.loads(run.metrics_json).get('providerUsage', {}).get('tokenTotal') == 8
    assert sum(event.event_type in {'completed', 'error'} for event in stored) == 1


@pytest.mark.anyio
async def test_error_wall_time_includes_wait_for_process_exit(db, tmp_path):
    session, run = create_task_run(db, str(tmp_path))
    class SlowExit(FakeClaudeCodeProcess):
        async def wait(self):
            await asyncio.sleep(.03)
            return await super().wait()
    adapter = ClaudeCodeAdapter(process_runner=FakeClaudeCodeRunner(SlowExit(
        stdout='{"type":"result","is_error":true,"result":"provider failure"}', returncode=1)), claude_binary='claude')
    await run_adapter_event_stream(db, adapter, request_for(run, session))
    db.refresh(run)
    assert json.loads(run.metrics_json)['executionTiming']['adapterWallMs'] >= 20


@pytest.mark.anyio
async def test_claude_code_adapter_builds_documented_command_shape(
    tmp_path: Path,
) -> None:
    process = FakeClaudeCodeProcess(stdout='{"type":"result"}\n')
    runner = FakeClaudeCodeRunner(process)
    adapter = ClaudeCodeAdapter(
        process_runner=runner,
        claude_binary="claude.exe",
        max_budget_usd="0.25",
    )
    request = AgentRunRequest(
        taskRunId="task-run-1",
        sessionId="session-1",
        workspaceId="workspace-1",
        worktreePath=str(tmp_path),
        agentId="agent-1",
        adapterType="claude_code",
        instruction="Make the button text more friendly.",
    )

    await adapter.createRun(request)

    assert runner.command == [
        "claude.exe",
        "--print",
        "--verbose",
        "--output-format",
        "stream-json",
        "--include-partial-messages",
        "--permission-mode",
        "dontAsk",
        "--allowedTools",
        "Read,Write,Edit,MultiEdit",
        "--tools",
        "Read,Write,Edit,MultiEdit",
        "--restricted",
        "--safe-mode",
        "--strict-mcp-config",
        "--no-session-persistence",
        "--max-budget-usd",
        "0.25",
        "--",
        "Make the button text more friendly.",
    ]
    assert runner.cwd == tmp_path


@pytest.mark.anyio
async def test_claude_code_stream_json_events_persist_with_sequence_order(
    db: DbSession,
    tmp_path: Path,
) -> None:
    session, task_run = create_task_run(db, str(tmp_path))
    stdout = "\n".join(
        [
            json.dumps({"type": "system", "session_id": "claude-session"}),
            json.dumps(
                {
                    "type": "assistant",
                    "message": {
                        "content": [
                            {"type": "text", "text": "Applying focused change."}
                        ]
                    },
                }
            ),
            json.dumps({"type": "result", "subtype": "success"}),
            "",
        ]
    )
    adapter = ClaudeCodeAdapter(
        process_runner=FakeClaudeCodeRunner(FakeClaudeCodeProcess(stdout=stdout)),
        claude_binary="claude",
    )

    persisted = await run_adapter_event_stream(db, adapter, request_for(task_run, session))

    assert [event.event_type for event in persisted] == [
        "task.state",
        "message.delta",
        "completed",
    ]
    assert [event.sequence for event in persisted] == [1, 2, 3]
    assert json.loads(persisted[0].payload_json)["claudeEventType"] == "system"
    assert json.loads(persisted[1].payload_json)["text"] == "Applying focused change."

    db.refresh(task_run)
    assert task_run.state == "collecting_diff"
    assert task_run.ended_at is None
    assert task_run.error_code is None


@pytest.mark.anyio
async def test_claude_code_yields_incrementally_before_process_completion(
    tmp_path: Path,
) -> None:
    stdout = "\n".join(
        [
            json.dumps({"type": "assistant", "text": "first"}),
            json.dumps({"type": "assistant", "text": "second"}),
            json.dumps({"type": "result"}),
            "",
        ]
    )
    process = FakeClaudeCodeProcess(stdout=stdout, line_delay_sec=0.01)
    adapter = ClaudeCodeAdapter(
        process_runner=FakeClaudeCodeRunner(process),
        claude_binary="claude",
    )
    run = await adapter.createRun(
        AgentRunRequest(
            taskRunId="task-run-1",
            sessionId="session-1",
            workspaceId="workspace-1",
            worktreePath=str(tmp_path),
            agentId="agent-1",
            adapterType="claude_code",
            instruction="Make a small edit.",
        )
    )

    stream = adapter.streamEvents(run.adapter_run_id)
    first_event = await stream.__anext__()
    await stream.aclose()

    assert first_event.type == "message.delta"
    assert first_event.payload["text"] == "first"
    assert process.waited is False


@pytest.mark.anyio
async def test_claude_code_nonzero_exit_maps_usage_limit_and_captures_stderr(
    db: DbSession,
    tmp_path: Path,
) -> None:
    session, task_run = create_task_run(db, str(tmp_path))
    stderr = "diagnostic line\n" + ("usage limit reached\n" * 100)
    adapter = ClaudeCodeAdapter(
        process_runner=FakeClaudeCodeRunner(
            FakeClaudeCodeProcess(stdout="", stderr=stderr, returncode=1)
        ),
        claude_binary="claude",
    )

    persisted = await run_adapter_event_stream(db, adapter, request_for(task_run, session))

    assert [event.event_type for event in persisted] == ["error"]
    payload = json.loads(persisted[0].payload_json)
    assert payload["code"] == "CLAUDE_CODE_USAGE_LIMIT"
    assert "usage" in payload["message"].lower()
    assert payload["exitCode"] == 1
    assert "diagnostic line" in payload["stderr"]
    assert len(payload["stderr"]) <= 1200

    db.refresh(task_run)
    assert task_run.state == "failed"
    assert task_run.error_code == "CLAUDE_CODE_USAGE_LIMIT"


@pytest.mark.anyio
async def test_claude_code_stream_event_text_delta_filters_thinking_delta(
    db: DbSession,
    tmp_path: Path,
) -> None:
    session, task_run = create_task_run(db, str(tmp_path))
    stdout = "\n".join(
        [
            json.dumps({"type": "system", "session_id": "claude-session"}),
            json.dumps(
                {
                    "type": "stream_event",
                    "session_id": "claude-session",
                    "event": {
                        "type": "message_start",
                        "message": {"id": "message-1"},
                    },
                }
            ),
            json.dumps(
                {
                    "type": "stream_event",
                    "session_id": "claude-session",
                    "event": {
                        "type": "content_block_delta",
                        "delta": {"type": "thinking_delta", "thinking": "hidden"},
                    },
                }
            ),
            json.dumps(
                {
                    "type": "stream_event",
                    "session_id": "claude-session",
                    "event": {
                        "type": "content_block_delta",
                        "delta": {"type": "text_delta", "text": "Done"},
                    },
                }
            ),
            json.dumps({"type": "result", "subtype": "success"}),
            "",
        ]
    )
    adapter = ClaudeCodeAdapter(
        process_runner=FakeClaudeCodeRunner(FakeClaudeCodeProcess(stdout=stdout)),
        claude_binary="claude",
    )

    persisted = await run_adapter_event_stream(db, adapter, request_for(task_run, session))

    payloads = [json.loads(event.payload_json) for event in persisted]
    assert [event.event_type for event in persisted] == [
        "task.state",
        "task.state",
        "message.delta",
        "completed",
    ]
    assert payloads[2]["text"] == "Done"
    assert "hidden" not in json.dumps(payloads)


@pytest.mark.anyio
async def test_claude_code_auth_required_event_is_normalized(
    db: DbSession,
    tmp_path: Path,
) -> None:
    session, task_run = create_task_run(db, str(tmp_path))
    stdout = json.dumps(
        {"type": "error", "message": "Not logged in. Run claude auth login."}
    )
    adapter = ClaudeCodeAdapter(
        process_runner=FakeClaudeCodeRunner(FakeClaudeCodeProcess(stdout=f"{stdout}\n")),
        claude_binary="claude",
    )

    persisted = await run_adapter_event_stream(db, adapter, request_for(task_run, session))

    payload = json.loads(persisted[0].payload_json)
    assert payload["code"] == "CLAUDE_CODE_AUTH_REQUIRED"
    assert "not logged in" in payload["message"].lower()
    db.refresh(task_run)
    assert task_run.state == "failed"

@pytest.mark.anyio
async def test_claude_code_cli_unavailable_is_normalized(
    db: DbSession,
    tmp_path: Path,
) -> None:
    session, task_run = create_task_run(db, str(tmp_path))
    adapter = ClaudeCodeAdapter(
        process_runner=FakeClaudeCodeRunner(error=FileNotFoundError("claude")),
        claude_binary="claude",
    )

    persisted = await run_adapter_event_stream(db, adapter, request_for(task_run, session))

    payload = json.loads(persisted[0].payload_json)
    assert payload["code"] == "CLAUDE_CODE_NOT_FOUND"
    assert "not found" in payload["message"].lower()


@pytest.mark.anyio
async def test_claude_code_malformed_jsonl_is_parse_error(
    db: DbSession,
    tmp_path: Path,
) -> None:
    session, task_run = create_task_run(db, str(tmp_path))
    process = FakeClaudeCodeProcess(stdout="{not json}\n")
    adapter = ClaudeCodeAdapter(
        process_runner=FakeClaudeCodeRunner(process),
        claude_binary="claude",
    )

    persisted = await run_adapter_event_stream(db, adapter, request_for(task_run, session))

    assert process.terminated is True
    payload = json.loads(persisted[0].payload_json)
    assert payload["code"] == "CLAUDE_CODE_STDOUT_PARSE_ERROR"
    assert "{not json}" in payload["rawLine"]


@pytest.mark.anyio
async def test_claude_code_interrupt_terminates_process_and_marks_interrupted(
    db: DbSession,
    tmp_path: Path,
) -> None:
    session, task_run = create_task_run(db, str(tmp_path))
    process = FakeClaudeCodeProcess(stdout="")
    adapter = ClaudeCodeAdapter(
        process_runner=FakeClaudeCodeRunner(process),
        claude_binary="claude",
    )
    run = await adapter.createRun(request_for(task_run, session))

    await adapter.interrupt(run.adapter_run_id)
    persisted = [
        event async for event in adapter.streamEvents(run.adapter_run_id)
    ]

    assert process.terminated is True
    assert persisted[0].type == "error"
    assert persisted[0].payload["code"] == "CLAUDE_CODE_INTERRUPTED"


@pytest.mark.anyio
async def test_claude_code_timeout_startup_is_normalized(
    db: DbSession,
    tmp_path: Path,
) -> None:
    session, task_run = create_task_run(db, str(tmp_path))
    adapter = ClaudeCodeAdapter(
        process_runner=FakeClaudeCodeRunner(error=TimeoutError("startup timed out")),
        claude_binary="claude",
    )

    persisted = await run_adapter_event_stream(db, adapter, request_for(task_run, session))

    payload = json.loads(persisted[0].payload_json)
    assert payload["code"] == "CLAUDE_CODE_TIMEOUT"
    assert "timed out" in payload["message"].lower()


def test_claude_code_adapter_type_is_dispatchable() -> None:
    adapter = ClaudeCodeAdapter(
        process_runner=FakeClaudeCodeRunner(),
        claude_binary="claude",
    )
    assert (
        adapter_for_type(
            "claude_code", codex_adapter=adapter, claude_code_adapter=adapter,
            scripted_mock_adapter=adapter,
        ) is adapter
    )


@pytest.mark.anyio
@pytest.mark.parametrize("stdout,returncode,stderr,code", [
    ('{"type":"result"}\n', 1, "runtime failed", "CLAUDE_CODE_EXIT_ERROR"),
    ('{"type":"result","subtype":"error_max_budget_usd"}\n', 1, "", "CLAUDE_CODE_BUDGET_EXCEEDED"),
    ('{"type":"result","subtype":"error_max_turns"}\n', 1, "", "CLAUDE_CODE_TURN_LIMIT"),
    ('{"type":"result"}\n{"type":"error","message":"unauthorized"}\n', 0, "", "CLAUDE_CODE_AUTH_REQUIRED"),
    ('{"type":"assistant","text":"suggestion only"}\n', 0, "", "CLAUDE_CODE_MISSING_RESULT"),
    ('[]\n', 0, "", "CLAUDE_CODE_STDOUT_PARSE_ERROR"),
])
async def test_claude_success_requires_result_and_clean_exit(db, tmp_path, stdout, returncode, stderr, code):
    session, task_run = create_task_run(db, str(tmp_path))
    process = FakeClaudeCodeProcess(stdout=stdout, returncode=returncode, stderr=stderr)
    adapter = ClaudeCodeAdapter(process_runner=FakeClaudeCodeRunner(process), claude_binary="claude.exe")
    events = await run_adapter_event_stream(db, adapter, request_for(task_run, session))
    assert all(event.event_type != "completed" for event in events)
    assert json.loads(events[-1].payload_json)["code"] == code
    assert process.waited is True
    db.refresh(task_run)
    assert task_run.state == "failed"


@pytest.mark.parametrize("subtype,code", [
    ("error_max_budget_usd", "CLAUDE_CODE_BUDGET_EXCEEDED"),
    ("error_max_turns", "CLAUDE_CODE_TURN_LIMIT"),
    ("error_unknown", "CLAUDE_CODE_EXIT_ERROR"),
])
def test_claude_structured_failure_preserves_usage_without_guessing_from_cost(subtype, code):
    event = claude_code_adapter_module._map_claude_json_event(
        {"type": "result", "subtype": subtype, "total_cost_usd": 1.6,
         "errors": ["private details"], "usage": {"input_tokens": 2, "output_tokens": 1}},
        "run", "", ["claude"])
    assert event.type == "error"
    assert event.payload["code"] == code
    assert event.payload["providerUsage"]["inputTokens"] == 2
    assert "private details" not in str(event.payload)


@pytest.mark.parametrize("subtype,ignored", [
    ("thinking_tokens", True), ("ui_invalidate", True),
    ("init", False), ("compact_boundary", False), ("future_state", False),
])
def test_claude_transport_progress_is_not_a_task_state(subtype, ignored):
    event = claude_code_adapter_module._map_claude_json_event(
        {"type": "system", "subtype": subtype, "session_id": "native-session"},
        "run", "", ["claude"])
    if ignored:
        assert event is None
    else:
        assert event.type == "task.state"
        assert event.payload["sessionId"] == "native-session"


@pytest.mark.anyio
async def test_claude_progress_flood_keeps_semantic_text_usage_and_terminal(db, tmp_path):
    session, task_run = create_task_run(db, str(tmp_path))
    rows = [{"type": "system", "subtype": "init", "session_id": "native-session"}]
    rows += [{"type": "system", "subtype": subtype, "tokens": index}
             for index in range(50) for subtype in ("thinking_tokens", "ui_invalidate")]
    rows += [{"type": "assistant", "text": "已完成"},
             {"type": "result", "subtype": "success", "is_error": False,
              "result": "已完成", "usage": {"input_tokens": 2, "output_tokens": 3}}]
    process = FakeClaudeCodeProcess(stdout="\n".join(json.dumps(r) for r in rows) + "\n")
    adapter = ClaudeCodeAdapter(process_runner=FakeClaudeCodeRunner(process), claude_binary="claude.exe")
    stored = await run_adapter_event_stream(db, adapter, request_for(task_run, session))
    assert [event.event_type for event in stored] == ["task.state", "message.delta", "completed"]
    assert [event.sequence for event in stored] == [1, 2, 3]
    assert json.loads(stored[1].payload_json)["text"] == "已完成"
    assert json.loads(stored[-1].payload_json)["providerUsage"]["inputTokens"] == 2
    assert process.waited
