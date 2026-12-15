"""Exercise repeated SSE reconnects on a disposable session with 50k events."""
import argparse
import asyncio
import json
from math import ceil
from time import perf_counter
from uuid import UUID

from sqlalchemy.pool import StaticPool
from sqlmodel import SQLModel, Session, create_engine

from app.events import format_session_cursor
from app.models import TaskRunEvent
from benchmarks.session_reads import setup, stream


async def run(rounds):
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    SQLModel.metadata.create_all(engine)
    try:
        with Session(engine) as db:
            setup(db)
            anchor = format_session_cursor(db.get(TaskRunEvent, str(UUID(int=49900))))
        timings = []
        start = perf_counter()
        for cycle in range(rounds):
            tick = perf_counter()
            with Session(engine) as db:
                frames = await stream(db, anchor)
            if len(frames) != 100:
                raise RuntimeError(f"Incomplete batch at {cycle}")
            for sequence, frame in enumerate(frames, 49901):
                header, data = frame.strip().split("\n")
                event = json.loads(data.removeprefix("data: "))
                if (header != "id: " + event["cursor"] or event["sequence"] != sequence
                        or event["id"] != str(UUID(int=sequence)) or event["taskRunId"] != "r"):
                    raise RuntimeError(f"Invalid replay at {cycle}/{sequence}")
            if any(task is not asyncio.current_task() and not task.done() for task in asyncio.all_tasks()):
                raise RuntimeError(f"Outstanding tasks after replay at {cycle}")
            timings.append((perf_counter() - tick) * 1000)
        print(json.dumps(dict(reconnects=rounds, frames=rounds * 100,
                              elapsedSeconds=round(perf_counter() - start, 3),
                              batchP95ms=round(sorted(timings)[ceil(.95 * rounds) - 1], 3))))
    finally:
        engine.dispose()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--rounds", type=int, default=1000)
    args = parser.parse_args()
    if args.rounds < 1:
        parser.error("positive rounds required")
    asyncio.run(run(args.rounds))
