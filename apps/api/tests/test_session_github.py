import httpx
import pytest

from app import session_github as github
from app.config import Settings
from app.process_environment import adapter_process_env, project_process_env
from test_sessions import client, run_git, temp_repo
from test_session_git import FILE, act, git, setup, state
from test_session_push import REPO, URL

DATE = "2026-12-14T07:58:45Z"
OTHER = "a" * 40
FIXTURE = "fixture-only-private-value"


@pytest.fixture
def example(client, temp_repo, monkeypatch):
    url, root = setup(client, temp_repo)
    run_git(temp_repo, "remote", "add", "origin", URL)
    settings = Settings(_env_file=None, github_token=None)
    monkeypatch.setattr(github, "get_settings", lambda: settings)
    return url, root, settings


def fake(monkeypatch, handler):
    calls = []

    def record(request):
        calls.append(request)
        assert request.method == "GET"
        assert request.url.host == "api.github.com" and request.url.scheme == "https"
        assert request.url.path.startswith("/repos/" + REPO + "/")
        return handler(request)

    monkeypatch.setattr(github, "_client", lambda: httpx.Client(transport=httpx.MockTransport(record)))
    return calls


def query(client, url, status=200, **kwargs):
    payload = {"revision": state(client, url)["revision"], "confirm": True,
               "remote": "origin", "repository": REPO, **kwargs}
    response = client.post(url + "/github", json=payload)
    assert response.status_code == status, response.text[:200]
    if status == 200:
        assert response.headers["cache-control"] == "no-store"
    assert FIXTURE not in response.text
    return response.json()


def run(sha, uid=1):
    return {"id": uid, "name": "CI", "head_sha": sha, "head_branch": "V1", "status": "completed",
            "conclusion": "failure", "event": "push", "updated_at": DATE,
            "repository": {"full_name": REPO}, "html_url": "https://example.invalid/" + FIXTURE}


def issue(number):
    return {"number": number, "title": "Local demo", "state": "open", "user": {"login": "dev"},
            "updated_at": DATE, "body": FIXTURE, "html_url": "https://example.invalid/" + FIXTURE}


def test_explicit_github_projection_on_dirty_tree(client, example, monkeypatch):
    url, root, _ = example
    act(client, url, "create", "demo")
    (root / FILE).write_bytes(b"local private change\n")
    head = git(root, "rev-parse", "HEAD")
    branch = git(root, "branch", "--show-current")

    def answer(request):
        assert "authorization" not in request.headers
        assert branch not in str(request.url) and not request.content
        if request.url.path.endswith("/issues"):
            return httpx.Response(200, json=[issue(1), {**issue(2), "pull_request": {}}, {**issue(3), "state": "closed"}])
        if request.url.path.endswith("/pulls"):
            pr = {**issue(2), "head": {"ref": branch, "repo": {"full_name": REPO}, "sha": head},
                  "base": {"ref": "V1"}, "draft": True}
            fork = {**pr, "number": 3, "head": {"ref": branch, "repo": {"full_name": "fork/repo"}, "sha": OTHER}}
            return httpx.Response(200, json=[fork, pr])
        if "head_sha" in request.url.params:
            assert request.url.params["head_sha"] == head
            return httpx.Response(200, json={"workflow_runs": [run(OTHER), run(head, 2)]})
        return httpx.Response(200, json={"workflow_runs": [run(OTHER)]})

    calls = fake(monkeypatch, answer)
    assert state(client, url)["files"] and not calls
    result = query(client, url)
    assert len(calls) == 4 and result["head"] == head
    assert [item["number"] for item in result["issues"]["items"]] == [1]
    pr, fork = result["pulls"]["items"]
    assert pr["draft"] and pr["matchesHead"] and pr["matchesBranch"]
    assert not fork["matchesBranch"] and not fork["matchesHead"]
    assert [row["sha"] for row in result["current"]["items"]] == [head]
    assert result["current"]["items"][0]["conclusion"] == "failure"
    assert result["recent"]["items"][0]["sha"] == OTHER
    assert "local private change" not in str(result) and str(root) not in str(result)
    assert git(root, "rev-parse", "HEAD") == head


