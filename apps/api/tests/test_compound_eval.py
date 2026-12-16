"""Coding-v5 archive and blind operator invariants. No browser, Docker or providers."""
from copy import deepcopy
from pathlib import Path

import pytest

from benchmarks import compound_trial as trial
from benchmarks.compound_eval import ARCHIVE, audit, failed, read, score, validate, variants
from benchmarks.compound_sources import CSV, PINS


@pytest.fixture(scope="module")
def release():
    return audit()


def test_repository_inputs_and_anonymized_fixture(release):
    tasks, repos, _, _ = release
    assert repos.keys() == PINS.keys()
    assert sum(map(len, repos.values())) == 274
    heights = repos["array"][CSV].splitlines()
    assert heights[0] == "height" and len(heights) > 10000
    assert all(0 < float(h) < 3 for h in heights[1:])
    for c in tasks.values():
        clean = repos[c["repo"]]
        target = trial.assignment(c, clean)
        assert target.keys() == clean.keys() | {"TASK.md"}
        assert {k for k in clean if clean[k] != target[k]} == {f["path"] for f in c["faults"]}
        assert all(f["path"] not in target["TASK.md"] for f in c["faults"])
        assert c["hint"] not in target["TASK.md"]
        assert not any(Path(p).parts[0] == ".git" for p in target)


def test_both_partial_fixes_and_unrelated_regression_are_rejected(release):
    tasks, repos, data, stats = release
    assert stats["partialRepairsRejected"] == 24 and stats["regressionRepairsRejected"] == 12
    for name, c in tasks.items():
        cases = variants(c, tasks, repos)
        assert len({tuple(sorted(v.items())) for v in cases.values()}) == 4
        rows = data["controls"][name]
        assert failed(rows["onlyA"]) | failed(rows["onlyB"]) == failed(rows["start"])
        assert all(rows["regression"][name]) and failed(rows["regression"])
    for bad in ("onlyA", "onlyB", "regression"):
        altered = deepcopy(data)
        altered["controls"]["r01"][bad] = altered["controls"]["r01"]["start"]
        with pytest.raises(ValueError):
            validate(altered, tasks, repos)


def test_independent_reference_spot_checks(release):
    _, _, data, _ = release
    ref = data["reference"]
    assert ref["array"]["r01"][6] == ["array", ["number", "0"], ["number", "0"]]
    assert ref["array"]["r02"][6][1] == ["number", "2"]
    assert ref["array"]["r04"][6][3][-1] == ["array", ["number", "0.3"]]
    assert ref["format"]["r06"][6] == ["array", ["string", "1.00k"], ["string", "0.00"]]
    assert ref["format"]["r07"][0] == ["number", "1"]
    assert ref["color"]["r09"][0] == ["number", "0"]
    assert ref["color"]["r10"][0] == ["number", "NaN"]


def test_scoring_rejects_incomplete_observations_and_type_changes(release):
    expected = release[2]["reference"]["color"]
    actual = deepcopy(expected)
    actual["r09"][0] = ["boolean", False]
    assert failed(score(expected, actual)) == {("r09", 0)}
    actual["r09"].pop()
    with pytest.raises(ValueError):
        score(expected, actual)
    actual.pop("r09")
    with pytest.raises(ValueError):
        score(expected, actual)


def test_controlled_rehearsal_can_be_reconstructed(release):
    tasks, repos, data, _ = release
    proof = read(ARCHIVE/"rehearsal.json")
    assert proof == trial.rehearse(ARCHIVE, tasks, repos, data, False)
    for name, rows in proof["rows"].items():
        assert [row["passed"] for row in rows] == [False, False, True]
        assert rows[0]["targetFilesTouched"] == 1
        assert rows[1]["feedback"] and not rows[1]["unresolved"]
        assert rows[2]["feedback"] is None and rows[2]["exact"]


@pytest.fixture
def exercise(release, tmp_path):
    tasks, repos, data, _ = release
    root = tmp_path/"blind"
    c = tasks["r09"]
    clean = repos[c["repo"]]
    start = trial.assignment(c, clean)
    trial.export(root, c, start)
    return root, c, start, clean, data


