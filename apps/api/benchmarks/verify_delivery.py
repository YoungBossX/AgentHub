"""Read-only audit for a completed, trusted AgentHub comparison directory."""
from collections import Counter
from contextlib import closing
from pathlib import Path
import argparse
import json
import sqlite3

from benchmarks.delivery_metrics import compare, summarize

MODES = ("single", "serial", "parallel", "dynamic")
COMPARISONS = ("serial-parallel", "single-parallel", "serial-dynamic")


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def matrix(rows, *, fixture=False):
    count = len(rows) // 4
    allowed_counts = (4,) if fixture else (2, 4)
    require(count in allowed_counts and len(rows) == 4 * count, "Incomplete matrix")
    require({(r["case"], r["mode"]) for r in rows} ==
            {(i, m) for i in range(1, count + 1) for m in MODES}, "Unexpected case or mode")
    expected_source = "fixture" if fixture else "native"
    require(len({r["tree"] for r in rows}) == 1 and all(r["source"] == expected_source for r in rows),
            "Mixed sources or initial trees")
    return count


def usage(provider, receipt):
    if not receipt or receipt.get("status") != "reported":
        return None
    require(provider in ("codex", "claude_code"), "Unexpected adapter")
    keys = ["inputTokens", "outputTokens"]
    if provider == "claude_code":
        keys += ["cacheReadInputTokens", "cacheCreationInputTokens"]
    require(all(type(receipt[k]) is int and receipt[k] >= 0 for k in keys), "Invalid usage")
    total = sum(receipt[k] for k in keys)
    require(total == receipt["tokenTotal"], "Token arithmetic mismatch")
    return total


def continuations(records):
    seen = {}
    resumes = repairs = 0
    for rid, task, state, error, metrics in records:
        previous = metrics.get("retryOfRunId")
        if previous:
            require(previous in seen and seen[previous][0] == task, "Unknown previous run")
            if seen[previous][1:] == ("interrupted", "WORKER_WAITING"):
                resumes += 1
            else:
                repairs += 1
        seen[rid] = task, state, error
    return resumes, repairs


def check_cell(directory, row, *, execution=None):
    case, mode = row["case"], execution or row["mode"]
    label = f"{case}-{row['mode']}"
    path = directory / "comparison-databases" / label / "runtime.sqlite3"
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        require(db.execute("pragma quick_check").fetchone() == ("ok",), label + " invalid database")
        records = db.execute("select state,error_code,metrics_json,id,task_id from taskrun order by created_at").fetchall()
        messages = db.execute("select count(*) from message where sender_type='user'").fetchone()[0]
        conflicts = db.execute("select count(*) from artifact where artifact_type='conflict'").fetchone()[0]
        approvals = db.execute("select count(*) from taskrunevent where event_type='approval.requested'").fetchone()[0]
        paths = db.execute("select worktree_path from session").fetchall()
        require(len(paths) == 1 and Path(paths[0][0]).resolve() == (directory / ("demo-" + label)).resolve(),
                label + " mismatched repository")
    require(row["conflict"] == bool(conflicts) and messages - 1 == row["interventions"], label + " manual action")
    require([r[0] for r in records] == row["states"] and [r[1] for r in records] == row["errors"],
            label + " status mismatch")
    metrics = [json.loads(r[2]) for r in records]
    resumes, repairs = continuations([(r[3], r[4], r[0], r[1], m) for r, m in zip(records, metrics)])
    require(repairs == row["retries"], label + " unexpected retry")
    if row["passed"]:
        require(resumes == int(mode == "dynamic"), label + " missing or unexpected consultation")
    values = [usage(m["adapterType"], m.get("providerUsage")) for m in metrics]
    require(values == row["usage"], label + " incomplete receipts")
    total = sum(values) if values and None not in values and len(values) == row["attempts"] else None
    require(total == row["tokens"], label + " unexpected cell total")
    lead = "codex" if case % 2 else "claude_code"
    quota = Counter([lead] if mode == "single" else ["codex", "claude_code"] * (2 if mode == "dynamic" else 1))
    require(Counter(row["providers"]) <= quota and row["attempts"] == len(row["providers"]), label + " over budget")
    require(Counter(row["providers"]) <= Counter(m["adapterType"] for m in metrics), label + " adapter mismatch")
    require(row["dispatchMs"] <= row["elapsedMs"] and len(row["intervalsMs"]) == row["attempts"],
            label + " inconsistent timing")
    if row["passed"]:
        require(row["exact"] and row["grouped"] and row["checks"] == "passed" and not row["blocked"]
                and not conflicts and Counter(row["providers"]) == quota, label + " invalid pass")
    overlap = None
    intervals = row["intervalsMs"]
    if len(intervals) == 2 and all(t[1] is not None for t in intervals):
        overlap = max(0, min(t[1] for t in intervals) - max(t[0] for t in intervals))
    return {"case": case, "mode": mode, "approvalRequests": approvals, "runnerOverlapMs": overlap,
            "dialogueResumes": resumes, "failureRetries": repairs,
            "receipts": [{"adapter": m["adapterType"], "state": record[0], "error": record[1],
                          **{k: (m.get("providerUsage") or {}).get(k) for k in
                             ("inputTokens", "outputTokens", "cacheReadInputTokens",
                              "cacheCreationInputTokens", "tokenTotal")}}
                         for m, record in zip(metrics, records)],
            "reportedCalls": sum(v is not None for v in values), "knownTokens": sum(v for v in values if v is not None)}


