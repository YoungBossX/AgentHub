"""Independent read-only checks for the six-task cold-start comparison."""
import argparse
from collections import Counter
import json
from pathlib import Path

from benchmarks.delivery_metrics import compare, summarize
from benchmarks.verify_delivery import check_cell, require, usage


def verify_rows(rows):
    arms = ("single", "serial", "adaptive")
    order = ("012", "210", "120", "021", "201", "102")
    require([(r["case"], r["mode"]) for r in rows] ==
            [(i, arms[int(a)]) for i, digits in enumerate(order, 1) for a in digits], "Unexpected trial order")
    require(len({r["tree"] for r in rows}) == 1 and
            {r["source"] for r in rows} in ({"native"}, {"fixture"}), "Mixed evidence")
    counts = Counter()
    for r in rows:
        arm, case = r["mode"], r["case"]
        execution = ("single", "serial", "parallel")[(case-1)//2] if arm == "adaptive" else arm
        require(r["execution"] == execution, "Unexpected scheduling decision")
        quota = Counter(["codex" if case % 2 else "claude_code"] if execution == "single" else ["codex", "claude_code"])
        actual = Counter(r["providers"])
        require(actual <= quota and r["attempts"] == sum(actual.values()), "Unexpected CLI calls")
        counts.update(actual)
        require(not r["retries"] and not r["interventions"], "Unexpected repair")
        if r["source"] == "fixture":
            require(r["tokens"] is None and all(t is None for t in r["usage"]), "Synthetic usage")
        if r["passed"]:
            require(actual == quota and r["states"] == ["completed"] * r["attempts"]
                    and r["checks"] == "passed" and r["exact"] and r["grouped"]
                    and not r["conflict"] and not r["blocked"], "Invalid pass")
    require(max(counts.values(), default=0) <= 14, "Batch limit exceeded")
    return dict(counts)


def verify(data):
    rows = data["rows"]
    require(verify_rows(rows) == data["launches"], "Launch totals mismatch")
    require(data["groups"] == summarize(rows) and data["comparisons"] ==
            {b: compare(rows, b, "adaptive") for b in ("single", "serial")}, "Summary mismatch")
    require(len(data["receipts"]) == len(rows), "Missing cell")
    for r, cell in zip(rows, data["receipts"]):
        # The per-cell verifier identifies the executed plan, not the comparison arm.
        require((r["case"], r["execution"]) == (cell["case"], cell["mode"]), "Wrong receipt")
        items = cell["receipts"]
        require([item["state"] for item in items] == r["states"] and
                [item["error"] for item in items] == r["errors"], "Run mismatch")
        require(Counter(r["providers"]) <= Counter(item["adapter"] for item in items), "Provider mismatch")
        totals = [usage(item["adapter"], dict(item, status="reported")) if item["tokenTotal"] is not None else None
                  for item in items]
        require(totals == r["usage"] and cell["knownTokens"] == sum(v for v in totals if v is not None)
                and cell["reportedCalls"] == sum(v is not None for v in totals), "Usage mismatch")
        complete = totals and None not in totals and len(totals) == r["attempts"]
        require(r["tokens"] == (sum(totals) if complete else None), "Cell total mismatch")
    return {k: data[k] for k in ("groups", "comparisons", "launches")}


def audit(path):
    def log(name):
        return [json.loads(line) for line in (path / name).read_text(encoding="utf8").splitlines()]

    data = json.loads((path / "comparison.json" if path.is_dir() else path).read_text(encoding="utf8"))
    result = verify(data)
    if path.is_dir():
        rows = log("comparison.ndjson")
        require(rows == data["rows"], "Row log mismatch")
        launches, counts = [], Counter()
        for r, receipt in zip(rows, data["receipts"]):
            require(check_cell(path, r, execution=r["execution"]) == receipt, "Raw DB mismatch")
            for provider in r["providers"]:
                counts[provider] += 1
                launches.append([f"{r['case']}-{r['mode']}", provider, counts[provider]])
        require(launches == log("launches.ndjson"), "Launch ledger mismatch")
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("path", type=Path)
    print(json.dumps(audit(parser.parse_args().path), indent=2))
