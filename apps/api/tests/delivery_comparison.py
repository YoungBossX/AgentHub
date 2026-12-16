"""Operator benchmark: real local scheduling and checks with bounded CLI launches."""
import asyncio
from collections import Counter
import json
from pathlib import Path
import threading
from time import monotonic

from sqlmodel import select

from app.automatic_validation import validate_copy
from app.claude_code_adapter import SubprocessClaudeCodeRunner
from app.codex_adapter import SubprocessCodexRunner
from app.group_execution import enqueue_ready_group_tasks
from app.group_summaries import capture_group_evidence
from app.models import Artifact, Message, Session, TaskRun
from app.planning import plan_for_message
from app.provider_gateway import ProviderHealthResult
from app.run_engine import BoundedRunDispatcher
from app.task_runs import create_task_run
from app.worker_dialogue import WAIT, dialogue_view
from benchmarks.delivery_metrics import token_total
from test_codex_adapter import FakeCodexProcess
from test_custom_agents import save
from test_parallel_bot_groups import git, prepare
from test_worker_dialogue import act

MODES = ("single", "serial", "parallel", "dynamic")
CASES = (
    ("Launchpad for a visible coding-agent change", "Orchard Workspace", "#demo-heading { letter-spacing: 0.017em; }"),
    ("Continue", "Open Dashboard", ".primary-action { border-radius: 14px; }"),
    ("AgentHub demo workspace", "Atlas Console", ".eyebrow { letter-spacing: 0.12em; }"),
    ("Ready for adapter changes", "Ready for review", ".status-row { font-weight: 650; }"),
)
CODEX, CLAUDE = "codex", "claude_code"


def plan(db, case, mode):
    old, new, css = CASES[case]
    single = mode == "single"
    lead = CLAUDE if single and case % 2 else CODEX
    common = ("Work only on the assigned demo files. Preserve everything else. No tests, Git, installs, "
              "network, or other edits. Give a short final report unless a protocol reply is required. ")
    copy = f'Replace the exact text "{old}" once with "{new}" in apps/demo/src/App.tsx. '
    style = f"Append exactly this one CSS rule to apps/demo/src/styles.css:\n{css}\n"
    first = copy + (style if single else "Do not edit CSS. ")
    second = style + "Do not edit App.tsx. "
    if mode == "dynamic":
        first = ("Check Group turn JSON. If inbox has NO reply, do not use tools or edit anything. "
                 "Your entire final answer MUST be the following single line:\n" +
                 act("ask", "bravo", "Please confirm the approved label.") +
                 "\nOnly after receiving a reply: " + first)
        second = ("Check Group turn JSON. If purpose is ask, do not use tools or edit files. "
                  "Your entire final answer MUST be the following single line:\n" +
                  act("reply", "parent", new) + "\nIf purpose is null: " + second)
    for name, assignment, provider in [("alpha", first, lead)] + ([] if single else [("bravo", second, CLAUDE)]):
        settings = dict(provider_id="local-claude-code-cli", tool_policy="claude_file_edit") if provider == CLAUDE else {}
        save(db, mention_alias=name, display_name=name.title(), system_prompt=common + assignment, **settings)
    context = {"_botMode": "direct" if single else "coordinated"}
    if mode == "parallel":
        context["parallelGroup"] = True
    if mode == "dynamic":
        context["interactiveGroup"] = True
    text = ("@alpha " if single else "@alpha @bravo ") + "update the demo app text and styles. Follow your assigned instructions."
    msg = Message(session_id=db.exec(select(Session)).one().id, sender_type="user",
                  content_md=text, context_json=json.dumps(context))
    return msg, lead


def bind_runners(patch, root, mode, edits, lead, native, calls, reserve=None):
    limit = Counter([lead] if mode == "single" else [CODEX, CLAUDE] * (2 if mode == "dynamic" else 1))
    old, new, css = edits
    lock = threading.Lock()

    def install(cls, provider):
        start = cls.start

        def bounded(self, command, cwd, **kwargs):
            cwd = Path(cwd).resolve()
            common = Path(git(cwd, "rev-parse", "--path-format=absolute", "--git-common-dir")).resolve()
            if common != root.resolve() / ".git" or (cwd != root.resolve()) != (mode == "parallel"):
                raise RuntimeError("Wrong fixture repository")
            with lock:
                if limit[provider] <= 0:
                    raise RuntimeError("Per-cell budget exhausted")
                if reserve:
                    reserve(provider)
                limit[provider] -= 1
                item = {"provider": provider, "start": monotonic(), "end": None}
                calls.append(item)
                turn = len(calls)
            if native:
                process = start(self, command, cwd, **kwargs)
            else:
                src = cwd / "apps/demo/src"
                reply = "Done"
                if mode == "dynamic" and turn <= 2:
                    reply = act("ask", "bravo", "Please confirm the approved label.") if turn == 1 else act("reply", "parent", new)
                else:
                    if mode == "single" or provider == CODEX:
                        path = src / "App.tsx"
                        path.write_bytes(path.read_bytes().replace(old.encode(), new.encode()))
                    if mode == "single" or provider == CLAUDE:
                        with (src / "styles.css").open("ab") as file:
                            file.write(("\n" + css + "\n").encode())
                events = ([dict(type="item.completed", item=dict(type="agent_message", text=reply)),
                           dict(type="turn.completed")] if provider == CODEX else
                          [dict(type="result", subtype="success", result=reply)])
                process = FakeCodexProcess(stdout="".join(json.dumps(e) + "\n" for e in events))
            wait = process.wait

            async def finish():
                try:
                    return await wait()
                finally:
                    item["end"] = monotonic()
            process.wait = finish
            return process
        patch.setattr(cls, "start", bounded)

    if not native:
        def health(self, provider):
            return ProviderHealthResult(provider_id=provider.provider_id, adapter_type=provider.adapter_type,
                                        status="healthy", available=True, reason="offline fixture")
        patch.setattr("app.provider_gateway.ProviderHealthProbe._check_cli_provider", health)
    install(SubprocessCodexRunner, CODEX)
    install(SubprocessClaudeCodeRunner, CLAUDE)


