"""Time public_regeneration only; one preloaded message, isolated SQLite, alternating cold ORM sessions."""
from argparse import ArgumentParser
from math import ceil
from pathlib import Path
from statistics import median
import subprocess
import sys
from time import perf_counter_ns
from types import ModuleType

API = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(API), str(API / "tests")]

from sqlmodel import Session as DbSession, SQLModel
from app.db_engine import create_runtime_engine
from app.message_regeneration import public_regeneration
from app.models import Message
from test_regeneration_projection import seed_history

BASE = "db4a61363a90a8d27996b2c795e8dc4ea9952eee"


def measure(engine, size, key, rounds, before):
    implementations = (before, public_regeneration)
    samples = [[], []]
    expected = None
    for index in range(rounds + 1):
        # Discard the first warm-up pair; reverse execution order for each pair.
        for side in ((0, 1) if index % 2 == 0 else (1, 0)):
            with DbSession(engine) as db:
                message = db.get(Message, key)
                start = perf_counter_ns()
                actual = implementations[side](db, message)
                duration = (perf_counter_ns() - start) / 1e6
                if expected is None:
                    expected = actual
                if actual != expected:
                    raise AssertionError(f"{key}: {actual!r} differs from baseline {expected!r}")
                if index:
                    samples[side].append(duration)
    for label, timings in zip(("before", "after"), samples):
        p95 = sorted(timings)[ceil(.95 * len(timings)) - 1]
        print(f"{size:>5} {key:7} {label:6} p50={median(timings):.4f} ms p95={p95:.4f} ms")
    print(f"  {rounds} paired samples, lineage/action matched")


if __name__ == "__main__":
    parser = ArgumentParser()
    parser.add_argument("--rounds", type=int, default=30)
    args = parser.parse_args()
    if args.rounds < 1:
        parser.error("rounds must be positive")
    filename = f"{BASE}:apps/api/app/message_regeneration.py"
    prior = subprocess.check_output(["git", "show", filename], cwd=API)
    baseline = ModuleType("baseline_message_regeneration")
    exec(compile(prior, filename, "exec"), baseline.__dict__)
    for size in (20, 10_000):
        engine = create_runtime_engine("sqlite://")
        try:
            SQLModel.metadata.create_all(engine)
            seed_history(engine, size)
            for key in ("request", "reply"):
                measure(engine, size, key, args.rounds, baseline.public_regeneration)
        finally:
            engine.dispose()
