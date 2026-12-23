"""Offline profiles must grade current candidate bytes without loading user modules."""

from pathlib import Path

import pytest

from app.models import TaskRun
from test_group_auto_execution import runtime
from test_room_coding import accept, git, project_room, run, simulate, submit


QUERY = "export const query = (s: string) => s"
RESULTS = "export const accepts = (a: number,b: number) => "
BASE = {"src/query.ts": QUERY + "\n", "src/results.ts": RESULTS + "true\n"}


def check(changes, profile="search", baseline=BASE):
    from app.room_checks import check_snapshot

    result = check_snapshot(baseline, changes, profile)
    return {c["kind"]: c for c in result["checks"]}


def test_both_exported_expressions_are_checked_for_behavior_and_regression():
    checks = check({"src/query.ts": QUERY + ".trim()\n", "src/results.ts": RESULTS + "a === b\n"})
    assert set(checks) == {"compile", "types", "review", "behavior", "regression"}
    assert all(c["status"] == "passed" for c in checks.values()), checks
    assert checks["behavior"]["total"] >= 6 and checks["regression"]["total"] >= 4


def test_semantic_error_is_independent_and_incorrect_fix_regresses_valid_case():
    checks = check({"src/query.ts": QUERY + ".trim().toLowerCase()\n", "src/results.ts": RESULTS + "a === b"})
    assert checks["compile"]["status"] == "passed" and checks["regression"]["status"] == "failed"
    assert "src/query.ts" in checks["regression"]["files"]
    checks = check({"src/query.ts": "export const query = (s: string): number => s.trim()"}, "query")
    assert checks["types"]["status"] == "failed"
    assert "src/query.ts" in checks["types"]["files"]


def test_restricted_review_detects_directives_and_side_effects_without_execution(tmp_path):
    marker = tmp_path / "should-not-exist"
    dangerous = (
        "// @ts-nocheck\n"
        + f"require('node:fs').writeFileSync('{marker.as_posix()}', 'no')\n"
        + QUERY
        + ".trim()"
    )
    checks = check({"src/query.ts": dangerous}, "query")
    assert not marker.exists() and checks["review"]["status"] == "failed"
    assert checks["behavior"]["status"] == "skipped"
    assert str(marker) not in str(checks)
    assert check({"src/query.ts": "export const query = ("})["compile"]["status"] == "failed"


def test_python_expression_profile_and_unsupported_target_do_not_claim_type_safety(tmp_path):
    baseline = {
        "src/query.py": "def query(s): return s\n",
        "src/results.py": "def accepts(a, b): return True\n",
    }
    changes = {
        "src/query.py": "def query(s): return s.strip()\n",
        "src/results.py": "def accepts(a,b): return a == b\n",
    }
    checks = check(changes, baseline=baseline)
    assert checks["types"]["status"] == "skipped"
    assert all(c["status"] == "passed" for k, c in checks.items() if k != "types"), checks
    marker = tmp_path / "should-not-exist"
    changes["src/query.py"] += f"open({str(marker)!r}, 'w')\n"
    checks = check(changes, baseline=baseline)
    assert checks["review"]["status"] == "failed" and not marker.exists()
    assert checks["behavior"]["status"] == "skipped"
    checks = check({"src/README.md": "doc"}, "source", {"src/README.md": ""})
    assert checks["compile"]["status"] == checks["behavior"]["status"] == "skipped"


def test_compare_selects_unique_checked_solution_only_after_user_choice(runtime, tmp_path, monkeypatch):
    import json
    from test_room_coding import FakeCodexProcess, SubprocessClaudeCodeRunner

    db, client, url, data, root, source = project_room(runtime, tmp_path, monkeypatch)
    data.update(mode="compare", assignments=[])
    simulate(monkeypatch, mode="overlap", barrier=False)

    def wrong(self, command, cwd, **_):
        # A byte-valid CRLF candidate must reach scoring even when its logic is wrong.
        (cwd / "src/query.ts").write_bytes((QUERY + ".trimStart()  \r\n").encode())
        return FakeCodexProcess(
            stdout=json.dumps(dict(type="result", subtype="success", result="done")) + "\n"
        )

    monkeypatch.setattr(SubprocessClaudeCodeRunner, "start", wrong)
    endpoint = submit(client, url, data)
    run(db)
    view = client.get(endpoint).json()
    ids = [c["runId"] for c in view["candidates"]]
    assert ".trimStart()  \r\n" in view["candidates"][1]["patch"]
    assert "evaluation" not in view
    body = dict(profile="query", runIds=ids)
    assert client.post(endpoint + "/evaluate", json={**body, "command": "run project"}).status_code == 422
    assert client.post(endpoint + "/evaluate", json={**body, "runIds": ids[::-1]}).status_code == 409
    old = client.post(endpoint + "/apply", json={"runIds": ids[:1]}).json()["ticket"]
    response = client.post(endpoint + "/evaluate", json=body)
    assert response.is_success, response.text
    report = response.json()
    assert report["recommendation"] == ids[0] and report["reason"]
    assert [r["status"] for r in report["results"]] == ["passed", "failed"], report
    assert any(
        check["kind"] == "behavior" and check["status"] == "failed"
        for check in report["results"][1]["checks"]
    )
    assert client.get(endpoint).json()["evaluation"] == report
    assert not git(root, "status", "--porcelain") and not git(source, "status", "--porcelain")
    assert (
        client.post(endpoint + "/apply", json=dict(runIds=ids[:1], confirm=True, ticket=old)).status_code
        == 409
    )
    accept(client, endpoint, ids[:1])
    assert client.get(endpoint).json()["evaluation"] == report


