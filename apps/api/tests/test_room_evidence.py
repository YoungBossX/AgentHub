import json

import pytest
from sqlmodel import select

from app.models import TaskRun
from test_group_auto_execution import runtime
from test_room_coding import project_room
from test_room_teams import protocol, launch


def evidence(client, url, query="", **kw):
    response = client.post(url + "/teams/evidence", json=dict(query=query, **kw))
    assert response.is_success, response.text
    assert "PRIVATE_MEMORY" not in response.text and "UNAPPROVED" not in response.text
    return response.json()["hits"]


def team(data, refs):
    return dict(
        version=data["version"], postId=data["postId"], members=data["members"], maxTurns=3, sources=refs
    )


def test_only_reviewed_search_ranges_go_to_tools_disabled_peers(runtime, tmp_path, monkeypatch):
    db, client, url, body, root, source = project_room(
        runtime,
        tmp_path,
        monkeypatch,
        files={
            "a.ts": "// OMIT_THIS_LINE\nexport const stale = true\n// NOT_SELECTED\n",
            "b.ts": "// Second file\n",
        },
    )
    assert {s["path"] for s in evidence(client, url)} == {"src/a.ts", "src/b.ts"}
    (hit,) = evidence(client, url, "stale")
    assert hit["line"] == 2
    ref = dict(path=hit["path"], start=2, end=2, kind="source", version=hit["version"])
    calls = protocol(
        monkeypatch,
        [("ask", "bravo", "Check src/a.ts:2"), ("reply", "parent", "stale"), ("finish", "all", "src/a.ts:2")],
    )
    data = team(body, [ref])
    confirmed = launch(client, url, data)
    assert not calls
    assert client.post(url + "/teams", json=confirmed).is_success
    assert len(calls) == 3
    for _, _, _, content in calls:
        assert "export const stale = true" in content and "src/a.ts" in content
        for hidden in (
            "OMIT_THIS_LINE",
            "NOT_SELECTED",
            "Second file",
            "UNAPPROVED",
            "PRIVATE_MEMORY",
            str(root),
        ):
            assert hidden not in content
    result = client.get(url).json()
    assert result["team"]["status"] == "completed"
    assert "export const stale" not in json.dumps(result["team"])
    assert not db.exec(select(TaskRun)).all()


@pytest.mark.parametrize("phase", ["preview", "confirm", "inflight"])
def test_source_drift_cannot_send_new_text_or_continue_discussion(runtime, tmp_path, monkeypatch, phase):
    db, client, url, body, root, _ = project_room(runtime, tmp_path, monkeypatch)
    (hit,) = evidence(client, url, "export const query")
    data = team(body, [dict(path=hit["path"], start=1, end=1, version=hit["version"])])
    mutate = lambda: (root / "src/query.ts").write_text("unexpected replacement", encoding="utf8")
    calls = protocol(monkeypatch, [("ask", "bravo", "Check this")], during=lambda n: mutate())
    if phase == "preview":
        mutate()
        assert client.post(url + "/teams", json=data).status_code == 409
    else:
        confirmed = launch(client, url, data)
        if phase == "confirm":
            mutate()
            assert client.post(url + "/teams", json=confirmed).status_code == 409
        else:
            assert client.post(url + "/teams", json=confirmed).is_success
            assert client.get(url).json()["team"]["status"] == "failed"
    assert len(calls) == (1 if phase == "inflight" else 0)
    assert "unexpected replacement" not in str(calls)


def test_diff_is_limited_to_managed_text_and_blocks_unsafe_paths(runtime, tmp_path, monkeypatch):
    db, client, url, body, root, _ = project_room(runtime, tmp_path, monkeypatch)
    (root / "src/query.ts").write_bytes(b"export const query = (s: string) => s.trim()\n")
    (hit,) = evidence(client, url, "trim", kind="diff")
    ref = dict(path=hit["path"], version=hit["version"], kind="diff", start=1, end=hit["lines"])
    preview = client.post(url + "/teams", json=team(body, [ref]))
    assert preview.is_success
    (change,) = preview.json()["topic"]["evidence"]
    assert "+export" in change["text"] and "-export" in change["text"]
    for path in ("../query.ts", ".git/config", "src/omitted.ts", ".env", "X:/other"):
        assert client.post(url + "/teams", json=team(body, [dict(ref, path=path)])).is_error
    (root / "src/query.ts").write_bytes(b'password="unsafe-example"\n')
    assert not evidence(client, url, "unsafe-example")
