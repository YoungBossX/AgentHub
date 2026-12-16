"""No reserve prompt is evaluated by these controls."""
from copy import deepcopy
import pytest

from benchmarks.agent_eval import load_catalog, validate, score, compare


def test_catalog_is_disjoint_and_pinned():
    catalog, digest = load_catalog()
    assert len(digest) == 64
    assert len(catalog["regression"]) == 310 and len(catalog["reserve"]) == 30
    for field in ("id", "content", "node"):
        changed = deepcopy(catalog)
        changed["reserve"][0][field] = catalog["regression"][0][field]
        if field == "content":
            changed["reserve"][0][field] = "  " + changed["reserve"][0][field].upper() + "。"
        with pytest.raises(ValueError):
            validate(changed)
    changed = deepcopy(catalog)
    changed["regression"].pop()
    with pytest.raises(ValueError):
        validate(changed)


def test_missing_skip_teardown_failure_and_duplicate_are_not_green():
    items = load_catalog()[0]["regression"][:5]
    ok = [("setup", "passed", .1), ("call", "passed", .2), ("teardown", "passed", .1)]
    records = {c["node"]: ok for c in items}
    records.pop(items[1]["node"])
    records[items[2]["node"]] = [("setup", "skipped", 0)]
    records[items[3]["node"]] = ok[:-1] + [("teardown", "failed", .1)]
    records[items[4]["node"]] = ok + ok
    results = score(items, records)
    assert [r["status"] for r in results] == ["passed", "missing", "skipped", "failed", "invalid"]


def test_compare_rejects_incompatible_runs_and_budget_regression():
    row = {"id": "a", "status": "passed", "elapsedMs": 100}
    report = dict(schema=1, dataset="v1", split="regression", digest="x",
                  environment={"system": "local"}, cases=[row])
    for key in ("digest", "split", "environment"):
        with pytest.raises(ValueError):
            compare(report, dict(report, **{key: "changed"}), 20)
    for changes in [[], [dict(row, id="b")], [row, row]]:
        with pytest.raises(ValueError):
            compare(report, dict(report, cases=changes), 20)
    diff = compare(report, dict(report, cases=[dict(row, status="failed", elapsedMs=150)]), 20)
    assert diff["regressions"] == ["a"] and diff["exceeded"]
    assert not compare(report, report, 0)["exceeded"]
    assert not compare(report, dict(report, cases=[dict(row, elapsedMs=110)]), 10)["exceeded"]


def test_incidents_link_known_regressions_to_existing_sources():
    from benchmarks.agent_eval import API, BASE, read

    registered = {row["id"] for row in load_catalog()[0]["regression"]}
    incidents = read(BASE / "incidents.json")
    assert incidents and len({row["id"] for row in incidents}) == len(incidents)
    for item in incidents:
        assert item["kind"] in {"observed", "injected"}
        assert item["symptom"] and item["scope"]
        assert item["cases"] and set(item["cases"]) <= registered
        assert (API.parents[1] / item["source"]).is_file()


def test_native_budget_requires_complete_native_receipts():
    from benchmarks.agent_eval import BASE, native_metrics, native_gate, read

    evidence = BASE.parents[3] / "openspec/changes/agenthub-workflow-evaluation"
    native = read(evidence / "adaptive-native.json")
    metrics = native_metrics(native)
    assert metrics["adaptive"]["calls"] == 10
    assert native_gate(metrics, metrics, 0, 0)["passed"]
    slower = deepcopy(metrics)
    slower["adaptive"]["elapsedMs"] *= 2
    slower["serial"]["tokens"] += 1
    diff = native_gate(metrics, slower, 10, 0)
    assert not diff["passed"]
    assert set(diff["violations"]) == {"adaptive.elapsedMs", "serial.tokens"}
    with pytest.raises(ValueError):
        native_metrics(read(evidence / "adaptive-fixture.json"))
    native["rows"][0]["tokens"] = None
    with pytest.raises(ValueError):
        native_metrics(native)


def test_ci_observation_preserves_other_tests_but_detects_missing_coverage():
    from benchmarks.agent_eval import check_selection

    check_selection(["a", "b"], ["b", "a", "other"], observe=True)
    for nodes, observe in [(["a", "a", "b"], True), (["a"], True), (["a", "b", "other"], False)]:
        with pytest.raises(pytest.UsageError):
            check_selection(["a", "b"], nodes, observe=observe)
