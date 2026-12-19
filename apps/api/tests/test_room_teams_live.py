"""Opt-in room acceptance. No retries, product database, imported user sources or model transcripts."""

from collections import Counter
import json
import os
from pathlib import Path
import re
from threading import Lock
import time
from uuid import uuid4

import pytest
from sqlmodel import Session as DB, SQLModel, select

from app.claude_code_adapter import SubprocessClaudeCodeRunner
from app.codex_adapter import SubprocessCodexRunner
from app.db_engine import create_runtime_engine
from app.models import Agent, Session, Task, TaskRun, Workspace
from fixture_database import flush_fixture_rows
from test_bot_usage import endpoint, set_limit
from test_room_coding import git, preview, project_room, run, simulate
from test_room_teams import launch, protocol

SAMPLE = {
    "query.ts": "export const query = (s: string) => s\n",
    "results.ts": "export const accepts = (a: number,b: number) => true\n",
}
QUESTIONS = {
    "discussion": (
        "分析编辑器搜索的两个函数。src/query.ts 的 query(s) 原样返回字符串，需去掉首尾空白。"
        "src/results.ts 的 accepts(a,b) 总是返回 true，a 是返回结果的请求序号，b 是当前请求序号。"
        "目标是防止过期搜索结果覆盖最新结果。只讨论，不操作文件。"
        "请 alpha 先用 delegate 委派 bravo 分析乱序边界。bravo 用 reply 回复 parent，"
        "再由 alpha 用 finish 向 all 总结修改及回归方案，建议各自负责一个文件。"
    ),
    "split": (
        "Fix a search UI's two pure helpers. Trim surrounding whitespace and reject outdated results. "
        "Only change the expression body assigned to you. Keep all type annotations and exports. "
        "No other files or tests. Report briefly."
    ),
    "compare": (
        "In src/query.ts only, change the returned expression of query(s) to remove surrounding whitespace "
        "using native string trim methods. Keep internal spaces, type signature, parameter and export. "
        "Do not edit src/results.ts or add files. Report briefly."
    ),
}
MODES = tuple(QUESTIONS)
LIVE = os.getenv("AGENTHUB_TEST_LIVE_ROOM_TEAMS") == "1"
_started = Counter()
_lock = Lock()


@pytest.fixture
def sample(tmp_path, tmp_path_factory):
    # A sibling of the owner-only pytest tree lets the Windows CLI sandbox access
    # the disposable project. No Demo or AgentHub source is copied to this tree.
    base = tmp_path_factory.getbasetemp()
    if LIVE and (base.name != "pytest" or not base.parent.name.startswith("agenthub-pytest-api.")):
        pytest.fail("Run the isolated pnpm test:api wrapper for the approved live test.")
    parent = (
        base.parent if base.name == "pytest" and base.parent.name.startswith("agenthub-pytest-api.") else tmp_path
    )
    root = parent / ("room-" + uuid4().hex[:12])
    root.mkdir()
    git(root, "init", "--template=")
    engine = create_runtime_engine(
        f"sqlite:///{tmp_path / 'usage.sqlite3'}", connect_args={"check_same_thread": False, "timeout": 30}
    )
    SQLModel.metadata.create_all(engine)
    try:
        with DB(engine) as db:
            ws = Workspace(name="Sample", repo_url="local://sample", root_path="apps/demo", default_branch="main")
            db.add(ws)
            db.add_all(
                [
                    Agent(name=role, role=role, adapter_type="scripted_mock", provider="local")
                    for role in ("orchestrator", "frontend", "backend", "qa")
                ]
            )
            flush_fixture_rows(db)
            db.commit()
            yield db, root / "apps/demo/src"
    finally:
        engine.dispose()


