"""Only in-memory HTTP transports and disposable repositories are used here."""
import httpx
import json
import pytest
from pydantic import SecretStr
from app import session_github
from test_session_github import client, example, temp_repo, state, act, git, REPO, FIXTURE, OTHER


def test_pr_token_stays_in_api(monkeypatch):
    from app.process_environment import adapter_process_env, project_process_env
    monkeypatch.setenv("AGENTHUB_GITHUB_PR_TOKEN", FIXTURE)
    assert "AGENTHUB_GITHUB_PR_TOKEN" not in project_process_env()
    for adapter in ["codex", "claude_code"]:
        assert "AGENTHUB_GITHUB_PR_TOKEN" not in adapter_process_env(adapter)


@pytest.mark.parametrize("stale", [False, True])
def test_ci_steps_are_current_and_bounded(client, example, monkeypatch, stale):
    from test_session_github import fake, query
    url, root, settings = example
    head = git(root, "rev-parse", "HEAD")
    def answer(request):
        assert request.url.path.endswith("/actions/runs/9/jobs")
        step = dict(name="run unit tests", conclusion="failure", log=FIXTURE)
        job = dict(run_id=9, name="web", conclusion="failure", head_sha=OTHER if stale else head,
                   steps=[step, dict(name="skipped", conclusion="skipped")])
        return httpx.Response(200, json={"jobs": [job]})
    calls = fake(monkeypatch, answer)
    response = query(client, url, status=409 if stale else 200, runId=9)
    if not stale:
        assert response["failed"] == [{"name": "web", "steps": ["run unit tests"]}]
    assert len(calls) == 1


@pytest.mark.parametrize("failure", ["none", "stale", "tamper", "denied", "uncertain"])
def test_pr_requires_reviewed_head_and_single_use_confirmation(client, example, monkeypatch, failure):
    url, root, settings = example
    act(client, url, "create", "pr")
    branch = git(root, "branch", "--show-current")
    head = git(root, "rev-parse", "HEAD")
    body = dict(action="preview", revision=state(client, url)["revision"], confirm=False, base="main",
                remote="origin", repository=REPO, title="Reviewed change", description="Refs #42")
    calls = []
    def respond(request):
        calls.append(request)
        assert str(request.url).startswith("https://api.github.com/repos/" + REPO + "/")
        assert request.headers["Authorization"] == "Bearer " + FIXTURE
        if request.method == "GET":
            assert request.url.path.endswith("/branches/" + branch)
            return httpx.Response(200, json={"name": branch, "commit": {"sha": OTHER if failure == "stale" else head}})
        assert request.url.path.endswith("/pulls")
        assert json.loads(request.content) == dict(head=branch, base="main", draft=True,
                                                  title=body["title"], body=body["description"])
        if failure == "uncertain":
            raise httpx.ReadTimeout(FIXTURE)
        return httpx.Response(201, json={"number": 12, "draft": True,
            "head": {"sha": head, "ref": branch, "repo": {"full_name": REPO}}, "base": {"ref": "main"}})
    monkeypatch.setattr(session_github, "_client", lambda: httpx.Client(transport=httpx.MockTransport(respond)))
    def post(**args):
        result = client.post(url + "/github/pulls", json={**body, **args})
        assert FIXTURE not in result.text
        return result
    if failure == "denied":
        assert post().status_code == 409 and not calls
        return
    monkeypatch.setattr(settings, "github_pr_token", SecretStr(FIXTURE))
    assert post(description="password=example_value").status_code == 409 and not calls
    preview = post()
    assert preview.status_code == 200 and not calls
    assert preview.json()["branch"] == branch
    payload = dict(action="create", confirm=True, ticket=preview.json()["ticket"])
    if failure == "tamper":
        payload["base"] = "another"
    result = post(**payload)
    assert result.status_code == (200 if failure == "none" else 409)
    if failure == "none":
        assert result.json()["number"] == 12
    assert post(**payload).status_code == 409
    assert len([c for c in calls if c.method == "POST"]) == int(failure in ("none", "uncertain"))
