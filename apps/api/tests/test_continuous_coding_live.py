"""Run the four scenarios offline by default. The live gate requires a separate operator approval."""

from collections import Counter
from hashlib import sha256
import json
import os
from pathlib import Path
from threading import Lock
import time
from uuid import uuid4

from fastapi import BackgroundTasks
import pytest
from sqlmodel import select

from app.bot_settings import BotSettings, save_settings
from app.claude_code_adapter import SubprocessClaudeCodeRunner
from app.codex_adapter import SubprocessCodexRunner
from app.models import AgentProfileDraft, Diff, Session, TaskRun
from app.routes.messages import create_message
from app.schemas import MessageCreateRequest
from test_bot_usage import endpoint as usage_url, set_limit
from test_continuous_turns import change
from test_room_assistance import dispatch
from test_room_coding import FakeCodexProcess, accept, git, project_room, simulate, submit
from test_room_evidence import evidence
from test_room_teams import launch
from test_room_teams_live import sample, SAMPLE, compact, QUESTIONS

LIVE = os.getenv("AGENTHUB_TEST_LIVE_CONTINUOUS") == "1"
HANDOFF_ONLY = os.getenv("AGENTHUB_TEST_LIVE_CONTINUOUS") == "claude-handoff"
LIMITS = {
    "direct": {"codex": 2, "claude": 1},
    "discussion": {"codex": 1, "claude": 2},
    "assistance": {"codex": 2, "claude": 2},
    "compare": {"codex": 1, "claude": 1},
}
STARTS = Counter()
LOCK = Lock()
FIRST = (
    "Fix editor search in src/query.ts. For this first step only, replace the expression s with "
    "s.trimStart() to remove leading whitespace. Keep the export and type. Do not modify other files."
)
NEXT = (
    "Now fix trailing whitespace too. In src/query.ts replace the expression with s.trim(). "
    "Keep the export and type, internal spaces and case. Do not change other files."
)
PASS = (
    "Fix stale results in src/results.ts. Replace true with a === b so that only the current response "
    "is accepted. Keep the signature and export. Do not change src/query.ts or other files."
)
DISCUSS = (
    "Discuss the editor search bug using the two provided source lines. Cite paths and line numbers. "
    "First bravo must use delegate to ask alpha about stale requests. Then alpha should reply to parent. "
    "Finally bravo must finish to all with the proposed fixes for both files. Three turns, no tools."
)
QUESTION = "For an editor search query, should surrounding spaces on both sides be removed?"
TRIMMED = "exportconstquery=(s:string)=>s.trim()"
ACCEPT = "exportconstaccepts=(a:number,b:number)=>a===b"


def fixture_reply(name, mode, number, directory, identity, discussion):
    output = "done"
    if discussion:
        message = (
            ("reply", "parent", "Trim whitespace on both sides.")
            if mode == "assistance"
            else [
                ("delegate", "alpha", "Check src/results.ts:1"),
                ("reply", "parent", "Use a === b at src/results.ts:1"),
                ("finish", "all", "src/query.ts:1 trim, src/results.ts:1 compare"),
            ][number]
        )
        output = "AGENTHUB_ACTION " + json.dumps(dict(zip(("kind", "to", "text"), message)))
    elif mode == "assistance" and name == "codex" and number == 0:
        output = "AGENTHUB_ACTION " + json.dumps(dict(kind="ask", to="bravo", text=QUESTION))
    elif mode != "compare" and name == "claude":
        (directory / "src/results.ts").write_bytes(SAMPLE["results.ts"].replace("true", "a === b").encode())
    else:
        expr = "s.trimStart()" if mode == "direct" and number == 0 else "s.trim()"
        (directory / "src/query.ts").write_bytes(SAMPLE["query.ts"].replace("=> s", "=> " + expr).encode())
    rows = (
        [
            dict(type="thread.started", thread_id=identity),
            dict(type="item.completed", item=dict(type="agent_message", text=output)),
            dict(type="turn.completed"),
        ]
        if name == "codex"
        else [
            dict(type="system", subtype="init", session_id=identity),
            dict(type="result", subtype="success", session_id=identity, result=output),
        ]
    )
    return FakeCodexProcess(stdout="".join(json.dumps(row) + "\n" for row in rows))


