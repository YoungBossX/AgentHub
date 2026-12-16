"""Rebuild and rescore the final local deliveries without starting either CLI."""
from concurrent.futures import ThreadPoolExecutor
import os
from pathlib import Path

from benchmarks.history_eval import catalog, digest, read, require
from benchmarks.verify_history import audit
from history_controls import assess, grader_policy, write


def test_replay(tmp_path_factory):
    base, controls, proof = (Path(os.environ["AGENTHUB_HISTORY_"+k]).resolve()
                             for k in ("BATCH", "CONTROLS", "QUALIFIED"))
    require((base/"plan.json").is_file() and read(controls)["policy"] == grader_policy(),
            "Replaying requires a local batch and matching grading policy")
    summary, batch = audit(base, controls, proof)
    require(batch and batch["source"] == "native", "Missing real deliveries")
    cases = {c["id"]: c for c in catalog()[0]}

    def replay(cell):
        pos, row = cell
        attempt = row["attempts"][-1]
        require(attempt["eligible"], "Cannot replay out-of-scope or incomplete delivery")
        root = base/f'{pos:02}-{row["id"]}'/"demo"
        observed = assess(root, cases[row["id"]])
        require(observed == {k: attempt[k] for k in observed}, "Replayed behavior differs")
        return dict(id=row["id"], provider=row["provider"], turn=attempt["turn"],
                    candidate=observed["candidate"], grade=digest(observed))

    with ThreadPoolExecutor(max_workers=2) as pool:
        rows = list(pool.map(replay, enumerate(batch["rows"], 1)))
    require((summary, batch) == audit(base, controls, proof), "Batch changed during replay")
    output = tmp_path_factory.getbasetemp().parent
    write(output/"replay.json", dict(batch=digest(batch), rows=rows))
    print("REPLAY", output, len(rows), flush=True)
