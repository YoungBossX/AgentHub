"""Operator-selected, baseline-owned cases are data, never executable test scripts."""

import hashlib
import json

import pytest

from app.room_checks import check_snapshot
from test_group_auto_execution import runtime
from test_room_coding import project_room, run, simulate, submit

MANIFEST = "src/agenthub.tests.json"
PATH = "src/limits.ts"
SOURCE = "export function reached(age: number, limit: number) { return age > limit }"


def cases(path=PATH, name="reached"):
    return [
        dict(kind="behavior", path=path, function=name, args=[60, 60], expected=True),
        dict(kind="regression", path=path, function=name, args=[59, 60], expected=False),
        dict(kind="regression", path=path, function=name, args=[61, 60], expected=True),
    ]


def manifest(items):
    return json.dumps(dict(version=1, cases=items))


def assess(base, changes):
    result = check_snapshot(base, changes, "project")
    return result, {c["kind"]: c for c in result["checks"]}


def test_project_cases_use_the_approved_data_and_keep_regressions_separate():
    raw = manifest(cases())
    base = {PATH: SOURCE, MANIFEST: raw, **{f"src/unrelated{i}.ts": "// other" for i in range(120)}}
    passed, checks = assess(base, {PATH: SOURCE.replace(">", ">=")})
    assert passed["status"] == "passed", passed
    assert passed["projectCases"] == dict(path=MANIFEST, digest=hashlib.sha256(raw.encode()).hexdigest(),
                                         total=3, targets=[PATH])
    assert checks["behavior"]["passed"] == checks["behavior"]["total"] == 1
    assert checks["regression"]["passed"] == checks["regression"]["total"] == 2
    assert passed["scopes"][0]["files"] == [PATH]
    failed, checks = assess(base, {PATH: SOURCE.replace(">", "===")})
    assert failed["status"] == "failed" and checks["behavior"]["status"] == "passed"
    assert checks["regression"]["passed"] == 1 and checks["regression"]["files"] == [PATH]
    assert "第 3 项" in checks["regression"]["detail"]
    assert "expected" not in str(failed)


def test_python_custom_name_without_exec_and_no_pass_for_unavailable_types(tmp_path):
    path = "logic/normalize.py"
    marker = tmp_path / "should-not-exist"
    tests = [dict(kind=kind, path=path, function="clean", args=[arg], expected=value)
             for kind, arg, value in [("behavior", "  HELLO ", "hello"), ("regression", "", "")]]
    base = {path: "def clean(s): return s\n", MANIFEST: manifest(tests)}
    fixed = "def clean(s): return s.strip().lower()\n"
    report, checks = assess(base, {path: fixed})
    assert report["status"] == "partial" and checks["types"]["status"] == "skipped"
    assert checks["behavior"]["status"] == checks["regression"]["status"] == "passed"
    bad, checks = assess(base, {path: fixed + f"open({str(marker)!r},'w')\n"})
    assert not marker.exists() and str(marker) not in str(bad)
    assert checks["review"]["status"] == "failed" and checks["behavior"]["status"] == "skipped"


def test_js_trim_uses_language_whitespace_and_numeric_thresholds_remain_exact():
    tests = [dict(kind=kind, path=PATH, function="normalize", args=[text], expected=wanted)
             for kind, text, wanted in [("behavior", "\ufeff x ", "x"), ("regression", "\x85", "\x85")]]
    base = {PATH: "export const normalize = (s:string) => s", MANIFEST: manifest(tests)}
    report, checks = assess(base, {PATH: base[PATH] + ".trim()"})
    assert report["status"] == "passed", checks
    tests = [dict(kind=kind, path=PATH, function="allowed", args=[value], expected=wanted)
             for kind, value, wanted in [("behavior", 18, True), ("regression", 17, False)]]
    base = {PATH: "export const allowed = (age:number) => age > 18", MANIFEST: manifest(tests)}
    report, checks = assess(base, {PATH: base[PATH].replace("> 18", ">= 18")})
    assert report["status"] == "passed", checks


@pytest.mark.parametrize("invalid", [
    "", "{}", "{", '{"version":2,"version":1,"cases":[]}', pytest.param(" " * 32769, id="too-large"),
    manifest([]), pytest.param(manifest(cases() * 22), id="too-many"),
    manifest([{**cases()[0], "command": "touch anything"}]),
    manifest([{**cases()[0], "path": "../secret.ts"}]), manifest([{**cases()[0], "expected": 1.0}]),
    manifest([{**cases()[0], "function": "a()"}]), manifest([{**cases()[0], "args": [2**54]}]),
    pytest.param(manifest([{**cases()[0], "args": ["x" * 1025]}]), id="long-string"),
    manifest([{**cases()[0], "args": [{}]}]),
])
def test_invalid_case_file_cannot_fall_back_to_an_executable_or_fake_pass(invalid):
    from app.room_project_cases import project_cases

    with pytest.raises(ValueError):
        project_cases({PATH: SOURCE, MANIFEST: invalid}, {PATH: SOURCE})