def test_joined_snapshot_is_scored_once_and_receipt_disappears_after_drift(runtime, tmp_path, monkeypatch):
    db, client, url, data, root, _ = project_room(runtime, tmp_path, monkeypatch)
    simulate(monkeypatch)
    endpoint = submit(client, url, data)
    run(db)
    ids = [c["runId"] for c in client.get(endpoint).json()["candidates"]]
    body = dict(profile="search", runIds=ids)
    result = client.post(endpoint + "/evaluate", json=body)
    assert result.is_success, result.text
    report = result.json()
    assert report["recommendation"] is None
    assert len(report["results"]) == 1 and report["results"][0]["runIds"] == ids
    assert report["results"][0]["status"] == "passed", report
    assert not git(root, "status", "--porcelain")
    (Path(db.get(TaskRun, ids[0]).worktree_path) / "src/query.ts").write_bytes(b"different\n")
    assert "evaluation" not in client.get(endpoint).json()
    assert client.post(endpoint + "/evaluate", json=body).status_code == 409


def test_no_winner_for_tie_unknown_or_only_one_available():
    from app.room_evaluation import recommendation

    def pick(*states):
        return recommendation("compare", [dict(runIds=[str(i)], status=s) for i, s in enumerate(states)])[0]

    assert pick("passed", "passed") is None
    assert pick("failed", "failed") is None
    assert pick("partial", "passed") is None
    assert pick("passed") is None
    assert pick("failed", "passed") == "1"


def test_only_branch_responsible_for_failure_can_be_reworked(runtime, tmp_path, monkeypatch):
    from test_room_coding import FakeCodexProcess, SubprocessClaudeCodeRunner
    from test_room_assistance import dispatch

    db, client, url, data, root, _ = project_room(runtime, tmp_path, monkeypatch)
    simulate(monkeypatch, barrier=False)
    fixed = False

    def worker(self, command, cwd, **kwargs):
        expr = "a === b" if fixed else "a <= b"
        (cwd / "src/results.ts").write_bytes((RESULTS + expr + "\n").encode())
        return FakeCodexProcess(stdout='{"type":"result","subtype":"success","result":"ok"}\n')

    monkeypatch.setattr(SubprocessClaudeCodeRunner, "start", worker)
    endpoint = submit(client, url, data)
    run(db)
    first, second = client.get(endpoint).json()["candidates"]
    scope = dict(profile="search", runIds=[first["runId"], second["runId"]])
    report = client.post(endpoint + "/evaluate", json=scope).json()
    assert report["results"][0]["status"] == "failed"
    assert report["repairable"] == [second["runId"]]
    assert (
        client.post(
            endpoint + "/repair",
            json=dict(runId=first["runId"], memberId=first["bot"]["id"], assignment="unexpected"),
        ).status_code
        == 409
    )
    body = dict(runId=second["runId"], memberId=second["bot"]["id"], assignment="Use strict equality")
    ticket = client.post(endpoint + "/repair", json=body).json()["ticket"]
    assert client.post(endpoint + "/repair", json={**body, "ticket": ticket, "confirm": True}).is_success
    fixed = True
    assert len(dispatch(db)) == 1
    view = client.get(endpoint).json()
    assert "evaluation" not in view and view["candidates"][0]["runId"] == first["runId"]
    scope["runIds"][1] = view["candidates"][1]["runId"]
    result = client.post(endpoint + "/evaluate", json=scope).json()
    assert result["repairable"] == [] and result["results"][0]["status"] == "passed"
    assert not git(root, "status", "--porcelain")
