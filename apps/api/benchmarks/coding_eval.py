"""Frozen, paired first-attempt evaluation. Does not start providers."""
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path
from statistics import median

API = Path(__file__).resolve().parents[1]
BASE = API / "evals/coding-v1"
PROVIDERS = ("codex", "claude_code")
TARGET = "apps/demo/src/rules.ts"
VERSION = "coding-v1"


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def digest(value):
    return sha256(json.dumps(value, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def read(path):
    return json.loads(path.read_text(encoding="utf8"))


def validate(cases):
    require(Counter(c["level"] for c in cases) == {"basic": 4, "intermediate": 4, "advanced": 4}, "Wrong strata")
    for field in ("id", "prompt"):
        require(len({c[field].strip().casefold() for c in cases}) == 12, "Duplicate " + field)
    for c in cases:
        require(c["starter"] != c["reference"] and c["signature"].startswith("export function solve("), "Invalid task")
        require(len(c["tests"]) == 6 and len({digest(x) for x, _ in c["tests"]}) == 6, "Bad test vectors")


def matrix(cases):
    return [(c["id"], p) for i, c in enumerate(cases) for p in (PROVIDERS if i%2 == 0 else PROVIDERS[::-1])]


def catalog():
    cases = read(BASE / "cases.json")
    validate(cases)
    key = digest([cases, matrix(cases)])
    require(read(BASE / "manifest.json") == dict(version=VERSION, tasks=12, vectors=72, sha256=key), "Catalog drift")
    return cases, key


def success(row):
    return (row["state"] == "completed" and row["calls"] == 1 and row["error"] is None
            and row["build"] is True and row["diff"] is True and row["scope"] is True
            and row["interventions"] == 0 and len(row["checks"]) == 6 and all(v is True for v in row["checks"]))


def summarize(rows, source):
    cases, _ = catalog()
    keys = {(r["id"], r["provider"]) for r in rows}
    require(source in {"fixture","native"} and len(keys)==len(rows) and keys <= set(matrix(cases)), "Unknown or duplicate cell")
    for r in rows:
        require(r["source"] == source and r["calls"] in (0,1), "Mixed sources or excess attempts")
        require(r["tokens"] is None or (source=="native" and r["calls"] == 1 and type(r["tokens"]) is int
                and r["tokens"] >= 0), "Invalid token evidence")
    summary = {}
    for p in PROVIDERS:
        group = [r for r in rows if r["provider"] == p]
        launched = [r for r in group if r["calls"]]
        metered = [r["tokens"] for r in launched if r["tokens"] is not None]
        passed = [r for r in group if success(r)]
        complete = bool(launched and len(metered)==len(launched))
        summary[p] = dict(assigned=len(cases), recorded=len(group), missing=len(cases)-len(group),
                          launches=len(launched), firstPass=len(passed), interventions=sum(r["interventions"] for r in group),
                          metered=len(metered), tokens=sum(metered) if complete else None,
                          tokensPerSuccess=round(sum(metered)/len(passed),2) if complete and passed else None,
                          medianElapsedMs=median(r["elapsedMs"] for r in launched) if launched else None)
    return summary
