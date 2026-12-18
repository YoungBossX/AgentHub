"""Explicit operator command. No network access in qualification or replay."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import os
from pathlib import Path
import subprocess
import sys

from benchmarks.coding_eval import API, digest, read, require
from benchmarks.compound_eval import ROOT
from benchmarks.engineering import catalog, policy, qualify
from benchmarks.multilingual_eval import write

FIXTURES = ("e01", "e06", "e09")


def launch(root, name):
    cell = root/name
    if not cell.exists():
        env = dict(os.environ, AH_ENGINEERING_CELL=str(cell),
                   AGENTHUB_DATABASE_URL="sqlite:///"+(root/(name+".db")).as_posix(),
                   AGENTHUB_LLM_PLANNER_ENABLED="false", AGENTHUB_LLM_PLANNER_PROVIDER="disabled")
        for key in ("AGENTHUB_EVAL_CI", "AGENTHUB_OPERATIONS_CONFIG", "PYTEST_ADDOPTS", "AGENTHUB_COMPARE"):
            env.pop(key, None)
        code = "import sys; sys.path.insert(0,'tests'); from engineering_worker import worker; worker()"
        subprocess.run([sys.executable, "-c", code], cwd=API, env=env, check=True)
    return read(cell/"result.json")


def proof(root):
    data = read(root/"batch.json")
    require(data["source"] == "fixture" and data["policy"] == policy()
            and set(data["rows"]) == set(FIXTURES) and len(data["calibration"]["controls"]) == 12
            and data["calibration"]["policy"] == policy(), "Invalid qualification")
    for name, rows in data["rows"].items():
        first, second = rows
        require(first["eligible"] and first["output"] == second["input"]
                and rows == read(root/name/"result.json"), "Bad fixture")
        if name == "e01":
            require(first["missing"] and second["missing"] == [], "Expected rescue")
        else:
            require(first["missing"] == [] and second["error"] == "TASK_RUN_NO_CHANGES"
                    and second["input"] == second["output"], "Expected unchanged")
    return data["calibration"]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("mode", choices=["fixture", "native", "continue"])
    parser.add_argument("root", type=Path)
    parser.add_argument("--proof", type=Path)
    parser.add_argument("--approved-12-per-cli", action="store_true")
    args = parser.parse_args()
    root = args.root.resolve()
    require(not root.is_relative_to(ROOT), "Use external directory")
    cases, _, _ = catalog()
    if args.mode == "fixture":
        source = "fixture"
        names = FIXTURES
        calibration = qualify()
    else:
        require(args.approved_12_per_cli and args.proof and not os.getenv("CI"), "Approval required")
        for key in ("CODEX_CLI_PATH", "CLAUDE_CODE_CLI_PATH"):
            require(Path(os.environ[key]).is_file(), "CLI missing")
        source = "native"
        names = tuple(cases)
        calibration = proof(args.proof)
        os.environ["AH_ENGINEERING_APPROVED"] = "12"
    plan = dict(policy=policy(), source=source, calibration=calibration)
    marker = dict(root=str(root), plan=digest(plan))
    if args.mode == "continue":
        require(read(root/"plan.json") == plan and read(args.proof/"used.json") == marker, "Wrong batch")
    else:
        root.mkdir()
        if source == "native":
            write(args.proof/"used.json", marker)
        write(root/"plan.json", plan)
    with ThreadPoolExecutor(max_workers=2) as pool:
        rows = dict(zip(names, pool.map(lambda name: launch(root, name), names), strict=True))
    write(root/"batch.json", dict(plan, rows=rows))
    if source == "fixture":
        proof(root)
    print("Recorded", len(rows), source, "pairs")


if __name__ == "__main__":
    main()