def audit(directory, *, fixture=False):
    raw = json.loads((directory / "comparison.json").read_text(encoding="utf8"))
    rows = [json.loads(line) for line in (directory / "comparison.ndjson").read_text(encoding="utf8").splitlines()]
    count = matrix(rows, fixture=fixture)
    require(raw["rows"] == rows and raw["groups"] == summarize(rows), "Inconsistent summary")
    if fixture:
        require(set(raw["comparisons"]) == set(COMPARISONS), "Incomplete fixture comparisons")
    for pair, result in raw["comparisons"].items():
        require(result == compare(rows, *pair.split("-")), "Mismatched pair")
    cells = [check_cell(directory, row) for row in rows]
    calls = Counter(p for row in rows for p in row["providers"])
    require(all(n <= count * 9 // 2 for n in calls.values()), "Over budget")
    for row, cell in zip(rows, cells):
        # Runner start order can differ from database creation order for parallel workers.
        cell["launches"] = [dict(adapter=p, startMs=t[0], endMs=t[1])
                            for p, t in zip(row["providers"], row["intervalsMs"])]
        cell.update({k: row[k] for k in ("elapsedMs", "dispatchMs", "passed", "checks", "exact", "grouped",
                                         "conflict", "interventions", "tokens")})
    return {"source": rows[0]["source"], "initialTree": rows[0]["tree"], "calls": calls,
            "reportedCalls": sum(c["reportedCalls"] for c in cells), "knownTokens": sum(c["knownTokens"] for c in cells),
            "groups": raw["groups"], "comparisons": raw["comparisons"], "cells": cells}


def verify_snapshot(data):
    """Recompute aggregate numbers for the complete, sanitized 16-cell report."""
    rows = []
    counts = Counter()
    for cell in data["cells"]:
        receipts = cell["receipts"]
        calls = Counter(item["adapter"] for item in cell["launches"])
        counts.update(calls)
        require(calls == Counter(r["adapter"] for r in receipts), "Missing receipt")
        values = [usage(r["adapter"], dict(r, status="reported")) for r in receipts]
        require(sum(values) == cell["tokens"] == cell["knownTokens"] and
                len(receipts) == cell["reportedCalls"], "Cell usage mismatch")
        require(cell["checks"] == "passed" and cell["exact"] and cell["grouped"] and cell["passed"]
                and not cell["conflict"] and not cell["failureRetries"], "Incomplete result")
        resumed = cell["mode"] == "dynamic"
        require(cell["dialogueResumes"] == int(resumed) and
                [r["state"] for r in receipts] == (["interrupted"] + ["completed"] * 3 if resumed
                                                   else ["completed"] * len(receipts)), "Turn mismatch")
        rows.append(dict(cell, tree=data["initialTree"], source=data["source"], blocked=False,
                         recovered=False, retries=cell["failureRetries"], attempts=len(receipts)))
    require(matrix(rows) == 4 and counts == data["calls"] == {"codex": 18, "claude_code": 18},
            "Unexpected number of calls")
    require(sum(counts.values()) == data["reportedCalls"] and
            sum(c["tokens"] for c in rows) == data["knownTokens"], "Total usage mismatch")
    require(summarize(rows) == data["groups"], "Summary mismatch")
    for key in COMPARISONS:
        require(compare(rows, *key.split("-")) == data["comparisons"][key], "Comparison mismatch")
    return {key: data[key] for key in ("reportedCalls", "knownTokens", "groups", "comparisons")}


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("path", type=Path)
    parser.add_argument("--snapshot", action="store_true")
    args = parser.parse_args()
    result = verify_snapshot(json.loads(args.path.read_text(encoding="utf8"))) if args.snapshot else audit(args.path)
    print(json.dumps(result, indent=2))
