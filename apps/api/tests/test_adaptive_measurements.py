from collections import Counter
import json
from pathlib import Path

import pytest

from test_adaptive_comparison import ARMS, CASES, ORDERS, select_plan
from test_group_auto_execution import runtime


@pytest.mark.parametrize("index", range(6))
def test_cold_start_preview_selects_real_bot_ids(runtime, index):
    db, _ = runtime
    message, mode, lead, ms = select_plan(db, index, "adaptive")
    assert mode == ("single", "single", "serial", "serial", "parallel", "parallel")[index]
    assert message.content_md.startswith("@bravo " if index == 1 else "@alpha ")
    assert (lead == "claude_code") == (index == 1)
    assert ms >= 0


def test_counterbalanced_orders_and_new_cases():
    assert len(CASES) == len(set(ORDERS)) == 6
    for column in zip(*ORDERS):
        assert Counter(column) == Counter(ARMS * 2)
    for order in ORDERS:
        assert set(order) == set(ARMS)


def test_partial_and_relabelled_runs_cannot_support_claims():
    from benchmarks.verify_adaptive import verify_rows
    rows = []
    for case, order in enumerate(ORDERS, 1):
        for arm in order:
            execution = ("single", "serial", "parallel")[(case-1)//2] if arm == "adaptive" else arm
            providers = (["codex" if case % 2 else "claude_code"] if execution == "single"
                         else ["codex", "claude_code"])
            rows.append(dict(mode=arm, case=case, execution=execution, tree="demo", source="fixture",
                             attempts=len(providers), providers=providers, tokens=None, passed=True,
                             usage=[None]*len(providers), states=["completed"]*len(providers),
                             checks="passed", exact=True, grouped=True, conflict=False,
                             blocked=False, retries=0, interventions=0))
    assert verify_rows(rows) == {"codex": 14, "claude_code": 14}
    for invalid in [rows[:-1], rows[::-1], [dict(rows[0], source="native")] + rows[1:],
                    [dict(rows[0], tokens=1)] + rows[1:], rows[:-1] + [dict(rows[-1], execution="serial")]]:
        with pytest.raises(ValueError):
            verify_rows(invalid)


def test_offline_snapshot_has_no_model_usage_and_checks_the_executed_plan():
    from benchmarks.verify_adaptive import verify

    evidence = Path(__file__).resolve().parents[3] / "openspec/changes/agenthub-workflow-evaluation"
    data = json.loads((evidence / "adaptive-fixture.json").read_text(encoding="utf8"))
    assert all(row["source"] == "fixture" for row in data["rows"])
    results = verify(data)
    assert results["groups"]["adaptive"]["attempts"] == 10
    assert all(group["tokensPerPass"] is None for group in results["groups"].values())
    data["receipts"][2]["mode"] = "adaptive"
    with pytest.raises(ValueError, match="Wrong receipt"):
        verify(data)


def test_native_snapshot_keeps_initial_outages_separate_from_model_calls():
    from benchmarks.verify_adaptive import verify

    evidence = Path(__file__).resolve().parents[3] / "openspec/changes/agenthub-workflow-evaluation"
    data = json.loads((evidence / "adaptive-native.json").read_text(encoding="utf8"))
    fixture = json.loads((evidence / "adaptive-fixture.json").read_text(encoding="utf8"))
    assert data["sourceDigests"] == fixture["sourceDigests"]
    assert all(row["source"] == "native" and row["tree"] == fixture["rows"][0]["tree"]
               for row in data["rows"])
    assert verify(data)["launches"] == {"codex": 14, "claude_code": 14}
    assert sum(cell["reportedCalls"] for cell in data["receipts"]) == 28
    planned = [f"{row['case']}-{row['mode']}" for row in data["rows"]]
    saved = ["2-adaptive", "2-single"]
    assert data["protocolOrder"] == planned
    assert data["firstBatchModelCells"] == saved
    assert data["actualModelOrder"] == saved + [name for name in planned if name not in saved]
    assert data["interruptedBeforeLaunch"] == ["4-single"]
    unavailable = data["prelaunchFailures"]
    assert [f"{row['case']}-{row['mode']}" for row in unavailable] == [k for k in planned[:9] if k not in saved]
    assert all(row["attempts"] == 0 and not row["providers"] and row["tokens"] is None
               and row["errors"] == ["PROVIDER_UNAVAILABLE"] and not row["passed"] for row in unavailable)
    data["receipts"][0]["receipts"][0]["outputTokens"] += 1
    with pytest.raises(ValueError, match="Token arithmetic"):
        verify(data)
