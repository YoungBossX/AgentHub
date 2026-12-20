"""Exercise 7.1–7.4 on synthetic files. Each live scenario needs explicit operator approval."""

import asyncio
import json
import os
from collections import Counter
from pathlib import Path
import stat
import sys
from threading import Lock
import time
from uuid import uuid4

from fastapi import BackgroundTasks
import pytest
from sqlmodel import select

from app.bot_settings import BotSettings, save_settings
from app.claude_code_adapter import SubprocessClaudeCodeRunner
from app.codex_adapter import SubprocessCodexRunner
from app.live_input import LiveInput
from app.models import AgentProfileDraft, Session, Task, TaskRun
from app.routes.messages import create_message
from app.run_engine import BoundedRunDispatcher
from app.schemas import MessageCreateRequest
from test_bot_usage import endpoint, set_limit
from test_continuous_coding_live import ACCEPT, FIRST, TRIMMED
from test_continuous_turns import change
from test_conversation_forks import ask, fork, seed
from test_room_assistance import dispatch
from test_room_coding import FakeCodexProcess, accept, git, project_room, simulate, submit
from test_room_teams_live import SAMPLE, compact, sample
from test_room_threads import prepare

LIVE = os.getenv("AGENTHUB_TEST_LIVE_SEVEN")
LIMITS = {
    "steer": {"claude": 1},
    "fork": {"codex": 1, "claude": 1},
    "team": {"codex": 2, "claude": 1},
    "relay": {"codex": 2, "claude": 1},
}
TRIM = "Fix editor search in src/query.ts only. Replace the expression s with s.trim(). Keep the signature."
EXTRA = "Also lowercase this query. Return s.trim().toLowerCase() in src/query.ts. No other changes."
ANCHOR = TRIM + " The name of this task is Quartz."
SIDE = "Which task name was specified in the original message? Reply only with the name."
TEAM = "Editor search. Complete whitespace trimming and reject stale results. Only the assigned expression."
SPLIT = [
    "In src/query.ts only, replace s.trimStart() with s.trim(). Preserve internal spaces, case and types.",
    "In src/results.ts only, replace true with a === b. Keep the signature and type annotations.",
]
TOPIC = (
    "@alpha Editor search. Two independent viewpoints are required. The response has id 1, the current "
    "request has id 2. First alpha must use send to all and explicitly mention bravo in the text with "
    "an ASCII at-sign directly before bravo, asking for a verdict about the stale result. "
    "Next bravo must use finish to all, saying REJECT or ACCEPT and giving a short reason."
)
BRANCH = "@alpha Give one small editor search regression test for this decision. Use finish to all."
LOWER = TRIMMED + ".toLowerCase()"
PARTIAL = TRIMMED.replace("trim()", "trimStart()")

# Feed the actual streaming adapter with a local process during the offline rehearsal.
PEER = r"""
import json, pathlib
session = 'a89aa921-236d-47af-8c3e-272c0923e640'
def send(kind, **values):
    print(json.dumps(dict(type=kind, session_id=session, **values)), flush=True)
initial = json.loads(input())
send("system", subtype="init")
frame = json.loads(input())
assert frame["message"]["content"][0]["text"].endswith("s.trim().toLowerCase() in src/query.ts. No other changes.")
send("user", isReplay=True, uuid=frame["uuid"], message=frame["message"])
p = pathlib.Path('src/query.ts')
p.write_bytes(p.read_bytes().replace(b'=> s', b'=> s.trim().toLowerCase()'))
send("result", subtype="success", result="done")
"""


def rehearsal(name, mode, number, path, discussion):
    text = "done"
    if discussion:
        kind, answer = ("finish", "Quartz")
        if mode == "relay":
            kind, answer = (
                ("finish", "REJECT the stale result") if name == "claude"
                else ("finish", "Deliver result 1 after 2") if number else ("send", "@bravo Verdict?")
            )
        text = "AGENTHUB_ACTION " + json.dumps(dict(kind=kind, to="all", text=answer))
    elif name == "codex":
        expression = "s.trimStart()" if mode == "team" and not number else "s.trim()"
        (path / "src/query.ts").write_bytes(SAMPLE["query.ts"].replace("=> s", "=> " + expression).encode())
    else:
        (path / "src/results.ts").write_bytes(SAMPLE["results.ts"].replace("true", "a === b").encode())
    rows = (
        [dict(type="thread.started", thread_id=str(uuid4())),
         dict(type="item.completed", item=dict(type="agent_message", text=text)), dict(type="turn.completed")]
        if name == "codex" else [dict(type="result", subtype="success", result=text)]
    )
    return FakeCodexProcess(stdout="".join(json.dumps(row) + "\n" for row in rows))


