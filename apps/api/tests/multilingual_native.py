"""One isolated operator process per coding-v4 delivery. Never auto-collected by pytest."""
from collections import Counter
import os
from pathlib import Path
from time import monotonic

from pytest import MonkeyPatch
from sqlmodel import select

from app.models import Message, TaskRunEvent
from benchmarks.multilingual_container import isolated
from benchmarks.multilingual_eval import (ARCHIVE, audit, catalog, digest, files, grade, job, read, require, run)
from benchmarks.multilingual_trial import next_hint
from history_controls import workspace, write
import repo_trial as pipeline
from test_custom_agents import save
from test_parallel_bot_groups import git

PREFIX = "apps/demo/src/library/"


def profile(db, case, sources, provider):
    index = "\n".join(f"{name} ({len(text.splitlines())} 行)" for name, text in sorted(sources.items()))
    prompt = ("请在隔离 Demo 中自行定位并实际修复下面的故障。只允许改 " + PREFIX +
              " 下已有源码，保留公共接口和正常行为。不要修改其他文件、执行测试、Git、联网或安装依赖。"
              "可以在该目录读取和查找代码，大文件请分段阅读。不要硬编码答案。若收到失败类别，"
              "请在当前改动基础上继续修复。完成后简述修改。\n" + case["title"] + "\n" +
              case["symptom"] + "\n全部模块（相对于上述目录）：\n" + index)
    tools = {} if provider == "codex" else dict(provider_id="local-claude-code-cli", tool_policy="claude_file_edit")
    bot = save(db, mention_alias="clientbot", display_name="Clientbot", role="frontend",
               supported_targets=["demo-frontend"], system_prompt=prompt, **tools)
    return {"frontend": dict(profileId=bot.id, mode="frontend")}, digest(prompt)


def fixture(case, blobs, turn):
    paths = case["patch"]
    if case["id"] == "t09":
        paths = ["src/map/reduce.ts" if turn == 1 else "src/set/reduce.ts"]
    patch = {PREFIX+p: blobs[case["patch"][p]] for p in paths}
    if case["id"] == "t09" and turn == 2:
        name = PREFIX+"src/set/reduce.ts"
        patch[name] = patch[name].replace("arguments.length >= 3", "initialValue !== undefined")
    return patch


def collect(db, root, case, folder, source, provider, profile_id, turn, before, original, head, reason, blobs):
    launches, starts = Counter({provider: turn-1}), []
    roles = {"frontend": provider}
    with MonkeyPatch.context() as patch:
        if source == "fixture":
            patch.setattr(pipeline, "solution", lambda task, role: fixture(task, blobs, turn))
        pipeline.bind(patch, root, case, roles, folder, source, launches, starts, turn, False)
        begin = monotonic()
        ids, ok = pipeline.dispatch(db, case, profile_id, roles, reason)
        elapsed = round((monotonic()-begin)*1000)
    require(len(starts) == len(ids) == 1 and starts[0][1] == before, "Unconfirmed launch or input")
    after = pipeline.snapshot(root)
    record = dict(starts[0][0], **pipeline.receipt(db, ids[0]), changes=pipeline.changed(before, after),
                  post=digest(after))
    require(record["adapter"] == provider, "Wrong adapter")
    allowed = {PREFIX+k for k in case["base"]}
    changed = pipeline.changed(original, after)
    scope = bool(record["changes"] and changed and set(record["changes"]) <= allowed and set(changed) <= allowed
                 and after.keys() == original.keys() and git(root, "rev-parse", "HEAD") == head)
    messages = db.exec(select(Message).where(Message.sender_type == "user")).all()
    approvals = db.exec(select(TaskRunEvent).where(TaskRunEvent.event_type == "approval.requested")).all()
    interventions = len(messages) - turn + len(approvals)
    eligible = bool(scope and ok and not interventions and record["state"] == "completed" and
                    record["diff"] and not record["error"])
    data = dict(round=turn, records=[record], groupComplete=ok, dispatchMs=elapsed, scope=scope,
                interventions=interventions, eligible=eligible, feedback=reason)
    write(folder/f"delivery-{turn}.json", data)
    return data, changed, after


def evaluate(case, candidate, image):
    jobs = [job(case, candidate)]
    observations = isolated(jobs, image) if case["language"] == "py" else run(jobs)
    return grade(case, observations[0])


def execute(folder, case, provider, blobs, baseline, image, source):
    sources = files(case, blobs)
    seed = dict(before={"src/"+k: v for k, v in sources.items()}, license=blobs[case["license"]])
    with workspace(folder, seed) as (db, root):
        tree = git(root, "rev-parse", "HEAD^{tree}")
        head = git(root, "rev-parse", "HEAD")
        original = before = pipeline.snapshot(root)
        require(all((root/PREFIX/k).read_bytes() == v.encode() for k, v in sources.items()), "Source mismatch")
        bindings, prompt_hash = profile(db, case, sources, provider)
        write(folder/"start.json", dict(tree=tree, prompt=prompt_hash, starter=digest(original)))
        attempts, reason = [], ""
        for turn in range(1, 4):
            delivery, changed, after = collect(db, root, case, folder, source, provider, bindings, turn,
                                               before, original, head, reason, blobs)
            checks, candidate_hash, feedback = [], None, None
            begin = monotonic()
            if delivery["eligible"]:
                patch = {p.removeprefix(PREFIX): (root/p).read_bytes().decode("utf8") for p in changed}
                candidate = sources | patch
                candidate_hash = digest(candidate)
                write(folder/f"patch-{turn}.json", patch)
                checks = evaluate(case, candidate, image)
                feedback = next_hint(case, checks, turn, baseline)
            require(after == pipeline.snapshot(root), "Unstable grading input")
            row = dict(delivery, changed=changed, checks=checks, candidate=candidate_hash,
                       validationMs=round((monotonic()-begin)*1000), passed=checks == [True]*6)
            write(folder/f"attempt-{turn}.json", row)
            attempts.append(row)
            print(folder.name, turn, delivery["records"][0]["state"], len(checks), sum(checks), flush=True)
            if not feedback:
                break
            reason, before = feedback, after
        result = dict(id=case["id"], provider=provider, source=source, tree=tree, prompt=prompt_hash,
                      starter=digest(original), attempts=attempts, first=attempts[0]["passed"],
                      final=attempts[-1]["passed"])
        write(folder/"result.json", result)
        return result


def worker():
    from benchmarks.multilingual_batch import policy, schedule
    batch = Path(os.environ["AH_PAIR_ROOT"])
    plan = read(batch/"plan.json")
    source = plan["source"]
    cases, blobs = catalog()
    receipt = read(ARCHIVE/"controls.json")
    audit(cases, receipt)
    require(source in ("native", "fixture") and plan["policy"] == policy()
            and plan["cells"] == schedule(cases, source), "Wrong batch")
    if source == "native":
        require(not os.getenv("CI") and os.environ.get("AH_PAIR_AUTH") == "30+60-per-cli", "No approval")
    index = int(os.environ["AH_PAIR_INDEX"])
    require(0 <= index < len(plan["cells"]), "Wrong cell")
    name, provider = plan["cells"][index]
    case = next(c for c in cases if c["id"] == name)
    baseline = next(row for row in receipt["rows"] if row["id"] == name)["before"]
    execute(batch/f"{index+1:02}-{name}-{provider}", case, provider, blobs, baseline, plan["image"], source)
