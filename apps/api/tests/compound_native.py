"""Isolated single-cell worker for the authorized coding-v5 operator run."""
import os
from pathlib import Path
from time import monotonic
import subprocess

from benchmarks.compound_batch import PREFIX, folder, instruction, policy, schedule
from benchmarks.compound_eval import audit, measure, score, variants
from benchmarks.compound_trial import assignment, digest, read, receipt, require, snapshot, writable, write
from history_controls import workspace
from multilingual_native import collect
import repo_trial as pipeline
from test_custom_agents import save
from test_parallel_bot_groups import git


def bind(db, provider, start):
    prompt = instruction(start)
    tools = {} if provider == "codex" else dict(provider_id="local-claude-code-cli", tool_policy="claude_file_edit")
    bot = save(db, mention_alias="clientbot", display_name="Clientbot", role="frontend",
               supported_targets=["demo-frontend"], system_prompt=prompt, **tools)
    return {"frontend": dict(profileId=bot.id, mode="frontend")}, digest(prompt)


def execute(path, case, provider, source, tasks, repos, data):
    name, repo = case["id"], case["repo"]
    clean = repos[repo]
    start = assignment(case, clean)
    seed = dict(before={"src/"+k:v for k,v in start.items()}, license=start["LICENSE"])
    allowed = [k for k in start if writable(k)]
    baseline = data["controls"][name]["start"]
    with workspace(path, seed) as (db, root):
        tree = git(root, "rev-parse", "HEAD^{tree}")
        head = git(root, "rev-parse", "HEAD")
        original = before = pipeline.snapshot(root)
        require(not snapshot(root/PREFIX, start) and all(PREFIX+k in original and
                original[PREFIX+k] != "untracked" for k in start), "Wrong repository export")
        bindings, prompt = bind(db, provider, start)
        initial = dict(tree=tree, prompt=prompt, starter=digest(original))
        write(path/"start.json", initial)
        attempts, graded, reason = [], [], ""
        for turn in range(1,4):
            config = dict(id=name, base=allowed)
            solution = {}
            if source == "fixture":
                target = clean
                if name == "r06" and turn == 1:
                    target = variants(case, tasks, repos)["onlyA"]
                if name == "r06" and turn == 2:
                    # Leave a negative-step regression in a changed file. A pure revert of an
                    # unrelated file is not a deliverable Diff against the original Git tree.
                    key = "src/precisionPrefix.js"
                    target = clean | {key: clean[key].replace("Math.abs(step)", "Math.max(step, 1e-20)")}
                solution = {k:target[k] for k in allowed if (root/PREFIX/k).read_bytes() != target[k].encode()}
                config["patch"] = {k:k for k in solution}
            delivery, changed, after = collect(db, root, config, path, source, provider, bindings, turn,
                                              before, original, head, reason, solution)
            begin = monotonic()
            result, issue = None, None
            if delivery["eligible"]:
                patch = snapshot(root/PREFIX, start)
                require(sorted(PREFIX+k for k in patch) == changed, "Invalid cumulative patch")
                write(path/f"patch-{turn}.json", patch)
                if any(r["candidate"] == digest(start | patch) for r in graded):
                    issue = "repeated"
                else:
                    try:
                        observed, = measure(repo, [start | patch])
                        checks = score(data["reference"][repo], observed)
                    except (subprocess.TimeoutExpired, ValueError):
                        issue = "ungraded"
                    else:
                        result = receipt(case, start, patch, graded, checks, baseline)
                        graded.append(result)
            require(after == pipeline.snapshot(root), "Candidate changed during grading")
            passed = bool(result and result["passed"])
            row = dict(delivery, changed=changed, grade=result, issue=issue, passed=passed,
                       validationMs=round((monotonic()-begin)*1000))
            write(path/f"attempt-{turn}.json",row)
            attempts.append(row)
            print(path.name,turn,row["records"][0]["state"],issue,
                  (result["unresolved"],result["regressions"]) if result else None,flush=True)
            if not result or not result["feedback"]:
                break
            reason, before = result["feedback"], after
        summary = dict(id=name,provider=provider,source=source,attempts=attempts,**initial,
                       first=attempts[0]["passed"],final=attempts[-1]["passed"])
        write(path/"result.json",summary)


def worker():
    root = Path(os.environ["AH_COMPOUND_ROOT"])
    plan = read(root/"plan.json")
    tasks, repos, data, _ = audit()
    source = plan["source"]
    require(source in ("native","fixture") and plan["policy"] == policy()
            and plan["cells"] == schedule(tasks, source), "Wrong plan")
    if source == "native":
        require(not os.getenv("CI") and os.getenv("AH_COMPOUND_AUTH") == "12+24", "Approval required")
    index = int(os.environ["AH_COMPOUND_INDEX"])
    require(0 <= index < len(plan["cells"]), "Wrong assignment")
    cell = plan["cells"][index]
    execute(folder(root,index,cell),tasks[cell[0]],cell[1],source,tasks,repos,data)