def guard(monkeypatch, mode, root, native, calls):
    if native and HANDOFF_ONLY and mode != "direct":
        raise RuntimeError("Only a single handoff recipient is authorized")
    identities = {key: str(uuid4()) for key in LIMITS[mode]}
    if not native:
        simulate(monkeypatch, barrier=False)
    else:
        # The authorized count includes every actual CLI process. The fixture
        # checks the executable file instead of spending launches on --version.
        monkeypatch.setattr(
            "app.provider_gateway._run_version_probe",
            lambda executable, adapter: (Path(executable).is_file(), {"probe": "file-only"}),
        )

    def install(cls, name):
        original = cls.start
        use_cli = native and (not HANDOFF_ONLY or name == "claude")

        def checked(self, command, cwd, *, input_text, **kwargs):
            path = Path(cwd).resolve()
            prompt = (
                input_text if name == "codex" else json.loads(input_text)["message"]["content"][0]["text"]
            )
            forbidden = (
                "PRIVATE_MEMORY",
                "Frozen custom behavior",
                "UNAPPROVED",
                str(root),
                root.as_posix(),
                str(Path(__file__).resolve().parents[3]),
                "BEGIN PRIVATE KEY",
                json.dumps(str(root))[1:-1],
                str(root.parent),
                root.parent.as_posix(),
            )
            if any(x in prompt for x in forbidden) or kwargs.get("extra_env") or len(prompt) > 32000:
                raise RuntimeError("Outside approved sample")
            discussion = path.name.startswith("agenthub-turn-")
            files = {p.name for p in path.iterdir()}
            if discussion:
                if mode not in {"discussion", "assistance"} or files != {".git"}:
                    raise RuntimeError("Wrong discussion root")
                if mode == "discussion":
                    assert DISCUSS in prompt and all(s.strip() in prompt for s in SAMPLE.values())
                else:
                    assert name == "claude" and "editor search" in prompt.lower()
            else:
                if (
                    mode == "discussion"
                    or files != {".git", "src"}
                    or (path != root if mode == "direct" else not path.is_relative_to(root.parent / ".runs"))
                ):
                    raise RuntimeError("Wrong programming root")
                if any(p.is_symlink() for p in path.rglob("*")):
                    raise RuntimeError("Unexpected link")
                if {p.name for p in (path / "src").iterdir()} != set(SAMPLE):
                    raise RuntimeError("Unexpected source file")
                if mode != "direct":
                    assert all((path / "src" / k).read_text(encoding="utf-8") == v for k, v in SAMPLE.items())
                    assert QUESTIONS["split" if mode == "assistance" else "compare"] in prompt
                else:
                    index = len(calls)
                    expected = [FIRST, NEXT, PASS][index]
                    assert expected in prompt and name == ("claude" if index == 2 else "codex")
                    assert (
                        compact(path / "src/query.ts")
                        == [
                            TRIMMED.replace(".trim()", ""),
                            TRIMMED.replace(".trim()", ".trimStart()"),
                            TRIMMED,
                        ][index]
                    )
                    assert compact(path / "src/results.ts").endswith("=>true")
                    if index == 1:
                        assert "resume" in command
                    if index == 2:
                        assert "s.trim()" in prompt and "--resume" not in command
                        previous, task = prompt.rsplit(
                            "\n\nCURRENT TASK (implement this user request now)\n", 1
                        )
                        assert NEXT in previous and task == PASS and PASS not in previous
            with LOCK:
                number = len(calls) if mode == "discussion" else calls.count(name)
                if calls.count(name) >= LIMITS[mode][name]:
                    raise RuntimeError("Repeated or over-budget scenario")
                if use_cli:
                    if HANDOFF_ONLY and calls != ["codex", "codex"]:
                        raise RuntimeError("Handoff requires exactly two local prefix turns")
                    if STARTS[name] >= 6 or STARTS[mode, name] >= LIMITS[mode][name]:
                        raise RuntimeError("No further launches authorized")
                    STARTS[name] += 1
                    STARTS[mode, name] += 1
                calls.append(name)
            if use_cli:
                return original(self, command, cwd, input_text=input_text, **kwargs)
            return fixture_reply(name, mode, number, path, identities[name], discussion)

        monkeypatch.setattr(cls, "start", checked)

    install(SubprocessCodexRunner, "codex")
    install(SubprocessClaudeCodeRunner, "claude")