def restrict_launches(monkeypatch, mode, root, allowed, native):
    counts = Counter()
    calls, processes, overlaps, inputs = [], [], [], []
    cap = 2 if mode == "discussion" else 1

    def install(cls, name):
        start = cls.start

        def checked(self, command, cwd, *, input_text=None, **kwargs):
            directory = Path(cwd).resolve()
            text = input_text if name == "codex" else json.loads(input_text)["message"]["content"][0]["text"]
            assert QUESTIONS[mode] in text and not kwargs.get("extra_env")
            assert all(
                s not in text
                for s in (
                    "PRIVATE_MEMORY",
                    "Frozen custom behavior",
                    "UNAPPROVED",
                    str(root),
                    str(Path(__file__).resolve().parents[3]),
                )
            )
            if mode == "discussion":
                assert directory.name.startswith("agenthub-turn-")
                assert {p.name for p in directory.iterdir()} == {".git"}
            else:
                assert directory in allowed and directory.is_relative_to(root.parent / ".runs")
                assert {p.name for p in directory.iterdir()} == {".git", "src"}
                assert {p.name: p.read_text(encoding="utf-8") for p in (directory / "src").iterdir()} == SAMPLE
                assert not any(p.is_symlink() for p in directory.rglob("*"))
            with _lock:
                if counts[name] >= cap or (
                    native
                    and (
                        _started[name, mode] >= cap
                        or sum(v for (bot, _), v in _started.items() if bot == name) >= 4
                    )
                ):
                    raise RuntimeError("Refusing a repeated or over-budget acceptance launch")
                counts[name] += 1
                if native:
                    _started[name, mode] += 1
                calls.append(name)
                inputs.append(text)
            process = start(self, command, cwd, input_text=input_text, **kwargs)
            if native and mode != "discussion":
                processes.append(process)
                if len(processes) == 2:
                    overlaps.append(all(p._process.poll() is None for p in processes))
            return process

        monkeypatch.setattr(cls, "start", checked)

    install(SubprocessCodexRunner, "codex")
    install(SubprocessClaudeCodeRunner, "claude")
    return calls, overlaps, inputs


def compact(path):
    return re.sub(r"\s+", "", path.read_text(encoding="utf-8")).removesuffix(";")


def verify_transcript(turns, inputs):
    """Compare decoded objects so newlines and quotes belong to the message, not the transport."""
    previous = []
    for turn, instruction in zip(turns, inputs, strict=True):
        envelope = json.loads(instruction.rsplit("\n", 1)[-1])
        alias = turn["bot"]["alias"]
        if envelope["me"]["alias"] != alias or envelope["priorTurns"] != previous:
            pytest.fail("The discussion transcript or recipient differs from the approved turns.")
        previous.append(dict(sender=alias, action=turn["action"], to=turn["to"], text=turn["text"]))


