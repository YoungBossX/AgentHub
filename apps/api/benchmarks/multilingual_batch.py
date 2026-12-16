"""Explicit operator launcher. One fresh worker per cell, no retries following a process error."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import os
from pathlib import Path
import subprocess
import sys

from benchmarks.multilingual_eval import (API, ARCHIVE, ROOT, VERSION, audit, catalog, digest, read, require,
                                          signature, write)
from benchmarks.verify_repo import verify_local

PROVIDERS = ("codex", "claude_code")


def policy():
    paths = [Path(__file__), API/"benchmarks/multilingual_container.py", API/"benchmarks/multilingual_trial.py",
             *[API/"tests"/(n+".py") for n in ("multilingual_native", "repo_trial", "history_controls")]]
    return digest([signature(), *[p.read_text(encoding="utf8") for p in paths]])


def schedule(cases, source):
    if source == "fixture":
        return [["p01", "codex"], ["p09", "claude_code"], ["t09", "codex"], ["j10", "claude_code"]]
    return [[c["id"], p] for n, c in enumerate(cases) for p in (PROVIDERS if n%2 == 0 else PROVIDERS[::-1])]


def folder(root, index, cell):
    return root/f"{index+1:02}-{cell[0]}-{cell[1]}"


def start(root, source, proof):
    cases, _ = catalog()
    controls = read(ARCHIVE/"controls.json")
    audit(cases, controls)
    image = os.environ["AGENTHUB_EVAL_PYTHON_IMAGE"]
    plan = dict(version=VERSION, source=source, policy=policy(), image=image,
                controls=digest(controls), cells=schedule(cases, source))
    require(not root.is_relative_to(ROOT) and root.is_absolute(), "Use a new external directory")
    if source == "native":
        for env in ("CODEX_CLI_PATH", "CLAUDE_CODE_CLI_PATH"):
            require(Path(os.environ[env]).is_file(), "Missing CLI")
        require(proof is not None, "Missing rehearsal")
        fixture = read(proof/"fixture.json")
        require(fixture["source"] == "fixture" and fixture["image"] == image and fixture["policy"] == policy()
                and fixture["cells"] == schedule(cases, "fixture") and fixture["controls"] == plan["controls"],
                "Stale rehearsal")
        for i, (cell, row) in enumerate(zip(fixture["cells"], fixture["rows"], strict=True)):
            require([row["id"], row["provider"]] == cell and row["final"] and row["source"] == "fixture"
                    and len(row["attempts"]) == (3 if row["id"] == "t09" else 1), "Failed rehearsal")
            verify_local(folder(proof, i, cell), row)
        plan["qualification"] = digest(fixture)
    root.mkdir()
    if source == "native":
        write(proof/"consumed.json", dict(batch=root.name, signature=digest(plan)))
    write(root/"plan.json", plan)
    return plan


def launch(root, index, cell):
    target = folder(root, index, cell)
    if target.exists():
        require((target/"result.json").is_file(), "Unresolved delivery "+target.name)
        return read(target/"result.json")
    env = dict(os.environ, AH_PAIR_ROOT=str(root), AH_PAIR_INDEX=str(index),
               AGENTHUB_DATABASE_URL="sqlite:///"+(root/f"bootstrap-{index}.db").as_posix(),
               AGENTHUB_LLM_PLANNER_ENABLED="false", AGENTHUB_LLM_PLANNER_PROVIDER="disabled")
    for key in ("AGENTHUB_EVAL_CI", "AGENTHUB_OPERATIONS_CONFIG", "PYTEST_ADDOPTS", "AGENTHUB_COMPARE"):
        env.pop(key, None)
    code = "import sys; sys.path.insert(0,'tests'); from multilingual_native import worker; worker()"
    result = subprocess.run([sys.executable, "-c", code], cwd=API, env=env)
    require(result.returncode == 0, "Worker failed: "+target.name)
    return read(target/"result.json")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("source", choices=["fixture", "native", "continue"])
    parser.add_argument("root", type=Path)
    parser.add_argument("--proof", type=Path)
    parser.add_argument("--approved-30-plus-60-per-cli", action="store_true")
    args = parser.parse_args()
    root = args.root.resolve()
    if args.source != "fixture":
        require(not os.getenv("CI") and args.approved_30_plus_60_per_cli, "Explicit batch approval required")
        os.environ["AH_PAIR_AUTH"] = "30+60-per-cli"
    if args.source == "continue":
        plan = read(root/"plan.json")
        require(plan["source"] == "native" and plan["policy"] == policy()
                and plan["image"] == os.environ["AGENTHUB_EVAL_PYTHON_IMAGE"]
                and read(args.proof/"consumed.json") == dict(batch=root.name, signature=digest(plan)),
                "Wrong continuation")
    else:
        plan = start(root, args.source, args.proof)
    rows = []
    print("BATCH", root.name, plan["source"], flush=True)
    # A failed worker stops further dispatch after the current two pairs have settled.
    with ThreadPoolExecutor(max_workers=4) as pool:
        for pos in range(0, len(plan["cells"]), 4):
            group = plan["cells"][pos:pos+4]
            futures = [pool.submit(launch, root, pos+i, cell) for i, cell in enumerate(group)]
            rows.extend(f.result() for f in futures)
            print("COMPLETE", len(rows), "first", sum(r["first"] for r in rows),
                  "final", sum(r["final"] for r in rows), flush=True)
    require(plan["policy"] == policy(), "Protocol changed")
    if args.source == "fixture":
        require(all(r["final"] and len(r["attempts"]) == (3 if r["id"] == "t09" else 1)
                    for r in rows), "Invalid rehearsal")
    write(root/(plan["source"]+".json"), dict(plan, rows=rows))


if __name__ == "__main__":
    main()
