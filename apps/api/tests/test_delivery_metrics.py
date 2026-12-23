from benchmarks.delivery_metrics import summarize, token_total, compare
import pytest


def test_usage_requires_all_calls_and_does_not_recount_cache():
    reported = {"status": "reported", "tokenTotal": 42, "cacheReadInputTokens": 20}
    assert token_total([reported, reported], 2) == 84
    assert token_total([reported, None], 2) is None
    assert token_total([reported], 2) is None
    assert token_total([], 0) is None


def row(case, mode, passed, elapsed, tokens):
    return dict(case=case, mode=mode, passed=passed, elapsedMs=elapsed, tokens=tokens, source="native",
                blocked=False, conflict=False, attempts=1, retries=0, recovered=False, interventions=0)


def test_keep_failed_cost_and_exclude_failed_pairs_from_speedup():
    data = [row(1, "serial", True, 100, 10), row(1, "parallel", True, 60, 13),
            row(2, "serial", True, 200, None), row(2, "parallel", False, 10, 20)]
    assert compare(data, "serial", "parallel") == {"successfulPairs": 1, "elapsedReductionPct": 40.0}
    groups = summarize(data)
    assert groups["parallel"]["tokensPerPass"] == 33
    assert groups["parallel"]["firstPass"] == 1
    assert groups["parallel"]["total"] == 2
    assert groups["serial"]["tokensPerPass"] is None
    assert groups["serial"]["recoveryRate"] is None
    with pytest.raises(ValueError):
        summarize(data + [data[0]])
    with pytest.raises(ValueError):
        summarize(data + [dict(data[0], case=3, source="fixture")])


def test_independent_audit_accounts_for_provider_cache_conventions():
    from benchmarks.verify_delivery import usage
    codex = dict(inputTokens=120, outputTokens=15, cacheReadInputTokens=100, tokenTotal=135, status="reported")
    claude = dict(codex, cacheCreationInputTokens=20, tokenTotal=255)
    assert usage("codex", codex) == 135
    assert usage("claude_code", claude) == 255
    assert usage("claude_code", {"status": "partial"}) is None
    with pytest.raises(ValueError):
        usage("claude_code", dict(claude, tokenTotal=135))


def test_audit_rejects_partial_and_duplicate_cells():
    from benchmarks.verify_delivery import matrix
    rows = [row(i, m, True, 10, 100) | {"tree": "abc"} for i in (1, 2)
            for m in ("single", "serial", "parallel", "dynamic")]
    assert matrix(rows) == 2
    for invalid in [rows[:-1], rows + rows[:1], rows[:-1] + [dict(rows[-1], tree="def")]]:
        with pytest.raises(ValueError):
            matrix(invalid)


def test_offline_delivery_matrix_never_qualifies_as_native():
    from benchmarks.verify_delivery import matrix
    rows = [{"case": i, "mode": m, "source": "fixture", "tree": "a"} for i in range(1, 5)
            for m in ("single", "serial", "parallel", "dynamic")]
    with pytest.raises(ValueError):
        matrix(rows)
    assert matrix(rows, fixture=True) == 4
    for invalid in [rows[:8], rows[:-1] + rows[:1], rows[:-1] + [dict(rows[-1], source="native")]]:
        with pytest.raises(ValueError):
            matrix(invalid, fixture=True)


def test_offline_audit_requires_all_three_comparisons(tmp_path, monkeypatch):
    import json
    from benchmarks import verify_delivery

    rows = [dict(row(i, mode, True, 10, None), source="fixture", tree="demo", providers=[])
            for i in range(1, 5) for mode in verify_delivery.MODES]
    (tmp_path / "comparison.ndjson").write_text("\n".join(map(json.dumps, rows)), encoding="utf8")
    pairs = {key: compare(rows, *key.split("-")) for key in ("serial-parallel", "single-parallel")}
    data = dict(rows=rows, groups=summarize(rows), comparisons=pairs)
    (tmp_path / "comparison.json").write_text(json.dumps(data), encoding="utf8")
    monkeypatch.setattr(verify_delivery, "check_cell", lambda *args: pytest.fail("Incomplete summary accepted"))
    with pytest.raises(ValueError, match="comparison"):
        verify_delivery.audit(tmp_path, fixture=True)


def test_audit_distinguishes_dialogue_resume_from_repair():
    from benchmarks.verify_delivery import continuations
    items = [("a", "task1", "interrupted", "WORKER_WAITING", {}),
             ("b", "task2", "completed", None, {}),
             ("c", "task1", "failed", "PROVIDER_ERROR", {"retryOfRunId": "a"}),
             ("d", "task1", "completed", None, {"retryOfRunId": "c"})]
    assert continuations(items) == (1, 1)
    with pytest.raises(ValueError):
        continuations(items[:2] + [("e", "other", "completed", None, {"retryOfRunId": "a"})])


def test_retained_summary_rechecks_without_cli_or_original_database():
    import json
    from pathlib import Path
    from benchmarks.verify_delivery import verify_snapshot
    evidence = Path(__file__).resolve().parents[3] / "openspec/changes/agenthub-workflow-evaluation"
    snapshot = json.loads((evidence / "paired-measurements.json").read_text(encoding="utf8"))
    assert verify_snapshot(snapshot)["reportedCalls"] == 36
    snapshot["cells"][0]["receipts"][0]["outputTokens"] += 1
    with pytest.raises(ValueError):
        verify_snapshot(snapshot)
