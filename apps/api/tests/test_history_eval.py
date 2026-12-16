from copy import deepcopy

import pytest

from benchmarks.history_eval import catalog, validate, feedback, passed, allowed_next


def test_history_catalog_detects_source_or_vector_drift():
    cases, key = catalog()
    assert len(key)==64 and len(cases)==4
    for field in ("before","after"):
        corrupted = deepcopy(cases)
        content = corrupted[0][field]
        content[next(iter(content))] += " "
        with pytest.raises(ValueError):
            validate(corrupted)
    bad = deepcopy(cases)
    bad[0]["checks"][1] = bad[0]["checks"][0]
    with pytest.raises(ValueError):
        validate(bad)


def test_only_full_behavior_failure_gets_two_repair_turns():
    case = catalog()[0][0]
    row = dict(eligible=True, build=True, checks=[False]+[True]*11, turn=1)
    assert not passed(row) and allowed_next(row)
    assert allowed_next(dict(row, turn=2))
    for delta in (dict(eligible=False), dict(build=False), dict(checks=[False]),
                  dict(turn=3), dict(checks=[True]*12), dict(checks=[1]*12)):
        assert not allowed_next(dict(row,**delta))
    assert passed(dict(row,checks=[True]*12))
    assert feedback(case,row) != feedback(case,dict(row,turn=2))
    assert all(name not in feedback(case,row) for name in case["after"])


def test_paired_schedule_and_location_are_independent_of_behavior():
    from benchmarks.history_eval import plan, locations, destination
    cases, _ = catalog()
    schedule = plan(cases)
    assert len(set(schedule)) == 8
    assert [p for _, p in schedule[::2]] == ["codex", "claude_code"]*2
    for case in cases:
        expected = [destination(name) for name in case["after"]]
        alternate = [destination(name) for name in case["before"] if name not in case["after"]][:1]
        assert locations(case, expected) == {"hit": True, "exact": True}
        assert locations(case, expected + alternate) == {"hit": True, "exact": False}
        assert locations(case, alternate) == {"hit": False, "exact": False}
        assert passed(dict(eligible=True, build=True, checks=[True]*12, **locations(case, alternate)))


def test_rehearsal_checks_turn_order_provenance_and_final_patch():
    from benchmarks.history_eval import ARCHIVE, read
    from benchmarks.verify_history import verify, metrics
    controls = read(ARCHIVE/"controls.json")
    proof = read(ARCHIVE/"qualified.json")
    verify(controls, proof)
    direct = metrics(proof["rows"][:1])
    assert direct["recoveryRate"] is direct["tokens"] is None
    pipeline = metrics(proof["rows"][2:3])
    assert (pipeline["first"], pipeline["final"], pipeline["launches"]) == (0, 1, 3)
    for change in (
        lambda x: x["rows"].reverse(),
        lambda x: x["launches"].update(codex=13),
        lambda x: x["rows"][2]["attempts"].pop(),
        lambda x: x["rows"][2]["attempts"].reverse(),
        lambda x: x["rows"][2].update(first=True),
        lambda x: x["rows"][2]["attempts"][0].update(exact=True),
        lambda x: x["rows"][2]["attempts"][1].update(feedback="leak"),
        lambda x: x["rows"][2]["attempts"][1].update(checks=[True]*12),
        lambda x: x["rows"][2]["attempts"][2].update(candidate="0"*64),
        lambda x: x["rows"][0]["attempts"][0].update(checks=[True]*11),
        lambda x: x["rows"][0]["attempts"][0].update(interventions=1),
        lambda x: x["rows"][0]["attempts"][0].update(profile="0"*64),
    ):
        altered = deepcopy(proof)
        change(altered)
        with pytest.raises(ValueError):
            verify(controls, altered)
    for field, value in (("pre", "0"*64), ("changes", ["apps/demo/index.html"]),
                         ("provider", "other"), ("number", 13), ("source", "native"), ("diff", False)):
        altered = deepcopy(proof)
        altered["rows"][2]["attempts"][1]["records"][0][field] = value
        with pytest.raises(ValueError):
            verify(controls, altered)


def test_historical_replay_requires_red_and_green_controls():
    from benchmarks.history_eval import ARCHIVE, read
    from benchmarks.verify_history import controls_for
    for field, value in (("before", True), ("after", False)):
        controls = read(ARCHIVE/"controls.json")
        controls["rows"][0][field]["checks"] = [value]*12
        with pytest.raises(ValueError):
            controls_for(controls, *catalog())


def test_native_archive_complete_and_separate_from_rehearsal():
    from benchmarks.history_eval import ARCHIVE, read
    from benchmarks.verify_history import audit, verify
    summary, native = audit()
    total = summary["native"]["total"]
    assert total["assigned"] == 8 and 8 <= total["launches"] <= 24
    assert total["first"] <= total["final"] <= 8
    assert sum(summary["reproduced"].values()) == 30
    controls, proof = read(ARCHIVE/"controls.json"), read(ARCHIVE/"qualified.json")
    for change in (
        lambda x: x.update(source="fixture"),
        lambda x: x["rows"].pop(),
        lambda x: x["rows"].append(x["rows"][0]),
        lambda x: x["rows"][0].update(source="fixture"),
        lambda x: x["rows"][0]["attempts"].append(x["rows"][0]["attempts"][0]),
        lambda x: x["rows"][0]["attempts"][0]["records"][0].update(tokens=-1),
    ):
        altered = deepcopy(native)
        change(altered)
        with pytest.raises(ValueError):
            verify(controls, proof, altered)


def test_replayed_deliveries_and_report_match_archive():
    from benchmarks.history_eval import ARCHIVE, digest, read
    from benchmarks.verify_history import audit, markdown
    summary, native = audit()
    assert (ARCHIVE/"results.md").read_text(encoding="utf8").splitlines() == list(markdown(summary, native))
    replay = read(ARCHIVE/"replay.json")
    assert replay["batch"] == digest(native)
    for entry, row in zip(replay["rows"], native["rows"], strict=True):
        final = row["attempts"][-1]
        grade = {k: final[k] for k in ("build", "candidate", "browser", "profile", "stages", "checks")}
        assert entry == dict(id=row["id"], provider=row["provider"], turn=final["turn"],
                             candidate=grade["candidate"], grade=digest(grade))
