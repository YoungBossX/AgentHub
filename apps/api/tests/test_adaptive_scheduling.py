"""Isolated recommendations, including a real worktree join with simulated CLI streams."""
import json

import pytest
from fastapi.testclient import TestClient
from sqlmodel import select

from app.main import app, get_db
from app.models import Message, Session, Task, TaskRun, utc_now
from app.planning import plan_for_message
from test_bot_identities import pair
from test_custom_agents import task
from test_group_auto_execution import runtime
from test_parallel_bot_groups import prepare, simulate, enqueue_ready_group_tasks, run_group

INDEPENDENT = "for demo app independently update alpha: App.tsx heading, bravo: styles.css layout"


@pytest.fixture
def schedule(runtime):
    db, _ = runtime
    bots = pair(db)
    session = db.exec(select(Session)).one()
    url = f"/sessions/{session.id}/schedule-preview"
    app.dependency_overrides[get_db] = lambda: db
    client = TestClient(app)

    def preview(text, *, status=200, prefix="@alpha @bravo", bindings=None):
        response = client.post(url, json={"contentMd": prefix + " " + text, "botBindings": bindings if bindings is not None else {
            b.mention_alias: {"profileId": b.id, "mode": "frontend"} for b in bots}})
        assert response.status_code == status, response.text
        return response.json()

    try:
        yield preview, bots
    finally:
        app.dependency_overrides.pop(get_db)


@pytest.mark.parametrize("text,mode", [
    ("修改演示应用按钮文案和圆角", "single"),
    ("修改演示应用按钮文案，先改 App.tsx 再改 styles.css", "serial"),
    ("分别修改 src/App.tsx 和 App.tsx 的样式", "serial"),
    ("重构登录页", "serial"),
    ("需求不明确，请交叉判断演示应用的配色", "dynamic"),
    ("请先咨询再调整样式", "dynamic"),
    ("修改登录鉴权和按钮样式", "blocked"),
    ("alpha 负责标题，bravo 调整按钮样式", "serial"),
    ("分别重构 App.tsx 和 styles.css", "parallel"),
    ("不要并行修改 App.tsx 和 styles.css", "blocked"),
    ("仅审查代码", "blocked"),
    ("先别改按钮文案", "blocked"),
    ("请不要咨询，修改按钮文案", "blocked"),
    ("分别改 App.tsx 和 styles.css，然后整合", "serial"),
    ("分别修改 App.tsx 和 styles.css，共用一个文件", "serial"),
    ("修改按钮文案，第二个成员调整样式", "serial"),
    ("修改演示应用的支付按钮文案", "blocked"),
    ("update the demo app payment button", "blocked"),
    ("update the demo app heading then change styles", "serial"),
    (INDEPENDENT, "parallel"),
])
def test_routing_does_not_dispatch(schedule, runtime, text, mode):
    preview, _ = schedule
    result = preview(text)
    assert result["mode"] == mode and result["reason"]
    if mode == "single":
        assert result["aliases"] == ["alpha"] and result["history"][0]["tokens"] is None
    if "then change" in text:
        assert "规划" in result["reason"]
    db, _ = runtime
    for model in (Message, Task, TaskRun):
        assert not db.exec(select(model)).all()


def test_preserve_review_and_reject_wrong_identity(schedule):
    preview, _ = schedule
    assert preview("修改鉴权", prefix="@alpha @bravo @qa")["mode"] == "review"
    assert preview("按钮文案", prefix="@alpha @bravo @qa")["aliases"] == ["alpha", "bravo", "qa"]
    preview("按钮文案", bindings={"alpha": {"profileId": "wrong", "mode": "frontend"}}, status=400)
    preview("样式 @qa", status=400)
    preview("", status=400)


def test_dirty_tree_and_external_project_never_suggest_parallel(schedule, runtime):
    preview, _ = schedule
    db, source = runtime
    (source / "dirty.ts").write_text("dirty")
    assert preview(INDEPENDENT)["mode"] == "serial"
    session = db.exec(select(Session)).one()
    session.session_type = "project"
    db.commit()
    assert preview(INDEPENDENT)["mode"] != "parallel"