def exercise(db, source, patch, case, mode, native):
    root = prepare(source)
    msg, lead = plan(db, case, mode)
    return run_delivery(db, root, patch, case, mode, native, msg, lead, CASES[case])


def run_delivery(db, root, patch, case, mode, native, msg, lead, edits, reserve=None):
    patch.setattr("app.group_planning.apply_native_group_plan", lambda *args: None)
    source = root / "apps/demo/src"
    tree = git(root, "rev-parse", "HEAD^{tree}")
    base = git(root, "rev-parse", "HEAD")
    before = [(source / name).read_text(encoding="utf8") for name in ("App.tsx", "styles.css")]
    calls = []
    bind_runners(patch, root, mode, edits, lead, native, calls, reserve)
    db.add(msg)
    db.commit()
    begin = monotonic()
    tasks = plan_for_message(db, msg, msg.content_md)
    if mode == "single":
        assert len(tasks) == 1
        create_task_run(db, tasks[0].id)
    else:
        assert len(tasks) == 2
        enqueue_ready_group_tasks(db)
    asyncio.run(BoundedRunDispatcher(max_concurrency=2).run_until_idle(db))
    delivered = monotonic()
    db.expire_all()
    runs = db.exec(select(TaskRun).order_by(TaskRun.created_at)).all()
    metrics = [json.loads(r.metrics_json) for r in runs]
    states = [r.state for r in runs]
    errors = [r.error_code for r in runs]
    expected = {"single": 1, "serial": 2, "parallel": 2, "dynamic": 4}[mode]
    protocol = (states == ["completed"] * expected if mode != "dynamic" else
                states == ["interrupted", "completed", "completed", "completed"] and errors[0] == WAIT
                and len(dialogue_view(db, msg.session_id, msg.id)["messages"]) == 2)
    evidence = capture_group_evidence(db, msg.id) if mode != "single" else None
    grouped = mode == "single" or bool(evidence and evidence["outcome"] == "completed")
    if mode == "parallel":
        grouped = bool(grouped and (evidence.get("integration") or {}).get("mergeCommit") == git(root, "rev-parse", "HEAD")
                       and not git(root, "status", "--porcelain"))
    old, new, css = edits
    after = [(source / name).read_text(encoding="utf8") for name in ("App.tsx", "styles.css")]
    paths = set(git(root, "diff", "--name-only", base, "--").splitlines())
    exact = (after[0] == before[0].replace(old, new) and new in after[0]
             and after[1].startswith(before[1].rstrip()) and after[1][len(before[1].rstrip()):].strip() == css
             and paths == {"apps/demo/src/App.tsx", "apps/demo/src/styles.css"}
             and not git(root, "ls-files", "--others", "--exclude-standard"))
    validation = validate_copy(root, threading.Event())
    elapsed = monotonic() - begin
    conflict = bool(db.exec(select(Artifact.id).where(Artifact.artifact_type == "conflict")).first())
    receipts = [m.get("providerUsage") for m in metrics]
    passed = bool(protocol and grouped and exact and validation["status"] == "passed" and len(calls) == expected)
    return dict(case=case + 1, mode=mode, source="native" if native else "fixture", tree=tree,
                passed=passed, states=states, errors=errors, exact=exact, grouped=grouped,
                checks=validation["status"], elapsedMs=round(1000 * elapsed),
                dispatchMs=round(1000 * (delivered - begin)), attempts=len(calls),
                providers=[c["provider"] for c in calls],
                intervalsMs=[[round(1000 * (c["start"] - begin)), round(1000 * (c["end"] - begin)) if c["end"] else None]
                             for c in calls], usage=[r.get("tokenTotal") if r else None for r in receipts],
                tokens=token_total(receipts, len(calls)) if native else None,
                blocked=not protocol, conflict=conflict, interventions=0, retries=0, recovered=False)
