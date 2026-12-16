"""Operator-only historical trials. No native CLI in default pytest discovery."""
from collections import Counter
import os
from pathlib import Path
from time import monotonic

from sqlmodel import select

from app.models import Message, TaskRunEvent
from benchmarks.history_eval import (VERSION, allowed_next, catalog, destination, digest, feedback,
                                     locations, passed, plan, read, require)
from history_controls import assess, grader_policy, workspace, write
import repo_trial as pipeline
from test_custom_agents import save
from test_parallel_bot_groups import git


def trial_policy():
    return digest([grader_policy(), pipeline.trial_policy(), Path(__file__).read_text(encoding="utf8")])


def profile(db, case, provider):
    tools = {} if provider == "codex" else dict(provider_id="local-claude-code-cli", tool_policy="claude_file_edit")
    prompt = ("请自行定位并修复以下故障。只改 apps/demo/src/library/ 中已有的 JS 模块，"
              "尽量小范围修改，保持公开接口，不要硬编码结果。不要改其他文件、执行测试、Git、安装或联网。"
              "如有验收反馈，请在当前代码基础上继续修复并保持原有正确行为。直接修改并简要说明。"
              + case["symptom"])
    bot = save(db, mention_alias="clientbot", display_name="Clientbot", role="frontend",
               supported_targets=["demo-frontend"], system_prompt=prompt, **tools)
    return {"frontend": dict(profileId=bot.id, mode="frontend")}


def fixture(case, turn):
    # Split one genuine three-file fix to exercise both feedback levels.
    files = case["after"]
    if case["id"] == "precision":
        path = ("src/formatDecimal.js", "src/formatPrefixAuto.js", "src/locale.js")[turn-1]
        files = {path: files[path]}
    return {destination(k): v for k, v in files.items()}


def execute(folder, case, provider, control, monkeypatch, launches, source):
    with workspace(folder, case) as (db, root):
        tree = git(root, "rev-parse", "HEAD^{tree}")
        require(tree == control["tree"], "Starter tree changed")
        head = git(root, "rev-parse", "HEAD")
        original = before = pipeline.snapshot(root)
        allowed = {destination(k) for k in case["before"]}
        bindings = profile(db, case, provider)
        assigned = {"frontend": provider}
        attempts, reason = [], ""
        for turn in range(1, 4):
            starts = []
            with monkeypatch.context() as patch:
                if source == "fixture":
                    patch.setattr(pipeline, "solution", lambda task, role: fixture(task, turn))
                pipeline.bind(patch, root, case, assigned, folder, source, launches, starts, turn, False)
                begin = monotonic()
                ids, ok = pipeline.dispatch(db, case, bindings, assigned, reason)
                elapsed = round((monotonic()-begin)*1000)
            require(len(starts) == len(ids) == 1 and starts[0][1] == before, "Incomplete or changed input")
            after = pipeline.snapshot(root)
            record = dict(starts[0][0], **pipeline.receipt(db, ids[0]),
                          changes=pipeline.changed(before, after), post=digest(after))
            require(record["adapter"] == provider, "Unexpected adapter")
            files = pipeline.changed(original, after)
            scope = (bool(record["changes"]) and bool(files) and set(record["changes"]) <= allowed
                     and set(files) <= allowed and original.keys() == after.keys()
                     and git(root, "rev-parse", "HEAD") == head)
            messages = db.exec(select(Message).where(Message.sender_type == "user")).all()
            approvals = db.exec(select(TaskRunEvent).where(TaskRunEvent.event_type == "approval.requested")).all()
            interventions = len(messages) - turn + len(approvals)
            eligible = bool(ok and scope and not interventions and record["state"] == "completed"
                            and record["diff"] and not record["error"])
            details = dict(round=turn, records=[record], dispatchMs=elapsed, eligible=eligible, scope=scope,
                           groupComplete=ok, interventions=interventions, feedback=reason)
            write(folder/f"delivery-{turn}.json", details)
            start = monotonic()
            grade = assess(root, case) if eligible else dict(build=False, checks=[])
            require(after == pipeline.snapshot(root), "Unstable candidate")
            if grade["build"]:
                require(all(grade[k] == control["after"][k] for k in ("browser", "profile", "stages")),
                        "Acceptance environment changed")
            row = dict(details, **grade, turn=turn, files=files, **locations(case, files),
                       validationMs=round(1000*(monotonic()-start)))
            attempts.append(row)
            write(folder/f"attempt-{turn}.json", row)
            print(source, folder.name, turn, record["state"], eligible, sum(row["checks"]), flush=True)
            if not allowed_next(row):
                break
            before, reason = after, feedback(case, row)
        result = dict(id=case["id"], provider=provider, tree=tree, source=source, attempts=attempts,
                      first=passed(attempts[0]), final=passed(attempts[-1]))
        write(folder/"result.json", result)
        return result


def run(output, monkeypatch, source):
    cases, key = catalog()
    controls = read(Path(os.environ["AGENTHUB_HISTORY_CONTROLS"]))
    signature = trial_policy()
    require(controls["policy"] == grader_policy() and controls["digest"] == key, "Stale controls")
    schedule = plan(cases)
    if source == "fixture":
        schedule = schedule[::2]
    else:
        from benchmarks.verify_history import verify
        require(source == "native" and not os.getenv("CI") and
                os.getenv("AGENTHUB_HISTORY_AUTH") == "4+8-per-cli", "Approval needed")
        q = Path(os.environ["AGENTHUB_HISTORY_QUALIFIED"]).resolve()
        proof = read(q)
        verify(controls, proof)
        require(proof["policy"] == signature and q.name == "qualified.json", "Stale simulation")
        for name in ("CODEX_CLI_PATH", "CLAUDE_CODE_CLI_PATH"):
            require(Path(os.environ[name]).is_file(), "Missing executable")
        write(q.with_suffix(".consumed.json"), dict(output=output.name, digest=key))
    print(source, output, flush=True)
    write(output/"plan.json", dict(digest=key, policy=signature, cells=schedule))
    lookup = {c["id"]: (c, r) for c, r in zip(cases, controls["rows"], strict=True)}
    launches, rows = Counter(), []
    for pos, (name, provider) in enumerate(schedule, 1):
        case, control = lookup[name]
        require(catalog()[1] == key and trial_policy() == signature, "Source drift")
        row = execute(output/f"{pos:02}-{name}", case, provider, control, monkeypatch, launches, source)
        if source == "fixture":
            require(row["final"] and len(row["attempts"]) == (3 if name == "precision" else 1),
                    "Invalid simulation")
        rows.append(row)
    require(signature == trial_policy() and key == catalog()[1], "Changed protocol")
    batch = dict(version=VERSION, digest=key, policy=signature, source=source, controls=digest(controls),
                 rows=rows, launches=dict(launches))
    write(output/("qualified.json" if source == "fixture" else "native.json"), batch)


def test_smoke(tmp_path_factory, monkeypatch):
    run(tmp_path_factory.getbasetemp().parent, monkeypatch, "fixture")


def test_native(tmp_path_factory, monkeypatch):
    run(tmp_path_factory.getbasetemp().parent, monkeypatch, "native")
