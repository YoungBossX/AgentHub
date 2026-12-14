"""Time the Session task handler, not networking/JSON encoding, on isolated SQLite."""
from math import ceil
from pathlib import Path
from runpy import run_path
from statistics import median
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import perf_counter_ns, process_time_ns

from sqlalchemy import event
from sqlmodel import Session as DbSession, SQLModel

API = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(API), str(API / "tests")]

from app.db_engine import create_runtime_engine
from app.routes.task_runs import read_session_tasks
from test_task_list_projection import seed_task_list


def measure(size, before, rounds=30):
    engine = create_runtime_engine("sqlite://")
    try:
        SQLModel.metadata.create_all(engine)
        seed_task_list(engine, size)
        implementations = (before, read_session_tasks)
        samples = ([], [])
        cpu = ([], [])
        counts = []
        reference = None
        # Warm and count once; no SQL event hooks in timed calls.
        for fn in implementations:
            with DbSession(engine) as db:
                statements = []
                event.listen(db.connection(), "before_cursor_execute", lambda *args: statements.append(args[2]))
                output = fn("main", db)
                counts.append(len(statements))
                if reference is None:
                    reference = output
                assert reference == output
        for n in range(rounds):
            for side in ((0, 1) if n % 2 == 0 else (1, 0)):
                with DbSession(engine) as db:
                    start_cpu = process_time_ns()
                    start = perf_counter_ns()
                    result = implementations[side]("main", db)
                    samples[side].append((perf_counter_ns() - start) / 1e6)
                    cpu[side].append((process_time_ns() - start_cpu) / 1e6)
                    assert result == reference
                    del result
        for side, values in enumerate(samples):
            print(f"{size}x3 {('before', 'after')[side]} n={rounds} sql={counts[side]} "
                  f"p50={median(values):.2f}ms p95={sorted(values)[ceil(.95 * rounds)-1]:.2f}ms "
                  f"mean_cpu={sum(cpu[side])/rounds:.2f}ms fields_and_order=equal", flush=True)
    finally:
        engine.dispose()


if __name__ == "__main__":
    # Fixed, local baseline only. No checkout, fetch or external database.
    base = "cb19f74479f17ee086a9e4e6c1fb741c1b0ca593"
    with TemporaryDirectory() as directory:
        original = Path(directory) / "task_runs.py"
        original.write_bytes(subprocess.check_output(
            ["git", "show", f"{base}:apps/api/app/routes/task_runs.py"], cwd=API,
        ))
        before = run_path(str(original))["read_session_tasks"]
    for size in (20, 500):
        measure(size, before)
