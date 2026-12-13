"""Compare the same session ledger before/after on an isolated SQLite fixture."""
from argparse import ArgumentParser
from math import ceil
from pathlib import Path
import statistics
import subprocess
import sys
from time import perf_counter_ns
from types import ModuleType

API = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(API), str(API / "tests")]

from app.db_engine import create_runtime_engine
from app.ledger import refresh_session_ledger
from sqlmodel import Session as DbSession, SQLModel
from test_ledger_projection import seed_ledger_history


def truth(ledger):
    return ledger.model_dump(exclude={"id", "created_at", "updated_at"})


def measure(before, size, rounds):
    engine = create_runtime_engine("sqlite://")
    try:
        SQLModel.metadata.create_all(engine)
        seed_ledger_history(engine, size)
        samples = [[], []]
        implementations = [before, refresh_session_ledger]
        expected = None
        # Alternate call order and use a fresh identity map every time. The
        # first pair warms the DB and SQL statement cache but isn't reported.
        for index in range(rounds + 1):
            for side in (range(2) if index % 2 == 0 else (1, 0)):
                with DbSession(engine) as db:
                    start = perf_counter_ns()
                    ledger = implementations[side](db, "main-session")
                    elapsed_ms = (perf_counter_ns() - start) / 1e6
                    evidence = truth(ledger)
                    if expected is None:
                        expected = evidence
                    assert evidence == expected
                    if index:
                        samples[side].append(elapsed_ms)
        medians = []
        for side, values in enumerate(samples):
            median = statistics.median(values)
            medians.append(median)
            p95 = sorted(values)[ceil(.95 * len(values)) - 1]
            print(f"{size:>6} tasks/runs {('before', 'after')[side]:6}: p50 {median:8.3f} ms  p95 {p95:8.3f} ms")
        print(f"       p50 ratio {medians[0] / medians[1]:.2f}x; ledger fields matched")
    finally:
        engine.dispose()


if __name__ == "__main__":
    parser = ArgumentParser()
    parser.add_argument("--base", default="d48d69d")
    parser.add_argument("--rounds", type=int, default=20)
    parser.add_argument("--sizes", type=int, nargs="+", default=[20, 10_000])
    args = parser.parse_args()
    if args.rounds < 1 or any(size < 2 for size in args.sizes):
        parser.error("provide at least one round and at least two tasks per fixture")
    # Validate the user input as a local commit, never as command options.
    commit = subprocess.check_output(
        ["git", "rev-parse", "--verify", "--end-of-options", f"{args.base}^{{commit}}"],
        cwd=API, text=True,
    ).strip()
    prior = subprocess.check_output(["git", "show", f"{commit}:apps/api/app/ledger.py"], cwd=API)
    baseline = ModuleType("baseline_ledger")
    exec(compile(prior, f"{commit}:ledger.py", "exec"), baseline.__dict__)
    for tasks in args.sizes:
        measure(baseline.refresh_session_ledger, tasks, args.rounds)
