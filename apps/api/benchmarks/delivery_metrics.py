"""Score first attempts without converting missing evidence into zeroes."""
from statistics import median


def token_total(receipts, attempts):
    if not attempts or len(receipts) != attempts or any(
            not r or r.get("status") != "reported" or type(r.get("tokenTotal")) is not int
            or r["tokenTotal"] < 0 for r in receipts):
        return None
    return sum(r["tokenTotal"] for r in receipts)


def _index(rows):
    result = {(r["case"], r["mode"]): r for r in rows}
    if len(result) != len(rows) or len({r["source"] for r in rows}) > 1:
        raise ValueError("Repeated cell or mixed evidence")
    return result


def compare(rows, baseline, candidate):
    lookup = _index(rows)
    pairs = []
    for (case, mode), left in lookup.items():
        right = lookup.get((case, candidate))
        if mode == baseline and right and left["passed"] and right["passed"]:
            pairs.append((left["elapsedMs"], right["elapsedMs"]))
    before = sum(a for a, _ in pairs)
    return {"successfulPairs": len(pairs),
            "elapsedReductionPct": round(100 * (1 - sum(b for _, b in pairs) / before), 2) if before else None}


def summarize(rows):
    _index(rows)
    out = {}
    for mode in sorted({r["mode"] for r in rows}):
        batch = [r for r in rows if r["mode"] == mode]
        passing = [r for r in batch if r["passed"]]
        complete = [r["tokens"] for r in batch if r["tokens"] is not None]
        recoveries = [r for r in batch if r["retries"]]
        out[mode] = dict(total=len(batch), firstPass=sum(not r["retries"] for r in passing),
                         finalPass=len(passing), blocked=sum(r["blocked"] for r in batch),
                         medianPassedMs=median(r["elapsedMs"] for r in passing) if passing else None,
                         attempts=sum(r["attempts"] for r in batch), usageComplete=len(complete),
                         tokensPerPass=round(sum(complete) / len(passing), 1)
                         if len(complete) == len(batch) and passing else None,
                         conflicts=sum(r["conflict"] for r in batch),
                         interventions=sum(r["interventions"] for r in batch),
                         recoveryRate=sum(r["recovered"] for r in recoveries) / len(recoveries)
                         if recoveries else None)
    return out
