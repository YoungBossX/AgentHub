"""Rebuild the public receipts from local run records or replay them offline."""
import argparse
from contextlib import closing
from difflib import SequenceMatcher
import json
from pathlib import Path
import sqlite3

from benchmarks.coding_eval import digest, read, require
from benchmarks.compound_batch import PREFIX
from benchmarks.compound_eval import measure
from benchmarks.recovery_eval import differences
from benchmarks.compound_trial import assignment, writable
from benchmarks.engineering import ARCHIVE, catalog, observations, policy, prompt, qualify
from benchmarks.engineering_results import totals
from benchmarks.multilingual_eval import write
from benchmarks.verify_delivery import usage


def changes(old, new):
    a, b = old.splitlines(True), new.splitlines(True)
    return [[i, a[i:j], b[k:l]] for tag, i, j, k, l in SequenceMatcher(None, a, b, autojunk=False).get_opcodes()
            if tag != "equal"]


def apply(base, edits):
    result = base.copy()
    for key, hunks in edits.items():
        require(key in base and writable(key) and hunks, "Invalid patch path")
        lines = base[key].splitlines(True)
        for i, before, after in reversed(hunks):
            require(0 <= i <= len(lines) and lines[i:i+len(before)] == before, "Wrong preimage")
            lines[i:i+len(before)] = after
        result[key] = "".join(lines)
        require(changes(base[key], result[key]) == hunks, "Malformed patch")
    return result


def diagnostics(data):
    """Additional offline probes. Never participate in grading or handoff."""
    cases, repos, _ = catalog()
    samples = {}
    for name in ("e02", "e07", "e10"):
        case = cases[name]
        clean = repos[case["repo"]]
        tree = assignment(case, clean)
        candidates = []
        for row in data["rows"][name]:
            if row["eligible"]:
                tree = apply(tree, row["edits"])
                candidates.append(tree)
        if name == "e02":
            versions = [assignment(case, clean), *candidates, clean]
            samples[name] = [[v["r02"][0][1], v["r03"][6][1]] for v in measure("array", versions)]
        else:
            samples[name] = [differences("r"+name[1:], clean, b) for b in candidates]
    return samples


def check_run(folder, row, record):
    uri = (folder/"runtime.sqlite3").resolve().as_uri()+"?mode=ro"
    with closing(sqlite3.connect(uri, uri=True)) as db:
        run, = db.execute("SELECT state, error_code, metrics_json FROM taskrun").fetchall()
    state, error, raw = run
    meta = json.loads(raw)
    actual = meta.get("providerUsage") or {}
    require((state, error) == (row["state"], row["error"]) and meta["adapterType"] == row["provider"]
            and not meta.get("retryOfRunId") and {k: actual.get(k) for k in record["usage"]} == record["usage"],
            "TaskRun mismatch")
    if error == "TASK_RUN_NO_CHANGES":
        require(not record["changes"] and record["pre"] == record["post"], "Unexpected write")


def export(root):
    cases, repos, _ = catalog()
    data = read(root/"batch.json")
    require(data["source"] == "native" and data["policy"] == policy()
            and read(root/"plan.json") == {k:v for k,v in data.items() if k != "rows"}, "Incorrect batch")
    launches = set()
    for name, rows in data["rows"].items():
        case = cases[name]
        base = assignment(case, repos[case["repo"]])
        require(read(root/name/"result.json") == rows, "Result mismatch")
        for n, row in enumerate(rows, 1):
            folder = root/name/str(n)
            launch = folder/"launch-1-frontend.json"
            launches.add(launch)
            receipt = read(folder/"delivery-1.json")
            record, = receipt["records"]
            check_run(folder, row, record)
            require(read(folder/"stage.json") == row and record["source"] == "native"
                    and record["provider"] == record["adapter"] == row["provider"]
                    and {k:record[k] for k in read(launch)} == read(launch)
                    and not receipt["feedback"] and record["number"] == 1
                    and all(row[k] == receipt[k] for k in ("dispatchMs","interventions","eligible"))
                    and all(row[k] == record[k] for k in ("tokens","error","state")), "Receipt mismatch")
            patch = read(folder/"patch.json")
            for k, v in patch.items():
                require(writable(k) and k in base and (folder/"demo"/PREFIX/k).read_bytes() == v.encode(),
                        "Local patch drift")
            require(not patch or record["diff"] and record["changes"] == sorted(PREFIX+k for k in patch),
                    "Unmatched changes")
            row["usage"] = record["usage"]
            row["edits"] = {k:changes(base[k], v) for k,v in patch.items()}
            base = base | patch
    require(set(root.glob("*/*/launch-*.json")) == launches, "Extra launch")
    data["totals"] = totals(data["rows"])
    data["supplement"] = diagnostics(data)
    return data


def verify(data, replay=False):
    cases, repos, refs = catalog()
    cal = data["calibration"]
    require(data["source"] == "native" and data["policy"] == cal["policy"] == policy()
            and cal["cases"] == digest(cases) and data["rows"].keys() == cases.keys() == cal["controls"].keys(),
            "Batch drift")
    if replay:
        require(qualify() == cal, "Calibration drift")
        require(diagnostics(data) == data["supplement"], "Supplement drift")
    jobs = {repo:[] for repo in repos}
    for name, case in cases.items():
        rows = data["rows"][name]
        repo = case["repo"]
        base = assignment(case, repos[repo])
        require(rows and len(rows) == 1 + int(rows[0]["eligible"]), "Missing or repeated trial")
        for i, row in enumerate(rows):
            require(row["provider"] == case["order"][i] and row["input"] == digest(base)
                    and row["prompt"] == digest(prompt(base, i == 1))
                    and row["tokens"] == usage(row["provider"], row["usage"])
                    and all(type(row[k]) is int and row[k] >= 0 for k in ("dispatchMs","validationMs","interventions")),
                    "Crossover drift")
            base = apply(base, row["edits"])
            require(row["output"] == digest(base) and row["files"] == sorted(row["edits"])
                    and row["eligible"] is bool(row["files"]), "Invalid candidate")
            if row["eligible"]:
                missing = row["missing"]
                require(row["state"] == "completed" and not row["error"] and not row["interventions"]
                        and type(missing) is list and all(k in refs[repo] and 0 <= j < 16 for k,j in missing),
                        "Bad grade")
                jobs[repo].append((base, missing))
            else:
                require(row["missing"] is None, "Graded invalid output")
    require(data["totals"] == totals(data["rows"]), "Incorrect totals")
    if replay:
        for repo, pairs in jobs.items():
            if pairs:
                require(observations(refs[repo], [b for b,_ in pairs], repo) == [v for _,v in pairs],
                        "Score drift")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--export", type=Path)
    parser.add_argument("--replay", action="store_true")
    args = parser.parse_args()
    dest = ARCHIVE/"paired.json"
    data = export(args.export) if args.export else read(dest)
    verify(data, args.replay)
    if args.export:
        write(dest, data)
    print(data["totals"])
