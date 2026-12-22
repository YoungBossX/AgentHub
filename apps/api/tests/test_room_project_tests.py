"""The HTTP caller can choose only a verified batch, never a test program."""

import os

from app import room_test_sandbox as sandbox
from app.config import Settings
from test_group_auto_execution import runtime
from test_room_coding import project_room, run, simulate, submit, git


def ready(runtime, tmp_path, monkeypatch, *, compare=False):
    files = {"query.ts": "export const query = (s: string) => s\n",
             "results.ts": "export const accepts = (a: number,b: number) => true\n",
             "suite.test.ts": "import './query.ts'\n// private-baseline-example\n"}
    db, http, url, data, root, source = project_room(runtime, tmp_path, monkeypatch, files=files)
    if compare:
        data.update(mode="compare", assignments=[])
    simulate(monkeypatch, mode="overlap" if compare else "split", barrier=False)
    endpoint = submit(http, url, data)
    run(db)
    ids = [item["runId"] for item in http.get(endpoint).json()["candidates"]]
    return http, endpoint, ids, root, source


def setup(monkeypatch):
    for key in os.environ.copy():
        if key.upper().startswith("DOCKER_"):
            monkeypatch.delenv(key)
    config = Settings(_env_file=None, project_tests_enabled=True, validation_docker_context="local",
                      validation_frontend_image_id="sha256:" + "a" * 64)
    monkeypatch.setattr(sandbox, "get_settings", lambda: config)
    calls = []

    class Worker:
        kind = "frontend"
        context = "c" * 64
        image = config.validation_frontend_image_id

        def execute(self, files, tests):
            calls.append((files, tests))
            return dict(status="passed", durationMs=30, cleaned=True, total=3, failed=0, skipped=0, passed=3)

    worker = Worker()
    monkeypatch.setattr(sandbox, "connect", lambda kind: worker)
    return config, worker, calls


def test_opt_in_requires_fresh_exact_review_per_invocation(runtime, tmp_path, monkeypatch):
    http, endpoint, ids, root, source = ready(runtime, tmp_path, monkeypatch)
    config, worker, calls = setup(monkeypatch)
    url, data = endpoint + "/project-tests", dict(runIds=ids)
    config.project_tests_enabled = False
    assert http.post(url, json=data).status_code == 409
    assert not http.get(endpoint).json().get("projectTestsEnabled")
    config.project_tests_enabled = True
    assert http.get(endpoint).json()["projectTestsEnabled"] is True
    assert http.post(endpoint + "/evaluate", json={**data, "profile": "isolated"}).status_code == 422
    for key, value in (("tests", ["src/other.js"]), ("command", "node"), ("image", "latest"), ("confirm", "true")):
        assert http.post(url, json={**data, key: value}).status_code == 422
    assert http.post(url, json={**data, "confirm": True}).status_code == 409
    assert http.post(url, json=dict(runIds=ids[::-1])).status_code == 409
    preview = http.post(url, json=data).json()
    assert preview["tests"] == ["src/suite.test.ts"] and preview["fileCount"] == 3
    assert preview["inputs"][0]["runIds"] == ids and preview["imageId"] == worker.image
    assert "private-baseline-example" not in str(preview) and not calls
    confirmed = dict(**data, confirm=True, ticket=preview["ticket"])
    worker.context = "d" * 64
    assert http.post(url, json=confirmed).status_code == 409 and not calls
    worker.context = "c" * 64
    assert http.post(url, json=confirmed).status_code == 409 and not calls
    confirmed["ticket"] = http.post(url, json=data).json()["ticket"]
    response = http.post(url, json=confirmed)
    assert response.is_success and "private-baseline-example" not in response.text, response.status_code
    report = response.json()
    assert report["profile"] == "isolated" and report["recommendation"] is None
    result, = report["results"]
    evidence = result["projectTests"]
    assert evidence["cleaned"] and evidence["passed"] == 3 and evidence["testDigest"] == preview["testDigest"]
    assert evidence["snapshotDigest"] == preview["inputs"][0]["snapshotDigest"]
    assert set(c["kind"] for c in result["checks"]) == {"compile", "types", "review", "projectTests"}
    assert http.get(endpoint).json()["evaluation"] == report
    assert http.post(url, json=confirmed).status_code == 409
    (files, tests), = calls
    assert tests == preview["tests"] and set(files) == {"src/query.ts", "src/results.ts", *tests}
    assert "trim()" in files["src/query.ts"] and "===" in files["src/results.ts"]
    assert not git(root, "status", "--porcelain") and not git(source, "status", "--porcelain")
    config.validation_frontend_image_id = "sha256:" + "b" * 64
    assert "evaluation" not in http.get(endpoint).json()


def test_compare_uses_a_separate_snapshot_per_candidate_and_rechecks_before_publish(runtime, tmp_path, monkeypatch):
    http, endpoint, ids, root, _ = ready(runtime, tmp_path, monkeypatch, compare=True)
    _, worker, calls = setup(monkeypatch)
    url = endpoint + "/project-tests"

    def confirm():
        preview = http.post(url, json=dict(runIds=ids)).json()
        assert len(preview["inputs"]) == 2
        return http.post(url, json=dict(runIds=ids, confirm=True, ticket=preview["ticket"]))

    report = confirm().json()
    assert report["recommendation"] is None and len(calls) == 2
    assert calls[0][0]["src/query.ts"] != calls[1][0]["src/query.ts"]
    assert calls[0][0]["src/suite.test.ts"] == calls[1][0]["src/suite.test.ts"]
    assert len({r["projectTests"]["snapshotDigest"] for r in report["results"]}) == 2
    original = worker.execute

    def changed(files, tests):
        (root / "src/suite.test.ts").write_bytes(b"modified baseline")
        return original(files, tests)

    monkeypatch.setattr(worker, "execute", changed)
    assert confirm().status_code == 409
    assert "evaluation" not in http.get(endpoint).json()
