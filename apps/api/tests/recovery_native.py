"""One isolated per-cell process. Only the approved operator launcher may select native."""
import os
from pathlib import Path

from pytest import MonkeyPatch

from app.claude_code_adapter import ClaudeCodeAdapter
from benchmarks import multilingual_eval as v4, compound_eval as v5
from benchmarks.compound_trial import assignment, snapshot, writable
from benchmarks.multilingual_eval import digest, require, write, read
from benchmarks.recovery_eval import assess
from compound_native import bind
from history_controls import workspace
from multilingual_native import PREFIX, collect, evaluate, profile
import repo_trial as pipeline
from test_parallel_bot_groups import git


class RecheckClaude(ClaudeCodeAdapter):
    def __init__(self, **kwargs):
        super().__init__(max_budget_usd="2.50", **kwargs)

    def _build_command(self, request):
        args = super()._build_command(request)
        require(args.count("--max-budget-usd") == 1 and args[args.index("--max-budget-usd")+1] == "2.50",
                "Unexpected CLI budget")
        return args


def worker():
    from benchmarks.recovery_batch import CELLS, policy, feedback
    root = Path(os.environ["AH_RECOVERY_ROOT"]).resolve()
    plan = read(root/"plan.json")
    source = plan["source"]
    require(source in ("fixture", "native") and plan["policy"] == policy()
            and plan["cells"] == CELLS and not root.is_relative_to(v4.ROOT), "Invalid plan")
    if source == "native":
        require(not os.getenv("CI") and os.getenv("AH_RECOVERY_AUTH") == digest(plan)
                and read(root.parent/"fixture"/"consumed.json") == digest(plan), "Approval required")
    index = int(os.environ["AH_RECOVERY_INDEX"])
    require(0 <= index < len(CELLS), "Unknown cell")
    name, provider = CELLS[index]
    folder = root/f"{name}-{provider}"
    reason = feedback(name, provider)
    solution = {}
    if name == "p04":
        cases, blobs = v4.catalog()
        case = next(c for c in cases if c["id"] == name)
        start = v4.files(case, blobs)
        license_text = blobs[case["license"]]
        allowed = list(start)
        if source == "fixture":
            solution = {k: blobs[v] for k, v in case["patch"].items()}
    else:
        tasks, repos, data, _ = v5.audit()
        case = tasks[name]
        clean = repos[case["repo"]]
        start = assignment(case, clean)
        license_text = start["LICENSE"]
        allowed = [k for k in start if writable(k)]
        if source == "fixture":
            solution = {k: clean[k] for k in allowed if start[k] != clean[k]}

    seed = dict(before={"src/"+k: v for k, v in start.items()}, license=license_text)
    with workspace(folder, seed) as (db, repo):
        tree = git(repo, "rev-parse", "HEAD^{tree}")
        head = git(repo, "rev-parse", "HEAD")
        before = pipeline.snapshot(repo)
        require(all((repo/PREFIX/k).read_bytes() == v.encode() for k, v in start.items()), "Export mismatch")
        bindings, prompt = (profile(db, case, start, provider) if name == "p04" else bind(db, provider, start))
        initial = dict(tree=tree, prompt=prompt, starter=digest(before))
        write(folder/"start.json", initial)
        config = dict(id=name, base=allowed, patch={k: k for k in solution})
        with MonkeyPatch.context() as patcher:
            patcher.setattr("app.run_engine.ClaudeCodeAdapter", RecheckClaude)
            delivery, changed, after = collect(db, repo, config, folder, source, provider, bindings,
                                               1, before, before, head, reason, solution)
        checks, extra, candidate_hash = [], {}, None
        if delivery["eligible"]:
            if name == "p04":
                patch = {p.removeprefix(PREFIX): (repo/p).read_bytes().decode() for p in changed}
            else:
                patch = snapshot(repo/PREFIX, start)
            require(sorted(PREFIX+k for k in patch) == changed, "Unexpected patch")
            write(folder/"patch-1.json", patch)
            candidate = start | patch
            candidate_hash = digest(candidate)
            if name == "p04":
                checks = evaluate(case, candidate, plan["image"])
            else:
                checks, extra = assess(case, clean, data, candidate)
        require(after == pipeline.snapshot(repo), "Unstable input")
        passed = checks == [True]*(6 if name == "p04" else 64) and not any(extra.values())
        row = dict(delivery, changed=changed, checks=checks, differences=extra,
                   candidate=candidate_hash, passed=passed)
        write(folder/"attempt-1.json", row)
        write(folder/"result.json", dict(id=name, provider=provider, source=source, attempts=[row], **initial))
        print(folder.name, row["records"][0]["state"], sum(checks), len(checks),
              {k: len(v) for k, v in extra.items()}, flush=True)