def direct(db, client, url, data, root, record):
    base = url.split("/bot-rooms")[0]
    turns = base + "/turns"
    create_message(
        base.split("/")[-1],
        MessageCreateRequest(
            contentMd="@alpha " + FIRST, context={"nativeSession": "new"}, botMode="direct", directStart=True
        ),
        BackgroundTasks(),
        db,
    )
    queue = client.get(turns).json()
    assert queue["active"] and change(client, turns, queue, "add", text=NEXT).is_success
    runs = dispatch(db)
    record["directRuns"] = len(runs)
    assert len(runs) == 2
    first, second = (db.get(TaskRun, key) for key in runs)
    assert first.state == second.state == "completed"
    identity = json.loads(first.metrics_json)["_nativeSession"]["id"]
    follow = json.loads(second.metrics_json)["_nativeSession"]
    assert follow["id"] == identity == follow["resumeId"] and follow["sourceRunId"] == first.id
    assert compact(root / "src/query.ts") == TRIMMED
    record["resumed"] = True
    body = dict(runId=second.id, recipientId=data["members"][1], text=PASS)
    preview = client.post(turns + "/handoff", json=body)
    assert (
        preview.is_success
        and identity not in preview.text
        and "s.trim()" in preview.json()["report"]["patch"]
    )
    # Only replay the two fixed, already verified sample patches. Do not pass a
    # different prefix to the one-call recipient acceptance.
    if HANDOFF_ONLY and record["native"]:
        patches = [sha256(d.patch_text.encode()).hexdigest() for d in db.exec(select(Diff))]
        if sorted(patches) != [
            "118e305de5850125f7910320379a3b7a764328c67a269f447b881d6744620af5",
            "ad10047041a9053b75cfdcba15c7910a2cd3f78b63fc00561835e3835400a689",
        ]:
            raise RuntimeError("Replayed changes differ from the approved sample")
        record["matchedPatches"] = len(patches)
    result = client.post(
        turns + "/handoff", json={**body, "confirm": True, "ticket": preview.json()["ticket"]}
    )
    assert result.is_success
    assert len(dispatch(db)) == 1
    handoff = db.get(TaskRun, result.json()["runId"])
    assert (
        handoff.state == "completed" and json.loads(handoff.metrics_json)["_nativeSession"]["id"] != identity
    )
    assert compact(root / "src/results.ts") == ACCEPT and compact(root / "src/query.ts") == TRIMMED
    record["transferred"] = True


def discuss(client, url, data, record):
    refs = [
        dict(path=h["path"], version=h["version"], start=1, end=1, kind="source")
        for h in evidence(client, url)
    ]
    assert len(refs) == 2
    scope = dict(
        version=data["version"],
        postId=data["postId"],
        maxTurns=3,
        members=data["members"][::-1],
        sources=refs,
    )
    result = client.post(url + "/teams", json=launch(client, url, scope))
    assert result.is_success
    history = client.get(url).json()
    turns = [p for p in history["posts"] if p["kind"] == "turn"]
    record.update(
        actions=[p["action"] for p in turns],
        state=history["team"]["status"],
        errors=[c["code"] for c in history["team"]["calls"] if c.get("code")],
    )
    assert record["actions"] == ["delegate", "reply", "finish"] and record["state"] == "completed"
    assert all(name in " ".join(t["text"] for t in turns) for name in SAMPLE)


