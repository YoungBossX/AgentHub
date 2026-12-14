"""Opt-in native group rehearsal. At most one paid launch per provider."""
import asyncio
import json
import os
import time

import pytest
from sqlmodel import select

from app.claude_code_adapter import SubprocessClaudeCodeRunner
from app.codex_adapter import SubprocessCodexRunner
from app.group_execution import enqueue_ready_group_tasks
from app.group_summaries import capture_group_evidence
from app.models import Artifact, TaskRun
from app.run_engine import BoundedRunDispatcher
from test_bot_identities_live import runtime
from test_custom_agents import save
from test_parallel_bot_groups import git, group, prepare


@pytest.mark.skipif(os.getenv("AGENTHUB_TEST_LIVE_PARALLEL") != "1", reason="Requires native CLI approval")
def test_live_parallel_group(runtime, monkeypatch):
    db, source = runtime
    root = prepare(source)
    base = git(root, "rev-parse", "HEAD")
    monkeypatch.setattr("app.group_planning.apply_native_group_plan", lambda *args: None)
    common = ("This is a parallel coding acceptance test. Each writer has its own branch. "
              "Do ONLY your part. Do not touch any other file. No git changes, tests, package installs "
              "or network calls. Give a short report. ")
    save(db, mention_alias="alpha", display_name="Alpha", system_prompt=common + (
        "Your only assignment is to replace the h1 text in apps/demo/src/App.tsx with Parallel Orchard. "
        "Do not edit CSS."))
    save(db, mention_alias="bravo", display_name="Bravo", provider_id="local-claude-code-cli",
         tool_policy="claude_file_edit", system_prompt=common + (
        "Your only assignment is to append the CSS rule #demo-heading { letter-spacing: 0.017em; } "
        "to apps/demo/src/styles.css. Do not edit the heading text or App.tsx."))
    tasks = group(db)
    ids = enqueue_ready_group_tasks(db)
    assert len(ids) == 2
    directories = {db.get(TaskRun, rid).worktree_path for rid in ids}
    assert len(directories) == 2 and str(root) not in directories
    intervals = {}
    processes = []
    concurrent = []

    def limit(cls, name):
        start = cls.start

        def checked(self, command, cwd, **kwargs):
            if name in intervals or str(cwd.resolve()) not in directories:
                raise RuntimeError("Live acceptance budget or worktree mismatch")
            intervals[name] = [time.monotonic(), None]
            process = start(self, command, cwd, **kwargs)
            intervals[name][0] = time.monotonic()
            processes.append(process)
            if len(processes) == 2:
                concurrent.append(all(p._process.poll() is None for p in processes))
            wait = process.wait

            async def finish():
                result = await wait()
                intervals[name][1] = time.monotonic()
                return result

            process.wait = finish
            return process

        monkeypatch.setattr(cls, "start", checked)

    limit(SubprocessCodexRunner, "codex")
    limit(SubprocessClaudeCodeRunner, "claude_code")
    asyncio.run(BoundedRunDispatcher(max_concurrency=2).run_until_idle(db))
    db.expire_all()
    runs = [db.get(TaskRun, rid) for rid in ids]
    print("Native attempts", [(json.loads(r.metrics_json)["adapterType"], r.state, r.error_code) for r in runs])
    assert len(intervals) == 2 and all(r.state == "completed" for r in runs)
    overlap = min(t[1] for t in intervals.values()) - max(t[0] for t in intervals.values())
    print("CLI overlap seconds", round(overlap, 2))
    assert overlap > 0 and concurrent == [True]
    receipt = db.exec(select(Artifact).where(Artifact.artifact_type == "integration", Artifact.status == "ready")).one()
    meta = json.loads(receipt.meta_json)
    assert meta["sourceHead"] == base and meta["sourceRunIds"] == ids
    assert meta["combinedValidation"][0]["checks"] == ["check", "build", "test"]
    assert git(root, "rev-parse", "HEAD") == meta["mergeCommit"] and not git(root, "status", "--porcelain")
    assert "Parallel Orchard" in (source / "App.tsx").read_text(encoding="utf-8")
    assert "0.017em" in (source / "styles.css").read_text(encoding="utf-8")
    assert capture_group_evidence(db, tasks[0].created_by_message_id)["outcome"] == "completed"
    print("Combined check, build, test and canonical fast-forward passed.")
