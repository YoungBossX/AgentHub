"""Opt-in read-only GitHub projections for a registered Session remote."""

from datetime import datetime, timezone
import json
import re

import httpx

from app.config import get_settings
from app.session_git import GitConflict, _sensitive, inspect
from app.session_remote import OID, destinations
from app.session_repository import branch_prefix

MAX_RESPONSE = 3 * 1024 * 1024
PAGE = 30
LIMIT = 10
ACCESS = "仓库不存在或无权访问。私有仓库请检查 API 端的只读令牌。"
AUTH = "GitHub 身份验证失败，请检查 API 端的只读令牌。"
RATE = "GitHub 请求达到限额，请稍后手动刷新。"
INVALID = "GitHub 返回的数据异常或超出限制。"
NETWORK = "连接 GitHub 失败，请检查网络后手动刷新。"


def _client():
    return httpx.Client(timeout=6, trust_env=False, follow_redirects=False)


def _read(client, endpoint, params, headers) -> tuple[object, str | None, int | None]:
    with client.stream("GET", endpoint, params=params, headers=headers) as response:
        code = response.status_code
        if code == 401:
            return None, AUTH, None
        if code == 429 or (code == 403 and (response.headers.get("x-ratelimit-remaining") == "0"
                                             or "retry-after" in response.headers)):
            reset = response.headers.get("x-ratelimit-reset", "")
            if re.fullmatch(r"[0-9]{10}", reset):
                return None, RATE, int(reset)
            return None, RATE, None
        if code in (403, 404):
            return None, ACCESS, None
        if code != 200:
            return None, "GitHub 暂时无法提供此项数据。", None
        data = bytearray()
        for part in response.iter_bytes(65536):
            if len(data) + len(part) > MAX_RESPONSE:
                return None, INVALID, None
            data.extend(part)
        return json.loads(data), None, None


def _text(raw, token, limit=140):
    if not isinstance(raw, str):
        return ""
    value = " ".join(raw.split())
    if (token and token in value) or _sensitive(value):
        return "（内容已隐藏）"
    return value[:limit]


def _number(raw):
    if type(raw) is not int or not 0 < raw <= 2**53 - 1:
        raise ValueError("Invalid GitHub number")
    return raw


def _timestamp(raw):
    if not isinstance(raw, str) or not re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ", raw):
        raise ValueError("Invalid GitHub timestamp")
    return raw


def _item(row, kind, repo, head, branch, token):
    if not isinstance(row, dict):
        raise ValueError("Invalid GitHub record")
    if kind in ("issues", "pulls"):
        if row["state"] != "open" or (kind == "issues" and "pull_request" in row):
            return None
        number = _number(row["number"])
        item = {"number": number, "title": _text(row["title"], token),
                "author": _text((row.get("user") or {}).get("login"), token, 50),
                "updatedAt": _timestamp(row["updated_at"])}
        if kind == "pulls":
            source = row["head"]
            same_repo = (source.get("repo") or {}).get("full_name", "").casefold() == repo.casefold()
            item.update(draft=row.get("draft") is True, source=_text(source["ref"], token),
                        target=_text(row["base"]["ref"], token), matchesHead=source.get("sha") == head,
                        matchesBranch=bool(branch and same_repo and source["ref"] == branch))
        return item

    sha = row["head_sha"]
    if not isinstance(sha, str) or not OID.fullmatch(sha):
        raise ValueError("Invalid GitHub commit")
    if kind == "current" and sha != head:
        return None
    if (row.get("repository") or {}).get("full_name", repo).casefold() != repo.casefold():
        return None
    return {"id": _number(row["id"]), "name": _text(row.get("name"), token) or "Workflow",
            "sha": sha, "branch": _text(row.get("head_branch"), token),
            "status": _text(row["status"], token, 32), "conclusion": _text(row.get("conclusion"), token, 32),
            "event": _text(row.get("event"), token, 32), "updatedAt": _timestamp(row["updated_at"])}


def _section(data, kind, repo, head, branch, token):
    runs = kind in ("current", "recent")
    rows = data["workflow_runs"] if runs else data
    if not isinstance(rows, list) or len(rows) > PAGE:
        raise ValueError("Invalid GitHub page")
    items = []
    for row in rows:
        item = _item(row, kind, repo, head, branch, token)
        if item is not None:
            items.append(item)
    if kind == "pulls":
        items.sort(key=lambda item: (not item["matchesHead"], not item["matchesBranch"]))
    return {"items": items[:LIMIT], "limited": len(rows) == PAGE or len(items) > LIMIT}


def activity(db, session, worktrees, request):
    if not request.confirm or session.archived_at:
        raise GitConflict("请在活动会话中确认读取 GitHub。")
    state, root, _, _ = inspect(session, worktrees, history=False)
    repo = destinations(root).get(request.remote)
    head = state["head"]
    if request.revision != state["revision"] or not repo or repo != request.repository or not OID.fullmatch(head):
        raise GitConflict("会话版本或远程仓库已变化，请刷新 Git 工作台。")
    branch = branch_prefix(session) + state["branch"] if state["branch"] else None
    secret = get_settings().github_token
    token = secret.get_secret_value().strip() if secret else ""
    db.rollback()  # Release the SQLite read transaction before network I/O.
    return _query(repo, head, branch, token)


def _query(repo, head, branch, token):
    headers = {"Accept": "application/vnd.github+json", "User-Agent": "AgentHub-Workspace",
               "X-GitHub-Api-Version": "2026-03-10", "Accept-Encoding": "identity"}
    if token:
        if not re.fullmatch(r"[\x21-\x7e]{1,1024}", token):
            raise GitConflict(AUTH)
        headers["Authorization"] = "Bearer " + token
    opened = {"state": "open", "sort": "updated", "direction": "desc"}
    queries = (("current", "actions/runs", {"head_sha": head}), ("recent", "actions/runs", {}),
               ("issues", "issues", opened), ("pulls", "pulls", opened))
    result = {"repository": repo, "head": head, "branch": branch}
    stop = None
    with _client() as client:
        for kind, path, params in queries:
            error = stop
            if not error:
                try:
                    data, error, reset = _read(
                        client, f"https://api.github.com/repos/{repo}/{path}", {"per_page": PAGE, **params}, headers
                    )
                    if reset:
                        result["retryAt"] = reset
                    if error in (AUTH, RATE):
                        stop = error
                    if not error:
                        result[kind] = _section(data, kind, repo, head, branch, token)
                        continue
                except httpx.HTTPError:
                    error = NETWORK
                except (ValueError, KeyError, TypeError, AttributeError, RecursionError):
                    error = INVALID
            result[kind] = {"error": error}
    result["checkedAt"] = datetime.now(timezone.utc).isoformat()
    return result