def develop(db, client, url, data, mode, root, record):
    if mode == "compare":
        data.update(mode="compare", assignments=[])
    else:
        data.update(
            assistance=True,
            assignments=[
                "Handle src/query.ts only. If no clarification has been provided, before any edits return only "
                "AGENTHUB_ACTION "
                + json.dumps(dict(kind="ask", to="bravo", text=QUESTION))
                + " . Once clarification is provided, edit the expression to s.trim() and finish. Do not ask twice.",
                "Edit src/results.ts only. Replace true with a === b. No questions or other changes.",
            ],
        )
    batch = submit(client, url, data)
    dispatch(db)
    view = client.get(batch).json()
    record["state"] = view["state"]
    assert view["state"] == "ready" and not git(root, "status", "--porcelain")
    ids = [c["runId"] for c in view["candidates"]]
    result = client.post(
        batch + "/evaluate", json=dict(profile="query" if mode == "compare" else "search", runIds=ids)
    )
    assert result.is_success
    report = result.json()
    record["checks"] = [r["status"] for r in report["results"]]
    assert all(c["patch"] for c in view["candidates"]) and set(record["checks"]) == {"passed"}
    if mode == "assistance":
        record["peer"] = view["candidates"][0].get("help", {}).get("state")
        assert record["peer"] == "answered"
    accept(client, batch, ids[:1] if mode == "compare" else ids)
    assert client.get(batch).json()["state"] == "applied"
    record["applied"] = True


def exercise(mode, sample, tmp_path, monkeypatch, native):
    if native:
        assert os.name == "nt" and not os.getenv("PYTEST_XDIST_WORKER")
        assert tmp_path.parent.name == "pytest" and tmp_path.parent.parent.name.startswith(
            "agenthub-pytest-api."
        )
        assert not tmp_path.resolve().is_relative_to(Path(__file__).resolve().parents[3])
    question = {
        "direct": FIRST,
        "discussion": DISCUSS,
        "assistance": QUESTIONS["split"],
        "compare": QUESTIONS["compare"],
    }[mode]
    db, client, url, data, root, source = project_room(
        sample, tmp_path, monkeypatch, question=question, files=SAMPLE
    )
    root = root.resolve()
    assert root.is_relative_to(tmp_path.parent.parent.resolve()) and root != source.resolve()
    session = db.exec(select(Session)).one()
    for key in data["members"]:
        draft = db.get(AgentProfileDraft, key)
        draft.system_prompt = "Only edit the requested sample expression. No external actions or other files."
        save_settings(db, session.workspace_id, key, BotSettings())
    db.commit()
    calls = []
    guard(monkeypatch, mode, root, native, calls)
    set_limit(client, url, maxCalls=6 if mode == "assistance" else sum(LIMITS[mode].values()))
    started = time.monotonic()
    record = dict(mode=mode, native=native, calls=calls)
    try:
        if mode == "direct":
            direct(db, client, url, data, root, record)
        elif mode == "discussion":
            discuss(client, url, data, record)
        else:
            develop(db, client, url, data, mode, root, record)
        assert not git(source, "status", "--porcelain")
        assert Counter(calls) == LIMITS[mode]
        record["sourceClean"] = True
    finally:
        db.rollback()
        if native and HANDOFF_ONLY:
            # Never count replayed Codex responses as provider calls or live session evidence.
            record.update(
                mode="handoff-replay",
                native=False,
                nativeRecipient="claude" in calls,
                calls=[name for name in calls if name == "claude"],
                replayed=[name for name in calls if name == "codex"],
                replayedResume=record.pop("resumed", False),
            )
        record["runs"] = [
            (r.state, r.error_code) for r in db.exec(select(TaskRun).order_by(TaskRun.created_at))
        ]
        usage = client.get(usage_url(url)).json()
        record.update(tokens=usage["tokens"], usd=usage["usd"], elapsed=round(time.monotonic() - started, 1))
        print("continuous-acceptance", json.dumps(record))


@pytest.mark.parametrize("mode", LIMITS)
def test_rehearsal(mode, sample, tmp_path, monkeypatch):
    exercise(mode, sample, tmp_path, monkeypatch, False)


@pytest.mark.skipif(not LIVE, reason="Requires separate approval for at most six starts per CLI")
@pytest.mark.parametrize("mode", LIMITS)
def test_native_continuous(mode, sample, tmp_path, monkeypatch):
    exercise(mode, sample, tmp_path, monkeypatch, True)


@pytest.mark.skipif(not HANDOFF_ONLY, reason="Requires separate approval for one Claude Code handoff")
def test_handoff_recipient_only(sample, tmp_path, monkeypatch):
    exercise("direct", sample, tmp_path, monkeypatch, True)