def check_input(name, path, root, mode, prompt, step):
    repo = Path(__file__).resolve().parents[3]
    forbidden = ["PRIVATE_MEMORY", "UNAPPROVED", "Frozen custom behavior", "FUTURE_MAIN_TURN", "LOCAL_ONLY",
                 "BEGIN PRIVATE KEY"]
    for p in (root.parent, repo):
        forbidden.extend((str(p), p.as_posix(), json.dumps(str(p))[1:-1]))
    if len(prompt) > 32000 or any(item in prompt for item in forbidden):
        raise RuntimeError("Non-sample prompt")
    names = {p.name for p in path.iterdir()}
    if mode == "relay" or (mode == "fork" and name == "claude"):
        assert path.name.startswith("agenthub-turn-") and names == {".git"}
        assert not path.is_relative_to(repo)
        envelope = json.loads(prompt.rsplit("\n", 1)[-1])
        assert envelope["me"]["alias"] == ("alpha" if name == "codex" else "bravo")
        if mode == "fork":
            assert envelope["topic"]["message"] == SIDE and "Quartz" in envelope["topic"]["quote"]
        elif step:
            assert envelope["topic"]["message"] == BRANCH and TOPIC not in prompt
            assert "REJECT" in envelope["topic"]["quote"].upper()
        else:
            assert envelope["topic"]["message"] == TOPIC
            assert len(envelope["priorTurns"]) == int(name == "claude")
        return True
    assert names == {".git", "src"} and {p.name for p in (path / "src").iterdir()} == set(SAMPLE)
    assert not any(p.is_symlink() or getattr(p.lstat(), "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT for p in path.rglob("*"))
    assert (path / "src/results.ts").read_text(encoding="utf-8") == SAMPLE["results.ts"]
    if mode == "team" and (name == "claude" or step):
        assert path.is_relative_to(root.parent / ".runs") and compact(path / "src/query.ts") == PARTIAL
        assert TEAM in prompt and SPLIT[int(name == "claude")] in prompt
    else:
        assert path == root and (path / "src/query.ts").read_text(encoding="utf-8") == SAMPLE["query.ts"]
        assert name == ("claude" if mode == "steer" else "codex")
        assert {"team": FIRST, "fork": ANCHOR, "steer": TRIM}[mode] in prompt
        assert EXTRA not in prompt
    return False


def guard(monkeypatch, root, mode, record, ledger):
    lock, calls = Lock(), record["calls"]
    native = ledger is not None
    original = SubprocessClaudeCodeRunner.start
    if not native:
        simulate(monkeypatch, barrier=False)
    else:
        # Never spend an authorized process on a version probe.
        monkeypatch.setattr("app.provider_gateway._run_version_probe",
                            lambda binary, adapter: (Path(binary).is_file(), {"probe": "file-only"}))

    def install(cls, name):
        start = cls.start

        def checked(self, command, cwd, *, input_text, **options):
            path = Path(cwd).resolve()
            prompt = input_text if name == "codex" else json.loads(input_text)["message"]["content"][0]["text"]
            with lock:
                number = calls.count(name)
                if number >= LIMITS[mode].get(name, 0) or options.get("extra_env"):
                    raise RuntimeError("Launch not authorized")
                discussion = check_input(name, path, root, mode, prompt, number)
                if mode == "steer":
                    assert command[-1] == "--replay-user-messages"
                if native:
                    # One exclusive file per authorized slot, including failed launches. Survives pytest restart.
                    with (ledger / f"{mode}-{name}-{number + 1}.slot").open("x", encoding="ascii") as f:
                        f.write("reserved\n")
                calls.append(name)
            if native:
                return start(self, command, cwd, input_text=input_text, **options)
            if mode == "steer":
                return original(self, [sys.executable, "-I", "-X", "utf8", "-u", "-c", PEER, *command[1:]],
                                cwd, input_text=input_text)
            return rehearsal(name, mode, number, path, discussion)

        monkeypatch.setattr(cls, "start", checked)

    install(SubprocessClaudeCodeRunner, "claude")
    install(SubprocessCodexRunner, "codex")


def direct(db, base, text, *, live=False):
    create_message(base.split("/")[-1], MessageCreateRequest(
        contentMd=("@" + ("bravo" if live else "alpha") + " " + text),
        context={"nativeSession": "new", **({"liveInput": True} if live else {})},
        botMode="direct", directStart=True,
    ), BackgroundTasks(), db)
    db.rollback()


def steer(db, client, base, root, record, monkeypatch):
    url = base + "/turns"
    observe = LiveInput.observe
    record["replays"] = []

    def observe_envelope(channel, key, event, authority):
        if event.get("type") == "user" and event.get("isReplay") is True:
            record["replays"].append(dict(session=event.get("session_id") == channel.native_id,
                                          match=bool(channel.pending and event.get("uuid") == channel.pending[0])))
        return observe(channel, key, event, authority)

    monkeypatch.setattr(LiveInput, "observe", observe_envelope)
    direct(db, base, TRIM, live=True)

    async def intervene():
        task = asyncio.create_task(BoundedRunDispatcher().run_until_idle(db))
        try:
            while not task.done():
                state = (await asyncio.to_thread(client.get, url)).json()
                if state["canInject"]:
                    sent = await asyncio.to_thread(change, client, url, state, "steer", text=EXTRA)
                    record["steerStatus"] = sent.status_code
                    break
                await asyncio.sleep(0.08)
            await task
        finally:
            if not task.done():
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)

    asyncio.run(intervene())
    db.expire_all()
    state = client.get(url).json()
    record["receipts"] = [item["status"] for item in state["steers"]]
    record["edited"] = compact(root / "src/query.ts") == LOWER
    assert db.exec(select(TaskRun)).one().state == "completed"
    assert not state["items"] and not state["canInject"]
    assert record["receipts"] == ["received"] and record["edited"]


def branch(db, client, base, data, root, record):
    direct(db, base, ANCHOR)
    assert len(dispatch(db)) == 1
    run = db.exec(select(TaskRun)).one()
    assert run.state == "completed" and compact(root / "src/query.ts") == TRIMMED
    anchor = db.get(Task, run.task_id).created_by_message_id
    seed(db, base.split("/")[-1], "FUTURE_MAIN_TURN")
    url = fork(client, base, anchor, data["members"][1])
    path = root / "src/query.ts"
    old = path.read_bytes()
    path.write_bytes(b"// LOCAL_ONLY\n")
    saved = client.post(url + "/snapshots", json={"historical": True})
    assert saved.is_success
    body, preview = ask(client, url, SIDE)
    assert "Quartz" in str(preview) and "FUTURE_MAIN_TURN" not in str(preview)
    assert client.post(url + "/ask", json=body).is_success
    result = client.get(url).json()
    turns = [p for p in result["posts"] if p["kind"] == "turn"]
    record["status"] = result["status"]
    record["matchedAnswer"] = len(turns) == 1 and "quartz" in turns[0]["text"].lower()
    record["sideReadOnly"] = path.read_bytes() == b"// LOCAL_ONLY\n"
    restore = url + "/snapshots/" + saved.json()["id"] + "/restore"
    before = client.post(restore, json={}).json()
    assert "LOCAL_ONLY" in before["patch"] and ".trim()" in before["patch"]
    patched = client.post(restore, json=dict(ticket=before["ticket"], confirm=True))
    record["restored"] = patched.json()["state"] == "applied" and path.read_bytes() == old
    assert record["restored"] and record["sideReadOnly"] and record["matchedAnswer"]
    assert record["status"] == "completed" and len(db.exec(select(TaskRun)).all()) == 1


def team(db, client, room, data, root, record):
    direct(db, room.split("/bot-rooms")[0], FIRST)
    assert len(dispatch(db)) == 1 and compact(root / "src/query.ts") == PARTIAL
    head = git(root, "rev-parse", "HEAD")
    request = dict(data, includeWorking=True, assignments=SPLIT)
    preview = client.post(room + "/coding", json=request).json()
    assert ".trimStart()" in preview["workingPatch"] and preview["working"]["paths"] == ["src/query.ts"]
    batch = submit(client, room, request)
    assert len(dispatch(db)) == 2
    result = client.get(batch).json()
    record["state"] = result["state"]
    assert result["state"] == "ready" and compact(root / "src/query.ts") == PARTIAL
    candidates = result["candidates"]
    assert len(candidates) == 2 and ".trimStart()" in candidates[0]["patch"]
    assert "src/query.ts" not in candidates[1]["patch"]
    ids = [c["runId"] for c in candidates]
    report = client.post(batch + "/evaluate", json=dict(profile="search", runIds=ids)).json()
    record["checks"] = [r["status"] for r in report["results"]]
    assert record["checks"] and set(record["checks"]) == {"passed"}
    accept(client, batch, ids)
    assert compact(root / "src/query.ts") == TRIMMED and compact(root / "src/results.ts") == ACCEPT
    assert head == git(root, "rev-parse", "HEAD") and not git(root, "diff", "--cached")
    record["applied"] = client.get(batch).json()["state"] == "applied"
    assert record["applied"]


def relay(client, room, data, record):
    body, preview = prepare(client, room, data, TOPIC, maxTurns=2)
    assert preview["starters"] == data["members"][:1]
    assert client.post(room + "/threads", json=body).is_success
    result = client.get(room).json()
    turns = [p for p in result["posts"] if p["kind"] == "turn"]
    record["status"] = result["team"]["status"]
    record["actions"] = [p["action"] for p in turns]
    record["speakers"] = [p["bot"]["alias"] for p in turns]
    assert record["status"] == "completed" and record["speakers"] == ["alpha", "bravo"]
    assert record["actions"] == ["send", "finish"] and "REJECT" in turns[-1]["text"].upper()
    assert turns[-1]["parentId"] == turns[0]["id"]
    body, _ = prepare(client, room, data, BRANCH, maxTurns=1, branch=True, parentId=turns[-1]["id"])
    assert client.post(room + "/threads", json=body).is_success
    view = client.get(room).json()
    post = view["posts"][-1]
    assert view["team"]["status"] == "completed" and post["bot"]["alias"] == "alpha"
    record["separateThread"] = post["threadId"] != turns[-1]["threadId"]
    assert record["separateThread"] and post["action"] == "finish"


def exercise(mode, sample, tmp_path, monkeypatch, *, native):
    ledger = None
    if native:
        if not __debug__ or LIVE != mode or os.name != "nt" or os.getenv("PYTEST_XDIST_WORKER"):
            raise RuntimeError("Use one explicitly selected scenario with all sample checks enabled")
        assert tmp_path.parent.name == "pytest" and tmp_path.parent.parent.name.startswith("agenthub-pytest-api.")
        assert not tmp_path.resolve().is_relative_to(Path(__file__).resolve().parents[3])
        ledger = tmp_path.parents[3] / "live-counts"
        assert ledger.is_dir() and ledger.resolve() == ledger.absolute()
        assert sum(cap.get("codex", 0) for cap in LIMITS.values()) <= 6
        assert sum(cap.get("claude", 0) for cap in LIMITS.values()) <= 6
        (ledger / f"{mode}.once").touch(exist_ok=False)
    db, client, room, data, project, source = project_room(sample, tmp_path, monkeypatch, files=SAMPLE, question=TEAM)
    root = project.resolve()
    assert root != source.resolve() and root.is_relative_to(tmp_path.parent.parent.resolve())
    session = db.exec(select(Session)).one()
    for key in data["members"]:
        draft = db.get(AgentProfileDraft, key)
        draft.system_prompt = "Only edit the requested sample expression. No external actions or other files."
        save_settings(db, session.workspace_id, key, BotSettings())
    db.commit()
    record = dict(mode=mode, native=native, calls=[], passed=False)
    guard(monkeypatch, root, mode, record, ledger)
    set_limit(client, room, maxCalls=sum(LIMITS[mode].values()))
    base = room.split("/bot-rooms")[0]
    started = time.monotonic()
    try:
        if mode == "steer":
            steer(db, client, base, root, record, monkeypatch)
        elif mode == "fork":
            branch(db, client, base, data, root, record)
        elif mode == "team":
            team(db, client, room, data, root, record)
        else:
            relay(client, room, data, record)
        assert Counter(record["calls"]) == LIMITS[mode]
        record["passed"] = True
    finally:
        db.rollback()
        usage = client.get(endpoint(room)).json()
        record.update(sourceClean=not git(source, "status", "--porcelain"), seconds=round(time.monotonic() - started, 2),
                      runs=[(r.state, r.error_code) for r in db.exec(select(TaskRun).order_by(TaskRun.created_at))],
                      tokens=usage["tokens"], usd=usage["usd"])
        record["passed"] &= record["sourceClean"]
        if native:
            with (ledger / f"{mode}.json").open("x", encoding="utf-8") as stream:
                json.dump(record, stream, indent=2)
        print("in-session-acceptance", json.dumps(record))
        assert record["sourceClean"]


@pytest.mark.parametrize("mode", LIMITS)
def test_rehearsal(mode, sample, tmp_path, monkeypatch):
    exercise(mode, sample, tmp_path, monkeypatch, native=False)


@pytest.mark.skipif(LIVE not in LIMITS, reason="Separate approval, selected scenario and fresh shared ledger required")
def test_native(sample, tmp_path, monkeypatch):
    exercise(LIVE, sample, tmp_path, monkeypatch, native=True)
