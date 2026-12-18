"""No provider, browser, local runtime or workspace required."""
from copy import deepcopy

import pytest

from benchmarks.coding_eval import digest, read
from benchmarks.compound_eval import audit
from benchmarks.compound_trial import assignment
from benchmarks.engineering import ARCHIVE, catalog, prompt
from benchmarks.engineering_results import path, totals
from benchmarks.verify_engineering import apply, changes, verify


def test_new_pairs_reuse_each_fault_once_and_keep_answers_out_of_prompts():
    cases, repos, _ = catalog()
    original, _, _, _ = audit()
    assert sorted(str(f) for c in cases.values() for f in c["faults"]) == sorted(
        str(f) for c in original.values() for f in c["faults"])
    for case in cases.values():
        assert all(case["faults"] != c["faults"] for c in original.values())
        start = assignment(case, repos[case["repo"]])
        for review in (True, False):
            text = prompt(start, review)
            assert case["symptom"] in text and ("独立复核" in text) == review
            assert all(f["clean"] not in text for f in case["faults"])
            assert all(t["hint"] not in text for t in original.values())
            assert not any(k in start["TASK.md"] for k in start if k.startswith("src/"))


def attempt(missing, tokens=10):
    return dict(eligible=missing is not None, missing=missing, dispatchMs=350, validationMs=20,
                interventions=0, tokens=tokens, output="candidate" if missing is not None else "unused")


def test_gate_only_pays_for_eligible_failures_and_counts_reviewer_regressions():
    passed, failed, invalid = attempt([]), attempt([["r01", 1]]), attempt(None, None)
    rows = dict(recovered=[failed, passed], regressed=[passed, failed],
                unchanged=[passed, invalid], stopped=[invalid])
    single, relay, gated = totals(rows).values()
    assert (single["passed"], relay["passed"], gated["passed"]) == (2, 2, 3)
    assert (single["calls"], relay["calls"], gated["calls"]) == (4, 7, 5)
    assert gated["unreported"] == 1 and gated["tokens"] == 40 and relay["unreported"] == 2
    assert relay["tasks"] == 4 and relay["dispatchMs"] == 2450
    assert path(rows["unchanged"], "relay")["output"] == "candidate"
    assert path(rows["stopped"], "gated")["output"] is None


def test_reconstruction_checks_context_and_paths():
    key = "src/index.js"
    old = "one\ntwo\nthree\nfour"
    new = "one\nx\ny\nthree\n"
    edits = {key: changes(old, new)}
    assert apply({key:old}, edits) == {key:new}
    with pytest.raises(ValueError):
        apply({key:"wrong"}, edits)
    with pytest.raises(ValueError):
        apply({"TASK.md":old}, {"TASK.md":edits[key]})


def test_archived_pairing_and_mutations():
    data = read(ARCHIVE/"paired.json")
    assert digest(data) == "50bbbc46da8694ab27d91940dc2c969556162fb6b7729278c3c1ce4ba4853bcb"
    verify(data)
    pair = next(k for k,v in data["rows"].items() if len(v) == 2)
    for field in ("input", "provider", "prompt", "tokens", "output"):
        wrong = deepcopy(data)
        wrong["rows"][pair][1][field] = "tampered"
        with pytest.raises(ValueError):
            verify(wrong)
    data["rows"].pop(pair)
    with pytest.raises(ValueError):
        verify(data)
