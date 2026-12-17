"""Read-only replay of operator evidence. Never dispatch tasks or run a provider."""
import argparse
from contextlib import closing
import json
from pathlib import Path
import sqlite3

from benchmarks import compound_eval as v5, multilingual_eval as v4
from benchmarks.compound_batch import PREFIX
from benchmarks.compound_trial import assignment, writable
from benchmarks.multilingual_container import isolated
from benchmarks.multilingual_eval import digest, read, require
from benchmarks.recovery_batch import CELLS, verify
from benchmarks.recovery_eval import assess


def replay(base):
    proof, root = base/"fixture", base/"native"
    plan = read(root/"plan.json")
    fixture = read(proof/"plan.json")
    rows = verify(proof, fixture)
    require(fixture["source"] == "fixture" and fixture["cells"] == CELLS
            and rows == read(proof/"verified.json") and plan == dict(fixture, source="native", proof=digest(rows))
            and read(proof/"consumed.json") == digest(plan)
            and read(root/"verified.json") == verify(root, plan), "Invalid provenance")
    cases, blobs = v4.catalog()
    tasks, repos, data, _ = v5.audit()
    report = []
    for name, provider in CELLS:
        folder = root/f"{name}-{provider}"
        result = read(folder/"result.json")
        control = read(proof/folder.name/"start.json")
        require(read(folder/"start.json") == control == {k: result[k] for k in control}, "Wrong input")
        row, = result["attempts"]
        record, = row["records"]
        with closing(sqlite3.connect((folder/"runtime.sqlite3").as_uri()+"?mode=ro", uri=True)) as db:
            profile, = db.execute("select system_prompt from agentprofiledraft").fetchall()
            message, = db.execute("select content_md from message where sender_type='user'").fetchall()
        text = "@clientbot update the demo app business logic. Follow the assigned requirements."
        require(digest(profile[0]) == result["prompt"]
                and message[0] == text + (" Failed checks: "+row["feedback"] if row["feedback"] else ""),
                "Different instructions")
        eligible = (record["state"] == "completed" and record["diff"] and not record["error"]
                    and row["groupComplete"] and row["scope"] and not row["interventions"])
        require(row["eligible"] is bool(eligible) and record["pre"] == control["starter"], "Wrong eligibility")
        checks, diff, fingerprint = [], {}, None
        if eligible:
            patch = read(folder/"patch-1.json")
            require(patch and sorted(PREFIX+k for k in patch) == row["changed"] == record["changes"],
                    "Wrong delivery")
            if name == "p04":
                case = next(c for c in cases if c["id"] == name)
                start = v4.files(case, blobs)
            else:
                case = tasks[name]
                clean = repos[case["repo"]]
                start = assignment(case, clean)
                require(all(writable(k) for k in patch), "Unexpected source")
            require(patch.keys() <= start.keys() and
                    all((folder/"demo"/PREFIX/k).read_bytes() == v.encode() for k, v in patch.items()),
                    "Patch differs from workspace")
            candidate = start | patch
            fingerprint = digest(candidate)
            if name == "p04":
                observed, = isolated([v4.job(case, candidate)], plan["image"])
                checks = v4.grade(case, observed)
            else:
                checks, diff = assess(case, clean, data, candidate)
        passed = len(checks) == (6 if name == "p04" else 64) and all(checks) and not any(diff.values())
        require((checks, diff, fingerprint, passed) ==
                (row["checks"], row["differences"], row["candidate"], row["passed"]), "Replay mismatch")
        report.append(dict(id=name, provider=provider, state=record["state"], error=record["error"],
                           candidate=fingerprint, fixedPassed=sum(checks), fixedRun=len(checks),
                           differences={k: len(v) for k, v in diff.items()}, passed=passed))
    return dict(policy=plan["policy"], plan=digest(plan), deliveries=report)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("root", type=Path)
    print(json.dumps(replay(parser.parse_args().root.resolve()), indent=2))
