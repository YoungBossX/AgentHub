"""No provider, Docker or browser calls in the default test suite."""
from collections import Counter
import json
import sys
from types import SimpleNamespace

import pytest

from benchmarks import recovery_batch as batch, recovery_eval as grading


def test_archived_recheck_keeps_failed_launches_and_channel_regression():
    report = batch.read(batch.ROOT/"openspec/changes/agenthub-eval-recovery/replay.json")
    rows = report["deliveries"]
    assert [[r["id"], r["provider"]] for r in rows] == batch.CELLS
    for row in rows:
        if row["state"] == "failed":
            assert row["error"] == "CLAUDE_CODE_BUDGET_EXCEEDED"
            assert row["candidate"] is None and row["fixedRun"] == 0 and not row["passed"]
            continue
        assert row["state"] == "completed" and row["error"] is None
        assert row["fixedPassed"] == row["fixedRun"] == (6 if row["id"] == "p04" else 64)
        assert row["differences"].keys() == grading.SIZES.get(row["id"], {}).keys()
        assert row["passed"] == (not any(row["differences"].values()))
    assert sum(r["passed"] for r in rows) == 3
    assert [r["differences"] for r in rows if r["state"] == "completed" and not r["passed"]] == [
        {"channels": 75, "hex": 0}]


def test_recheck_scope_and_feedback():
    assert len({tuple(cell) for cell in batch.CELLS}) == len(batch.CELLS) == 6
    assert Counter(p for _, p in batch.CELLS) == {"claude_code": 4, "codex": 2}
    for name, provider in batch.CELLS:
        hint = batch.feedback(name, provider)
        assert bool(hint) == (provider == "codex")
        assert not any(key in hint for key in (".js", "NaN", "precisionRound", "cubehelix"))


@pytest.mark.parametrize("ci,approved", [("", False), ("1", True)])
def test_unauthorized_native_stops_before_qualification(tmp_path, monkeypatch, ci, approved):
    monkeypatch.setenv("CI", ci)
    args = ["recovery_batch", "native", str(tmp_path), "--old-v5", str(tmp_path)]
    monkeypatch.setattr(sys, "argv", args + (["--approved-4-claude-2-codex"] if approved else []))
    monkeypatch.setattr(batch, "launch", lambda *a: pytest.fail("unexpected launch"))
    with pytest.raises(ValueError, match="Explicit approval required"):
        batch.main()
    assert not list(tmp_path.iterdir())


def test_missing_output_and_channel_only_drift(monkeypatch):
    ref = {"channels": [["array", ["number", "0"]]] * 256, "hex": [["string", "#000000"]] * 256}
    got = json.loads(json.dumps(ref))
    got["channels"][15][1][1] = "NaN"

    def fake(command, **kwargs):
        assert "CANDIDATE" not in str(command)
        jobs = json.loads(kwargs["input"])
        assert jobs[1]["sources"] == {"src/index.js": "CANDIDATE"}
        return SimpleNamespace(returncode=0, stdout=json.dumps([ref, got]).encode())

    monkeypatch.setattr(grading.subprocess, "run", fake)
    files = {"src/index.js": "CANDIDATE", "test/file.js": "not a module", "TASK.md": "ignore"}
    assert grading.differences("r10", {}, files) == {"channels": [15], "hex": []}
    got["hex"].pop()
    with pytest.raises(ValueError, match="Incomplete"):
        grading.differences("r10", {}, files)
