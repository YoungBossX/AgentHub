"""Fast offline controls. No paid launches."""
from copy import deepcopy

import pytest

from benchmarks.repo_eval import catalog, cells, validate, passed, repair_roles, PROVIDERS


def test_repo_pairs_and_teams_are_distinct():
    tasks, key = catalog()
    assert len(tasks) == 6 and len(key) == 64
    plan = cells(tasks)
    assert len(plan) == 10
    for p in PROVIDERS:
        assert sum(p in roles.values() for _, roles in plan) == 6
        assert sum(roles.get("backend")==p for _, roles in plan) == 1
    for k in ("id", "prompt"):
        bad = deepcopy(tasks)
        bad[1][k] = bad[0][k]
        with pytest.raises(ValueError):
            validate(bad)


def test_only_independently_confirmed_failures_enable_one_followup():
    task = catalog()[0][0]
    row = dict(eligible=True, build=True, failed=[], count=18, round=1)
    assert passed(task,row)
    failed = dict(row, failed=["flow.2"])
    assert not passed(task,failed)
    assert repair_roles(task,failed) == ["frontend"]
    for change in (dict(eligible=False),dict(round=2),dict(build=False),dict(count=17),dict(failed=[])):
        assert repair_roles(task,dict(failed, **change)) == []
    assert not passed(task,dict(row,count=17))


def test_failure_routing_is_limited_to_the_affected_role():
    task = catalog()[0][-1]
    attempt = dict(eligible=True, build=True, count=38, round=1)
    for name, roles in [
        ("desktop.initial_save_race", ["frontend"]),
        ("api.whitespace_unicode", ["backend"]),
        ("narrow.create", ["backend","frontend"]),
        ("invented", []),
    ]:
        assert repair_roles(task, dict(attempt, failed=[name])) == roles
    assert repair_roles(task,dict(attempt,failed=["desktop.create"]*2)) == []


def test_unknown_usage_and_untriggered_repair_have_no_fabricated_score():
    from benchmarks.verify_repo import summarize
    def cell(size):
        record = dict(tokens=None)
        first = dict(records=[record]*size, dispatchMs=100, interventions=0)
        return dict(first=True,final=True,roles=list(range(size)),attempts=[first])
    report = summarize([cell(1),cell(2)])
    assert report["team"]["launches"] == 2
    for group in report.values():
        assert group["recoveryRate"] is None and group["tokensPerSuccess"] is None


def test_qualification_requires_failed_first_attempt_and_continuous_handoff():
    from benchmarks.repo_eval import ARCHIVE, read
    from benchmarks.verify_repo import check_qualification

    controls = read(ARCHIVE / "controls.json")
    smoke = read(ARCHIVE / "qualified.json")
    check_qualification(controls, smoke)
    for field, value in (("first",True),("attempts",smoke["rows"][0]["attempts"][:1])):
        bad = deepcopy(smoke)
        bad["rows"][0][field] = value
        with pytest.raises(ValueError):
            check_qualification(controls,bad)
    for field, value in (("pre","0"*64),("changes",["apps/demo/index.html"]),
                         ("provider","other"),("number",18),("source","native")):
        altered = deepcopy(smoke)
        altered["rows"][1]["attempts"][0]["records"][1][field] = value
        with pytest.raises(ValueError):
            check_qualification(controls,altered)
    wrong = deepcopy(controls)
    wrong["rows"][0]["reference"]["profile"]="wrong"
    with pytest.raises(ValueError):
        check_qualification(wrong,smoke)


def test_real_archive_is_paired_and_rejects_modified_evidence():
    from benchmarks.repo_eval import ARCHIVE, read
    from benchmarks.verify_repo import verify

    controls = read(ARCHIVE / "controls.json")
    smoke = read(ARCHIVE / "qualified.json")
    batch = read(ARCHIVE / "native.json")
    report = verify(batch,controls,smoke)
    assert report["launches"] == {"codex":6,"claude_code":6}
    assert report["groups"]["single"]["first"] == 8
    assert report["groups"]["team"]["first"] == 2
    for field, value in (("tokens",1),("post","broken"),("diff",False),("role","backend")):
        bad = deepcopy(batch)
        bad["rows"][0]["attempts"][0]["records"][0][field] = value
        with pytest.raises(ValueError):
            verify(bad, controls, smoke)
    for group in (batch["rows"][:-1], batch["rows"][::-1], batch["rows"] + batch["rows"][:1]):
        with pytest.raises(ValueError):
            verify(dict(batch,rows=group),controls,smoke)
