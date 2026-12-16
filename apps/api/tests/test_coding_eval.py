"""Fast controls. Neither native providers nor a browser are started here."""
from copy import deepcopy

import pytest

from benchmarks.coding_eval import catalog, validate, matrix, summarize, success, PROVIDERS


def test_frozen_catalog_and_counterbalanced_order():
    cases, digest = catalog()
    assert len(digest) == 64
    assert len(cases) == 12 and sum(len(c["tests"]) for c in cases) == 72
    order = matrix(cases)
    assert len(set(order)) == 24
    assert [p for _, p in order[::2]] == list(PROVIDERS) * 6
    for key in ("id", "prompt"):
        bad = deepcopy(cases)
        bad[1][key] = bad[0][key]
        with pytest.raises(ValueError):
            validate(bad)
    bad = deepcopy(cases)
    bad[0]["tests"][1] = bad[0]["tests"][0]
    with pytest.raises(ValueError):
        validate(bad)


def sample():
    return dict(id=catalog()[0][0]["id"], provider="codex", source="native", calls=1,
                state="completed", scope=True, checks=[True]*6, build=True, interventions=0,
                tokens=100, elapsedMs=400, error=None, diff=True)


def test_missing_failed_and_unmetered_cells_stay_visible():
    a = sample()
    for change in (dict(calls=0), dict(state="failed"), dict(scope=False), dict(diff=False),
                   dict(checks=[True]*5), dict(checks=[True]*5+[False]), dict(build=False),
                   dict(interventions=1), dict(error="bad")):
        assert not success(dict(a, **change))
    b = dict(a, id=catalog()[0][1]["id"], state="failed", tokens=25)
    group = summarize([a, b], "native")["codex"]
    assert group["firstPass"] == 1 and group["assigned"] == 12 and group["missing"] == 10
    assert group["tokensPerSuccess"] == 125
    assert summarize([a, dict(b, tokens=None)], "native")["codex"]["tokensPerSuccess"] is None
    for invalid in ([a, a], [dict(a, source="fixture")], [dict(a, id="unknown")], [dict(a, calls=2)]):
        with pytest.raises(ValueError):
            summarize(invalid, "native")
    assert summarize([dict(a, source="fixture", tokens=None)], "fixture")["codex"]["tokensPerSuccess"] is None


def test_paired_audit_rejects_usage_drift_wrong_tree_and_false_pass():
    from benchmarks.verify_coding import verify, markdown
    from benchmarks.coding_eval import VERSION

    cases, key = catalog()
    rows = []
    for cid, provider in matrix(cases):
        receipt = dict(inputTokens=90, outputTokens=10, cacheReadInputTokens=0,
                       cacheCreationInputTokens=0, tokenTotal=100, status="reported")
        check = dict(build=True, checks=[[True]*6], blocked=False, stages=["passed"]*3,
                     browser="fixture-version", sourceDigest="a"*64, policyDigest="c"*64)
        rows.append(dict(sample(), id=cid, provider=provider, tree="a"*40, usage=receipt,
                         validation=check, validationMs=10))
    batch = dict(version=VERSION, digest=key, policy="b"*64, rows=rows, summary=summarize(rows, "native"))
    assert verify(batch)["bothPassed"] == 12
    assert "12/12" in markdown(batch)
    failed = deepcopy(batch)
    failed["rows"][0]["checks"][0] = False
    failed["rows"][0]["validation"]["checks"][0][0] = False
    failed["rows"][0]["tokens"] = None
    failed["rows"][0]["usage"] = {"status":"unavailable"}
    failed["summary"] = summarize(failed["rows"], "native")
    assert verify(failed)["bothPassed"] == 11
    report = markdown(failed)
    assert "11/12" in report and "未知" in report and "5/6" in report
    for change in ({"tokens": 99}, {"tree": "f"*40}, {"checks": [True,False]*3},
                   {"source":"fixture"}, {"calls":0}, {"diff":False}, {"elapsedMs":-1}):
        bad = deepcopy(batch)
        bad["rows"][0].update(change)
        with pytest.raises(ValueError):
            verify(bad)
    with pytest.raises(ValueError):
        verify(dict(batch,rows=rows[:-1]))
    with pytest.raises(ValueError):
        verify(dict(batch,rows=rows[::-1]))


def test_qualification_cannot_credit_an_unchanged_starter():
    from benchmarks.verify_coding import verify_qualification

    batch = dict(digest="x", policy="y", rows=[])
    sample_check = dict(build=True, blocked=False, stages=["passed"] * 3)
    proof = dict(digest="x", policy="y", starter=dict(sample_check, checks=[[False]*6 for _ in range(12)]),
                 reference=dict(sample_check, checks=[[True]*6 for _ in range(12)]),
                 smoke=[dict(sample(), provider=p, tokens=None, source="fixture") for p in PROVIDERS])
    verify_qualification(proof, batch)
    proof["starter"]["checks"][0] = [True]*6
    with pytest.raises(ValueError):
        verify_qualification(proof, batch)