@pytest.mark.parametrize("key", ["TASK.md", "LICENSE", "package.json", "extra.js", "test/extra.js"])
def test_rejects_protected_or_extra_files(exercise, key):
    root, c, start, _, data = exercise
    (root/key).write_bytes(b"invalid")
    with pytest.raises(ValueError):
        trial.grade_folder(root, c, start, data)
    assert not (trial.ledger(root)/"1.json").exists()


def test_rejects_hardlinks(exercise):
    root, _, start, _, _ = exercise
    (root.parent/"outside").hardlink_to(root/"src/color.js")
    with pytest.raises(ValueError):
        trial.snapshot(root, start)


def test_rejects_existing_or_unchanged_workspace(exercise):
    root, c, start, _, data = exercise
    with pytest.raises(ValueError):
        trial.export(root, c, start)
    with pytest.raises(ValueError):
        trial.grade_folder(root, c, start, data)


def test_invalid_or_late_revisions_are_not_dispatched(exercise, monkeypatch):
    root, c, start, clean, data = exercise
    name = c["faults"][0]["path"]
    (root/name).write_bytes(clean[name].encode())
    ref = data["reference"][c["repo"]]
    monkeypatch.setattr(trial, "measure", lambda *_: [ref])
    assert trial.grade_folder(root, c, start, data)["passed"]
    monkeypatch.setattr(trial, "measure", lambda *_: pytest.fail("Closed exercise ran"))
    with pytest.raises(ValueError, match="closed"):
        trial.grade_folder(root, c, start, data)
    p = trial.ledger(root)/"1.json"
    p.write_text(p.read_text(encoding="utf8").replace('"passed": true', '"passed": false'), encoding="utf8")
    with pytest.raises(ValueError, match="drift"):
        trial.grade_folder(root, c, start, data)


def test_repeat_and_three_failures_stop(exercise, monkeypatch):
    root, c, start, clean, data = exercise
    ref = deepcopy(data["reference"][c["repo"]])
    ref["r09"][0] = ["exception"]
    monkeypatch.setattr(trial, "measure", lambda *_: [ref])
    key = c["faults"][0]["path"]
    for turn in (1, 2, 3):
        (root/key).write_bytes((clean[key]+" "*turn).encode())
        row = trial.grade_folder(root, c, start, data)
        assert not row["passed"] and bool(row["feedback"]) == (turn < 3)
        if turn < 3:
            with pytest.raises(ValueError, match="Repeated"):
                trial.grade_folder(root, c, start, data)
    with pytest.raises(ValueError, match="closed"):
        trial.grade_folder(root, c, start, data)


def test_changed_during_grading_has_no_score(exercise, monkeypatch):
    root, c, start, clean, data = exercise
    key = c["faults"][0]["path"]
    (root/key).write_bytes(clean[key].encode())

    def changed(*_):
        (root/key).write_bytes(start[key].encode())
        return [data["reference"][c["repo"]]]

    monkeypatch.setattr(trial, "measure", changed)
    with pytest.raises(ValueError, match="during scoring"):
        trial.grade_folder(root, c, start, data)
    assert not (trial.ledger(root)/"1.json").exists()


def test_alternative_solution_receipt_is_bound_to_distinct_sources(release):
    tasks, repos, data, _ = release
    c = tasks["r06"]
    clean = repos["format"]
    start = trial.assignment(c, clean)
    a, b = [f["path"] for f in c["faults"]]
    patch = {
        a: start[a].replace("Math.trunc(exponent(value) / 3)", "Math.floor(exponent(Math.abs(value)) / 3)"),
        b: start[b].replace("if (!d) return x.toPrecision(p);",
                            "if (d == null) {\n    prefixExponent = void 0;\n    return x.toPrecision(p);\n  }"),
    }
    assert all(value != clean[k] for k, value in patch.items())
    ref = data["reference"]["format"]
    row = trial.receipt(c, start, patch, [], score(ref, ref), data["controls"]["r06"]["start"])
    assert read(ARCHIVE/"equivalent.json") == dict(source="controlled", policy=trial.policy(), receipt=row)


def test_partial_observation_does_not_consume_a_turn(exercise, monkeypatch):
    root, c, start, clean, data = exercise
    key = c["faults"][0]["path"]
    (root/key).write_bytes(clean[key].encode())
    monkeypatch.setattr(trial, "measure", lambda *_: [{}])
    with pytest.raises(ValueError, match="Missing probe"):
        trial.grade_folder(root, c, start, data)
    assert not (trial.ledger(root)/"1.json").exists()