def test_only_comparable_reports_change_default(schedule, runtime):
    preview, bots = schedule
    db, _ = runtime
    def sample(bot, tokens, ms, state="completed", adapter=None):
        item = task(db, bot)
        metrics = {"adapterType": adapter or bot.adapter_type, "executionTiming": {"adapterWallMs": ms},
                   "providerUsage": {"status": "reported", "tokenTotal": tokens}}
        db.add(TaskRun(task_id=item.id, agent_id=item.assigned_agent_id, state=state, worktree_path=".",
                       metrics_json=json.dumps(metrics)))
        db.commit()
    for _ in range(3):
        sample(bots[0], 1000, 20000)
        sample(bots[1], 200, 9000, "failed")
        sample(bots[1], 200, 9000, adapter="scripted_mock")
        sample(bots[1], None, 100)
    assert preview("修改按钮文案")["aliases"] == ["alpha"]
    for tokens in (250, 300, 8000):
        sample(bots[1], tokens, 9000)
    result = preview("修改按钮文案")
    assert result["aliases"] == ["bravo"]
    assert result["history"][1] == {"alias": "bravo", "samples": 3, "tokens": 300, "wallMs": 9000}
    assert result["estimatedWriterTokens"] == 300
    assert preview("按依赖重构")["estimatedWriterTokens"] == 1300
    assert preview("请先咨询")["estimatedWriterTokens"] is None
    # No advantage on both resource axes, preserve the explicit order.
    for _ in range(4):
        sample(bots[1], 150, 40000)
    assert preview("修改按钮文案")["aliases"] == ["alpha"]
    bots[0].updated_at = utc_now()
    db.commit()
    revised = preview("修改按钮文案")
    assert revised["history"][0]["samples"] == 0
    assert revised["estimatedWriterTokens"] is None


def test_shared_cli_docker_and_review_scope(schedule, runtime, monkeypatch):
    preview, bots = schedule
    db, _ = runtime
    with monkeypatch.context() as patch:
        patch.setattr("app.adaptive_scheduling.resolve_backend_settings", lambda: {"backend": "docker"})
        assert preview(INDEPENDENT)["mode"] == "serial"
    bots[1].adapter_type = bots[0].adapter_type
    db.commit()
    assert preview(INDEPENDENT)["mode"] == "serial"
    from test_custom_agents import save
    reviewer = save(db, mention_alias="audit", role="review", provider_id="local-claude-code-cli",
                    tool_policy="claude_read_only", capability_tags=["code_review"])
    reviewer.supported_targets_json = '["demo-backend"]'
    db.commit()
    preview("修改密码输入框", status=400, prefix="@alpha @audit", bindings={
        "alpha": {"profileId": bots[0].id, "mode": "frontend"},
        "audit": {"profileId": reviewer.id, "mode": "review"}})


@pytest.mark.parametrize("text,mode", [
    ("update the demo app button text to Continue", "single"),
    ("update the demo app heading and styles sequentially", "serial"),
    ("update the demo app heading and consult about styles", "dynamic"),
    ("update the demo app heading and password field", "review"),
])
def test_apply_via_ordinary_planning(runtime, schedule, text, mode):
    db, _ = runtime
    preview, bots = schedule
    result = preview(text, prefix="@alpha @bravo" + (" @qa" if mode == "review" else ""))
    assert result["mode"] == mode
    aliases = result["aliases"]
    context = {"_botMode": "direct" if mode == "single" else "coordinated",
               "botBindings": {b.mention_alias: {"profileId": b.id, "mode": "frontend"}
                               for b in bots if b.mention_alias in aliases}}
    if mode == "dynamic":
        context["interactiveGroup"] = True
    msg = Message(session_id=db.exec(select(Session)).one().id, sender_type="user",
                  content_md=" ".join("@" + a for a in aliases) + " " + text, context_json=json.dumps(context))
    db.add(msg)
    db.commit()
    tasks = plan_for_message(db, msg, msg.content_md)
    assert len(tasks) == len(aliases)
    plans = [json.loads(t.plan_json) for t in tasks]
    assert plans[0]["agentProfileId"] == bots[0].id
    if mode != "single":
        assert bool(plans[0]["groupAssignment"].get("dialogue")) == (mode == "dynamic")
        assert json.loads(tasks[1].depends_on_task_ids) == [tasks[0].id]
    if mode == "review":
        assert plans[-1]["readOnly"]
        assert set(json.loads(tasks[-1].depends_on_task_ids)) == {t.id for t in tasks[:-1]}


def test_suggested_group_uses_existing_join(runtime, schedule, monkeypatch):
    db, source = runtime
    prepare(source)
    preview, _ = schedule
    result = preview(INDEPENDENT)
    assert result["mode"] == "parallel"
    msg = Message(session_id=db.exec(select(Session)).one().id, sender_type="user",
                  content_md=" ".join("@" + alias for alias in result["aliases"]) + " " + INDEPENDENT,
                  context_json=json.dumps({"parallelGroup": True, "_botMode": "coordinated"}))
    db.add(msg)
    db.commit()
    assert len(plan_for_message(db, msg, msg.content_md)) == 2
    starts = simulate(monkeypatch)
    assert len(enqueue_ready_group_tasks(db)) == 2
    runs = run_group(db)
    assert len(starts) == len(runs) == 2 and all(r.state == "completed" for r in runs)
    assert "Alpha" in (source / "App.tsx").read_text(encoding="utf-8")
    assert "Bravo" in (source / "styles.css").read_text(encoding="utf-8")