def test_no_requests_for_stale_or_uncontrolled_input(client, temp_repo, example, monkeypatch):
    url, root, _ = example
    calls = fake(monkeypatch, lambda _: httpx.Response(500))
    assert client.post(url + "/github", json={}, headers={"X-AgentHub-Control": "bad"}).status_code == 403
    query(client, url, 409, revision=OTHER + "1" * 24)
    query(client, url, 409, confirm=False)
    query(client, url, 409, repository="other/demo")
    query(client, url, 422, endpoint="https://example.invalid")
    query(client, url, 422, head=OTHER)
    run_git(temp_repo, "remote", "set-url", "origin", "https://github.com/changed/demo.git")
    query(client, url, 409)
    assert not calls


def test_api_token_is_server_only_and_redirect_never_followed(client, example, monkeypatch):
    url, root, settings = example
    monkeypatch.setenv("AGENTHUB_GITHUB_TOKEN", FIXTURE)
    settings = Settings(_env_file=None)
    monkeypatch.setattr(github, "get_settings", lambda: settings)
    assert FIXTURE not in repr(settings) and "github_token" not in settings.model_dump()
    assert "AGENTHUB_GITHUB_TOKEN" not in project_process_env()
    for adapter in ("claude_code", "codex"):
        assert "AGENTHUB_GITHUB_TOKEN" not in adapter_process_env(adapter)

    def answer(request):
        assert request.headers["authorization"] == "Bearer " + FIXTURE
        if request.url.path.endswith("/issues"):
            return httpx.Response(200, json=[{**issue(5), "title": FIXTURE}])
        return httpx.Response(302, headers={"Location": "https://example.invalid/" + FIXTURE})

    calls = fake(monkeypatch, answer)
    result = query(client, url)
    assert len(calls) == 4 and result["current"]["error"]
    assert result["issues"]["items"][0]["title"] == "（内容已隐藏）"


@pytest.mark.parametrize("code", [401, 403, 429])
def test_auth_or_rate_limit_stops_remaining_queries(client, example, monkeypatch, code):
    url, _, _ = example
    calls = fake(monkeypatch, lambda _: httpx.Response(code, headers={"x-ratelimit-remaining": "0",
                       "x-ratelimit-reset": "1800000000"}, text=FIXTURE))
    result = query(client, url)
    assert len(calls) == 1
    for name in ("issues", "pulls", "current", "recent"):
        assert result[name]["error"] == (github.AUTH if code == 401 else github.RATE)
    if code != 401:
        assert result["retryAt"] == 1800000000


def test_partial_errors_never_look_like_success(client, example, monkeypatch):
    url, _, _ = example
    def answer(request):
        if request.url.path.endswith("/issues"):
            return httpx.Response(200, json=[issue(i) for i in range(1, 31)])
        if request.url.path.endswith("/pulls"):
            return httpx.Response(404, text=FIXTURE)
        if "head_sha" in request.url.params:
            raise httpx.ReadTimeout(FIXTURE)
        return httpx.Response(200, json={"workflow_runs": "not a list"})

    fake(monkeypatch, answer)
    result = query(client, url)
    assert result["current"] == {"error": github.NETWORK}
    assert result["recent"] == {"error": github.INVALID}
    assert result["pulls"] == {"error": github.ACCESS}
    assert len(result["issues"]["items"]) == 10 and result["issues"]["limited"]


def test_oversized_and_empty_are_different(client, example, monkeypatch):
    url, _, _ = example
    def answer(request):
        if request.url.path.endswith("/issues"):
            return httpx.Response(200, content=b" " * (github.MAX_RESPONSE + 1))
        return httpx.Response(200, json=[] if request.url.path.endswith("/pulls") else {"workflow_runs": []})

    fake(monkeypatch, answer)
    result = query(client, url)
    assert result["issues"]["error"] == github.INVALID
    assert result["current"] == result["pulls"] == {"items": [], "limited": False}


def test_http_policy_and_untrusted_payloads(monkeypatch):
    with github._client() as real:
        assert not real.follow_redirects and not real.trust_env

    def answer(request):
        if request.url.path.endswith("/issues"):
            return httpx.Response(200, json=[{"unexpected": "data"}])
        if request.url.path.endswith("/pulls"):
            return httpx.Response(200, json=[{**issue(77), "number": -1}])
        return httpx.Response(200, json={"workflow_runs": [{**run(OTHER), "repository": {"full_name": "unrelated/repo"}}]})

    fake(monkeypatch, answer)
    data = github._query(REPO, OTHER, None, "")
    assert data["issues"]["error"] == data["pulls"]["error"] == github.INVALID
    assert not data["current"]["items"] and not data["recent"]["items"]
