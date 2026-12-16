"""Opt-in paired demo comparison. No real CLI launch in normal test runs."""
import json
import os

import pytest

from benchmarks.delivery_metrics import compare, summarize
from test_group_auto_execution import group_runtime


@pytest.mark.skipif(os.getenv("AGENTHUB_COMPARE") not in {"fixture", "native"}, reason="opt-in benchmark")
def test_delivery_matrix(tmp_path_factory, monkeypatch):
    from delivery_comparison import MODES, exercise
    base = tmp_path_factory.getbasetemp()
    assert base.name == "pytest" and base.parent.name.startswith("agenthub-pytest-api.")
    native = os.environ["AGENTHUB_COMPARE"] == "native"
    count = int(os.getenv("AGENTHUB_COMPARE_CASES", "1"))
    assert count in ({2, 4} if native else {1, 2, 4})
    if native:
        assert os.getenv("AGENTHUB_COMPARE_PER_CLI") == str(count * 9 // 2)
    # The developer wrapper removes base on exit. Preserve receipts next to the Demo repos.
    databases = base.parent / "comparison-databases"
    databases.mkdir(mode=0o700)
    rows = []
    for case in range(count):
        order = (MODES, MODES[::-1], MODES[2:] + MODES[:2], (MODES[2:] + MODES[:2])[::-1])[case]
        for mode in order:
            name = f"{case+1}-{mode}"
            root = base.parent / ("demo-" + name)
            cell = databases / name
            cell.mkdir(mode=0o700)
            fixture = group_runtime(cell, root)
            db, source = next(fixture)
            try:
                with monkeypatch.context() as patch:
                    row = exercise(db, source, patch, case, mode, native)
            finally:
                fixture.close()
            rows.append(row)
            with (base.parent / "comparison.ndjson").open("a", encoding="utf8") as out:
                print(json.dumps(row, sort_keys=True), file=out)
            print("CELL", json.dumps(row), flush=True)
            if not native:
                assert row["passed"], row
    assert len({r["tree"] for r in rows}) == 1
    data = dict(rows=rows, groups=summarize(rows), comparisons={
        a + "-" + b: compare(rows, a, b) for a, b in
        [("serial", "parallel"), ("single", "parallel"), ("serial", "dynamic")]})
    with (base.parent / "comparison.json").open("x", encoding="utf8") as out:
        json.dump(data, out, indent=2, sort_keys=True)
    print(json.dumps(data["groups"]), flush=True)
