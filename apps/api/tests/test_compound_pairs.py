"""Offline integrity checks only. Never invoke a CLI or the browser."""
from collections import Counter
from copy import deepcopy

import pytest

from benchmarks.compound_batch import PROVIDERS, instruction, schedule
from benchmarks.compound_trial import assignment, read
from benchmarks.verify_compound import PAIRED, check_archive, metrics, summarize, verify, verify_row


def test_pairing_is_balanced_and_prompts_are_blind():
    tasks, repos, _ = verify(read(PAIRED/"fixture.json"))
    plan = schedule(tasks, "native")
    assert len(plan) == len({tuple(item) for item in plan}) == 24
    assert Counter(p for _, p in plan[::2]) == dict.fromkeys(PROVIDERS, 6)
    for key, c in tasks.items():
        assert {p for name, p in plan if name == key} == set(PROVIDERS)
        msg = instruction(assignment(c, repos[c["repo"]]))
        assert c["symptom"] in msg and c["hint"] not in msg
        body, index = msg.split("src 目录模块索引（未标注故障位置）\n")
        assert index.split("、") == sorted(p[4:] for p in repos[c["repo"]] if p.startswith("src/"))
        assert all(f["broken"] not in body and f["clean"] not in body for f in c["faults"])


def test_rehearsal_distinguishes_faults_from_new_regressions():
    fixture = read(PAIRED/"fixture.json")
    verify(fixture)
    turns = fixture["rows"][1]["attempts"]
    assert [(a["grade"]["unresolved"],a["grade"]["regressions"]) for a in turns] == [(6,0),(0,1),(0,0)]
    assert metrics(fixture["rows"])["recoveryRate"] == 1
    assert metrics(fixture["rows"][:1])["recoveryRate"] is None
    assert metrics(fixture["rows"])["tokens"] is None
    for change in (
        lambda seq: seq[1].update(feedback="unexpected"),
        lambda seq: seq[0]["grade"].update(unresolved=0),
        lambda seq: seq[1]["grade"].update(regressions=0),
        lambda seq: seq[2]["grade"].update(previous="0"*64),
        lambda seq: seq[0]["grade"]["checks"]["r05"].pop(),
        lambda seq: seq[2]["records"][0].update(pre="0"*64),
        lambda seq: seq[1].update(interventions=1),
        lambda seq: seq[0].update(issue="ungraded"),
        lambda seq: seq[0]["grade"].update(feedback=None),
    ):
        altered = deepcopy(fixture)
        change(altered["rows"][1]["attempts"])
        with pytest.raises(ValueError):
            verify(altered)


def test_ungraded_counts_as_assigned_and_cannot_trigger_repair():
    fixture = read(PAIRED/"fixture.json")
    tasks, repos, data = verify(fixture)
    row = deepcopy(fixture["rows"][0])
    c = tasks[row["id"]]
    args = (fixture["cells"][0], "native", c, assignment(c, repos[c["repo"]]),
            data["controls"][c["id"]]["start"])
    a = row["attempts"][0]
    row.update(first=False,final=False,source="native")
    a["records"][0]["source"] = "native"
    a.update(passed=False,grade=None,issue="ungraded")
    verify_row(row,*args,Counter())
    assert metrics([row])["assigned"] == 1
    assert metrics([row])["initial"]["regressionRate"] is None
    a.update(issue=None,eligible=False)
    a["records"][0].update(state="failed",error="TASK_RUN_EMPTY_DIFF")
    verify_row(row,*args,Counter())
    with pytest.raises(ValueError):
        verify_row(row,*args,Counter(codex=36))
    row["attempts"].append(deepcopy(a))
    with pytest.raises(ValueError):
        verify_row(row,*args,Counter())


def test_native_archive_can_be_recomputed():
    fixture = read(PAIRED/"fixture.json")
    batch = read(PAIRED/"native.json")
    tasks, repos, _ = verify(fixture,batch)
    stats = summarize(batch,tasks,repos)
    check_archive(batch,tasks,stats)
    assert stats["total"]["assigned"] == 24
    for stage in ("first","final"):
        pairs = stats[stage+"Pairs"]
        assert sum(pairs.values()) == 12
        for p in PROVIDERS:
            assert stats[p][stage] == pairs["both"] + pairs[p]
            assert stats[p]["assigned"] == 12 <= stats[p]["launches"] <= 36


def test_native_archive_rejects_tampering():
    fixture = read(PAIRED/"fixture.json")
    batch = read(PAIRED/"native.json")
    for change in (
        lambda b: b.update(qualification="0"*64),
        lambda b: b["rows"].pop(),
        lambda b: b["rows"].reverse(),
        lambda b: b["rows"][0].update(tree="0"*40),
        lambda b: b["rows"][1].update(prompt="0"*64),
        lambda b: b["rows"][0]["attempts"][0]["records"][0].update(tokens=-1),
    ):
        altered = deepcopy(batch)
        change(altered)
        with pytest.raises(ValueError):
            verify(fixture,altered)


def test_supplement_is_bound_to_original_candidate_but_excluded_from_scoring():
    from benchmarks.compound_eval import DRIVER, digest
    import json

    evidence = read(PAIRED/"r07-supplement.json")
    batch = read(PAIRED/"native.json")
    row, = [r for r in batch["rows"] if r["id"] == evidence["id"] and r["provider"] == evidence["provider"]]
    first = row["attempts"][0]
    assert first["grade"]["candidate"] == evidence["candidate"] and first["passed"]
    assert evidence["round"] == 1 and evidence["scored"] is False
    marker = "[[1,10],[.1,1],[2,100],[-1,-1000],[.01,.1],[10,1e3]]"
    driver = DRIVER.read_text(encoding="utf8")
    assert driver.count(marker) == 1
    assert digest(driver.replace(marker, json.dumps(evidence["inputs"]))) == evidence["driver"]
    ref, candidate = (evidence["values"][k] for k in ("reference","codex"))
    assert len(ref) == len(candidate) == len(evidence["inputs"]) == 7
    assert [args for args,a,b in zip(evidence["inputs"],ref,candidate,strict=True) if a != b] == [
        [1,1],[1,0],[1,-1]]


def test_grayscale_diagnostics_are_separate_from_frozen_controls():
    evidence = read(PAIRED/"r10-supplement.json")
    batch = read(PAIRED/"native.json")
    row, = [r for r in batch["rows"] if r["id"] == "r10" and r["provider"] == "codex"]
    grade = row["attempts"][0]["grade"]
    assert grade["candidate"] == evidence["candidate"] and grade["passed"] and not grade["exact"]
    assert evidence["scored"] is False and evidence["hexChanges"] == 0
    assert len(set(evidence["changed"])) == 75 and set(evidence["changed"]) <= set(range(256))
    sample = evidence["example"]
    assert sample["reference"] != sample["codex"]
    assert sample["reference"][-1] == sample["codex"][-1] == ["string", "#0f0f0f"]
