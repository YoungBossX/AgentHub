"""Compare matched paths. A failed write never replaces a usable candidate."""
from benchmarks.coding_eval import require


def path(rows, mode):
    require(mode in ("single", "relay", "gated"), "Unknown strategy")
    first = rows[0]
    use_second = mode == "relay" or (mode == "gated" and bool(first["missing"]))
    attempts = rows if use_second else rows[:1]
    final = attempts[-1] if attempts[-1]["eligible"] else first
    return dict(passed=final["eligible"] and final["missing"] == [],
                calls=len(attempts), tokens=[r["tokens"] for r in attempts],
                dispatchMs=sum(r["dispatchMs"] for r in attempts),
                validationMs=sum(r["validationMs"] for r in attempts),
                interventions=sum(r["interventions"] for r in attempts),
                output=final["output"] if final["eligible"] else None)


def totals(batch):
    result = {}
    for mode in ("single", "relay", "gated"):
        paths = [path(rows, mode) for rows in batch.values()]
        usage = [t for p in paths for t in p["tokens"]]
        result[mode] = dict(
            tasks=len(paths), passed=sum(p["passed"] for p in paths),
            tokens=sum(t for t in usage if t is not None), unreported=usage.count(None),
            **{k:sum(p[k] for p in paths) for k in ("calls", "dispatchMs", "validationMs", "interventions")})
    return result