def exercise(mode, sample, tmp_path, monkeypatch, native):
    db, client, url, request, root, source = project_room(
        sample, tmp_path, monkeypatch, question=QUESTIONS[mode], files=SAMPLE
    )
    assert db.exec(select(Session)).one().session_type == "project"
    if not native:
        if mode == "discussion":
            protocol(
                monkeypatch,
                [
                    ("delegate", "bravo", "Check stale responses"),
                    ("reply", "parent", 'Compare IDs.\nCheck "new" first.'),
                    ("finish", "all", "Trim query and compare request IDs"),
                ],
            )
        else:
            simulate(monkeypatch, mode="split" if mode == "split" else "overlap")
    allowed = set()
    calls, overlap, inputs = restrict_launches(monkeypatch, mode, root, allowed, native)
    set_limit(client, url, maxCalls=4 if mode == "discussion" else 2)
    started = time.monotonic()
    evidence = dict(mode=mode, native=native, calls=calls, overlap=overlap)
    try:
        if mode == "discussion":
            data = dict(
                version=request["version"], postId=request["postId"], members=request["members"], maxTurns=4
            )
            confirmed = launch(client, url, data)
            assert client.post(url + "/teams", json=confirmed).is_success
            thread = client.get(url).json()
            turns = [p for p in thread["posts"] if p["kind"] == "turn"]
            actions = [p["action"] for p in turns]
            evidence.update(
                state=thread["team"]["status"],
                actions=actions,
                errors=[c["code"] for c in thread["team"]["calls"] if c.get("code")],
                suggestions=len(turns[-1].get("suggestions", [])) if turns else 0,
            )
            assert evidence["state"] == "completed"
            assert actions[:2] == ["delegate", "reply"] and actions[-1] == "finish"
            assert calls[:3] == ["codex", "claude", "codex"]
            verify_transcript(turns, inputs)
            assert not db.exec(select(Task)).all() and not git(root, "status", "--porcelain")
        else:
            request.update(
                mode=mode,
                assignments=(
                    []
                    if mode == "compare"
                    else [
                        "Only src/query.ts: change the expression s to s.trim()",
                        "Only src/results.ts: accept if and only if a strictly equals b, using ===",
                    ]
                ),
            )
            result = client.post(url + "/coding", json=preview(client, url, request))
            assert result.is_success
            batch = url + "/coding/" + result.json()["post"]["batch"]["id"]
            allowed.update(Path(r.worktree_path).resolve() for r in db.exec(select(TaskRun)))
            assert len(allowed) == 2 and not calls
            runs = run(db)
            evidence["runs"] = [(r.state, r.error_code) for r in runs]
            assert sorted(calls) == ["claude", "codex"]
            view = client.get(batch).json()
            assert view["state"] == "ready" and not git(root, "status", "--porcelain")
            patches = view["candidates"]
            assert len(patches) == 2 and all(p["patch"] for p in patches)
            for item in patches:
                directory = Path(db.get(TaskRun, item["runId"]).worktree_path)
                if mode == "compare" or item["bot"]["alias"] == "alpha":
                    assert compact(directory / "src/query.ts") in (
                        "exportconstquery=(s:string)=>s.trim()",
                        "exportconstquery=(s:string)=>s.trimStart().trimEnd()",
                    )
                    assert item["files"] == ["src/query.ts"]
                else:
                    assert compact(directory / "src/results.ts") == "exportconstaccepts=(a:number,b:number)=>a===b"
                    assert item["files"] == ["src/results.ts"]
            if mode == "compare":
                assert inputs[0] == inputs[1]
            chosen = [p["runId"] for p in patches][: 1 if mode == "compare" else 2]
            proposal = client.post(batch + "/apply", json=dict(runIds=chosen))
            assert proposal.is_success
            receipt = client.post(
                batch + "/apply", json=dict(runIds=chosen, confirm=True, ticket=proposal.json()["ticket"])
            )
            assert receipt.json()["state"] == "applied"
            assert client.get(batch).json()["selected"] == chosen
            evidence.update(checked=len(patches), applied=len(chosen))
            assert compact(root / "src/query.ts") == compact(
                Path(db.get(TaskRun, chosen[0]).worktree_path) / "src/query.ts"
            )
            if mode == "split":
                assert compact(root / "src/results.ts").endswith("=>a===b")
            else:
                assert compact(root / "src/results.ts").endswith("=>true")
        assert not git(source, "status", "--porcelain")
        usage = client.get(endpoint(url)).json()
        assert usage["dispatches"] == len(calls) and usage["active"] == 0
        evidence.update(tokens=usage["tokens"], usd=usage["usd"], sourceClean=True)
    finally:
        evidence["elapsedSeconds"] = round(time.monotonic() - started, 2)
        print("room-acceptance", json.dumps(evidence))


@pytest.mark.parametrize("mode", MODES)
def test_offline_rehearsal(mode, sample, tmp_path, monkeypatch):
    exercise(mode, sample, tmp_path, monkeypatch, False)


@pytest.mark.skipif(not LIVE, reason="Requires explicit approval for four launches per CLI")
@pytest.mark.parametrize("mode", MODES)
def test_native_room_acceptance(mode, sample, tmp_path, monkeypatch):
    exercise(mode, sample, tmp_path, monkeypatch, True)