def test_project_case_guidance_reports_the_cause_without_echoing_manifest_values():
    from app.room_checks import _cases

    base = {PATH: SOURCE}
    assert "未找到" in _cases("project", base, base).reason
    tests = manifest(cases())
    bad = manifest([{**cases()[0], "command": "private-text"}])
    reason = _cases("project", {**base, MANIFEST: bad}, base).reason
    assert "第 1 项" in reason and "private-text" not in reason and "command" not in reason
    inventory = {**base, MANIFEST: tests, "src/other.ts": SOURCE}
    assert "未覆盖" in _cases("project", inventory, {"src/other.ts": SOURCE}).reason
    assert "修改了" in _cases("project", inventory, {MANIFEST: bad}).reason
    assert "多份" in _cases("project", {**inventory, "agenthub.tests.json": tests}, base).reason


def test_tamper_missing_ambiguous_or_uncovered_changes_have_no_winner():
    raw = manifest(cases())
    base = {PATH: SOURCE, MANIFEST: raw}
    for inventory in ({PATH: SOURCE}, {**base, "other/agenthub.tests.json": raw},
                      {**base, "src/extra.ts": SOURCE}):
        target = "src/extra.ts" if "src/extra.ts" in inventory else PATH
        report, checks = assess(inventory, {target: SOURCE.replace(">", ">=")})
        assert report["status"] == "partial" and checks["behavior"]["status"] == "skipped"
        assert checks["compile"]["status"] == "passed"
    report, checks = assess(base, {MANIFEST: manifest([{**cases()[0], "expected": False}])})
    assert report["status"] == "failed" and checks["review"]["status"] == "failed"
    assert checks["behavior"]["status"] == "skipped"
    partial, checks = assess({**base, MANIFEST: manifest(cases()[:1])}, {PATH: SOURCE.replace(">", ">=")})
    assert partial["status"] == "partial" and checks["regression"]["status"] == "skipped"


def test_compare_candidates_use_same_baseline_tests_and_do_not_accept_browser_cases(runtime, tmp_path, monkeypatch):
    tests = [dict(kind=kind, path="src/query.ts", function="query", args=[s], expected=s.strip())
             for kind, s in [("behavior", "  word "), ("regression", "a b")]]
    files = {"query.ts": "export const query = (s: string) => s\n", "agenthub.tests.json": manifest(tests)}
    db, client, url, data, root, _ = project_room(runtime, tmp_path, monkeypatch, files=files)
    data.update(mode="compare", assignments=[])
    simulate(monkeypatch, mode="overlap", barrier=False)
    endpoint = submit(client, url, data)
    run(db)
    ids = [c["runId"] for c in client.get(endpoint).json()["candidates"]]
    body = dict(profile="project", runIds=ids)
    assert client.post(endpoint + "/evaluate", json={**body, "cases": tests}).status_code == 422
    source_check = client.post(endpoint + "/evaluate", json={**body, "profile": "source"})
    assert source_check.is_success and source_check.json()["recommendation"] is None
    previous = client.post(endpoint + "/apply", json={"runIds": ids[:1]}).json()["ticket"]
    response = client.post(endpoint + "/evaluate", json=body)
    assert response.is_success, response.text
    assert response.json()["fingerprint"] != source_check.json()["fingerprint"]
    assert client.post(endpoint + "/apply", json=dict(runIds=ids[:1], confirm=True, ticket=previous)).status_code == 409
    a, b = response.json()["results"]
    assert a["projectCases"] == b["projectCases"] and a["status"] == b["status"] == "passed"
    assert response.json()["recommendation"] is None
    assert client.get(endpoint).json()["evaluation"] == response.json()
    from app import room_evaluation

    check = room_evaluation.check_snapshot

    def drift(*args):
        result = check(*args)
        (root / MANIFEST).write_text("{}", encoding="utf-8")
        return result

    monkeypatch.setattr(room_evaluation, "check_snapshot", drift)
    assert client.post(endpoint + "/evaluate", json=body).status_code == 409
    assert "evaluation" not in client.get(endpoint).json()
    (root / MANIFEST).write_bytes(manifest(tests).encode())
    assert client.get(endpoint).json()["evaluation"] == response.json()
    monkeypatch.setattr(room_evaluation, "POLICY", "new-validation-policy")
    assert "evaluation" not in client.get(endpoint).json()
