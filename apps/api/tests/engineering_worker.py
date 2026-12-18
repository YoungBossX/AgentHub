"""One two-stage exercise per process. Only the operator batch invokes this module."""
import os
from pathlib import Path
from time import monotonic

from benchmarks.compound_batch import PREFIX
from benchmarks.compound_trial import assignment, digest, read, require, snapshot, writable, write
from benchmarks.engineering import catalog, observations, policy, prompt
from history_controls import workspace
from multilingual_native import collect
import repo_trial as pipeline
from test_custom_agents import save
from test_parallel_bot_groups import git


def stage(folder, source, case, number, base, clean, reference):
    review = number == 2
    provider = case["order"][number-1]
    seed = dict(before={"src/"+k: v for k, v in base.items()}, license=base["LICENSE"])
    with workspace(folder, seed) as (db, root):
        head = git(root, "rev-parse", "HEAD")
        before = pipeline.snapshot(root)
        require(not snapshot(root/PREFIX, base) and all(PREFIX+k in before for k in base), "Starter drift")
        tools = {} if provider == "codex" else dict(provider_id="local-claude-code-cli", tool_policy="claude_file_edit")
        text = prompt(base, review)
        bot = save(db, mention_alias="clientbot", display_name="Clientbot", role="frontend",
                   supported_targets=["demo-frontend"], system_prompt=text, **tools)
        bindings = {"frontend": dict(profileId=bot.id, mode="frontend")}
        config = dict(id=case["id"], base=[k for k in base if writable(k)])
        solution = {}
        if source == "fixture":
            paths = [f["path"] for f in case["faults"]]
            if case["id"] == "e01" and not review:
                paths = paths[:1]
            solution = {k:clean[k] for k in paths if base[k] != clean[k]}
            config["patch"] = {k:k for k in solution}
        delivery, changed, after = collect(db, root, config, folder, source, provider, bindings,
                                           1, before, before, head, "", solution)
        record, = delivery["records"]
        patch = {}
        missing = None
        begin = monotonic()
        if delivery["eligible"]:
            patch = snapshot(root/PREFIX, base)
            require(sorted(PREFIX+k for k in patch) == changed, "Diff mismatch")
            missing, = observations(reference, [base | patch], case["repo"])
        require(after == pipeline.snapshot(root), "Unstable input")
        write(folder/"patch.json", patch)
        row = dict(provider=provider, input=digest(base), output=digest(base | patch),
                   prompt=digest(text), files=sorted(patch), missing=missing,
                   dispatchMs=delivery["dispatchMs"], validationMs=round((monotonic()-begin)*1000),
                   state=record["state"], error=record["error"], tokens=record["tokens"],
                   interventions=delivery["interventions"], eligible=delivery["eligible"])
        write(folder/"stage.json", row)
        print(case["id"], number, provider, row["state"], row["error"], row["tokens"],
              len(missing) if missing is not None else "-", flush=True)
        return row, patch


def worker():
    path = Path(os.environ["AH_ENGINEERING_CELL"])
    plan = read(path.parent/"plan.json")
    cases, repos, refs = catalog()
    case = cases[path.name]
    source = plan["source"]
    require(plan["policy"] == policy() and source in ("native", "fixture"), "Wrong run")
    if source == "native":
        require(not os.getenv("CI") and os.environ.get("AH_ENGINEERING_APPROVED") == "12", "Not authorized")
    path.mkdir()
    clean = repos[case["repo"]]
    base = assignment(case, clean)
    rows = []
    for number in (1, 2):
        row, patch = stage(path/str(number), source, case, number, base, clean, refs[case["repo"]])
        rows.append(row)
        if not row["eligible"]:
            break
        base = base | patch
    write(path/"result.json", rows)
