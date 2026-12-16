"""Offline integrity checks for paired measurements. No model or Docker processes."""
from copy import deepcopy
from collections import Counter

import pytest

from benchmarks.multilingual_batch import schedule
from benchmarks.verify_multilingual import (ARCHIVE, PROVIDERS, catalog, markdown, metrics, read, summarize,
                                            verify, verify_row)

PAIRED = ARCHIVE/"paired"


def test_pair_assignments_are_counterbalanced():
    cases, _ = catalog()
    plan = schedule(cases, "native")
    assert len({tuple(item) for item in plan}) == len(plan) == 60
    assert Counter(p for _, p in plan) == dict.fromkeys(PROVIDERS, 30)
    assert Counter(p for _, p in plan[::2]) == dict.fromkeys(PROVIDERS, 15)
    for case in cases:
        assert {p for name, p in plan if name == case["id"]} == set(PROVIDERS)


def test_fixture_verifies_exact_conditional_turns_and_continuity():
    proof = read(PAIRED/"fixture.json")
    cases, _ = verify(proof)
    assert [len(row["attempts"]) for row in proof["rows"]] == [1, 1, 3, 1]
    assert metrics(proof["rows"][:1], cases)["recoveryRate"] is None
    assert metrics(proof["rows"], cases)["tokens"] is None
    for change in (
        lambda r: r["attempts"].pop(),
        lambda r: r["attempts"].append(r["attempts"][-1]),
        lambda r: r["attempts"][0].update(checks=[True]*6),
        lambda r: r["attempts"][1].update(feedback="unexpected"),
        lambda r: r["attempts"][1]["records"][0].update(pre="0"*64),
        lambda r: r["attempts"][2].update(checks=[True]*5),
        lambda r: r["attempts"][2].update(candidate="0"*64),
        lambda r: r["attempts"][0].update(interventions=1),
        lambda r: r["attempts"][0].update(changed=["other"]),
        lambda r: r.update(source="native"),
    ):
        altered = deepcopy(proof)
        change(altered["rows"][2])
        with pytest.raises(ValueError):
            verify(altered)


def test_exit_failure_cannot_trigger_repair_or_disappear_from_denominator():
    proof = read(PAIRED/"fixture.json")
    cases, _ = verify(proof)
    row = deepcopy(proof["rows"][0])
    a = row["attempts"][0]
    row.update(final=False, first=False)
    a["records"][0].update(error="CLI_EXIT", state="failed")
    a.update(passed=False, checks=[], candidate=None, eligible=False)
    controls = read(ARCHIVE/"controls.json")
    case, checks = cases["p01"], controls["rows"][0]["before"]
    row["source"] = a["records"][0]["source"] = "native"
    verify_row(row, case, "codex", checks, "native", Counter())
    totals = metrics([row], cases)
    assert totals["assigned"] == 1 and totals["firstGraded"] == totals["final"] == 0
    assert totals["repairs"] == 0
    with pytest.raises(ValueError):
        verify_row(row, case, "codex", checks, "native", Counter(codex=90))
    row["attempts"].append(deepcopy(a))
    with pytest.raises(ValueError):
        verify_row(row, case, "codex", checks, "native", Counter())


def test_native_pairing_and_offline_summary():
    proof = read(PAIRED/"fixture.json")
    batch = read(PAIRED/"native.json")
    cases, _ = verify(proof, batch)
    stats = summarize(batch, cases)
    assert stats == read(PAIRED/"summary.json")
    assert chr(10).join(markdown(batch, cases, stats)) + chr(10) == (PAIRED/"results.md").read_text(encoding="utf8")
    assert stats["total"]["assigned"] == 60
    assert len(stats["exceptions"]) + stats["total"]["first"] == 60
    for stage in ("first", "final"):
        pairs = stats[stage+"Pairs"]
        assert sum(pairs.values()) == 30
        for cli in PROVIDERS:
            assert stats[cli][stage] == pairs["both"] + pairs[cli]
            assert stats[cli]["assigned"] == 30 <= stats[cli]["launches"] <= 90


def test_tampered_native_receipts_fail_closed():
    proof = read(PAIRED/"fixture.json")
    batch = read(PAIRED/"native.json")
    for change in (
        lambda data: data["rows"].pop(),
        lambda data: data["rows"].reverse(),
        lambda data: data.update(qualification="0"*64),
        lambda data: data["rows"][0].update(tree="0"*40),
        lambda data: data["rows"][0].update(prompt="0"*64),
        lambda data: data["rows"][1].update(starter="0"*64),
        lambda data: data["rows"][0]["attempts"][0]["records"][0].update(tokens=-1),
    ):
        altered = deepcopy(batch)
        change(altered)
        with pytest.raises(ValueError):
            verify(proof, altered)
